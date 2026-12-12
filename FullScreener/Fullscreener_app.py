"""
Streamlit Full Sector Screener App
Ports Screener.ipynb pipeline into an interactive web app.
Analyses all companies in a screener.in sector URL.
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
import pandas as pd
from datetime import datetime
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"),
    override=True,
)

st.set_page_config(
    page_title="Full Sector Screener",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Base paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
SECTOR_DIR = os.path.join(PROJECT_ROOT, "Sector")
os.makedirs(SECTOR_DIR, exist_ok=True)

# Model constants — loaded from models.json at project root
with open(os.path.join(PROJECT_ROOT, "models.json")) as _f:
    _MODELS_CFG = json.load(_f)
OPENAI_MODEL = _MODELS_CFG["models"]["openai"]
GPT4O = _MODELS_CFG["models"]["gpt4o"]
GEMINI_MODEL = _MODELS_CFG["models"]["gemini"]
MODEL_OPTIONS = _MODELS_CFG["model_options"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"
}


# ============================================================================
# Section 1 - Cached Clients
# ============================================================================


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
    # so a rate-limit blip doesn't fail a company mid-phase.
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


# ============================================================================
# Section 2 - Website Class & Utility Functions
# ============================================================================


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
            return clean_sector_title(match.group(1))
        return clean_sector_title(self.title)

    def get_pages(self):
        raw_text = self.text
        clean_text = raw_text.encode("utf-8").decode("unicode_escape")
        lines = clean_text.splitlines()
        pattern = r"(\d+)\s+results found: Showing page \d+ of (\d+)"
        for line in lines:
            match = re.search(pattern, line)
            if match:
                return int(match.group(2))
        return 1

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
    return None


def llm(system_prompt, user_prompt, model_name):
    match model_name:
        case "gemini":
            gemini_client = get_gemini_client()
            if gemini_client is None:
                raise ValueError("GOOGLE_API_KEY is not set.")
            prompts = build_prompt(system_prompt, user_prompt, "gemini")
            response = gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[{"role": "user", "parts": [{"text": prompts}]}],
            )
            return _gemini_text(response)
        case "openai" | "gpt4o":
            prompts = build_prompt(system_prompt, user_prompt, "openai")
            return _openai_chat(GPT4O if model_name == "gpt4o" else OPENAI_MODEL, prompts)
        case _:
            return "Unknown model"


def llm_json(system_prompt, user_prompt, model_name="openai"):
    """Call the selected model with JSON-enforced output for structured extraction."""
    match model_name:
        case "gemini":
            gemini_client = get_gemini_client()
            if gemini_client is None:
                raise ValueError("GOOGLE_API_KEY is not set.")
            prompt = f"{system_prompt}{NON_INTERACTIVE}\n\n{user_prompt}"
            response = gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[{"role": "user", "parts": [{"text": prompt}]}],
                config={"response_mime_type": "application/json"},
            )
            return _gemini_text(response)
        case "openai" | "gpt4o":
            return _openai_chat(
                GPT4O if model_name == "gpt4o" else OPENAI_MODEL,
                build_prompt(system_prompt, user_prompt, "openai"),
                response_format={"type": "json_object"},
            )
        case _:
            raise ValueError(f"Unknown model for JSON: {model_name}")


def get_sector_details(url, pages, status_container=None):
    """Get all company links from sector pages."""
    company_links = []
    for i in range(1, pages + 1):
        page_link = url + "?page=" + str(i)
        site = Website(page_link)
        time.sleep(1)
        msg = f"Getting links from page {i} of {pages}"
        add_log(msg)
        if status_container:
            status_container.write(msg)
        for link in site.links:
            if link.startswith("/company/"):
                company_links.append("https://www.screener.in" + link)
    return company_links


def get_company_names(company_links, total_companies, status_container=None):
    """Get company names from their screener links."""
    company_names = []
    for i in range(len(company_links)):
        site = Website(company_links[i])
        time.sleep(1)
        company_names.append(site.title)
        msg = f"Getting company name {i + 1} of {total_companies}"
        add_log(msg)
        if status_container:
            status_container.write(msg)
    company = [title.split(" share price")[0] for title in company_names]
    return company


def get_subsector_details(site):
    """Extract market/sector links from a website."""
    screener_links = []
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


def get_sector_names(market_links):
    """Get sector and sub-sector names from market links."""
    names = []
    for link in market_links[-2:]:
        site = Website(link)
        time.sleep(1)
        title_text = clean_sector_title(site.title)
        names.append(title_text)
    if len(names) >= 2:
        return names[0], names[1]
    elif len(names) == 1:
        return names[0], names[0]
    return "Unknown", "Unknown"


# ============================================================================
# Section 3 - Default Prompts (from notebook)
# ============================================================================

# Prompt text lives in prompts/sector/<NAME>.md at the repo root and is
# loaded by the Full App's backend/services/prompts.py — edit the .md files,
# not this file. The names below are this app's aliases for those prompts.
import sys
from pathlib import Path

_FULL_APP_DIR = str(Path(__file__).resolve().parent.parent / "Full App")
if _FULL_APP_DIR not in sys.path:
    sys.path.insert(0, _FULL_APP_DIR)
from backend.services import prompts as _shared_prompts  # noqa: E402

DEFAULT_SYSTEM_PROMPT_SCREENER = _shared_prompts.DEFAULT_SYSTEM_PROMPT_SCREENER
DEFAULT_SYSTEM_PROMPT_SCORE    = _shared_prompts.DEFAULT_SYSTEM_PROMPT_SCORE
DEFAULT_SYSTEM_PROMPT_JSON     = _shared_prompts.DEFAULT_SYSTEM_PROMPT_JSON
user_prompt_screener           = _shared_prompts.user_prompt_screener_sector
user_prompt_score              = _shared_prompts.user_prompt_score
user_prompt_json               = _shared_prompts.user_prompt_json
NON_INTERACTIVE                = _shared_prompts.NON_INTERACTIVE


# ============================================================================
# Section 4 - Session State Init
# ============================================================================

DEFAULTS = {
    "url": "",
    "sector": "",
    "sector_name": "",
    "sub_sector": "",
    "pages": 0,
    "company_links": [],
    "company_list": [],
    "company_dict": {},
    "total_companies": 0,
    "folder_path": "",
    # Model choices
    "model_screener": "gpt4o",
    "model_score": "openai",
    "model_json": "gpt4o",
    # Editable prompts
    "sp_screener": DEFAULT_SYSTEM_PROMPT_SCREENER,
    "sp_score": DEFAULT_SYSTEM_PROMPT_SCORE,
    "sp_json": DEFAULT_SYSTEM_PROMPT_JSON,
    # Pipeline phase tracking
    "phase": "idle",  # idle, scraping, analysing, scoring, json_creating, done
    "current_company_idx": 0,
    "score_idx": 0,
    "json_idx": 0,
    # Results
    "final_results_json": [],
    "score_df": None,
    # Logs
    "logs": [],
    # Execution flags
    "run_pipeline": False,
    "stop_requested": False,
}

for key, val in DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = val


# ============================================================================
# Section 5 - Sidebar
# ============================================================================

with st.sidebar:
    st.title("📊 Full Sector Screener")
    st.markdown("---")

    st.session_state.url = st.text_input(
        "Screener.in Sector URL",
        value=st.session_state.url,
        placeholder="https://www.screener.in/market/IN06/IN0601/IN060103/IN060103001/",
    )

    # API status
    st.markdown("### API Status")
    if "api_status" not in st.session_state:
        test_sp = "You are an AI assistant"
        test_up = "Respond with your model name only"
        st.session_state.api_status = {}
        for model_label, model_key in [
            ("OpenAI", "openai"),
            ("GPT-4o", "gpt4o"),
            ("Gemini", "gemini"),
        ]:
            try:
                llm(test_sp, test_up, model_key)
                st.session_state.api_status[model_label] = True
            except Exception:
                st.session_state.api_status[model_label] = False

    for model_label, ok in st.session_state.api_status.items():
        if ok:
            st.success(f"{model_label}: Connected")
        else:
            st.error(f"{model_label}: Failed")

    st.markdown("---")
    st.markdown("### Model Selection")

    st.session_state.model_screener = st.selectbox(
        "Financial Data Extraction Model",
        MODEL_OPTIONS,
        index=MODEL_OPTIONS.index(st.session_state.model_screener),
        key="sel_model_screener",
    )
    st.session_state.model_score = st.selectbox(
        "Score Calculation Model",
        MODEL_OPTIONS,
        index=MODEL_OPTIONS.index(st.session_state.model_score),
        key="sel_model_score",
    )
    st.session_state.model_json = st.selectbox(
        "JSON Conversion Model",
        MODEL_OPTIONS,
        index=MODEL_OPTIONS.index(st.session_state.model_json),
        key="sel_model_json",
    )

    st.markdown("---")

    col_run, col_reset = st.columns(2)
    with col_run:
        run_clicked = st.button(
            "🚀 Run Analysis", use_container_width=True, type="primary"
        )
    with col_reset:
        if st.button("🔄 Reset All", use_container_width=True):
            for key, val in DEFAULTS.items():
                st.session_state[key] = val
            st.rerun()


# ============================================================================
# Section 6 - Main Display
# ============================================================================

st.title("Full Sector Screener Pipeline")

# Info bar — responsive layout for long titles
if st.session_state.sector:
    col1, col2 = st.columns(2)
    with col1:
        st.markdown(f"**Sector:** {st.session_state.sector}")
        st.markdown(f"**Category:** {st.session_state.sector_name}")
    with col2:
        st.markdown(f"**Sub-Category:** {st.session_state.sub_sector}")
        st.markdown(f"**Total Companies:** {st.session_state.total_companies}")

# Edit Prompts (main page expander)
with st.expander("📝 Edit System Prompts", expanded=False):
    prompt_tab1, prompt_tab2, prompt_tab3 = st.tabs(
        ["Screener Extraction", "Score Calculation", "JSON Conversion"]
    )
    with prompt_tab1:
        st.session_state.sp_screener = st.text_area(
            "Screener System Prompt",
            value=st.session_state.sp_screener,
            height=250,
            key="ta_sp_screener",
        )
    with prompt_tab2:
        st.session_state.sp_score = st.text_area(
            "Score System Prompt",
            value=st.session_state.sp_score,
            height=250,
            key="ta_sp_score",
        )
    with prompt_tab3:
        st.session_state.sp_json = st.text_area(
            "JSON System Prompt",
            value=st.session_state.sp_json,
            height=250,
            key="ta_sp_json",
        )
    if st.button("Reset Prompts to Defaults"):
        st.session_state.sp_screener = DEFAULT_SYSTEM_PROMPT_SCREENER
        st.session_state.sp_score = DEFAULT_SYSTEM_PROMPT_SCORE
        st.session_state.sp_json = DEFAULT_SYSTEM_PROMPT_JSON
        st.rerun()

# Tabs for results
tab_status, tab_scores, tab_companies, tab_logs = st.tabs(
    ["📡 Execution Status", "📊 Final Scores", "🏢 Company Details", "📋 Logs"]
)

# ============================================================================
# Section 7 - Pipeline Execution
# ============================================================================

if run_clicked:
    url = st.session_state.url.strip()
    if not url:
        st.error("Please enter a Screener.in sector URL in the sidebar.")
    else:
        st.session_state.logs = []
        st.session_state.final_results_json = []
        st.session_state.score_df = None

        with tab_status:
            # ── Phase 1: Scrape sector info ──
            with st.status("Phase 1: Scraping sector information...", expanded=True) as phase1:
                st.write("Connecting to Screener.in...")
                add_log("Phase 1: Scraping sector URL...")

                try:
                    site = Website(url)
                    pages = site.get_pages()
                    sector = site.get_title()

                    st.session_state.pages = pages
                    st.session_state.sector = sector

                    st.write(f"**Analysing:** {sector}")
                    st.write(f"**Total pages to be analysed:** {pages}")
                    add_log(f"Analysing: {sector}")
                    add_log(f"Total pages to be analysed: {pages}")

                    # Create folder for sector
                    base_path = SECTOR_DIR
                    try:
                        folder_path = os.path.join(base_path, sector)
                        os.makedirs(folder_path, exist_ok=True)
                    except Exception:
                        safe_name = re.sub(r'[<>:"/\\|?*;]', "_", sector)
                        folder_path = os.path.join(base_path, safe_name)
                        os.makedirs(folder_path, exist_ok=True)
                    st.session_state.folder_path = folder_path
                    add_log(f"Folder created at: {folder_path}")

                    phase1.update(label="Phase 1: Sector info scraped", state="complete")
                except Exception as e:
                    add_log(f"ERROR in Phase 1: {e}")
                    phase1.update(label=f"Phase 1: Failed - {e}", state="error")
                    st.stop()

            # ── Phase 2: Get company links ──
            with st.status("Phase 2: Getting company links...", expanded=True) as phase2:
                try:
                    company_links = get_sector_details(url, pages, phase2)
                    total_companies = len(company_links)
                    st.session_state.company_links = company_links
                    st.session_state.total_companies = total_companies

                    st.write(f"**Total companies to analyse:** {total_companies}")
                    add_log(f"Total companies to analyse: {total_companies}")

                    phase2.update(label=f"Phase 2: Found {total_companies} companies", state="complete")
                except Exception as e:
                    add_log(f"ERROR in Phase 2: {e}")
                    phase2.update(label=f"Phase 2: Failed - {e}", state="error")
                    st.stop()

            # ── Phase 3: Get company names ──
            with st.status("Phase 3: Getting company names...", expanded=True) as phase3:
                try:
                    company_list = get_company_names(
                        company_links, total_companies, phase3
                    )
                    st.session_state.company_list = company_list

                    company_dict = dict(zip(company_list, company_links))
                    st.session_state.company_dict = company_dict

                    st.write("**Companies found:**")
                    st.write(", ".join(company_list))
                    add_log(f"Company list: {company_list}")

                    phase3.update(label=f"Phase 3: Named {len(company_list)} companies", state="complete")
                except Exception as e:
                    add_log(f"ERROR in Phase 3: {e}")
                    phase3.update(label=f"Phase 3: Failed - {e}", state="error")
                    st.stop()

            # ── Phase 4: Get sector & sub-sector names ──
            with st.status("Phase 4: Getting sector classification...", expanded=True) as phase4:
                try:
                    last_company_site = Website(company_links[-1])
                    market_links = get_subsector_details(last_company_site)
                    sector_name, sub_sector = get_sector_names(market_links)
                    st.session_state.sector_name = sector_name
                    st.session_state.sub_sector = sub_sector

                    st.write(f"**Analysing Sector:** {sector_name}")
                    st.write(f"**Subcategory:** {sub_sector}")
                    add_log(f"Analysing Sector: {sector_name}, Subcategory: {sub_sector}")

                    phase4.update(label="Phase 4: Sector classification done", state="complete")
                except Exception as e:
                    add_log(f"ERROR in Phase 4: {e}")
                    phase4.update(label=f"Phase 4: Failed - {e}", state="error")
                    st.stop()

            # ── Phase 5: Financial data extraction for each company ──
            folder_path = st.session_state.folder_path
            with st.status("Phase 5: Extracting financial data for all companies...", expanded=True) as phase5:
                progress_bar = st.progress(0, text="Starting financial extraction...")
                max_runs = 100
                run_count = 0

                for i in range(len(company_links)):
                    if run_count >= max_runs:
                        break

                    file_name = company_list[i] + ".txt"
                    full_path = os.path.join(folder_path, file_name)

                    if not os.path.exists(full_path):
                        msg = f"Analysing {company_list[i]} on {company_links[i]}. Currently on {i + 1} out of {total_companies}"
                        st.write(msg)
                        add_log(msg)
                        progress_bar.progress(
                            (i + 1) / total_companies,
                            text=f"Extracting: {company_list[i]} ({i + 1}/{total_companies})",
                        )

                        time.sleep(1)
                        try:
                            company_site = Website(company_links[i])
                            result = llm(
                                st.session_state.sp_screener,
                                user_prompt_screener(company_site.text),
                                st.session_state.model_screener,
                            )
                            with open(full_path, "w", encoding="utf-8") as f:
                                f.write(result)
                            add_log(f"Saved {company_list[i]} data to {full_path}")
                            run_count += 1
                        except Exception as e:
                            add_log(f"ERROR extracting {company_list[i]}: {e}")
                            st.write(f"⚠️ Error extracting {company_list[i]}: {e}")
                    else:
                        msg = f"Skipped writing {company_list[i]} — file already exists at {full_path}"
                        st.write(msg)
                        add_log(msg)
                        progress_bar.progress(
                            (i + 1) / total_companies,
                            text=f"Skipped (cached): {company_list[i]}",
                        )

                progress_bar.progress(1.0, text="Financial extraction complete!")
                phase5.update(label=f"Phase 5: Extracted data for {total_companies} companies", state="complete")

            # ── Phase 6: Score calculation ──
            with st.status("Phase 6: Calculating scores for all companies...", expanded=True) as phase6:
                # Read all txt files
                file_names = []
                file_contents = []
                for filename in os.listdir(folder_path):
                    if filename.endswith(".txt") and not filename.endswith("_Score.txt"):
                        file_path_full = os.path.join(folder_path, filename)
                        try:
                            with open(file_path_full, "r", encoding="utf-8") as f:
                                content = f.read()
                            base_name = os.path.splitext(filename)[0]
                            file_names.append(base_name)
                            file_contents.append(content)
                        except Exception as e:
                            add_log(f"Error reading {file_path_full}: {e}")

                progress_bar2 = st.progress(0, text="Starting score calculation...")

                for i in range(len(file_names)):
                    base_name = file_names[i]
                    score_file_name = base_name + "_Score.txt"
                    score_full_path = os.path.join(folder_path, score_file_name)

                    # Check file size - skip if > 20KB (likely already a score file)
                    source_path = os.path.join(folder_path, base_name + ".txt")
                    size_kb = os.path.getsize(source_path) / 1024 if os.path.exists(source_path) else 0

                    if os.path.exists(score_full_path) or size_kb > 20:
                        msg = f"Skipping {score_file_name}, already exists."
                        st.write(msg)
                        add_log(msg)
                        progress_bar2.progress(
                            (i + 1) / len(file_names),
                            text=f"Skipped: {base_name}",
                        )
                        continue

                    msg = f"Score Calculating for {file_names[i]}"
                    st.write(msg)
                    add_log(msg)
                    progress_bar2.progress(
                        (i + 1) / len(file_names),
                        text=f"Scoring: {file_names[i]} ({i + 1}/{len(file_names)})",
                    )

                    try:
                        up = user_prompt_score(file_names[i], sector, file_contents[i])
                        result = llm(
                            st.session_state.sp_score,
                            up,
                            st.session_state.model_score,
                        )
                        result = "\n".join(line.rstrip() for line in result.splitlines())
                        time.sleep(1)
                        with open(score_full_path, "w", encoding="utf-8") as f:
                            f.write(result)
                        add_log(f"Saved score for {file_names[i]}")
                    except Exception as e:
                        add_log(f"ERROR scoring {file_names[i]}: {e}")
                        st.write(f"⚠️ Error scoring {file_names[i]}: {e}")

                progress_bar2.progress(1.0, text="Score calculation complete!")
                phase6.update(label=f"Phase 6: Scored {len(file_names)} companies", state="complete")

            # ── Phase 7: JSON creation ──
            with st.status("Phase 7: Creating structured JSON summaries...", expanded=True) as phase7:
                # Re-read score files
                score_file_names = []
                score_file_contents = []
                for filename in os.listdir(folder_path):
                    if filename.endswith("_Score.txt"):
                        file_path_full = os.path.join(folder_path, filename)
                        try:
                            with open(file_path_full, "r", encoding="utf-8") as f:
                                content = f.read()
                            base_name = os.path.splitext(filename)[0]
                            score_file_names.append(base_name)
                            score_file_contents.append(content)
                        except Exception as e:
                            add_log(f"Error reading {file_path_full}: {e}")

                # Progress file for resumability
                progress_file = os.path.join(folder_path, "progress.json")
                if os.path.exists(progress_file):
                    with open(progress_file, "r") as f:
                        final_results = json.load(f)
                    add_log(f"Resumed from existing progress. Already processed: {len(final_results)} files")
                else:
                    final_results = []

                start_index = len(final_results)
                progress_bar3 = st.progress(
                    start_index / max(len(score_file_names), 1),
                    text="Starting JSON creation...",
                )

                for i in range(start_index, len(score_file_names)):
                    msg = f"JSON Creation for {score_file_names[i]}"
                    st.write(msg)
                    add_log(msg)
                    progress_bar3.progress(
                        (i + 1) / len(score_file_names),
                        text=f"JSON: {score_file_names[i]} ({i + 1}/{len(score_file_names)})",
                    )

                    try:
                        up = user_prompt_json(score_file_contents[i])
                        content = llm_json(st.session_state.sp_json, up, st.session_state.model_json)
                        final_temp = json.loads(content)
                        final_results.append(final_temp)

                        # Save progress
                        with open(progress_file, "w") as f:
                            json.dump(final_results, f, indent=2)
                        add_log(f"Successfully processed: {score_file_names[i]}")
                    except Exception as e:
                        add_log(f"ERROR JSON for {score_file_names[i]}: {e}")
                        st.write(f"⚠️ Error creating JSON for {score_file_names[i]}: {e}")

                st.session_state.final_results_json = final_results
                progress_bar3.progress(1.0, text="JSON creation complete!")
                phase7.update(label=f"Phase 7: Created JSON for {len(final_results)} companies", state="complete")

            # ── Phase 8: Save final files (JSON, CSV) and build score dataframe ──
            with st.status("Phase 8: Saving final results...", expanded=True) as phase8:
                try:
                    # Save sector JSON
                    json_file_name = sector + ".json"
                    try:
                        json_full_path = os.path.join(folder_path, json_file_name)
                        with open(json_full_path, "w", encoding="utf-8") as json_file:
                            json.dump(final_results, json_file, ensure_ascii=False, indent=2)
                        add_log(f"File saved to {json_full_path}")
                    except Exception:
                        safe_name = re.sub(r'[<>:"/\\|?*;]', "_", sector)
                        json_full_path = os.path.join(folder_path, safe_name + ".json")
                        with open(json_full_path, "w", encoding="utf-8") as json_file:
                            json.dump(final_results, json_file, ensure_ascii=False, indent=2)
                        add_log(f"File saved to {json_full_path}")

                    st.write(f"Saved JSON: {json_full_path}")

                    # Build dataframe
                    if final_results:
                        df = pd.DataFrame(final_results)
                        score_df = df[["company", "score"]].copy()
                        score_df["Sector"] = sector
                        score_df["url"] = score_df["company"].map(
                            st.session_state.company_dict
                        )
                        score_df = score_df.sort_values(by="score", ascending=False)
                        st.session_state.score_df = score_df

                        # Save CSV
                        csv_file_name = sector + ".csv"
                        try:
                            csv_full_path = os.path.join(folder_path, csv_file_name)
                            score_df.to_csv(csv_full_path, index=False, encoding="utf-8-sig")
                            add_log(f"CSV saved to {csv_full_path}")
                        except Exception:
                            safe_name = re.sub(r'[<>:"/\\|?*;]', "_", sector)
                            csv_full_path = os.path.join(folder_path, safe_name + ".csv")
                            score_df.to_csv(csv_full_path, index=False, encoding="utf-8-sig")
                            add_log(f"CSV saved to {csv_full_path}")

                        st.write(f"Saved CSV: {csv_full_path}")

                    phase8.update(label="Phase 8: All files saved!", state="complete")
                    add_log("Pipeline completed successfully!")
                except Exception as e:
                    add_log(f"ERROR in Phase 8: {e}")
                    phase8.update(label=f"Phase 8: Failed - {e}", state="error")

        st.rerun()


# ============================================================================
# Section 8 - Results Display (persists across reruns)
# ============================================================================

with tab_scores:
    if st.session_state.score_df is not None:
        score_df = st.session_state.score_df

        st.markdown(f"### {st.session_state.sector} - Company Scores")
        st.markdown(f"**Sector:** {st.session_state.sector_name} | **Sub-Category:** {st.session_state.sub_sector}")

        # Score summary metrics
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Total Companies", len(score_df))
        col2.metric("Avg Score", f"{score_df['score'].mean():.1f}")
        col3.metric("Top Score", f"{score_df['score'].max()}")
        col4.metric("Lowest Score", f"{score_df['score'].min()}")

        st.markdown("---")

        # Color-coded dataframe
        def color_score(val):
            if val >= 75:
                return "background-color: #2d6a4f; color: white"
            elif val >= 60:
                return "background-color: #52b788; color: white"
            elif val >= 40:
                return "background-color: #f4a261; color: black"
            else:
                return "background-color: #e76f51; color: white"

        styled_df = score_df.style.applymap(color_score, subset=["score"])
        st.dataframe(
            styled_df,
            use_container_width=True,
            height=min(len(score_df) * 40 + 40, 600),
        )

        # Bar chart
        st.markdown("### Score Distribution")
        chart_df = score_df[["company", "score"]].set_index("company")
        st.bar_chart(chart_df, horizontal=True, height=max(len(score_df) * 25, 400))

    else:
        st.info("Run the pipeline to see final scores here.")

with tab_companies:
    if st.session_state.final_results_json:
        st.markdown("### Individual Company Analysis")

        for entry in st.session_state.final_results_json:
            company = entry.get("company", "Unknown")
            score = entry.get("score", "N/A")
            explanation = entry.get("explanation", "")
            metrics = entry.get("key_metrics", {})
            sector_label = entry.get("sector", "")

            with st.expander(f"**{company}** — Score: {score}/100", expanded=False):
                st.markdown(f"**Sector:** {sector_label}")
                st.markdown(f"**Score:** {score}/100")
                st.markdown(f"**Explanation:** {explanation}")
                if metrics:
                    st.markdown("**Key Metrics:**")
                    metrics_df = pd.DataFrame(
                        list(metrics.items()), columns=["Metric", "Value"]
                    )
                    st.table(metrics_df)
    else:
        st.info("Run the pipeline to see company details here.")

with tab_logs:
    if st.session_state.logs:
        log_text = "\n".join(st.session_state.logs)
        st.code(log_text, language="text")
    else:
        st.info("No logs yet. Run the pipeline to see execution logs.")
