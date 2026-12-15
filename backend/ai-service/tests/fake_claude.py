"""녹화한 Claude 응답을 돌려주는 가짜 클라이언트 (비용 0). 받은 요청 인자를 calls에 남긴다."""

import json
from pathlib import Path
from types import SimpleNamespace

F = Path(__file__).parent / "fixtures" / "claude"


class FakeClaude:
    def __init__(self, name: str = "ok", error: Exception | None = None):
        self.name, self.error, self.calls = name, error, []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        d = json.loads((F / f"{self.name}.json").read_text(encoding="utf-8"))
        content = [SimpleNamespace(type="text", text=d["text"])] if d["text"] else []
        return SimpleNamespace(content=content, stop_reason=d["stop_reason"], usage=SimpleNamespace(**d["usage"]))
