"""
Streamlit Interactive Stock Analysis App
Ports the Individual_stock_analysis.ipynb pipeline into an interactive web app.
"""

# ============================================================================
# Section 0 - Imports & Config
# ============================================================================
import streamlit as st
import os
import re
import json
import time
import hashlib
import requests
from datetime import datetime
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), override=True)

st.set_page_config(
    page_title="Stock Analysis Pipeline",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Base paths derived from this file's location
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
SECTOR_DIR = os.path.join(PROJECT_ROOT, "Sector")
INDIVIDUAL_STOCKS_DIR = os.path.join(PROJECT_ROOT, "Individual_Stocks")
os.makedirs(INDIVIDUAL_STOCKS_DIR, exist_ok=True)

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
        # BUG FIX: was referencing global `site`, now uses `self`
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
    # Only fetch the last two links (sector and sub-sector)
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


# ============================================================================
# Section 2 - Default Prompts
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


# ============================================================================
# Section 3 - Session State Init
# ============================================================================

DEFAULTS = {
    "url": "",
    "company_name": "",
    "sector_name": "",
    "sub_sector": "",
    "site_text": "",
    "annual_actuals": None,
    # Model choices per step
    # Defaults match Full App individual_pipeline.py; must be valid MODEL_OPTIONS keys
    "model_step1": "gpt4o",
    "model_step2": "gpt4o",
    "model_step3": "openai",
    "model_step4": "openai",  # Web search (gpt-5-mini)
    "model_step5": "openai",
    "model_step6": "openai",  # Walk the talk (web search, gpt-5-mini)
    "model_step7": "openai",
    # Editable system prompts
    "sp_screener": DEFAULT_SYSTEM_PROMPT_SCREENER,
    "sp_json": DEFAULT_SYSTEM_PROMPT_JSON,
    "sp_kpi": DEFAULT_SYSTEM_PROMPT_KPI,
    "sp_kpi_cal": DEFAULT_SYSTEM_PROMPT_KPI_CAL,
    "sp_gemini_search": DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH,
    "sp_final": DEFAULT_SYSTEM_PROMPT_FINAL,
    "sp_concall_score": DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE,
    # Step results
    "result_scrape": None,
    "result_financial_text": None,
    "result_financial_json": None,
    "result_kpi_json": None,
    "result_kpi_values": None,
    "result_kpi_values_clean": None,
    "result_final_analysis": None,
    "result_walkthetalk": None,
    "concall_source": "llm_synthesis",
    "result_concall_score": None,
    # Logs
    "logs": [],
    # Pipeline state
    "running": False,
    "current_step": -1,
    "step_by_step": False,
    "run_step": -1,
    # Manual transcript scoring
    "uploaded_transcript": None,
    "manual_concall_score": None,
    "model_manual_concall": "openai",
}

for key, val in DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = val


# ============================================================================
# Section 4 - Sidebar
# ============================================================================

with st.sidebar:
    st.title("📊 Stock Analysis")
    st.markdown("---")

    st.session_state.url = st.text_input(
        "Screener.in URL",
        value=st.session_state.url,
        placeholder="https://www.screener.in/company/MAHABANK/consolidated/",
    )

    # API status via live test calls (cached per session)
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
    ]

    for label, key in step_labels:
        current = st.session_state[key]
        idx = MODEL_OPTIONS.index(current) if current in MODEL_OPTIONS else 0
        st.session_state[key] = st.selectbox(
            label, MODEL_OPTIONS, index=idx, key=f"sel_{key}"
        )

    st.markdown("---")
    st.session_state.step_by_step = st.toggle(
        "Step-by-step mode", value=st.session_state.step_by_step
    )

    col_run, col_reset = st.columns(2)
    with col_run:
        run_clicked = st.button(
            "🚀 Run Full Analysis", use_container_width=True, type="primary"
        )
    with col_reset:
        reset_clicked = st.button("🔄 Reset", use_container_width=True)

    if reset_clicked:
        for key, val in DEFAULTS.items():
            st.session_state[key] = val
        st.rerun()

# ============================================================================
# Section 5 - Prompt Editors
# ============================================================================

st.title("Stock Analysis Pipeline")

