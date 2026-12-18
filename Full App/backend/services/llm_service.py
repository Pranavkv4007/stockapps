"""
Central LLM abstraction layer.
Replaces Streamlit-cached clients with lazy singletons.
"""

import os
import re
import json
import hashlib

from backend.services.prompts import NON_INTERACTIVE
from backend.services.claude_service import CLAUDE_ALIASES, claude_text, claude_json, claude_search
from backend.config import OPENAI_MODEL, GPT4O, GEMINI_MODEL, CLAUDE_HAIKU, CLAUDE_SONNET, CLAUDE_OPUS, GEMINI_FLASH_LITE, GEMINI_FLASH, GEMINI_PRO, MODEL_IDS

# Lazy singletons
_openai_client = None
_gemini_client = None
_claude_client = None


def get_openai_client():
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        # SDK default is 2 retries (exponential backoff on 408/409/429/5xx); one more for long pipeline runs.
        _openai_client = OpenAI(api_key=api_key, max_retries=3)
    return _openai_client


def get_gemini_client():
    global _gemini_client
    if _gemini_client is None:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return None
        from google import genai
        from google.genai import types
        # google-genai never retries by default (retry_options=None); retry transient 429/5xx
        # so a rate-limit blip doesn't push a step into its fallback path.
        _gemini_client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=4)),
        )
    return _gemini_client


def _cache_key(system_text: str) -> str:
    """Stable OpenAI prompt_cache_key per system prompt: routes requests sharing that
    prefix to the same prompt cache (routing metadata only — model input unchanged)."""
    return "appslink-" + hashlib.sha1((system_text or "").encode("utf-8")).hexdigest()[:16]


def _gemini_text(response) -> str:
    """All text parts of the first candidate (thought parts excluded). The previous
    parts[0] access dropped any text after the first part."""
    text = response.text
    if text is None:
        raise ValueError("Gemini returned no text.")
    return text


# Exact alias -> model-id mappings previously inlined in llm() / llm_json().
# NOTE: "gemini" -> GEMINI_MODEL here, unlike resolve_gemini_model_id ("gemini" -> GEMINI_FLASH).
_GEMINI_IDS = {
    "gemini-flash-lite": GEMINI_FLASH_LITE,
    "gemini-flash": GEMINI_FLASH,
    "gemini-pro": GEMINI_PRO,
}


def get_claude_client():
    global _claude_client
    if _claude_client is None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            return None
        import anthropic
        # SDK default is 2 retries; one more for long pipeline runs (same as OpenAI).
        _claude_client = anthropic.Anthropic(api_key=api_key, max_retries=3)
    return _claude_client


def _claude(model_name):
    """(client, model_id) for a Claude alias."""
    claude_client = get_claude_client()
    if claude_client is None:
        raise ValueError("ANTHROPIC_API_KEY is not set.")
    return claude_client, {
        "claude-haiku": CLAUDE_HAIKU,
        "claude-sonnet": CLAUDE_SONNET,
        "claude-opus": CLAUDE_OPUS,
    }[model_name]


# ── Non-interactive guard (all providers) ───────────────────────────────────
# Chat models ask clarifying questions ("Standalone or consolidated? Once you
# confirm I will...") or end with "If you want, I can...". In a batch pipeline
# nobody answers, so the question itself gets saved as the analysis. Every LLM
# call (OpenAI, Gemini, Claude) appends NON_INTERACTIVE (prompts/shared/
# NON_INTERACTIVE.md) to its system prompt, and an OpenAI reply that is still a
# clarification request gets one automatic "proceed" turn.
OPENAI_PROCEED_FOLLOWUP = (
    "There is no human available to answer questions — this is an automated pipeline. "
    "Proceed NOW using the most reasonable defaults (consolidated financials, the output format "
    "originally specified, the weights and rules already given) and deliver the complete final "
    "output exactly as originally requested. Do not ask any further questions."
)

_CLARIFICATION_RE = re.compile(
    r"once you confirm|before I (?:run|proceed|start|begin)|I can proceed once|"
    r"please (?:reply|confirm|authori[sz]e)|would you like me to|which would you prefer|"
    r"I'?ll proceed and produce|which of (?:those|these|the \w+) would you like",
    re.IGNORECASE,
)
_MD_TABLE_RE = re.compile(r"\|\s*:?-{3,}")


def is_clarification_request(text) -> bool:
    """True if an LLM reply is asking the user something instead of doing the task."""
    return bool(text) and bool(_CLARIFICATION_RE.search(text))


