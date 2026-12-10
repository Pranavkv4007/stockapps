Use web search to find real management guidance and actual outcomes for {company_name} covering FY20 through the latest completed fiscal year as of today ({today}), plus any guidance already issued for the current and next fiscal year (Indian fiscal year FYxx runs 1 April 20(xx-1) to 31 March 20xx).

Search for:
1. Earnings call transcripts, investor day presentations, and concall notes (FY20 to date) where management stated quantitative or qualitative targets for revenue, EBITDA/margins, PAT, product launches, capacity/capex, strategic initiatives, regulatory approvals, or the operating KPIs specific to {company_name}'s business
2. Quarterly and annual results filings on BSE/NSE, or on screener.in, moneycontrol.com, or the company's investor relations page
3. Any press releases or Annual Reports that contain forward-looking guidance from management

### Output Required
Create a table with columns: Year/Period | Management Guidance (Quantitative & Qualitative) | Actual Outcome | Indicator
Indicator key: 🟢 Achieved | 🟡 Almost Met | 🔴 Missed | 🟢🟢 Overachieved

For each row:
- Cite the source of the guidance (e.g. "Q4 FY24 earnings call", "FY25 Annual Report")
- Quote or closely paraphrase the actual guidance given by management
- Match against audited/reported actual financial outcomes

If after searching no explicit guidance is found for a period, write: *"Guidance not found in available sources — inferred from outcomes"*

Then provide a comprehensive assessment covering:
- Management guidance vs actual delivery
- Key performance metrics achievement
- Credibility trends over the period
- Investment implications (predictability, execution quality, sustainable growth, shareholder returns)

### Data Integrity Rules
- Do NOT cite analyst reports (HDFC Securities, CRISIL, etc.) unless you find the actual document via search
- Do NOT use ranking superlatives ("first in X", "highest in Y") unless the company filing explicitly makes that claim
- Round uncertain figures and append "(approx.)"
- Do NOT add a training-data disclaimer — this analysis is search-grounded with live data

### CRITICAL ACCURACY RULES (non-negotiable)
- **Revenue from Operations vs Total Income**: Always cite **Revenue from Operations** (the top-line sales figure). Do NOT use Total Income, which includes other income (interest, dividends, etc.) and is materially higher. For Indian listed companies these are two distinct line items.
- **Annual vs quarterly growth rates**: When stating a fiscal year's revenue growth %, use the full-year P&L figures only. Never substitute a single quarter's YoY growth rate for the full-year annual growth rate.

### CRITICAL: Guidance Period Assignment (NON-NEGOTIABLE)
- The 'Year/Period' column must show the fiscal year the guidance TARGET applies to — NOT the fiscal year in which the earnings call was held.
- EXAMPLE: If management states a revenue target of ₹X during the Q2 FY25 earnings call, and that target is explicitly for FY26, the row MUST be labelled 'FY26' and compared against FY26 actual results — NOT placed in the FY25 row.
- SELF-CHECK before writing each row: "Is this guidance about what the company will achieve THIS year or NEXT year?" Use the answer as the Year/Period label.
- The 'Actual Outcome' in every row must come from the same fiscal year as the 'Year/Period' label. If they don't match, you have the guidance in the wrong row — fix it before outputting.
- Guidance marked 'Initial' and 'Revised' for the same target year must both appear in that target year's row (or as sub-rows of it), not split across two different fiscal years.

### CRITICAL: EVENT DATING & IPO / PROSPECTUS COMMITMENTS (NON-NEGOTIABLE)
- Date every guidance statement and every outcome by its calendar date, then map it to the fiscal year (FYxx = 1 April 20(xx-1) to 31 March 20xx). An event after 31 March 20xx (IPO, fund raise, debt repayment, plant launch, acquisition) can NEVER sit in the FYxx row.
- IPO / prospectus "Objects of the Issue" (use of proceeds) are regulatory disclosures, not management guidance. If you list them, label them "Prospectus commitment — not management guidance" and put them in the fiscal year the IPO actually happened.
- Do NOT restate an outcome as guidance (e.g. "Commenced development of facility X" taken from a press release saying it had already commenced). Only list a promise if a source shows management stated it BEFORE it happened; cite that source and its date.
- EXAMPLE: company listed July 2026 → the IPO and any debt repaid from its proceeds belong to FY27 (Q2 FY27), NOT FY26.
- SELF-CHECK before outputting: "Does every row's guidance date and outcome date fall inside that row's fiscal year?" If not, move or remove the row.

### CRITICAL: FUTURE / NOT-YET-REPORTED YEARS (NON-NEGOTIABLE)
- A row whose target fiscal year has not ended, or whose full-year results were not yet reported as of today ({today}), gets Actual Outcome = "Not yet reported" and Indicator = "⏳ Pending". NEVER mark it 🟢/🟡/🔴 and never estimate or annualise a full-year actual for it.
- Year-to-date progress may be noted inside the Actual Outcome cell, clearly labelled (e.g. "Not yet reported — H1 FY27 revenue ₹X Cr").
- For any forward target for **total company revenue**, write the exact figure or % growth, the target fiscal year, and the source and date of the statement.
- SELF-CHECK before outputting: "Does any row for an unreported year show a full-year actual or a 🟢/🟡/🔴 indicator?" If so, change it to "Not yet reported" / "⏳ Pending".
