"""
Build ReportIndex/index.html — one self-contained page with:
  * a score table for every company in Individual_Stocks/, grouped by sector
  * the full text of each company's 3 reports (financial / walk the talk / concall score)

Scores, tiers and signals come from the Full App services (individual_service.py,
sector_map_service.py), so no regex or threshold is duplicated here (Law #1).
Read-only over Individual_Stocks/ and scores.json; writes only ReportIndex/index.html.

Usage (from repo root):
    .venv\\Scripts\\python.exe ReportIndex\\build_index.py
"""

import datetime
import html
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "Full App"))

from backend.config import INDIVIDUAL_DIR, SIGNAL_COLORS, TIER_THRESHOLDS  # noqa: E402
from backend.services.individual_service import (  # noqa: E402
    assign_signal,
    assign_tier,
    extract_credibility_score,
    extract_forward_guided_growth,
    extract_overall_score,
)
from backend.services.sector_map_service import company_to_sector  # noqa: E402

OUT = os.path.join(HERE, "index.html")
UNCLASSIFIED = "Unclassified"

# file suffix -> report key (classification mirrors load_individual_scores)
KINDS = [("_concall_score.txt", "score"), ("_concall.txt", "wtt")]


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def collect():
    companies = {}
    for fn in sorted(os.listdir(INDIVIDUAL_DIR)):
        if not fn.endswith(".txt"):
            continue
        path = os.path.join(INDIVIDUAL_DIR, fn)
        stem = fn[:-4]
        kind, company = None, None
        for suffix, k in KINDS:
            if fn.endswith(suffix):
                kind, company = k, fn[: -len(suffix)]
                break
        if kind is None:
            if "_" in stem:
                continue  # not a valid pipeline filename; ignore
            kind, company = "fin", stem
        c = companies.setdefault(company, {"reports": {}})
        c["reports"][kind] = read_text(path)
        if kind == "fin":
            c["fin"] = extract_overall_score(path)
            c["date"] = datetime.date.fromtimestamp(os.path.getmtime(path)).isoformat()
        elif kind == "score":
            c["con"] = extract_credibility_score(path)
            c["fwd"] = extract_forward_guided_growth(path)

    sectors = company_to_sector()
    rows = []
    for name, c in sorted(companies.items()):
        fin, con, fwd = c.get("fin"), c.get("con"), c.get("fwd")
        combined = round((fin + con) / 2, 1) if fin is not None and con is not None else None
        tier_basis = combined if combined is not None else (fin if fin is not None else con)
        rows.append({
            "name": name,
            "sector": sectors.get(name, UNCLASSIFIED),
            "fin": fin,
            "con": con,
            "combined": combined,
            "fwd": fwd,
            "tier": assign_tier(tier_basis),
            "signal": assign_signal(fin, con, fwd),
            "date": c.get("date"),
            "reports": c["reports"],
        })
    return rows


def build():
    rows = collect()
    data = {
        "rows": rows,
        "signalColors": SIGNAL_COLORS,
        "tiers": [{"min": t[0], "label": t[1], "bg": t[2], "fg": t[3]} for t in TIER_THRESHOLDS],
        "generated": datetime.datetime.now().strftime("%d %b %Y, %H:%M"),
    }
    # escape "</" so report text can never close the <script> tag
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = TEMPLATE.replace("__DATA__", payload)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page)
    n_sec = len({r["sector"] for r in rows})
    print(f"Wrote {OUT}: {len(rows)} companies, {n_sec} sectors, {os.path.getsize(OUT)//1024} KB")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Stock Reports Index</title>
