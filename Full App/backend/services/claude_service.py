"""
Claude (Anthropic Messages API) calls — the ONE copy.

Used by the Full App (`llm_service.py`) and both Streamlit apps
(`individual/IndividualStockApp.py`, `MultiStock/MultiStockApp.py`), which import
this module the same way they import `prompts.py`. Each caller owns its client
and alias -> model-id map (from models.json) and passes the system prompt with
NON_INTERACTIVE already appended, exactly as for the other providers.

Request shape (Claude 4.6+ / 5.x API):
  * streaming + get_final_message(): long analyses never hit the HTTP timeout, so
    max_tokens can be generous (thinking tokens count against it).
  * adaptive thinking + output_config.effort (budget_tokens / temperature are
    rejected on current models).
  * prompt caching: breakpoint on the system prompt (shared across every company
    in a batch run) + automatic breakpoint on the last block (corrective retries,
    follow-up turns and pause_turn continuations reuse the cached prefix).
  * server-side refusal fallbacks on the models that support them.
  * text = every `text` block joined (content[0] can be a thinking block).
"""

import json
import re

CLAUDE_ALIASES = ("claude-haiku", "claude-sonnet", "claude-opus")

# Depth of reasoning for every pipeline step (scoring is intelligence-sensitive).
CLAUDE_EFFORT = "high"
CLAUDE_MAX_TOKENS = 64000

# Models that accept the server-side `fallbacks` parameter (re-runs a refused
# request on a fallback model inside the same call).
_SERVER_FALLBACK_MODELS = {
    "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5",
    "claude-fable-5-2", "claude-fable-5-1",
}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Grounded search: web search + web fetch (fetch lets Claude open the transcript /
# investor-presentation PDFs the search turns up). Dynamic-filtering variants.
_SEARCH_TOOLS = [
    {
        "type": "web_search_20260318",
        "name": "web_search",
        # 20, not 10: CORONA Walk the Talk (2026-12-14) hit the 10-search cap and fell back
        # to secondary call summaries instead of full transcripts.
        "max_uses": 20,
        "user_location": {"type": "approximate", "country": "IN"},
    },
    {
        "type": "web_fetch_20260318",
        "name": "web_fetch",
        "max_uses": 5,
        "max_content_tokens": 30000,
    },
]
_MAX_PAUSE_CONTINUATIONS = 3

JSON_ONLY = (
    "\n\n**OUTPUT FORMAT (non-negotiable):** Respond with a single valid JSON value and nothing else — "
    "no markdown code fences, no commentary before or after it."
)
JSON_RETRY = (
    "Your previous reply was not valid JSON. Return ONLY the complete JSON now — "
    "no code fences, no commentary."
)


def _create(client, model_id, system, messages, **extra):
    """One streamed Messages request; returns the final Message."""
    params = dict(
        model=model_id,
        max_tokens=CLAUDE_MAX_TOKENS,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=messages,
        thinking={"type": "adaptive"},
        output_config={"effort": CLAUDE_EFFORT},
        cache_control={"type": "ephemeral"},
        **extra,
    )
    if model_id in _SERVER_FALLBACK_MODELS:
        # Installed SDK predates the `fallbacks` kwarg -> send it in the body.
        stream = client.beta.messages.stream(
            betas=[_FALLBACK_BETA], extra_body={"fallbacks": "default"}, **params
        )
    else:
        stream = client.messages.stream(**params)
    with stream as s:
        return s.get_final_message()


def _text(message) -> str:
    return "".join(b.text for b in message.content if getattr(b, "type", None) == "text")


def _check_refusal(message):
    if message.stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        raise ValueError(f"Claude declined the request (refusal, category={category}).")


def _as_params(content):
    """Response blocks -> request params, so a turn can be sent back unchanged."""
    return [b.to_dict() if hasattr(b, "to_dict") else b for b in content]


def claude_text(client, model_id, system, user_prompt, needs_followup=None, followup=None) -> str:
    """Plain completion. If `needs_followup(text)` (e.g. the reply is a clarification
    question), one more turn sends `followup` — same as the OpenAI 'proceed' turn."""
    messages = [{"role": "user", "content": user_prompt}]
    message = _create(client, model_id, system, messages)
    _check_refusal(message)
    text = _text(message)
    if needs_followup and followup and needs_followup(text):
        messages += [
            {"role": "assistant", "content": _as_params(message.content)},
            {"role": "user", "content": followup},
        ]
        message = _create(client, model_id, system, messages)
        _check_refusal(message)
        text = _text(message) or text
    if not text.strip():
        raise ValueError(f"Claude returned no text (stop_reason={message.stop_reason}).")
    return text


def _strip_fences(text: str) -> str:
    t = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.DOTALL)
    return m.group(1).strip() if m else t


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
        return True
    except (ValueError, TypeError):
        return False


def claude_json(client, model_id, system, user_prompt) -> str:
    """JSON-only reply (string), with one corrective turn if it doesn't parse.
    The pipeline JSON has no fixed schema, so this is instruction + validation,
    not constrained decoding."""
    text = claude_text(
        client, model_id, system + JSON_ONLY, user_prompt,
        needs_followup=lambda t: not _is_json(_strip_fences(t)), followup=JSON_RETRY,
    )
    return _strip_fences(text)


def _searched(message) -> bool:
    for b in message.content:
        t = getattr(b, "type", None)
        if t in ("web_search_tool_result", "web_fetch_tool_result"):
            return True
        if t == "server_tool_use" and getattr(b, "name", None) in ("web_search", "web_fetch"):
            return True
    stu = getattr(message.usage, "server_tool_use", None)
    return bool(stu and getattr(stu, "web_search_requests", 0))


def claude_search(client, model_id, system, user_prompt, is_complete, followup) -> str:
    """Search-grounded call with Claude's server-side web search / web fetch.

    Mirrors openai_llm_search: if the reply is not `is_complete` (no markdown
    table, a question, empty), one follow-up turn asks for the finished output.
    Not grounded or still unusable -> ValueError, so the caller's fallback
    (KPI calculation / LLM synthesis with disclaimer) runs instead of saving junk.
    """
    messages = [{"role": "user", "content": user_prompt}]
    searched = False

    def run():
        """One assistant turn, resuming pause_turn (server tool loop hit its
        iteration limit) by sending the partial turn back. Returns (blocks, text)
        for the whole turn."""
        nonlocal searched
        blocks, text = [], ""
        for _ in range(_MAX_PAUSE_CONTINUATIONS + 1):
            convo = messages + ([{"role": "assistant", "content": blocks}] if blocks else [])
            message = _create(client, model_id, system, convo, tools=_SEARCH_TOOLS)
            searched = searched or _searched(message)
            _check_refusal(message)
            blocks += _as_params(message.content)
            text += _text(message)
            if message.stop_reason != "pause_turn":
                break
        return blocks, text

    blocks, text = run()
    if not is_complete(text):
        messages += [
            {"role": "assistant", "content": blocks},
            {"role": "user", "content": followup},
        ]
        _, text = run()
    if not searched:
        raise ValueError("Claude response did not perform a web search (not grounded).")
    if not is_complete(text):
        raise ValueError("Claude web search returned no usable table (empty, questions, or incomplete output).")
    return text
