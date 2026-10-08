**FINANCIAL ANALYSIS TASK**: Analyze the provided financial data and assign a comprehensive financial health score (0-100) for {company_name} in the {sector} sector ({subsector} subsector).

**TODAY'S DATE**: {today}
**COMPANY**: {company_name}
**SECTOR**: {sector}
**SUBSECTOR**: {subsector}

**CRITICAL DATA INSTRUCTION**: ALL financial figures in the summary below — including any labeled FY25, FY26, or the most recent quarters — are **actual reported results**, not projections or estimates. Do NOT treat any period in the data as a future projection. The most recent fiscal year and the last 2 quarters define the company's CURRENT state: use them as the primary basis for every trend judgement, while scoring each dimension strictly per its definition below.

**CRITICAL ACCURACY RULES (non-negotiable)**:
- **Revenue from Operations vs Total Income**: Always use the **Revenue from Operations** line from the P&L (the top-line sales figure). Do NOT use Total Income, which includes other income (interest, dividends, etc.) and is materially higher. Cite revenue as "Revenue from Operations".
- **Annual vs quarterly growth rates**: When stating a fiscal year's revenue/sales growth %, derive it from the full-year P&L rows only. Never use a single quarter's YoY growth rate as the annual growth rate for that year.
- **Efficiency ratios (Working Capital Days, Debtor Days, Inventory Days, etc.)**: Report the exact values from the **Ratios** section of the provided data. Do not interpolate, estimate, or infer prior-year values if they are not explicitly present in the data.

**FINANCIAL SUMMARY DATA** (structured JSON of the company's Screener.in data):
{financial_summary}

**SECTOR-SPECIFIC KPIs & RATIOS**:
{sector_kpis_ratios}

**ANALYSIS FRAMEWORK & SCORING** (0-100 — max points per dimension are fixed in the scoring table below):
- KPI & Ratio Benchmark Performance: direct comparison against the sector KPIs and ratios above, including operational efficiency from the Ratios section.
- Financial Performance Analysis: P&L trends and profitability — weight the **last 2 quarters most heavily**; explicitly state QoQ and YoY change for Revenue, Operating Profit, and Net Profit for each of the last 4 quarters. Flag any acceleration or deterioration vs. the full-year annual trend. If the data contains fewer than 4 quarters (e.g. no QuarterlyResults section), write "Quarterly data not provided", report only the quarters present, and assess this dimension from the annual P&L — never invent or estimate quarterly figures.
- Growth Trajectory: revenue and earnings growth consistency.
- Financial Health & Stability: balance sheet strength and cash flow quality.
- Valuation Assessment: market valuation and key multiples vs sector.

**REQUIRED OUTPUT** (in markdown):
- OVERALL SCORE: [X/100]
- DETAILED BREAKDOWN — fill in this exact scoring table (integer scores only, no decimals):

| Dimension | Max Points | Your Score |
|---|---|---|
| KPI & Ratio Benchmark Performance | 40 | [0–40] |
| Financial Performance Analysis | 20 | [0–20] |
| Growth Trajectory | 15 | [0–15] |
| Financial Health & Stability | 15 | [0–15] |
| Valuation Assessment | 10 | [0–10] |
| **OVERALL SCORE** | **100** | **[sum of the 5 rows above]** |

CRITICAL: OVERALL SCORE must equal the arithmetic sum of the 5 dimension scores. Do not estimate it separately.

- SECTOR KPI PERFORMANCE ANALYSIS
- SECTOR RATIO ANALYSIS
- KEY FINANCIAL METRICS ANALYSIS
- VALUATION MULTIPLES ANALYSIS
- Key Strengths (Top 3-4)
- Risk Factors
- INVESTMENT DECISION: Buy/Hold/Sell with comprehensive summary
