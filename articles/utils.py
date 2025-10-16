# articles/utils.py
from __future__ import annotations

import re
import zoneinfo
from datetime import datetime
from datetime import timezone as dt_timezone
from django.utils import timezone
import dateparser

# ── strefa domyślna ───────────────────────────────────────────────────────────
WARSZAWA = zoneinfo.ZoneInfo("Europe/Warsaw")

# ── „twardy” parser polskich dat słownych ────────────────────────────────────
_PL_MONTHS = {
    "stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6,
    "lipca": 7, "sierpnia": 8, "września": 9, "wrzesnia": 9,
    "października": 10, "pazdziernika": 10, "listopada": 11, "grudnia": 12,
}
_RX_PL_TEXT = re.compile(
    r"\b(\d{1,2})\s+(stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|"
    r"września|wrzesnia|października|pazdziernika|listopada|grudnia)\s+(\d{4})\b",
    re.IGNORECASE,
)

def pl_text_date_to_datetime(s: str, tz: zoneinfo.ZoneInfo) -> datetime | None:
    """'10 września 2025' -> datetime(2025, 9, 10, 00:00:00, tzinfo=tz)."""
    if not s:
        return None
    s_norm = " ".join(str(s).strip().split())
    m = _RX_PL_TEXT.search(s_norm)
    if not m:
        return None
    d = int(m.group(1))
    mon = _PL_MONTHS[m.group(2).lower()]
    y = int(m.group(3))
    return datetime(y, mon, d, 0, 0, 0, tzinfo=tz)

# ── ogólny parser „ostatnia deska” (dateparser) ───────────────────────────────
def parse_any_date(raw: str | None, *, page_tz: str | None = None) -> datetime | None:
    if not raw:
        return None
    

    m = re.search(
        r"(?<!\d)"
        r"(\d{4})-(\d{2})-(\d{2})"
        r"[T ]"
        r"(\d{2}):(\d{2}):(\d{2})"
        r"(?:\.\d+)?"
        r"(Z|[+-]\d{2}:\d{2})"
        r"(?!\d)",
        str(raw),
    )
    if m:
        from datetime import timezone as dt_tz, timedelta
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6))
        tz_token = m.group(7)
        if tz_token == "Z":
            return datetime(y, mo, d, hh, mm, ss, tzinfo=dt_tz.utc)
        sign = 1 if tz_token.startswith("+") else -1
        off_h, off_m = tz_token[1:].split(":")
        offset = dt_tz(sign * timedelta(hours=int(off_h), minutes=int(off_m)))
        return datetime(y, mo, d, hh, mm, ss, tzinfo=offset)

    text = str(raw)
    # Czy surowy string ma explicite strefę (Z lub +/-HH:MM)?
    has_explicit_tz = bool(re.search(r"(Z\b|[+-]\d{2}:\d{2}\b)", text))

    tz = zoneinfo.ZoneInfo(page_tz) if page_tz else WARSZAWA
    settings = {
        "RETURN_AS_TIMEZONE_AWARE": True,
        "PREFER_DATES_FROM": "past",
        "RELATIVE_BASE": datetime.now(tz),
        "DATE_ORDER": "DMY",
        "PARSERS": ["relative-time", "absolute-time"],
        "STRICT_PARSING": False,
    }
    # Gdy brak jawnej strefy w tekście – ustaw TIMEZONE (lokalna strefa strony)
    if not has_explicit_tz:
        settings["TIMEZONE"] = str(tz)

    # Główne parsowanie (preferuj PL/EN/DE, a potem ogólne)
    dt = dateparser.parse(text, settings=settings, languages=["pl", "en", "de"]) \
         or dateparser.parse(text, settings=settings)
    if not dt:
        return None

    # --- Decyzja: zerować czas czy nie? ---
    low = text.lower()

    # Czy w tekście jest jawna godzina typu HH:MM(:SS)?
    has_clock = bool(re.search(r"\b\d{1,2}:\d{2}(:\d{2})?\b", low))

    # Czy to relative na poziomie godzin/minut/sekund? (PL/EN + skróty i odmiany)
    is_hour_level_relative = bool(
        re.search(
            r"\b("
            r"hour|hours|minute|minutes|second|seconds|"        # EN
            r"godzina|godziny|godzin|godz\.?|h|"                # PL godzina*
            r"minuta|minuty|minut|min\.?|m|"                    # PL minuta*
            r"sekunda|sekundy|sekund|sek\.?|s"                  # PL sekunda*
            r")\b",
            low
        )
        or re.search(r"\b\d+\s*(h|m|s)\b", low)  # skróty typu "3h", "45m", "20s"
    )

    # Zasada:
    # - jeśli jest jawna godzina → NIE zeruj
    # - jeśli relative w godzinach/minutach/sekundach → NIE zeruj
    # - w pozostałych (yesterday/2 days ago/same daty) → ZERUJ do północy
    if not has_clock and not is_hour_level_relative:
        dt = dt.replace(hour=0, minute=0, second=0, microsecond=0)

    return dt



# ── normalizacja do UTC do zapisu w DB ────────────────────────────────────────
def ensure_datetime(dt):
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = dt.replace(tzinfo=WARSZAWA)
    return dt.astimezone(dt_timezone.utc)

# ── format „dd.mm.yyyy HH:MM:SS” do API (Warszawa) ───────────────────────────
def format_ddmmyyyy_hhmmss(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        ...
    if timezone.is_naive(dt):
        dt = dt.replace(tzinfo=dt_timezone.utc)  # <<< zamiast timezone.utc
    local = dt.astimezone(WARSZAWA)
    return local.strftime("%d.%m.%Y %H:%M:%S")
