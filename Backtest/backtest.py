"""
Point-in-time backtest of the individual pipeline for one Screener.in company.

For each decision date the pipeline is replayed as if it ran on that day:

  Financial (Steps 1-5)
    - Screener tables are cut to the quarters / fiscal years already reported by the
      date (quarter results assumed public 45 days after quarter end, Mar quarter and
      full year 60 days after).
    - The valuation snapshot (price, P/E, P/B, market cap) is rebuilt from the
      historical share price on that date.
    - TODAY'S DATE in every prompt is the decision date.
    - The company name is masked ("Company X") so the LLM cannot lean on hindsight.
    - Step 4 uses the pipeline's calculation fallback (web search would see the future).

  Concall (Steps 6-7)
    - The real Walk the Talk search prompt + an appended POINT-IN-TIME CUTOFF block
      (sources dated on/before the date only, one dated source per row), run through
      the same best-of-N search as the live pipeline.
    - Code filter: rows whose source is dated after the cutoff, that have no
      resolvable source date, or that quote an actual for a year not yet reported
      are dropped. Step 7 scores only the filtered table.

Signal = the live assign_signal(financial, concall, forward_guided_growth).
Return = latest Screener price / price on the decision date.

All output goes to Backtest/results/<company>/ — never Individual_Stocks/ or Sector/.

Usage (from the repo root, venv python):
  .venv\\Scripts\\python.exe Backtest\\backtest.py https://www.screener.in/company/CUPID/ ^
      --dates 2024-11-15 2025-05-31
  options: --skip-concall  --skip-financial  --force (ignore cached per-date outputs)
           --refresh (re-download the Screener page and price history)
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Full App"))
os.chdir(os.path.join(ROOT, "Full App"))  # backend.config resolves paths from here

import requests  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402

from backend.services import prompts  # noqa: E402
from backend.services.llm_service import (  # noqa: E402
    llm, llm_structured_json, clean_and_parse_json, llm_checked, openai_llm_search,
    clean_text_for_llm, has_overall_score, has_credibility_score,
    FIX_OVERALL_SCORE, FIX_CREDIBILITY_SCORE,
)
from backend.services.individual_service import (  # noqa: E402
    extract_overall_score, extract_credibility_score, extract_forward_guided_growth,
    assign_tier, assign_signal,
)
from backend.services.scraper_service import HEADERS  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "Backtest", "results")
MASK = "Company X"
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
QUARTERLY = {"quarters", "shareholding"}
SECTIONS = ["quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios", "shareholding"]
SEARCH_SYSTEM = (  # same text as individual_pipeline._step_6
    "You are a financial research analyst with live web search access. "
    "Your job is to search for actual earnings call transcripts, investor presentations, "
    "and official financial filings to find real management guidance and outcomes. "
    "Always prefer data you find via search over anything in your training data. "
    "Do not add training-data disclaimers — you are search-grounded."
)


# ── Screener page + price history ──────────────────────────────────────────

def mdate(label):
    """'Mar 2024' -> date(2024, 3, 31) (month end); None for TTM / non-period headers."""
    try:
        d = dt.datetime.strptime(label.strip(), "%b %Y").date()
    except ValueError:
        return None
    return (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)


def num(s):
    try:
        return float(s.replace(",", "").replace("%", "").strip())
    except (ValueError, AttributeError):
        return None


class Company:
    def __init__(self, url, refresh=False):
        self.url = url
        slug = re.search(r"/company/([^/]+)/", url)
        self.ticker = slug.group(1) if slug else "COMPANY"
        self.dir = os.path.join(RESULTS_DIR, self.ticker + ("_consolidated" if "consolidated" in url else ""))
        raw = os.path.join(self.dir, "raw")
        os.makedirs(raw, exist_ok=True)
        page, price = os.path.join(raw, "page.html"), os.path.join(raw, "price.json")
        if refresh or not os.path.exists(page):
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            open(page, "wb").write(r.content)
            time.sleep(1)  # screener.in rate limit
        self.html = open(page, "rb").read()
        self.soup = BeautifulSoup(self.html.decode("utf-8"), "html.parser")
        title = self.soup.title.string if self.soup.title else self.ticker
        self.name = title.split(" share price")[0].strip()
        if refresh or not os.path.exists(price):
            cid = self.soup.find(attrs={"data-company-id": True})["data-company-id"]
            r = requests.get(f"https://www.screener.in/api/company/{cid}/chart/?q=Price&days=3650",
                             headers=HEADERS, timeout=30)
            r.raise_for_status()
            open(price, "w", encoding="utf-8").write(r.text)
            time.sleep(1)
        values = next(x for x in json.load(open(price, encoding="utf-8"))["datasets"]
                      if x["metric"] == "Price")["values"]
        self.prices = [(dt.date.fromisoformat(d), float(p)) for d, p in values]
        links = {a.get("title"): a.get_text(strip=True) for a in self.soup.select("#peers a[href*='/market/']")}
        self.sector = links.get("Sector") or links.get("Broad Sector") or "Unknown"
        self.sub_sector = links.get("Industry") or links.get("Broad Industry") or "Unknown"
        about = self.soup.find(class_="about")
        self.about = about.get_text(" ", strip=True) if about else ""
        base = re.sub(r"\b(ltd|limited)\b\.?", "", self.name, flags=re.I).strip()
        self.mask_terms = sorted({t for t in [base, base.split()[0] if base else "", self.ticker] if len(t) >= 3},
                                 key=len, reverse=True)

    def table(self, sec_id):
        sec = self.soup.find("section", id=sec_id)
        t = sec.find("table") if sec else None
        if t is None or t.find("thead") is None:
            return None
        head = [c.get_text(strip=True) for c in t.find("thead").find_all(["th", "td"])]
        rows = [[c.get_text(strip=True) for c in tr.find_all(["td", "th"])] for tr in t.find("tbody").find_all("tr")]
        return head, [r for r in rows if any(x.strip() for x in r) and not r[0].startswith("Raw PDF")]

    def price_on(self, d):
        before = [p for t, p in self.prices if t <= d]
        return before[-1] if before else None

    @property
    def latest_price(self):
        return self.prices[-1]

    def limits(self, d):
        """(last reported quarter end, last reported fiscal-year end) as of date d."""
        def public(end):
            return end + dt.timedelta(days=60 if end.month == 3 else 45) <= d
        q_head = (self.table("quarters") or ([], []))[0]
        fy_head = (self.table("profit-loss") or ([], []))[0]
        qs = [mdate(h) for h in q_head if mdate(h) and public(mdate(h))]
        fys = [mdate(h) for h in fy_head if mdate(h) and public(mdate(h))]
        return (max(qs) if qs else None), (max(fys) if fys else None)

    def mask(self, text):
        for term in self.mask_terms:
            text = re.sub(re.escape(term), MASK, text, flags=re.I)
        return text


def cut(company, sec_id, limit):
    t = company.table(sec_id)
    if t is None or limit is None:
        return None
    head, rows = t
    keep = [0] + [i for i, h in enumerate(head) if i and mdate(h) and mdate(h) <= limit]
    return head, rows, keep


def render(sec_id, head, rows, keep):
    lines = [f"\n{'=' * 60}", f"  {sec_id.replace('-', ' ').title()}", f"{'=' * 60}",
             " | ".join(head[i] for i in keep), "-" * 80]
    lines += [" | ".join(r[i] if i < len(r) else "" for i in keep) for r in rows]
    return "\n".join(lines)


def row(rows, prefix):
    return next((r for r in rows if r[0].replace("+", "").strip().lower().startswith(prefix.lower())), None)


def snapshot(company, d, q_lim, fy_lim):
    price = company.price_on(d)
    yr = [p for t, p in company.prices if d - dt.timedelta(days=365) <= t <= d]
    eps_ttm = None
    q = cut(company, "quarters", q_lim)
    if q and len(q[2]) >= 5 and row(q[1], "EPS"):
        eps_ttm = sum(num(row(q[1], "EPS")[i]) or 0 for i in q[2][-4:])
    pl = cut(company, "profit-loss", fy_lim)
    shares = None
    if pl and row(pl[1], "EPS") and row(pl[1], "Net Profit"):
        eps_fy, np_fy = num(row(pl[1], "EPS")[pl[2][-1]]), num(row(pl[1], "Net Profit")[pl[2][-1]])
        eps_ttm = eps_ttm if eps_ttm is not None else eps_fy
        shares = np_fy / eps_fy if eps_fy else None  # Cr shares, split/bonus-adjusted
    bs = cut(company, "balance-sheet", fy_lim)
    equity = None
    if bs and row(bs[1], "Equity Capital") and row(bs[1], "Reserves"):
        equity = sum(num(row(bs[1], n)[bs[2][-1]]) or 0 for n in ("Equity Capital", "Reserves"))
    ra = cut(company, "ratios", fy_lim)
    roce = row(ra[1], "ROCE")[ra[2][-1]] if ra and row(ra[1], "ROCE") else "n/a"
    parts = [f"Current Price ₹ {price:.2f}"]
    if shares:
        parts.insert(0, f"Market Cap ₹ {price * shares:,.0f} Cr. (approx.)")
    if yr:
        parts.append(f"52w High / Low ₹ {max(yr):.2f} / {min(yr):.2f}")
    if eps_ttm and eps_ttm > 0:
        parts.append(f"Stock P/E (TTM) {price / eps_ttm:.1f} | TTM EPS ₹ {eps_ttm:.2f}")
    if equity and shares:
        bv = equity / shares
        parts.append(f"Book Value ₹ {bv:.2f} | Price/Book {price / bv:.1f}")
    parts.append(f"ROCE (last FY) {roce}")
    return price, (f"Market snapshot as of {d:%d %B %Y} (split/bonus-adjusted per-share figures):\n"
                   + " | ".join(parts))


def site_text(company, d, q_lim, fy_lim):
    _, snap = snapshot(company, d, q_lim, fy_lim)
    parts = [f"{MASK} — Screener.in company page (data as available on {d:%d %B %Y})",
             f"Sector: {company.sector} > {company.sub_sector}", "About: " + company.about, snap]
    for sid in SECTIONS:
        c = cut(company, sid, q_lim if sid in QUARTERLY else fy_lim)
        if c:
            parts.append(render(sid, *c))
    return company.mask("\n\n".join(parts))


# ── Financial: Steps 1-5 ───────────────────────────────────────────────────

def run_financial(company, d, q_lim, fy_lim, kpi_json, force):
    out = os.path.join(company.dir, f"{d}_final.txt")
    if os.path.exists(out) and not force:
        return extract_overall_score(out)
    text = site_text(company, d, q_lim, fy_lim)
    open(os.path.join(company.dir, f"{d}_input.txt"), "w", encoding="utf-8").write(text)
    s1 = llm(prompts.DEFAULT_SYSTEM_PROMPT_SCREENER_IND, prompts.user_prompt_screener_ind(text), "gpt4o")
    s2raw = llm_structured_json(prompts.DEFAULT_SYSTEM_PROMPT_JSON_IND, prompts.create_user_json(s1), "gpt4o")
    s2 = clean_and_parse_json(s2raw) or s2raw
    s4 = llm(prompts.DEFAULT_SYSTEM_PROMPT_KPI_CAL, prompts.user_prompts_kpi_cal(s2, kpi_json), "openai")
    s4c = llm(prompts.DEFAULT_SYSTEM_PROMPT_KPI_CLEAN, prompts.user_prompt_kpi_clean(s4), "openai")
    s5 = llm_checked(prompts.DEFAULT_SYSTEM_PROMPT_FINAL,
                     prompts.create_user_prompt_final(MASK, company.sector, company.sub_sector, s2, s4c),
                     "openai", has_overall_score, FIX_OVERALL_SCORE)
    open(out, "w", encoding="utf-8").write(s5)
    return extract_overall_score(out)


# ── Concall: Steps 6-7 with a date cutoff ──────────────────────────────────

def fy_num(month_end):
    return month_end.year % 100 if month_end.month <= 3 else month_end.year % 100 + 1


def actuals_at(company, fy_lim):
    table = prompts.annual_actuals_table(company.html)
    if not table or fy_lim is None:
        return None, None
    last = fy_num(fy_lim)
    keep = [ln for ln in table.splitlines()
            if not ln.startswith("| TTM")
            and not ((m := re.match(r"\|\s*FY(\d\d)\s*\|", ln)) and int(m.group(1)) > last)]
    return "\n".join(keep), last


def cutoff_block(d, last_fy):
    return f"""

