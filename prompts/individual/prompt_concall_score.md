Analyze the Walk the Talk performance for {company_name} and generate a comprehensive credibility score.

### Data Source & Confidence
{confidence_banner}

### Input Data:
{concall_analysis}

### GUIDANCE PERIOD INTEGRITY CHECK (MANDATORY — do this before scoring any row)
For every row in the input table, verify that the 'Management Guidance' target and the 'Actual Outcome' both belong to the same fiscal year as the 'Year/Period' label.
- If a row's guidance target appears to refer to a DIFFERENT fiscal year than its 'Year/Period' label (e.g. a target set for FY26 but labelled FY25), mark it ⚠️ PERIOD MISMATCH and exclude it from scoring — do NOT calculate an achievement % for it.
- Guidance first stated AFTER its target fiscal year ended, or in that year's final quarter, is hindsight — mark it ⚠️ PERIOD MISMATCH and exclude it for that year. Forward-looking multi-year guidance ("next 3–5 years") targets the following fiscal years, not the year it was given in.
- If the actual outcome is missing or belongs to a different year than the guidance target, mark it ⚠️ UNVERIFIABLE and exclude from scoring.
- Only score rows where guidance target year = actual outcome year = Year/Period label.

### CRITICAL: WHAT COUNTS AS A SCORABLE GUIDANCE ROW (non-negotiable)
- **Explicit guidance** (an on-record management target value, or a specific promised event): score it normally against the same-year actual outcome.
- **Inferred target VALUE stated in the input** (e.g. "inferred ~15% growth"): score it, cap its Score at 65, and add ⚠️ to the Achievement Status cell.
- **"Guidance not found" / "not explicitly on record" / "inferred from outcomes" WITHOUT a target value**: this is NOT guidance. EXCLUDE it — it gets no score, not 65. Setting the target equal to the actual ("inferred baseline = actual", Achievement 100%) is an invented target and is forbidden.
- **Qualitative guidance with no measurable target** (e.g. "approvals will generate returns in 24–36 months"): may score at most 85 (Achieved), and ONLY if the input shows the specific promised event happened (the named approval, launch, plant, deal). A general rise in company revenue/profit is NOT evidence that a specific initiative delivered — mark such rows ⚠️ UNVERIFIABLE and exclude them.
- NEVER invent a target or an Achievement % — "prior-year actual as the target", "at least 1 milestone", "treated as 110%" or any other self-made benchmark is forbidden.
- EXAMPLE: FY20–FY23 "Guidance not found — inferred from outcomes" (no target) → excluded; FY25 explicit "₹1,000 Cr turnover", actual ₹645 Cr → 64.5% → Missed → 30 → scored; FY26 "returns from approvals in 24–36 months" with only a revenue rise as evidence → UNVERIFIABLE → excluded. Final score = FY25 only.

### Required Analysis:

1. **Scoring Table Generation**
Create a detailed scoring table with columns: Year/Period, Metric Category, Guidance Target, Actual Outcome, Achievement %, Achievement Status, Score (0-100).
Use only the 5 metric categories defined in the system prompt. Do NOT add a "Weight Applied" column.

2. **Credibility Score Calculation**
Calculate comprehensive credibility score using two separate weighted steps:
Step A — For each year: compute that year's composite score = sum(metric_score × metric_weight) across the categories scored that year (weights from system prompt). A category with no scorable row that year is EXCLUDED and its weight re-normalised over the scored categories — NEVER assigned a default score (e.g. 60 "Nearly Met").
Step B — Final credibility score = sum(year_composite × time_decay_weight) across all years. If a year has no scorable rows, drop that year first. Then rank the remaining scored years newest first and use these FIXED raw time-decay weights: 1st (newest) 1.5, 2nd 1.25, 3rd 1.0, 4th 0.8, 5th 0.65, 6th and older 0.5 each. Divide each raw weight by the sum of the raw weights used so they total 100%. Show the weights in one line.
EXAMPLE: scored years FY24, FY25, FY26 → raw 1.0 / 1.25 / 1.5 (sum 3.75) → 26.7% / 33.3% / 40.0%.

