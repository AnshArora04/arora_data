"""Dated events of US government agencies: SEC press releases, FDA drug recalls and NHTSA vehicle recalls, with the
tickers that an event names. Source: U.S. SEC press releases (www.sec.gov), openFDA drug enforcement reports
(open.fda.gov) and NHTSA recalls (www.nhtsa.gov), via feeds.events and feeds.event_tickers.

The three sources are works of the US Government. The information on the SEC web site is public information: a user
can copy and distribute it without the permission of the SEC. The openFDA data is in the public domain (CC0 1.0
dedication), and openFDA asks for this credit: "Data provided by the U.S. Food and Drug Administration
(https://open.fda.gov)". arora_data has no affiliation with the SEC, the FDA or NHTSA, and they do not endorse it.

The feeds are the (provider, dataset) pairs that feeds.events holds. The main repo's feeds jobs write them. Each call
reads the table, thus a feed that the main repo adds needs no change here. events_series() gives each feed with its
number of events and its first and latest event dates.

The table on 2026-12-05 (Coverage report of that date): 871 events in 3 feeds.
- "sec", "press_releases": 88 events from 2026-04-08, the SEC press releases 2026-35 to 2026-122 with no gap. The
  main repo reads the SEC press release RSS each day. The RSS holds only about 2 months of press releases, thus the
  feed starts with its first read. event_type is "enforcement" when the title has an enforcement word (for example
  "charges" or "fraud"), else "press_release". This is a word test of the main repo, not an SEC label, and it can be
  wrong: 8 of the 25 "enforcement" events are not enforcement actions (for example "SEC Announces Enforcement Annual
  Results").
- "fda", "drug_enforcement": 561 events from 2026-04-29, of the 18,202 openFDA drug recalls from 2012. The main repo
  reads the newest 100 recalls each day, thus the table does not have the recalls that FDA adds some weeks later with
  an older report date (15 late). One event has the event_uid "N/A": 3 recalls that openFDA gave with no recall
  number yet, in 1 row. The payload "status" is the status on the last read of the recall: all 561 say "Ongoing".
  event_type is "drug_recall".
- "nhtsa", "vehicle_recalls": 222 events from 2021-08-05 to 2026-06-09. One load on 2026-06-28 of the recalls of 16
  models of 5 automakers (F, GM, LCID, RIVN, TSLA), model years 2022 to 2025. No job reads it again, thus the later
  recalls are missing. event_type is "recall". In 4 of 30 recalls that Coverage checked, NHTSA now gives a date 1 day
  after the stored date.

The functions give the rows as the table stores them, with these rules:
- event_uid is the id of the source: the RSS guid (SEC), the recall number (FDA) or the campaign number (NHTSA).
- event_date is the date of the source: the RSS publication date (SEC), the FDA report date, or the date when NHTSA
  received the recall report.
- title and summary come from the source. The FDA title is "firm — product", cut at 160 characters, and the FDA
  summary is the reason for the recall. url is None for FDA: openFDA has no page for each recall.
- tickers are the tickers that feeds.event_tickers links to the event. On 2026-12-05 only the NHTSA events have
  tickers (each event 1, an exact match of the automaker): the SEC and FDA events have none.
- payload is the record of the source as the main repo stored it (a dict; the dates as the source wrote them): 10 of
  the 24 openFDA fields, and 12 of the 14 NHTSA fields. It is large, thus it comes only with payload=True.
"""
from __future__ import annotations

import datetime as dt
import json

from arora_data import _readers
from arora_data._db import connection, fetch
from arora_data.catalog import _Row
from arora_data.dates import today_et

_SERIES_SQL = """
SELECT provider, dataset, count(*) AS events, min(event_date) AS first_date, max(event_date) AS latest_date
  FROM feeds.events
 GROUP BY provider, dataset
 ORDER BY provider, dataset
"""

_TICKER_SQL = "SELECT EXISTS (SELECT 1 FROM feeds.event_tickers WHERE ticker = $1) AS found"

# Each filter is off when its parameter is NULL. The payload column is read only when $5 is true.
_EVENTS_SQL = """
SELECT e.provider, e.dataset, e.event_uid, e.event_date, e.event_type, e.title, e.summary, e.url,
       ARRAY(SELECT t.ticker FROM feeds.event_tickers t
              WHERE t.provider = e.provider AND t.event_uid = e.event_uid ORDER BY t.ticker) AS tickers,
       CASE WHEN $5::boolean THEN e.payload::text END AS payload
  FROM feeds.events e
 WHERE ($1::text IS NULL OR e.provider = $1) AND ($2::date IS NULL OR e.event_date >= $2) AND e.event_date <= $3
   AND ($4::text IS NULL OR EXISTS (SELECT 1 FROM feeds.event_tickers t
                                     WHERE t.provider = e.provider AND t.event_uid = e.event_uid AND t.ticker = $4))
 ORDER BY e.event_date, e.provider, e.event_uid
"""


class EventsSeries(_Row):
    """One feed: a provider and its dataset, with its number of events and its first and latest event dates."""

    provider: str
    dataset: str
    events: int
    first_date: dt.date
    latest_date: dt.date


class Event(_Row):
    """One dated event of one feed, with the tickers that it names."""

    provider: str
    dataset: str
    event_uid: str
    event_date: dt.date
    event_type: str | None
    title: str | None
    summary: str | None
    url: str | None
    tickers: list[str]
    payload: dict | None


async def _stored() -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _SERIES_SQL)]


async def _has_ticker(ticker: str) -> bool:
    async with connection() as conn:
        return (await fetch(conn, _TICKER_SQL, ticker))[0]["found"]


async def _events(provider: str | None, start: dt.date | None, end: dt.date, ticker: str | None,
                  payload: bool) -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _EVENTS_SQL, provider, start, end, ticker, payload)]


async def events_series() -> list[EventsSeries]:
    """Each feed by provider and dataset, with its number of events and its first and latest event dates.
    Source: U.S. SEC, openFDA and NHTSA, via feeds.events."""
    return [EventsSeries(**r) for r in await _stored()]


async def events(provider: str | None = None, start: dt.date | None = None, end: dt.date | None = None,
                 ticker: str | None = None, payload: bool = False) -> list[Event]:
    """The events from start (default: the first event) to end (default: today in US/Eastern), oldest first.
    Source: U.S. SEC, openFDA and NHTSA.

    provider (a provider from events_series(): "sec", "fda" or "nhtsa"; any case and spacing) keeps only the events of
    that provider. Each provider has one dataset now, thus the functions have no dataset filter. ticker (for example
    "TSLA"; "BRK.B" is "BRK-B") keeps only the events that name that ticker. payload=True also gives the record of the
    source. An unknown provider or ticker raises ValueError.
    """
    end = end or today_et()
    if start is not None:
        _readers._check_range(start, end)
    if provider is not None:
        known = sorted({f["provider"] for f in await _stored()})
        picked = provider.strip().lower() if isinstance(provider, str) else None
        if picked not in known:
            raise ValueError(f"{provider!r} is not a stored provider: use one of {', '.join(known)}")
        provider = picked
    if ticker is not None:
        key = ticker.strip().upper().replace(".", "-") if isinstance(ticker, str) else None
        if key is None or not await _has_ticker(key):
            raise ValueError(f"{ticker!r} is not a ticker of a stored event: only the NHTSA events have tickers now")
        ticker = key
    rows = await _events(provider, start, end, ticker, payload)
    return [Event(**{**r, "payload": json.loads(r["payload"]) if r["payload"] is not None else None}) for r in rows]
