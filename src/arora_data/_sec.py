"""SEC EDGAR at call time: the only network code of arora_data. The on-call functions get the content of a filing from
SEC with get(), and the filing list of the forms that filings.filings does not hold with filing_index().
Rules T1-T9 and U1-U3: reports/functions_onDemand_2026-12-18/PLAN.md, section 2.

The information on the SEC web site is public information. SEC asks each automated client to give a name and an email
in its User-Agent and to send at most 10 calls per second (www.sec.gov/os/accessing-edgar-data). Thus each user sets
ARORA_SEC_USER_AGENT; the package has no default.

The disk cache keeps each body as SEC sent it (gzip). An Archives file never changes after SEC accepts it, thus its
entry is final. A file that changes (the submissions JSON, companyfacts) has a version in its key: a new version
replaces the old file.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import gzip
import http.client
import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from http import HTTPStatus
from typing import Any

from arora_data.catalog import _Row
from arora_data.dates import EASTERN, today_et

UA_ENV = "ARORA_SEC_USER_AGENT"
CACHE_ENV = "ARORA_SEC_CACHE"
_RATE = 10                  # calls per second for the process (SEC fair-access limit)
_OPEN = threading.BoundedSemaphore(4)   # open calls at one time: one call takes 60-420 ms (measured 2026-12-18)
_TIMEOUT = 30               # seconds for each call
_BACKOFF = (1, 2, 4)        # seconds before try 2, 3 and 4 when SEC gives no Retry-After
_TRIES = 4
_RETRY = frozenset({HTTPStatus.TOO_MANY_REQUESTS, HTTPStatus.INTERNAL_SERVER_ERROR, HTTPStatus.BAD_GATEWAY,
                    HTTPStatus.SERVICE_UNAVAILABLE, HTTPStatus.GATEWAY_TIMEOUT})  # T5: SEC is busy
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
# The 3 roots of the on-call functions. No query, no "..": the path is also the cache key.
_URL = re.compile(r"https://(www\.sec\.gov/Archives/edgar/data|data\.sec\.gov/api/xbrl|data\.sec\.gov/submissions)"
                  r"(/[A-Za-z0-9._-]+)+", re.ASCII)
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}", re.ASCII)
_CIK = re.compile(r"\d{1,10}", re.ASCII)
_PAGE = re.compile(r"CIK\d{10}-submissions-\d{3}\.json", re.ASCII)


class SecError(RuntimeError):
    """A call to SEC that did not give the file."""


class SecConfigError(SecError):
    """T1: no User-Agent, or a bad one."""


class SecBlocked(SecError):
    """T6: SEC refused a call with HTTP 403."""


class SecNotFound(SecError):
    """T7: SEC has no file at the URL (HTTP 404)."""


class SecUnavailable(SecError):
    """T5: SEC was busy (HTTP 429, 500, 502, 503 or 504) on each of the 4 tries.
    T9: no answer (a timeout or a network error)."""


class SecCacheInfo(_Row):
    path: str
    files: int
    bytes: int


class IndexFiling(_Row):
    """One filing of the SEC submissions JSON."""

    cik: str
    accession_number: str
    form: str
    filed_date: dt.date
    report_date: dt.date | None
    primary_document: str
    url: str


# ---- transport ----

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # T3: urllib gives the redirect as an HTTPError with its status


_OPENER = urllib.request.build_opener(_NoRedirect)


def _fetch(url: str, user_agent: str) -> tuple[int, dict[str, str], bytes]:
    """One HTTP GET: (status, headers in lower case, the body as sent). A timeout or a network error raises."""
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"})  # noqa: S310 (T2)
    try:
        with _OPENER.open(request, timeout=_TIMEOUT) as response:  # noqa: S310 (get() permits only the https SEC roots, T2)
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, b""


def _open_call(url: str, user_agent: str) -> tuple[int, dict[str, str], bytes]:
    with _OPEN:  # T4: a threading semaphore, because sync.py runs each call in its own thread and event loop
        _slot_sleep(_slot())  # in the permit: a call that waits for a permit must not use up its slot
        if _gate.blocked is not None:  # T6: a call that waited for a permit while SEC answered 403
            raise SecBlocked(f"T6: SEC refused a call at {_gate.blocked} (HTTP 403). No call for {url}.")
        status, headers, raw = _fetch(url, user_agent)
        if status == HTTPStatus.FORBIDDEN:  # T6: set before the permit is free, thus no waiting call starts
            _gate.blocked = dt.datetime.now(EASTERN).strftime("%H:%M:%S ET")
        return status, headers, raw


_sleep = asyncio.sleep
_clock = time.monotonic
_slot_sleep = time.sleep
_lock = threading.Lock()


class _Gate:
    next = 0.0                  # T4: the start of the next free call slot (_clock time)
    blocked: str | None = None  # T6: the time of the 403, US/Eastern


_gate = _Gate()


def _slot() -> float:
    """T4: the wait before the next call. Each call takes the next slot of 1/_RATE s, for the whole process."""
    with _lock:
        now = _clock()
        start = max(now, _gate.next)
        _gate.next = start + 1 / _RATE
        return start - now


def _user_agent() -> str:
    """T1: a name and an email, on one line, in ASCII (an HTTP header)."""
    value = os.environ.get(UA_ENV, "").strip()
    if "@" not in value or " " not in value or any(c in value for c in "\r\n") or not value.isascii():
        raise SecConfigError(f"T1: set {UA_ENV} to your name and email, for example 'Jane Doe jane@example.com' "
                             "(SEC fair-access rule). No call was sent.")
    return value


def _retry_after(headers: dict[str, str], attempt: int) -> float:
    value = headers.get("retry-after", "")
    return int(value) if value.isascii() and value.isdigit() else _BACKOFF[attempt]


def _refuse(status: int, url: str) -> None:
    """T3, T6, T7: raise for a status that a new try does not change."""
    if status == HTTPStatus.FORBIDDEN:
        raise SecBlocked(f"T6: SEC refused {url} (HTTP 403): the User-Agent or the rate. "
                         "No more calls in this process: wait 10 minutes and restart Python.")
    if status == HTTPStatus.NOT_FOUND:
        raise SecNotFound(f"T7: SEC has no file at {url}")
    if status in _REDIRECTS:
        raise SecError(f"T3: SEC redirected {url} (HTTP {status}): the URL rule is wrong")
    raise SecError(f"HTTP {status} from SEC for {url}")


async def _call(url: str) -> tuple[bytes, bytes]:
    """(the body, the gzip bytes to cache) of a 200. T3-T9."""
    user_agent = _user_agent()
    error: Exception | None = None
    for attempt in range(_TRIES):
        if _gate.blocked is not None:
            raise SecBlocked(f"T6: SEC refused a call at {_gate.blocked} (HTTP 403): the User-Agent or the rate. "
                             f"No call for {url}: wait 10 minutes and restart Python.")
        try:
            status, headers, raw = await asyncio.to_thread(_open_call, url, user_agent)
            error = None
        except (OSError, http.client.HTTPException) as e:  # T9: a timeout, a reset, DNS: tried again as a 503
            status, headers, raw, error = HTTPStatus.SERVICE_UNAVAILABLE, {}, b"", e
        if status == HTTPStatus.OK:
            gzipped = headers.get("content-encoding") == "gzip"
            body = gzip.decompress(raw) if gzipped else raw
            if not body:
                raise SecError(f"T8: SEC sent an empty body for {url}")
            return body, raw if gzipped else gzip.compress(body)
        if status not in _RETRY:
            _refuse(status, url)
        if attempt + 1 < _TRIES:
            await _sleep(_retry_after(headers, attempt))
    if error is not None:
        raise SecUnavailable(f"T9: no answer from SEC on {_TRIES} tries for {url}: {error!r}") from error
    raise SecUnavailable(f"T5: SEC was busy on {_TRIES} tries for {url}")


# ---- cache ----

def cache_dir() -> Path:
    """ARORA_SEC_CACHE, else $XDG_CACHE_HOME/arora_data/sec, else ~/.cache/arora_data/sec."""
    if own := os.environ.get(CACHE_ENV):
        return Path(own)
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "arora_data" / "sec"


def _cache_path(url: str, version: str | None) -> Path:
    """T2: only the 3 SEC roots, with no query and no "." or ".." part. The URL path is the key."""
    if not _URL.fullmatch(url) or {".", ".."} & set(url.split("/")):
        raise ValueError(f"T2: not an SEC URL that arora_data reads: {url!r}")
    key = url.removeprefix("https://")
    if version is None:
        return cache_dir() / f"{key}.gz"
    if not re.fullmatch(r"[A-Za-z0-9-]+", version, re.ASCII):
        raise ValueError(f"cache version {version!r}")
    return cache_dir() / key / f"{version}.gz"


def _write(path: Path, data: bytes, versioned: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as f:
        f.write(data)
    os.replace(f.name, path)  # a reader never sees a part of a file
    if versioned:
        for old in path.parent.glob("*.gz"):
            if old != path:
                old.unlink(missing_ok=True)


async def get(url: str, parse: Callable[[bytes], Any], version: str | None = None) -> Any:
    """parse(the body of url), from the cache or from SEC. version: None for a file that never changes; else the
    version of the file (a date, an accession). T8: a body that parse refuses is not cached."""
    path = _cache_path(url, version)
    if path.is_file():
        return parse(gzip.decompress(path.read_bytes()))
    body, stored = await _call(url)
    result = parse(body)
    _write(path, stored, version is not None)
    return result


def clear_sec_cache() -> None:
    """Remove the SEC cache folder (cache_dir()). The next call gets each file from SEC again."""
    shutil.rmtree(cache_dir(), ignore_errors=True)


def sec_cache_info() -> SecCacheInfo:
    """The SEC cache folder, its number of files and their size in bytes."""
    files = [p for p in cache_dir().rglob("*.gz") if p.is_file()]
    return SecCacheInfo(path=str(cache_dir()), files=len(files), bytes=sum(p.stat().st_size for p in files))


# ---- the submissions JSON (the filing list of each company) ----

_SUBMISSIONS = "https://data.sec.gov/submissions/"


def archives_url(cik: str, accession_number: str, document: str) -> str:
    """The www.sec.gov link of one document of a filing: the CIK with no leading zeros (a padded CIK gets HTTP 301)."""
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession_number.replace('-', '')}/{document}"


def _date(value: str) -> dt.date | None:
    """A YYYY-MM-DD date, else None."""
    try:
        return dt.date.fromisoformat(value) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII) else None
    except ValueError:
        return None


def _rows(columns: dict[str, list[Any]], cik: str) -> list[IndexFiling]:
    names = ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument")
    lengths = {len(columns.get(n, [])) for n in names}
    if len(lengths) != 1:
        raise ValueError(f"U1: the submissions JSON of CIK {cik} has columns of different lengths")
    rows = []
    for acc, form, filed, report, doc in zip(*(columns[n] for n in names), strict=True):
        filed_date, report_date = _date(filed), _date(report)
        if not _ACCESSION.fullmatch(acc) or filed_date is None or (report and report_date is None):
            raise ValueError(f"U2: the submissions JSON of CIK {cik} has a bad row: {acc!r} {filed!r} {report!r}")
        rows.append(IndexFiling(cik=cik, accession_number=acc, form=form, filed_date=filed_date,
                                report_date=report_date, primary_document=doc, url=archives_url(cik, acc, doc)))
    return rows


async def filing_index(cik: str, start: dt.date, end: dt.date, forms: frozenset[str] | None = None) -> list[IndexFiling]:
    """The filings of one company at SEC, filed from start to end, of forms (all forms if None), oldest first.
    Source: the SEC submissions JSON, kept in the cache for the day (US/Eastern). An older page is read only when its
    dates meet start to end."""
    if not isinstance(cik, str) or not _CIK.fullmatch(cik):
        raise ValueError(f"CIK {cik!r}: give 1 to 10 digits")
    key = cik.zfill(10)
    version = today_et().isoformat()
    top = await get(f"{_SUBMISSIONS}CIK{key}.json", json.loads, version)
    if not _CIK.fullmatch(str(top.get("cik", ""))) or str(top["cik"]).zfill(10) != key:
        raise ValueError(f"U3: the submissions JSON for CIK {key} is for CIK {top.get('cik')!r}")
    rows = _rows(top["filings"]["recent"], key)
    for page in top["filings"].get("files", []):
        if not _PAGE.fullmatch(page["name"]) or not page["name"].startswith(f"CIK{key}-"):
            raise ValueError(f"U3: the submissions JSON for CIK {key} names the page {page['name']!r}")
        if page["filingFrom"] <= end.isoformat() and page["filingTo"] >= start.isoformat():
            rows += _rows(await get(_SUBMISSIONS + page["name"], json.loads, version), key)
    kept = {r.accession_number: r for r in rows
            if start <= r.filed_date <= end and (forms is None or r.form in forms)}
    return sorted(kept.values(), key=lambda r: (r.filed_date, r.accession_number))
