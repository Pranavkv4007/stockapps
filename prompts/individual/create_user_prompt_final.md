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

**CRITICAL: EBITDA = SCREENER OPERATING PROFIT (non-negotiable)**
- On Screener.in, the P&L line **"Operating Profit" is already EBITDA** (Sales − Expenses, BEFORE Depreciation, Interest and Tax), and **OPM %** is already the EBITDA margin.
- **EBITDA Margin = Operating Profit ÷ Revenue from Operations × 100.** NEVER add Depreciation (or Interest, or Other Income) back to Operating Profit — that double-counts and overstates the margin.
- If a sector KPI asks for EBITDA or EBITDA Margin, use Operating Profit / OPM % directly; it must match the OPM % row of the same period (within rounding).
- EXAMPLE: Operating Profit ₹1,071 Cr, Depreciation ₹220 Cr, Revenue from Operations ₹4,193 Cr → EBITDA Margin = 1,071 ÷ 4,193 = **25.5%** (matches OPM 26%). WRONG: (1,071 + 220) ÷ 4,193 = 30.8%.
- SELF-CHECK: "Does every EBITDA margin I quote equal Operating Profit ÷ Revenue from Operations, and agree with the OPM % row for that period?" If not, fix it and re-score the KPI & Ratio Benchmark dimension.

**CRITICAL: QUARTERLY vs ANNUAL CLASSIFICATION CHECK (non-negotiable)**
- Screener.in's quarterly and annual P&L can classify the same income differently: an item counted inside Sales / Operating Profit in the annual P&L may sit in **Other Income** in the quarterly P&L (common for wealth managers, brokers, NBFCs and other financial firms whose treasury / investment gains are part of the core business).
- BEFORE any quarterly trend judgement, for the latest full fiscal year that has all 4 quarters in the data, add up the 4 quarters' Sales, Operating Profit and Other Income and compare each sum with that year's annual row.
- **Classification mismatch** = the quarterly Sales or Operating Profit sum falls short of the annual figure by more than 5% AND the quarterly Other Income sum roughly covers the shortfall (the annual Other Income is near zero while the quarterly Other Income is material). A further sign: the last 4 quarters each show double-digit YoY sales growth, yet TTM Sales is at or below the latest annual Sales.
- If a mismatch is found:
  1. State it explicitly in KEY FINANCIAL METRICS ANALYSIS: "Classification note: quarterly P&L books ~₹X Cr of income as Other Income that the annual P&L includes in Sales / Operating Profit."
  2. For every YoY / QoQ **trend judgement** on quarterly profitability, also compare **Operating Profit + Other Income** for both periods (like-for-like). Call core profitability "declining" only for quarters where this like-for-like figure also declines. Do NOT call that Other Income "non-recurring" or "artificial" unless the data says it is a one-off item.
  3. Reported EBITDA / OPM figures still follow the EBITDA rule above (Operating Profit only, no add-backs). This check changes how you JUDGE trends, not how you quote margins.
  4. If a margin KPI is benchmarked on TTM figures that include this Other Income, note it in the KPI section, and do not call the same profit both "superior" in the KPI section and "inflated" in the risk section.
- If no mismatch is found, treat a high Other Income as a normal quality-of-earnings flag.
- EXAMPLE: FY26 annual Sales ₹1,208 Cr, Operating Profit ₹572 Cr, Other Income ₹0 Cr; the FY26 quarters add up to Sales ₹1,107 Cr, Operating Profit ₹472 Cr, Other Income ₹101 Cr → a classification mismatch of ~₹100 Cr. Mar-26 Operating Profit ₹83 Cr vs ₹89 Cr is −7% as reported, but Operating Profit + Other Income is ₹150 Cr vs ₹107 Cr = **+40%** → NOT a core decline. Sep-26 is ₹127 Cr vs ₹143 Cr = −11% → a genuine decline.
- SELF-CHECK: "Did I run the 4-quarter vs annual check? If there is a mismatch, is every 'declining core profitability' or 'margin compression' claim backed by the like-for-like Operating Profit + Other Income comparison?" If not, fix it and re-score the Financial Performance Analysis dimension.

**CRITICAL: RATIO ARITHMETIC SELF-CHECK (non-negotiable)**
- Every derived ratio you write (CFO/EBITDA, CFO/Net Profit, FCF/Net Profit, P/E, margins, growth %, debt ratios, any "X% of Y" conversion) MUST be recomputed from the exact numerator and denominator you cite, BEFORE you write the result.
- Whenever you show the inputs, the result must equal numerator ÷ denominator (within rounding to one decimal). Never state a ratio that the figures beside it do not produce.
- If a ratio is quoted directly from the input data (e.g. Screener's "Stock P/E") and the inputs you cite do not reproduce it, quote the source figure as-is and do not attach a derivation that gives a different number.
- Use the recomputed value in every judgement: a strength, risk or score that rests on a miscalculated ratio must be re-assessed with the corrected value.
- EXAMPLE: CFO ₹232 Cr, Operating Profit ₹406 Cr → CFO/EBITDA = 232 ÷ 406 = **57.1%**. WRONG: "86% (₹232 Cr / ₹406 Cr)". Price ₹421, TTM EPS ₹22.39 → P/E = 421 ÷ 22.39 = **18.8x**. WRONG: "17.3x (₹421 / ₹22.39)".
- SELF-CHECK: "For every ratio I quoted with its inputs, did I actually divide the numerator by the denominator and get the number I wrote? Does any strength, risk or dimension score depend on a ratio I have now corrected?" If not, fix it and re-score the affected dimension.
