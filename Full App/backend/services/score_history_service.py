"""
Score history — one SQLite row per company per run (financial + concall score with its date),
kept so a score trend per company survives reruns that overwrite Individual_Stocks/.

Rule: a run is stored only if it is the company's first snapshot, or its date is more than
SNAPSHOT_MIN_GAP_DAYS after the company's latest stored snapshot. A rerun inside that window
is ignored (the first snapshot of the window is kept).

Scores are read with the extraction / tier / signal functions in individual_service.py —
no regex or threshold copies live here.

Backfill / print:  (from Full App/)  ..\\.venv\\Scripts\\python.exe -m backend.services.score_history_service
"""

import os
import sqlite3
import datetime
from contextlib import contextmanager

from backend.config import INDIVIDUAL_DIR, SCORE_HISTORY_DB
from backend.services.individual_service import (
    extract_overall_score,
    extract_credibility_score,
    extract_forward_guided_growth,
    assign_tier,
    assign_signal,
)

SNAPSHOT_MIN_GAP_DAYS = 30
UNMAPPED_SECTOR = "Unmapped"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS score_snapshots (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    company             TEXT NOT NULL,
    snapshot_date       TEXT NOT NULL,
    period              TEXT NOT NULL,
    financial_score     INTEGER,
    concall_score       REAL,
    combined_score      REAL,
    forward_guided_cagr REAL,
    tier                TEXT,
    signal              TEXT,
    concall_grounded    INTEGER,
    sector              TEXT,
    recorded_at         TEXT NOT NULL,
    UNIQUE(company, snapshot_date)
);
CREATE INDEX IF NOT EXISTS ix_company_date ON score_snapshots(company, snapshot_date);
"""

_COLUMNS = ["company", "snapshot_date", "period", "financial_score", "concall_score",
            "combined_score", "forward_guided_cagr", "tier", "signal", "concall_grounded",
            "sector", "recorded_at"]


@contextmanager
def _connect(db_path: str | None = None):
    """Commit on success, roll back on error, and ALWAYS close: an open sqlite handle locks
    score_history.db on Windows (a running Full App then blocks git checkout/merge)."""
    conn = sqlite3.connect(db_path or SCORE_HISTORY_DB)
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def _file_date(path: str) -> datetime.date | None:
    return datetime.date.fromtimestamp(os.path.getmtime(path)) if os.path.exists(path) else None


def _sector_lookup() -> dict:
    try:
        from backend.services.sector_map_service import company_to_sector
        return company_to_sector()
    except Exception:
        return {}


def build_snapshot(company: str, ind_dir: str | None = None, sectors: dict | None = None) -> dict | None:
    """Row for the company's current files, or None if neither score extracts."""
    ind_dir = ind_dir or INDIVIDUAL_DIR
    fin_path = os.path.join(ind_dir, company + ".txt")
    score_path = os.path.join(ind_dir, company + "_concall_score.txt")
    wtt_path = os.path.join(ind_dir, company + "_concall.txt")

    fin = extract_overall_score(fin_path) if os.path.exists(fin_path) else None
    con = extract_credibility_score(score_path) if os.path.exists(score_path) else None
    if fin is None and con is None:
        return None
    fwd = extract_forward_guided_growth(score_path) if os.path.exists(score_path) else None

    run_date = _file_date(fin_path) or _file_date(score_path)
    combined = round((fin + con) / 2, 1) if fin is not None and con is not None else None

    grounded = None
    if os.path.exists(wtt_path):
        with open(wtt_path, "r", encoding="utf-8", errors="replace") as f:
            # Same banner check as /api/individual/report (individual_pipeline._SYNTHESIS_DISCLAIMER)
            grounded = 0 if "NOT SEARCH-GROUNDED" in f.read() else 1

    if sectors is None:
        sectors = _sector_lookup()

    return {
        "company": company,
        "snapshot_date": run_date.isoformat(),
        "period": run_date.strftime("%Y-%m"),
        "financial_score": fin,
        "concall_score": con,
        "combined_score": combined,
        "forward_guided_cagr": fwd,
        "tier": assign_tier(combined if combined is not None else (fin or con)),
        "signal": assign_signal(fin, con, fwd),
        "concall_grounded": grounded,
        "sector": sectors.get(company, UNMAPPED_SECTOR),
        "recorded_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }


def _insert_if_due(conn: sqlite3.Connection, row: dict) -> bool:
    last = conn.execute(
        "SELECT MAX(snapshot_date) FROM score_snapshots WHERE company = ?", (row["company"],)
    ).fetchone()[0]
    if last is not None:
        gap = (datetime.date.fromisoformat(row["snapshot_date"]) - datetime.date.fromisoformat(last)).days
        if gap <= SNAPSHOT_MIN_GAP_DAYS:
            return False
    cur = conn.execute(
        f"INSERT OR IGNORE INTO score_snapshots ({', '.join(_COLUMNS)}) "
        f"VALUES ({', '.join('?' for _ in _COLUMNS)})",
        [row[c] for c in _COLUMNS],
    )
    return cur.rowcount == 1


def record_snapshot(company: str, ind_dir: str | None = None, db_path: str | None = None) -> bool:
    """Store the company's current scores if due. True if a row was added."""
    row = build_snapshot(company, ind_dir)
    if row is None:
        return False
    with _connect(db_path) as conn:
        return _insert_if_due(conn, row)


def _companies(ind_dir: str) -> list[str]:
    names = set()
    for filename in os.listdir(ind_dir):
        if filename.endswith("_concall_score.txt"):
            names.add(filename[: -len("_concall_score.txt")])
        elif filename.endswith(".txt") and "_" not in filename[:-4]:
            names.add(filename[:-4])
    return sorted(names)


def sync_all(ind_dir: str | None = None, db_path: str | None = None) -> int:
    """Record every company in Individual_Stocks/ that is due. Returns rows added."""
    ind_dir = ind_dir or INDIVIDUAL_DIR
    if not os.path.isdir(ind_dir):
        return 0
    sectors = _sector_lookup()
    added = 0
    with _connect(db_path) as conn:
        for company in _companies(ind_dir):
            row = build_snapshot(company, ind_dir, sectors)
            if row is not None and _insert_if_due(conn, row):
                added += 1
    return added


def get_history(company: str | None = None, db_path: str | None = None) -> list[dict]:
    with _connect(db_path) as conn:
        if company:
            rows = conn.execute(
                "SELECT * FROM score_snapshots WHERE company = ? ORDER BY snapshot_date", (company,))
        else:
            rows = conn.execute("SELECT * FROM score_snapshots ORDER BY company, snapshot_date")
        return [dict(r) for r in rows]


if __name__ == "__main__":
    print(f"DB: {SCORE_HISTORY_DB}")
    print(f"Rows added: {sync_all()}")
    rows = get_history()
    print(f"{'Company':<46} {'Period':<8} {'Date':<11} {'Fin':>4} {'Concall':>8} {'Comb':>6}  Signal")
    for r in rows:
        fmt = lambda v: "-" if v is None else v
        print(f"{r['company'][:46]:<46} {r['period']:<8} {r['snapshot_date']:<11} "
              f"{fmt(r['financial_score']):>4} {fmt(r['concall_score']):>8} {fmt(r['combined_score']):>6}  {r['signal']}")
    print(f"Total snapshots: {len(rows)}")
