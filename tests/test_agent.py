import sys

from crisis_oil.agent import EFFORT, MAX_TOKENS, MODEL, call_agent


def _recorded(**overrides):
    reply = {
        "text": '{"private_thought": {}}',
        "input_tokens": 120,
        "output_tokens": 45,
        "stop_reason": "end_turn",
        "request_id": "req_test_1",
    }
    reply.update(overrides)
    return lambda prompt: reply


def test_recorded_reply_returns_text_tokens_and_the_fixed_settings():
    call = call_agent("PROMPT", recorded=_recorded())
    assert call.text == '{"private_thought": {}}'
    assert (call.input_tokens, call.output_tokens) == (120, 45)
    assert call.stop_reason == "end_turn"
    assert call.request_id == "req_test_1"
    assert call.error is None
    assert (call.model, call.effort) == ("claude-haiku-5-5", "medium")
    assert (MODEL, EFFORT) == ("claude-haiku-5-5", "medium")


def test_the_prompt_reaches_the_recorded_source_exactly_once_and_unchanged():
    seen = []

    def recorded(prompt):
        seen.append(prompt)
        return _recorded()(prompt)

    call_agent("PROMPT", recorded=recorded)
    assert seen == ["PROMPT"]


def test_a_crash_is_an_infrastructure_error_with_no_second_call():
    attempts = []

    def recorded(prompt):
        attempts.append(prompt)
        raise ConnectionError("service down")

    call = call_agent("PROMPT", recorded=recorded)
    assert len(attempts) == 1
    assert call.error == "ConnectionError"
    assert call.text == ""


def test_the_error_record_never_carries_the_exception_message():
    def recorded(prompt):
        raise RuntimeError("bad header x-api-key: sk-ant-api03-" + "a" * 40)

    call = call_agent("PROMPT", recorded=recorded)
    assert "sk-ant" not in repr(call)


def test_recorded_mode_needs_no_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # makes `import anthropic` fail
    call = call_agent("PROMPT", recorded=_recorded())
    assert call.error is None


def test_live_path_without_a_key_is_an_infrastructure_error_before_any_import(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setitem(sys.modules, "anthropic", None)
    call = call_agent("PROMPT")
    assert call.error == "missing_api_key"


def test_a_crash_after_sending_is_billed_at_a_conservative_estimate():
    def recorded(prompt):
        raise ConnectionError("timed out")

    prompt = "P" * 500
    call = call_agent(prompt, recorded=recorded)
    assert call.tokens_estimated is True
    assert call.output_tokens == MAX_TOKENS          # the most the call could have produced
    assert call.input_tokens >= len(prompt) // 4     # never below the usual chars-per-token


def test_a_real_reply_carries_its_measured_tokens_not_an_estimate():
    assert call_agent("PROMPT", recorded=_recorded()).tokens_estimated is False


def test_nothing_sent_means_nothing_billed(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    call = call_agent("PROMPT")
    assert (call.input_tokens, call.output_tokens, call.tokens_estimated) == (0, 0, False)


# ---- the live request itself, seen through a fake SDK (no key, no network) ----------------

class _Block:
    type = "text"

    def __init__(self, text):
        self.text = text


class _Message:
    def __init__(self, blocks, stop_reason="end_turn", stop_details=None):
        self.content = blocks
        self.stop_reason = stop_reason
        self.stop_details = stop_details
        self.usage = type("U", (), {"input_tokens": 12, "output_tokens": len(blocks)})()
        self.id = "msg_fake"
        self._request_id = "req_fake"


def _fake_sdk(monkeypatch, message):
    sent = {}

    class Client:
        def __init__(self, **kwargs):
            sent["client"] = kwargs

        class messages:
            @staticmethod
            def create(**kwargs):
                sent["request"] = kwargs
                return message

    module = type(sys)("anthropic")
    module.Anthropic = Client
    monkeypatch.setitem(sys.modules, "anthropic", module)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    return sent


def test_the_live_request_carries_the_fixed_model_effort_and_token_cap(monkeypatch):
    sent = _fake_sdk(monkeypatch, _Message([_Block("hi")]))
    call = call_agent("PROMPT")
    assert sent["request"] == {
        "model": "claude-haiku-5-5", "max_tokens": MAX_TOKENS,
        "output_config": {"effort": "medium"}, "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": "PROMPT"}],
    }
    assert "temperature" not in sent["request"]
    assert sent["client"]["max_retries"] == 0
    assert (call.effort, call.text) == ("medium", "hi")


def test_a_diagnostic_call_may_leave_the_effort_setting_out_and_nothing_else(monkeypatch):
    sent = _fake_sdk(monkeypatch, _Message([_Block("hi")]))
    call = call_agent("PROMPT", effort=None)
    assert sent["request"] == {
        "model": "claude-haiku-5-5", "max_tokens": MAX_TOKENS, "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": "PROMPT"}],
    }
    assert call.effort == "none"


def test_the_call_keeps_what_the_response_held_besides_text(monkeypatch):
    _fake_sdk(monkeypatch, _Message([], stop_reason="refusal", stop_details={"category": "x"}))
    call = call_agent("PROMPT")
    assert call.stop_reason == "refusal" and call.text == ""
    assert "content_types=[]" in call.detail
    assert "category" in call.detail


def test_every_live_call_sends_thinking_disabled_unless_a_probe_overrides_it(monkeypatch):
    sent = _fake_sdk(monkeypatch, _Message([_Block("hi")]))
    call_agent("PROMPT")
    assert sent["request"]["thinking"] == {"type": "disabled"}
    assert sent["request"]["output_config"] == {"effort": "medium"}
    call_agent("PROMPT", thinking={"type": "adaptive"})
    assert sent["request"]["thinking"] == {"type": "adaptive"}
    call_agent("PROMPT", thinking=None)
    assert "thinking" not in sent["request"]
