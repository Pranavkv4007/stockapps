"""
Individual Stock API endpoints — /api/individual/*
"""

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
import pandas as pd
import os
import io
import json
import datetime

from backend.services.individual_service import (
    load_individual_scores,
    get_comparison_data,
    get_aligned,
    get_divergent,
    get_missing,
    get_tier_summary,
    get_data_freshness,
)
from backend.config import INDIVIDUAL_DIR, SECTOR_DIR
from backend.services.sector_map_service import company_to_sector, load_sector_map

router = APIRouter(prefix="/api/individual", tags=["individual"])

# Module-level cache with staleness detection
_df: pd.DataFrame | None = None
_last_mtime: float = 0.0


def _get_dir_mtime() -> float:
    """Get the latest modification time of any .txt file in Individual_Stocks."""
    latest = 0.0
    if os.path.isdir(INDIVIDUAL_DIR):
        for f in os.listdir(INDIVIDUAL_DIR):
            if f.endswith(".txt"):
                t = os.path.getmtime(os.path.join(INDIVIDUAL_DIR, f))
                if t > latest:
                    latest = t
    return latest


def _ensure_loaded():
    global _df, _last_mtime
    current_mtime = _get_dir_mtime()
    if _df is None or current_mtime > _last_mtime:
        _df = load_individual_scores()
        _last_mtime = current_mtime


def _refresh():
    global _df, _last_mtime
    _df = load_individual_scores()
    _last_mtime = _get_dir_mtime()


UNMAPPED_SECTOR = "Unmapped"


def _with_sector(df: pd.DataFrame) -> pd.DataFrame:
    """Copy of df with a Sector column from sector_map.json ("Unmapped" if absent)."""
    out = df.copy()
    out["Sector"] = out["Company"].map(company_to_sector()).fillna(UNMAPPED_SECTOR)
    return out


@router.get("/sectors")
def get_sectors():
    """Sectors that contain at least one individually analysed company, plus the raw map."""
    _ensure_loaded()
    sector_map = load_sector_map()
    if _df is None or _df.empty:
        return {"sectors": [], "map": sector_map}
    present = sorted(_with_sector(_df)["Sector"].unique().tolist(),
                     key=lambda s: (s == UNMAPPED_SECTOR, s))
    return {"sectors": present, "map": sector_map}


@router.get("/scores")
def get_scores(sort_by: str = Query("Combined Score"),
               min_score: float = Query(0, ge=0),
               max_score: float = Query(100, le=100)):
    """Returns all individual stock scores."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"data": [], "count": 0, "error": "No individual stock data found. Ensure Individual_Stocks directory exists."}

    df = _with_sector(_df)
    # Filter by score range on the chosen column if it exists
    if sort_by in df.columns:
        in_range = df[sort_by].between(min_score, max_score)
        # With the full default range, keep companies lacking this score (e.g. no
        # concall score yet) so they still appear in the table and Missing count
        if min_score <= 0 and max_score >= 100:
            in_range |= df[sort_by].isna()
        valid = df[in_range].sort_values(sort_by, ascending=False, na_position="last")
    else:
        valid = df
    return {"data": valid.fillna("").to_dict(orient="records"), "count": len(valid)}


@router.get("/comparison")
def get_comparison():
    """Returns companies with BOTH scores, including gap analysis."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"data": []}
    return {"data": get_comparison_data(_df)}


@router.get("/aligned")
def get_aligned_stocks():
    """Companies where |gap| <= 10."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"data": []}
    return {"data": get_aligned(_df)}


@router.get("/divergent")
def get_divergent_stocks():
    """Companies where |gap| > 10."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"data": []}
    return {"data": get_divergent(_df)}


@router.get("/missing")
def get_missing_scores():
    """Companies missing one or both scores."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"data": []}
    return {"data": get_missing(_df)}


@router.get("/tier-summary")
def tier_summary(sector: list[str] | None = Query(None)):
    """Count of companies per tier, optionally limited to the given sectors (repeat ?sector=)."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"data": {}}
    df = _df
    if sector is not None:
        df = _with_sector(_df)
        df = df[df["Sector"].isin(sector)]
        if df.empty:
            return {"data": {"Excellent": 0, "Good": 0, "Average": 0, "Weak": 0}}
    return {"data": get_tier_summary(df)}


