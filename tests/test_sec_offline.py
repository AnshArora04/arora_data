"""_sec: the SEC layer of the on-call functions. One test for each access rule (T1-T9 of
reports/functions_onDemand_2026-12-18/PLAN.md, section 2), the disk cache, and the submissions JSON reader (U1-U3).
The transport is faked: no test sends a call to SEC. The _fetch test uses a local HTTP server on 127.0.0.1.
The submissions fixtures are real SEC files of Apple (CIK 0000320193, saved 2026-12-05), with fewer rows."""
import asyncio
import datetime as dt
import gzip
import http.client
import http.server
import json
import socket
import threading
import time
import urllib.error
from collections.abc import Callable
from pathlib import Path

import pytest

from arora_data import _sec
from conftest import UA

FIXTURES = Path(__file__).parent / "fixtures" / "sec"
DOC = "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
TOP = "https://data.sec.gov/submissions/CIK0000320193.json"
PAGE = "https://data.sec.gov/submissions/CIK0000320193-submissions-001.json"


def get(url: str, parse: Callable[[bytes], object] = bytes, version: str | None = None):
    return asyncio.run(_sec.get(url, parse, version))


# ---- T1 User-Agent ----

@pytest.mark.parametrize("value", [None, "", "Test Person", "test@example.com", "Test Person test@example.com\r\nX-Other: 1",
                                   "\u0141ukasz Test test@example.com"])
def test_t1_a_missing_or_bad_user_agent_sends_no_call(sec, monkeypatch, value):
    if value is None:
        monkeypatch.delenv(_sec.UA_ENV)
    else:
        monkeypatch.setenv(_sec.UA_ENV, value)
    with pytest.raises(_sec.SecConfigError, match="ARORA_SEC_USER_AGENT"):
        get(DOC)
    assert sec.calls == []


def test_t1_the_user_agent_of_the_env_var_goes_with_each_call(sec):
    assert get(DOC) == DOC.encode()
    assert sec.calls == [(DOC, UA)]


# ---- T2 hosts ----

@pytest.mark.parametrize("url", [
    "http://www.sec.gov/Archives/edgar/data/320193/x.htm",
    "https://www.example.com/Archives/edgar/data/320193/x.htm",
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany",
    "https://data.sec.gov/api/other/CIK0000320193.json",
    "https://www.sec.gov/Archives/edgar/data/320193/../../../../etc/passwd",
    "https://www.sec.gov/Archives/edgar/data/320193/./x.htm",
    "https://www.sec.gov/Archives/edgar/data/320193/x.htm?a=1",
    "https://www.sec.gov.example.com/Archives/edgar/data/320193/x.htm",
])
def test_t2_a_url_outside_the_sec_roots_raises_before_a_call(sec, url):
    with pytest.raises(ValueError, match="T2"):
        get(url)
    assert sec.calls == []


@pytest.mark.parametrize("url", [DOC, FACTS, TOP, PAGE])
def test_t2_the_3_sec_roots_are_permitted(sec, url):
    assert get(url) == url.encode()


# ---- T3 redirects ----

def test_t3_a_redirect_raises_and_is_not_followed(sec):
    sec.answers[DOC] = [(301, {"location": DOC.replace("320193", "0000320193")}, b"")]
    with pytest.raises(_sec.SecError, match="T3"):
        get(DOC)
    assert len(sec.calls) == 1


_HITS: list[str] = []


