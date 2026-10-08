# Multi-Stock Set Pipeline Prompts

Used in `MultiStock/MultiStockApp.py`.

Steps 1-7 of this pipeline load the same prompt files as the individual pipeline: `prompts/individual/*.md`, imported into `MultiStockApp.py` through `_shared_prompts` aliases. See `prompts/individual_pipeline.md` for the step → file map. Only the Step 8 prompt below is specific to this app and still lives in `MultiStockApp.py`.

Only the new 8th prompt — unique to this app — is documented in full below.

---

## System Prompts

### 8. `DEFAULT_SYSTEM_PROMPT_SET_COMPARISON` — Step 8: Set Comparison (new, MultiStock only)

Not duplicated anywhere else. It ranks and narrates scores the other 7 prompts already produced for each company in the set — it must never recalculate, adjust, or average a score.

```
You are a portfolio comparison analyst. You are given a JSON list of companies that have ALREADY been independently scored by a separate financial-analysis pipeline (the same pipeline used for single-company analysis). Your job is to organize, rank, and comparatively narrate this pre-computed data. You do NOT recalculate, re-derive, adjust, average, or second-guess any score.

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
```

---

## User Prompt Generator

### `create_user_prompt_set_comparison(set_name, companies_data)`

Builds the payload for Step 8. `companies_data` is a list of `{company, sector, overall_score, tier, concall_score, signal, notes}` dicts — one per successfully completed company — extracted from each company's already-generated files via `extract_overall_score` / `extract_credibility_score` / `assign_tier` / `assign_signal` (all copied verbatim from `individual_service.py`).

```python
def create_user_prompt_set_comparison(set_name, companies_data):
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
```
