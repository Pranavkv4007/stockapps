# Prompts — Stock Analysis Apps

Central reference for every LLM prompt used across the monorepo. The sector and individual pipeline prompts live as files in `sector/` and `individual/`, loaded by the Full App and every Streamlit app. Those files are the only copy of that text.

## Live Prompt Files (loaded by the Full App)

`sector/` and `individual/` hold the **actual prompt text** the Full App sends to the LLM. `Full App/backend/services/prompts.py` loads them; each file is named after the constant or function that loads it:

| Folder | Files |
|---|---|
| `shared/` | `NON_INTERACTIVE` — appended to the system prompt of every LLM call (all providers, all apps) |
| `sector/` | `DEFAULT_SYSTEM_PROMPT_SCREENER`, `DEFAULT_SYSTEM_PROMPT_SCORE`, `DEFAULT_SYSTEM_PROMPT_JSON`, `user_prompt_screener_sector`, `user_prompt_score`, `user_prompt_json` |
| `individual/` | `DEFAULT_SYSTEM_PROMPT_SCREENER_IND`, `DEFAULT_SYSTEM_PROMPT_JSON_IND`, `DEFAULT_SYSTEM_PROMPT_KPI`, `DEFAULT_SYSTEM_PROMPT_KPI_CAL`, `DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH`, `DEFAULT_SYSTEM_PROMPT_FINAL`, `DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE`, `DEFAULT_SYSTEM_PROMPT_KPI_CLEAN`, `user_prompt_screener_ind`, `create_user_json`, `user_prompts_kpi`, `user_prompts_kpi_cal`, `user_prompts_gemini_search`, `user_prompt_kpi_clean`, `create_user_prompt_final`, `user_prompt_walkthetalk`, `user_prompt_walkthetalk_search`, `prompt_concall_score` |

- `individual/user_prompt_valuation_scenarios.md` is not a pipeline step: it is the default prompt of `Full App/backend/services/company_json_service.py` (one company → Bear/Neutral/Bull valuation JSON via Gemini 3.1 Pro, thinking medium). Placeholders `{company}`, `{ticker}` (NSE/BSE codes from the Step-1 `Sector/*/{Company}.txt`), `{analysis_date}` (the financial report's file date, `DD-Mon-YYYY`; required by this template), `{financial_text}`, `{concall_score_text}`; its OUTPUT FORMAT key names must match `VALUATION_SCHEMA` in that file.
- `DEFAULT_SYSTEM_PROMPT_*.md` are sent verbatim. The other files are templates. The matching function fills `{placeholder}` tokens such as `{company_name}`, `{today}` and `{financial_summary}`. Keep every placeholder when you edit.
- Files are read byte-for-byte, so leading and trailing newlines are part of the prompt.
- Some text is chosen in code and stays in `prompts.py`: the concall Data Confidence banners, the Walk the Talk company-identity/actuals block (`_walkthetalk_company_context`), and the optional sub-sector/region lines of `user_prompts_kpi`.
- System prompts load when the server starts, so restart after editing them. Each user-prompt template is reread on every call.
- The Streamlit apps (`FullScreener/Fullscreener_app.py`, `individual/IndividualStockApp.py`, `MultiStock/MultiStockApp.py` Steps 1-7) import these prompts through `_shared_prompts` aliases, so one edit here changes every app. Restart a Streamlit app after editing a system prompt. `/prompt-sync audit` checks that each app still uses the shared files.

## Reference Docs in This Folder

| File | Pipeline | Prompts Covered |
|------|----------|-----------------|
| `sector_pipeline.md` | Sector Screener (FullScreener / Full App) | Map only: phase → prompt files → placeholders (no prompt text) |
| `individual_pipeline.md` | Individual Stock (individual / MultiStock / Full App) | Map only: step → prompt files → placeholders, plus search/fallback and plumbing notes |
| `multi_stock_pipeline.md` | MultiStock Step 8 (MultiStock/MultiStockApp.py) | Full text of the Set Comparison prompt, which still lives in code |
| `transcript_rag.md` | Concall RAG Scorer (individual/transcript_scorer.py) | Full text of the RAG user prompt + 7 retrieval queries, which still live in code |

## Pipeline Overview

### Sector Pipeline (8 phases)
```
Phase 1-4  : Scraping & link extraction (no LLM)
Phase 5    : LLM extracts financial text        → system: SCREENER,  user: user_prompt_screener_sector()
Phase 6    : LLM scores companies (0-100)       → system: SCORE,     user: user_prompt_score()
Phase 7    : LLM converts score to JSON         → system: JSON,      user: user_prompt_json()
Phase 8    : CSV writing & aggregation (no LLM)
```

### Individual Pipeline (8 steps)
```
Step 0  : Scrape URL (no LLM)
Step 1  : LLM extracts financial text           → system: SCREENER_IND,   user: user_prompt_screener_ind()
Step 2  : LLM converts text → structured JSON   → system: JSON_IND,       user: create_user_json()
Step 3  : LLM selects sector KPIs/ratios        → system: KPI,            user: user_prompts_kpi()
Step 4a : Web search extracts KPI values       → system: GEMINI_SEARCH,  user: user_prompts_gemini_search()
          (OpenAI web_search by default; Google Search grounding for Gemini aliases)
Step 4b : LLM calculates KPIs from JSON         → system: KPI_CAL,        user: user_prompts_kpi_cal()   (fallback)
Step 4c : LLM cleans KPI output → JSON          → system: KPI_CLEAN,      user: user_prompt_kpi_clean()
Step 5  : LLM final analysis + 0-100 score      → system: FINAL,          user: create_user_prompt_final()
Step 6  : Web search "Walk the Talk"            → system: search-analyst text in code,  user: user_prompt_walkthetalk_search()
          (fallback, no search: user_prompt_walkthetalk() + synthesis disclaimer)
Step 7  : LLM scores management credibility     → system: CONCALL_SCORE,  user: prompt_concall_score()
```

### Transcript RAG (optional, within Step 7 path)
```
Offline transcripts (.txt/.pdf) → chunk → embed → retrieve per category → LLM scores
System: CONCALL_SCORE (same as Step 7)
User:   _build_user_prompt() with RAG context injected
```

## Editing Prompts

- **Full App pipeline**: Edit the files in `prompts/sector/` and `prompts/individual/`. `Full App/backend/services/prompts.py` loads them. Prompts are passed to the API via request body and can also be overridden in the Full App UI.
- **FullScreener Streamlit**: Prompts are editable live in the sidebar UI; defaults match `prompts.py`.
- **Individual Streamlit**: Prompts are editable live in the sidebar UI (one text area per step).
- **Transcript RAG**: Edit `individual/transcript_scorer.py` — `SCORING_QUERIES` list and `_build_user_prompt()`.

## Critical Rules
- Do NOT simplify regex patterns in score extraction (`individual_service.py` / `Individualscoreapp.py`).
- The pipeline runs unattended: no prompt may ask the user a question or offer options. `shared/NON_INTERACTIVE.md` enforces this on every call; keep new prompts consistent with it.
- Run `/prompt-sync audit` after editing any prompt file.
