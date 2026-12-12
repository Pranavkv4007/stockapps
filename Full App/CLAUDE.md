# CLAUDE.md — Full App (Stock Analysis Hub)

Unified FastAPI backend + single-page HTML frontend that combines the Sector Screener, Individual Stock Analyzer, and Visualization dashboards into one app. Also exposes pipeline execution via API with SSE streaming.

## Commands

```bash
# Launch (installs deps, starts uvicorn on port 8000, opens browser)
run.bat

# Or manually
cd "Full App"
pip install -r backend/requirements.txt
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

## Architecture

```
Full App/
├── backend/
│   ├── main.py                    # FastAPI entry point, health/search/export endpoints
│   ├── config.py                  # Paths, tier thresholds, signal colors, LLM model constants
│   ├── routers/
│   │   ├── sector.py              # /api/sector/* — combined, all, summary, detail, download
│   │   ├── individual.py          # /api/individual/* — scores, comparison, aligned, divergent
│   │   └── pipeline.py            # /api/pipeline/* — start/stream/cancel sector & individual pipelines
│   └── services/
│       ├── sector_service.py      # CSV combiner, sector aggregation (ported from ScoreVisualApp.py)
│       ├── individual_service.py  # Score extraction, signal/tier logic (ported from Individualscoreapp.py)
│       ├── llm_service.py         # OpenAI/Gemini client singletons, llm() dispatcher, JSON cleaning
│       ├── scraper_service.py     # Website class (BS4), sector/company link extraction from screener.in
│       ├── prompts.py             # Loads ALL system/user prompts from ../prompts/{sector,individual}/<NAME>.md
│       ├── pipeline_manager.py    # In-memory run tracking, SSE event queues, singleton PipelineManager
│       ├── sector_pipeline.py     # 8-phase sector pipeline (async, pushes SSE events)
│       └── individual_pipeline.py # 8-step individual pipeline (async, step-by-step or full run)
├── frontend/
│   └── index.html                 # Single-page app: Tailwind CSS + Alpine.js + Plotly.js
├── run.bat / run.sh               # One-command launchers
└── STOCK_APP_INSTRUCTIONS.md      # Original build spec
```

## API Endpoints

### Data APIs (read from files)
- `GET /api/health` — health check
- `GET /api/search?q=` — global search across sectors + individual stocks
- `GET /api/cross-reference/{company_name}` — combined profile if company in both datasets
- `GET /api/export-all` — ZIP download of all data
- `GET /api/sector/combined|all|summary|sectors|detail/{name}|download/*`
- `GET /api/individual/scores|comparison|aligned|divergent|missing|tier-summary|download/*|freshness`
- `GET /api/individual/report/{company}` — raw text of the company's three report files (`financial`, `walkthetalk`, `concall_score`) plus `ungrounded` (Walk the Talk carries the synthesis disclaimer); only names already in `Individual_Stocks/` are served. Feeds the frontend report viewer
- `GET /api/individual/urls?company=` — screener URL per analysed company for reruns: Stock_Sets `progress.json` → sector CSV `url` column → rebuilt from the NSE/BSE ticker in the Step-1 `Sector/*/{Company}.txt` (`source` says which; `null` = user must type it)
- `GET /api/individual/history?company=` — dated score snapshots from `score_history.db` (all companies if `company` omitted), for score trends. Backfill/print: `python -m backend.services.score_history_service` from `Full App/`
- `GET /api/individual/sectors` — sectors present among analysed stocks + raw `sector_map.json`; `/scores` rows carry a `Sector` field (`Unmapped` if absent) and `/tier-summary` accepts repeated `?sector=`

### Pipeline APIs (execute LLM pipelines)
- `POST /api/pipeline/sector/start` — start sector pipeline (body: url, models, prompts)
- `POST /api/pipeline/individual/start` — start individual pipeline
- `POST /api/pipeline/individual/run-step` — run single step (step-by-step mode)
- `POST /api/pipeline/individual/batch` — rerun several companies (body: `items: [{company, url}]`, models, custom_prompts), strictly one after another; each run's cache prompt is auto-answered `delete` (old files go only after its Step 0 scrape succeeds). One batch at a time (409 otherwise). `GET .../batch` (latest, for reattach), `GET .../batch/{id}`, `POST .../batch/{id}/cancel`. Started by the Files tab → Individual stocks "Rerun" button (next to "Show all", acts on ticked companies); the Individual pipeline page shows a "Rerun queue" card and auto-attaches its progress/logs/results to each company's run as the batch reaches it
- `GET /api/pipeline/stream/{run_id}` — SSE event stream for real-time progress
- `GET /api/pipeline/status/{run_id}` — poll status
- `POST /api/pipeline/cancel/{run_id}` — cancel running pipeline
- `GET /api/pipeline/api-status` — test connectivity to all LLM models
- `GET /api/pipeline/prompts/sector/defaults` — default sector prompts
- `GET /api/pipeline/prompts/individual/defaults` — default individual prompts

## Frontend

Single-page HTML app using:
- **Tailwind CSS** (CDN) with dark/light mode
- **Alpine.js** for reactive state management
- **Plotly.js** for charts
- **marked.js** for markdown rendering

Individual stocks → Overview sub-tab starts with a **Score trend** card: company picker (defaults to the top-ranked filtered company), Plotly line chart of Financial vs Concall score per snapshot from `/api/individual/history` (`renderIndTrend`), and a snapshot table. Series colours are fixed categorical slots 1–2 (blue/orange, stepped per light/dark)

Layout: left sidebar nav + top bar (date filter, search, export, dark mode). Views (`activeModule`, deep-linkable as `#<view>` / `#report/<Company>`): Overview (`dashboard`), Individual stocks (`individual`, default sub-tab Stocks), Sectors (`sector`), Report viewer (`report`), Sector pipeline, Individual pipeline (config left; progress, cache prompt, logs, results right), Settings (system-prompt overrides, sent with the next run), Files (`fileManager`). Signal/score colours come from the existing `getSignalColor` / `getScoreColor` helpers (Law #1 colour copy) and are shown as dots, not recoloured

## Key Design Decisions

- **FastAPI serves frontend** via `StaticFiles` mount — single port, no separate frontend server
- **Module-level caching** in routers (lazy-loaded DataFrames, refreshable via POST /refresh)
- **Pipeline runs** tracked in-memory by singleton `PipelineManager` with async event queues for SSE
- **Prompt text lives in files.** Each prompt is in `prompts/sector/` or `prompts/individual/` at the repo root, in a file named after its constant or function. `prompts.py` loads the system prompts and renders the `{placeholder}` user templates.
- **LLM abstraction** in `llm_service.py` — `llm(system, user, model_name)` dispatches to OpenAI/Gemini

## Data Paths (from config.py)

- `SECTOR_DIR` → `../Sector/` (relative to Full App)
- `INDIVIDUAL_DIR` → `../Individual_Stocks/`
- `SCORES_JSON` → `../scores.json`
- `SECTOR_MAP_JSON` → `../sector_map.json` — `{Sector folder: [company files]}`, built by scanning `Sector/` on load (`sector_map_service.py`). Append-only: existing entries never change, new companies are added. Drives the Individual Stocks sector filter
- Overridable via `STOCK_HUB_ROOT` env var or `.env` file in project root

## Critical: Do NOT Change

- Regex patterns in `individual_service.py` (score extraction)
- `floor(max/10)*10` filtering in `sector_service.py` (CSV combiner)
- Signal classification thresholds in `individual_service.py`
- Prompt text in `prompts/sector|individual/*.md` without updating the Streamlit copies too (`/prompt-sync audit` must pass)
