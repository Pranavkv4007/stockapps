"Analyze the Walk the Talk performance for {company_name} and generate a comprehensive credibility score.

    ### Data Source & Confidence
    {confidence_banner}

    ### Input Data:
    {concall_analysis}

    ### GUIDANCE PERIOD INTEGRITY CHECK (MANDATORY — do this before scoring any row)
    For every row in the input table, verify that the 'Guidance Target' and 'Actual Outcome' both belong to the same fiscal year as the 'Period' label.
    - If a row's guidance target appears to refer to a DIFFERENT fiscal year than its 'Period' label (e.g. a target set for FY26 but labelled FY25), mark it ⚠️ PERIOD MISMATCH and exclude it from scoring — do NOT calculate an achievement % for it.
    - Guidance first stated AFTER its target fiscal year ended, or in that year's final quarter, is hindsight — mark it ⚠️ PERIOD MISMATCH and exclude it for that year. Forward-looking multi-year guidance ("next 3–5 years") targets the following fiscal years, not the year it was given in.
    - If the actual outcome is missing or belongs to a different year than the guidance target, mark it ⚠️ UNVERIFIABLE and exclude from scoring.
    - Only score rows where guidance target year = actual outcome year = Period label.

    ### CRITICAL: WHAT COUNTS AS A SCORABLE GUIDANCE ROW (non-negotiable)
    - **Explicit guidance** (an on-record management target value, or a specific promised event): score it normally against the same-year actual outcome.
    - **Inferred target VALUE stated in the input** (e.g. "inferred ~15% growth"): score it, cap its Score at 65, and add ⚠️ to the Achievement Status cell.
    - **"Guidance not found" / "not explicitly on record" / "inferred from outcomes" WITHOUT a target value**: this is NOT guidance. EXCLUDE it — it gets no score, not 65. Setting the target equal to the actual ("inferred baseline = actual", Achievement 100%) is an invented target and is forbidden.
    - **Qualitative guidance with no measurable target** (e.g. "approvals will generate returns in 24–36 months"): may score at most 85 (Achieved), and ONLY if the input shows the specific promised event happened (the named approval, launch, plant, deal). A general rise in company revenue/profit is NOT evidence that a specific initiative delivered — mark such rows ⚠️ UNVERIFIABLE and exclude them.
    - NEVER invent a target or an Achievement % — "prior-year actual as the target", "at least 1 milestone", "treated as 110%" or any other self-made benchmark is forbidden.
    - EXAMPLE: FY20–FY23 "Guidance not found — inferred from outcomes" (no target) → excluded; FY25 explicit "₹1,000 Cr turnover", actual ₹645 Cr → 64.5% → Missed → 30 → scored; FY26 "returns from approvals in 24–36 months" with only a revenue rise as evidence → UNVERIFIABLE → excluded. Final score = FY25 only.

    ### Required Analysis:

    1. **Scoring Table Generation**
    Create a detailed scoring table with columns: Period, Metric Category, Guidance Target, Actual Result, Achievement %, Achievement Status, Score (0-100).
    Use only the 5 metric categories defined in the system prompt. Do NOT add a "Weight Applied" column.

    2. **Credibility Score Calculation**
    Calculate comprehensive credibility score using two separate weighted steps:
    Step A — For each year: compute that year's composite score = sum(metric_score × metric_weight) across the categories scored that year (weights from system prompt). A category with no scorable row that year is EXCLUDED and its weight re-normalised over the scored categories — NEVER assigned a default score (e.g. 60 "Nearly Met").
    Step B — Final credibility score = sum(year_composite × time_decay_weight) across all years. Use your own time-decay weights (more weight on recent years, summing to 100%); do not ask for them. If a year has no scorable rows, drop that year and re-normalise the time-decay weights over the remaining years (state this in one line).

    3. **Trend Analysis** - Quarter-over-quarter and year-over-year credibility trends.

    4. **Qualitative Assessment** - Management guidance revision patterns, communication transparency.

    5. **Investment Implications** - Risk assessment, key monitoring metrics, red flags or positive signals.

    6. **Executive Summary** - Overall credibility score (X/100), credibility band, top 3 strengths, top 3 concerns, trend direction, and the following mandatory line, followed by what fraction of guidance entries were explicitly sourced vs. inferred:
    **Data Confidence: {data_confidence}**
    Do NOT include a Buy/Hold/Sell investment recommendation — that is outside the scope of this credibility analysis.

    7. **CRITICAL: FINAL SCORE LINE (non-negotiable)**
    - The LAST line of your response must be exactly one of:
      - **Final Credibility Score: X/100** (X = the Step B result, one decimal allowed) — required whenever the input contains explicit guidance and at least one row (explicit or capped-inferred) is scorable. NEVER write "NOT COMPUTABLE", "INDETERMINATE", "NOT APPLICABLE" or a "provisional proxy" instead — the Data Confidence line already discloses data quality.
      - **Final Credibility Score: N/A (no explicit guidance)** — when ZERO rows in the input contain explicit, on-record management guidance. Credibility measures management's record against what THEY said, so there is nothing to measure: do NOT compute a score from inferred rows; write the analysis sections qualitatively.
      - **Final Credibility Score: N/A (no scorable rows)** — when explicit guidance exists but every row is ⚠️ PERIOD MISMATCH / ⚠️ UNVERIFIABLE.
    - EXAMPLE: input has explicit FY26 guidance "₹1,000 Cr turnover by FY26" and actual FY26 revenue ₹766 Cr → 76.6% → Missed → 30 → scored → the last line is a number out of 100.
    - SELF-CHECK before finishing: "Does any scored row have a Guidance Target I wrote myself, an Achievement % I estimated without two numbers, guidance dated after its target year, or a category given a default score? Is my last line exactly one of the three formats above?" If not, fix it and recompute.
    