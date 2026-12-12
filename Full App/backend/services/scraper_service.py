"""
Web scraping utilities — exact port from both Streamlit apps.
"""

import re
import time
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"
}


class Website:
    """Utility class to represent a scraped webpage."""

    def __init__(self, url):
        self.url = url
        response = requests.get(self.url, headers=HEADERS)
        self.body = response.content
        soup = BeautifulSoup(self.body, "html.parser")
        self.title = soup.title.string if soup.title else "No title found"
        if soup.body:
            for irrelevant in soup.body(["script", "style", "img", "input"]):
                irrelevant.decompose()
            self.text = soup.body.get_text(separator="\n", strip=True)
        else:
            self.text = ""
        links = [link.get("href") for link in soup.find_all("a")]
        self.links = [link for link in links if link]

    def get_title(self):
        match = re.search(r"\n\s*(.*?)\n\s*- Screener", self.title)
        if match:
            return clean_sector_title(match.group(1))
        return clean_sector_title(self.title)

    def get_pages(self):
        raw_text = self.text
        clean_text = raw_text.encode("utf-8").decode("unicode_escape")
        lines = clean_text.splitlines()
        pattern = r"(\d+)\s+results found: Showing page \d+ of (\d+)"
        for line in lines:
            match = re.search(pattern, line)
            if match:
                return int(match.group(2))
        return 1

    def get_company_name(self):
        return self.title.split(" share price")[0]

    def get_financial_text(self):
        """
        Returns a structured representation of a Screener.in company page.
        Financial tables are formatted as 'Metric | Year1 | Year2 | ...' rows
        so the LLM can correctly associate numbers with time periods.
        Non-table sections (overview, pros/cons, key highlights) are included as-is.
        """
        soup = BeautifulSoup(self.body, "html.parser")

        # ── Overview text (no tables, no scripts) ───────────────────────
        overview_parts = []
        if soup.body:
            body_copy = BeautifulSoup(str(soup.body), "html.parser")
            for tag in body_copy.body(["script", "style", "img", "input", "table"]):
                tag.decompose()
            overview_text = body_copy.body.get_text(separator="\n", strip=True)
            if overview_text.strip():
                overview_parts.append(overview_text)

        # ── All tables, labelled from nearest heading/section ───────────
        table_parts = []
        for table in soup.find_all("table"):
            label = self._table_label(table)

            headers: list[str] = []
            thead = table.find("thead")
            if thead:
                header_row = thead.find("tr")
                if header_row:
                    headers = [
                        th.get_text(strip=True)
                        for th in header_row.find_all(["th", "td"])
                    ]

            rows: list[list[str]] = []
            tbody = table.find("tbody")
            if tbody:
                for tr in tbody.find_all("tr"):
                    cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
                    if any(c.strip() for c in cells):
                        rows.append(cells)

            if not rows:
                continue

            lines = [f"\n{'='*60}", f"  {label}", f"{'='*60}"]
            if headers:
                lines.append(" | ".join(headers))
                lines.append("-" * 80)
            for row in rows:
                lines.append(" | ".join(row))

            table_parts.append("\n".join(lines))

        all_parts = overview_parts + table_parts
        result = "\n\n".join(p for p in all_parts if p.strip())
        return result if result.strip() else self.text

    @staticmethod
    def _table_label(table) -> str:
        """Walk up the DOM to find the nearest heading or section ID for a table."""
        node = table.parent
        while node and node.name not in ("body", "html", "[document]"):
            heading = node.find(["h2", "h3", "h1", "h4"], recursive=False)
            if heading:
                return heading.get_text(strip=True)
            if node.get("id"):
                return node["id"].replace("-", " ").title()
            node = node.parent
        return "Table"


def get_sector_details(url, pages, callback=None):
    """Get all company links from sector pages."""
    company_links = []
    for i in range(1, pages + 1):
        page_link = url + "?page=" + str(i)
        site = Website(page_link)
        time.sleep(1)
        msg = f"Getting links from page {i} of {pages}"
        if callback:
            callback(msg)
        for link in site.links:
            if link.startswith("/company/"):
                company_links.append("https://www.screener.in" + link)
    return company_links


def get_company_names(company_links, total_companies, callback=None):
    """Get company names from their screener links."""
    company_names = []
    for i in range(len(company_links)):
        site = Website(company_links[i])
        time.sleep(1)
        company_names.append(site.title)
        msg = f"Getting company name {i + 1} of {total_companies}"
        if callback:
            callback(msg)
    company = [title.split(" share price")[0] for title in company_names]
    return company


def get_subsector_details(site_or_url):
    """Extract market/sector links from a website or URL."""
    if isinstance(site_or_url, str):
        site = Website(site_or_url)
    else:
        site = site_or_url
    screener_links = []
    for link in site.links:
        if link.startswith("/market/"):
            screener_links.append("https://www.screener.in" + link)
    return screener_links


# Since ~2026-12-07 screener.in market-page titles read
# "Top X Companies in India - List by Market Cap & PE"; Sector/ folders have
# always been "X Companies". Strip that wrapper so pipelines keep writing to
# (and caching from) the same folder, and replace path-unsafe characters
# ("2/3 Wheelers", "E-Retail/ E-Commerce") so a "/" never creates nested folders.
_SECTOR_TITLE_SUFFIX = re.compile(r"\s+in India\s*-\s*List by Market Cap.*$", re.IGNORECASE)


def clean_sector_title(title):
    """Normalize a screener.in market/sector page title to its Sector/ folder name."""
    t = (title or "").strip().split("\n")[0].strip()
    if _SECTOR_TITLE_SUFFIX.search(t):
        t = _SECTOR_TITLE_SUFFIX.sub("", t)
        if t.startswith("Top "):
            t = t[4:]
    t = re.sub(r'[<>:"/\\|?*;]', "_", t).strip()
    return t or "Unknown"


def get_sector_names(market_links):
    """Get sector and sub-sector names from market links."""
    names = []
    for link in market_links[-2:]:
        site = Website(link)
        time.sleep(1)
        title_text = clean_sector_title(site.title)
        names.append(title_text)
    if len(names) >= 2:
        return names[0], names[1]
    elif len(names) == 1:
        return names[0], names[0]
    return "Unknown", "Unknown"
