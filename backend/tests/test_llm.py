import pytest

import llm as llm_module
from key_pool import KeyPool
from llm import FallbackChatModel


class Client:
    def __init__(self, name, error=None, log=None):
        self.name, self.error, self.log = name, error, log

    def invoke(self, messages):
        self.log.append(self.name)
        if self.error:
            raise self.error
        return f"reply from {self.name}"

    def bind_tools(self, tools):
        return self


def build(clients, log):
    pools = {"groq": KeyPool(["k1", "k2"])}
    cands = [{"provider": "groq", "model": "m", "key": k, "llm": c} for k, c in clients]
    return FallbackChatModel(cands, pools), pools


def test_falls_back_to_next_key_and_cools_down_the_limited_one():
    log = []
    model, pools = build([("k1", Client("c1", Exception("429 rate limit"), log)), ("k2", Client("c2", None, log))], log)

    assert model.invoke(["hi"]) == "reply from c2"
    assert log == ["c1", "c2"]

    log.clear()
    assert model.invoke(["again"]) == "reply from c2"   # k1 is cooling, so k2 goes first
    assert log == ["c2"]


def test_non_rate_limit_errors_fall_back_without_cooldown():
    log = []
    model, pools = build([("k1", Client("c1", ValueError("bad request"), log)), ("k2", Client("c2", None, log))], log)
    model.invoke(["x"])
    assert pools["groq"].ordered_keys()[0] == "k1"      # no cooldown for a non-rate-limit error


def test_raises_last_error_when_everything_fails():
    log = []
    model, _ = build([("k1", Client("c1", Exception("a"), log)), ("k2", Client("c2", Exception("b"), log))], log)
    with pytest.raises(Exception, match="b|a"):
        model.invoke(["x"])
    assert len(log) == 2


def test_no_candidates_gives_helpful_message():
    with pytest.raises(RuntimeError, match="GROQ_API_KEY_1"):
        FallbackChatModel([], {})


def test_build_llm_discovers_models_and_keys_from_env(monkeypatch):
    for var in list(llm_module.os.environ):
        if var.startswith(("GROQ_", "GEMINI_", "MISTRAL_")):
            monkeypatch.delenv(var)
    monkeypatch.setenv("GROQ_API_KEY_1", "a")
    monkeypatch.setenv("GROQ_API_KEY_2", "b")
    monkeypatch.setenv("GROQ_MODEL_1", "model-x")
    monkeypatch.setenv("GEMINI_MODEL_1", "no-key-so-skipped")
    monkeypatch.setattr(llm_module, "_make_client", lambda p, m, k: Client(f"{p}/{m}/{k}", None, []))

    built = llm_module.build_llm()
    assert [(c["provider"], c["model"], c["key"]) for c in built._candidates] == [
        ("groq", "model-x", "a"),
        ("groq", "model-x", "b"),
    ]


# ---- permanent failures: bad key / unknown model must not be retried forever ----

def test_invalid_key_is_disabled_for_good_and_not_retried():
    log = []
    model, _ = build(
        [("k1", Client("c1", Exception("Error code: 401 - Invalid API Key"), log)), ("k2", Client("c2", None, log))],
        log,
    )
    assert model.invoke(["x"]) == "reply from c2"
    log.clear()
    assert model.invoke(["y"]) == "reply from c2"
    assert log == ["c2"]          # c1 was never tried again


def test_unknown_model_404_is_disabled():
    log = []
    model, _ = build(
        [("k1", Client("c1", Exception("Error code: 404 - model_not_found"), log)), ("k2", Client("c2", None, log))],
        log,
    )
    model.invoke(["x"])
    log.clear()
    model.invoke(["y"])
    assert log == ["c2"]


def test_status_code_attribute_counts_as_permanent():
    class Err(Exception):
        status_code = 403

    log = []
    model, _ = build([("k1", Client("c1", Err("forbidden"), log)), ("k2", Client("c2", None, log))], log)
    model.invoke(["x"])
    log.clear()
    model.invoke(["y"])
    assert log == ["c2"]