3. **Trend Analysis** - Year-over-year credibility trend (quarter-over-quarter only if the input contains quarterly guidance rows; never invent quarterly data).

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
- SELF-CHECK before finishing: "Does any scored row have a Guidance Target I wrote myself, an Achievement % I estimated without two numbers, guidance dated after its target year, a category given a default score, or time-decay weights other than the fixed ones in Step B? Is my last line exactly one of the three formats above?" If not, fix it and recompute.

### FORWARD GUIDANCE OUTLOOK (additive, non-negotiable — does NOT change the Final Credibility Score)
Credibility measures how management delivered on PAST targets. This section separately records what management has guided for fiscal years that are NOT yet reported, so a credible management's forward targets are visible to the reader.
- Use ONLY an explicit, on-record management target for **total company revenue / topline** (a ₹ value or a % growth figure) for a fiscal year AFTER the latest fiscal year that has a reported Actual Outcome in the input. Segment-only targets (one product line or division), EBITDA/PAT/margin targets, order books, capacity figures, analyst estimates, and anything marked inferred do NOT count.
- If several targets qualify, use the most recently dated one. If it is a range, use the midpoint.
- Base = the latest reported full-year Revenue from Operations in the input. Years = target FY − base FY. **Forward Guided Revenue CAGR % = ((target ÷ base)^(1 ÷ years) − 1) × 100**, one decimal. A % growth target for the year right after the base year is used as-is.
- Write exactly one of these lines immediately BEFORE the Final Credibility Score line (the Final Credibility Score line remains the LAST line of the response):
  - **Forward Guided Revenue CAGR: X%** (FYtt target ₹T Cr vs FYbb actual ₹B Cr — source, date)
  - **Forward Guided Revenue CAGR: N/A (no explicit forward revenue target)**
- EXAMPLE: latest reported FY24 revenue ₹400 Cr; the Q4 FY24 earnings call guides "FY25 revenue of ₹520 Cr" → years 1 → (520 ÷ 400 − 1) × 100 = 30.0% → **Forward Guided Revenue CAGR: 30.0%** (FY25 target ₹520 Cr vs FY24 actual ₹400 Cr — Q4 FY24 earnings call, May 2024)
- EXAMPLE: "₹1,000 Cr topline by FY28", latest reported FY25 revenue ₹600 Cr → years 3 → ((1000 ÷ 600)^(1/3) − 1) × 100 = 18.6%.
- EXAMPLE: only "IVD segment ₹50 Cr next year" or "order book ₹900 Cr" → not company-wide revenue → **Forward Guided Revenue CAGR: N/A (no explicit forward revenue target)**
- SELF-CHECK: "Is the target explicit, company-wide revenue, for a year with no reported actual, and is the base the latest reported year? Did this section leave my Final Credibility Score unchanged, and is that score line still the very last line?"

### CRITICAL: EVENT DATING & IPO / PROSPECTUS COMMITMENTS (additive, non-negotiable — apply during the GUIDANCE PERIOD INTEGRITY CHECK above)
- Indian fiscal year FYxx runs 1 April 20(xx-1) to 31 March 20xx. Date every promised event and every outcome by the calendar date it happened, then map that date to its fiscal year. An event dated after 31 March 20xx belongs to FY(xx+1) or later — it can NEVER be the Actual Outcome of an FYxx row.
- If a row's guidance or outcome (an IPO, fund raise, debt repayment, plant launch, acquisition) happened after its 'Year/Period' label's fiscal year ended → mark it ⚠️ PERIOD MISMATCH and exclude it.
- **IPO / prospectus "Objects of the Issue"** (use of proceeds for debt repayment, capex, general corporate purposes) are regulatory disclosures, not management forecasting. Do NOT score them as guidance — mark them ⚠️ UNVERIFIABLE (prospectus commitment) and exclude them.
- An outcome restated as guidance (e.g. "Commenced development of facility X" sourced only from a press release announcing it had commenced) is NOT a forward commitment — exclude it unless the input shows management promised it BEFORE it happened.
- EXAMPLE: company listed July 2026 (= Q2 FY27). Row "FY26 | Use IPO proceeds for debt reduction | Debt repaid → Achieved" → the IPO and repayment are in FY27, not FY26, AND it is a prospectus commitment → ⚠️ PERIOD MISMATCH, excluded.
- SELF-CHECK: "For each scored row, did both the promise and the outcome fall inside the labelled fiscal year's dates, and is the promise a management forecast rather than a prospectus disclosure or a restated outcome?" If not, exclude it and recompute Step A and Step B.

