"""
sector_map.json = {Sector folder name: [company files inside it]}.

Built by scanning Sector/ (every pipeline, Full App or Streamlit, writes
Sector/{sub_sector}/{Company}.txt). Append-only: a company already in the
JSON keeps its sector; only new companies are added.
"""

import os
import json

from backend.config import SECTOR_DIR, SECTOR_MAP_JSON


def load_sector_map() -> dict:
    data = {}
    if os.path.exists(SECTOR_MAP_JSON):
        with open(SECTOR_MAP_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
    known = {c for cos in data.values() for c in cos}
    changed = False
    for sector in sorted(os.listdir(SECTOR_DIR)):
        folder = os.path.join(SECTOR_DIR, sector)
        if not os.path.isdir(folder) or sector == "Unknown":
            continue
        for f in sorted(os.listdir(folder)):
            company = f[:-4]
            if f.endswith(".txt") and not f.endswith("_Score.txt") and company not in known:
                data.setdefault(sector, []).append(company)
                known.add(company)
                changed = True
    if changed:
        with open(SECTOR_MAP_JSON, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def company_to_sector() -> dict:
    return {c: s for s, cos in load_sector_map().items() for c in cos}
