"""
One company -> one JSON answer from Gemini 3.1 Pro (thinking level: medium).

Default task: the 3-scenario (Bear / Neutral / Bull) valuation in
prompts/individual/user_prompt_valuation_scenarios.md. That template's
{company}, {financial_text} and {concall_score_text} are filled from two existing
reports for the selected company ({ticker} comes from the NSE/BSE codes in its
Step-1 Sector/*/{Company}.txt; {analysis_date} is the financial report's file date):
    Individual_Stocks/{Company}.txt                (financial analysis)
    Individual_Stocks/{Company}_concall_score.txt  (concall credibility score)
The model's JSON comes back as a Python object, with token usage and cost.

Call shape (google-genai, generate_content):
  - The rendered template is the user content; system_instruction carries only
    the shared NON_INTERACTIVE guard. No tools: the model uses only the two files
    (price/market cap are as of the report's analysis date).
  - VALUATION_SCHEMA is sent as response_json_schema, so the reply always has the
    same keys. It is used only with the valuation template (see SCHEMAS).
  - thinking_config.thinking_level = MEDIUM. gemini-3.1-pro-preview defaults to
    HIGH; thinking tokens are billed as output, so MEDIUM is the cost lever.
  - response_mime_type = application/json, so the reply is bare JSON (no fences).
  - max_output_tokens is generous because thinking tokens share that budget; a
    low cap can cut the JSON off mid-object.

Model ID comes from models.json (alias below), never hard-coded here.

CLI (run from "Full App/"):
    ..\\.venv\\Scripts\\python.exe -m backend.services.company_json_service "Waaree Energies Ltd"
    ... --out C:\\path\\result.json   (--prompt <template> to use another prompts/individual file)
    ... --dry-run      # assemble the request and print sizes; no API call
    ... --save         # also store it in Valuations/{Company}.json (what the Full App shows)

Stored results: Valuations/{Company}.json at the repo root (machine-generated), {company, runs: [...]}
with every run kept (oldest first), appended by save_valuation() and served by routers/valuation.py to the report viewer's Valuation tab.
"""

import argparse
import datetime
import json
import os
import re
import sys
import threading

from google.genai import types

from backend.config import INDIVIDUAL_DIR, MODEL_IDS, VALUATIONS_DIR
from backend.routers.individual import resolve_company_urls, step1_ticker_codes
from backend.services.llm_service import get_gemini_client
from backend.services.prompts import NON_INTERACTIVE, _PLACEHOLDER_RE, load_prompt

MODEL_ALIAS = "gemini-3.1-pro"                       # key in models.json -> "gemini-3.1-pro-preview"
DEFAULT_PROMPT = "user_prompt_valuation_scenarios"    # prompts/individual/<name>.md
# getattr: an older google-genai (no ThinkingLevel) must still import this module, so the Full App
# boots and stored valuations stay viewable; build_request() then refuses with a clear message.
THINKING_LEVEL = getattr(getattr(types, "ThinkingLevel", None), "MEDIUM", None)
MAX_OUTPUT_TOKENS = 32768

# USD per 1M tokens for gemini-3.1-pro-preview, prompts <= 200k tokens (Gemini pricing
# page, Dec 2026). Output includes thinking tokens. Used only for the cost printout.
PRICE_IN, PRICE_OUT = 2.00, 12.00

