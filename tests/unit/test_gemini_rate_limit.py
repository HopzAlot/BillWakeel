import pytest

from services import gemini


class FakeLLM:
    calls = 0

    def invoke(self, prompt):
        self.calls += 1
        return "ok"


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(gemini.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(gemini.settings, "gemini_rpm", 2)
    gemini._recent_calls.clear()
    yield now
    gemini._recent_calls.clear()


def test_calls_over_the_limit_are_refused_without_reaching_gemini(clock):
    llm = FakeLLM()
    gemini.invoke_with_retry(llm, "a")
    gemini.invoke_with_retry(llm, "b")

    with pytest.raises(gemini.GeminiError, match="rate limit"):
        gemini.invoke_with_retry(llm, "c")
    assert llm.calls == 2


def test_calls_are_allowed_again_after_a_minute(clock):
    llm = FakeLLM()
    gemini.invoke_with_retry(llm, "a")
    gemini.invoke_with_retry(llm, "b")
    clock[0] += 60

    assert gemini.invoke_with_retry(llm, "c") == "ok"


# ── Timeouts (SCRUM-41) ──────────────────────────────────────────────────
class TimeoutException(Exception):
    """Stands in for the HTTP library's timeout (matched by class name)."""


class ConnectTimeout(TimeoutException):
    pass


def test_a_timeout_is_retried_once_then_reported_as_a_gemini_error(monkeypatch):
    import services.gemini as gemini

    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    monkeypatch.setattr(gemini, "_reserve_call", lambda: None)
    calls = []

    class Llm:
        def invoke(self, prompt):
            calls.append(prompt)
            raise ConnectTimeout("handshake timed out")

    with pytest.raises(gemini.GeminiError, match="did not answer in time"):
        gemini.invoke_with_retry(Llm(), "hi")
    assert len(calls) == 2  # one try, one retry, no more


def test_a_timeout_that_clears_on_the_retry_succeeds(monkeypatch):
    import services.gemini as gemini

    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    monkeypatch.setattr(gemini, "_reserve_call", lambda: None)
    outcomes = [ConnectTimeout("slow"), "answer"]

    class Llm:
        def invoke(self, prompt):
            result = outcomes.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

    assert gemini.invoke_with_retry(Llm(), "hi") == "answer"


def test_an_unrelated_error_is_not_swallowed(monkeypatch):
    import services.gemini as gemini

    monkeypatch.setattr(gemini, "_reserve_call", lambda: None)

    class Llm:
        def invoke(self, prompt):
            raise KeyError("a bug, not a network problem")

    with pytest.raises(KeyError):
        gemini.invoke_with_retry(Llm(), "hi")


def test_the_client_is_built_with_a_timeout_and_no_hidden_retries(monkeypatch):
    import services.gemini as gemini

    seen = {}

    class Fake:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(gemini, "ChatGoogleGenerativeAI", Fake)
    monkeypatch.setattr(gemini.settings, "google_api_key", "test-key")
    gemini.get_llm()
    assert seen["timeout"] == gemini.settings.gemini_timeout_seconds > 0
    assert seen["max_retries"] == 0
