"""A GenAI Bridge backend that answers in this process and never calls a real provider."""

import threading

from tkn_genai_bridge import ProcessDiagnostics, ProviderError
from tkn_genai_bridge.providers.base import ProviderResponse


class FakeBackend:
    """The model name chooses what happens. `calls` holds every (profile, request)."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.both = threading.Barrier(2, timeout=5)

    def generate(self, profile, request):
        draft = request.prompt.split("\n=====DRAFT=====\n")[1].split("=====END_DRAFT=====")[0]
        with self.lock:
            self.calls.append((profile, request))
            attempt = sum(request.prompt == sent.prompt for _, sent in self.calls)
        model = profile.model
        if model == "parallel":
            self.both.wait()
            # Swap two numbers. Comparing only the whole file would miss this.
            draft = draft.translate(str.maketrans("12", "21"))
        if model == "fatal":
            raise RuntimeError("続けられないエラー")
        if model == "timeout":
            raise ProviderError("provider timed out", code="timeout", submission_unknown=True)
        if model == "failure":
            error = ProviderError("provider exited with status 5", code="process_exit")
            error.process_diagnostics = ProcessDiagnostics(
                exit_code=5, stderr="private: login required", error_events="利用制限"
            )
            raise error
        if model == "malformed" or "失敗" in draft or (model == "retry" and attempt == 1):
            return ProviderResponse({"answer": "整えました"})
        if model == "empty":
            return ProviderResponse({"revised": " \n", "questions": []})
        if model == "copies" and "=====CONTEXT=====\n#" in request.prompt:
            draft += request.prompt.split("\n=====CONTEXT=====\n")[1].split("\n")[1] + "\n"
        if model == "changed":
            draft = draft.replace("123", "234")
        return ProviderResponse(
            {"revised": draft.replace("古い", "新しい"), "questions": ["読み手は誰？"]},
            response_model="\ud800" if model == "bad-name" else "fake-model-1",
        )
