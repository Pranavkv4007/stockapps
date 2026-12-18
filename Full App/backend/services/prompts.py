"""
All pipeline prompts, loaded from the repo-root prompts/ folder:
  prompts/sector/<NAME>.md      — sector pipeline
  prompts/individual/<NAME>.md  — individual pipeline
  prompts/shared/<NAME>.md      — text appended to every LLM call (NON_INTERACTIVE)
Each file is named after the constant / function below. System prompts are
used verbatim; user-prompt files are templates whose {placeholders} are filled
by the matching function. Files are read as-is (keep their exact whitespace).
"""
import re
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def load_prompt(pipeline, name):
    with open(PROMPTS_DIR / pipeline / f"{name}.md", encoding="utf-8") as f:
        return f.read()


def _render(pipeline, name, **values):
    """Fill {key} placeholders in one pass; values are never re-scanned."""
    template = load_prompt(pipeline, name)
    return _PLACEHOLDER_RE.sub(
        lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0),
        template,
    )


def _today():
    from datetime import datetime
    return datetime.now().strftime("%d %B %Y")


# Appended to the system prompt of every LLM call (all providers) by the llm()
# dispatchers: the chain is unattended, so the model must never stop to ask.
NON_INTERACTIVE = load_prompt("shared", "NON_INTERACTIVE")


# ============================================================================
# SECTOR PROMPTS (prompts/sector/)
# ============================================================================

DEFAULT_SYSTEM_PROMPT_SCREENER = load_prompt("sector", "DEFAULT_SYSTEM_PROMPT_SCREENER")
DEFAULT_SYSTEM_PROMPT_SCORE = load_prompt("sector", "DEFAULT_SYSTEM_PROMPT_SCORE")
DEFAULT_SYSTEM_PROMPT_JSON = load_prompt("sector", "DEFAULT_SYSTEM_PROMPT_JSON")


def user_prompt_screener_sector(site_text):
    """Generate user prompt for sector screener extraction. Uses pre-scraped text."""
    return _render("sector", "user_prompt_screener_sector", site_text=site_text)


def user_prompt_score(company_name, sector, financial_summary):
    return _render("sector", "user_prompt_score", company_name=company_name, sector=sector,
                   financial_summary=financial_summary, today=_today())


def user_prompt_json(result):
    return _render("sector", "user_prompt_json", result=result)


# ============================================================================
# INDIVIDUAL PROMPTS (prompts/individual/)
# ============================================================================

DEFAULT_SYSTEM_PROMPT_SCREENER_IND = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_SCREENER_IND")
DEFAULT_SYSTEM_PROMPT_JSON_IND = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_JSON_IND")
DEFAULT_SYSTEM_PROMPT_KPI = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_KPI")
DEFAULT_SYSTEM_PROMPT_KPI_CAL = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_KPI_CAL")
DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH")
DEFAULT_SYSTEM_PROMPT_FINAL = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_FINAL")
DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE")
# Step 4 post-processing: KPI table -> clean JSON of numeric values (not user-editable)
DEFAULT_SYSTEM_PROMPT_KPI_CLEAN = load_prompt("individual", "DEFAULT_SYSTEM_PROMPT_KPI_CLEAN")


# ============================================================================
# INDIVIDUAL USER PROMPT GENERATORS
# ============================================================================


def user_prompt_screener_ind(site_text):
    """Generate user prompt for individual screener data extraction."""
    return _render("individual", "user_prompt_screener_ind", site_text=site_text)


def create_user_json(scraped_text):
    return _render("individual", "create_user_json", scraped_text=scraped_text)


def user_prompts_kpi(sector_name, sub_sector=None, region="INDIA"):
    return _render(
        "individual", "user_prompts_kpi",
        sector_name=sector_name,
        sub_sector_line=f"**Sub-sector Focus:** {sub_sector}\n" if sub_sector else "",
        region_line=f"**Regional Context:** {region} (consider local regulatory requirements)\n" if region else "",
    )


def user_prompts_kpi_cal(financial_data, sector_kpi_json):
    return _render("individual", "user_prompts_kpi_cal",
                   financial_data=financial_data, sector_kpi_json=sector_kpi_json)


def user_prompts_gemini_search(company_name, sector_kpi_json):
    return _render("individual", "user_prompts_gemini_search",
                   company_name=company_name, sector_kpi_json=sector_kpi_json)


def user_prompt_kpi_clean(kpi_values):
    return _render("individual", "user_prompt_kpi_clean", kpi_values=kpi_values)


def create_user_prompt_final(
    company_name, sector, subsector, financial_summary, sector_kpis_ratios
):
    return _render("individual", "create_user_prompt_final",
                   company_name=company_name, sector=sector, subsector=subsector,
                   financial_summary=financial_summary, sector_kpis_ratios=sector_kpis_ratios,
                   today=_today())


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


def _walkthetalk_company_context(company_name, screener_url=None, annual_actuals=None):
    """Additive block for the Walk the Talk prompts: listing identity + reported actuals."""
    if not screener_url and not annual_actuals:
        return ""
    block = f"""

### CRITICAL: COMPANY IDENTITY & REPORTED ACTUALS (non-negotiable — overrides anything above)
- {company_name} is a company **LISTED on NSE/BSE**{f" (Screener.in page: {screener_url})" if screener_url else ""}. Do NOT describe it as private or unlisted, and do NOT analyse a different entity with a similar name. If it listed recently, its DRHP/RHP/prospectus and post-listing earnings calls are primary sources of guidance.
- **Coverage override:** cover FY20 through the LATEST fiscal year in the table below (e.g. FY26 if present) — never stop at an earlier year. A multi-year target (e.g. "₹1,000 Cr turnover by FY26") goes in the row of its TARGET year and is compared against that year's actual."""
    if annual_actuals:
        block += f"""
- **Actual Outcome source:** the table below holds the company's reported annual figures from Screener.in. Use these EXACT figures for every 'Actual Outcome' cell. Do NOT replace them with numbers from web search or memory — use search ONLY to find what management GUIDED. Screener 'Sales' = Revenue from Operations.

{annual_actuals}

- SELF-CHECK before output: "Does every revenue/profit number in my Actual Outcome column appear in the table above for that same year?" If not, fix it."""
    return block


