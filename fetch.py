import argparse
import time
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import requests
import pandas as pd
from bs4 import BeautifulSoup

BASE_URL = "https://www.screener.in"
OUT_DIR = Path(r"D:\stocks\Apps_link\CombinedExcel")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    )
}

session = requests.Session()
session.headers.update(HEADERS)


def fetch_soup(url: str, retries: int = 4) -> BeautifulSoup | None:
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=20)
        except requests.RequestException as e:
            wait = 5 * (attempt + 1)
            print(f"Connection error on {url}: {e}. Sleeping {wait}s...")
            time.sleep(wait)
            continue
        if resp.status_code == 200:
            return BeautifulSoup(resp.text, "html.parser")
        if resp.status_code == 429:
            wait = 5 * (attempt + 1)
            print(f"Rate limited (429) on {url}. Sleeping {wait}s...")
            time.sleep(wait)
        else:
            print(f"HTTP {resp.status_code} for {url}")
            time.sleep(2)
    return None


def parse_num(text: str) -> float | None:
    if not text:
        return None
    cleaned = re.sub(r"[,%\s₹]", "", text.strip())
    try:
        return float(cleaned)
    except ValueError:
        return None


def pct_change(curr: float | None, prev: float | None) -> float | None:
    if curr is None or prev is None or prev == 0:
        return None
    return round(((curr - prev) / abs(prev)) * 100, 2)


def make_page_url(industry_url: str):
    """Turn a Screener industry URL into a function page -> URL.
    Keeps any other query params (e.g. sort/order) and replaces only `page`."""
    parts = urlsplit(industry_url.strip())
    if "screener.in" not in parts.netloc or not parts.path.startswith("/market/"):
        raise SystemExit(f"Not a Screener industry URL (expected https://www.screener.in/market/...): {industry_url}")
    params = [(k, v) for k, v in parse_qsl(parts.query) if k != "page"]

    def page_url(page: int) -> str:
        query = urlencode(params + [("page", str(page))])
        return urlunsplit((parts.scheme or "https", parts.netloc, parts.path, query, ""))

    return page_url


def get_industry_name(page_url) -> str:
    """Industry name from the list page <title>.
    Same logic as Website.get_title() in Full App/backend/services/scraper_service.py
    (used by the sector pipeline to name sector folders)."""
    soup = fetch_soup(page_url(1))
    if not soup or not soup.title:
        return "Unknown"
    title = soup.title.get_text()
    match = re.search(r"\n\s*(.*?)\n\s*- Screener", title)
    if match:
        return match.group(1).strip()
    return title.split("- Screener")[0].strip() or "Unknown"


def safe_filename(name: str) -> str:
    """Strip characters Windows does not allow in file names."""
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .") or "Unknown"


def scrape_market_pages(page_url, max_pages: int = 20) -> pd.DataFrame:
    rows = []
    headers = []
    seen_urls = set()

    for page in range(1, max_pages + 1):
        soup = fetch_soup(page_url(page))
        if not soup:
            continue
        table = soup.find("table", class_="data-table")
        if not table:
            break

        if not headers:
            headers = [th.get_text(" ", strip=True) for th in table.find_all("th")]

        new_on_page = 0
        for tr in table.find_all("tr", attrs={"data-row-company-id": True}):
            tds = tr.find_all("td")
            link_tag = tr.find("a", href=re.compile(r"^/company/"))
            if not link_tag:
                continue

            company_url = BASE_URL + link_tag["href"]
            if company_url in seen_urls:
                continue
            seen_urls.add(company_url)
            new_on_page += 1

            row_vals = [td.get_text(" ", strip=True) for td in tds]
            record = dict(zip(headers, row_vals))
            record["company_url"] = company_url
            rows.append(record)

        # Past the last page Screener keeps serving the last page again,
        # so a page with no new companies means we are done.
        if new_on_page == 0:
            print(f"Page {page}: no new companies - last page reached")
            break

        print(f"Page {page}/{max_pages}: collected {len(rows)} companies so far")
        time.sleep(1.2)

    df = pd.DataFrame(rows).drop_duplicates(subset=["company_url"]).reset_index(drop=True)
    return df


