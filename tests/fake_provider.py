"""A local subprocess that observes only the files and arguments sent to it."""

import json
import subprocess
import sys
import time
from pathlib import Path

model, folder, prompt, history = sys.argv[1:]
root = Path.cwd()
assert root == Path(folder)
assert sorted(p.name for p in root.iterdir()) == ["draft.md", "request.md"]
request = Path("request.md").read_text(encoding="utf-8")
inline = prompt.startswith("あなたは")
if inline:
    assert prompt.replace("\r\n", "\n") == request
    draft = request.split("\n=====DRAFT=====\n")[1].split("=====END_DRAFT=====")[0]
else:
    assert prompt == "依頼は request.md にある。読んで、そのとおりに答える。"
    draft = Path("draft.md").read_text(encoding="utf-8-sig")
log = Path(history) / root.name
with log.open("a", encoding="utf-8") as stream:
    stream.write(model + "\n")
if model == "parallel":
    peer = Path(history) / ("part01" if root.name == "part02" else "part02")
    end = time.monotonic() + 5
    while not peer.exists():
        if time.monotonic() >= end:
            sys.exit(3)
        time.sleep(0.025)
    # Swap two numbers. Comparing only the whole file would miss this.
    draft = draft.translate(str.maketrans("12", "21"))
if model == "timeout":
    time.sleep(10)
if model == "tree-timeout":
    # Inherit both pipes. A surviving child would keep communicate() blocked
    # and would write the second marker even if the caller abandoned the pipes.
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, sys, time; p = pathlib.Path(sys.argv[1]); "
                "p.write_bytes(b'started'); print('child ready', flush=True); "
                "time.sleep(1.6); p.write_bytes(b'survived'); time.sleep(5)"
            ),
            str(Path(history) / f"child-{len(log.read_bytes().splitlines())}"),
        ]
    )
    time.sleep(10)
if model == "log-retry" and ("再試行" in draft or "失敗" in draft):
    Path("provider.log").write_bytes(b"leftover")
    if "失敗" in draft or len(log.read_bytes().splitlines()) == 1:
        sys.exit(4)
if model == "modified":
    Path("request.md").write_bytes(b"changed")
    sys.exit(1)
if model == "failure":
    sys.stderr.buffer.write(b"hidden-prefix" + b"x" * 5000 + b"private: login required\n")
    sys.stdout.buffer.write(b"stdout-prefix" + b"y" * 5000 + "利用制限\n".encode())
    sys.exit(5)
if (
    model == "malformed"
    or "失敗" in draft
    or (model == "retry" and len(log.read_bytes().splitlines()) == 1)
):
    print("no answer")
    sys.exit()
if model == "changed":
    draft = draft.replace("123", "234")
output = "前置き\n=====REVISED=====\n" + draft.replace("古い", "新しい")
if not output.endswith("\n"):
    output += "\n"
output += "=====QUESTIONS=====\n読み手は誰？\n=====END=====\n"
if not inline:
    output = json.dumps({"body": output, "id": "session-" + root.name})
sys.stdout.buffer.write(output.encode())