def _openai_chat(model_id, messages, **kwargs):
    """chat.completions with one automatic 'proceed' turn if the model asks questions."""
    openai_client = get_openai_client()
    if openai_client is None:
        raise ValueError("OPENAI_API_KEY is not set.")
    kwargs.setdefault("prompt_cache_key", _cache_key(messages[0]["content"]))
    response = openai_client.chat.completions.create(model=model_id, messages=messages, **kwargs)
    text = response.choices[0].message.content
    if not (text or "").strip():
        # Reasoning models occasionally return an empty message — ask again once.
        response = openai_client.chat.completions.create(model=model_id, messages=messages, **kwargs)
        text = response.choices[0].message.content
    if is_clarification_request(text):
        response = openai_client.chat.completions.create(
            model=model_id,
            messages=messages + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": OPENAI_PROCEED_FOLLOWUP},
            ],
            **kwargs,
        )
        text = response.choices[0].message.content
    return text


def resolve_gemini_model_id(model_name: str) -> str:
    """Resolve a model alias to its actual Gemini model ID."""
    return (
        GEMINI_FLASH_LITE if model_name == "gemini-flash-lite" else
        GEMINI_FLASH if model_name in ("gemini-flash", "gemini") else
        GEMINI_PRO if model_name == "gemini-pro" else
        GEMINI_MODEL
    )


def build_prompt(system_prompt, user_prompt, model_name):
    if model_name == "gemini":
        return f"{system_prompt}{NON_INTERACTIVE}\n\n{user_prompt}"
    elif model_name in ("openai", "gpt4o"):
        return [
            {"role": "system", "content": system_prompt + NON_INTERACTIVE},
            {"role": "user", "content": user_prompt},
        ]
    return None


def llm(system_prompt, user_prompt, model_name):
    match model_name:
        case "gemini" | "gemini-flash-lite" | "gemini-flash" | "gemini-pro":
            gemini_client = get_gemini_client()
            if gemini_client is None:
                raise ValueError("GOOGLE_API_KEY is not set.")
            prompts = build_prompt(system_prompt, user_prompt, "gemini")
            model_id = _GEMINI_IDS.get(model_name, GEMINI_MODEL)
            response = gemini_client.models.generate_content(
                model=model_id,
                contents=[{"role": "user", "parts": [{"text": prompts}]}],
            )
            return _gemini_text(response)
        case "openai":
            prompts = build_prompt(system_prompt, user_prompt, "openai")
            return _openai_chat(OPENAI_MODEL, prompts)
        case "gpt4o":
            prompts = build_prompt(system_prompt, user_prompt, "openai")
            return _openai_chat(GPT4O, prompts)
        case "claude-haiku" | "claude-sonnet" | "claude-opus":
            claude_client, claude_model = _claude(model_name)
            return claude_text(
                claude_client, claude_model, system_prompt + NON_INTERACTIVE, user_prompt,
                needs_followup=is_clarification_request, followup=OPENAI_PROCEED_FOLLOWUP,
            )
        case _:
            return "Unknown model"


def llm_json(system_prompt, user_prompt, model_name="gemini-flash"):
    """Call LLM with enforced JSON output. Supports Gemini (default), OpenAI and Claude."""
    if model_name in CLAUDE_ALIASES:
        claude_client, claude_model = _claude(model_name)
        return claude_json(claude_client, claude_model, system_prompt + NON_INTERACTIVE, user_prompt)
    if model_name in ("gemini", "gemini-flash-lite", "gemini-flash", "gemini-pro"):
        from google.genai import types
        gemini_client = get_gemini_client()
        if gemini_client is None:
            raise ValueError("GOOGLE_API_KEY is not set.")
        model_id = _GEMINI_IDS.get(model_name, GEMINI_MODEL)
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            system_instruction=system_prompt + NON_INTERACTIVE,
        )
        response = gemini_client.models.generate_content(
            model=model_id,
            contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
            config=config,
        )
        return _gemini_text(response)
    else:
        openai_client = get_openai_client()
        if openai_client is None:
            raise ValueError("OPENAI_API_KEY is not set.")
        model_id = GPT4O if model_name == "gpt4o" else OPENAI_MODEL
        return _openai_chat(
            model_id,
            build_prompt(system_prompt, user_prompt, "openai"),
            response_format={"type": "json_object"},
        )


