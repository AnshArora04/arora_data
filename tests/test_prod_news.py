"""Read-only checks of news() against prod. Skipped when there is no .env."""
from datetime import date, timedelta

import pytest

from arora_data import _db, news, sync
from arora_data.dates import EASTERN

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# 6,319 articles, 77,560 tags and 1,297 tickers on 2026-12-19, thus a full read is cheap. The direct SQL is the
# reference.
def test_news_is_each_article_with_its_tags_and_tickers_oldest_first():
    columns = [c for c in news.Article.model_fields if c not in ("keywords", "tickers")]
    rows = query(f"SELECT {', '.join(columns)} FROM news.articles ORDER BY pub_date, uri")  # noqa: S608 (the names are the model fields)
    tags, linked = {}, {}
    for r in query("SELECT article_uri, kind, value, rank FROM news.article_keywords ORDER BY 1, 2, 3"):
        tags.setdefault(r["article_uri"], []).append({k: r[k] for k in ("kind", "value", "rank")})
    for r in query("SELECT article_uri, ticker, org_name, rank, match_type, confidence FROM news.article_tickers"
                   " ORDER BY 1, 2"):
        linked.setdefault(r["article_uri"], []).append({k: r[k] for k in ("ticker", "org_name", "rank", "match_type",
                                                                          "confidence")})
    served = sync._sync(news.news)(end=date(2100, 1, 1))
    assert [a.model_dump() for a in served] == [
        {**dict(r), "keywords": tags.get(r["uri"], []), "tickers": linked.get(r["uri"], [])} for r in rows]
    assert len(served) > 6000 and sum(a.tickers != [] for a in served) > 900


def test_news_dates_are_us_eastern_and_a_ticker_keeps_the_articles_that_name_it():
    day = query("SELECT uri, pub_date FROM news.articles WHERE api_origin = 'mostpopular'"
                " AND pub_date >= '2026-12-01' ORDER BY pub_date LIMIT 1")[0]
    utc_day = day["pub_date"].astimezone(EASTERN).date() + timedelta(days=1)  # 00:00 UTC is 19:00 the day before
    assert day["uri"] in {a.uri for a in sync._sync(news.news)(utc_day - timedelta(days=1), utc_day - timedelta(days=1))}
    for other in (utc_day - timedelta(days=2), utc_day):
        assert day["uri"] not in {a.uri for a in sync._sync(news.news)(other, other)}
    linked = {r["article_uri"] for r in query("SELECT article_uri FROM news.article_tickers WHERE ticker = 'NVDA'")}
    nvidia = sync._sync(news.news)(ticker=" nvda")
    assert {a.uri for a in nvidia} == linked and len(linked) > 100
    assert all("NVDA" in [t.ticker for t in a.tickers] for a in nvidia)
    with pytest.raises(ValueError, match="^'NOPE1' is not a ticker of a stored article$"):
        sync._sync(news.news)(ticker="NOPE1")
