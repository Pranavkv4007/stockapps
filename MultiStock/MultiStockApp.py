"""
Streamlit app for analysing a user-defined SET of stocks (arbitrary Screener.in
company links, not a single sector) through the same 8-step pipeline as
individual/IndividualStockApp.py, then producing a comparative ranking across
the set. See MultiStock/CLAUDE.md for architecture notes.
"""

# ============================================================================
# Section 0 - Imports & Config
# ============================================================================
import streamlit as st
import os
import re
import csv
import json
import time
import hashlib
import requests
import pandas as pd
from datetime import datetime
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), override=True)

st.set_page_config(
    page_title="Multi-Stock Set Analysis",
    page_icon="🗂️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Base paths derived from this file's location
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
SECTOR_DIR = os.path.join(PROJECT_ROOT, "Sector")
INDIVIDUAL_STOCKS_DIR = os.path.join(PROJECT_ROOT, "Individual_Stocks")
STOCK_SETS_DIR = os.path.join(PROJECT_ROOT, "Stock_Sets")
os.makedirs(INDIVIDUAL_STOCKS_DIR, exist_ok=True)
os.makedirs(STOCK_SETS_DIR, exist_ok=True)

# Model constants — loaded from models.json at project root
with open(os.path.join(PROJECT_ROOT, "models.json")) as _f:
    _MODELS_CFG = json.load(_f)
OPENAI_MODEL = _MODELS_CFG["models"]["openai"]
GPT4O = _MODELS_CFG["models"]["gpt4o"]
GEMINI_MODEL = _MODELS_CFG["models"]["gemini"]
CLAUDE_HAIKU = _MODELS_CFG["models"]["claude-haiku"]
CLAUDE_SONNET = _MODELS_CFG["models"]["claude-sonnet"]
CLAUDE_OPUS = _MODELS_CFG["models"]["claude-opus"]
GEMINI_FLASH_LITE = _MODELS_CFG["models"]["gemini-flash-lite"]
GEMINI_FLASH = _MODELS_CFG["models"]["gemini-flash"]
GEMINI_PRO = _MODELS_CFG["models"]["gemini-pro"]
MODEL_OPTIONS = _MODELS_CFG["model_options"]

# Safety limits — new to this app; not a change to any existing repo-wide cap.
# Each company costs roughly as much as one individual-app run (~7-9 LLM/search
# calls), so the default cap keeps a full-set run in the same order of
# magnitude as the sector pipeline's 100-call guard.
MAX_COMPANIES_DEFAULT = 15
MAX_COMPANIES_HARD_CAP = 30


@st.cache_resource
def get_openai_client():
    from openai import OpenAI

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    # SDK default is 2 retries (backoff on 408/409/429/5xx); one more for long pipeline runs.
    return OpenAI(api_key=api_key, max_retries=3)


@st.cache_resource
def get_gemini_client():
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return None
    from google import genai
    from google.genai import types

    # google-genai never retries by default (retry_options=None); retry transient 429/5xx
    # so a rate-limit blip doesn't push a step into its fallback path.
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=4)),
    )


def _cache_key(system_text):
    """Stable OpenAI prompt_cache_key per system prompt: routes requests sharing that
    prefix to the same prompt cache (routing metadata only — model input unchanged)."""
    return "appslink-" + hashlib.sha1((system_text or "").encode("utf-8")).hexdigest()[:16]


def _gemini_text(response):
    """All text parts of the first candidate (thought parts excluded). The previous
    parts[0] access dropped any text after the first part."""
    text = response.text
    if text is None:
        raise ValueError("Gemini returned no text.")
    return text


@st.cache_resource
def get_claude_client():
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    import anthropic

    return anthropic.Anthropic(api_key=api_key, max_retries=3)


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


def resolve_gemini_model_id(model_name):
    """Resolve a model alias to its actual Gemini model ID."""
    return (
        GEMINI_FLASH_LITE if model_name == "gemini-flash-lite" else
        GEMINI_FLASH if model_name in ("gemini-flash", "gemini") else
        GEMINI_PRO if model_name == "gemini-pro" else
        GEMINI_MODEL
    )


# ============================================================================
# Section 1 - Utility Functions
# Copied verbatim from individual/IndividualStockApp.py (Law #1, root
# CLAUDE.md). Do NOT "simplify" these — sync any change back to that file too.
# ============================================================================

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"
}


class Website:
    """Utility class to represent a scraped webpage."""

    def __init__(self, url):
        self.url = url
        response = requests.get(self.url, headers=HEADERS)
        self.body = response.content
        soup = BeautifulSoup(self.body, "html.parser")
        self.title = soup.title.string if soup.title else "No title found"
        if soup.body:
            for irrelevant in soup.body(["script", "style", "img", "input"]):
                irrelevant.decompose()
            self.text = soup.body.get_text(separator="\n", strip=True)
        else:
            self.text = ""
        links = [link.get("href") for link in soup.find_all("a")]
        self.links = [link for link in links if link]

    def get_title(self):
        match = re.search(r"\n\s*(.*?)\n\s*- Screener", self.title)
        if match:
            return match.group(1).strip()
        return self.title

    def get_company_name(self):
        return self.title.split(" share price")[0]


def add_log(msg):
    """Append a timestamped log entry to session state."""
    ts = datetime.now().strftime("%H:%M:%S")
    st.session_state.logs.append(f"[{ts}] {msg}")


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



def build_prompt(system_prompt, user_prompt, model_name):
    if model_name == "gemini":
        return f"{system_prompt}{NON_INTERACTIVE}\n\n{user_prompt}"
    elif model_name in ("openai", "gpt4o"):
        return [
            {"role": "system", "content": system_prompt + NON_INTERACTIVE},
            {"role": "user", "content": user_prompt},
        ]
    else:
        return None


def llm(system_prompt, user_prompt, model_name):
    match model_name:
        case "gemini" | "gemini-flash-lite" | "gemini-flash" | "gemini-pro":
            gemini_client = get_gemini_client()
            if gemini_client is None:
                raise ValueError("GOOGLE_API_KEY is not set.")
            prompts = build_prompt(system_prompt, user_prompt, "gemini")
            model_id = resolve_gemini_model_id(model_name)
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


def get_subsector_details(url):
    screener_links = []
    site = Website(url)
    for link in site.links:
        if link.startswith("/market/"):
            screener_links.append("https://www.screener.in" + link)
    return screener_links