# Output shape for user_prompt_valuation_scenarios (sent as response_json_schema).
# Key names are referenced in that template's OUTPUT FORMAT block: change both together.
_NUM, _STR = {"type": "number"}, {"type": "string"}
_STRS = {"type": "array", "items": _STR}
_SCENARIO = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "enum": ["Bear", "Neutral", "Bull"]},
        "revenue_growth_pct": _NUM, "pat_margin_pct": _NUM,
        "next_year_pat_cr": _NUM, "pat_change_pct": _NUM, "exit_pe": _NUM,
        "implied_market_cap_cr": _NUM, "implied_share_price": _NUM, "upside_pct": _NUM,
        "reasons": {"type": "object", "properties": {
            "revenue_growth": _STR, "pat_margin": _STR, "exit_pe": _STR},
            "required": ["revenue_growth", "pat_margin", "exit_pe"]},
        "triggers": _STRS,
        "calc": _STR,
    },
    "required": ["name", "revenue_growth_pct", "pat_margin_pct", "next_year_pat_cr", "pat_change_pct",
                 "exit_pe", "implied_market_cap_cr", "implied_share_price", "upside_pct",
                 "reasons", "triggers", "calc"],
}
VALUATION_SCHEMA = {
    "type": "object",
    "properties": {
        "company": _STR,
        "ticker": _STR,
        "price_basis": {"type": "object", "properties": {
            "share_price": _NUM, "market_cap_cr": _NUM, "diluted_shares_cr": _NUM,
            "as_of": _STR, "calc": _STR},
            "required": ["share_price", "market_cap_cr", "diluted_shares_cr", "as_of", "calc"]},
        "baseline": {"type": "object", "properties": {
            "current_year_revenue_cr": _NUM, "current_year_pat_margin_pct": _NUM,
            "current_year_pat_cr": _NUM, "ttm_pat_cr": _NUM,
            "pe_ttm": _NUM, "pe_current_year": _NUM,
            "recent_quarters_vs_guidance": _STR,
            "one_off_adjustments": _STRS,
            "calc": _STR},
            "required": ["current_year_revenue_cr", "current_year_pat_margin_pct", "current_year_pat_cr",
                         "ttm_pat_cr", "pe_ttm", "pe_current_year", "recent_quarters_vs_guidance",
                         "one_off_adjustments", "calc"]},
        "scenarios": {"type": "array", "items": _SCENARIO, "minItems": 3, "maxItems": 3},
        "break_even": {"type": "object", "properties": {
            "pat_needed_at_neutral_pe_cr": _NUM, "growth_needed_at_neutral_pe_pct": _NUM,
            "pat_needed_at_bear_pe_cr": _NUM, "growth_needed_at_bear_pe_pct": _NUM,
            "calc": _STR},
            "required": ["pat_needed_at_neutral_pe_cr", "growth_needed_at_neutral_pe_pct",
                         "pat_needed_at_bear_pe_cr", "growth_needed_at_bear_pe_pct", "calc"]},
        "asymmetry": {"type": "object", "properties": {
            "reward_to_risk": _NUM, "scenarios_losing_money": {"type": "integer"},
            "probability_weights": {"type": "object", "properties": {
                "bear": _NUM, "neutral": _NUM, "bull": _NUM},
                "required": ["bear", "neutral", "bull"]},
            "probability_weighted_price": _NUM,
            "weights_reason": _STR,
            "calc": _STR},
            "required": ["reward_to_risk", "scenarios_losing_money", "probability_weights",
                         "probability_weighted_price", "weights_reason", "calc"]},
        "monitoring_checklist": {"type": "array", "minItems": 3, "maxItems": 5, "items": {
            "type": "object", "properties": {"metric": _STR, "what_to_watch": _STR},
            "required": ["metric", "what_to_watch"]}},
        "sources": {"type": "array", "items": {"type": "object", "properties": {
            "figure": _STR, "source": _STR, "date": _STR},
            "required": ["figure", "source", "date"]}},
        "disclaimer": _STR,
    },
    "required": ["company", "ticker", "price_basis", "baseline", "scenarios", "break_even",
                 "asymmetry", "monitoring_checklist", "sources", "disclaimer"],
}
SCHEMAS = {"user_prompt_valuation_scenarios": VALUATION_SCHEMA}  # other templates: free-form JSON


def _model_id() -> str:
    try:
        return MODEL_IDS[MODEL_ALIAS]
    except KeyError:
        raise SystemExit(
            f'models.json has no "{MODEL_ALIAS}" key. Add  "{MODEL_ALIAS}": "gemini-3.1-pro-preview"  '
            'under "models" (and to "model_options" if it should appear in the UIs).'
        )


def _read(path: str) -> str:
    # Report files can hold historical cp1252 mojibake; never fail on a byte.
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def company_files(company: str) -> tuple[str, str]:
    """(financial text, concall score text) for a company in Individual_Stocks/."""
    fin = os.path.join(INDIVIDUAL_DIR, f"{company}.txt")
    cc = os.path.join(INDIVIDUAL_DIR, f"{company}_concall_score.txt")
    missing = [p for p in (fin, cc) if not os.path.exists(p)]
    if missing:
        raise FileNotFoundError("Missing report file(s): " + ", ".join(missing))
    return _read(fin), _read(cc)


