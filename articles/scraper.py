from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, List, Tuple
import logging
import json
import re
from datetime import datetime
import zoneinfo

import httpx
from bs4 import BeautifulSoup
from readability import Document
import tldextract

from datetime import timedelta, timezone as dt_timezone
from .utils import ensure_datetime, WARSZAWA, parse_any_date, pl_text_date_to_datetime

log = logging.getLogger(__name__)

# ───────────────────────────────────────────────────────────────────────────────

def _rendered_time_via_playwright(url: str) -> Optional[str]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            # Spróbuj najsensowniejszych selektorów
            sel_list = [
                "time[datetime]",
                "article time[datetime]",
                "header time[datetime]",
                "main time[datetime]",
                "time",
                "article time",
                "header time",
                "main time",
            ]
            for sel in sel_list:
                el = page.query_selector(sel)
                if not el:
                    continue
                val = (el.get_attribute("datetime") or el.text_content() or "").strip()
                if val:
                    browser.close()
                    return val
            browser.close()
    except Exception:
        return None
    return None

def _rendered_html_via_playwright(url: str) -> Optional[tuple[str, str]]:
    """
    Renderuje stronę JS i zwraca krotkę: (rendered_html, page_title).
    Zwraca None, jeśli Playwright niedostępny albo błąd.
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="networkidle", timeout=25000)
            # mała pauza na lazy-loaded treści:
            page.wait_for_timeout(300)
            rendered_html = page.content()
            page_title = page.title() or ""
            browser.close()
            return rendered_html, page_title
    except Exception:
        return None


@dataclass
class ArticleData:
    title: str
    content_html: str
    content_text: str
    source_url: str
    source_domain: str
    published_at: Optional[object]  # datetime | None


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/127.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
}

# ── helpers: domena, czyszczenie HTML ─────────────────────────────────────────
def _best_content_container_html(html: str) -> Optional[tuple[str, str]]:
    """
    Szuka sensownego kontenera artykułu, zwraca (content_html, extracted_title).
    """
    soup = BeautifulSoup(html, "lxml")

    # 1) priorytet: <article>, role=main, główne kontenery blogowe
    selectors = [
        "article",
        "main[role='main']",
        "main",
        "[role='main']",
        ".post-content", ".post", ".entry-content", ".content", ".article", ".single-post",
        "#content", "#article", "#main",
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            # spróbuj z nagłówka w środku
            title = ""
            h = el.find(["h1", "h2"])
            if h:
                title = h.get_text(" ", strip=True)
            return (str(el), title or "")

    # 2) fallback: największy blok tekstu w <body>
    body = soup.body or soup
    best = None
    best_len = 0
    for el in body.find_all(True, recursive=True):
        # pomiń skrypty/style
        if el.name in ("script", "style", "noscript"):
            continue
        txt = el.get_text(" ", strip=True)
        if len(txt) > best_len:
            best = el
            best_len = len(txt)

    if best and best_len > 200:
        title = ""
        h = best.find(["h1", "h2"])
        if h:
            title = h.get_text(" ", strip=True)
        return (str(best), title or "")

    return None


def _domain_from_url(url: str) -> str:
    ext = tldextract.extract(url)
    return ".".join(part for part in [ext.domain, ext.suffix] if part).lower()

def _plain_text_from_html(html: str) -> str:
    s = BeautifulSoup(html, "lxml")
    for t in s(["script", "style", "noscript"]):
        t.decompose()
    lines = [ln.strip() for ln in s.get_text("\n").splitlines()]
    return "\n".join([l for l in lines if l])

# ── helpers: strefa czasu ─────────────────────────────────────────────────────
def _guess_page_timezone(soup: BeautifulSoup) -> zoneinfo.ZoneInfo:
    meta = soup.select_one('meta[property="og:locale"]')
    if meta and meta.get("content"):
        val = meta["content"].lower()
        mapping = {
            "pl_pl": "Europe/Warsaw",
            "en_gb": "Europe/London",
            "en_us": "America/New_York",
            "de_de": "Europe/Berlin",
        }
        if val in mapping:
            return zoneinfo.ZoneInfo(mapping[val])
    meta_tz = soup.select_one('meta[name="timezone"], meta[property="timezone"]')
    if meta_tz and meta_tz.get("content"):
        try:
            return zoneinfo.ZoneInfo(meta_tz["content"])
        except Exception:
            pass
    return WARSZAWA

# ── helpers: normalizacja i parsowanie „twarde” ───────────────────────────────
def _normalize_text(s: str) -> str:
    # zamień nietypowe spacje/kropki na zwykłe
    replacements = {
        "\u00A0": " ",  # NBSP
        "\u202F": " ",  # NNBSP
        "\u2009": " ",  # thin space
        "\u2007": " ",  # figure space
        "\u2024": ".",  # one dot leader
        "\u2219": ".",  # bullet operator
        "\u00B7": ".",  # middle dot
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    # sklej wielokrotne spacje
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def _normalize_ws(s: str) -> str:
    # zamień NBSP i nowe linie na spacje, skompresuj białe znaki
    s = s.replace("\xa0", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", s).strip()


_PL_MONTHS = {
    "stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6,
    "lipca": 7, "sierpnia": 8, "września": 9, "października": 10, "pazdziernika": 10,
    "listopada": 11, "grudnia": 12,
}
_EN_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

RX_PL_TEXT = re.compile(
    r"\b(\d{1,2})\s+(stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|września|października|pazdziernika|listopada|grudnia)\s+(\d{4})\b",
    re.IGNORECASE,
)
RX_EN_TEXT = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{1,2}),\s*(\d{4})\b",
    re.IGNORECASE,
)
RX_DMY = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")  # 31.03.2025
RX_YMD = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")              # 2025-03-31

def _parse_textual_date(raw: str, tz: zoneinfo.ZoneInfo) -> Optional[datetime]:
    m = RX_PL_TEXT.search(raw)
    if m:
        day = int(m.group(1))
        mon = _PL_MONTHS[m.group(2).lower()]
        year = int(m.group(3))
        return datetime(year, mon, day, 0, 0, 0, tzinfo=tz)
    m = RX_EN_TEXT.search(raw)
    if m:
        mon = _EN_MONTHS[m.group(1).lower()]
        day = int(m.group(2))
        year = int(m.group(3))
        return datetime(year, mon, day, 0, 0, 0, tzinfo=tz)
    return None

def _parse_numeric_date(raw: str, tz: zoneinfo.ZoneInfo) -> Optional[datetime]:
    s = raw

    # 1) ISO z offsetem: 2025-10-16T13:38:55+00:00 / +02:00 / -05:30
    m = re.search(
        r"(?<!\d)"
        r"(\d{4})-(\d{2})-(\d{2})"
        r"T"
        r"(\d{2}):(\d{2}):(\d{2})"
        r"(?:\.\d+)?"
        r"([+-])(\d{2}):(\d{2})"
        r"(?!\d)",
        s,
    )
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6))
        sign = 1 if m.group(7) == "+" else -1
        off_h, off_m = int(m.group(8)), int(m.group(9))
        offset = dt_timezone(sign * timedelta(hours=off_h, minutes=off_m))
        return datetime(y, mo, d, hh, mm, ss, tzinfo=offset)

    # 2) ISO z 'Z' (UTC): 2025-10-16T13:38:55Z / .000000Z
    m = re.search(
        r"(?<!\d)"
        r"(\d{4})-(\d{2})-(\d{2})"
        r"T"
        r"(\d{2}):(\d{2}):(\d{2})"
        r"(?:\.\d+)?"
        r"Z"
        r"(?!\d)",
        s,
    )
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6))
        return datetime(y, mo, d, hh, mm, ss, tzinfo=dt_timezone.utc)

    # 3) YMD bez czasu: 2025-10-12
    m = re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return datetime(y, mo, d, 0, 0, 0, tzinfo=tz)

    # 4) DMY: 10.12.2025 / 10-12-2025 / 10/12/2025
    m = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return datetime(y, mo, d, 0, 0, 0, tzinfo=tz)

    return None



def _safe_parse(raw: Optional[str], tz: zoneinfo.ZoneInfo) -> Optional[datetime]:
    if not raw:
        return None
    s = _normalize_text(str(raw))

    # 1) NAJPIERW: polskie daty słowne (bez zgadywania)
    dt = pl_text_date_to_datetime(s, tz)
    if dt:
        return dt

    # 2) formaty numeryczne DMY/YMD
    dt = _parse_numeric_date(s, tz)
    if dt:
        return dt

    # 3) backup: dateparser (obsłuży ISO/RFC, 'yesterday', itp.)
    return parse_any_date(s, page_tz=str(tz))

# ── helpers: meta/JSON-LD/treść ───────────────────────────────────────────────
PUBLISHED_KEYS = ("datePublished", "publish", "published")
CREATED_KEYS   = ("dateCreated", "created")
MODIFIED_KEYS  = ("dateModified", "modified", "updated")

def _meta_candidates(soup: BeautifulSoup) -> List[Tuple[str, int]]:
    out: List[Tuple[str, int]] = []

    # JSON-LD
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text() or "{}")
        except json.JSONDecodeError:
            continue

        def pick(d: dict):
            if not isinstance(d, dict):
                return
            for k in PUBLISHED_KEYS:
                v = d.get(k) or d.get(k.capitalize())
                if v: out.append((str(v).strip(), 100))
            for k in CREATED_KEYS:
                v = d.get(k) or d.get(k.capitalize())
                if v: out.append((str(v).strip(), 90))
            for k in MODIFIED_KEYS:
                v = d.get(k) or d.get(k.capitalize())
                if v: out.append((str(v).strip(), 40))

        if isinstance(data, list):
            for item in data: pick(item)
        elif isinstance(data, dict):
            graph = data.get("@graph")
            if isinstance(graph, list):
                for item in graph: pick(item)
            else:
                pick(data)

    # klasyczne meta/time
    def add_css(sel: str, attr: str, weight: int):
        el = soup.select_one(sel)
        if el and el.has_attr(attr):
            val = el.get(attr)
            if val: out.append((val.strip(), weight))

    add_css('meta[itemprop="datePublished"]', "content", 95)
    add_css('meta[property="article:published_time"]', "content", 95)
    add_css('meta[name="article:published_time"]', "content", 95)
    add_css('meta[itemprop="dateCreated"]', "content", 85)
    add_css('meta[name="pubdate"]', "content", 85)
    add_css('meta[name="date"]', "content", 20)             # niska jakość
    add_css('meta[property="og:updated_time"]', "content", 15)

    # wszystkie <time>
    for t in soup.find_all("time"):
        if t.get("datetime"):
            out.append((t["datetime"].strip(), 92))
        else:
            txt = t.get_text(" ", strip=True)
            if txt:
                out.append((txt, 60))

    return out

NUMERIC_DATE = re.compile(r"\b(\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{4}-\d{2}-\d{2})\b")
PL_TEXTUAL = RX_PL_TEXT
EN_TEXTUAL = RX_EN_TEXT

def _fulltext_candidates(soup: BeautifulSoup) -> List[Tuple[str, int]]:
    text = _normalize_text(soup.get_text(" ", strip=True))
    out: List[Tuple[str, int]] = []
    # wyszukaj po kolei: PL słowne, EN słowne, numery DMY/YMD
    for rx, w in ((PL_TEXTUAL, 70), (EN_TEXTUAL, 65), (NUMERIC_DATE, 70)):
        m = rx.search(text)
        if m:
            out.append((m.group(0), w))
    return out

# ── główna funkcja ────────────────────────────────────────────────────────────
def fetch_article(url: str) -> ArticleData:
    log.info("Fetching %s", url)
    timeout = httpx.Timeout(10.0, read=20.0)
    with httpx.Client(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        html = resp.text

    # ── helpers lokalne (unikamy pętli importów)
    def _rendered_html_via_playwright(u: str):
        """Zwraca (rendered_html, page_title) albo None, gdy brak Playwrighta/błąd."""
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            return None
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                # networkidle: poczekaj aż JS dogra treść
                page.goto(u, wait_until="networkidle", timeout=25000)
                page.wait_for_timeout(300)  # mała pauza na lazy-load
                rendered_html = page.content()
                page_title = page.title() or ""
                browser.close()
                return rendered_html, page_title
        except Exception as e:
            log.info("Playwright content render failed: %s", e)
            return None

    def _best_content_container_html(full_html: str):
        """Heurystyka: znajdź sensowny kontener artykułu i tytuł wewnątrz."""
        s = BeautifulSoup(full_html, "lxml")
        selectors = [
            "article",
            "main[role='main']",
            "main",
            "[role='main']",
            ".post-content", ".post", ".entry-content", ".content", ".article", ".single-post",
            "#content", "#article", "#main",
        ]
        for sel in selectors:
            el = s.select_one(sel)
            if el and el.get_text(strip=True):
                t = ""
                h = el.find(["h1", "h2"])
                if h:
                    t = h.get_text(" ", strip=True)
                return str(el), t

        # fallback: największy blok tekstu
        body = s.body or s
        best, best_len = None, 0
        for el in body.find_all(True, recursive=True):
            if el.name in ("script", "style", "noscript"):
                continue
            txt = el.get_text(" ", strip=True)
            if len(txt) > best_len:
                best, best_len = el, len(txt)
        if best and best_len > 200:
            t = ""
            h = best.find(["h1", "h2"])
            if h:
                t = h.get_text(" ", strip=True)
            return str(best), t
        return None

    # ── 1) Treść + tytuł (surowy HTML)
    doc = Document(html)
    title = (doc.short_title() or doc.title() or "").strip()
    content_html = doc.summary(html_partial=True)
    content_text = _plain_text_from_html(content_html) if content_html else ""

    # ── 2) Jeśli pusto/krótko → render JS i spróbuj jeszcze raz
    if not content_text or len(content_text) < 200:
        rendered = _rendered_html_via_playwright(url)
        if rendered:
            rendered_html, page_title = rendered
            rdoc = Document(rendered_html)
            r_title = (rdoc.short_title() or rdoc.title() or "").strip()
            r_content_html = rdoc.summary(html_partial=True)
            r_content_text = _plain_text_from_html(r_content_html) if r_content_html else ""
            if r_content_text and len(r_content_text) >= 200:
                title = title or r_title or page_title or title
                content_html, content_text = r_content_html, r_content_text
            else:
                best = _best_content_container_html(rendered_html)
                if best:
                    best_html, best_title = best
                    title = title or best_title or page_title or title
                    content_html = best_html
                    content_text = _plain_text_from_html(best_html)

    # ── 3) Jeśli dalej mało → spróbuj z surowego DOM (article/main/h1)
    if not content_text or len(content_text) < 200:
        soup_full = BeautifulSoup(html, "lxml")
        art = soup_full.find("article")
        if art and art.get_text(strip=True):
            content_html = str(art)
            content_text = _plain_text_from_html(content_html)
            if not title:
                h1 = art.find(["h1", "h2"])
                if h1:
                    title = h1.get_text(strip=True)
        else:
            main = soup_full.find("main")
            if main and main.get_text(strip=True):
                content_html = str(main)
                content_text = _plain_text_from_html(content_html)
            if not title:
                h1 = soup_full.find("h1")
                if h1:
                    title = h1.get_text(strip=True)
                elif soup_full.title and soup_full.title.string:
                    title = soup_full.title.string.strip()

    if not title:
        title = url  # absolutne koło ratunkowe

    # ── 4) Data publikacji
    soup = BeautifulSoup(html, "lxml")
    tz = _guess_page_timezone(soup)

    candidates: List[Tuple[str, int]] = []
    candidates += _meta_candidates(soup)      # JSON-LD/meta/<time> (datetime > text)
    candidates += _fulltext_candidates(soup)  # daty PL/EN słowne + numeryczne

    if resp.headers.get("Last-Modified"):
        candidates.append((resp.headers["Last-Modified"], 5))

    raw_date = max(candidates, key=lambda x: x[1])[0] if candidates else None
    log.info("DATE CANDIDATES (HTML): %r | PICKED: %r", candidates, raw_date)
    dt = _safe_parse(raw_date, tz)

    # ── 5) Fallback: jeśli dalej brak daty, spróbuj <time> po renderze
    if dt is None:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(url, wait_until="load", timeout=20000)
                selectors = [
                    "time[datetime]",
                    "article time[datetime]",
                    "header time[datetime]",
                    "main time[datetime]",
                    "time", "article time", "header time", "main time",
                ]
                rendered_val = None
                for sel in selectors:
                    el = page.query_selector(sel)
                    if not el:
                        continue
                    rendered_val = (el.get_attribute("datetime") or el.text_content() or "").strip()
                    if rendered_val:
                        break
                browser.close()
                if rendered_val:
                    rendered_val = _normalize_text(rendered_val)
                    dt = _safe_parse(rendered_val, tz)
                    if dt:
                        log.info("DATE PICKED via <time> (rendered): %r -> %s", rendered_val, dt)
        except Exception as e:
            log.info("Playwright fallback skipped/failed: %s", e)
    
    if content_text:
        content_text = _normalize_ws(content_text)

    data = ArticleData(
        title=title,
        content_html=content_html or "",
        content_text=content_text or "",
        source_url=url,
        source_domain=_domain_from_url(url),
        published_at=ensure_datetime(dt),  # → UTC do DB
    )
    return data