### CRITICAL: POINT-IN-TIME CUTOFF (non-negotiable — overrides everything above)
- This analysis is being made on **{d:%d %B %Y}**. Treat that as today. Nothing after it has happened yet.
- Use ONLY documents published on or before {d:%d %B %Y} (earnings-call transcripts, investor presentations, annual reports, exchange filings, press releases, news). IGNORE every search result published after that date, and never use anything you remember about events after it.
- The latest reported fiscal year is **FY{last_fy}**. For any target year after FY{last_fy}, the Actual Outcome cell must read exactly "Not yet reported as of {d:%d %b %Y}".
- Add a final column **Source & Date** to the table: for every row give the document AND its publication date (e.g. "Q3 FY25 earnings call, 2025-02-12" or "FY24 Annual Report, Aug 2024"). Rows without a source dated on or before {d:%d %B %Y} will be discarded.
- SELF-CHECK before output: "Is every Source & Date on or before {d:%d %B %Y}? Does any cell mention a result, quarter, order, or event after that date?" If so, remove it.
"""


def _norm_dashes(text):
    return re.sub("[‐‑‒–—]", "-", text)


def latest_date(text):
    """Latest date in a cell: ISO date, '15 Nov 2022' / '15-Nov-2022', 'Nov 2022'. Only when the
    cell has no calendar date: inferred from 'Q3 FY25 call' or 'FY24 Annual Report' (a cell with
    a real date may also name a future *target* quarter, e.g. 'ramp by Q3 FY27').
    Month-only dates count as the 1st of the month."""
    t, found = _norm_dashes(text).lower(), []
    mon = "|".join(MONTHS)
    for y, m, d in re.findall(r"(20\d\d)-(\d\d)-(\d\d)", t):
        found.append(dt.date(int(y), int(m), int(d)))
    for d, m, y in re.findall(rf"\b(\d{{1,2}})[\s-]+({mon})[a-z]*\.?[\s,-]+(20\d\d)", t):
        found.append(dt.date(int(y), MONTHS.index(m) + 1, int(d)))
    for m, y in re.findall(rf"\b({mon})[a-z]*\.?[\s,-]+(?:\d{{1,2}},?\s+)?(20\d\d)", t):
        found.append(dt.date(int(y), MONTHS.index(m) + 1, 1))
    if found:
        return max(found)
    for q, y in re.findall(r"\bq([1-4])\s*fy\s*'?(\d\d)\b", t):  # results call ~6 weeks after quarter end
        y = 2000 + int(y)
        found.append({1: dt.date(y - 1, 8, 1), 2: dt.date(y - 1, 11, 1),
                      3: dt.date(y, 2, 1), 4: dt.date(y, 5, 15)}[int(q)])
    for y in re.findall(r"\bfy\s*'?(\d\d)\s+annual report", t):
        found.append(dt.date(2000 + int(y), 8, 1))
    return max(found) if found else None


def filter_rows(text, d, last_fy):
    """Keep only Walk the Talk rows that are provably point-in-time. Returns (table, log)."""
    lines = text.splitlines()
    hdr = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("|") and "guidance" in ln.lower()), None)
    if hdr is None:
        return None, []
    kept, log = lines[hdr:hdr + 2], []
    for ln in lines[hdr + 2:]:
        if re.match(r"\s*\|\s*:?-{3,}", ln):
            break  # next table starts
        if not ln.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 3 or not re.search(r"FY\s*'?\d\d", cells[0], re.I):
            continue
        fys = re.findall(r"FY\s*'?(\d\d)", cells[0], re.I)
        target_fy = int(fys[-1]) if fys else None
        source = latest_date(cells[-1])
        # guidance cell may name a future target date ("by March 2026") — that is not leakage
        others = latest_date(" | ".join([cells[0]] + cells[2:-1]).lower().replace("not yet reported as of", ""))
        outcome = cells[2]
        if source is None:
            reason = "no resolvable source date"
        elif source > d:
            reason = f"source dated {source} > cutoff"
        elif others and others > d:
            reason = f"row mentions {others} > cutoff"
        elif target_fy and target_fy > last_fy and re.search(r"\d", outcome) and "not yet" not in outcome.lower():
            reason = f"quotes FY{target_fy} actual, not reported by cutoff"
        else:
            reason = "KEPT"
            kept.append(ln)
        log.append([cells[0][:40], cells[-1][:90], reason])
    return "\n".join(kept), log


def run_concall(company, d, fy_lim, force):
    out = os.path.join(company.dir, f"{d}_concall_score.txt")
    flog = os.path.join(company.dir, f"{d}_wtt_filter.json")
    if os.path.exists(out) and not force:
        log = json.load(open(flog, encoding="utf-8")) if os.path.exists(flog) else []
        return extract_credibility_score(out), extract_forward_guided_growth(out), log
    actuals, last_fy = actuals_at(company, fy_lim)
    if last_fy is None:
        return None, None, [["-", "-", "no fiscal year reported by cutoff"]]
    up = prompts.user_prompt_walkthetalk_search(company.name, company.url, actuals) + cutoff_block(d, last_fy)
    attempts = []
    raw = prompts.best_walkthetalk_search(lambda: openai_llm_search(SEARCH_SYSTEM, up, "openai"), attempts.append)
    open(os.path.join(company.dir, f"{d}_wtt_raw.txt"), "w", encoding="utf-8").write(raw)
    table, log = filter_rows(raw, d, last_fy)
    log = [["search", a, ""] for a in attempts] + log
    json.dump(log, open(flog, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not table or not any(r[2] == "KEPT" for r in log):
        return None, None, log
    note = (f"(Point-in-time Walk the Talk as of {d:%d %B %Y}. Rows sourced after that date were removed. "
            f"Reported actuals available through FY{last_fy}.)\n\n")
    s7 = llm_checked(prompts.DEFAULT_SYSTEM_PROMPT_CONCALL_SCORE,
                     prompts.prompt_concall_score(company.name, clean_text_for_llm(note + table), "openai_search"),
                     "openai", has_credibility_score, FIX_CREDIBILITY_SCORE)
    open(out, "w", encoding="utf-8").write(s7)
    return extract_credibility_score(out), extract_forward_guided_growth(out), log


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url")
    ap.add_argument("--dates", nargs="+", required=True, help="decision dates, YYYY-MM-DD")
    ap.add_argument("--skip-financial", action="store_true")
    ap.add_argument("--skip-concall", action="store_true")
    ap.add_argument("--force", action="store_true", help="recompute dates that already have outputs")
    ap.add_argument("--refresh", action="store_true", help="re-download page and price history")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    company = Company(args.url, args.refresh)
    last_date, last_px = company.latest_price
    print(f"{company.name} | {company.sector} > {company.sub_sector} | latest ₹{last_px} on {last_date}")
    kpi_path = os.path.join(company.dir, "kpi_list.txt")
    kpi_json = None
    if not args.skip_financial:
        if os.path.exists(kpi_path):
            kpi_json = open(kpi_path, encoding="utf-8").read()
        else:
            kpi_json = llm(prompts.DEFAULT_SYSTEM_PROMPT_KPI,
                           prompts.user_prompts_kpi(company.sector, company.sub_sector), "openai")
            open(kpi_path, "w", encoding="utf-8").write(kpi_json)

    summary_path = os.path.join(company.dir, "summary.json")
    summary = {r["date"]: r for r in json.load(open(summary_path, encoding="utf-8"))} \
        if os.path.exists(summary_path) else {}
    for ds in args.dates:
        d = dt.date.fromisoformat(ds)
        prompts._today = lambda d=d: d.strftime("%d %B %Y")  # every prompt's TODAY'S DATE
        q_lim, fy_lim = company.limits(d)
        price = company.price_on(d)
        rec = summary.get(ds, {"date": ds})
        rec.update({"last_quarter": f"{q_lim:%b %Y}" if q_lim else None,
                    "last_fy": f"{fy_lim:%b %Y}" if fy_lim else None,
                    "price": price, "latest_price": last_px,
                    "return_x": round(last_px / price, 2) if price else None})
        try:
            if not args.skip_financial:
                rec["financial"] = run_financial(company, d, q_lim, fy_lim, kpi_json, args.force)
            if not args.skip_concall:
                con, fwd, log = run_concall(company, d, fy_lim, args.force)
                rec.update({"concall": con, "forward_guided_cagr": fwd,
                            "wtt_rows_kept": sum(1 for r in log if r[2] == "KEPT"),
                            "wtt_rows_total": sum(1 for r in log if r[0] != "search")})
            rec["error"] = None
        except Exception as e:  # noqa: BLE001 — keep going with the next date
            rec["error"] = f"{type(e).__name__}: {e}"
        rec["tier"] = assign_tier(rec.get("financial"))
        rec["signal"] = assign_signal(rec.get("financial"), rec.get("concall"), rec.get("forward_guided_cagr"))
        summary[ds] = rec
        print(json.dumps(rec, ensure_ascii=False), flush=True)

    rows = [summary[k] for k in sorted(summary)]
    json.dump(rows, open(summary_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    cols = ["date", "last_quarter", "last_fy", "price", "latest_price", "return_x", "financial", "tier",
            "concall", "forward_guided_cagr", "signal", "wtt_rows_kept", "wtt_rows_total", "error"]
    with open(os.path.join(company.dir, "summary.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\nSaved {summary_path}")


if __name__ == "__main__":
    main()