def extract_table_row(section, row_prefix: str) -> list[float | None]:
    if not section:
        return []
    table = section.find("table", class_="data-table")
    if not table:
        return []
    for tr in table.find_all("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue
        label = tds[0].get_text(" ", strip=True).replace("+", "").strip().lower()
        if label.startswith(row_prefix.lower()):
            return [parse_num(td.get_text(" ", strip=True)) for td in tds[1:]]
    return []


def scrape_company_details(url: str) -> dict:
    soup = fetch_soup(url)
    if not soup:
        return {}

    data = {}

    # 1. Top ratios (ROE, ROCE, P/E, Market Cap, etc.)
    for li in soup.select("#top-ratios li"):
        name_el = li.select_one("span.name")
        nums = [parse_num(s.get_text(strip=True)) for s in li.select("span.number")]
        if name_el and nums:
            key = name_el.get_text(" ", strip=True)
            data[f"ratio_{key}"] = nums[0]

    # 2. Quarterly Results -> Latest QoQ & YoY
    q_sec = soup.find("section", id="quarters")
    if q_sec:
        q_table = q_sec.find("table", class_="data-table")
        if q_table:
            q_headers = [th.get_text(" ", strip=True) for th in q_table.find_all("th")[1:]]
            if q_headers:
                data["latest_qtr"] = q_headers[-1]

        sales = extract_table_row(q_sec, "Sales")
        opm = extract_table_row(q_sec, "OPM")
        pat = extract_table_row(q_sec, "Net Profit")

        if len(sales) >= 2:
            data["q_sales_curr"] = sales[-1]
            data["q_sales_prev"] = sales[-2]
            data["sales_qoq_pct"] = pct_change(sales[-1], sales[-2])
        if len(sales) >= 5:
            data["sales_yoy_pct"] = pct_change(sales[-1], sales[-5])

        if len(pat) >= 2:
            data["q_pat_curr"] = pat[-1]
            data["q_pat_prev"] = pat[-2]
            data["pat_qoq_pct"] = pct_change(pat[-1], pat[-2])
        if len(pat) >= 5:
            data["pat_yoy_pct"] = pct_change(pat[-1], pat[-5])

        if len(opm) >= 2:
            data["opm_curr_pct"] = opm[-1]
            data["opm_prev_pct"] = opm[-2]
            if opm[-1] is not None and opm[-2] is not None:
                data["opm_qoq_bps"] = round((opm[-1] - opm[-2]) * 100, 0)
        if len(opm) >= 5 and opm[-1] is not None and opm[-5] is not None:
            data["opm_yoy_bps"] = round((opm[-1] - opm[-5]) * 100, 0)

    # 3. Balance Sheet -> Debt / Equity
    bs_sec = soup.find("section", id="balance-sheet")
    if bs_sec:
        eq = extract_table_row(bs_sec, "Equity Capital")
        res = extract_table_row(bs_sec, "Reserves")
        debt = extract_table_row(bs_sec, "Borrowings")
        if eq and res and debt and eq[-1] is not None and res[-1] is not None and debt[-1] is not None:
            net_worth = eq[-1] + res[-1]
            data["debt_to_equity"] = round(debt[-1] / net_worth, 2) if net_worth > 0 else None

    # 4. Compounded Growth (3Y / 5Y Sales & Profit CAGR)
    pl_sec = soup.find("section", id="profit-loss")
    if pl_sec:
        for rt in pl_sec.find_all("table", class_="ranges-table"):
            title_th = rt.find("th")
            if not title_th:
                continue
            title = title_th.get_text(" ", strip=True)
            for tr in rt.find_all("tr")[1:]:
                tds = tr.find_all("td")
                if len(tds) == 2:
                    period = tds[0].get_text(" ", strip=True).replace(":", "")
                    val = parse_num(tds[1].get_text(" ", strip=True))
                    if period in ("3 Years", "5 Years", "TTM"):
                        data[f"{title}_{period}"] = val

    return data


def main():
    parser = argparse.ArgumentParser(description="Scrape fundamentals for every company in a Screener.in industry.")
    parser.add_argument("url", help="Screener industry URL, e.g. https://www.screener.in/market/IN05/IN0501/IN050101/IN050101003/")
    parser.add_argument("--max-pages", type=int, default=20, help="Upper limit on list pages (default 20)")
    args = parser.parse_args()

    page_url = make_page_url(args.url)
    industry = get_industry_name(page_url)
    print(f"Industry: {industry}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / f"{safe_filename(industry)}.xlsx"
    print(f"Output file: {out_file}")

    if out_file.exists():
        df = pd.read_excel(out_file)
        print(f"Resuming from existing {out_file} ({len(df)} rows)")
    else:
        df = scrape_market_pages(page_url, max_pages=args.max_pages)
        df.insert(0, "Industry", industry)
        df["details_fetched"] = False
        df.to_excel(out_file, index=False)
        print(f"Saved base list to {out_file}")

    for idx, row in df.iterrows():
        if str(row.get("details_fetched")).strip().lower() == "true":
            continue

        details = scrape_company_details(row["company_url"])
        for k, v in details.items():
            df.at[idx, k] = v
        df.at[idx, "details_fetched"] = True

        if (idx + 1) % 15 == 0 or (idx + 1) == len(df):
            df.to_excel(out_file, index=False)
            print(f"Checkpointed {idx + 1}/{len(df)} companies...")

        time.sleep(3)

    df.to_excel(out_file, index=False)
    print(f"Done! Full dataset saved to {out_file}")


if __name__ == "__main__":
    main()