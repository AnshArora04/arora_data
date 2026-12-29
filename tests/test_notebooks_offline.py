"""The FMP and ICI notebooks are saved with synthetic outputs only: the terms of FMP and ICI don't allow publishing their
data. The FRED notebook is saved with synthetic values for the 27 copyrighted FRED series, and real public-domain ones.
The sovereign_rating and sovereign_spread notebooks are saved with synthetic Moody's ratings and PRS scores."""
import asyncio
import json
import pkgutil
import re
import warnings
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

import arora_data
from arora_data import _damodaran, _db, _readers, usa_census, crypto, forex, fred, usa_ici, index, sync, usa_treasury
from arora_data.fred import FredSeries

NOTEBOOKS = Path(__file__).resolve().parents[1] / "notebooks"
# The FMP and ICI functions are the public ones whose docstring names FMP or ICI as the source; an FMP or ICI notebook
# calls one of them.
RESTRICTED = ("Source: FMP", "Source: Investment Company Institute", "Source: The New York Times")
FMP_FUNCTIONS = sorted(n for n in dir(sync) if not n.startswith("_") and callable(getattr(sync, n))
                       and any(source in (getattr(sync, n).__doc__ or "") for source in RESTRICTED))
_MODULES = "|".join(m.name for m in pkgutil.iter_modules(arora_data.__path__))


def calls(*names):
    """A call of one of names: bare, or after an arora_data module (sync.fred(, arora_data.sync.fred(, fred.fred().
    A method of a value is not a call of the function: values.index(x) doesn't count."""
    return re.compile(rf"(?<![\w.])(?:(?:arora_data\.)?(?:{_MODULES})\.)?({'|'.join(names)})\(")


_CALL = calls(*FMP_FUNCTIONS)


def code(path):
    return [c for c in json.loads(path.read_text())["cells"] if c["cell_type"] == "code"]


def fmp_notebooks(root, call=_CALL):
    """The notebooks under root and root/unfinished (any depth) that call an FMP function (or call), relative to root."""
    paths = [*root.glob("*.ipynb"), *root.glob("unfinished/**/*.ipynb")]
    return sorted(str(p.relative_to(root)) for p in paths if call.search("\n".join("".join(c["source"]) for c in code(p))))


FMP = fmp_notebooks(NOTEBOOKS)
FRED = fmp_notebooks(NOTEBOOKS, calls("fred"))
DAMODARAN = fmp_notebooks(NOTEBOOKS, calls("sovereign_rating"))  # the spread notebook calls it too


def test_every_fmp_function_has_its_notebook_checked():
    assert FMP_FUNCTIONS, "no function's docstring names FMP: the check below would test nothing"
    assert {"usa_ici", "usa_ici_series", "forex"} <= set(FMP_FUNCTIONS)
    assert {f"function_{f}.ipynb" for f in FMP_FUNCTIONS if not f.endswith("_series")} <= {Path(n).name for n in FMP}


def test_no_text_has_an_open_placeholder():
    """<N> and <DATE> stand for a count that is not known yet: a text with one must not be public."""
    root = NOTEBOOKS.parent
    paths = [root / "README.md", *root.glob("src/**/*.py"), *NOTEBOOKS.glob("**/*.ipynb"), *NOTEBOOKS.glob("**/*.md")]
    assert [str(p.relative_to(root)) for p in paths if re.search(r"<(N|DATE)>", p.read_text())] == []


