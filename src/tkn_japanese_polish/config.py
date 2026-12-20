"""Read and validate each source before combining settings."""

import re
from importlib.resources import files
from pathlib import Path, PureWindowsPath

import yaml

from .check import write_new

ROOT = files(__package__).joinpath("resources")
RELATIVE = Path(".tkn/japanese_polish/config.yaml")
VERSION = "1.0.0"
LIMITS = ("max_chars", "jobs", "timeout_seconds")
FIELDS = ("model", "command", "input", "response_key", "conversation_id_key")
TOKEN = re.compile(r"\{(prompt|model|work_dir|rules_dir)\}")


def initialize(dry_run: bool) -> dict:
    path = Path.home() / RELATIVE
    sample = ROOT.joinpath("config.example.yaml").read_bytes()
    info = {"path": str(path), "written": False}
    if path.exists():
        if path.read_bytes() != sample:
            return {**info, "errors": ["既存の設定が見本と異なるため上書きしません"]}
        return {**info, "result": "unchanged"}
    if dry_run:
        return {**info, "result": "planned", "content": sample.decode()}
    path.parent.mkdir(parents=True, exist_ok=True)
    write_new(path, sample)
    return {**info, "written": True, "result": "created"}


class ConfigError(ValueError):
    """An invalid field in a settings file or CLI override."""


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        names = set()
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
                raise ConfigError("設定のキーには文字列を指定してください")
            if key.value in names:
                raise ConfigError(f"キーが重複しています: {key.value}")
            names.add(key.value)
            if key.value == "schema_version" and getattr(value, "style", None) not in ("'", '"'):
                raise ConfigError('schema_version は "1.0.0" のように引用してください')
        return super().construct_mapping(node, deep)


def require_text(value, key):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ConfigError(f"{key} には空でない文字列を指定してください")


def mapping(value, key, allowed=None):
    if not isinstance(value, dict):
        raise ConfigError(f"{key} にはマッピングを指定してください")
    if allowed is not None:
        for field in value:
            if field not in allowed:
                raise ConfigError(f"未知の設定項目: {key}.{field}")


def validate_command(command, where):
    if not isinstance(command, list) or not command:
        raise ConfigError(f"{where}.command には引数のリストが必要です")
    for arg in command:
        require_text(arg, f"{where}.command")
        literal = TOKEN.sub("", arg)
        if "{" in literal or "}" in literal or ("{rules_dir}" in arg and not arg.startswith("?")):
            raise ConfigError(f"{where}.command の目印または省略可能な引数が不正です: {arg}")
    if command[0].startswith("?") or "{" in command[0]:
        raise ConfigError(f"{where}.command の先頭に実行ファイルを指定してください")
    for token in ("{prompt}", "{model}"):
        if not any(token in arg and not arg.startswith("?") for arg in command):
            raise ConfigError(f"{where}.command に {token} が必要です")


def reject_workspace_key(key):
    raise ConfigError(
        f"実行したフォルダの設定には {key} を指定できません。"
        "ユーザー設定 ~/.tkn/japanese_polish/config.yaml か "
        "--config で明示する設定ファイルに移してください"
    )


def validate(values, *, workspace=False):
    mapping(
        values, "config", (*LIMITS, "default_provider", "rules_dir", "rules_files", "providers")
    )
    for key in LIMITS:
        if key in values and (type(values[key]) is not int or values[key] < 1):
            raise ConfigError(f"{key} には1以上の整数を指定してください")
    if "default_provider" in values:
        require_text(values["default_provider"], "default_provider")
    if workspace and "rules_dir" in values:
        reject_workspace_key("rules_dir")
    if values.get("rules_dir") is not None:
        require_text(values["rules_dir"], "rules_dir")
    rules = values.get("rules_files", [])
    if not isinstance(rules, list):
        raise ConfigError("rules_files にはファイル名のリストを指定してください")
    for name in rules:
        require_text(name, "rules_files")
        if (
            PureWindowsPath(name).name != name
            or name in (".", "..")
            or re.search(r"[\r\n\x60:]", name)
        ):
            raise ConfigError(f"規約はファイル名だけを指定してください: {name}")
    providers = values.get("providers", {})
    mapping(providers, "providers")
    for name, provider in providers.items():
        where = f"providers.{name}"
        if not re.fullmatch(r"[\w-]+", name):
            raise ConfigError(f"プロバイダーの名前が不正です: {name}")
        mapping(provider, where, FIELDS)
        if workspace and "command" in provider:
            reject_workspace_key(f"{where}.command")
        for key, value in provider.items():
            if key == "command":
                validate_command(value, where)
            elif key == "input":
                if value not in ("file", "inline"):
                    raise ConfigError(f"{where}.input は file または inline です")
            elif value is not None or key == "model":
                require_text(value, f"{where}.{key}")


