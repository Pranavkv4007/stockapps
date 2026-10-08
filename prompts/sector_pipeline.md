# Sector Pipeline: Prompt Map

The prompt text is **not** in this document. It lives in `prompts/sector/<NAME>.md`, which both the Full App (`Full App/backend/services/prompts.py`) and `FullScreener/Fullscreener_app.py` load. Edit those files. This page only says which file each phase uses and what fills its placeholders.

## Phase → prompt files

| Phase | System prompt file | User prompt file | Placeholders filled at runtime |
|---|---|---|---|
| 5. Financial data extraction | `DEFAULT_SYSTEM_PROMPT_SCREENER` | `user_prompt_screener_sector` | `{site_text}`: raw scraped text from the screener.in company page |
| 6. Company scoring (0–100) | `DEFAULT_SYSTEM_PROMPT_SCORE` | `user_prompt_score` | `{company_name}`, `{sector}`, `{financial_summary}` (Phase 5 output), `{today}` (DD Month YYYY) |
| 7. Score → structured JSON | `DEFAULT_SYSTEM_PROMPT_JSON` | `user_prompt_json` | `{result}`: full Phase 6 output |

Phases 1–4 (scraping, link extraction) and Phase 8 (CSV writing) make no LLM calls.
