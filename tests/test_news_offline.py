"""news(): the ticker lookup, the date filter and its defaults, and the tags and tickers of each article, with the
database faked. The tickers are prod labels of 2026-12-19. The articles are made up."""
import asyncio
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from arora_data import _db, fred, news
from arora_data.frames import to_df

TODAY = date(2026, 12, 19)
D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
TICKERS = ["NVDA", "BRK-B"]


def article(uri, on, keywords="[]", tickers="[]"):
    return {"uri": uri, "pub_date": datetime(on.year, on.month, on.day, 15, tzinfo=UTC), "headline": f"headline {uri}",
            "print_headline": None, "kicker": None, "abstract": None, "snippet": None, "lead_paragraph": None,
            "byline": "By A Writer", "updated_date": None, "news_desk": None, "section_name": "business",
            "subsection_name": None, "document_type": "Article", "type_of_material": None, "word_count": None,
            "web_url": f"https://www.nytimes.com/{uri}.html", "image_url": None, "api_origin": "topstories",
            "keywords": keywords, "tickers": tickers}


NVDA = '[{"ticker": "NVDA", "org_name": "NVIDIA Corporation", "rank": null, "match_type": "fuzzy", "confidence": 0.850}]'
TAGS = '[{"kind": "organization", "value": "NVIDIA Corporation", "rank": null}, {"kind": "subject", "value": "Chips", ' \
       '"rank": 2}]'
STORED = [article("a1", D1), article("a2", D2, TAGS, NVDA), article("a3", D3)]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def has_ticker(ticker):
        reads.append(("ticker", ticker))
        return ticker in TICKERS

    async def rows(start, end, ticker):
        reads.append((start, end, ticker))
        return [dict(a) for a in STORED if (start is None or start <= a["pub_date"].date()) and
                a["pub_date"].date() <= end and (ticker is None or ticker in a["tickers"])]

    monkeypatch.setattr(news, "_has_ticker", has_ticker)
    monkeypatch.setattr(news, "_articles", rows)
    monkeypatch.setattr(news, "today_et", lambda: TODAY)
    return reads


def run(*args, **kwargs):
    return asyncio.run(news.news(*args, **kwargs))


def test_no_filter_gives_every_article_to_today(db):
    assert [a.uri for a in run()] == ["a1", "a2", "a3"]
    assert db == [(None, TODAY, None)]


def test_start_and_end_keep_the_articles_of_those_dates(db):
    assert [a.uri for a in run(D2, D2)] == ["a2"]
    assert db == [(D2, D2, None)]


def test_each_article_has_its_tags_and_its_tickers_with_an_exact_confidence(db):
    a1, a2, _ = run()
    assert (a1.keywords, a1.tickers) == ([], [])
    assert [(k.kind, k.value, k.rank) for k in a2.keywords] == [("organization", "NVIDIA Corporation", None),
                                                                 ("subject", "Chips", 2)]
    assert [t.model_dump() for t in a2.tickers] == [{"ticker": "NVDA", "org_name": "NVIDIA Corporation", "rank": None,
                                                     "match_type": "fuzzy", "confidence": Decimal("0.850")}]
    assert str(a2.tickers[0].confidence) == "0.850"  # the digits of the table, not of a float


def test_a_ticker_in_any_case_and_with_a_dot_keeps_the_articles_that_name_it(db):
    assert [a.uri for a in run(ticker=" nvda ")] == ["a2"]
    assert db == [("ticker", "NVDA"), (None, TODAY, "NVDA")]
    assert run(ticker="brk.b") == []
    assert db[-2:] == [("ticker", "BRK-B"), (None, TODAY, "BRK-B")]


@pytest.mark.parametrize("bad", ["TSLAX", "", " ", 5])
def test_an_unknown_ticker_raises_before_any_read_of_articles(db, bad):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(bad))} is not a ticker of a stored article$"):
        run(ticker=bad)
    assert db == ([("ticker", bad.strip().upper())] if isinstance(bad, str) and bad.strip() else [])


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run(D3, D1)
    assert db == []


def test_to_df_gives_the_tickers_as_a_list_with_the_exact_confidence(db):
    df = to_df(run(), news.Article)
    assert df.columns == list(news.Article.model_fields)
    confidence = df.select("uri", "tickers").explode("tickers", empty_as_null=True).unnest("tickers")["confidence"]
    assert confidence.to_list() == [None, Decimal("0.850"), None]
    assert df.schema["keywords"] == pl.List(pl.Struct({"kind": pl.String, "value": pl.String, "rank": pl.Int64}))


def test_to_df_gives_the_model_dtypes_to_parts_with_no_value(db, monkeypatch):
    tickers = pl.List(pl.Struct({"ticker": pl.String, "org_name": pl.String, "rank": pl.Int64, "match_type": pl.String,
                                 "confidence": pl.Decimal(scale=0)}))
    keywords = pl.List(pl.Struct({"kind": pl.String, "value": pl.String, "rank": pl.Int64}))
    no_confidence = NVDA.replace("0.850", "null")
    for stored in ([], [article("a1", D1)], [article("a1", D1, tickers=no_confidence)]):
        monkeypatch.setitem(globals(), "STORED", stored)
        df = to_df(run(), news.Article)
        assert (df.schema["tickers"], df.schema["keywords"]) == (tickers, keywords)
        assert df.schema["word_count"] == pl.Int64 and df.schema["pub_date"] == pl.Datetime("us", "America/New_York")


NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "news" / "function_news.ipynb"


def test_the_notebook_is_saved_from_one_synthetic_run_from_the_top():
    cells = [c for c in json.loads(NOTEBOOK.read_text())["cells"] if c["cell_type"] == "code"]
    assert "_synthetic.use()" in "".join(cells[0]["source"]), "the first code cell must switch to synthetic data"
    printed = "".join("".join(o.get("text", "")) for o in cells[0]["outputs"] if o.get("name") == "stdout")
    assert printed == "Data: synthetic\n", "saved after a real-data run: re-run without ARORA_REAL_DATA=1"
    assert [c["execution_count"] for c in cells] == list(range(1, len(cells) + 1)), "not one run from the top"


def test_synthetic_mode_gives_made_up_articles_on_eastern_dates_and_blocks_any_other_read(monkeypatch):
    for attr in ("_has_ticker", "_articles"):
        monkeypatch.setattr(news, attr, getattr(news, attr))
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(NOTEBOOK.parent))
    import _synthetic_news  # pyright: ignore[reportMissingImports] (the notebook folder is on sys.path)

    _synthetic_news.use()
    found = run(date(2026, 12, 1), date(2026, 12, 18), ticker="NVDA")
    assert found and all("synthetic" in a.uri and "NVDA" in [t.ticker for t in a.tickers] for a in found)
    popular = [a for a in found if a.api_origin == "mostpopular"]
    assert popular and all(a.pub_date.time() == time(0) and a.pub_date.tzinfo == UTC for a in popular)
    first = popular[0].pub_date.date()
    assert popular[0].uri in {a.uri for a in run(first - timedelta(days=1), first - timedelta(days=1))}
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))
