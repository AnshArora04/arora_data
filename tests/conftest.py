"""The fake SEC transport of the offline tests: no test sends a call to SEC."""
import pytest

from arora_data import _sec

UA = "Test Person test@example.com"


class Fake:
    """The SEC transport: each URL gets the next answer of its list, or 200 with the URL as the body."""

    def __init__(self):
        self.calls = []
        self.answers = {}
        self.waits = []

    def __call__(self, url, user_agent):
        self.calls.append((url, user_agent))
        queue = self.answers.get(url)
        answer = queue.pop(0) if queue else (200, {}, url.encode())
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def sec(monkeypatch, tmp_path):
    fake = Fake()

    async def sleep(seconds):
        fake.waits.append(seconds)

    monkeypatch.setenv(_sec.UA_ENV, UA)
    monkeypatch.setenv(_sec.CACHE_ENV, str(tmp_path / "cache"))
    monkeypatch.setattr(_sec, "_fetch", fake)
    monkeypatch.setattr(_sec, "_sleep", sleep)
    monkeypatch.setattr(_sec, "_slot_sleep", fake.waits.append)
    monkeypatch.setattr(_sec._gate, "next", 0.0)
    monkeypatch.setattr(_sec._gate, "blocked", None)
    return fake
