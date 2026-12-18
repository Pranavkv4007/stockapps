# Individual Stock Pipeline: Prompt Map

The prompt text is **not** in this document. It lives in `prompts/individual/<NAME>.md`, which the Full App (`Full App/backend/services/prompts.py`), `individual/IndividualStockApp.py` and `MultiStock/MultiStockApp.py` (Steps 1–7) all load. Edit those files. This page only says which file each step uses and what fills its placeholders.

## Step → prompt files

| Step | System prompt file | User prompt file | Placeholders filled at runtime |
|---|---|---|---|
| 1. Financial data extraction | `DEFAULT_SYSTEM_PROMPT_SCREENER_IND` | `user_prompt_screener_ind` | `{site_text}`: raw scraped text from screener.in |
| 2. Text → structured JSON | `DEFAULT_SYSTEM_PROMPT_JSON_IND` | `create_user_json` | `{scraped_text}`: Step 1 output |
| 3. Sector KPI selection | `DEFAULT_SYSTEM_PROMPT_KPI` | `user_prompts_kpi` | `{sector_name}`; `{sub_sector_line}` / `{region_line}` are present only when a sub-sector / region is given (region defaults to `INDIA`) |
| 4a. KPI values via web search | `DEFAULT_SYSTEM_PROMPT_GEMINI_SEARCH` | `user_prompts_gemini_search` | `{company_name}`, `{sector_kpi_json}`: Step 3 JSON |
| 4b. KPI calculation (fallback) | `DEFAULT_SYSTEM_PROMPT_KPI_CAL` | `user_prompts_kpi_cal` | `{financial_data}`: Step 2 JSON, `{sector_kpi_json}`: Step 3 JSON |
| 4c. KPI output → clean JSON | `DEFAULT_SYSTEM_PROMPT_KPI_CLEAN` (not user-editable) | `user_prompt_kpi_clean` | `{kpi_values}`: Step 4a or 4b output |
| 5. Final analysis + 0–100 score | `DEFAULT_SYSTEM_PROMPT_FINAL` | `create_user_prompt_final` | `{company_name}`, `{sector}`, `{subsector}`, `{financial_summary}` (Step 2 JSON), `{sector_kpis_ratios}` (Step 4c JSON), `{today}` (DD Month YYYY) |
| 6. Walk the Talk (primary) | none (search grounding only) | `user_prompt_walkthetalk_search` | `{company_name}`, `{today}` (DD Month YYYY) |
| 6. Walk the Talk (fallback) | none | `user_prompt_walkthetalk` | `{company_name}`, `{today}` (DD Month YYYY) |
| 7. Management credibility score | `DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE` | `prompt_concall_score` | `{company_name}`, `{concall_analysis}` (Step 6), `{confidence_banner}`, `{data_confidence}` |

`DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE` is also the system prompt of the Transcript RAG scorer (see `transcript_rag.md`).

## Text added by code (kept in `prompts.py`, not in the files)

- **Steps 6 and 7 (Walk the Talk):** `_walkthetalk_company_context()` appends the "COMPANY IDENTITY & REPORTED ACTUALS" block when a screener URL or the `annual_actuals_table()` figures are available.
- **Step 7:** `prompt_concall_score()` picks `{confidence_banner}` and `{data_confidence}` from `data_source`. `gemini_search` / `openai_search` / `claude_search` give a HIGH banner and "HIGH — search-grounded"; `llm_synthesis` gives a LOW banner and "LOW — synthesized from training data, not auditable".
- **Step 3:** the text of the optional `{sub_sector_line}` / `{region_line}` lines.

## Search backends and fallbacks

- **Step 4a:** the model alias picks the backend through `web_search_llm()`. `openai` / `gpt4o` use the OpenAI Responses API `web_search` tool (default: `openai` = gpt-5-mini). Gemini aliases use Google Search grounding. Any failure, including an OpenAI response that ran no web search, falls back to Step 4b.
- **Step 6:** with `openai` / `gpt4o`, the run uses OpenAI `web_search` and sets `concall_source` = `openai_search`. With a Claude alias it uses Claude web search + web fetch (`claude_service.claude_search`) and sets `concall_source` = `claude_search`. With a Gemini alias it uses Google Search grounding and sets `concall_source` = `gemini_search`. If search fails, `user_prompt_walkthetalk` runs on training data. That output is prefixed with the `⚠️ DATA SOURCE: LLM SYNTHESIS` disclaimer (`_SYNTHESIS_DISCLAIMER`) and `concall_source` = `llm_synthesis`.

## Unattended-chain plumbing (code, not prompt files)

The pipeline runs Steps 1–7 with no human in the loop. This is defined in `llm_service.py` and mirrored verbatim in `IndividualStockApp.py` / `MultiStockApp.py`:

- **`NON_INTERACTIVE`** (text in `prompts/shared/NON_INTERACTIVE.md`, loaded by `prompts.py`) is appended to the system prompt / `instructions` of every LLM call — OpenAI, Gemini (including search grounding and JSON mode) and Claude — in the Full App, `IndividualStockApp.py`, `MultiStockApp.py` and `Fullscreener_app.py`. It tells the model to complete the whole task, never ask questions or offer options, pick defaults (consolidated financials, the prompt's output format) and state them, and not end with "If you want, I can…". For OpenAI, a reply matching `is_clarification_request()` also gets one automatic `OPENAI_PROCEED_FOLLOWUP` turn, and an empty reply is re-asked once.
- **`openai_llm_search()`** (Steps 4a, 6) uses `tool_choice="required"` (must search), `search_context_size="high"` and `user_location` country `IN`. Output must contain a markdown table (`is_complete_search_output`). Otherwise it sends one follow-up on the same response chain, then raises `ValueError` so the step's fallback runs (4b calculation / 6 synthesis with `_SYNTHESIS_DISCLAIMER`).
- **`llm_checked()`:** Step 5 must contain `OVERALL SCORE … N` (`has_overall_score`). Step 7 must contain `credibility score … X/100` or `Final Credibility Score: N/A` (`has_credibility_score`). The Step 6 synthesis fallback must contain a table. Failing output is re-asked once with the matching `FIX_*` correction appended to the user prompt.