class _Server(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (the name that http.server calls)
        if self.path == "/moved":
            self.send_response(301)
            self.send_header("Location", "/target")
            self.end_headers()
            return
        body = gzip.compress(b"target") if self.path == "/gzip" else b"target"
        self.send_response(200 if self.path in ("/target", "/gzip") else 404)
        if self.path == "/gzip":
            self.send_header("Content-Encoding", "gzip")
        self.send_header("X-User-Agent", self.headers["User-Agent"])
        self.end_headers()
        self.wfile.write(body)
        _HITS.append(self.path)

    def log_message(self, format, *args):  # noqa: A002 (the name of the base method)
        pass


def test_fetch_gives_a_redirect_as_its_status_and_sends_the_user_agent():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Server)
    _HITS.clear()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, _, body = _sec._fetch(f"{base}/moved", UA)
        assert (status, body, _HITS) == (301, b"", [])
        status, headers, body = _sec._fetch(f"{base}/gzip", UA)
        assert (status, headers["content-encoding"], gzip.decompress(body)) == (200, "gzip", b"target")
        assert headers["x-user-agent"] == UA
        assert _sec._fetch(f"{base}/none", UA)[0] == 404
    finally:
        server.shutdown()
        server.server_close()


# ---- T4 rate and open calls ----

def test_t4_one_call_slot_each_tenth_of_a_second(monkeypatch):
    monkeypatch.setattr(_sec, "_clock", lambda: 100.0)
    monkeypatch.setattr(_sec._gate, "next", 0.0)
    waits = [_sec._slot() for _ in range(11)]
    assert waits == pytest.approx([n / 10 for n in range(11)])  # the 11th call starts 1.0 s after the first


def test_t4_get_waits_for_its_slot(sec, monkeypatch):
    monkeypatch.setattr(_sec, "_clock", lambda: 100.0)
    for n in range(3):
        get(f"{DOC}{n}")
    assert sec.waits == pytest.approx([0.0, 0.1, 0.2])


def test_t4_calls_that_wait_for_an_open_call_do_not_start_together(sec, monkeypatch):
    """Real clock: 4 slow calls hold the 4 open calls; the calls behind them must still start 1/10 s apart."""
    monkeypatch.setattr(_sec, "_slot_sleep", time.sleep)
    starts: list[float] = []

    def fetch(url, user_agent):
        starts.append(time.monotonic())
        time.sleep(1.0 if len(starts) <= 4 else 0.02)
        return 200, {}, b"x"

    monkeypatch.setattr(_sec, "_fetch", fetch)

    async def many():
        await asyncio.gather(*(_sec.get(f"{DOC}{n}", bytes) for n in range(25)))

    asyncio.run(many())
    starts.sort()
    assert min(b - a for a, b in zip(starts, starts[10:], strict=False)) >= 0.95  # never 11 starts in 1 s


def test_t4_at_most_4_calls_are_open_at_one_time(sec, monkeypatch):
    lock, now, most = threading.Lock(), [0], [0]

    def slow(url, user_agent):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.2)
        with lock:
            now[0] -= 1
        return 200, {}, b"x"

    monkeypatch.setattr(_sec, "_fetch", slow)

    async def many():
        await asyncio.gather(*(_sec.get(f"{DOC}{n}", bytes) for n in range(8)))

    asyncio.run(many())
    assert most[0] == 4


# ---- T5 429, 500, 502, 503 and 504, T9 timeout ----

def test_t5_429_and_503_are_tried_again_with_retry_after_else_the_backoff(sec):
    sec.answers[DOC] = [(429, {"retry-after": "7"}, b""), (503, {}, b""), (200, {}, b"ok")]
    assert get(DOC) == b"ok"
    assert len(sec.calls) == 3
    assert [w for w in sec.waits if w >= 1] == [7, 2]


def test_t5_after_4_tries_raises(sec):
    sec.answers[DOC] = [(503, {}, b"")] * 5
    with pytest.raises(_sec.SecUnavailable, match="T5"):
        get(DOC)
    assert len(sec.calls) == 4
    assert [w for w in sec.waits if w >= 1] == [1, 2, 4]