# Since ~2026-12-07 screener.in market-page titles read
# "Top X Companies in India - List by Market Cap & PE"; Sector/ folders have
# always been "X Companies". Strip that wrapper so pipelines keep writing to
# (and caching from) the same folder, and replace path-unsafe characters
# ("2/3 Wheelers", "E-Retail/ E-Commerce") so a "/" never creates nested folders.
_SECTOR_TITLE_SUFFIX = re.compile(r"\s+in India\s*-\s*List by Market Cap.*$", re.IGNORECASE)


def clean_sector_title(title):
    """Normalize a screener.in market/sector page title to its Sector/ folder name."""
    t = (title or "").strip().split("\n")[0].strip()
    if _SECTOR_TITLE_SUFFIX.search(t):
        t = _SECTOR_TITLE_SUFFIX.sub("", t)
        if t.startswith("Top "):
            t = t[4:]
    t = re.sub(r'[<>:"/\\|?*;]', "_", t).strip()
    return t or "Unknown"


def get_sector_names(company_links):
    if len(company_links) < 2:
        raise ValueError(f"Expected at least 2 market links, got {len(company_links)}")
    sector_titles = []
    for link in company_links[-2:]:
        site = Website(link)
        time.sleep(1)
        title = clean_sector_title(site.title)
        sector_titles.append(title)
    return sector_titles[0], sector_titles[1]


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
    except json.JSONDecodeError as e:
        add_log(f"JSON parsing error: {e}")
        return None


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

WEB_SEARCH_SYSTEM = (
    "You are a financial research analyst with live web search access. "
    "Your job is to search for actual earnings call transcripts, investor presentations, "
    "and official financial filings to find real management guidance and outcomes. "
    "Always prefer data you find via search over anything in your training data. "
    "Do not add training-data disclaimers — you are search-grounded."
)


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
        claude_client, claude_model = _claude(model_name)
        return claude_json(claude_client, claude_model, system_prompt + NON_INTERACTIVE, user_prompt)
    if model_name in ("openai", "gpt4o"):
        model_id = GPT4O if model_name == "gpt4o" else OPENAI_MODEL
        return _openai_chat(
            model_id,
            build_prompt(system_prompt, user_prompt, "openai"),
            response_format={"type": "json_object"},
        )
    return llm(system_prompt, user_prompt, model_name)


def walkthetalk_gemini_search(company_name, model_name, screener_url=None, annual_actuals=None):
    """Walk the Talk via Gemini Google Search grounding."""
    from google.genai import types

    gemini_client = get_gemini_client()
    grounding_tool = types.Tool(google_search=types.GoogleSearch())
    config = types.GenerateContentConfig(
        tools=[grounding_tool],
        system_instruction=WEB_SEARCH_SYSTEM + NON_INTERACTIVE,
    )
    contents = [
        types.Content(role="user", parts=[types.Part(text=user_prompt_walkthetalk_search(
            company_name, screener_url, annual_actuals
        ))])
    ]
    model_id = resolve_gemini_model_id(model_name)
    response = gemini_client.models.generate_content(model=model_id, contents=contents, config=config)
    return _gemini_text(response)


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


# -- Score extraction & tier/signal classification — EXACT copy from
# Full App/backend/services/individual_service.py (itself ported from
# Individualscoreapp.py). Trap #2 in root CLAUDE.md: never simplify these
# regexes; append new passes only, at the end. --


def extract_overall_score(file_path):
    """Extract Overall Score from a financial analysis txt file.
    Handles multiple LLM output formats:
      - '## Overall Score: 78 / 100'
      - '# 1. Overall Financial Health Score: **84 / 100**'
      - '"score": 85,'  or '"Overall Score": 80,'
      - '| **Total** | 100% | **78** |'
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Pass 1: Lines containing "overall score" with N/100
        for line in content.split("\n"):
            if "overall score" in line.lower() or "overall financial health score" in line.lower():
                match = re.search(r"(\d+)\s*/\s*100", line)
                if match:
                    return int(match.group(1))

        # Pass 2: JSON-style "score": 85 or "Overall Score": 80 (near top of file)
        # Only check first 30 lines to avoid picking up sub-scores
        top_lines = "\n".join(content.split("\n")[:30])
        match = re.search(r'"(?:score|Overall Score)"\s*:\s*(\d+)', top_lines)
        if match:
            score = int(match.group(1))
            if 0 <= score <= 100:
                return score

        # Pass 3: Table composite row like '| **Overall Composite Score** | 100% | - | **85** |'
        match = re.search(
            r"overall composite score.*?\*\*(\d+)\*\*", content, re.IGNORECASE
        )
        if match:
            return int(match.group(1))

        # Pass 4: '| **Total** | 100% | **78** |'
        match = re.search(
            r"\|\s*\*{0,2}Total\*{0,2}\s*\|.*?\*{0,2}(\d+)\*{0,2}\s*\|",
            content, re.IGNORECASE,
        )
        if match:
            score = int(match.group(1))
            if 0 < score <= 100:
                return score

        return None
    except Exception:
        return None


def extract_credibility_score(file_path):
    """Extract credibility score from a concall_score txt file.
    Handles multiple LLM output formats."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Step 7 rule 8: explicit "Final Credibility Score: N/A" = no explicit guidance -> no score
        if re.search(r"final\s+credibility\s+score:?\**\s*N/A", content, re.IGNORECASE):
            return None

        patterns = [
            # "credibility score: 55 / 100" or "credibility score: 55/100"
            r"credibility score[:\s*|]+\*{0,2}\s*(?:dYY.|dYY.|dY..?)?\s*\*{0,2}\s*(\d+(?:\.\d+)?)\s*/\s*100",
            # "credibility score: 55 (..." or "credibility score: 55\n"
            r"credibility score[:\s*|]+\*{0,2}\s*(?:dYY.|dYY.|dY..?)?\s*\*{0,2}\s*(\d+(?:\.\d+)?)\s*(?:\(|$|\s)",
            # Prose "of"/"is" form: "Overall Credibility Score of 36.15/100", "score of **7 out of 100**".
            # Must run BEFORE the table pass, which otherwise grabs an unrelated sub-metric cell.
            r"credibility score\s+(?:of|is|was|=)\s*:?\s*\*{0,2}\s*(\d+(?:\.\d+)?)\s*(?:/|out of)\s*100",
            # Table format with pipes: "| **55 (Moderate)**"
            r"\|\s*\*{0,2}\s*(\d+(?:\.\d+)?)\s*(?:\(|\|)",
            # Parenthetical qualifier (OpenAI): "credibility score (FY20–FY25, time-decay adjusted): 84.3 / 100"
            r"credibility score\s*\([^)\n]{0,120}\)\s*[:=\-–—]?\s*\*{0,2}\s*(\d+(?:\.\d+)?)\s*/\s*100",
        ]

        for pattern in patterns:
            for match in re.finditer(pattern, content, re.IGNORECASE):
                score = float(match.group(1))
                if 0 <= score <= 100:
                    return round(score, 1)
        return None
    except Exception:
        return None


