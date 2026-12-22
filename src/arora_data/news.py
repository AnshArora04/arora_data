"""New York Times articles, each with its NYT tags and the tickers that it names. Source: The New York Times, via the
NYT APIs (developer.nytimes.com), via news.articles, news.article_keywords and news.article_tickers. The terms of the
NYT APIs do not allow publishing the data: internal use only.

One function gives the three tables: a tag or a ticker row has no use without its article, and each article comes
with its tags and tickers (6,319 articles, thus the joins are cheap). There is no tag filter: the ticker filter and the
date filter are the two filters.

The tables on 2026-12-19: 6,319 articles from 2 NYT APIs (api_origin). The main repo reads the two APIs each day.
- "topstories": 2,170 articles from 2026-06-18, each with its publication time. They come from 2 section fronts only
  (business and technology), not from all the sections of the NYT.
- "mostpopular": 4,149 articles, the most read articles of each day, thus some are old (52 before 2026, the first of
  2001-11-11). This API gives a date only: the table stores it as 00:00 UTC, that is 19:00 US/Eastern of the day
  before. pub_date is the stored time, and start and end are US/Eastern dates, thus a "mostpopular" article comes one
  day early (a finding for Coverage).
- From 2026-06-27 to 2026-07-13, 13 days have no "topstories" article and 11 days have no "mostpopular" article: the
  job was new. From 2026-07-14 each day has articles (Coverage proof of 2026-12-20, G3).

The functions give the rows as the tables store them, with these rules:
- uri is the NYT id of the article ("nyt://article/..."). web_url is its page at www.nytimes.com.
- These columns are NULL in all the rows on 2026-12-19: print_headline, snippet, lead_paragraph, news_desk,
  type_of_material, word_count, and rank of the tags and the tickers. kicker is NULL in 5,993 rows.
- section_name has 2 forms: "topstories" gives a slug ("us", "business"), "mostpopular" gives a name ("U.S.").
- keywords are the NYT tags of the article: kind is "subject", "person", "organization" or "location". 77,560 tags;
  58 articles have none.
- tickers are the tickers that the main repo found in the organization tags: 1,297 links of 194 tickers in 984
  articles. match_type is "exact" (1,235, confidence 1) or "fuzzy" (62, confidence 0.85 to 1). A fuzzy match can be
  wrong (a company with a similar name).
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

from arora_data import _readers
from arora_data.catalog import _Row
from arora_data.dates import today_et

_TICKER_SQL = "SELECT EXISTS (SELECT 1 FROM news.article_tickers WHERE ticker = $1) AS found"

# The start and ticker filters are off when their parameter is NULL. A date compares as 00:00 US/Eastern, the time zone
# of the session. The tags and the tickers come as JSON text: the numbers stay exact with parse_float=Decimal.
_ARTICLES_SQL = """
SELECT a.uri, a.pub_date, a.headline, a.print_headline, a.kicker, a.abstract, a.snippet, a.lead_paragraph, a.byline,
       a.updated_date, a.news_desk, a.section_name, a.subsection_name, a.document_type, a.type_of_material,
       a.word_count, a.web_url, a.image_url, a.api_origin,
       (SELECT coalesce(json_agg(json_build_object('kind', k.kind, 'value', k.value, 'rank', k.rank)
                                 ORDER BY k.kind, k.value), '[]')::text
          FROM news.article_keywords k WHERE k.article_uri = a.uri) AS keywords,
       (SELECT coalesce(json_agg(json_build_object('ticker', t.ticker, 'org_name', t.org_name, 'rank', t.rank,
                                                   'match_type', t.match_type, 'confidence', t.confidence)
                                 ORDER BY t.ticker), '[]')::text
          FROM news.article_tickers t WHERE t.article_uri = a.uri) AS tickers
  FROM news.articles a
 WHERE ($1::date IS NULL OR a.pub_date >= $1::date) AND a.pub_date < $2::date + 1
   AND ($3::text IS NULL OR EXISTS (SELECT 1 FROM news.article_tickers t WHERE t.article_uri = a.uri AND t.ticker = $3))
 ORDER BY a.pub_date, a.uri
"""


class NewsKeyword(_Row):
    """One NYT tag of one article."""

    kind: str
    value: str
    rank: int | None


class NewsTicker(_Row):
    """One ticker that one article names, with the organization tag that gave it."""

    ticker: str
    org_name: str
    rank: int | None
    match_type: str
    confidence: Decimal | None


class Article(_Row):
    """One NYT article, with its tags and the tickers that it names."""

    uri: str
    pub_date: dt.datetime
    headline: str
    print_headline: str | None
    kicker: str | None
    abstract: str | None
    snippet: str | None
    lead_paragraph: str | None
    byline: str | None
    updated_date: dt.datetime | None
    news_desk: str | None
    section_name: str | None
    subsection_name: str | None
    document_type: str | None
    type_of_material: str | None
    word_count: int | None
    web_url: str
    image_url: str | None
    api_origin: str
    keywords: list[NewsKeyword]
    tickers: list[NewsTicker]


async def _has_ticker(ticker: str) -> bool:
    return (await _readers._read(_TICKER_SQL, ticker))[0]["found"]


async def _articles(start: dt.date | None, end: dt.date, ticker: str | None) -> list[dict]:
    return await _readers._read(_ARTICLES_SQL, start, end, ticker)


async def news(start: dt.date | None = None, end: dt.date | None = None, ticker: str | None = None) -> list[Article]:
    """The NYT articles published from start (default: the first article) to end (default: today in US/Eastern), both
    US/Eastern dates, oldest first, each with its tags and tickers. Source: The New York Times.

    ticker (for example "NVDA"; "BRK.B" is "BRK-B") keeps only the articles that name that ticker. An unknown ticker,
    or a start after the end, raises ValueError.
    """
    end = end or today_et()
    if start is not None:
        _readers._check_range(start, end)
    if ticker is not None:
        key = _readers._ticker(ticker)
        if not key or not await _has_ticker(key):
            raise ValueError(f"{ticker!r} is not a ticker of a stored article")
        ticker = key
    rows = await _articles(start, end, ticker)
    return [Article(**{**r, "keywords": json.loads(r["keywords"]),
                       "tickers": json.loads(r["tickers"], parse_float=Decimal)}) for r in rows]
