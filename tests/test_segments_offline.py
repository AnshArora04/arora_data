"""revenue_segments(): the ticker and segment type checks, the read and the synthetic data of the notebook, with the
database faked."""
import asyncio
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, segments

# The ticker and the segment names are prod labels. The revenues are made up.
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "fundamentals"


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        ticker, segment_type = args
        if ticker != "AAPL":
            return []
        rows = [("geographic", "Region A", "1000.00"), ("product", "Product B", "-5.00")]
        return [{"ticker": ticker, "fiscal_year": 2026, "date": date(2026, 9, 26), "segment_type": kind,
                 "segment_name": name, "revenue": Decimal(revenue)}
                for kind, name, revenue in rows if segment_type in (None, kind)]

    monkeypatch.setattr(segments, "_read", read)
    return reads


def test_a_ticker_gives_both_segment_types_by_default_in_the_order_of_the_read(db):
    found = asyncio.run(segments.revenue_segments(" aapl "))
    assert [(r.segment_type, r.segment_name, r.revenue) for r in found] == [
        ("geographic", "Region A", Decimal("1000.00")), ("product", "Product B", Decimal("-5.00"))]
    assert db == [(segments._SQL, "AAPL", None)]


@pytest.mark.parametrize("segment_type", ["product", "geographic"])
def test_a_segment_type_reads_only_that_type(db, segment_type):
    found = asyncio.run(segments.revenue_segments("AAPL", segment_type))
    assert [r.segment_type for r in found] == [segment_type]
    assert db == [(segments._SQL, "AAPL", segment_type)]


@pytest.mark.parametrize("segment_type", ["Product", "region", ""])
def test_another_segment_type_raises_before_any_read(db, segment_type):
    message = f"segment_type must be one of product, geographic or None, not {segment_type!r}"
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        asyncio.run(segments.revenue_segments("AAPL", segment_type))
    assert db == []


@pytest.mark.parametrize(("ticker", "segment_type", "key", "text"), [
    ("MSFT", None, "MSFT", "product or geographic"), ("msft", "product", "MSFT", "product"),
    ("brk.a", None, "BRK-A", "product or geographic"),
    ("", None, None, "product or geographic"), (" ", "geographic", None, "geographic"),
    (5, None, None, "product or geographic")])
def test_a_ticker_with_no_rows_raises(db, ticker, segment_type, key, text):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored {text} revenue segments$"):
        asyncio.run(segments.revenue_segments(ticker, segment_type))
    assert db == ([(segments._SQL, key, segment_type)] if key else [])


def test_the_read_filters_by_ticker_and_type_oldest_first():
    assert " ".join(segments._SQL.split()) == (
        "SELECT ticker, fiscal_year, date, segment_type, segment_name, revenue FROM fundamentals.revenue_segments"
        " WHERE ticker = $1 AND ($2::text IS NULL OR segment_type = $2) ORDER BY fiscal_year, segment_type, segment_name")


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (segments, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_segments as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    both = asyncio.run(segments.revenue_segments("aapl"))
    product = asyncio.run(segments.revenue_segments("AAPL", "product"))
    assert [r.fiscal_year for r in both] == sorted(r.fiscal_year for r in both)
    assert {r.fiscal_year for r in both} == set(range(2016, 2026))
    assert {r.segment_type for r in both} == {"product", "geographic"}
    assert product == [r for r in both if r.segment_type == "product"] != []
    assert all(r.revenue is not None and r.revenue > 0 for r in both)
    assert asyncio.run(segments.revenue_segments("AAPL")) == both  # the same on every call
    assert asyncio.run(segments.revenue_segments("MSFT")) != both
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored product revenue segments$"):
        asyncio.run(segments.revenue_segments("ZZZZ", "product"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