def analysis_date(company: str) -> str:
    """'01-Dec-2026': date the financial report was written (file mtime), the same
    analysis-date source score_history_service uses. The reports state no date of their own,
    so the prompt copies this into price_basis.as_of instead of guessing from the text."""
    path = os.path.join(INDIVIDUAL_DIR, f"{company}.txt")
    return datetime.date.fromtimestamp(os.path.getmtime(path)).strftime("%d-%b-%Y")


def ticker_label(company: str) -> str:
    """'NSE: CORONA, BSE: 544644' from the Step-1 text; else the code in the company's known
    Screener URL (stock sets / sector CSVs / holdings.json) ('Screener code: WAAREEENER' — the NSE symbol, or BSE code if unlisted on NSE);
    else a fixed fallback the prompt tells the model to copy as-is."""
    codes = step1_ticker_codes(company)
    if codes:
        return ", ".join(f"{ex}: {codes[ex]}" for ex in ("NSE", "BSE") if ex in codes)
    url = (resolve_company_urls([company]).get(company) or {}).get("url") or ""
    if not url:  # holdings.json keeps the URL a holding was added with
        from backend.routers.holdings import _load as load_holdings
        url = next((h.get("url") or "" for h in load_holdings() if h.get("company_name") == company), "")
    m = re.search(r"/company/([^/]+)/", url)
    return f"Screener code: {m.group(1)}" if m else "ticker not available"


def build_request(company: str, prompt_name: str = DEFAULT_PROMPT):
    """(system_instruction, contents, config) — split out so --dry-run can show it."""
    if THINKING_LEVEL is None:
        import google.genai
        raise RuntimeError(f"google-genai {google.genai.__version__} is too old for thinking_level (Gemini 3). "
                           "Start the Full App with the project venv (.venv\\Scripts\\python.exe), which has a newer version.")
    fin, cc = company_files(company)
    template = load_prompt("individual", prompt_name)
    needed = {"company", "ticker", "financial_text", "concall_score_text"}
    if prompt_name == DEFAULT_PROMPT:
        needed.add("analysis_date")  # anchors price_basis.as_of and the fiscal-year logic
    found = set(_PLACEHOLDER_RE.findall(template))
    if not needed <= found:
        raise ValueError(f"prompts/individual/{prompt_name}.md is missing placeholder(s): "
                         + ", ".join("{" + p + "}" for p in sorted(needed - found)))
    # analysis_date is filled when a template uses it, but not required (other templates).
    values = {"company": company, "ticker": ticker_label(company),
              "analysis_date": analysis_date(company),
              "financial_text": fin, "concall_score_text": cc}
    # One pass, same as prompts._render: inserted report text is never re-scanned for {...}.
    contents = _PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1), m.group(0)), template)
    system_instruction = NON_INTERACTIVE.strip()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        thinking_config=types.ThinkingConfig(thinking_level=THINKING_LEVEL),
        response_mime_type="application/json",
        response_json_schema=SCHEMAS.get(prompt_name),  # None -> free-form JSON
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    return system_instruction, contents, config


def analyze_company_json(company: str, prompt_name: str = DEFAULT_PROMPT) -> dict:
    """Run one call. Returns {"company", "model", "result", "usage"}; raises on failure."""
    client = get_gemini_client()  # shared client: GOOGLE_API_KEY + retries on 429/5xx
    if client is None:
        raise RuntimeError("GOOGLE_API_KEY is not set.")
    model = _model_id()
    _, contents, config = build_request(company, prompt_name)

    response = client.models.generate_content(model=model, contents=contents, config=config)

    finish = response.candidates[0].finish_reason if response.candidates else None
    if not response.text:
        raise RuntimeError(f"Empty response (finish_reason={finish}).")
    try:
        result = json.loads(response.text)
    except json.JSONDecodeError as e:
        hint = " Output hit max_output_tokens; raise it." if str(finish).endswith("MAX_TOKENS") else ""
        raise RuntimeError(f"Model returned invalid JSON: {e}.{hint}") from e

    u = response.usage_metadata
    inp = u.prompt_token_count or 0
    out = u.candidates_token_count or 0
    thoughts = u.thoughts_token_count or 0
    cached = u.cached_content_token_count or 0
    # Cached input bills at the context-caching rate (0.1x here); the rest at PRICE_IN.
    cost = ((inp - cached) * PRICE_IN + cached * PRICE_IN * 0.1 + (out + thoughts) * PRICE_OUT) / 1e6
    return {
        "company": company,
        "model": model,
        "analysis_date": analysis_date(company),
        "result": result,
        "usage": {"input": inp, "cached_input": cached, "output": out,
                  "thinking": thoughts, "est_cost_usd": round(cost, 5)},
    }


