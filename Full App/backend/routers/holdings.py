"""
Holdings (companies the user owns) — shared with the MyHoldings Streamlit app.

Store: MyHoldings/holdings.json, same schema MyHoldingsApp.py reads/writes
({"holdings": [{company_name, url, sector_name, sub_sector, sector_url,
added_date, last_analyzed}]}). Companies are matched by company_name, which is
the Individual_Stocks file stem the rest of the Full App uses.
"""

import datetime
import json
import os
import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.config import HUB_ROOT
from backend.routers.individual import resolve_company_urls
from backend.services.sector_map_service import company_to_sector

router = APIRouter(prefix="/api/holdings", tags=["holdings"])

HOLDINGS_FILE = os.path.join(HUB_ROOT, "MyHoldings", "holdings.json")
_lock = threading.Lock()


def _load() -> list[dict]:
    if not os.path.exists(HOLDINGS_FILE):
        return []
    with open(HOLDINGS_FILE, encoding="utf-8") as fh:
        return json.load(fh).get("holdings", [])


def _save(holdings: list[dict]) -> None:
    os.makedirs(os.path.dirname(HOLDINGS_FILE), exist_ok=True)
    tmp = HOLDINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"holdings": holdings}, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, HOLDINGS_FILE)


class HoldingIn(BaseModel):
    company: str
    url: str | None = None


@router.get("")
def list_holdings():
    return {"holdings": _load()}


@router.post("")
def add_holding(body: HoldingIn):
    name = body.company.strip()
    if not name:
        raise HTTPException(400, "Company name is required.")
    with _lock:
        holdings = _load()
        if any(h.get("company_name") == name for h in holdings):
            return {"added": False, "holdings": holdings}
        url = body.url or (resolve_company_urls([name]).get(name) or {}).get("url") or ""
        try:
            sector = company_to_sector().get(name) or ""
        except Exception:
            sector = ""
        holdings.append({
            "company_name": name,
            "url": url,
            "sector_name": sector,
            "sub_sector": "",
            "sector_url": None,
            "added_date": datetime.date.today().isoformat(),
            "last_analyzed": None,
        })
        _save(holdings)
    return {"added": True, "holdings": holdings}


@router.delete("/{company}")
def remove_holding(company: str):
    with _lock:
        holdings = _load()
        kept = [h for h in holdings if h.get("company_name") != company]
        if len(kept) == len(holdings):
            raise HTTPException(404, f"{company} is not in holdings.")
        _save(kept)
    return {"removed": True, "holdings": kept}
