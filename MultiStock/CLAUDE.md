# CLAUDE.md — MultiStock (Set-of-Stocks Analysis Pipeline)

Streamlit app that takes a user-supplied **list** of Screener.in company URLs (an arbitrary watchlist, not one sector) and runs the individual-stock 8-step pipeline on each company, then adds a 9th "Set Comparison" step that ranks and narrates the results as a group.

This is the third sibling of `individual/` (one company) and `FullScreener/` (one sector's companies, auto-discovered). MultiStock's input shape is the "exception" the other two don't cover: a user-curated set of tickers that may span multiple sectors.

## Commands

```bash
# Launch (activates venv, runs streamlit)
run.bat

# Or manually
cd Apps_link
.venv\Scripts\activate
streamlit run MultiStock\MultiStockApp.py
```

## Architecture

**Single-file app** (`MultiStockApp.py`), organized into 8 sections:

1. **Imports & Config** — model constants from `models.json`, cached OpenAI/Gemini/Claude client init, safety-cap constants
2. **Utility Functions** — `Website` scraper, `llm()` dispatcher, web search helpers (`web_search_llm` / `openai_llm_search` / Gemini Search), text cleaning, and score-extraction / tier / signal helpers (copied verbatim from `Full App/backend/services/individual_service.py`)
3. **Default Prompts**: Steps 1-7 use the shared prompt files in `prompts/individual/`, the same ones `individual/IndividualStockApp.py` and the Full App load. They are imported as `_shared_prompts` aliases. Added to these is a new 8th prompt (`DEFAULT_SYSTEM_PROMPT_SET_COMPARISON`) for the set-level ranking step
4. **Input Parsing & Set-Level File Helpers** — `parse_stock_list()`, set-name sanitization, `Stock_Sets/{set}/progress.json` load/save, combined CSV/JSON writer
5. **Session State** — `DEFAULTS` dict; per-run results live in `companies_summary` (list of dicts), not one flat key per field
6. **Sidebar** — set name, URL-list textarea, safety cap, API status, per-step model selectors, confirm-and-run checkbox
7. **Pipeline Execution** — loops the 8-step per-company pipeline over the parsed list, then runs Step 8 once over all completed companies
8. **Results Display** — 3 tabs: Set Comparison (ranked table + narrative), Company Details (per-company financial/Walk-the-Talk/concall tabs), Logs

### Pipeline

For each company in the list, Steps 1-7 are **identical** to `individual/IndividualStockApp.py` (same prompts, same model defaults, same output files) — see that folder's CLAUDE.md for the step-by-step data flow. MultiStock adds:

```
Step 8 (once, after all companies): Set Comparison — takes each company's
  {overall_score, concall_score, tier, signal, notes} and produces a ranked,
  narrated comparison. It NEVER recalculates or adjusts a score — it only
  organizes scores the per-company pipeline already produced.
```

### Key Patterns

- **Per-company caching, three levels deep**: if `Individual_Stocks/{Company}.txt` already exists, Steps 1-5 are skipped entirely for that company; independently, `_concall.txt` and `_concall_score.txt` are each skipped if already present. A `Stock_Sets/{set}/progress.json` also remembers which URLs are fully done for *this set name*, so re-running the same set with a longer list only processes the new additions — no re-scraping of already-done companies.
- **Safety cap**: `MAX_COMPANIES_DEFAULT = 15`, `MAX_COMPANIES_HARD_CAP = 30` (this app's own limit, not a change to the sector pipeline's 100-call cap). A confirmation checkbox must be ticked before the Run button is enabled.
- **Rate limiting**: `time.sleep(1)` between companies' scraping, matching the repo-wide convention.
- **Output reuses existing conventions**: per-company files land in `Individual_Stocks/{Company}.txt` / `_concall.txt` / `_concall_score.txt` — identical filenames to what `individual/IndividualStockApp.py` would produce, so a MultiStock run's companies show up automatically in `Visualizations/Individualscoreapp.py`, the Full App dashboard, and `/data-doctor`. Only the *comparison* artifact is new (see Output below).

### Input

- Set Name (used to name the output folder/files)
- A textarea of Screener.in company URLs, one per line — bare ticker codes (e.g. `TCS`) are expanded to `https://www.screener.in/company/{CODE}/consolidated/`
- Model choices per step (8 selectable models)
- 8 editable system prompts

### Output Directories

- `Sector/{sub_sector}/` — cached Step 1 financial text (shared with `individual/`)
- `Individual_Stocks/` — per-company reports, same 3-file convention as `individual/` (Trap #5 in root CLAUDE.md still applies — never write any other suffix here)
- `Stock_Sets/{set_name}/` — **new to this app**: `{set_name}.csv` (company, score, concall_score, sector, sub_sector, tier, signal, url), `{set_name}.json` (per-company summary + comparison narrative), `{set_name}_comparison.txt` (Step 8 output), `progress.json` (per-set resumability)

Note: the `Stock_Sets/` CSV is **not** run through the sector pipeline's `floor(max/10)*10` filter — that filter assumes all rows share one sector's scale, which doesn't hold for an arbitrary cross-sector set.

## Files

- `MultiStockApp.py` — the app
- `run.bat` — launcher
- `CLAUDE.md` — this file

## Law #1 note (see root CLAUDE.md)

Steps 1-7 prompts are no longer copied here. They load from `prompts/individual/*.md`, which is the single source shared with the other apps. The score-extraction / tier / signal functions are still copies of `Full App/backend/services/individual_service.py` and remain in the Law #1 map. Any edit to them must land here in the same commit, and `/prompt-sync audit` checks them. The Step 8 "Set Comparison" prompt is unique to this app (not duplicated elsewhere) but still follows the repo's additive-guard-block convention going forward.

## Environment

- Python venv at `../.venv/`
- API keys in `../.env`: `OPENAI_API_KEY`, `GOOGLE_API_KEY`, optional `ANTHROPIC_API_KEY`
- Windows-only `run.bat` launcher