def test_an_fmp_notebook_in_unfinished_is_checked_and_other_notebooks_are_not(tmp_path):
    def notebook(path, source):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"cells": [{"cell_type": "code", "source": [source]}]}))
    notebook(tmp_path / "unfinished" / "function_forex.ipynb", f"{FMP_FUNCTIONS[0]}('EUR', 'USD', start)")
    notebook(tmp_path / "unfinished" / "indicators" / "function_usa_ici.ipynb", "usa_ici('all.total', start)")
    notebook(tmp_path / "unfinished" / "indicators" / "function_usa_usda.ipynb", "usa_usda('Corn yield', start)")
    notebook(tmp_path / "function_fred.ipynb", "fred('DGS10', start)")
    notebook(tmp_path / "function_usa_bls.ipynb", "rows = sync.usa_bls('CUUR0000SA0', start)\nrows.index(rows[0])")
    notebook(tmp_path / "function_usa_ofr.ipynb", "arora_data.sync.forex('EUR', 'USD', start)")
    notebook(tmp_path / "function_usa_bea.ipynb", "sync.fred('DFF', start)")
    assert fmp_notebooks(tmp_path) == [str(Path("function_usa_ofr.ipynb")), str(Path("unfinished", "function_forex.ipynb")),
                                       str(Path("unfinished", "indicators", "function_usa_ici.ipynb"))]
    assert fmp_notebooks(tmp_path, calls("fred")) == ["function_fred.ipynb", "function_usa_bea.ipynb"]


def stdout(cell):
    return "".join("".join(o.get("text", "")) for o in cell.get("outputs", []) if o.get("name") == "stdout")


@pytest.mark.parametrize(("name", "use", "printed"), [
    *((n, "_synthetic.use()", "Data: synthetic\n") for n in FMP),
    *((n, "_synthetic.use_fred()", "Data: real, except synthetic values for the copyrighted FRED series\n") for n in FRED),
    *((n, "_synthetic.use_damodaran()", "Data: real, except synthetic Moody's ratings and PRS scores\n") for n in DAMODARAN)])
def test_fmp_notebook_is_saved_from_a_synthetic_run(name, use, printed):
    assert FRED == ["function_fred.ipynb"]
    assert DAMODARAN == ["function_sovereign_rating.ipynb", "function_sovereign_spread.ipynb"]
    cells = code(NOTEBOOKS / name)
    setup = [c for c in cells if use in "".join(c["source"])]
    assert len(setup) == 1, "the setup cell that switches to synthetic data is missing"
    assert stdout(setup[0]) == printed, "saved after a real-data run: re-run without ARORA_REAL_DATA=1"
    assert cells[0] is setup[0], "the setup cell must run before any other code"
    # One fresh run from the top: a cell run on its own, without the setup cell, would read prod.
    assert [c["execution_count"] for c in cells] == list(range(1, len(cells) + 1)), "not one run from the top: re-run all"


def test_synthetic_mode_blocks_any_read_it_does_not_replace(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (forex, "_stored"), (crypto, "_symbols"), (index, "_symbols"),
                      (_readers, "_read_prices"), (_readers, "_read_values"), (usa_ici, "_stored"), (usa_treasury, "_rows"),
                      (sync, "list_series"), (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(NOTEBOOKS))
    import _synthetic

    _synthetic.use()
    assert asyncio.run(forex.forex("USD", "CAD", date(2026, 1, 5), date(2026, 1, 5)))[0].route == "stored"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # FRED isn't replaced, so it must not reach prod
    series = asyncio.run(usa_ici.usa_ici_series())
    assert len(series) == 18 and {s.dataset for s in series} == {"mmf_assets"}
    weeks = asyncio.run(usa_ici.usa_ici("all.total", date(2026, 1, 1), date(2026, 3, 31)))
    assert [w.date.weekday() for w in weeks] == [2] * 12  # the 12 Wednesdays of 2026-01 to 2026-03
    total = {w.date: w.value for w in weeks}
    parts = [{w.date: w.value for w in asyncio.run(usa_ici.usa_ici(f"{block}.{category}", date(2026, 1, 1), date(2026, 3, 31)))}
             for block in ("institutional", "retail") for category in ("tax_exempt", "government", "prime")]
    assert total == {d: sum(p[d] for p in parts) for d in total}, "the synthetic parts must add up to the total"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_census.usa_census("VALADD", date(2020, 1, 1)))  # an indicators table other than ICI must not reach prod