@pytest.mark.parametrize("status", [500, 502, 504])
def test_t5_a_server_error_is_tried_again_then_raises(sec, status):
    """The 2026-12-19 pilot: one HTTP 502 among 2,642 calls stopped the call."""
    sec.answers[DOC] = [(status, {}, b""), (200, {}, b"ok")]
    assert get(DOC) == b"ok"
    sec.answers[FACTS] = [(status, {}, b"")] * 4
    with pytest.raises(_sec.SecUnavailable, match="T5"):
        get(FACTS)
    assert len(sec.calls) == 6
    assert [w for w in sec.waits if w >= 1] == [1, 1, 2, 4]


def test_t9_a_timeout_is_tried_again(sec):
    sec.answers[DOC] = [TimeoutError("timed out"), (200, {}, b"ok")]
    assert get(DOC) == b"ok"
    assert len(sec.calls) == 2


@pytest.mark.parametrize("error", [ConnectionResetError(54, "reset"), http.client.RemoteDisconnected("closed"),
                                   urllib.error.URLError(socket.gaierror(8, "no such host"))])
def test_t9_a_network_error_is_tried_again_with_the_backoff_then_raises(sec, error):
    sec.answers[DOC] = [error, (200, {}, b"ok")]
    assert get(DOC) == b"ok"
    sec.answers[FACTS] = [error] * 4
    with pytest.raises(_sec.SecUnavailable, match="T9") as raised:
        get(FACTS)
    assert raised.value.__cause__ is error
    assert len(sec.calls) == 6
    assert [w for w in sec.waits if w >= 1] == [1, 1, 2, 4]


def test_t5_the_last_try_gives_the_rule_id(sec):
    sec.answers[DOC] = [ConnectionResetError(54, "reset"), (503, {}, b""), (503, {}, b""), (503, {}, b"")]
    with pytest.raises(_sec.SecUnavailable, match="T5"):
        get(DOC)


# ---- T6 403, T7 404 ----

def test_t6_after_a_403_no_more_calls_in_the_process(sec):
    sec.answers[DOC] = [(403, {}, b"")]
    with pytest.raises(_sec.SecBlocked, match="T6"):
        get(DOC)
    with pytest.raises(_sec.SecBlocked, match="wait 10 minutes"):
        get(FACTS)
    assert len(sec.calls) == 1


def test_t6_no_call_starts_after_a_403_also_for_calls_that_wait(sec, monkeypatch):
    """20 calls at once: the first gets a 403 after 0.1 s, while 3 others are open. No call starts after the 403."""
    blocked_at_start: list[bool] = []

    def fetch(url, user_agent):
        blocked_at_start.append(_sec._gate.blocked is not None)
        time.sleep(0.1 if url == f"{DOC}0" else 0.3)
        return (403, {}, b"") if url == f"{DOC}0" else (200, {}, b"x")

    monkeypatch.setattr(_sec, "_fetch", fetch)

    async def many():
        return await asyncio.gather(*(_sec.get(f"{DOC}{n}", bytes) for n in range(20)), return_exceptions=True)

    results = asyncio.run(many())
    assert blocked_at_start == [False] * 4  # the 403 call and the 3 open calls; none of the 16 that waited
    assert sum(isinstance(r, _sec.SecBlocked) for r in results) == 17


def test_t7_a_404_raises_not_found(sec):
    sec.answers[FACTS] = [(404, {}, b"")]
    with pytest.raises(_sec.SecNotFound, match="T7"):
        get(FACTS)


def test_another_status_raises_with_the_status(sec):
    sec.answers[DOC] = [(501, {}, b"")]
    with pytest.raises(_sec.SecError, match="HTTP 501"):
        get(DOC)
    assert len(sec.calls) == 1


# ---- T8 body, and the cache ----

def test_t8_a_gzip_body_is_decompressed_and_cached_as_sent(sec, tmp_path):
    wire = gzip.compress(b"<html>10-K</html>")
    sec.answers[DOC] = [(200, {"content-encoding": "gzip"}, wire)]
    assert get(DOC) == b"<html>10-K</html>"
    path = tmp_path / "cache" / "www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm.gz"
    assert path.read_bytes() == wire


