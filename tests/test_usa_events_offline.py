"""usa_events() and usa_events_series(): the provider and ticker lookup, the date filter and its defaults, and the
payload opt-in, with the database faked."""
import asyncio
import re
from datetime import date

import pytest

from arora_data import usa_events

# The feeds and the ticker are prod labels of 2026-12-05. The events are made up.
TODAY = date(2026, 12, 5)
D1, D2, D3 = date(2026, 1, 5), date(2026, 2, 2), date(2026, 3, 2)
FEEDS = [{"provider": "fda", "dataset": "drug_enforcement", "events": 2, "first_date": D1, "latest_date": D2},
         {"provider": "nhtsa", "dataset": "vehicle_recalls", "events": 1, "first_date": D3, "latest_date": D3},
         {"provider": "sec", "dataset": "press_releases", "events": 1, "first_date": D2, "latest_date": D2}]
TICKERS = ["F", "BRK-B"]


def event(provider, dataset, uid, on, tickers=()):
    return {"provider": provider, "dataset": dataset, "event_uid": uid, "event_date": on, "event_type": "recall",
            "title": f"title {uid}", "summary": None, "url": None, "tickers": list(tickers),
            "payload": f'{{"id": "{uid}", "amount": "1.10"}}'}


STORED = [event("fda", "drug_enforcement", "D-1", D1), event("fda", "drug_enforcement", "D-2", D2),
          event("sec", "press_releases", "S-1", D2), event("nhtsa", "vehicle_recalls", "N-1", D3, ["F"])]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored():
        reads.append("feeds")
        return [dict(f) for f in FEEDS]

    async def has_ticker(ticker):
        reads.append(("ticker", ticker))
        return ticker in TICKERS

    async def rows(provider, start, end, ticker, payload):
        reads.append((provider, start, end, ticker, payload))
        found = [dict(e) for e in STORED if provider in (None, e["provider"])
                 and (start is None or start <= e["event_date"]) and e["event_date"] <= end
                 and ticker in (None, *e["tickers"])]
        return [{**e, "payload": e["payload"] if payload else None} for e in found]

    monkeypatch.setattr(usa_events, "_stored", stored)
    monkeypatch.setattr(usa_events, "_has_ticker", has_ticker)
    monkeypatch.setattr(usa_events, "_events", rows)
    monkeypatch.setattr(usa_events, "today_et", lambda: TODAY)
    return reads


def run(**kwargs):
    return asyncio.run(usa_events.usa_events(**kwargs))


def test_no_filter_gives_every_event_to_today_with_no_payload(db):
    found = run()
    assert [e.event_uid for e in found] == ["D-1", "D-2", "S-1", "N-1"]
    assert all(e.payload is None for e in found)
    assert db == [(None, None, TODAY, None, False)]


def test_a_provider_in_any_case_and_spacing_keeps_its_events(db):
    assert [e.event_uid for e in run(provider=" FDA ")] == ["D-1", "D-2"]
    assert db == ["feeds", ("fda", None, TODAY, None, False)]


def test_start_and_end_keep_the_events_of_those_dates(db):
    assert [e.event_uid for e in run(start=D2, end=D2)] == ["D-2", "S-1"]
    assert db[-1] == (None, D2, D2, None, False)


def test_a_ticker_in_any_case_and_with_a_dot_keeps_the_events_that_name_it(db):
    found = run(ticker=" f ")
    assert [(e.event_uid, e.tickers) for e in found] == [("N-1", ["F"])]
    assert db == [("ticker", "F"), (None, None, TODAY, "F", False)]
    run(ticker="brk.b")
    assert db[-2] == ("ticker", "BRK-B")


def test_payload_true_gives_the_source_record_as_a_dict_with_its_strings(db):
    found = run(provider="sec", payload=True)
    assert [e.payload for e in found] == [{"id": "S-1", "amount": "1.10"}]
    assert db[-1] == ("sec", None, TODAY, None, True)


@pytest.mark.parametrize("bad", ["cftc", "", 5])
def test_an_unknown_provider_raises_before_any_read_of_events(db, bad):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(bad))} is not a stored provider: use one of fda, nhtsa, "
                                         "sec$"):
        run(provider=bad)
    assert db == ["feeds"]


@pytest.mark.parametrize("bad", ["TSLAX", "", 5])
def test_an_unknown_ticker_raises_before_any_read_of_events(db, bad):
    with pytest.raises(ValueError, match="is not a ticker of a stored event"):
        run(ticker=bad)
    assert db == ([("ticker", bad.strip().upper())] if isinstance(bad, str) else [])


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run(start=D3, end=D1)
    assert db == []


def test_events_series_is_each_feed_with_its_count_and_dates(db):
    found = asyncio.run(usa_events.usa_events_series())
    assert [(s.provider, s.dataset, s.events, s.first_date, s.latest_date) for s in found] == [
        tuple(f.values()) for f in FEEDS]