def test_request_specific_400_is_not_treated_as_permanent():
    log = []
    model, _ = build(
        [
            ("k1", Client("c1", Exception("Error code: 400 - tool_use_failed: Tool choice is none"), log)),
            ("k2", Client("c2", None, log)),
        ],
        log,
    )
    model.invoke(["x"])
    log.clear()
    model.invoke(["y"])
    assert log == ["c1", "c2"]    # c1 is still tried first: the failure was about that one request


def test_disabled_state_is_shared_with_the_tool_bound_copy():
    log = []
    model, _ = build(
        [("k1", Client("c1", Exception("401 Invalid API Key"), log)), ("k2", Client("c2", None, log))], log
    )
    model.invoke(["x"])
    log.clear()
    model.bind_tools([]).invoke(["y"])
    assert log == ["c2"]


def test_all_disabled_gives_a_clear_error_pointing_at_env():
    log = []
    model, _ = build(
        [
            ("k1", Client("c1", Exception("401 Invalid API Key"), log)),
            ("k2", Client("c2", Exception("401 Invalid API Key"), log)),
        ],
        log,
    )
    with pytest.raises(Exception):
        model.invoke(["x"])       # first call reports the last real error
    with pytest.raises(RuntimeError, match=".env"):
        model.invoke(["y"])       # afterwards: nothing left to try, say how to fix it

# ---- rate limits: fail fast inside the SDK, wait deliberately in OUR code ----

class Flaky:
    """Fails with `error` for the first `fail_times` calls, then succeeds."""

    def __init__(self, name, error, fail_times, log):
        self.name, self.error, self.fail_times, self.log, self.calls = name, error, fail_times, log, 0

    def invoke(self, messages):
        self.log.append(self.name)
        self.calls += 1
        if self.calls <= self.fail_times:
            raise self.error
        return f"reply from {self.name}"

    def bind_tools(self, tools):
        return self


def test_clients_are_created_with_sdk_retries_turned_off():
    """The provider SDKs retry internally (Groq 2x, Gemini 6x, Mistral 5x), sleeping up to
    60s each time, which hides rate limits from the fallback. Fail fast instead."""
    pytest.importorskip("langchain_groq")
    client = llm_module._make_client("groq", "some-model", "some-key")
    assert client.max_retries == 0


def test_waits_and_retries_when_every_candidate_is_rate_limited(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: sleeps.append(s))
    log = []
    model, _ = build(
        [
            ("k1", Flaky("c1", Exception("429 rate limit"), 1, log)),
            ("k2", Flaky("c2", Exception("429 rate limit"), 1, log)),
        ],
        log,
    )
    assert model.invoke(["x"]).startswith("reply from")
    assert len(sleeps) == 1
    assert 1 <= sleeps[0] <= llm_module.MAX_WAIT_SECONDS


def test_gives_up_after_the_wait_rounds_are_used_up(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: sleeps.append(s))
    log = []
    model, _ = build(
        [("k1", Client("c1", Exception("429 rate limit"), log)), ("k2", Client("c2", Exception("429 rate limit"), log))],
        log,
    )
    with pytest.raises(Exception, match="429"):
        model.invoke(["x"])
    assert len(sleeps) == llm_module.MAX_WAIT_ROUNDS
    assert len(log) == 2 * (llm_module.MAX_WAIT_ROUNDS + 1)


def test_no_waiting_when_a_later_candidate_succeeds(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: sleeps.append(s))
    log = []
    model, _ = build(
        [("k1", Client("c1", Exception("429 rate limit"), log)), ("k2", Client("c2", None, log))], log
    )
    assert model.invoke(["x"]) == "reply from c2"
    assert sleeps == []


def test_no_waiting_for_errors_that_are_not_rate_limits(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: sleeps.append(s))
    log = []
    model, _ = build(
        [("k1", Client("c1", ValueError("bad request"), log)), ("k2", Client("c2", ValueError("bad request"), log))],
        log,
    )
    with pytest.raises(ValueError):
        model.invoke(["x"])
    assert sleeps == [] and len(log) == 2