if st.session_state.company_name:
    c1, c2, c3 = st.columns(3)
    c1.metric("Company", st.session_state.company_name)
    c2.metric("Sector", st.session_state.sector_name)
    c3.metric("Sub-Sector", st.session_state.sub_sector)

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
    ]
    prompt_defaults = [
        DEFAULT_SYSTEM_PROMPT_SCREENER,
        DEFAULT_SYSTEM_PROMPT_JSON,
        DEFAULT_SYSTEM_PROMPT_KPI,
        DEFAULT_SYSTEM_PROMPT_KPI_CAL,
        DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH,
        DEFAULT_SYSTEM_PROMPT_FINAL,
        DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE,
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
# Section 6 - Pipeline Execution
# ============================================================================


def run_step_0():
    """Step 0: Scrape URL, extract company name/sector/sub-sector."""
    add_log("Step 0: Scraping URL...")
    url = st.session_state.url.strip()
    if not url:
        add_log("ERROR: No URL provided.")
        return False

    site = Website(url)
    st.session_state.site_text = site.text
    st.session_state.annual_actuals = annual_actuals_table(site.body)
    add_log("Annual actuals parsed from Screener P&L." if st.session_state.annual_actuals else "WARNING: could not parse annual P&L table from Screener page.")
    st.session_state.company_name = site.get_company_name()
    add_log(f"Company: {st.session_state.company_name}")

    add_log("Extracting sector and sub-sector from Screener links...")
    try:
        links = get_subsector_details(url)
        sector_name, sub_sector = get_sector_names(links)
        st.session_state.sector_name = sector_name
        st.session_state.sub_sector = sub_sector
        add_log(f"Sector: {sector_name}, Sub-sector: {sub_sector}")
    except Exception as e:
        add_log(f"WARNING: Could not extract sector info: {e}")
        st.session_state.sector_name = "Unknown"
        st.session_state.sub_sector = "Unknown"
    return True


def run_step_1():
    """Step 1: Financial data extraction via LLM (checks cache in Sector/ folder first)."""
    add_log("Step 1: Extracting financial data...")
    company_name = st.session_state.company_name
    sub_sector = st.session_state.sub_sector

    # Check cache
    sector_path = os.path.join(SECTOR_DIR, sub_sector)
    file_name = company_name + ".txt"
    full_path = os.path.join(sector_path, file_name)

    if os.path.exists(full_path):
        add_log(f"Found cached data at: {full_path}")
        with open(full_path, "r", encoding="utf-8") as f:
            response = f.read()
    else:
        add_log(
            f"No cache found. Calling LLM ({st.session_state.model_step1})..."
        )
        # BUG FIX: reuse cached site text instead of re-scraping
        up = user_prompt_screener(st.session_state.site_text)
        response = llm(st.session_state.sp_screener, up, st.session_state.model_step1)
        # Save to cache
        os.makedirs(sector_path, exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(response)
        add_log(f"Saved to cache: {full_path}")

    st.session_state.result_financial_text = response
    add_log("Step 1 complete.")
    return True


def run_step_2():
    """Step 2: Convert to structured JSON."""
    add_log(f"Step 2: Converting to JSON ({st.session_state.model_step2})...")
    result = llm_structured_json(
        st.session_state.sp_json,
        create_user_json(st.session_state.result_financial_text),
        st.session_state.model_step2,
    )
    st.session_state.result_financial_json = clean_and_parse_json(result)
    if st.session_state.result_financial_json is None:
        add_log("WARNING: JSON parsing failed. Storing raw text.")
        st.session_state.result_financial_json = result
    else:
        add_log("Step 2 complete. JSON parsed successfully.")
    return True


def run_step_3():
    """Step 3: Generate sector-specific KPIs."""
    add_log(f"Step 3: Generating sector KPIs ({st.session_state.model_step3})...")
    sp = st.session_state.sp_kpi
    up = user_prompts_kpi(st.session_state.sector_name, st.session_state.sub_sector)
    result = llm(sp, up, st.session_state.model_step3)
    st.session_state.result_kpi_json = result
    add_log("Step 3 complete.")
    return True


def run_step_4():
    """Step 4: Extract KPI values via web search — OpenAI or Gemini (fallback to calculation)."""
    add_log("Step 4: Extracting KPI values...")
    company_name = st.session_state.company_name
    kpi_json = st.session_state.result_kpi_json

    try:
        add_log(f"Trying web search ({st.session_state.model_step4}) for KPI values...")
        sp = st.session_state.sp_gemini_search
        up = user_prompts_gemini_search(company_name, kpi_json)
        sector_kpis_ratios = web_search_llm(
            sp, up, company_name, st.session_state.model_step4
        )
        add_log("Web search successful.")
    except Exception as e:
        add_log(f"Web search failed: {e}. Falling back to calculation...")
        sp = st.session_state.sp_kpi_cal
        up = user_prompts_kpi_cal(
            st.session_state.result_financial_json, kpi_json
        )
        sector_kpis_ratios = llm(sp, up, st.session_state.model_step4)

    st.session_state.result_kpi_values = sector_kpis_ratios

    # Clean KPI output
    add_log("Cleaning KPI output...")
    st.session_state.result_kpi_values_clean = llm(
        DEFAULT_SYSTEM_PROMPT_KPI_CLEAN, user_prompt_kpi_clean(sector_kpis_ratios),
        st.session_state.model_step4,
    )
    add_log("Step 4 complete.")
    return True


def run_step_5():
    """Step 5: Final comprehensive analysis."""
    add_log(f"Step 5: Final analysis ({st.session_state.model_step5})...")
    sp = st.session_state.sp_final
    up = create_user_prompt_final(
        st.session_state.company_name,
        st.session_state.sector_name,
        st.session_state.sub_sector,
        st.session_state.result_financial_json,
        st.session_state.result_kpi_values_clean,
    )
    result = llm_checked(sp, up, st.session_state.model_step5, has_overall_score, FIX_OVERALL_SCORE)
    st.session_state.result_final_analysis = result

    # Save to file
    file_name = st.session_state.company_name + ".txt"
    full_path = os.path.join(INDIVIDUAL_STOCKS_DIR, file_name)
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(result)
    add_log(f"Saved final analysis to: {full_path}")
    add_log("Step 5 complete.")
    return True


_SYNTHESIS_DISCLAIMER = (
    "\n\n---\n"
    "⚠️ DATA SOURCE: LLM SYNTHESIS (NOT SEARCH-GROUNDED)\n"
    "Gemini Search was unavailable. This analysis was generated from training-data knowledge only — "
    "no live concall transcripts were fetched. Management guidance targets marked 'inferred' were not "
    "verified against actual earnings call transcripts. Treat this output as directional only.\n"
    "---\n"
)


def walkthetalk_gemini_search(company_name, model_name):
    """Walk the Talk via Gemini Google Search grounding."""
    from google.genai import types

    gemini_client = get_gemini_client()
    grounding_tool = types.Tool(google_search=types.GoogleSearch())
    config = types.GenerateContentConfig(
        tools=[grounding_tool],
        system_instruction=WEB_SEARCH_SYSTEM + NON_INTERACTIVE,
    )
    contents = [
        types.Content(
            role="user",
            parts=[types.Part(text=user_prompt_walkthetalk_search(
                company_name, st.session_state.url.strip(), st.session_state.annual_actuals
            ))],
        )
    ]
    model_id = resolve_gemini_model_id(model_name)
    response = gemini_client.models.generate_content(
        model=model_id, contents=contents, config=config
    )
    return _gemini_text(response)


def run_step_6():
    """Step 6: Walk the Talk via web search — OpenAI or Gemini."""
    add_log(f"Step 6: Walk the Talk analysis (web search, {st.session_state.model_step6})...")
    company_name = st.session_state.company_name

    try:
        if st.session_state.model_step6 in OPENAI_SEARCH_ALIASES:
            up = user_prompt_walkthetalk_search(
                company_name, st.session_state.url.strip(), st.session_state.annual_actuals
            )
            st.session_state.result_walkthetalk = best_walkthetalk_search(
                lambda: openai_llm_search(WEB_SEARCH_SYSTEM, up, st.session_state.model_step6),
                add_log,
            )
            st.session_state.concall_source = "openai_search"
            add_log("OpenAI web search Walk the Talk successful (search-grounded).")
        elif st.session_state.model_step6 in CLAUDE_ALIASES:
            up = user_prompt_walkthetalk_search(
                company_name, st.session_state.url.strip(), st.session_state.annual_actuals
            )
            st.session_state.result_walkthetalk = best_walkthetalk_search(
                lambda: claude_llm_search(WEB_SEARCH_SYSTEM, up, st.session_state.model_step6),
                add_log,
            )
            st.session_state.concall_source = "claude_search"
            add_log("Claude web search Walk the Talk successful (search-grounded).")
        else:
            st.session_state.result_walkthetalk = best_walkthetalk_search(
                lambda: walkthetalk_gemini_search(company_name, st.session_state.model_step6),
                add_log,
            )
            st.session_state.concall_source = "gemini_search"
            add_log("Gemini Search Walk the Talk successful (search-grounded).")
    except Exception as e:
        add_log(f"Web search failed for Walk the Talk: {e}")
        add_log("Falling back to LLM synthesis (not grounded)...")
        result = llm_checked(
            "You are a specialized financial data analyst.",
            user_prompt_walkthetalk(company_name, st.session_state.url.strip(), st.session_state.annual_actuals),
            st.session_state.model_step6,
            is_complete_search_output, FIX_WALKTHETALK,
        )
        st.session_state.result_walkthetalk = _SYNTHESIS_DISCLAIMER + result
        st.session_state.concall_source = "llm_synthesis"
        add_log("Walk the Talk generated via LLM synthesis — results are NOT search-grounded.")

    # Save to file
    file_name = company_name + "_concall.txt"
    full_path = os.path.join(INDIVIDUAL_STOCKS_DIR, file_name)
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(st.session_state.result_walkthetalk)
    add_log(f"Saved Walk the Talk to: {full_path} [source: {st.session_state.concall_source}]")
    add_log("Step 6 complete.")
    return True


def run_step_7():
    """Step 7: Concall credibility scoring."""
    add_log(f"Step 7: Concall credibility scoring ({st.session_state.model_step7})...")
    company_name = st.session_state.company_name
    concall_text = clean_text_for_llm(st.session_state.result_walkthetalk)
    data_source = st.session_state.get("concall_source", "llm_synthesis")
    sp = st.session_state.sp_concall_score
    up = prompt_concall_score(company_name, concall_text, data_source)
    result = llm_checked(sp, up, st.session_state.model_step7, has_credibility_score, FIX_CREDIBILITY_SCORE)
    st.session_state.result_concall_score = result

    # Save to file
    file_name = company_name + "_concall_score.txt"
    full_path = os.path.join(INDIVIDUAL_STOCKS_DIR, file_name)
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(result)
    add_log(f"Saved Concall Score to: {full_path}")
    # Score history DB (Full App service; stores only if >30 days since last snapshot)
    try:
        from backend.services.score_history_service import record_snapshot
        if record_snapshot(company_name, INDIVIDUAL_STOCKS_DIR):
            add_log("Score history: snapshot added.")
    except Exception as e:
        add_log(f"WARNING: score history not updated: {e}")
    add_log("Step 7 complete.")
    return True


STEPS = [
    ("Step 0: Scrape & Extract Metadata", run_step_0),
    ("Step 1: Financial Data Extraction", run_step_1),
    ("Step 2: JSON Conversion", run_step_2),
    ("Step 3: Sector KPI Generation", run_step_3),
    ("Step 4: KPI Value Extraction", run_step_4),
    ("Step 5: Final Comprehensive Analysis", run_step_5),
    ("Step 6: Walk the Talk Analysis", run_step_6),
    ("Step 7: Concall Credibility Score", run_step_7),
]

# Step-by-step mode: show individual run buttons
if st.session_state.step_by_step:
    st.markdown("### Step-by-Step Execution")
    for i, (label, func) in enumerate(STEPS):
        col_btn, col_status = st.columns([1, 3])
        with col_btn:
            step_disabled = False
            # Disable steps that depend on previous uncompleted steps
            if i == 0:
                step_disabled = not st.session_state.url.strip()
            elif i == 1:
                step_disabled = not st.session_state.site_text
            elif i == 2:
                step_disabled = st.session_state.result_financial_text is None
            elif i == 3:
                step_disabled = st.session_state.result_financial_json is None
            elif i == 4:
                step_disabled = st.session_state.result_kpi_json is None
            elif i == 5:
                step_disabled = st.session_state.result_kpi_values_clean is None
            elif i == 6:
                step_disabled = st.session_state.company_name == ""
            elif i == 7:
                step_disabled = st.session_state.result_walkthetalk is None

            if st.button(
                f"▶ {label}",
                key=f"step_btn_{i}",
                disabled=step_disabled,
                use_container_width=True,
            ):
                st.session_state.run_step = i

        with col_status:
            # Show completion status
            result_keys = [
                "site_text",
                "result_financial_text",
                "result_financial_json",
                "result_kpi_json",
                "result_kpi_values_clean",
                "result_final_analysis",
                "result_walkthetalk",
                "result_concall_score",
            ]
            val = st.session_state.get(result_keys[i])
            if val:
                st.success(f"{label} - Done")
            else:
                st.info(f"{label} - Pending")

# Execute a single step if requested
if st.session_state.run_step >= 0:
    step_idx = st.session_state.run_step
    st.session_state.run_step = -1
    label, func = STEPS[step_idx]
    with st.status(f"Running {label}...", expanded=True) as status:
        try:
            success = func()
            if success:
                status.update(label=f"{label} - Complete!", state="complete")
            else:
                status.update(label=f"{label} - Failed", state="error")
        except Exception as e:
            add_log(f"ERROR in {label}: {e}")
            status.update(label=f"{label} - Error: {e}", state="error")
    st.rerun()

# Full pipeline execution
if run_clicked and not st.session_state.step_by_step:
    if not st.session_state.url.strip():
        st.error("Please enter a Screener.in URL in the sidebar.")
    else:
        st.session_state.logs = []
        add_log("Starting full analysis pipeline...")
        progress_bar = st.progress(0, text="Starting...")

        for i, (label, func) in enumerate(STEPS):
            progress_bar.progress(
                (i) / len(STEPS), text=f"Running {label}..."
            )
            with st.status(f"{label}...", expanded=True) as status:
                try:
                    success = func()
                    if success:
                        status.update(
                            label=f"✅ {label}", state="complete"
                        )
                    else:
                        status.update(
                            label=f"❌ {label}", state="error"
                        )
                        add_log(f"Pipeline stopped at {label}.")
                        break
                except Exception as e:
                    add_log(f"ERROR in {label}: {e}")
                    status.update(
                        label=f"❌ {label}: {e}", state="error"
                    )
                    break

        progress_bar.progress(1.0, text="Pipeline complete!")
        add_log("Pipeline finished.")
        st.rerun()


# ============================================================================
# Section 7 - Results Display
# ============================================================================

tab_financial, tab_walkthetalk, tab_score, tab_transcript, tab_intermediate, tab_logs = st.tabs(
    [
        "📈 Financial Analysis",
        "🗣 Walk the Talk",
        "📊 Concall Score",
        "📄 Transcript Score",
        "🔧 Intermediate Data",
        "📋 Logs",
    ]
)

with tab_financial:
    if st.session_state.result_final_analysis:
        st.markdown(st.session_state.result_final_analysis)
    else:
        st.info("Run the pipeline to see the financial analysis results.")

with tab_walkthetalk:
    if st.session_state.result_walkthetalk:
        st.markdown(st.session_state.result_walkthetalk)
    else:
        st.info("Run the pipeline to see Walk the Talk results.")

with tab_score:
    if st.session_state.result_concall_score:
        st.markdown(st.session_state.result_concall_score)
    else:
        st.info("Run the pipeline to see the Concall Credibility Score.")

with tab_transcript:
    st.markdown("### Manual Concall Transcript Scoring (RAG)")
    st.caption("Relevant sections are retrieved via RAG and sent to the LLM for credibility scoring.")

    TRANSCRIPTS_DIR = os.path.join(BASE_DIR, "transcripts")
    os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)

    # Scan the transcripts/ folder for .txt and .pdf files
    folder_files = sorted(
        [f for f in os.listdir(TRANSCRIPTS_DIR) if f.lower().endswith((".txt", ".pdf"))]
    )
    folder_paths = [os.path.join(TRANSCRIPTS_DIR, f) for f in folder_files]

    col_folder_info, col_refresh = st.columns([4, 1])
    with col_refresh:
        if st.button("Refresh", key="refresh_transcripts", use_container_width=True):
            st.rerun()
    with col_folder_info:
        if folder_files:
            st.success(f"Found {len(folder_files)} file(s) in `individual/transcripts/`:")
            for fname in folder_files:
                st.markdown(f"- `{fname}`")
        else:
            st.info(
                "Place concall transcript files (`.txt` or `.pdf`) in "
                f"`individual/transcripts/` and click **Refresh**."
            )

    uploaded_files = st.file_uploader(
        "Or upload additional transcript(s)",
        type=["txt", "pdf"],
        accept_multiple_files=True,
        key="transcript_uploader",
    )

    has_files = bool(folder_files) or bool(uploaded_files)

    col_tc1, col_tc2 = st.columns(2)
    with col_tc1:
        transcript_company = st.text_input(
            "Company Name",
            value=st.session_state.get("company_name", ""),
            key="transcript_company_name",
        )
    with col_tc2:
        transcript_model = st.selectbox(
            "Model for scoring",
            MODEL_OPTIONS,
            index=MODEL_OPTIONS.index(st.session_state.model_manual_concall),
            key="transcript_model_select",
        )

    if st.button("Score Transcript", disabled=not has_files):
        from transcript_scorer import score_transcript

        company = transcript_company.strip() or "Unknown Company"
        st.session_state.model_manual_concall = transcript_model
        openai_api_key = os.getenv("OPENAI_API_KEY", "")

        if not openai_api_key:
            st.error("OPENAI_API_KEY is required for RAG embeddings.")
        else:
            with st.spinner(f"RAG retrieval & scoring for {company}..."):
                try:
                    result = score_transcript(
                        uploaded_files=uploaded_files or [],
                        company_name=company,
                        model_name=transcript_model,
                        llm_fn=llm,
                        system_prompt=st.session_state.sp_concall_score,
                        openai_api_key=openai_api_key,
                        file_paths=folder_paths if folder_files else None,
                    )
                    st.session_state.manual_concall_score = result
                except Exception as e:
                    st.error(f"Transcript scoring failed: {e}")

    if st.session_state.manual_concall_score:
        st.markdown("---")
        st.markdown(st.session_state.manual_concall_score)
    elif not has_files:
        st.info("Place transcript files in `individual/transcripts/` or upload above to get started.")

with tab_intermediate:
    st.markdown("### Step 1: Scraped Financial Text")
    if st.session_state.result_financial_text:
        with st.expander("View Scraped Data", expanded=False):
            st.text(st.session_state.result_financial_text[:5000] + "..." if len(st.session_state.result_financial_text or "") > 5000 else st.session_state.result_financial_text)
    else:
        st.info("Not yet available.")

    st.markdown("### Step 2: Structured JSON")
    if st.session_state.result_financial_json:
        with st.expander("View JSON Data", expanded=False):
            if isinstance(st.session_state.result_financial_json, dict):
                st.json(st.session_state.result_financial_json)
            else:
                st.text(str(st.session_state.result_financial_json)[:5000])
    else:
        st.info("Not yet available.")

    st.markdown("### Step 3: Sector KPIs")
    if st.session_state.result_kpi_json:
        with st.expander("View KPI JSON", expanded=False):
            st.markdown(st.session_state.result_kpi_json)
    else:
        st.info("Not yet available.")

    st.markdown("### Step 4: KPI Values (Raw)")
    if st.session_state.result_kpi_values:
        with st.expander("View KPI Values", expanded=False):
            st.markdown(st.session_state.result_kpi_values)
    else:
        st.info("Not yet available.")

    st.markdown("### Step 4b: KPI Values (Cleaned)")
    if st.session_state.result_kpi_values_clean:
        with st.expander("View Cleaned KPI Values", expanded=False):
            st.markdown(st.session_state.result_kpi_values_clean)
    else:
        st.info("Not yet available.")

with tab_logs:
    if st.session_state.logs:
        log_text = "\n".join(st.session_state.logs)
        st.code(log_text, language="text")
    else:
        st.info("No logs yet. Run the pipeline to see execution logs.")