def read_config(text, *, workspace=False):
    try:
        data = yaml.load(text, Loader=Loader)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAMLを読めません: {exc}") from exc
    mapping(data, "config")
    version = data.pop("schema_version", None)
    if not isinstance(version, str) or not re.fullmatch(r"1\.0\.(0|[1-9][0-9]*)", version):
        raise ConfigError('schema_version に対応していません。"1.0.0"（1.0.x）を指定してください')
    validate(data, workspace=workspace)
    return version, data


def resolve(config=None, *, provider=None, model=None, rule=None, **limits) -> dict:
    user = Path.home() / RELATIVE
    local = Path.cwd() / RELATIVE
    paths = [("user", user)]
    if local.resolve() != user.resolve():
        paths.append(("workspace", local))
    if config is not None:
        paths.append(("--config", Path(config).expanduser().absolute()))

    _, values = read_config(ROOT.joinpath("config.example.yaml").read_text(encoding="utf-8"))
    providers = yaml.safe_load(ROOT.joinpath("providers.yaml").read_text(encoding="utf-8"))
    validate({"providers": providers})
    sources = dict.fromkeys(values, "default")
    origins = {name: dict.fromkeys(items, "default") for name, items in providers.items()}
    loaded = []
    for source, path in paths:
        try:
            version, data = read_config(
                path.read_bytes().decode("utf-8-sig"), workspace=source == "workspace"
            )
        except FileNotFoundError:
            if source == "--config":
                raise ConfigError(f"--config が見つかりません: {path}") from None
            continue
        except (ValueError, RuntimeError) as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        loaded.append(
            {"source": source, "path": str(path), "schema_version": version, "migrated": False}
        )
        for name, items in data.pop("providers", {}).items():
            providers.setdefault(name, {}).update(items)
            origins.setdefault(name, {}).update(dict.fromkeys(items, source))
        values.update(data)
        sources.update(dict.fromkeys(data, source))

    for name, items in providers.items():
        for field in ("model", "command", "input"):
            if field not in items:
                raise ConfigError(f"providers.{name}.{field} がありません")
        if items.get("conversation_id_key") and not items.get("response_key"):
            raise ConfigError(f"providers.{name}.conversation_id_key には response_key が必要です")
    selected = provider if provider is not None else values["default_provider"]
    sources["provider"] = "--provider" if provider is not None else sources["default_provider"]
    if selected not in providers:
        paths = [entry["path"] for entry in loaded]
        raise ConfigError(
            f"{selected!r} ({sources['provider']}) は未定義です。"
            f"候補: {', '.join(providers)}。設定: {paths}。"
            f"providers に追加してください（config init で {user} を作成）"
        )
    for key, value in limits.items():
        if value is not None:
            values[key] = value
            sources[key] = "--" + key.replace("_", "-")
    if rule:
        values["rules_files"] = list(dict.fromkeys([*values["rules_files"], *rule]))
        sources["rules_files"] += " + --rule"
    validate(values)
    if values["rules_dir"]:
        values["rules_dir"] = str(Path(values["rules_dir"]).expanduser().absolute())
    if model is not None:
        require_text(model, "--model")
    sources["model"] = "--model" if model is not None else origins[selected]["model"]
    return {
        **values,
        "providers": providers,
        "provider": selected,
        "model": model if model is not None else providers[selected]["model"],
        "sources": {**sources, "providers": origins},
        "loaded": loaded,
        "schema_version": VERSION,
        "user_config": str(user),
    }