@router.get("/download/csv")
def download_csv():
    """CSV download."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"error": "No data available"}
    buf = io.StringIO()
    _df.to_csv(buf, index=False)
    buf.seek(0)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=individual_stock_scores.csv"},
    )


@router.get("/download/json")
def download_json():
    """JSON download."""
    _ensure_loaded()
    if _df is None or _df.empty:
        return {"error": "No data available"}
    data = _df.fillna("").to_dict(orient="records")
    content = json.dumps(data, indent=2)
    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=individual_stock_scores.json"},
    )


@router.get("/freshness")
def freshness():
    """Data freshness indicator."""
    return {"files": get_data_freshness()}


@router.post("/refresh")
def refresh():
    """Refresh cached data."""
    _refresh()
    return {"status": "refreshed"}


# ── File Manager endpoints ────────────────────────────────────────────────────

def _scan_individual_files() -> dict:
    """Scan Individual_Stocks dir and return file presence + generation dates per company."""
    if not os.path.isdir(INDIVIDUAL_DIR):
        return {}
    companies: dict = {}
    for filename in sorted(os.listdir(INDIVIDUAL_DIR)):
        if not filename.endswith(".txt"):
            continue
        filepath = os.path.join(INDIVIDUAL_DIR, filename)
        mtime = datetime.date.fromtimestamp(os.path.getmtime(filepath)).isoformat()
        if filename.endswith("_concall_score.txt"):
            company = filename[: -len("_concall_score.txt")]
            key, date_key = "concall_score", "concall_score_date"
        elif filename.endswith("_concall.txt"):
            company = filename[: -len("_concall.txt")]
            key, date_key = "concall", "concall_date"
        else:
            company = filename[: -len(".txt")]
            key, date_key = "main", "main_date"
        companies.setdefault(company, {
            "main": False, "concall": False, "concall_score": False,
            "main_date": None, "concall_date": None, "concall_score_date": None,
        })
        companies[company][key] = True
        companies[company][date_key] = mtime
    return companies


@router.get("/files")
def get_files():
    """List all individual stock files with presence info per company."""
    return {"companies": _scan_individual_files()}


@router.get("/report/{company}")
def get_report(company: str):
    """Raw text of a company's three report files, for the frontend report viewer.

    Only names that already exist in Individual_Stocks/ are served, so the path
    parameter can never reach outside that folder.
    """
    if company not in _scan_individual_files():
        raise HTTPException(status_code=404, detail=f"No report files for '{company}'")

    def _read(suffix: str) -> str:
        path = os.path.join(INDIVIDUAL_DIR, f"{company}{suffix}")
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()

    walkthetalk = _read("_concall.txt")
    return {
        "company": company,
        "financial": _read(".txt"),
        "walkthetalk": walkthetalk,
        "concall_score": _read("_concall_score.txt"),
        # Walk the Talk written without search grounding carries this banner (individual_pipeline._SYNTHESIS_DISCLAIMER)
        "ungrounded": "NOT SEARCH-GROUNDED" in walkthetalk,
    }


INDIVIDUAL_SUFFIXES = {"main": ".txt", "concall": "_concall.txt", "concall_score": "_concall_score.txt"}


def remove_individual_files(company: str, type_list: list[str]) -> tuple[list[str], list[str]]:
    """Delete the given file types for a company in Individual_Stocks/. Returns (deleted, errors)."""
    deleted, errors = [], []
    if not company or os.path.basename(company) != company:
        return deleted, [f"Invalid company name: {company!r}"]
    for t in type_list:
        suffix = INDIVIDUAL_SUFFIXES.get(t)
        if not suffix:
            continue
        path = os.path.join(INDIVIDUAL_DIR, f"{company}{suffix}")
        if os.path.exists(path):
            try:
                os.remove(path)
                deleted.append(f"Individual_Stocks/{company}{suffix}")
            except Exception as e:
                errors.append(str(e))
    return deleted, errors


def remove_sector_financial_txt(company: str) -> tuple[list[str], list[str]]:
    """Delete Sector/*/{company}.txt — the scraped financial text (individual Step-1 cache)."""
    deleted, errors = [], []
    if not company or os.path.basename(company) != company or not os.path.isdir(SECTOR_DIR):
        return deleted, errors
    for sector_name in sorted(os.listdir(SECTOR_DIR)):
        path = os.path.join(SECTOR_DIR, sector_name, f"{company}.txt")
        if os.path.isfile(path):
            try:
                os.remove(path)
                deleted.append(f"Sector/{sector_name}/{company}.txt")
            except Exception as e:
                errors.append(str(e))
    return deleted, errors


@router.delete("/files/{company}")
def delete_individual_files(company: str, types: str = Query("")):
    """Delete specific file types for a company (types: main, concall, concall_score).

    Deleting the analysis (main) also deletes the company's financial .txt in every
    Sector/ folder, since that scraped text is what the analysis was built from.
    """
    if not os.path.isdir(INDIVIDUAL_DIR):
        raise HTTPException(status_code=404, detail="Individual_Stocks directory not found")
    type_list = [t.strip() for t in types.split(",") if t.strip()]
    deleted, errors = remove_individual_files(company, type_list)
    if "main" in type_list:
        d, e = remove_sector_financial_txt(company)
        deleted += d
        errors += e
    _refresh()
    return {"deleted": deleted, "errors": errors}
