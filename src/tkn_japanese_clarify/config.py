"""Read and validate each source before combining settings."""

import os
import re
from importlib.resources import files
from pathlib import Path

import yaml
from pydantic import ValidationError
from tkn_genai_bridge import Profile

from .check import write_new

ROOT = files(__package__).joinpath("resources")
RELATIVE = Path(".tkn/japanese_clarify/config.yaml")
DEFAULT_RULES = files(__package__).joinpath("rules_profiles", "default.md")
VERSION = "3.1.0"
# The schema versions read here, written like the Skill's requires-cli-* range.
SUPPORTED = ">=3.0.0,<3.2.0"
# The smallest value of each. 0 sends no context.
LIMITS = {"max_chars": 1, "context_max_chars": 0, "jobs": 1}
OVERRIDES = ("model", "reasoning_effort", "timeout_seconds")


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

    def __init__(self, message, reasons=(), version=None):
        super().__init__(message)
        # Why a file's schema_version or keys were refused, and the schema_version it has.
        self.reasons = reasons
        self.version = version
        # The same reasons with the file they were found in, for the CLI's result.
        self.config_errors = []


def unknown_key(key) -> dict:
    return {"code": "unknown_key", "key": key}


class Loader(yaml.SafeLoader):
    def construct_document(self, node):
        for key, value in node.value if isinstance(node, yaml.MappingNode) else ():
            quoted = isinstance(value, yaml.ScalarNode) and value.style in ("'", '"')
            if key.value == "schema_version" and not quoted:
                raise ConfigError(
                    f'schema_version は "{VERSION}" のように引用してください',
                    [{"code": "schema_version_invalid"}],
                    value.value if isinstance(value, yaml.ScalarNode) else None,
                )
        return super().construct_document(node)

    def construct_mapping(self, node, deep=False):
        names = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
                raise ConfigError("設定のキーには文字列を指定してください")
            if key.value in names:
                raise ConfigError(f"キーが重複しています: {key.value}")
            names.add(key.value)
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
                name = field if key == "config" else f"{key}.{field}"
                raise ConfigError(f"未知の設定項目: {key}.{field}", [unknown_key(name)])


def reject_workspace_key(key):
    raise ConfigError(
        f"実行したフォルダの設定には {key} を指定できません。"
        "ユーザー設定 ~/.tkn/japanese_clarify/config.yaml か "
        "--config で明示する設定ファイルに移してください"
    )


def validate(values, *, workspace=False):
    mapping(
        values,
        "config",
        (*LIMITS, "genai_profile", "genai_profiles", "rules_profile", "rules_profiles"),
    )
    for key, least in LIMITS.items():
        if key in values and (type(values[key]) is not int or values[key] < least):
            raise ConfigError(f"{key} には{least}以上の整数を指定してください")
    for key in ("genai_profile", "rules_profile"):
        if values.get(key) is not None:
            require_text(values[key], key)
    rules = values.get("rules_profiles", {})
    mapping(rules, "rules_profiles")
    for name, items in rules.items():
        where = f"rules_profiles.{name}"
        mapping(items, where, ("files",))
        if not isinstance(items.get("files"), list) or not items["files"]:
            raise ConfigError(f"{where}.files には規約のファイルのパスのリストを指定してください")
        for path in items["files"]:
            require_text(path, f"{where}.files")
    profiles = values.get("genai_profiles", {})
    mapping(profiles, "genai_profiles")
    for name, items in profiles.items():
        if not re.fullmatch(r"[\w-]+", name):
            raise ConfigError(f"接続先の名前が不正です: {name}")
        mapping(items, f"genai_profiles.{name}", Profile.model_fields)
        if workspace:
            # A folder from someone else must not choose what runs or where the text goes.
            for field in items:
                if field not in OVERRIDES:
                    reject_workspace_key(f"genai_profiles.{name}.{field}")


def merge(lower: dict, upper: dict) -> dict:
    """Upper over lower, item by item, also inside cli, azure and the like.

    Setting only cli.executable keeps a built-in cli.codex_isolated.
    """
    merged = dict(lower)
    for key, value in upper.items():
        below = merged.get(key)
        both = isinstance(value, dict) and isinstance(below, dict)
        merged[key] = merge(below, value) if both else value
    return merged


def connection(name, items) -> dict:
    """The settings of one profile, checked by GenAI Bridge, with its default values."""
    where = f"genai_profiles.{name}"
    if "provider" not in items:
        raise ConfigError(f"{where}.provider がありません")
    try:
        profile = Profile.model_validate(items)
    except ValidationError as exc:
        # The input value may be sensitive, so report only the place and the reason.
        reasons = "、".join(
            ".".join(map(str, (where, *error["loc"]))) + ": " + error["msg"]
            for error in exc.errors(include_input=False, include_url=False)
        )
        unknown = [
            unknown_key(".".join(map(str, (where, *error["loc"]))))
            for error in exc.errors(include_input=False, include_url=False)
            if error["type"] == "extra_forbidden"
        ]
        raise ConfigError(f"接続先の設定が不正です: {reasons}", unknown) from None
    if profile.azure and profile.azure.auth == "token_provider":
        # It needs a callback from a Python program.
        raise ConfigError(f"{where}.azure.auth: token_provider は、このCLIでは使えません")
    return profile.model_dump(mode="json")


