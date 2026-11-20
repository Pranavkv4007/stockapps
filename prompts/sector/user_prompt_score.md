
## Financial Analysis Request

### Company Information
- **Company**: {company_name}
- **Sector**: {sector}
- **TODAY'S DATE**: {today}

### Provided Financial Data
{financial_summary}

**CRITICAL: MOST RECENT PERIOD IDENTIFICATION (non-negotiable)**
- The data above contains MULTIPLE fiscal years/quarters in the same table (e.g. a P&L or ratio row spanning Mar 2018 ... Mar 2026). The RIGHTMOST column is the most recent actual reported period. Use it as "current" for both the score and the rationale — never anchor on an earlier column just because it shows a stronger number. All periods shown are actual reported results, not projections.
- If a standalone ratio/metric (e.g. ROE, ROCE, P/E shown near the top of the data, outside the yearly table) differs from that same metric's value inside the yearly table, treat the standalone figure as the more current TTM/latest figure — do NOT dismiss the mismatch as a "data inconsistency" to be shrugged off. Reconcile it explicitly: state which figure is more recent and use that one to drive the score.
- SELF-CHECK before finalizing the score: "Which column/value in this data is the LATEST actual period, and does my score reflect the trend across ALL periods shown — not just the best-looking one?" If the most recent 1-2 periods show a reversal (e.g. declining ROE, falling profit) relative to earlier years, this must be reflected in the Profitability and Growth Quality scores.
- EXAMPLE: A P&L table shows Net Profit ₹670 Cr (FY24), ₹501 Cr (FY25), ₹326 Cr (FY26). FY26 is the latest actual year and shows a 2-year decline — score based on the FY26 trend (deteriorating), not FY24 as if it were the current/turnaround year.

### Analysis Instructions

**1. Scoring and Metrics**
- **Overall Score**: Calculate a final score from 0-100.
- **Key Metrics**: Identify and use the 5-7 most relevant financial metrics for the `{sector}` sector to drive your analysis and score.
- **Score Breakdown**: Provide a separate score for each of the following dimensions, explaining the rationale based on the provided data:
    - **Financial Health (25% weight)**: Assess liquidity, solvency, and capital structure (e.g., Debt/Equity, Cash).
    - **Profitability (25% weight)**: Evaluate margins, returns, and efficiency (e.g., ROE, ROA, Operating Profit Margin).
    - **Growth Quality (20% weight)**: Analyze revenue and earnings growth and their sustainability (e.g., Sales Growth, Profit Growth).
    - **Valuation (15% weight)**: Examine trading multiples (e.g., P/E, P/B) relative to the company's own growth, returns, and history in the provided data. Do not cite external sector averages.
    - **Competitive Position (15% weight)**: Infer competitive advantages from financial data (e.g., stable margins, high returns).

**CRITICAL: SCORE ARITHMETIC (non-negotiable)**
Score each dimension in points out of its weight and fill in this exact table (integer scores only):

| Dimension | Max Points | Your Score |
|---|---|---|
| Financial Health | 25 | [0–25] |
| Profitability | 25 | [0–25] |
| Growth Quality | 20 | [0–20] |
| Valuation | 15 | [0–15] |
| Competitive Position | 15 | [0–15] |
| **OVERALL SCORE** | **100** | **[sum of the 5 rows above]** |

The OVERALL SCORE must equal the arithmetic sum of the 5 dimension scores. Do not estimate it separately.

**2. Data Handling Requirements**
- **Ratios**: If a ratio is present in the provided data (e.g., `Sales Growth`, `ROE`), use it directly. If you calculate a new ratio from the raw numbers, clearly label it as `[CALCULATED]`.
- **Missing Data**: If a metric required for the analysis is not present, state "INSUFFICIENT DATA" and explain how its absence affects your assessment.

**3. Final Output Format**
- **OVERALL SCORE**: X/100
- **RATIONALE**: A concise summary of the primary factors influencing the final score.
- **KEY METRICS TABLE**: A table or list presenting the 5-7 key metrics, their values, and a brief note on their significance for the `{sector}` sector.
- **ANALYSIS SUMMARY**:
    - **Strengths**: List 3-4 key financial strengths with specific metric references.
    - **Risks**: Identify 3-4 primary financial and sector-specific risks.
    - **Investment Thesis**: A 2-3 sentence summary of the investment case and its confidence level.
- **DATA ASSESSMENT**:
    - **Completeness**: Comment on the completeness of the provided financial data.
    - **Confidence**: State your confidence level in the analysis, which is directly tied to the completeness of the data.

**CRITICAL: ONE SCORE, ONE NUMBER (non-negotiable)**
- The SCORE ARITHMETIC table above is a mandatory part of the Final Output and is printed before RATIONALE.
- The "OVERALL SCORE: X/100" line must show the same integer as the table's OVERALL SCORE row.
- Use the table's dimension row labels exactly as written (e.g. "Competitive Position").
- SELF-CHECK before finalizing: "Do the 5 rows sum to the OVERALL row, and does the X/100 line match it?"