def extract_forward_guided_growth(file_path):
    """Extract the 'Forward Guided Revenue CAGR: X%' line from a concall_score txt file.
    None when the line is absent (files scored before it existed) or N/A."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        m = re.search(r"forward\s+guided\s+revenue\s+cagr:?\**\s*(-?\d{1,4}(?:\.\d+)?)\s*%",
                      content, re.IGNORECASE)
        return round(float(m.group(1)), 1) if m else None
    except Exception:
        return None


def assign_tier(score) -> str:
    """Map a numeric score to a human-readable tier label."""
    if score is None or pd.isna(score):
        return "\u2014"
    if score >= 80:
        return "Excellent"
    if score >= 60:
        return "Good"
    if score >= 40:
        return "Average"
    return "Weak"


def assign_signal(fin, con, fwd=None) -> str:
    """Derive a buy-signal verdict from both scores."""
    has_fin = fin is not None and not pd.isna(fin)
    has_con = con is not None and not pd.isna(con)
    has_fwd = fwd is not None and not pd.isna(fwd)

    if has_fin and has_con:
        if fin >= 75 and con >= 75:
            return "Strong Buy"
        # Credible management (concall >= 75) guiding >= 30% revenue CAGR for years not
        # yet reported. Added after the CUPID backtest: the 5 rules below only see the past.
        if fin < 75 and con >= 75 and has_fwd and fwd >= 30:
            return "Guidance-Led Buy"
        if fin >= 75 and con < 60:
            return "Financials Strong, Concall Weak"
        if con >= 75 and fin < 60:
            return "Concall Strong, Financials Weak"
        if fin >= 60 and con >= 60:
            return "Moderate Buy"
        if fin < 50 and con < 50:
            return "Avoid"
        return "Mixed"
    if has_fin:
        return "Concall Missing"
    if has_con:
        return "Financials Missing"
    return "\u2014"


# ============================================================================
# Section 2 - Default Prompts
# Steps 1-7 load the SAME prompt files as individual/IndividualStockApp.py
# and the Full App (prompts/individual/*.md), so a set run scores every
# company exactly as the individual pipeline would. Step 8 (Set Comparison)
# is new and stays inline below — it is
# the "prompt modified for this exception": it never re-derives a score, it
# only ranks and narrates the scores the other 7 prompts already produced.
# ============================================================================

# Prompt text lives in prompts/individual/<NAME>.md at the repo root and is
# loaded by the Full App's backend/services/prompts.py — edit the .md files,
# not this file. The names below are this app's aliases for those prompts.
import sys
from pathlib import Path

_FULL_APP_DIR = str(Path(__file__).resolve().parent.parent / "Full App")
if _FULL_APP_DIR not in sys.path:
    sys.path.insert(0, _FULL_APP_DIR)
from backend.services import prompts as _shared_prompts  # noqa: E402
from backend.services.claude_service import (  # noqa: E402  (one copy of every Claude call)
    CLAUDE_ALIASES, claude_text, claude_json, claude_search,
)

DEFAULT_SYSTEM_PROMPT_SCREENER      = _shared_prompts.DEFAULT_SYSTEM_PROMPT_SCREENER_IND
DEFAULT_SYSTEM_PROMPT_JSON          = _shared_prompts.DEFAULT_SYSTEM_PROMPT_JSON_IND
DEFAULT_SYSTEM_PROMPT_KPI           = _shared_prompts.DEFAULT_SYSTEM_PROMPT_KPI
DEFAULT_SYSTEM_PROMPT_KPI_CAL       = _shared_prompts.DEFAULT_SYSTEM_PROMPT_KPI_CAL
DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH = _shared_prompts.DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH
DEFAULT_SYSTEM_PROMPT_FINAL         = _shared_prompts.DEFAULT_SYSTEM_PROMPT_FINAL
DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE = _shared_prompts.DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE
user_prompt_screener                = _shared_prompts.user_prompt_screener_ind
create_user_json                    = _shared_prompts.create_user_json
user_prompts_kpi                    = _shared_prompts.user_prompts_kpi
user_prompts_kpi_cal                = _shared_prompts.user_prompts_kpi_cal
user_prompts_gemini_search          = _shared_prompts.user_prompts_gemini_search
create_user_prompt_final            = _shared_prompts.create_user_prompt_final
user_prompt_walkthetalk             = _shared_prompts.user_prompt_walkthetalk
user_prompt_walkthetalk_search      = _shared_prompts.user_prompt_walkthetalk_search
best_walkthetalk_search             = _shared_prompts.best_walkthetalk_search
prompt_concall_score                = _shared_prompts.prompt_concall_score
DEFAULT_SYSTEM_PROMPT_KPI_CLEAN     = _shared_prompts.DEFAULT_SYSTEM_PROMPT_KPI_CLEAN
user_prompt_kpi_clean               = _shared_prompts.user_prompt_kpi_clean
NON_INTERACTIVE                     = _shared_prompts.NON_INTERACTIVE


DEFAULT_SYSTEM_PROMPT_SET_COMPARISON = """You are a portfolio comparison analyst. You are given a JSON list of companies that have ALREADY been independently scored by a separate financial-analysis pipeline (the same pipeline used for single-company analysis). Your job is to organize, rank, and comparatively narrate this pre-computed data. You do NOT recalculate, re-derive, adjust, average, or second-guess any score.

Begin with a concise checklist (3-5 bullets) of what you will do; keep items conceptual, not implementation-level.

**Non-Negotiable Rules**
- Treat every "overall_score", "concall_score", "tier", and "signal" field in the input as FROZEN, authoritative facts produced upstream. Never change, average, re-weight, blend, or "correct" them.
- Do not invent a score for a company whose overall_score or concall_score is null — report it as "Not available" and place it below all scored companies in the ranking (do not drop it from the output).
- Do not fabricate financial details, guidance, news, or superlatives beyond what is present in each company's `notes` field. If `notes` is empty, say "No excerpt available" rather than inventing content.
- If two companies share the exact same overall_score, rank them alphabetically by company name and state that this is a tiebreak.
- This is a comparison and ranking task, not a re-analysis — never introduce a new numeric score that does not already appear in the input JSON.