def gemini_llm_kpi(system_prompt, user_prompt, company_name, model_name=None):
    """Gemini Search with grounding tool. Uses model_name if provided, else GEMINI_MODEL."""
    from google.genai import types

    gemini_client = get_gemini_client()
    if gemini_client is None:
        raise ValueError("GOOGLE_API_KEY is not set.")

    model_id = resolve_gemini_model_id(model_name) if model_name else GEMINI_MODEL

    grounding_tool = types.Tool(google_search=types.GoogleSearch())
    config = types.GenerateContentConfig(
        tools=[grounding_tool], system_instruction=system_prompt + NON_INTERACTIVE
    )
    contents = [
        types.Content(role="user", parts=[types.Part(text=user_prompt)])
    ]
    response = gemini_client.models.generate_content(
        model=model_id, contents=contents, config=config
    )
    return _gemini_text(response)


OPENAI_SEARCH_ALIASES = ("openai", "gpt4o")


def openai_llm_search(system_prompt, user_prompt, model_name="openai"):
    """OpenAI Responses API with the built-in web_search tool.

    The first turn is forced to search (tool_choice="required") with India-located,
    high-context results. If the reply is a question, is empty, or lacks the markdown
    table every search step requires, one follow-up turn on the same response chain
    asks for the finished output. Still unusable -> ValueError, so the caller's
    fallback (KPI calculation / LLM synthesis) runs instead of saving junk.
    """
    openai_client = get_openai_client()
    if openai_client is None:
        raise ValueError("OPENAI_API_KEY is not set.")

    model_id = GPT4O if model_name == "gpt4o" else OPENAI_MODEL
    instructions = system_prompt + NON_INTERACTIVE
    tools = [{
        "type": "web_search",
        "search_context_size": "high",
        "user_location": {"type": "approximate", "country": "IN"},
    }]
    cache_key = _cache_key(instructions)
    response = openai_client.responses.create(
        model=model_id,
        instructions=instructions,
        input=user_prompt,
        tools=tools,
        tool_choice="required",
        prompt_cache_key=cache_key,
    )
    searched = any(item.type == "web_search_call" for item in response.output)
    text = response.output_text or ""
    if not is_complete_search_output(text):
        response = openai_client.responses.create(
            model=model_id,
            instructions=instructions,
            previous_response_id=response.id,
            input=OPENAI_PROCEED_FOLLOWUP + " The output MUST include the markdown table(s) specified in the original request.",
            tools=tools,
            prompt_cache_key=cache_key,
        )
        searched = searched or any(item.type == "web_search_call" for item in response.output)
        text = response.output_text or ""
    if not searched:
        raise ValueError("OpenAI response did not perform a web search (not grounded).")
    if not is_complete_search_output(text):
        raise ValueError("OpenAI web search returned no usable table (empty, questions, or incomplete output).")
    return text


def is_complete_search_output(text) -> bool:
    """Search steps (KPI values, Walk the Talk) must return a markdown table and no blocking question."""
    if not text or not text.strip() or not _MD_TABLE_RE.search(text):
        return False
    return not (is_clarification_request(text) and len(text) < 3000)


def claude_llm_search(system_prompt, user_prompt, model_name="claude-sonnet"):
    """Claude server-side web search / web fetch (see claude_service.claude_search)."""
    claude_client, claude_model = _claude(model_name)
    return claude_search(
        claude_client, claude_model, system_prompt + NON_INTERACTIVE, user_prompt,
        is_complete=is_complete_search_output,
        followup=OPENAI_PROCEED_FOLLOWUP + " The output MUST include the markdown table(s) specified in the original request.",
    )


def web_search_llm(system_prompt, user_prompt, company_name, model_name):
    """Search-grounded call: OpenAI web search for openai aliases, Claude web search for
    claude aliases, else Gemini Google Search."""
    if model_name in OPENAI_SEARCH_ALIASES:
        return openai_llm_search(system_prompt, user_prompt, model_name)
    if model_name in CLAUDE_ALIASES:
        return claude_llm_search(system_prompt, user_prompt, model_name)
    return gemini_llm_kpi(system_prompt, user_prompt, company_name, model_name)


# ── Output checks for the unattended chain ──────────────────────────────────
# Each step's output feeds the next with no human in between, so Steps 5 and 7
# verify the reply contains the score line the dashboards extract; if not, the
# step is re-asked once with an explicit correction.
_OVERALL_SCORE_RE = re.compile(r"overall\s+score[^0-9\n]{0,40}\d{1,3}", re.IGNORECASE)
_FINAL_CRED_RE = re.compile(r"credibility\s+score[^0-9\n]{0,80}\d{1,3}(?:\.\d+)?\s*/\s*100", re.IGNORECASE)
_FINAL_CRED_NA_RE = re.compile(r"final\s+credibility\s+score:?\**\s*N/A", re.IGNORECASE)

