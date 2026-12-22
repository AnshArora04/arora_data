"""transcripts() and transcripts_series(): the symbol lookup, the date filter and its defaults, with the database
faked. The symbols are prod labels of 2026-12-19. The calls and their text are made up."""
import asyncio
import json
import re
from datetime import date
from pathlib import Path

import pytest

from arora_data import _db, fred, transcripts

TODAY = date(2026, 12, 19)
D1, D2, D3 = date(2025, 1, 30), date(2025, 5, 1), date(2025, 7, 31)
SYMBOLS = ["AAPL", "BF-B"]
STORED = [{"symbol": "AAPL", "fiscal_year": 2025, "fiscal_quarter": q, "call_date": d, "content": f"Q{q} text"}
          for q, d in ((1, D1), (2, D2), (3, D3))]
SERIES = [{"symbol": "AAPL", "calls": 3, "first_date": D1, "latest_date": D3},
          {"symbol": "BF-B", "calls": 1, "first_date": D2, "latest_date": D2}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored():
        reads.append("series")
        return [dict(s) for s in SERIES]

    async def has_symbol(symbol):
        reads.append(("symbol", symbol))
        return symbol in SYMBOLS

    async def calls(symbol, start, end):
        reads.append((symbol, start, end))
        return [dict(c) for c in STORED if c["symbol"] == symbol and (start is None or start <= c["call_date"])
                and c["call_date"] <= end]

    monkeypatch.setattr(transcripts, "_stored", stored)
    monkeypatch.setattr(transcripts, "_has_symbol", has_symbol)
    monkeypatch.setattr(transcripts, "_calls", calls)
    monkeypatch.setattr(transcripts, "today_et", lambda: TODAY)
    return reads


def run(*args, **kwargs):
    return asyncio.run(transcripts.transcripts(*args, **kwargs))


def test_a_symbol_gives_each_call_with_its_text_to_today(db):
    found = run("AAPL")
    assert [(c.fiscal_year, c.fiscal_quarter, c.call_date, c.content) for c in found] == [
        (2025, 1, D1, "Q1 text"), (2025, 2, D2, "Q2 text"), (2025, 3, D3, "Q3 text")]
    assert db == [("symbol", "AAPL"), ("AAPL", None, TODAY)]


def test_a_symbol_in_any_case_and_with_a_dot_is_the_stored_symbol(db):
    run(" aapl ")
    run("bf.b")
    assert db == [("symbol", "AAPL"), ("AAPL", None, TODAY), ("symbol", "BF-B"), ("BF-B", None, TODAY)]


def test_start_and_end_keep_the_calls_of_those_dates(db):
    assert [c.call_date for c in run("AAPL", D2, D2)] == [D2]
    assert db[-1] == ("AAPL", D2, D2)


@pytest.mark.parametrize("bad", ["MSFT", "", " ", 5])
def test_an_unknown_symbol_raises_before_any_read_of_calls(db, bad):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(bad))} is not a stored symbol: transcripts_series()"):
        run(bad)
    assert db == ([("symbol", bad.strip().upper())] if isinstance(bad, str) and bad.strip() else [])


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("AAPL", D3, D1)
    assert db == []


def test_transcripts_series_is_each_symbol_with_its_count_and_dates(db):
    found = asyncio.run(transcripts.transcripts_series())
    assert [s.model_dump() for s in found] == SERIES
    assert db == ["series"]


NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "transcripts" / "function_transcripts.ipynb"


def test_the_notebook_is_saved_from_one_synthetic_run_from_the_top():
    cells = [c for c in json.loads(NOTEBOOK.read_text())["cells"] if c["cell_type"] == "code"]
    assert "_synthetic.use()" in "".join(cells[0]["source"]), "the first code cell must switch to synthetic data"
    printed = "".join("".join(o.get("text", "")) for o in cells[0]["outputs"] if o.get("name") == "stdout")
    assert printed == "Data: synthetic\n", "saved after a real-data run: re-run without ARORA_REAL_DATA=1"
    assert [c["execution_count"] for c in cells] == list(range(1, len(cells) + 1)), "not one run from the top"


def test_synthetic_mode_gives_made_up_calls_and_blocks_any_other_read(monkeypatch):
    for attr in ("_stored", "_has_symbol", "_calls"):
        monkeypatch.setattr(transcripts, attr, getattr(transcripts, attr))
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(NOTEBOOK.parent))
    import _synthetic_transcripts  # pyright: ignore[reportMissingImports] (the notebook folder is on sys.path)

    _synthetic_transcripts.use()
    calls = run("bf.b", date(2025, 1, 1), date(2025, 12, 31))
    assert [(c.fiscal_year, c.fiscal_quarter) for c in calls] == [(2024, 4), (2025, 1), (2025, 2), (2025, 3)]
    assert all("synthetic" in c.content for c in calls)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))
