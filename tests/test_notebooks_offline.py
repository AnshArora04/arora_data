"""The FMP and ICI notebooks are saved with synthetic outputs only: the terms of FMP and ICI don't allow publishing their
data."""
import asyncio
import json
import re
import warnings
from datetime import date
from pathlib import Path

import pytest

from arora_data import _db, _readers, census, crypto, forex, fred, ici, index, sync, treasury

NOTEBOOKS = Path(__file__).resolve().parents[1] / "notebooks"
# The FMP and ICI functions are the public ones whose docstring names FMP or ICI as the source; an FMP or ICI notebook
# calls one of them (not as a method, so values.index(x) doesn't count).
RESTRICTED = ("Source: FMP", "Source: Investment Company Institute")
FMP_FUNCTIONS = sorted(n for n in dir(sync) if not n.startswith("_") and callable(getattr(sync, n))
                       and any(source in (getattr(sync, n).__doc__ or "") for source in RESTRICTED))
_CALL = re.compile(r"(?<![\w.])(" + "|".join(FMP_FUNCTIONS) + r")\(")


def code(path):
    return [c for c in json.loads(path.read_text())["cells"] if c["cell_type"] == "code"]


def fmp_notebooks(root):
    """The notebooks under root, and under root/unfinished, that call an FMP function, as paths relative to root."""
    paths = [*root.glob("*.ipynb"), *root.glob("unfinished/*.ipynb")]
    return sorted(str(p.relative_to(root)) for p in paths if _CALL.search("\n".join("".join(c["source"]) for c in code(p))))


FMP = fmp_notebooks(NOTEBOOKS)


def test_every_fmp_function_has_its_notebook_checked():
    assert FMP_FUNCTIONS, "no function's docstring names FMP: the check below would test nothing"
    assert {"ici", "ici_series", "forex"} <= set(FMP_FUNCTIONS)
    assert {f"function_{f}.ipynb" for f in FMP_FUNCTIONS if not f.endswith("_series")} <= {Path(n).name for n in FMP}


def test_an_fmp_notebook_in_unfinished_is_checked_and_other_notebooks_are_not(tmp_path):
    def notebook(path, source):
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"cells": [{"cell_type": "code", "source": [source]}]}))
    notebook(tmp_path / "unfinished" / "function_forex.ipynb", f"{FMP_FUNCTIONS[0]}('EUR', 'USD', start)")
    notebook(tmp_path / "unfinished" / "function_usda.ipynb", "usda('Corn yield', start)")
    notebook(tmp_path / "function_fred.ipynb", "fred('DGS10', start)")
    assert fmp_notebooks(tmp_path) == [str(Path("unfinished", "function_forex.ipynb"))]


def stdout(cell):
    return "".join("".join(o.get("text", "")) for o in cell.get("outputs", []) if o.get("name") == "stdout")


@pytest.mark.parametrize("name", FMP)
def test_fmp_notebook_is_saved_from_a_synthetic_run(name):
    cells = code(NOTEBOOKS / name)
    setup = [c for c in cells if "_synthetic.use()" in "".join(c["source"])]
    assert len(setup) == 1, "the setup cell that switches to synthetic data is missing"
    assert stdout(setup[0]) == "Data: synthetic\n", "saved after a real-data run: re-run without ARORA_REAL_DATA=1"
    assert cells[0] is setup[0], "the setup cell must run before any other code"
    # One fresh run from the top: a cell run on its own, without the setup cell, would read prod.
    assert [c["execution_count"] for c in cells] == list(range(1, len(cells) + 1)), "not one run from the top: re-run all"


def test_synthetic_mode_blocks_any_read_it_does_not_replace(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (forex, "_stored"), (crypto, "_symbols"), (index, "_symbols"),
                      (_readers, "_read_prices"), (_readers, "_read_values"), (ici, "_stored"), (treasury, "_rows"),
                      (sync, "list_series"), (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(NOTEBOOKS))
    import _synthetic

    _synthetic.use()
    assert asyncio.run(forex.forex("USD", "CAD", date(2026, 1, 5), date(2026, 1, 5)))[0].route == "stored"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # FRED isn't replaced, so it must not reach prod
    series = asyncio.run(ici.ici_series())
    assert len(series) == 18 and {s.dataset for s in series} == {"mmf_assets"}
    weeks = asyncio.run(ici.ici("all.total", date(2026, 1, 1), date(2026, 3, 31)))
    assert [w.date.weekday() for w in weeks] == [2] * 12  # the 12 Wednesdays of 2026-01 to 2026-03
    total = {w.date: w.value for w in weeks}
    parts = [{w.date: w.value for w in asyncio.run(ici.ici(f"{block}.{category}", date(2026, 1, 1), date(2026, 3, 31)))}
             for block in ("institutional", "retail") for category in ("tax_exempt", "government", "prime")]
    assert total == {d: sum(p[d] for p in parts) for d in total}, "the synthetic parts must add up to the total"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(census.census("VALADD", date(2020, 1, 1)))  # an indicators table other than ICI must not reach prod
