"""Human and machine results on stdout, diagnostics on stderr."""

import json
import logging
import os
import sys

SUCCESS = 25


def color_enabled(stream) -> bool:
    if not stream.isatty() or "NO_COLOR" in os.environ or os.getenv("TERM") == "dumb":
        return False
    if os.name != "nt":
        return True
    import ctypes
    import msvcrt

    try:
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
        mode = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        return bool(ok and mode.value & 4)
    except (OSError, ValueError, AttributeError):
        return False


class Formatter(logging.Formatter):
    def __init__(self, color: bool):
        super().__init__("[%(levelname)s] %(message)s")
        self.color = color

    def format(self, record):
        text = super().format(record)
        if self.color and (record.levelno == SUCCESS or record.levelno >= logging.ERROR):
            code = 32 if record.levelno == SUCCESS else 31
            return f"\033[{code}m{text}\033[0m"
        return text


def logger(quiet=False, verbose=False) -> logging.Logger:
    logging.addLevelName(SUCCESS, "SUCCESS")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(Formatter(color_enabled(sys.stderr)))
    # GenAI Bridge warns, for example, about a temporary folder that it cannot remove.
    for name in ("tkn_genai_bridge", "japanese_clarify"):
        log = logging.getLogger(name)
        log.setLevel(logging.ERROR if quiet else logging.DEBUG if verbose else logging.INFO)
        log.propagate = False
        log.handlers.clear()
        log.addHandler(handler)
    return log


def display(value, key=""):
    if isinstance(value, dict) and value:
        for name, child in value.items():
            display(child, f"{key}.{name}" if key else name)
    elif isinstance(value, list) and value:
        for index, child in enumerate(value):
            display(child, f"{key}[{index}]")
    elif key == "content" and value:
        print(value, end="" if value.endswith("\n") else "\n")
    else:
        if isinstance(value, str):
            text = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in value)
        else:
            text = json.dumps(value)
        print(f"{key}={text}")


def output(result: dict, as_json: bool, log: logging.Logger) -> int:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        display(result)
    if result.get("errors"):
        for error in result["errors"]:
            log.error("%s", error)
        return 2
    if result.get("written"):
        log.log(SUCCESS, "書き込みました: %s", result["path"])
    if result.get("status") == "review":
        log.warning("確認が必要です")
    elif result.get("status") == "ok":
        log.log(SUCCESS, "完了しました")
    return 0