def read_config(text, *, workspace=False):
    try:
        data = yaml.load(text, Loader=Loader)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAMLを読めません: {exc}") from exc
    if data is not None:
        mapping(data, "config")
    if not data or "schema_version" not in data:
        raise ConfigError(
            f'設定の先頭に schema_version: "{VERSION}" を書いてください',
            [{"code": "schema_version_missing"}],
        )
    version = str(data.pop("schema_version"))
    number = r"(0|[1-9][0-9]*)"
    valid = re.fullmatch(rf"{number}\.{number}\.{number}", version)
    if not valid or not version.startswith(("3.0.", "3.1.")):
        raise ConfigError(
            f'schema_version に対応していません。"{VERSION}"（3.0.x・3.1.x）を指定してください',
            [{"code": "schema_version_unsupported" if valid else "schema_version_invalid"}],
            version,
        )
    try:
        validate(data, workspace=workspace)
    except ConfigError as exc:
        exc.version = version
        raise
    return version, data


def resolve(
    config=None, *, genai_profile=None, rules_profile=None, no_rules=False, rule=None, **options
) -> dict:
    if no_rules and (rules_profile is not None or rule):
        raise ConfigError("--no-rules は、--rules-profile・--rule と同時に指定できません")
    user = Path.home() / RELATIVE
    local = Path.cwd() / RELATIVE
    paths = [("user", user)]
    if local.resolve() != user.resolve():
        paths.append(("workspace", local))
    if config is not None:
        paths.append(("--config", Path(config).expanduser().absolute()))

    _, values = read_config(ROOT.joinpath("config.example.yaml").read_text(encoding="utf-8"))
    profiles = yaml.safe_load(ROOT.joinpath("genai-profiles.yaml").read_text(encoding="utf-8"))
    sources = dict.fromkeys(values, "default")
    origins = {name: dict.fromkeys(items, "default") for name, items in profiles.items()}
    rules = {"default": {"files": [str(DEFAULT_RULES)]}}
    rules_origins = dict.fromkeys(rules, "default")
    loaded = []
    for source, path in paths:
        version = None
        try:
            version, data = read_config(
                path.read_bytes().decode("utf-8-sig"), workspace=source == "workspace"
            )
            # Check each file's profiles here, so that a later file does not hide an error.
            for name, items in data.pop("genai_profiles", {}).items():
                profiles[name] = merge(profiles.get(name, {}), items)
                connection(name, profiles[name])
                origins.setdefault(name, {}).update(dict.fromkeys(items, source))
            # A rules profile is replaced as a whole, so that its files can also be taken away.
            found = data.pop("rules_profiles", {})
            rules.update(found)
            rules_origins.update(dict.fromkeys(found, source))
        except FileNotFoundError:
            if source == "--config":
                raise ConfigError(f"--config が見つかりません: {path}") from None
            continue
        except (ValueError, RuntimeError) as exc:
            located = ConfigError(f"{path}: {exc}")
            written = getattr(exc, "version", None)
            located.config_errors = [
                {
                    **reason,
                    "path": str(path),
                    "schema_version": version if written is None else written,
                    "supported_schema_versions": SUPPORTED,
                }
                for reason in getattr(exc, "reasons", ())
            ]
            raise located from exc
        loaded.append(
            {"source": source, "path": str(path), "schema_version": version, "migrated": False}
        )
        values.update(data)
        sources.update(dict.fromkeys(data, source))

    if genai_profile is not None:
        require_text(genai_profile, "--genai-profile")
        values["genai_profile"], sources["genai_profile"] = genai_profile, "--genai-profile"
    for key in LIMITS:
        if options.get(key) is not None:
            values[key] = options[key]
            sources[key] = "--" + key.replace("_", "-")
    if rules_profile is not None:
        require_text(rules_profile, "--rules-profile")
        values["rules_profile"], sources["rules_profile"] = rules_profile, "--rules-profile"
    if no_rules:
        values["rules_profile"], sources["rules_profile"] = None, "--no-rules"
    validate(values)
    chosen = values["rules_profile"]
    if chosen is not None and chosen not in rules:
        raise ConfigError(
            f"規約の組 {chosen!r} ({sources['rules_profile']}) は未定義です。"
            f"候補: {', '.join(rules)}。設定: {'、'.join(entry['path'] for entry in loaded) or 'なし'}。"
            "rules_profiles に追加してください"
        )
    for path in rule or ():
        require_text(path, "--rule")
    paths = [*(rules[chosen]["files"] if chosen is not None else ()), *(rule or ())]
    # Without touching the files: config list only shows where they are.
    paths = [os.path.abspath(Path(path).expanduser()) for path in paths]

    selected = values["genai_profile"]
    overrides = {key: options[key] for key in OVERRIDES if options.get(key) is not None}
    result = {
        **values,
        "connection": None,
        "genai_profiles": profiles,
        "rules_profiles": rules,
        "rules_files": list(dict.fromkeys(paths)),  # what this run sends
        "sources": {**sources, "genai_profiles": origins, "rules_profiles": rules_origins},
        "loaded": loaded,
        "schema_version": VERSION,
        "supported_schema_versions": SUPPORTED,
        "user_config": str(user),
    }
    if selected is None:
        if overrides:
            require_profile(result)
        return result
    if selected not in profiles:
        raise ConfigError(
            f"接続先 {selected!r} ({sources['genai_profile']}) は未定義です。"
            f"候補: {', '.join(profiles)}。設定: {[entry['path'] for entry in loaded]}。"
            f"genai_profiles に追加してください（config init で {user} を作成）"
        )
    result["connection"] = connection(selected, {**profiles[selected], **overrides})
    result["sources"]["connection"] = {
        **origins[selected],
        **{key: "--" + key.replace("_", "-") for key in overrides},
    }
    return result


def require_profile(settings):
    if settings["genai_profile"] is None:
        raise ConfigError(
            "使う接続先が決まっていません。文章を送る先を選び、--genai-profile で指定するか、"
            f"設定 {settings['user_config']} の genai_profile に書いてください（config init で作成）。"
            f"候補: {', '.join(settings['genai_profiles'])}"
        )