**Output Format** (markdown):
1. SET OVERVIEW — number of companies, sectors represented, date of analysis (today's date is provided in the user message).
2. RANKED COMPARISON TABLE — columns: Rank | Company | Sector | Overall Score | Tier | Concall Score | Signal. Sort by Overall Score descending; companies with a null score go at the bottom, in the order given.
3. SECTOR CONCENTRATION — count companies per sector; flag explicitly if more than half the set sits in one sector (concentration risk), or note the set is well diversified.
4. TOP PICKS — companies with Overall Score >= 80; if none reach 80, list the top 3 by score instead and say so.
5. WATCH / AVOID — companies with Overall Score < 40, or Signal == "Avoid".
6. COMPARATIVE NOTES — one to two bullet points per company, drawn ONLY from that company's `notes` field.
7. SET-LEVEL VERDICT — a short paragraph describing how this set compares as a group (score spread, diversification, concentration risk). Do not issue a portfolio-level Buy/Hold/Sell call beyond restating the individual signals already computed upstream.
"""


# -- User prompt generator functions --


def annual_actuals_table(html_body):
    """Markdown table of reported annual P&L figures from a Screener.in page's
    #profit-loss section (Sales/Revenue, Operating/Financing Profit, OPM, Net Profit).
    Parsed straight from HTML, no LLM. Returns None if the section is missing."""
    import re
    from bs4 import BeautifulSoup

    if not html_body:
        return None
    soup = BeautifulSoup(html_body, "html.parser")
    section = soup.find("section", id="profit-loss")
    table = section.find("table") if section else None
    if table is None:
        return None
    header_row = table.find("thead").find("tr") if table.find("thead") else None
    if header_row is None:
        return None
    periods = [th.get_text(strip=True) for th in header_row.find_all(["th", "td"])][1:]

    wanted = [
        ("Revenue (₹ Cr)", ("sales", "revenue")),
        ("Operating Profit (₹ Cr)", ("operating profit", "financing profit")),
        ("OPM %", ("opm", "financing margin")),
        ("Net Profit (₹ Cr)", ("net profit",)),
    ]
    found = {}
    for tr in table.find("tbody").find_all("tr"):
        cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
        if not cells:
            continue
        name = cells[0].replace("\xa0", " ").replace("+", "").strip().lower()
        for label, prefixes in wanted:
            if label not in found and name.startswith(prefixes):
                found[label] = cells[1:]
    if "Revenue (₹ Cr)" not in found or "Net Profit (₹ Cr)" not in found:
        return None

    labels = [label for label, _ in wanted if label in found]
    lines = [
        "| Fiscal Year | " + " | ".join(labels) + " |",
        "|---|" + "---|" * len(labels),
    ]
    for i, period in enumerate(periods):
        m = re.match(r"Mar (\d{4})$", period)
        if m and int(m.group(1)) < 2019:
            continue  # Walk the Talk starts at FY20; FY19 kept as the base year
        fy = f"FY{m.group(1)[2:]}" if m else period
        if period.upper() == "TTM":
            fy = "TTM (trailing 12 months — not a fiscal year)"
        values = [found[label][i] if i < len(found[label]) else "" for label in labels]
        lines.append(f"| {fy} | " + " | ".join(values) + " |")
    return "\n".join(lines)


def create_user_prompt_set_comparison(set_name, companies_data):
    """New for this app: organizes/ranks already-computed scores. Never re-derives them."""
    today = datetime.now().strftime("%d %B %Y")
    return f"""**SET COMPARISON TASK**: Organize and comparatively narrate the following pre-scored companies. Do not recalculate, adjust, or average any score — copy them through as given.

**SET NAME**: {set_name}
**TODAY'S DATE**: {today}
**NUMBER OF COMPANIES**: {len(companies_data)}

**PRE-COMPUTED COMPANY DATA (JSON — every score field is frozen upstream output)**:
```json
{json.dumps(companies_data, indent=2)}
```

Produce the output exactly per the structure in your system instructions."""


_SYNTHESIS_DISCLAIMER = (
    "\n\n---\n"
    "⚠️ DATA SOURCE: LLM SYNTHESIS (NOT SEARCH-GROUNDED)\n"
    "Gemini Search was unavailable. This analysis was generated from training-data knowledge only — "
    "no live concall transcripts were fetched. Management guidance targets marked 'inferred' were not "
    "verified against actual earnings call transcripts. Treat this output as directional only.\n"
    "---\n"
)


# ============================================================================
# Section 3 - Input Parsing & Set-Level File Helpers
# ============================================================================


_MD_LINK_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
_URL_RE = re.compile(r"https?://[^\s\]\)>\"']+")
_URL_TRAILING_PUNCT = ",.;:)]>\"'"


def parse_stock_list(raw_text):
    """One Screener.in URL per line; bare ticker codes are expanded to the
    standard consolidated-page URL. Blank lines and '#' comments are ignored.
    Also tolerates pasted markdown links (`[label](url)`), angle-bracketed or
    punctuation-wrapped URLs, and any other line that merely contains a URL
    somewhere in it — the URL is extracted rather than the whole line being
    treated as a literal ticker code, which previously produced garbage like
    `.../company/[HTTPS://...](HTTPS://...)/consolidated/`."""
    entries = []
    seen = set()
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        md_match = _MD_LINK_RE.search(line)
        if md_match:
            url = md_match.group(1)
        else:
            match = _URL_RE.search(line)
            if match:
                url = match.group(0)
            else:
                code = re.sub(r"\s+", "", line).upper()
                url = f"https://www.screener.in/company/{code}/consolidated/"
        url = url.rstrip(_URL_TRAILING_PUNCT)
        if url not in seen:
            seen.add(url)
            entries.append(url)
    return entries


def sanitize_set_name(name):
    name = (name or "").strip() or "Untitled_Set"
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name)


def set_dir_for(set_name):
    d = os.path.join(STOCK_SETS_DIR, sanitize_set_name(set_name))
    os.makedirs(d, exist_ok=True)
    return d


def load_progress(set_name):
    path = os.path.join(set_dir_for(set_name), "progress.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_progress(set_name, progress):
    path = os.path.join(set_dir_for(set_name), "progress.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(progress, f, indent=2)


def save_set_outputs(set_name, companies_summary, comparison_text):
    d = set_dir_for(set_name)
    safe_name = sanitize_set_name(set_name)

    csv_path = os.path.join(d, f"{safe_name}.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["company", "score", "concall_score", "sector", "sub_sector", "tier", "signal", "url"])
        for c in companies_summary:
            writer.writerow([
                c["company"], c["overall_score"], c["concall_score"], c["sector"],
                c["sub_sector"], c["tier"], c["signal"], c["url"],
            ])

    json_path = os.path.join(d, f"{safe_name}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "set_name": set_name,
                "generated_at": datetime.now().isoformat(),
                "companies": companies_summary,
                "comparison": comparison_text,
            },
            f,
            indent=2,
        )

    comparison_path = os.path.join(d, f"{safe_name}_comparison.txt")
    with open(comparison_path, "w", encoding="utf-8") as f:
        f.write(comparison_text)

    return csv_path, json_path, comparison_path


# ============================================================================
# Section 4 - Session State Init
# ============================================================================

DEFAULTS = {
    "set_name": "",
    "stock_list_raw": "",
    "max_companies_cap": MAX_COMPANIES_DEFAULT,
    "confirm_run": False,
    # Model choices per step — defaults match individual/IndividualStockApp.py for steps 1-7
    "model_step1": "gpt4o",
    "model_step2": "gpt4o",
    "model_step3": "openai",
    "model_step4": "openai",  # Web search (gpt-5-mini)
    "model_step5": "openai",
    "model_step6": "openai",  # Walk the talk (web search, gpt-5-mini)
    "model_step7": "openai",
    "model_step8": "openai",  # Set Comparison — ranking across companies (reasoning)
    # Editable system prompts
    "sp_screener": DEFAULT_SYSTEM_PROMPT_SCREENER,
    "sp_json": DEFAULT_SYSTEM_PROMPT_JSON,
    "sp_kpi": DEFAULT_SYSTEM_PROMPT_KPI,
    "sp_kpi_cal": DEFAULT_SYSTEM_PROMPT_KPI_CAL,
    "sp_gemini_search": DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH,
    "sp_final": DEFAULT_SYSTEM_PROMPT_FINAL,
    "sp_concall_score": DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE,
    "sp_set_comparison": DEFAULT_SYSTEM_PROMPT_SET_COMPARISON,
    # Results
    "companies_summary": [],
    "set_comparison_result": None,
    "csv_path": None,
    "json_path": None,
    "comparison_path": None,
    # Logs
    "logs": [],
}

for key, val in DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = val


# ============================================================================
# Section 5 - Sidebar
# ============================================================================

with st.sidebar:
    st.title("🗂️ Multi-Stock Set Analysis")
    st.markdown("---")

    st.session_state.set_name = st.text_input(
        "Set Name",
        value=st.session_state.set_name,
        placeholder="e.g. Banking_Watchlist_Q3",
        help="Used to name the output folder/files under Stock_Sets/.",
    )

    st.session_state.stock_list_raw = st.text_area(
        "Screener.in company URLs — one per line (bare ticker codes like TCS also work)",
        value=st.session_state.stock_list_raw,
        height=180,
        placeholder=(
            "https://www.screener.in/company/TCS/consolidated/\n"
            "https://www.screener.in/company/INFY/consolidated/\n"
            "HDFCBANK"
        ),
    )

    parsed_urls = parse_stock_list(st.session_state.stock_list_raw)
    st.caption(f"{len(parsed_urls)} unique compan{'y' if len(parsed_urls) == 1 else 'ies'} parsed.")

    st.session_state.max_companies_cap = st.number_input(
        "Max companies per run (safety cap)",
        min_value=1,
        max_value=MAX_COMPANIES_HARD_CAP,
        value=st.session_state.max_companies_cap,
    )

    over_cap = len(parsed_urls) > st.session_state.max_companies_cap
    if over_cap:
        st.error(
            f"List has {len(parsed_urls)} companies, above the cap of {st.session_state.max_companies_cap}. "
            f"Raise the cap (max {MAX_COMPANIES_HARD_CAP}) or split into multiple sets."
        )

    st.markdown("### API Status")
    if "api_status" not in st.session_state:
        test_sp = "You are an AI assistant"
        test_up = "Im testing an api call respond with your model name and latest knowledge cut off date"
        st.session_state.api_status = {}
        for model_label, model_key in [("OpenAI", "openai"), ("GPT-4o", "gpt4o"), ("Gemini", "gemini"), ("Gemini Flash Lite", "gemini-flash-lite"), ("Gemini Flash", "gemini-flash"), ("Gemini Pro", "gemini-pro"), ("Claude Haiku", "claude-haiku"), ("Claude Sonnet", "claude-sonnet"), ("Claude Opus", "claude-opus")]:
            try:
                llm(test_sp, test_up, model_key)
                st.session_state.api_status[model_label] = (True, "")
            except Exception as e:
                st.session_state.api_status[model_label] = (False, str(e))
                add_log(f"API Status Check FAILED for {model_label}: {e}")

    for model_label, (ok, err) in st.session_state.api_status.items():
        if ok:
            st.success(f"{model_label}: Connected")
        else:
            st.error(f"{model_label}: Failed — {err}")

    st.markdown("---")
    st.markdown("### Model Selection")

    step_labels = [
        ("Step 1: Screener Extraction", "model_step1"),
        ("Step 2: JSON Conversion", "model_step2"),
        ("Step 3: Sector KPIs", "model_step3"),
        ("Step 4: KPI Values (Web Search)", "model_step4"),
        ("Step 5: Final Analysis", "model_step5"),
        ("Step 6: Walk the Talk (Web Search)", "model_step6"),
        ("Step 7: Concall Score", "model_step7"),
        ("Step 8: Set Comparison", "model_step8"),
    ]

    for label, key in step_labels:
        current = st.session_state[key]
        idx = MODEL_OPTIONS.index(current) if current in MODEL_OPTIONS else 0
        st.session_state[key] = st.selectbox(
            label, MODEL_OPTIONS, index=idx, key=f"sel_{key}"
        )

    st.markdown("---")
    st.session_state.confirm_run = st.checkbox(
        f"I understand this will scrape up to {len(parsed_urls)} screener.in page(s) "
        "and make roughly 7-9 LLM/search calls per company.",
        value=st.session_state.confirm_run,
    )

    col_run, col_reset = st.columns(2)
    with col_run:
        run_clicked = st.button(
            "🚀 Run Set Analysis",
            use_container_width=True,
            type="primary",
            disabled=(
                not parsed_urls
                or over_cap
                or not st.session_state.confirm_run
                or not st.session_state.set_name.strip()
            ),
        )
    with col_reset:
        reset_clicked = st.button("🔄 Reset", use_container_width=True)

    if reset_clicked:
        for key, val in DEFAULTS.items():
            st.session_state[key] = val
        st.rerun()


# ============================================================================
# Section 6 - Prompt Editors
# ============================================================================

st.title("Multi-Stock Set Analysis Pipeline")

if st.session_state.companies_summary:
    done_count = sum(1 for c in st.session_state.companies_summary if c["status"] == "done")
    c1, c2, c3 = st.columns(3)
    c1.metric("Set", st.session_state.set_name or "—")
    c2.metric("Companies", len(st.session_state.companies_summary))
    c3.metric("Completed", done_count)

with st.expander("📝 Edit System Prompts", expanded=False):
    prompt_tabs = st.tabs(
        [
            "1. Screener",
            "2. JSON",
            "3. KPI",
            "4. KPI Calc",
            "5. Gemini Search",
            "6. Final Analysis",
            "7. Concall Score",
            "8. Set Comparison",
        ]
    )
    prompt_keys = [
        "sp_screener",
        "sp_json",
        "sp_kpi",
        "sp_kpi_cal",
        "sp_gemini_search",
        "sp_final",
        "sp_concall_score",
        "sp_set_comparison",
    ]
    prompt_defaults = [
        DEFAULT_SYSTEM_PROMPT_SCREENER,
        DEFAULT_SYSTEM_PROMPT_JSON,
        DEFAULT_SYSTEM_PROMPT_KPI,
        DEFAULT_SYSTEM_PROMPT_KPI_CAL,
        DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH,
        DEFAULT_SYSTEM_PROMPT_FINAL,
        DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE,
        DEFAULT_SYSTEM_PROMPT_SET_COMPARISON,
    ]
    for tab, key, default in zip(prompt_tabs, prompt_keys, prompt_defaults):
        with tab:
            st.session_state[key] = st.text_area(
                f"System Prompt ({key})",
                value=st.session_state[key],
                height=300,
                key=f"ta_{key}",
            )
    if st.button("Reset Prompts to Defaults"):
        for key, default in zip(prompt_keys, prompt_defaults):
            st.session_state[key] = default
        st.rerun()


# ============================================================================
# Section 7 - Pipeline Execution
# ============================================================================

_WINDOWS_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename_component(name):
    """Strip characters that are invalid in a Windows filename. Without this,
    a scraped title containing e.g. a colon silently creates an NTFS
    alternate-data-stream instead of a normal file (observed with a
    malformed URL that resolved to Screener's "Error 404: Page Not Found -
    Screener" title — Individual_Stocks/Error 404 was a 0-byte stub hiding
    the real .txt content in a hidden stream)."""
    cleaned = _WINDOWS_INVALID_FILENAME_CHARS.sub("", name or "").strip().rstrip(".")
    return cleaned or "Unknown Company"


def is_bad_scrape(company_name, site_text):
    """Detect a scrape that landed on an error/not-found page rather than a
    real Screener.in company page, so the pipeline can abort before spending
    any LLM calls on it."""
    lowered = company_name.lower()
    if "404" in lowered or "page not found" in lowered or "not found" in lowered:
        return True
    return len(site_text.strip()) < 200


def run_company_pipeline(url, progress):
    """Run the 8-step individual pipeline for one company (steps 1-7 verbatim
    from IndividualStockApp.py), with per-artifact file caching so a re-run of
    the same set never re-does work that already exists on disk."""
    prior = progress.get(url)
    if prior and prior.get("status") == "done":
        final_path = prior.get("final_path")
        concall_score_path = prior.get("concall_score_path")
        if final_path and os.path.exists(final_path):
            add_log(f"Skipping {prior.get('company_name')} — already completed for this set (cached).")
            overall_score = extract_overall_score(final_path)
            concall_score = (
                extract_credibility_score(concall_score_path)
                if concall_score_path and os.path.exists(concall_score_path)
                else None
            )
            forward_growth = (
                extract_forward_guided_growth(concall_score_path)
                if concall_score_path and os.path.exists(concall_score_path)
                else None
            )
            return {
                "company": prior.get("company_name"),
                "url": url,
                "sector": prior.get("sector_name"),
                "sub_sector": prior.get("sub_sector"),
                "overall_score": overall_score,
                "concall_score": concall_score,
                "tier": assign_tier(overall_score),
                "forward_guided_growth": forward_growth,
                "signal": assign_signal(overall_score, concall_score, forward_growth),
                "notes": prior.get("notes", ""),
                "status": "done",
            }

    try:
        add_log(f"Scraping {url} ...")
        site = Website(url)
        site_text = site.text
        annual_actuals = annual_actuals_table(site.body)
        company_name = sanitize_filename_component(site.get_company_name())
        add_log(f"Company: {company_name}")

        if is_bad_scrape(company_name, site_text):
            raise ValueError(
                f"'{url}' did not return a valid Screener.in company page "
                f"(got title '{company_name}', {len(site_text)} chars of body text). "
                "Check the URL — aborting before spending any LLM calls on it."
            )

        try:
            links = get_subsector_details(url)
            sector_name, sub_sector = get_sector_names(links)
            add_log(f"Sector: {sector_name}, Sub-sector: {sub_sector}")
        except Exception as e:
            add_log(f"WARNING: Could not extract sector info for {company_name}: {e}")
            sector_name, sub_sector = "Unknown", "Unknown"

        final_path = os.path.join(INDIVIDUAL_STOCKS_DIR, company_name + ".txt")
        concall_path = os.path.join(INDIVIDUAL_STOCKS_DIR, company_name + "_concall.txt")
        concall_score_path = os.path.join(INDIVIDUAL_STOCKS_DIR, company_name + "_concall_score.txt")

        # Steps 1-5: skip entirely if the final analysis already exists on disk
        if os.path.exists(final_path):
            add_log(f"Found existing final analysis for {company_name}, skipping steps 1-5.")
            with open(final_path, "r", encoding="utf-8") as f:
                final_analysis = f.read()
        else:
            sector_path = os.path.join(SECTOR_DIR, sub_sector)
            step1_cache = os.path.join(sector_path, company_name + ".txt")
            if os.path.exists(step1_cache):
                add_log(f"Step 1 cache hit for {company_name}.")
                with open(step1_cache, "r", encoding="utf-8") as f:
                    financial_text = f.read()
            else:
                add_log(f"Step 1: extracting financial data for {company_name} ({st.session_state.model_step1})...")
                up = user_prompt_screener(site_text)
                financial_text = llm(st.session_state.sp_screener, up, st.session_state.model_step1)
                os.makedirs(sector_path, exist_ok=True)
                with open(step1_cache, "w", encoding="utf-8") as f:
                    f.write(financial_text)
                add_log(f"Saved Step 1 cache: {step1_cache}")

            add_log(f"Step 2: JSON conversion for {company_name} ({st.session_state.model_step2})...")
            raw_json = llm_structured_json(st.session_state.sp_json, create_user_json(financial_text), st.session_state.model_step2)
            financial_json = clean_and_parse_json(raw_json)
            if financial_json is None:
                add_log(f"WARNING: JSON parsing failed for {company_name}. Using raw text.")
                financial_json = raw_json

            add_log(f"Step 3: sector KPIs for {company_name} ({st.session_state.model_step3})...")
            kpi_json = llm(st.session_state.sp_kpi, user_prompts_kpi(sector_name, sub_sector), st.session_state.model_step3)

            add_log(f"Step 4: KPI values for {company_name}...")
            try:
                sector_kpis_ratios = web_search_llm(
                    st.session_state.sp_gemini_search,
                    user_prompts_gemini_search(company_name, kpi_json),
                    company_name,
                    st.session_state.model_step4,
                )
                add_log("Web search successful.")
            except Exception as e:
                add_log(f"Web search failed for {company_name}: {e}. Falling back to calculation.")
                sector_kpis_ratios = llm(
                    st.session_state.sp_kpi_cal,
                    user_prompts_kpi_cal(financial_json, kpi_json),
                    st.session_state.model_step4,
                )

            kpi_values_clean = llm(
                DEFAULT_SYSTEM_PROMPT_KPI_CLEAN, user_prompt_kpi_clean(sector_kpis_ratios),
                st.session_state.model_step4,
            )

            add_log(f"Step 5: final analysis for {company_name} ({st.session_state.model_step5})...")
            final_analysis = llm_checked(
                st.session_state.sp_final,
                create_user_prompt_final(company_name, sector_name, sub_sector, financial_json, kpi_values_clean),
                st.session_state.model_step5,
                has_overall_score, FIX_OVERALL_SCORE,
            )
            with open(final_path, "w", encoding="utf-8") as f:
                f.write(final_analysis)
            add_log(f"Saved final analysis: {final_path}")

        overall_score = extract_overall_score(final_path)

        # Step 6
        if os.path.exists(concall_path):
            add_log(f"Found existing Walk the Talk for {company_name}, skipping step 6.")
            with open(concall_path, "r", encoding="utf-8") as f:
                walkthetalk = f.read()
            concall_source = "llm_synthesis" if "NOT SEARCH-GROUNDED" in walkthetalk else "gemini_search"
        else:
            add_log(f"Step 6: Walk the Talk for {company_name} (web search, {st.session_state.model_step6})...")
            try:
                if st.session_state.model_step6 in OPENAI_SEARCH_ALIASES:
                    up = user_prompt_walkthetalk_search(company_name, url, annual_actuals)
                    walkthetalk = best_walkthetalk_search(
                        lambda: openai_llm_search(WEB_SEARCH_SYSTEM, up, st.session_state.model_step6),
                        add_log,
                    )
                    concall_source = "openai_search"
                    add_log("OpenAI web search Walk the Talk successful (search-grounded).")
                elif st.session_state.model_step6 in CLAUDE_ALIASES:
                    up = user_prompt_walkthetalk_search(company_name, url, annual_actuals)
                    walkthetalk = best_walkthetalk_search(
                        lambda: claude_llm_search(WEB_SEARCH_SYSTEM, up, st.session_state.model_step6),
                        add_log,
                    )
                    concall_source = "claude_search"
                    add_log("Claude web search Walk the Talk successful (search-grounded).")
                else:
                    walkthetalk = best_walkthetalk_search(
                        lambda: walkthetalk_gemini_search(
                            company_name, st.session_state.model_step6, url, annual_actuals
                        ),
                        add_log,
                    )
                    concall_source = "gemini_search"
                    add_log("Gemini Search Walk the Talk successful (search-grounded).")
            except Exception as e:
                add_log(f"Web search failed for {company_name} Walk the Talk: {e}. Falling back to synthesis.")
                result = llm_checked(
                    "You are a specialized financial data analyst.",
                    user_prompt_walkthetalk(company_name, url, annual_actuals),
                    st.session_state.model_step6,
                    is_complete_search_output, FIX_WALKTHETALK,
                )
                walkthetalk = _SYNTHESIS_DISCLAIMER + result
                concall_source = "llm_synthesis"

            with open(concall_path, "w", encoding="utf-8") as f:
                f.write(walkthetalk)
            add_log(f"Saved Walk the Talk: {concall_path} [source: {concall_source}]")

        # Step 7
        if os.path.exists(concall_score_path):
            add_log(f"Found existing concall score for {company_name}, skipping step 7.")
        else:
            add_log(f"Step 7: concall credibility score for {company_name} ({st.session_state.model_step7})...")
            concall_text = clean_text_for_llm(walkthetalk)
            result = llm_checked(
                st.session_state.sp_concall_score,
                prompt_concall_score(company_name, concall_text, concall_source),
                st.session_state.model_step7,
                has_credibility_score, FIX_CREDIBILITY_SCORE,
            )
            with open(concall_score_path, "w", encoding="utf-8") as f:
                f.write(result)
            add_log(f"Saved concall score: {concall_score_path}")
            # Score history DB (Full App service; stores only if >30 days since last snapshot)
            try:
                from backend.services.score_history_service import record_snapshot
                record_snapshot(company_name, INDIVIDUAL_STOCKS_DIR)
            except Exception as e:
                add_log(f"WARNING: score history not updated: {e}")

        concall_score = extract_credibility_score(concall_score_path)
        forward_growth = extract_forward_guided_growth(concall_score_path)

        notes = ""
        m = re.search(r"(Key Strengths.{0,400})", final_analysis, re.IGNORECASE | re.DOTALL)
        if m:
            notes = clean_text_for_llm(m.group(1))[:400]

        progress[url] = {
            "status": "done",
            "company_name": company_name,
            "sector_name": sector_name,
            "sub_sector": sub_sector,
            "final_path": final_path,
            "concall_path": concall_path,
            "concall_score_path": concall_score_path,
            "notes": notes,
        }
        save_progress(st.session_state.set_name, progress)

        return {
            "company": company_name,
            "url": url,
            "sector": sector_name,
            "sub_sector": sub_sector,
            "overall_score": overall_score,
            "concall_score": concall_score,
            "tier": assign_tier(overall_score),
            "forward_guided_growth": forward_growth,
            "signal": assign_signal(overall_score, concall_score, forward_growth),
            "notes": notes,
            "status": "done",
        }
    except Exception as e:
        add_log(f"ERROR processing {url}: {e}")
        progress[url] = {"status": "error", "error": str(e)}
        save_progress(st.session_state.set_name, progress)
        return {
            "company": url,
            "url": url,
            "sector": None,
            "sub_sector": None,
            "overall_score": None,
            "concall_score": None,
            "forward_guided_growth": None,
            "tier": "—",
            "signal": "—",
            "notes": f"ERROR: {e}",
            "status": "error",
        }


def run_set_comparison(set_name, companies_summary):
    """Step 8: rank/narrate the already-computed scores. Never re-derives them."""
    add_log(f"Step 8: Set comparison for '{set_name}' ({st.session_state.model_step8})...")
    payload = [
        {
            "company": c["company"],
            "sector": c["sector"],
            "overall_score": c["overall_score"],
            "tier": c["tier"],
            "concall_score": c["concall_score"],
            "signal": c["signal"],
            "notes": c["notes"],
        }
        for c in companies_summary
        if c["status"] == "done"
    ]
    if not payload:
        return "No companies completed successfully — nothing to compare."
    up = create_user_prompt_set_comparison(set_name, payload)
    return llm(st.session_state.sp_set_comparison, up, st.session_state.model_step8)


if run_clicked:
    st.session_state.logs = []
    add_log(f"Starting set analysis for '{st.session_state.set_name}' with {len(parsed_urls)} companies...")
    progress = load_progress(st.session_state.set_name)
    companies_summary = []
    progress_bar = st.progress(0, text="Starting...")

    for i, url in enumerate(parsed_urls):
        progress_bar.progress(i / len(parsed_urls), text=f"Processing {url}...")
        with st.status(f"Company {i + 1}/{len(parsed_urls)}: {url}", expanded=True) as status:
            summary = run_company_pipeline(url, progress)
            companies_summary.append(summary)
            if summary["status"] == "done":
                status.update(
                    label=f"✅ {summary['company']} — score {summary['overall_score']}",
                    state="complete",
                )
            else:
                status.update(label=f"❌ {url} — {summary['notes']}", state="error")
        time.sleep(1)  # politeness delay between companies' scraping

    progress_bar.progress(0.95, text="Running set comparison...")
    try:
        comparison_text = run_set_comparison(st.session_state.set_name, companies_summary)
    except Exception as e:
        add_log(f"ERROR in set comparison step: {e}")
        comparison_text = f"Set comparison step failed: {e}"

    csv_path, json_path, comparison_path = save_set_outputs(
        st.session_state.set_name, companies_summary, comparison_text
    )

    st.session_state.companies_summary = companies_summary
    st.session_state.set_comparison_result = comparison_text
    st.session_state.csv_path = csv_path
    st.session_state.json_path = json_path
    st.session_state.comparison_path = comparison_path

    progress_bar.progress(1.0, text="Done!")
    add_log("Set analysis complete.")
    st.rerun()


# ============================================================================
# Section 8 - Results Display
# ============================================================================

tab_overview, tab_companies, tab_logs = st.tabs(
    ["📊 Set Comparison", "🏢 Company Details", "📋 Logs"]
)

with tab_overview:
    if st.session_state.companies_summary:
        df = pd.DataFrame(st.session_state.companies_summary)
        display_cols = ["company", "sector", "overall_score", "tier", "concall_score", "signal", "status"]
        df_display = df[[c for c in display_cols if c in df.columns]].sort_values(
            by="overall_score", ascending=False, na_position="last"
        )
        st.dataframe(df_display, use_container_width=True, hide_index=True)

        if st.session_state.csv_path:
            st.caption(f"Saved: `{st.session_state.csv_path}` · `{st.session_state.json_path}`")

        st.markdown("---")
        if st.session_state.set_comparison_result:
            st.markdown(st.session_state.set_comparison_result)
    else:
        st.info("Enter a set name and stock list in the sidebar, then click Run Set Analysis.")

with tab_companies:
    if st.session_state.companies_summary:
        options = [c["company"] for c in st.session_state.companies_summary if c["status"] == "done"]
        if options:
            chosen = st.selectbox("Company", options)
            final_path = os.path.join(INDIVIDUAL_STOCKS_DIR, chosen + ".txt")
            concall_path = os.path.join(INDIVIDUAL_STOCKS_DIR, chosen + "_concall.txt")
            concall_score_path = os.path.join(INDIVIDUAL_STOCKS_DIR, chosen + "_concall_score.txt")

            sub_final, sub_talk, sub_score = st.tabs(
                ["Financial Analysis", "Walk the Talk", "Concall Score"]
            )
            with sub_final:
                if os.path.exists(final_path):
                    with open(final_path, "r", encoding="utf-8") as f:
                        st.markdown(f.read())
                else:
                    st.info("Not available.")
            with sub_talk:
                if os.path.exists(concall_path):
                    with open(concall_path, "r", encoding="utf-8") as f:
                        st.markdown(f.read())
                else:
                    st.info("Not available.")
            with sub_score:
                if os.path.exists(concall_score_path):
                    with open(concall_score_path, "r", encoding="utf-8") as f:
                        st.markdown(f.read())
                else:
                    st.info("Not available.")
        else:
            st.info("No completed companies yet.")
    else:
        st.info("Run the pipeline to see per-company results.")

with tab_logs:
    if st.session_state.logs:
        st.code("\n".join(st.session_state.logs), language="text")
    else:
        st.info("No logs yet. Run the pipeline to see execution logs.")