<script src="https://cdn.jsdelivr.net/npm/marked@12/marked.min.js"></script>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: 'Segoe UI', system-ui, sans-serif; background: #0f1117; color: #e2e8f0; }
  a { color: #60a5fa; }
  header { padding: 1.5rem 2rem 1rem; background: linear-gradient(135deg,#1e293b,#0f172a); border-bottom: 1px solid #334155; }
  header h1 { margin: 0; font-size: 1.6rem; }
  header p { margin: .3rem 0 0; color: #64748b; font-size: .85rem; }
  .stats { display: flex; gap: .75rem; flex-wrap: wrap; padding: 1rem 2rem; }
  .stat { background: #1e293b; border-radius: 8px; padding: .6rem 1rem; min-width: 110px; }
  .stat .n { font-size: 1.4rem; font-weight: 800; color: #38bdf8; }
  .stat .l { font-size: .72rem; color: #64748b; }
  .controls { display: flex; gap: .75rem; flex-wrap: wrap; align-items: center; padding: 0 2rem 1rem; }
  .controls input, .controls select { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: .45rem .7rem; font-size: .85rem; }
  .controls input { min-width: 240px; }
  .controls label { font-size: .85rem; color: #94a3b8; }
  .wrap { padding: 0 2rem 2rem; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: .85rem; }
  th { background: #1e293b; color: #94a3b8; text-align: left; padding: .6rem .8rem; border-bottom: 2px solid #334155; white-space: nowrap; cursor: pointer; user-select: none; position: sticky; top: 0; }
  th.num, td.num { text-align: right; }
  td { padding: .55rem .8rem; border-bottom: 1px solid #1e293b; }
  tbody tr.co:hover td { background: #1a2234; }
  tr.sec td { background: #172033; color: #93c5fd; font-weight: 700; cursor: pointer; border-top: 2px solid #334155; }
  tr.sec .meta { color: #64748b; font-weight: 400; font-size: .8rem; margin-left: .6rem; }
  .co-link { color: #60a5fa; font-weight: 600; cursor: pointer; text-decoration: none; }
  .co-link:hover { text-decoration: underline; }
  .pill { display: inline-block; padding: .15rem .55rem; border-radius: 9999px; font-size: .75rem; font-weight: 700; white-space: nowrap; }
  .score { display: inline-block; min-width: 2.6rem; text-align: center; padding: .15rem .4rem; border-radius: 5px; font-weight: 700; }
  .muted { color: #475569; }
  .rep a { margin-right: .5rem; font-size: .78rem; cursor: pointer; }
  .sectag { font-size: .72rem; color: #93c5fd; background: #1e3a5f; padding: .1rem .5rem; border-radius: 9999px; }
  /* report viewer */
  #viewer { position: fixed; inset: 0; background: rgba(0,0,0,.65); display: none; z-index: 10; }
  #viewer.open { display: flex; justify-content: center; }
  .panel { background: #0f172a; width: min(1100px, 96vw); margin: 2vh 0; border-radius: 10px; border: 1px solid #334155; display: flex; flex-direction: column; overflow: hidden; }
  .panel-head { padding: 1rem 1.25rem; border-bottom: 1px solid #334155; display: flex; gap: 1rem; align-items: center; flex-wrap: wrap; }
  .panel-head h2 { margin: 0; font-size: 1.2rem; flex: 1; }
  .panel-head button { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: .35rem .7rem; cursor: pointer; }
  .tabs { display: flex; gap: .25rem; padding: .5rem 1.25rem 0; border-bottom: 1px solid #334155; }
  .tab { padding: .5rem .9rem; cursor: pointer; color: #94a3b8; border-bottom: 2px solid transparent; font-size: .88rem; }
  .tab.active { color: #e2e8f0; border-color: #38bdf8; }
  .tab.missing { opacity: .4; cursor: default; }
  .body { padding: 1.25rem 1.75rem; overflow-y: auto; line-height: 1.55; font-size: .92rem; }
  .body table { width: auto; margin: .8rem 0; }
  .body th { position: static; cursor: default; }
  .body td, .body th { border: 1px solid #334155; padding: .35rem .6rem; }
  .body pre { white-space: pre-wrap; word-wrap: break-word; font-family: Consolas, monospace; font-size: .85rem; }
  .body code { background: #1e293b; padding: 0 .25rem; border-radius: 3px; }
  .body h1, .body h2, .body h3 { color: #f1f5f9; }
  footer { padding: 1rem 2rem; color: #475569; font-size: .78rem; border-top: 1px solid #1e293b; }
</style>
</head>
<body>
<header>
  <h1>Stock Reports Index</h1>
  <p>Individual pipeline output: financial score, concall credibility score, signal, and full reports. Generated <span id="gen"></span>.</p>
</header>
<div class="stats" id="stats"></div>
<div class="controls">
  <input id="q" placeholder="Search company or sector...">
  <select id="sig"><option value="">All signals</option></select>
  <label><input type="checkbox" id="group" checked> Group by sector</label>
  <button id="expand" style="display:none"></button>
</div>
<div class="wrap">
  <table>
    <thead><tr>
      <th data-k="name">Company</th>
      <th data-k="sector" class="flat-only">Sector</th>
      <th data-k="fin" class="num">Financial</th>
      <th data-k="con" class="num">Concall</th>
      <th data-k="combined" class="num">Combined</th>
      <th data-k="fwd" class="num">Fwd CAGR</th>
      <th data-k="tier">Tier</th>
      <th data-k="signal">Signal</th>
      <th data-k="date">Generated</th>
      <th>Reports</th>
    </tr></thead>
    <tbody id="tb"></tbody>
  </table>
</div>
<footer>Regenerate with <code>.venv\Scripts\python.exe ReportIndex\build_index.py</code>. Scores use the same extraction, tier and signal logic as the Full App.</footer>

<div id="viewer"><div class="panel">
  <div class="panel-head"><h2 id="v-title"></h2><span id="v-meta"></span><button id="v-close">Close (Esc)</button></div>
  <div class="tabs" id="v-tabs"></div>
  <div class="body" id="v-body"></div>
</div></div>

<script>
const DATA = __DATA__;
const ROWS = DATA.rows;
const REPORTS = [["fin","Financial Analysis"],["wtt","Walk the Talk"],["score","Concall Score"]];
let sortKey = "combined", sortDir = -1, collapsed = new Set();

const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const tierFor = v => v == null ? null : DATA.tiers.find(t => v >= t.min);
function scoreCell(v) {
  if (v == null) return '<span class="muted">—</span>';
  const t = tierFor(v);
  return `<span class="score" style="background:${t.bg};color:${t.fg}">${v}</span>`;
}
function sigPill(s) {
  const c = DATA.signalColors[s] || "#475569";
  return `<span class="pill" style="background:${c};color:#0f1117">${esc(s)}</span>`;
}
function cmp(a, b) {
  let x = a[sortKey], y = b[sortKey];
  if (x == null && y == null) return a.name.localeCompare(b.name);
  if (x == null) return 1; if (y == null) return -1;
  return (typeof x === "string" ? x.localeCompare(y) : x - y) * sortDir;
}
const avg = arr => { const v = arr.filter(x => x != null); return v.length ? (v.reduce((a,b)=>a+b,0)/v.length).toFixed(1) : "—"; };

function rowHtml(r, grouped) {
  const reps = REPORTS.filter(([k]) => r.reports[k]).map(([k,l]) =>
    `<a data-i="${ROWS.indexOf(r)}" data-k="${k}">${l.split(" ")[0]}</a>`).join("");
  return `<tr class="co">
    <td><a class="co-link" data-i="${ROWS.indexOf(r)}">${esc(r.name)}</a></td>
    ${grouped ? "" : `<td><span class="sectag">${esc(r.sector)}</span></td>`}
    <td class="num">${scoreCell(r.fin)}</td><td class="num">${scoreCell(r.con)}</td>
    <td class="num">${scoreCell(r.combined)}</td>
    <td class="num">${r.fwd == null ? '<span class="muted">—</span>' : r.fwd + "%"}</td>
    <td>${esc(r.tier)}</td><td>${sigPill(r.signal)}</td>
    <td class="muted">${r.date || "—"}</td><td class="rep">${reps}</td></tr>`;
}

function render() {
  const q = document.getElementById("q").value.toLowerCase();
  const sig = document.getElementById("sig").value;
  const grouped = document.getElementById("group").checked;
  document.querySelectorAll(".flat-only").forEach(e => e.style.display = grouped ? "none" : "");
  const rows = ROWS.filter(r => (!q || (r.name + " " + r.sector).toLowerCase().includes(q)) && (!sig || r.signal === sig)).sort(cmp);
  let out = "";
  if (grouped) {
    const by = {};
    rows.forEach(r => (by[r.sector] = by[r.sector] || []).push(r));
    const secs = Object.keys(by).sort((a, b) => (a === "Unclassified") - (b === "Unclassified") ||
      parseFloat(avg(by[b].map(r => r.combined ?? r.fin))) - parseFloat(avg(by[a].map(r => r.combined ?? r.fin))) || a.localeCompare(b));
    for (const s of secs) {
      const rs = by[s], open = !collapsed.has(s);
      out += `<tr class="sec" data-sec="${esc(s)}"><td colspan="9">${open ? "▾" : "▸"} ${esc(s)}
        <span class="meta">${rs.length} co · avg financial ${avg(rs.map(r=>r.fin))} · avg concall ${avg(rs.map(r=>r.con))}</span></td></tr>`;
      if (open) out += rs.map(r => rowHtml(r, true)).join("");
    }
  } else out = rows.map(r => rowHtml(r, false)).join("");
  document.getElementById("tb").innerHTML = out || '<tr><td colspan="10" class="muted">No matches</td></tr>';
}
function toggle(s) { collapsed.has(s) ? collapsed.delete(s) : collapsed.add(s); render(); }

function md(text) {
  if (window.marked) { try { return marked.parse(text); } catch (e) {} }
  return "<pre>" + esc(text) + "</pre>";  // offline fallback
}
function openReport(i, kind) {
  const r = ROWS[i];
  kind = kind || REPORTS.find(([k]) => r.reports[k])?.[0];
  document.getElementById("v-title").textContent = r.name;
  document.getElementById("v-meta").innerHTML = `<span class="sectag">${esc(r.sector)}</span> Fin ${scoreCell(r.fin)} Concall ${scoreCell(r.con)} ${sigPill(r.signal)}`;
  document.getElementById("v-tabs").innerHTML = REPORTS.map(([k, l]) =>
    `<div class="tab ${k === kind ? "active" : ""} ${r.reports[k] ? "" : "missing"}" ${r.reports[k] ? `data-i="${i}" data-k="${k}"` : ""}>${l}</div>`).join("");
  document.getElementById("v-body").innerHTML = r.reports[kind] ? md(r.reports[kind]) : '<p class="muted">Report not generated.</p>';
  document.getElementById("v-body").scrollTop = 0;
  document.getElementById("viewer").classList.add("open");
  setHash(slug(r.name) + "--" + kind);
}
function closeReport() { document.getElementById("viewer").classList.remove("open"); setHash(""); }
const slug = s => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
function setHash(h) { try { history.replaceState(null, "", h ? "#" + h : location.pathname + location.search); } catch (e) {} }
document.addEventListener("click", e => {
  const sec = e.target.closest("tr.sec");
  if (sec) return toggle(sec.dataset.sec);
  const a = e.target.closest("[data-i]");
  if (a) openReport(+a.dataset.i, a.dataset.k);
});

// init
document.getElementById("gen").textContent = DATA.generated;
const count = s => ROWS.filter(r => r.signal === s).length;
document.getElementById("stats").innerHTML = [
  [ROWS.length, "Companies"], [new Set(ROWS.map(r => r.sector)).size, "Sectors"],
  [count("Strong Buy"), "Strong Buy"], [count("Guidance-Led Buy"), "Guidance-Led Buy"],
  [count("Moderate Buy"), "Moderate Buy"], [count("Avoid"), "Avoid"],
].map(([n, l]) => `<div class="stat"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("");
[...new Set(ROWS.map(r => r.signal))].sort().forEach(s => document.getElementById("sig").insertAdjacentHTML("beforeend", `<option>${esc(s)}</option>`));
document.querySelectorAll("th[data-k]").forEach(th => th.onclick = () => {
  const k = th.dataset.k; sortDir = sortKey === k ? -sortDir : (["name","sector","tier","signal"].includes(k) ? 1 : -1); sortKey = k; render();
});
["q","sig","group"].forEach(id => document.getElementById(id).addEventListener("input", render));
document.getElementById("v-close").onclick = closeReport;
document.getElementById("viewer").onclick = e => { if (e.target.id === "viewer") closeReport(); };
document.addEventListener("keydown", e => { if (e.key === "Escape") closeReport(); });
render();
function fromHash() {  // deep link: #company-slug--fin
  const [n, k] = location.hash.slice(1).split("--");
  const i = n ? ROWS.findIndex(r => slug(r.name) === n) : -1;
  if (i >= 0) openReport(i, k); else document.getElementById("viewer").classList.remove("open");
}
window.addEventListener("hashchange", fromHash);
fromHash();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    build()