def valuation_path(company: str) -> str:
    """Valuations/{company}.json. Rejects names that could leave the folder."""
    if not company or company != os.path.basename(company) or company in (".", ".."):
        raise ValueError(f"Invalid company name: {company!r}")
    return os.path.join(VALUATIONS_DIR, f"{company}.json")


_save_lock = threading.Lock()


def load_valuation_runs(company: str) -> list[dict]:
    """Every stored run for the company, oldest first. File shape:
    {"company": ..., "runs": [record, ...]}; a bare single record (the first format) reads as one run."""
    path = valuation_path(company)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if "runs" in data:
        return data["runs"]
    return [data] if "result" in data else []


def save_valuation(res: dict, prompt_name: str = DEFAULT_PROMPT, source: str = "app") -> dict:
    """APPEND an analyze_company_json() result to Valuations/{company}.json (atomic rewrite; earlier
    runs are never changed or dropped) and return the new record:
    {company, model, prompt, generated_at, analysis_date, source, usage, result}."""
    company = res["company"]
    record = {
        "company": company,
        "model": res.get("model"),
        "prompt": prompt_name,
        "generated_at": res.get("generated_at") or datetime.datetime.now().isoformat(timespec="seconds"),
        "analysis_date": res.get("analysis_date") or (res.get("result") or {}).get("price_basis", {}).get("as_of"),
        "source": source,
        "usage": res.get("usage"),
        "result": res["result"],
    }
    path = valuation_path(company)
    with _save_lock:
        runs = load_valuation_runs(company) + [record]
        runs.sort(key=lambda r: r.get("generated_at") or "")  # imports may be older than stored runs
        os.makedirs(VALUATIONS_DIR, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"company": company, "runs": runs}, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    return record


def load_valuation(company: str) -> dict | None:
    """The latest run, or None."""
    runs = load_valuation_runs(company)
    return runs[-1] if runs else None


def main():
    ap = argparse.ArgumentParser(description="One company -> JSON via Gemini 3.1 Pro (thinking: medium).")
    ap.add_argument("company", help="Exact Individual_Stocks file stem, e.g. 'Waaree Energies Ltd'")
    ap.add_argument("--prompt", default=DEFAULT_PROMPT, help="prompts/individual/<name>.md, without .md")
    ap.add_argument("--out", help="Write the JSON result here (keep it OUTSIDE Individual_Stocks/)")
    ap.add_argument("--dry-run", action="store_true", help="Assemble the request only; no API call")
    ap.add_argument("--save", action="store_true", help="Also store the result in Valuations/{Company}.json")
    args = ap.parse_args()

    if args.out and os.path.abspath(args.out).startswith(os.path.abspath(INDIVIDUAL_DIR)):
        sys.exit("Refusing to write into Individual_Stocks/ (file names there drive the dashboards).")

    if args.dry_run:
        system_instruction, contents, config = build_request(args.company, args.prompt)
        print(f"model           : {_model_id()}")
        print(f"thinking_level  : {config.thinking_config.thinking_level}")
        print(f"json schema     : {'enforced' if config.response_json_schema else 'none (free-form JSON)'}")
        print(f"system prompt   : {len(system_instruction):,} chars")
        print(f"user prompt     : {len(contents):,} chars (~{len(contents) // 4:,} tokens)")
        return

    res = analyze_company_json(args.company, args.prompt)
    if args.save:
        if args.prompt != DEFAULT_PROMPT:
            sys.exit("--save stores only the valuation template's output.")
        save_valuation(res, args.prompt, source="cli")
        print(f"Saved {valuation_path(args.company)}", file=sys.stderr)
    text = json.dumps(res["result"], indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"Wrote {args.out}")
    else:
        print(text)
    print(json.dumps(res["usage"]), file=sys.stderr)


if __name__ == "__main__":
    main()
