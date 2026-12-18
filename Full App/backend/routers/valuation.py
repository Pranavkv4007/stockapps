"""
Bear / Neutral / Bull valuation per company (report viewer → Valuation tab).

Stored results live in Valuations/{Company}.json, every run kept (company_json_service.save_valuation).
A run is one Gemini 3.1 Pro call over the company's financial + concall-score reports
in Individual_Stocks/, so it needs both files to exist.
"""

import os
import threading

from fastapi import APIRouter, HTTPException

from backend.config import INDIVIDUAL_DIR
from backend.services import company_json_service as cjs

router = APIRouter(prefix="/api/valuation", tags=["valuation"])

_running: set[str] = set()
_lock = threading.Lock()


def _inputs_missing(company: str) -> list[str]:
    """Report files the valuation needs that do not exist for this company."""
    need = {"financial analysis": f"{company}.txt", "concall score": f"{company}_concall_score.txt"}
    return [label for label, name in need.items() if not os.path.isfile(os.path.join(INDIVIDUAL_DIR, name))]


def _check_name(company: str) -> None:
    try:
        cjs.valuation_path(company)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{company}")
def get_valuation(company: str):
    """{exists, running, missing_inputs, record, runs}. runs = every stored run, oldest first;
    record = the latest one (or null)."""
    _check_name(company)
    return _payload(company)


def _payload(company: str) -> dict:
    runs = cjs.load_valuation_runs(company)
    return {
        "company": company,
        "exists": bool(runs),
        "running": company in _running,
        "missing_inputs": _inputs_missing(company),
        "record": runs[-1] if runs else None,
        "runs": runs,
    }


@router.post("/{company}/run")
def run_valuation(company: str):
    """Run the valuation now (blocking, ~1–3 min; FastAPI runs it in a worker thread) and store it."""
    _check_name(company)
    missing = _inputs_missing(company)
    if missing:
        raise HTTPException(status_code=400, detail="Run the individual pipeline first; missing: " + ", ".join(missing))
    with _lock:
        if company in _running:
            raise HTTPException(status_code=409, detail=f"A valuation for {company} is already running.")
        _running.add(company)
    try:
        cjs.save_valuation(cjs.analyze_company_json(company), source="app")
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=502, detail=str(e))
    except SystemExit as e:  # _model_id() reports a missing models.json key this way
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        with _lock:
            _running.discard(company)
    return _payload(company)
