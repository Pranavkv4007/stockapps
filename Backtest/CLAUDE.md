# CLAUDE.md — Backtest (point-in-time pipeline replay)

`backtest.py` replays the individual pipeline for one Screener.in company **as if it ran on past dates**, to answer "would the app have said Buy back then?". It imports the Full App services (prompts, `llm()`, extraction, `assign_signal`) — it has no prompt text of its own except the backtest-only `POINT-IN-TIME CUTOFF` block, which is not part of the live pipeline.

```powershell
.venv\Scripts\python.exe Backtest\backtest.py https://www.screener.in/company/CUPID/ --dates 2024-11-15 2025-05-31
# --skip-financial / --skip-concall, --force (recompute cached dates), --refresh (re-download page + prices)
```

Output: `Backtest/results/<TICKER>/` — `raw/` (page.html, price.json), per date `{date}_input.txt`, `_final.txt`, `_wtt_raw.txt`, `_wtt_filter.json`, `_concall_score.txt`, plus `summary.json` / `summary.csv`. Machine-generated; never hand-edit. Nothing is written to `Individual_Stocks/`, `Sector/` or `scores.json`.

## How the cutoff is enforced (don't weaken any of these)

| Leak | Guard |
|---|---|
| Later quarters / years in Screener tables | Columns cut to periods public by the date: quarter end + 45 days, Mar quarter / full year + 60 days |
| Today's price, P/E, market cap in the page header | Header dropped; snapshot rebuilt from the price history on that date. Shares = FY net profit ÷ EPS (split/bonus-adjusted), so market cap is approx. TTM EPS needs 4 reported quarters, otherwise last FY EPS |
| LLM remembering the stock's later rally | Financial steps see the company as `Company X` (name + ticker masked) |
| `TODAY'S DATE` in prompts | `prompts._today` patched to the decision date |
| Step 4 KPI web search | Not used — calculation fallback (`DEFAULT_SYSTEM_PROMPT_KPI_CAL`) |
| Walk the Talk web search (no date filter exists in OpenAI/Gemini search) | (1) appended cutoff block demanding a dated source per row; (2) `filter_rows()` drops rows with a source after the date, no resolvable source date, a later date elsewhere in the row (guidance cell exempt — it may name a future target), or a numeric actual for an unreported year; (3) Step 7 scores only the filtered table |

Search uses the company's real name (needed to find transcripts), so Steps 6–7 are not masked. Always read `{date}_wtt_raw.txt` for a surprising score — leakage is controlled, not impossible.

## Cost

Per date: financial ≈ 5 LLM calls (gpt-5-nano / gpt-5-mini); concall = 1–3 OpenAI web-search calls (best-of-N, same as live Step 6) + 1 scoring call. One-off KPI list per company. Per-date outputs are cached — rerunning a date is free unless `--force`. Running a backtest is a pipeline run: only start one the user asked for (root CLAUDE.md, Trap #4).

## Known limits

- Screener shows today's restated numbers, not the figures as originally reported.
- Price history is the Screener chart series (roughly weekly for older dates).
- One run per date: LLM scores vary ±5 run to run; treat a signal that clears a threshold by 1–2 points as borderline.