FIX_OVERALL_SCORE = (
    "\n\n**CORRECTION (your previous attempt was unusable):** it was empty, asked a question, "
    "or omitted the required 'OVERALL SCORE: X/100' line and 5-row scoring table. Deliver the "
    "complete analysis now in the required output format, starting with OVERALL SCORE: X/100."
)
FIX_CREDIBILITY_SCORE = (
    "\n\n**CORRECTION (your previous attempt was unusable):** it was empty, asked a question, "
    "or did not end with '**Final Credibility Score: X/100**'. Follow rule 7, FINAL SCORE LINE (no explicit guidance at all "
    "→ end with '**Final Credibility Score: N/A (no explicit guidance)**'), use the fixed time-decay weights from Step B, "
    "and deliver the complete analysis ending with that exact line."
)

FIX_WALKTHETALK = (
    "\n\n**CORRECTION (your previous attempt was unusable):** it was empty, asked a question, "
    "or omitted the required Year/Period | Management Guidance | Actual Outcome | Indicator table. "
    "Deliver the complete table and assessment now."
)

def has_overall_score(text) -> bool:
    return bool(text) and not is_clarification_request(text[:1500]) and bool(_OVERALL_SCORE_RE.search(text))


def has_credibility_score(text) -> bool:
    return bool(text) and bool(_FINAL_CRED_RE.search(text) or _FINAL_CRED_NA_RE.search(text))


def llm_checked(system_prompt, user_prompt, model_name, check, fix_note):
    """llm() with one corrective retry when the output fails `check`."""
    result = llm(system_prompt, user_prompt, model_name)
    if check(result):
        return result
    retry = llm(system_prompt, user_prompt + fix_note, model_name)
    return retry if (check(retry) or not result) else result


def llm_structured_json(system_prompt, user_prompt, model_name):
    """Step 2: OpenAI aliases use JSON mode, Claude aliases JSON-only + parse check
    (always parseable); other providers use llm()."""
    if model_name in CLAUDE_ALIASES:
        return llm_json(system_prompt, user_prompt, model_name)
    if model_name in ("openai", "gpt4o"):
        model_id = GPT4O if model_name == "gpt4o" else OPENAI_MODEL
        return _openai_chat(
            model_id,
            build_prompt(system_prompt, user_prompt, "openai"),
            response_format={"type": "json_object"},
        )
    return llm(system_prompt, user_prompt, model_name)


def clean_and_parse_json(llm_output):
    cleaned = llm_output.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip().strip("'").strip('"')
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None


def clean_text_for_llm(text):
    text = re.sub(r"\[cite:.*?\]", "", text)
    text = re.sub(r"[🔴🟢🟡🔵⚪⚫🟠🟣🟤✅❌⭐]", "", text)
    text = re.sub(r"\n\s*:[-:|\s]+\n", "\n", text)
    lines = text.split("\n")
    cleaned_lines = []
    for line in lines:
        if "|" in line:
            cells = line.split("|")
            # 2000, not 500: real Walk-the-Talk guidance cells reach ~850 chars (initial + revised guidance);
            # a 500 cap silently dropped whole year rows (e.g. Genus FY22/FY23) before Step 7 scoring.
            if any(len(cell.strip()) > 2000 for cell in cells):
                continue
        cleaned_lines.append(line)
    text = "\n".join(cleaned_lines)
    text = re.sub(r"#{4,}", "###", text)
    text = re.sub(r" +", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [line.strip() for line in text.split("\n")]
    text = "\n".join(lines)
    return text.strip()


ALL_STATUS_MODELS = ["openai", "gpt4o", "gemini", "gemini-flash-lite", "gemini-flash", "gemini-pro", "claude-haiku", "claude-sonnet", "claude-opus"]


def check_api_status(model_keys=None):
    """Test connectivity to the given model aliases (default: all)."""
    test_sp = "You are an AI assistant"
    test_up = "Respond with your model name only"
    results = {}
    keys = [k for k in ALL_STATUS_MODELS if k in model_keys] if model_keys else ALL_STATUS_MODELS
    for model_key in keys:
        model_label = f"{model_key} ({MODEL_IDS.get(model_key, '?')})"
        try:
            llm(test_sp, test_up, model_key)
            results[model_label] = {"ok": True, "error": None}
        except Exception as e:
            results[model_label] = {"ok": False, "error": str(e)}
    return results