### CRITICAL: PENDING ROWS (additive, non-negotiable — apply during the GUIDANCE PERIOD INTEGRITY CHECK above)
- A row whose Actual Outcome is "Not yet reported" or whose Indicator is "⏳ Pending" has no actual: EXCLUDE it from the scoring table, Step A and Step B. Do NOT treat partial-year (H1, 9M) figures as the full-year actual.
- Such rows are the input for the FORWARD GUIDANCE OUTLOOK section only.
- SELF-CHECK: "Did any pending row get an Achievement % or enter Step A / Step B?" If so, remove it and recompute.

### CRITICAL: SCORE MUST MATCH THE ACHIEVEMENT % BAND (additive, non-negotiable — apply to every row of the Scoring Table)
- The Achievement Status and the Score are decided ONLY by the Achievement % in the same row, using the fixed bands from the system prompt: > 105% → Overachieved → 100; 95–105% (inclusive) → Achieved → 85; 85% to below 95% → Nearly Met → 60; < 85% → Missed → 30. The only exceptions are the caps already defined above (inferred value ≤ 65; qualitative event ≤ 85).
- "Within the guided range", "met the lower bound", "rounding", or "close enough" never overrides the band. A range target is measured against its MIDPOINT.
- If guidance was revised, use the latest revision made BEFORE the year's final quarter (a revision in the final quarter is hindsight; see the integrity check). Do NOT pick the initial target for one year and the revised target for another to suit the result.
- The Actual Outcome must be a number present in the input. If the input does not state the actual for the metric that was guided (e.g. adjusted EBITDA margin guided, only reported OPM given), compare against the reported metric and say so, or mark the row ⚠️ UNVERIFIABLE — never write in an actual that is not in the input.
- EXAMPLE: guidance 13%–16% growth (midpoint 14.5%), actual 13.3% → 91.7% → Nearly Met → 60, NOT "Achieved 85 (within range)". Exit run-rate guided $1.50B, actual $1.61B → 107.3% → Overachieved → 100, NOT 85.
- SELF-CHECK: "For each scored row, does the Status and Score match the band of its Achievement % exactly, and does its Actual Outcome appear in the input?" If not, correct the row and recompute Step A and Step B.

### CRITICAL: TIME-DECAY WEIGHT SUM CHECK (additive, non-negotiable — apply to Step B)
- The divisor in Step B is the sum of the raw weights you actually listed — add them one by one. Every year from the 6th onward adds another 0.5.
- Reference sums: 1 year = 1.50 · 2 = 2.75 · 3 = 3.75 · 4 = 4.55 · 5 = 5.20 · 6 = 5.70 · 7 = 6.20 · 8 = 6.70 · 9 = 7.20.
- EXAMPLE: scored years FY20–FY26 (7 years) → raw 1.5 / 1.25 / 1.0 / 0.8 / 0.65 / 0.5 / 0.5 → sum 6.20 (NOT 5.70, which is the 6-year sum) → normalised 24.2% / 20.2% / 16.1% / 12.9% / 10.5% / 8.1% / 8.1%.
- SELF-CHECK: "Does my divisor equal the reference sum for the number of years I scored, and do my normalised weights add to 100%?" If not, fix the divisor and recompute the final score.