def test_t8_an_empty_body_raises_and_is_not_cached(sec, tmp_path):
    sec.answers[DOC] = [(200, {}, b"")]
    with pytest.raises(_sec.SecError, match="T8"):
        get(DOC)
    assert not (tmp_path / "cache").exists()


def test_t8_a_body_that_the_parser_refuses_is_not_cached(sec):
    sec.answers[TOP] = [(200, {}, b"{not json"), (200, {}, b'{"a": 1}')]
    with pytest.raises(json.JSONDecodeError):
        get(TOP, json.loads)
    assert get(TOP, json.loads) == {"a": 1}
    assert get(TOP, json.loads) == {"a": 1}
    assert len(sec.calls) == 2


def test_an_archives_file_is_final_one_call_only(sec):
    assert get(DOC) == get(DOC) == DOC.encode()
    assert len(sec.calls) == 1


def test_a_new_version_replaces_the_old_file(sec, tmp_path):
    get(FACTS, version="0000320193-26-000026")
    get(FACTS, version="0000320193-26-000026")
    get(FACTS, version="0000320193-27-000001")
    folder = tmp_path / "cache" / "data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
    assert [p.name for p in folder.iterdir()] == ["0000320193-27-000001.gz"]
    assert len(sec.calls) == 2


def test_cache_dir_order(monkeypatch, tmp_path):
    monkeypatch.setenv(_sec.CACHE_ENV, str(tmp_path / "own"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert _sec.cache_dir() == tmp_path / "own"
    monkeypatch.delenv(_sec.CACHE_ENV)
    assert _sec.cache_dir() == tmp_path / "xdg" / "arora_data" / "sec"
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert _sec.cache_dir() == tmp_path / "home" / ".cache" / "arora_data" / "sec"


def test_sec_cache_info_and_clear_sec_cache(sec, tmp_path):
    get(DOC)
    get(FACTS, version="0000320193-26-000026")
    info = _sec.sec_cache_info()
    assert (info.path, info.files) == (str(tmp_path / "cache"), 2)
    assert info.bytes == sum(p.stat().st_size for p in (tmp_path / "cache").rglob("*.gz"))
    _sec.clear_sec_cache()
    assert not (tmp_path / "cache").exists()
    assert _sec.sec_cache_info().files == 0
    _sec.clear_sec_cache()  # no folder: no error


# ---- the submissions JSON reader ----

@pytest.fixture
def submissions(sec, monkeypatch):
    for url in (TOP, PAGE):
        sec.answers[url] = [(200, {}, (FIXTURES / url.rsplit("/", 1)[1]).read_bytes())]
    monkeypatch.setattr(_sec, "today_et", lambda: dt.date(2026, 12, 18))
    return sec


def index(start, end, forms=None, cik="320193"):
    return asyncio.run(_sec.filing_index(cik, start, end, forms))


def test_index_of_the_recent_block_reads_1_file(submissions, tmp_path):
    rows = index(dt.date(2026, 1, 1), dt.date(2026, 12, 31), frozenset({"144", "SCHEDULE 13G", "SCHEDULE 13G/A"}))
    assert [(r.form, r.filed_date, r.accession_number) for r in rows] == [
        ("SCHEDULE 13G/A", dt.date(2026, 3, 26), "0000102909-26-000630"),
        ("SCHEDULE 13G", dt.date(2026, 4, 29), "0002100119-26-000139"),
        ("144", dt.date(2026, 11, 25), "0001950047-26-011519"),
        ("144", dt.date(2026, 11, 27), "0001950047-26-011560")]
    assert rows[-1].url == ("https://www.sec.gov/Archives/edgar/data/320193/000195004726011560/"
                            "xsl144X01/primary_doc.xml")
    assert rows[-1].cik == "0000320193"
    assert rows[0].report_date is None  # SEC gives "" for a 13G and a 144
    assert [c[0] for c in submissions.calls] == [TOP]
    assert (tmp_path / "cache" / "data.sec.gov/submissions/CIK0000320193.json/2026-12-18.gz").exists()


def test_index_starts_at_start(submissions):
    rows = index(dt.date(2026, 6, 1), dt.date(2026, 12, 31))
    assert [r.filed_date.isoformat() for r in rows] == [
        "2026-09-01", "2026-11-03", "2026-11-09", "2026-11-25", "2026-11-25", "2026-11-27", "2026-11-30", "2026-12-03"]


def test_index_reads_an_older_page_only_when_its_dates_meet_the_range(submissions):
    rows = index(dt.date(2014, 1, 1), dt.date(2015, 12, 31))
    assert [c[0] for c in submissions.calls] == [TOP, PAGE]
    assert [(r.form, r.filed_date) for r in rows] == [
        ("10-K", dt.date(2014, 10, 27)), ("SC 13G", dt.date(2015, 2, 10)), ("3", dt.date(2015, 10, 2)),
        ("4", dt.date(2015, 10, 7)), ("4", dt.date(2015, 10, 7))]
    assert (rows[0].report_date, rows[1].report_date) == (dt.date(2014, 9, 27), None)


def test_index_is_kept_for_the_day_and_read_again_the_next_day(submissions, monkeypatch):
    index(dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    index(dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    assert len(submissions.calls) == 1
    submissions.answers[TOP] = [(200, {}, (FIXTURES / "CIK0000320193.json").read_bytes())]
    monkeypatch.setattr(_sec, "today_et", lambda: dt.date(2026, 12, 19))
    index(dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    assert len(submissions.calls) == 2


def _changed(monkeypatch, sec, change):
    data = json.loads((FIXTURES / "CIK0000320193.json").read_bytes())
    change(data)
    sec.answers[TOP] = [(200, {}, json.dumps(data).encode())]
    monkeypatch.setattr(_sec, "today_et", lambda: dt.date(2026, 12, 18))


def test_u1_columns_of_different_lengths_raise(sec, monkeypatch):
    _changed(monkeypatch, sec, lambda d: d["filings"]["recent"]["form"].pop())
    with pytest.raises(ValueError, match="U1"):
        index(dt.date(2026, 1, 1), dt.date(2026, 12, 31))


@pytest.mark.parametrize("column,value", [("accessionNumber", "0001140361-26-46868"), ("filingDate", "03-DEC-2026"),
                                          ("reportDate", "2026-13-01")])
def test_u2_a_bad_accession_or_date_raises(sec, monkeypatch, column, value):
    _changed(monkeypatch, sec, lambda d: d["filings"]["recent"][column].__setitem__(0, value))
    with pytest.raises(ValueError, match="U2"):
        index(dt.date(2026, 1, 1), dt.date(2026, 12, 31))


def test_u3_another_cik_raises(sec, monkeypatch):
    _changed(monkeypatch, sec, lambda d: d.__setitem__("cik", "0000320187"))
    with pytest.raises(ValueError, match="U3"):
        index(dt.date(2026, 1, 1), dt.date(2026, 12, 31))


@pytest.mark.parametrize("name", ["CIK0000320187-submissions-001.json", "CIK0000320193-submissions-001.json.gz"])
def test_u3_a_page_of_another_cik_or_a_bad_page_name_raises_before_a_page_call(sec, monkeypatch, name):
    _changed(monkeypatch, sec, lambda d: d["filings"]["files"][0].__setitem__("name", name))
    with pytest.raises(ValueError, match="U3"):
        index(dt.date(2014, 1, 1), dt.date(2015, 12, 31))
    assert [c[0] for c in sec.calls] == [TOP]


@pytest.mark.parametrize("cik", ["", "abc", "12345678901", "３２０１９３"])
def test_a_bad_cik_raises_before_a_call(sec, cik):
    with pytest.raises(ValueError, match="CIK"):
        index(dt.date(2026, 1, 1), dt.date(2026, 12, 31), cik=cik)
    assert sec.calls == []
