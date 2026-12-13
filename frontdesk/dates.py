from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Asia/Kolkata"

HINDI_NUMBERS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
}

WEEKDAYS = {
    "monday": 0,
    "somvar": 0,
    "somwar": 0,
    "tuesday": 1,
    "mangalvar": 1,
    "mangalwar": 1,
    "wednesday": 2,
    "budhvar": 2,
    "budhwar": 2,
    "thursday": 3,
    "guruvar": 3,
    "guruwar": 3,
    "friday": 4,
    "shukravar": 4,
    "shukrawar": 4,
    "saturday": 5,
    "shanivar": 5,
    "shanivar": 5,
    "sunday": 6,
    "ravivar": 6,
    "raviwar": 6,
}

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

PAST_MARKERS = ("tha", "thi", "gaya", "gayi", "hua", "hui", "yesterday", "beeta", "pichle")

ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
DMY_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b")
DAY_MONTH_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
MONTH_DAY_RE = re.compile(
    r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\s+(\d{1,2})(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
CLOCK_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
HOUR_RE = re.compile(
    r"\b(\d{1,2})\s*(?:baje|o'?clock|oclock|am|pm)\b|\b("
    + "|".join(HINDI_NUMBERS)
    + r")\s*(?:baje|o'?clock)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Clock:
    now: datetime

    @classmethod
    def fixed(cls, value: str, tz: str = DEFAULT_TZ) -> "Clock":
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo(tz))
        return cls(parsed)

    @classmethod
    def now(cls, tz: str = DEFAULT_TZ) -> "Clock":
        return cls(datetime.now(ZoneInfo(tz)))

    def today(self) -> date:
        return self.now.date()


@dataclass(frozen=True)
class ResolvedDate:
    iso: str
    phrase: str
    spoken: str
    note: str | None = None

    @property
    def value(self) -> date:
        return date.fromisoformat(self.iso)


def _spoken(value: date) -> str:
    return value.strftime("%A, %d %B %Y")


def _past_context(text: str) -> bool:
    lowered = text.lower()
    return any(re.search(rf"\b{marker}\b", lowered) for marker in PAST_MARKERS)


def _next_weekday(today: date, weekday: int) -> date:
    delta = (weekday - today.weekday()) % 7
    if delta == 0:
        delta = 7
    return today + timedelta(days=delta)


def resolve_date(text: str, clock: Clock) -> ResolvedDate | None:
    """Resolve a Hindi-English date phrase against a fixed clock.

    "kal" and "parson" are ambiguous in Hindi. Past-tense context ("kal gaya
    tha") means yesterday / the day before yesterday, otherwise the booking
    context resolves them to tomorrow / the day after tomorrow.
    """
    lowered = text.lower()
    today = clock.today()
    past = _past_context(text)

    match = ISO_RE.search(lowered)
    if match:
        try:
            value = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            return ResolvedDate(value.isoformat(), match.group(0), _spoken(value))
        except ValueError:
            return None

    match = DMY_RE.search(lowered)
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year = int(match.group(3)) if match.group(3) else today.year
        if year < 100:
            year += 2000
        try:
            value = date(year, month, day)
            if not match.group(3) and value < today:
                value = value.replace(year=year + 1)
            return ResolvedDate(value.isoformat(), match.group(0), _spoken(value))
        except ValueError:
            return None

    for pattern, day_first in ((DAY_MONTH_RE, True), (MONTH_DAY_RE, False)):
        match = pattern.search(lowered)
        if match:
            if day_first:
                day, month_name = int(match.group(1)), match.group(2)
            else:
                month_name, day = match.group(1), int(match.group(2))
            try:
                value = date(today.year, MONTHS[month_name.lower()], day)
                if value < today:
                    value = value.replace(year=today.year + 1)
                return ResolvedDate(value.isoformat(), match.group(0), _spoken(value))
            except ValueError:
                return None

    if re.search(r"\b(aaj|today)\b", lowered):
        return ResolvedDate(today.isoformat(), "aaj", _spoken(today))

    if re.search(r"\btomorrow\b", lowered):
        value = today + timedelta(days=1)
        return ResolvedDate(value.isoformat(), "tomorrow", _spoken(value))

    if re.search(r"\byesterday\b", lowered):
        value = today - timedelta(days=1)
        return ResolvedDate(value.isoformat(), "yesterday", _spoken(value))

    if re.search(r"\bparson\b", lowered):
        value = today - timedelta(days=2) if past else today + timedelta(days=2)
        note = "parson read as the day before yesterday (past context)" if past else (
            "parson read as the day after tomorrow (booking context)"
        )
        return ResolvedDate(value.isoformat(), "parson", _spoken(value), note)

    if re.search(r"\bkal\b", lowered):
        value = today - timedelta(days=1) if past else today + timedelta(days=1)
        note = "kal read as yesterday (past context)" if past else (
            "kal read as tomorrow (booking context)"
        )
        return ResolvedDate(value.isoformat(), "kal", _spoken(value), note)

    for name, weekday in WEEKDAYS.items():
        if re.search(rf"\b{name}\b", lowered):
            value = _next_weekday(today, weekday)
            return ResolvedDate(value.isoformat(), name, _spoken(value))

    return None


def _hour_value(raw: str) -> int | None:
    if raw.isdigit():
        return int(raw)
    return HINDI_NUMBERS.get(raw.lower())


def resolve_time(text: str) -> str | None:
    lowered = text.lower()

    match = CLOCK_RE.search(lowered)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"

    match = re.search(r"\bsaadhe\s+(\w+)\b", lowered)
    if match:
        hour = _hour_value(match.group(1))
        if hour is not None:
            return f"{(hour + 12 if hour < 9 else hour):02d}:30"

    match = re.search(r"\bsava\s+(\w+)\b", lowered)
    if match:
        hour = _hour_value(match.group(1))
        if hour is not None:
            return f"{(hour + 12 if hour < 9 else hour):02d}:15"

    match = re.search(r"\bpaune\s+(\w+)\b", lowered)
    if match:
        hour = _hour_value(match.group(1))
        if hour is not None:
            hour = hour - 1 if hour > 0 else 23
            return f"{(hour + 12 if hour < 9 else hour):02d}:45"

    match = HOUR_RE.search(lowered)
    if match:
        raw = match.group(1) or match.group(2)
        hour = _hour_value(raw or "")
        if hour is not None:
            if re.search(r"\bpm\b", lowered) and hour < 12:
                hour += 12
            elif hour < 9:
                hour += 12
            if 0 <= hour <= 23:
                return f"{hour:02d}:00"

    return None


def spoken_time(value: str) -> str:
    hour, minute = (int(part) for part in value.split(":"))
    suffix = "AM" if hour < 12 else "PM"
    display = hour % 12 or 12
    return f"{display}:{minute:02d} {suffix}"
