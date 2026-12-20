"""The one door to the model. Every match and crisis-generation call goes through call_agent.

No retry, ever: one call per action. A crash or service fault is returned as an error
code (the exception class name only, never its message, which could echo a header).
Recorded mode serves tests; the SDK is imported only on the live path.
"""

import os
from dataclasses import dataclass

MODEL = "claude-haiku-5-5"
EFFORT = "medium"
THINKING = {"type": "disabled"}  # fixed for every call (the rate probe refused least with it); change only before tag fp-predict
MAX_TOKENS = 2000  # output cap; a reply cut by it is a parse failure. Set before fp-predict.


@dataclass(frozen=True)
class AgentCall:
    text: str
    input_tokens: int
    output_tokens: int
    stop_reason: str
    request_id: str
    model: str = MODEL
    effort: str = EFFORT
    error: str | None = None
    tokens_estimated: bool = False
    detail: str = ""  # what the response held besides text (block types, stop details)


def _failed(error, prompt=None):
    """An error result. Once a request may have been sent (`prompt` given), the billed
    tokens are unknown, so charge the most the call could have cost: the prompt at one
    token per character (above any real tokenizer) and the full output cap. Undercounting
    could push the balance past the floor; overcounting only stops a little early."""
    if prompt is None:
        return AgentCall("", 0, 0, "", "", error=error)
    return AgentCall("", len(prompt), MAX_TOKENS, "", "", error=error, tokens_estimated=True)


def _from_reply(reply):
    return AgentCall(
        reply["text"],
        reply["input_tokens"],
        reply["output_tokens"],
        reply["stop_reason"],
        reply["request_id"],
        detail=reply.get("detail", ""),
    )


def _detail(message):
    types = [getattr(b, "type", "?") for b in message.content]
    return f"content_types={types}; stop_details={getattr(message, 'stop_details', None)!r}"


def _live(prompt, effort, thinking):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return _failed("missing_api_key")  # nothing sent, nothing billed
    try:
        import anthropic  # live path only
    except ImportError:
        return _failed("sdk_not_installed")  # nothing sent, nothing billed

    client = anthropic.Anthropic(api_key=key, max_retries=0)
    request = {"model": MODEL, "max_tokens": MAX_TOKENS,
               "messages": [{"role": "user", "content": prompt}]}
    if effort is not None:
        request["output_config"] = {"effort": effort}
    if thinking is not None:
        request["thinking"] = thinking
    message = client.messages.create(**request)
    text = "".join(b.text for b in message.content if getattr(b, "type", "") == "text")
    return AgentCall(
        text,
        message.usage.input_tokens,
        message.usage.output_tokens,
        message.stop_reason or "",
        getattr(message, "_request_id", None) or message.id,
        effort=effort or "none",
        detail=_detail(message),
    )


def call_agent(prompt, *, recorded=None, effort=EFFORT, thinking=THINKING):
    """Make exactly one call. `recorded(prompt)` returns a reply dict and replaces the API.
    `effort` and `thinking` are overridden by probes only (None leaves the setting out);
    every match and generation call uses the fixed defaults."""
    try:
        if recorded is not None:
            return _from_reply(recorded(prompt))
        return _live(prompt, effort, thinking)
    except Exception as exc:  # after the request may have left: tokens unknown
        return _failed(type(exc).__name__, prompt)
