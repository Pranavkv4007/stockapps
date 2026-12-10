# CLAUDE.md — ReportIndex

`build_index.py` generates `index.html`: one self-contained page with a sector-grouped score table for every company in `Individual_Stocks/` and a viewer for each company's 3 reports (financial / Walk the Talk / concall score).

- Scores, tier, signal: imported from `Full App/backend/services/individual_service.py`; sectors from `sector_map_service.company_to_sector()` (companies not in `sector_map.json` show as "Unclassified"). Never copy regexes or thresholds into this script (Law #1).
- Read-only over `Individual_Stocks/` and `scores.json`. `index.html` is machine-generated — regenerate, don't hand-edit.
- Markdown is rendered with marked.js from a CDN; offline, reports fall back to plain text.

Run: `.venv\Scripts\python.exe ReportIndex\build_index.py`