def user_prompt_walkthetalk(company_name, screener_url=None, annual_actuals=None):
    return (_render("individual", "user_prompt_walkthetalk", company_name=company_name, today=_today())
            + _walkthetalk_company_context(company_name, screener_url, annual_actuals))


def user_prompt_walkthetalk_search(company_name, screener_url=None, annual_actuals=None):
    """Search-grounded variant — used when Gemini Search grounding is active."""
    return (_render("individual", "user_prompt_walkthetalk_search", company_name=company_name,
                    today=_today())
            + _walkthetalk_company_context(company_name, screener_url, annual_actuals))


def prompt_concall_score(company_name, concall_analysis, data_source: str = "llm_synthesis"):
    confidence_banner = (
        "**Data Confidence: HIGH** — Input was produced by Gemini with live Google Search grounding. "
        "Guidance entries are sourced from actual concall transcripts or official filings fetched at runtime."
        if data_source == "gemini_search"
        else
        "**Data Confidence: HIGH** — Input was produced by OpenAI with live web search grounding. "
        "Guidance entries are sourced from actual concall transcripts or official filings fetched at runtime."
        if data_source == "openai_search"
        else
        "**Data Confidence: HIGH** — Input was produced by Claude with live web search grounding. "
        "Guidance entries are sourced from actual concall transcripts or official filings fetched at runtime."
        if data_source == "claude_search"
        else
        "**Data Confidence: LOW** — Input was produced by LLM synthesis from training data; no live concall transcripts were fetched. "
        "Guidance targets marked 'inferred' were not verified against actual transcripts. "
        "Treat the final credibility score as directional only, not auditable."
    )
    data_confidence = ("HIGH — search-grounded" if data_source in ("gemini_search", "openai_search", "claude_search")
                       else "LOW — synthesized from training data, not auditable")
    return _render("individual", "prompt_concall_score", company_name=company_name,
                   concall_analysis=concall_analysis, confidence_banner=confidence_banner,
                   data_confidence=data_confidence)


# ============================================================================
# WALK THE TALK SEARCH — best of N (shared by the Full App and both Streamlit apps)
# ============================================================================
# Web search recall varies run to run: the same company and date can return a table
# full of on-record guidance or one that is all "Guidance not found", which turns the
# credibility score into N/A. Step 6 therefore repeats the search (up to
# WTT_SEARCH_ATTEMPTS) and keeps the result with the most explicit-guidance rows,
# stopping early once a result has WTT_ENOUGH_EXPLICIT_ROWS.

WTT_SEARCH_ATTEMPTS = 3
WTT_ENOUGH_EXPLICIT_ROWS = 3
_NO_GUIDANCE_RE = re.compile(
    r"guidance not found|inferred from outcomes|not explicitly|no explicit", re.IGNORECASE
)
_FY_CELL_RE = re.compile(r"FY\s*'?\d{2}", re.IGNORECASE)


def count_explicit_guidance_rows(walkthetalk_text):
    """Number of Walk the Talk table rows (Year/Period cell names an FY) whose
    Management Guidance cell is not a 'guidance not found / inferred' placeholder."""
    n = 0
    for line in (walkthetalk_text or "").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not _FY_CELL_RE.search(cells[0]):
            continue
        if cells[1] and not _NO_GUIDANCE_RE.search(cells[1]):
            n += 1
    return n


def best_walkthetalk_search(search_once, log=None, attempts=WTT_SEARCH_ATTEMPTS):
    """Call search_once() up to `attempts` times; return the text with the most explicit
    guidance rows. Re-raises the last error only if every attempt failed, so the
    caller's LLM-synthesis fallback still runs."""
    best, best_n, last_err = None, -1, None
    for i in range(1, attempts + 1):
        try:
            text = search_once()
        except Exception as e:  # noqa: BLE001 — any search failure counts as a failed attempt
            last_err = e
            if log:
                log(f"Walk the Talk search attempt {i}/{attempts} failed: {e}")
            continue
        n = count_explicit_guidance_rows(text)
        if log:
            log(f"Walk the Talk search attempt {i}/{attempts}: {n} explicit guidance row(s).")
        if n > best_n:
            best, best_n = text, n
        if n >= WTT_ENOUGH_EXPLICIT_ROWS:
            break
    if best is None:
        raise last_err or ValueError("Walk the Talk search returned nothing.")
    return best


# ============================================================================
# DEFAULT PROMPT COLLECTIONS (for API endpoints)
# ============================================================================

SECTOR_DEFAULTS = {
    "screener": DEFAULT_SYSTEM_PROMPT_SCREENER,
    "score": DEFAULT_SYSTEM_PROMPT_SCORE,
    "json": DEFAULT_SYSTEM_PROMPT_JSON,
}

INDIVIDUAL_DEFAULTS = {
    "screener": DEFAULT_SYSTEM_PROMPT_SCREENER_IND,
    "json": DEFAULT_SYSTEM_PROMPT_JSON_IND,
    "kpi": DEFAULT_SYSTEM_PROMPT_KPI,
    "kpi_cal": DEFAULT_SYSTEM_PROMPT_KPI_CAL,
    "gemini_search": DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH,
    "final": DEFAULT_SYSTEM_PROMPT_FINAL,
    "concall_score": DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE,
}