def test_fred_mode_makes_up_usrec_blocks_the_other_copyrighted_series_and_reads_the_rest(monkeypatch):
    monkeypatch.setattr(_readers, "_read_values", _readers._read_values)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(NOTEBOOKS))
    import _synthetic

    real = []

    async def read_values(table, key, start, end, dataset=None):
        real.append(key)
        return [_readers.Value(date=start, value=Decimal(1), units="Percent", frequency="daily")] if key == "DFF" else []

    async def fred_series():
        return [FredSeries(series_id=s, name=s, units=None, frequency=None, category=None, first_date=None,
                           latest_date=None, stale=None) for s in ("BAA", "DFF", "USREC")]

    monkeypatch.setattr(_synthetic, "_READ_VALUES", read_values)
    monkeypatch.setattr(fred, "fred_series", fred_series)
    _synthetic.use_fred()
    months = asyncio.run(fred.fred("USREC", date(1990, 1, 1), date(2025, 12, 31)))
    assert [m.date for m in months] == [date(y, m, 1) for y in range(1990, 2026) for m in range(1, 13)]
    flags = [m.value for m in months]
    assert set(flags) == {0, 1} and 0.05 < flags.count(Decimal(1)) / len(flags) < 0.4  # recessions are a minority
    assert asyncio.run(fred.fred("DFF", date(2026, 1, 1), date(2026, 1, 2)))[0].value == 1
    assert real == ["DFF"]  # only the public-domain series reached the real read
    assert len(_synthetic.FRED_COPYRIGHTED) == 27
    for key in sorted(_synthetic.FRED_COPYRIGHTED - {"USREC"}):
        with pytest.raises(RuntimeError, match=f"^{key} is a copyrighted FRED series with no synthetic stand-in"):
            asyncio.run(_synthetic._fred_values("macro.observations", key, date(2026, 1, 1), date(2026, 1, 2)))
    with pytest.raises(RuntimeError, match="BAA is a copyrighted FRED series"):
        asyncio.run(fred.fred("baa", date(2026, 1, 1)))
    assert real == ["DFF"]


def test_damodaran_mode_makes_up_ratings_and_scores_and_keeps_his_values(monkeypatch):
    monkeypatch.setattr(_damodaran, "_fetch_rows", _damodaran._fetch_rows)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(NOTEBOOKS))
    import _synthetic

    july = date(2026, 7, 1)

    def row(code, basis, rating, score):
        return _damodaran._CountryRisk(
            edition_date=july, revision=1, entity_code=code, published_name=code, entity_type="country", region=None,
            basis=basis, moodys_rating=rating, prs_score=score, default_spread=Decimal("0.0100"), cds_spread_net=None,
            crp=Decimal("0.0150"), cds_crp=None, erp=Decimal("0.0570"), cds_erp=None)

    # JPN's and SDN's real values here equal their made-up ones: the stand-ins must still differ from them.
    real = [row("JPN", "rating", _synthetic._made_up("JPN", july)[0], None),
            row("SDN", "prs", None, _synthetic._made_up("SDN", july)[1]), row("USA", "rating", "B2", None)]

    async def fetch_rows(edition_date, revision):
        assert (edition_date, revision) == (july, 1)
        return real

    monkeypatch.setattr(_synthetic, "_FETCH_ROWS", fetch_rows)
    _synthetic.use_damodaran()
    shown = asyncio.run(_damodaran._fetch_rows(july, 1))
    assert [(s.moodys_rating in _synthetic._MOODYS, s.prs_score) for s in shown[::2]] == [(True, None)] * 2
    score = shown[1].prs_score
    assert shown[1].moodys_rating is None and score is not None and Decimal(40) <= score <= Decimal(90)
    assert [s.moodys_rating for s in shown] != [r.moodys_rating for r in real] and shown[1].prs_score != real[1].prs_score
    assert shown[0].moodys_rating != real[0].moodys_rating
    keep = {"moodys_rating", "prs_score"}
    assert [s.model_dump(exclude=keep) for s in shown] == [r.model_dump(exclude=keep) for r in real]  # his values
    assert asyncio.run(_damodaran._fetch_rows(july, 1)) == shown  # the same on every call
    made_up = [_synthetic._made_up(f"C{i:03d}", july) for i in range(200)]
    assert len({m for m, _ in made_up}) == 21 and len({s for _, s in made_up}) > 100
    april = [_synthetic._made_up(f"C{i:03d}", date(2026, 4, 1)) for i in range(200)]
    assert 0 < sum(a != m for a, m in zip(april, made_up, strict=True)) < 60  # a few change between editions
