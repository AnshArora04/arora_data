"""Synthetic articles for function_news.ipynb: the terms of the NYT APIs don't allow publishing the data.

use() points news() at made-up articles, unless ARORA_REAL_DATA=1. Any other read of the database fails, thus a cell
that this file does not replace cannot show real data.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random

from arora_data import _db, news
from arora_data.dates import EASTERN

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of the NYT APIs can't be published."

# Labels only: the articles, their tags and their links are made up.
_FIRST, _LAST = dt.date(2026, 10, 1), dt.date(2026, 12, 18)
_SECTIONS = ("business", "technology", "U.S.", "World")
_SUBJECTS = ("Artificial Intelligence", "Interest Rates", "Labor and Jobs", "Elections", "Trade", "Earnings")
# (ticker, organization tag, match_type, confidence)
_COMPANIES = (("NVDA", "NVIDIA Corporation", "exact", "1.000"), ("MSFT", "Microsoft Corp", "exact", "1.000"),
              ("AAPL", "Apple Inc", "exact", "1.000"), ("ZZF", "Made-Up Fuzzy Co", "fuzzy", "0.850"))


def _articles() -> list[dict]:
    rng = random.Random("news")  # noqa: S311 - made-up data, not a secret
    rows = []
    day, n = _FIRST, 0
    while day <= _LAST:
        for _ in range(rng.randint(2, 5)):
            n += 1
            popular = rng.random() < 0.4  # noqa: PLR2004 - about 2 in 5 come from "mostpopular", like prod
            # "mostpopular" gives a date only, stored as 00:00 UTC; "topstories" gives the time.
            at = dt.datetime.combine(day, dt.time(0 if popular else rng.randint(10, 23)), dt.UTC)
            companies = rng.sample(_COMPANIES, rng.choice((0, 0, 1, 2)))
            subjects = rng.sample(_SUBJECTS, 2)
            keywords = sorted([("organization", c[1]) for c in companies] + [("subject", s) for s in subjects])
            rows.append({
                "uri": f"nyt://article/synthetic-{n:04d}", "pub_date": at,
                "headline": f"Synthetic headline {n}: {subjects[0]}", "print_headline": None, "kicker": None,
                "abstract": f"A made-up abstract about {subjects[0].lower()}.", "snippet": None, "lead_paragraph": None,
                "byline": "By A. Writer", "updated_date": None, "news_desk": None, "section_name": rng.choice(_SECTIONS),
                "subsection_name": None, "document_type": "Article", "type_of_material": None, "word_count": None,
                "web_url": f"https://www.example.com/synthetic-{n:04d}.html", "image_url": None,
                "api_origin": "mostpopular" if popular else "topstories",
                "keywords": json.dumps([{"kind": k, "value": v, "rank": None} for k, v in keywords]),
                "tickers": json.dumps([{"ticker": t, "org_name": o, "rank": None, "match_type": m,
                                        "confidence": float(c)} for t, o, m, c in sorted(companies)]),
                "_tickers": {c[0] for c in companies}})
        day += dt.timedelta(days=1)
    return rows


_ROWS = _articles()


async def _has_ticker(ticker: str) -> bool:
    return any(ticker in r["_tickers"] for r in _ROWS)


async def _read(start: dt.date | None, end: dt.date, ticker: str | None) -> list[dict]:
    # The same US/Eastern dates as the SQL: a "mostpopular" article comes one day early.
    def day(r: dict) -> dt.date:
        return r["pub_date"].astimezone(EASTERN).date()
    return [{k: v for k, v in r.items() if k != "_tickers"} for r in _ROWS
            if (start is None or start <= day(r)) and day(r) <= end and (ticker is None or ticker in r["_tickers"])]


async def _no_database():
    raise RuntimeError("synthetic data has no database: this reads something _synthetic_news.py doesn't replace")


def use() -> None:
    """Point news() at the synthetic articles, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return
    _db._pool = _no_database
    news._has_ticker = _has_ticker
    news._articles = _read
    print(SYNTHETIC)
