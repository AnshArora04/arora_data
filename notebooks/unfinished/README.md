# Unfinished notebooks

This folder holds the notebooks of functions that are not finished. The function code and its tests are in the library,
but the data or the notebook is not complete. Do not use these notebooks as a reference for the data. Each notebook is
in the folder of the prod schema of its table: `indicators/` (usa_census, dbnomics and usa_ici), `panels/` (cftc_cot and
cftc_contracts), `feeds/` (usa_events), `holdings/` (usa_fund_holdings and usa_etf_holdings)
and `ownership/` (usa_institutional_holdings), `market/` (dividends,
sector_pe, sector_performance, valuation, enterprise_values, industry_pe_history and industry_performance_history),
`fundamentals/` (the statements, usa_statements_as_reported, the ratios and key metrics, financial_growth,
owner_earnings and revenue_segments), `reference/` (company_profiles, stock_peers, cusip_tickers and the other 7
reference functions), `estimates/` (consensus_estimates, earnings_surprises, grades_consensus, the 2 price target
functions and financial_ratings), `gov/` (usa_congress_trades and usa_fmp_insider_trades),
`events/` (earnings_calendar, dividends_calendar, splits_calendar and ipos_calendar), `transcripts/` (transcripts and
transcripts_series), `news/` (news) and `sec_content/` (usa_report_sections, which reads the
text of SEC filings at call time).

## The graduation rule

A function leaves this folder only when all of these conditions are true:

1. **Desired coverage.** Each gap that the Coverage report of the function lists as desired and available from the
   source is loaded in prod. The operator can drop a gap, but only in writing.
2. **Backend clean for the table.** Each open code finding in that Coverage report is fixed and merged in the main
   repo. A finding of low or info severity can also close when the operator drops it in writing.
3. **A new Coverage proof.** A new Coverage proof of the table passes after conditions 1 and 2.
4. **Notebook, docstring and tests.** The notebook runs again with 0 errors. The docstring and the tests agree with
   the new data.
5. **Reuse check** (operator, 2026-12-22). Each earlier public function and helper is checked: can the function use it,
   and should it? An amount whose currency is known gets a quote through `forex()`. A currency is never guessed. The
   reasons are in the `Reuse check:` line of the checklist. The full audit is
   `reports/functions_reuse_2026-12-22/AUDIT.md` (D1 to D5 are its decisions).
6. **Human check.** The operator reads the rerun notebook (values against the source, plots, docstring) and signs off
   in writing. Record it in the checklist as Human check: OK, operator, <date>. Only the operator can give it.
7. **Its functions are finished** (operator, 2026-12-26). A function is finished only when each `arora_data` function that
   it uses is finished. The `Reuse check:` line names the functions that it uses.

Then do these steps:

1. Move the notebook from its schema folder back to `notebooks/`.
2. Remove the UNFINISHED marks from the main README.
3. Send the commit of the move through QA.

## dbnomics() and dbnomics_series(): indicators/function_dbnomics.ipynb

Coverage report: `reports/coverage_2026-11-27/dbnomics.md`. Plan row: DBN-ADD.

The table holds 62 series and 36,602 rows. They are equal to DBnomics. But on 2026-11-27, 53 of the 62 series are
stale, because DBnomics stopped its reads of the OECD, Eurostat, the BIS and the World Bank. `dbnomics_series()`
gives a `stale` flag for each series, and `dbnomics()` gives no rows and one warning for a stale series (operator
decision of 2026-12-20, "Replace + hide"). From 2026-12-21 `dbnomics_series()` uses the shared rule of Control: stale
after the end of the period after the latest period, plus 10 business days (daily), 45 days (weekly), 90 days
(monthly), 120 days (quarterly) or 18 months (annual), and 180 days for 2 ECB series (a quarterly release about 6
months after the quarter) and 20 business days for the ECB deposit facility rate D.U2.EUR.4F.KR.DFR.LEV (a weekly
DBnomics run). On 2026-12-21 that hides 53 of the 68 series, the same 53 as the old rule.

**1. Desired coverage** (the report's gaps that DBnomics has now, ranks 1 to 6):

- [x] 1. Euro-area core HICP, year on year (ECB): 1 series, 357 values. Loaded by DBN-ADD (#323);
      `reports/coverage_2026-12-20/main_dbnomics_proof.md`.
- [x] 2. HICP, year on year, for DE, FR, IT, ES and NL (ECB): 5 series, 1,785 values. Loaded by DBN-ADD (#323).
- [ ] 3. UK CPI and UK core CPI, year on year (ONS): 2 series, 908 values.
- [ ] 4. UK unemployment rate and UK GDP, quarter on quarter (ONS): 2 series, 953 values.
- [ ] 5. Japan CPI: headline, core and core-core (Statistics Japan): 3 series, 2,046 values.
- [ ] 6. RBA cash rate target, and Australia CPI, trimmed-mean CPI and unemployment (RBA): 4 series, 5,200 values.
      This gap needs finding B first.

The report also asked for a decision on the 53 stale series: keep them with the stale flag, or move them to direct
sources. [x] Decided by the operator in writing, 2026-12-05: the 53 stale series stay in `dbnomics()` with the
stale flag. Replaced by the operator on 2026-12-20: `dbnomics()` does not serve a stale series.

**2. Backend clean** (findings of the report):

- [ ] A (high). The weekly upsert sets `ingested_at` on all the rows, thus the freshness check cannot see a stopped
      series. The check must be done for each series. 2026-12-20: partly closed, #323 added a daily stall check for
      each series (info level).
- [ ] B (medium). RBA dates are the end of the period, and RBA series have future periods with no value. The parser
      must use the start of the period.
- [ ] C (low). The parser stores each "NA" as a row with a NULL value (185 rows on 2026-11-27).
- [ ] D (low). The AMECO series mix European Commission forecasts with outturns, with no flag and no history.
- [x] E (info). The upsert writes over revised values, and the table keeps no history. Dropped by the operator in
      writing, 2026-12-05.
- [x] F (none). No row cap: the single-series fetch gives the full series.
- [ ] G (low). DBnomics has no request timeout or time budget of its own.
- [x] H (none). One date for each period: no duplicate dates.
- [x] I (info). The `geo` column is never set. `dbnomics()` takes the country from the series code. Dropped by the
      operator in writing, 2026-12-05.
- [ ] J (low). One `commercial_ok` flag for all of DBnomics cannot show the BIS condition or a non-commercial source.

The low and info findings (C, D, E, G, I, J) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [ ] a new proof after 1 and 2. Interim proof:
`reports/coverage_2026-12-20/main_dbnomics_proof.md` (PASS for the function, 2026-12-20). Waits for Backend: gaps 3 to
6, and direct sources for the 53 hidden series (DBNOMICS-REPLACE); target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 2.

**4. Notebook, docstring and tests:** [ ] the rerun and the update for the new data. A new dataset (for example ONS)
needs a country rule in `dbnomics._AREA`; the prod test fails until it has one.

**5. Reuse check:** [x] uses `_readers`. No quote: the unit is free text, and many series are indexes or percent (D3).

**6. Human check:**

## usa_census() and usa_census_series(): indicators/function_usa_census.ipynb

Coverage report: `reports/coverage_2026-11-27/census.md`. Plan row: CEN-F. The board has no row for the Backend
fixes yet.

After CEN-ADD (the federal run of 2026-11-30), the 4 tables hold 59 series and 3,812 rows. All the rows are equal to
the Census API (Coverage proof: `reports/coverage_2026-11-29/census_proof.md`). The BDS series hold 2023, the latest
year of the API. Their `stale` is False: the BDS gives year Y about 2 years after Y ends, thus `usa_census_series()` allows
850 days (2 years plus 120 days) for its publication, and 120 days for the other datasets (BDS-STALE, 2026-12-01).
Before this fix, the 120 days made all 17 BDS series stale. The ASM ended upstream with 2021: `usa_census_series()` gives
`ended=True` for its series. `usa_census()` gives no rows and one warning for an ended or a stale series (operator,
2026-12-20). Census keeps this rule: the shared rule of the other modules (18 months after 12-31 of the next year for
an annual series) would hide the 17 BDS series, which are live (Control, 2026-12-20).

**1. Desired coverage** (the report's gaps, ranks 1 to 10):

- [x] 1. BDS 2023 for the 17 BDS series: 17 values. Loaded by CEN-ADD (2026-11-30).
- [x] 2. End-use trade 2010-01 to 2012-12 for the 13 trade series: 468 values. Loaded by CEN-ADD (2026-11-30).
- [ ] 3. AIES manufacturing totals, the ASM successor, 2007 to 2024: 108 values, as a new dataset (for example
      `census/aies`). Registry only. Do not merge it into `census/asm`: the values differ in 8 years.
- [ ] 4. The other 27 pension codes (`PP0004` to `PP0036`): 169 values. Registry only. CEN-ADD loaded 6 of them
      (`PP0007` to `PP0010`, `PP0014`, `PP0018`: 64 values). The other 21 are open.
- [ ] 5. 7 more BDS measures (for example `JOB_CREATION_BIRTHS` and `DENOM`): 322 values. Registry and a backfill
      for each year, after finding A.
- [ ] 6. Census indicators that FRED does not have (EITS: for example total retail and food services, housing
      completions and business applications): about 4,000 values. This gap needs findings D and E first.
- [ ] 7. Trade by partner country: about 4,000 values for 10 partners. This gap needs findings F and G first.
- [ ] 8. Trade by HS chapter: about 39,000 values. This gap needs finding G first.
- [ ] 9. BDS by sector, firm age, firm size and state: not measured. This gap needs a new series id and geo first.
- [ ] 10. Other public-sector datasets (state and local finance, public employment, state tax): not probed.

The operator can drop a gap in writing. FRED holds 12 Census series already (for example `RSXFS`, `HOUST` and
`BOPGSTB`): they are not gaps.

**2. Backend clean** (findings of the report):

- [x] A (high). Done in CEN-ADD (the year walk, 2023 loaded on 2026-11-30). The BDS beat could not advance:
      `time=from X` gave only 2022, and `time=2023` gave HTTP 204. The fix was `YEAR=` with a probe for the latest
      year, then the 2023 backfill.
- [x] B (high). The freshness check cannot see a stall: each weekday run writes all the rows again, thus
      `max(ingested_at)` is always new. Add a budget for each table (trade about 45 days, annual about 400 days) or a
      rule on `max(date)` for each series. Mark ASM as ended in the catalog. Closed by the CEN-ADD stall check on the
      4 tables (`reports/coverage_2026-12-20/main_census_proof.md`).
- [x] C (medium). The trade fetch started at 2013-01, but the API has 2010-01. Done in CEN-ADD (2010-01
      loaded).
- [ ] D (medium, only with gap 6). The parser drops quarterly `YYYY-Qn` dates with no error.
- [ ] E (medium, only with gap 6). EITS needs a series id of 3 parts, a filter on `error_data`, and a new table.
- [ ] F (low, only with gaps 7 or 9). `geo="US"` is fixed in the code of both parsers.
- [ ] G (low, only with gaps 7 or 8). The long parser keys on one code column.
- [ ] H (low). The trade values are probably not seasonally adjusted, on a Census basis, but nobody confirmed this.
      The `usa_census()` docstring and the notebook say so. Backend must confirm it.
- [x] I (info). The upsert writes over revised values (the annual trade revision each June), and keeps no history.
      Dropped by the operator in writing, 2026-12-05.
- [x] J (info). The pension year is the fiscal year of each government. The docstring and the notebook say so. Dropped
      by the operator in writing, 2026-12-05.
- [x] K (info). The ASM shape (no 2017, `CEXTOT` stops at 2016) is the shape of the source. No fix is necessary.
      Dropped by the operator in writing, 2026-12-05.
- [x] L (low). The API notice was in no attribution text. Done in `usa_census()`: the docstring, the code comment and
      the notebook have it.

The conditional findings (D to G) close with their gaps. The low and info findings (H to K) close with a fix, or when
the operator drops them in writing.

**3. Coverage proof:** [ ] A proof after CEN-ADD passed 2026-11-30 (59/59, 3,812 rows); the final proof is due after
conditions 1 and 2. Interim proof: `reports/coverage_2026-12-20/main_census_proof.md` (PASS, 2026-12-20). Waits for
Backend: gaps 3 to 10; target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 3.

**4. Notebook, docstring and tests:** [x] the rerun and the update for the new data (2026-11-30). A new census
table (for example for EITS) needs a new branch in `usa_census._SERIES_SQL` and in `_readers._VALUE_TABLES`. A new
dataset of an ended survey needs `usa_census._ENDED`.

**5. Reuse check:** [x] uses `_readers`. No quote: the unit is free text (D3).

**6. Human check:**

## usa_ici() and usa_ici_series(): indicators/function_usa_ici.ipynb

Coverage report: `reports/coverage_2026-11-27/ici.md`. Plan row: none on the board yet.

On 2026-11-27 the table held 18 weekly series, some weeks behind ICI. In the weeks that were also in the
operator's ICI file, all values were equal. The load of 2026-11-29 added the newer weeks (prod, 2026-12-05). The ICI
file holds only the latest 20 weeks, and all of them are equal to the table. The older weeks are no longer in the ICI
file, thus nobody can prove them now. `usa_ici()` gives no rows and one warning for a stale series (operator,
2026-12-20). A series is stale 52 days after its latest week: 7 days to the end of the next week, plus
45 days (the shared rule of Control, 2026-12-21; 14 days before).

**Licence.** ICI data is for internal use only (the operator, 2026-11-27). The notebook, the tests and the docs show
synthetic data only (`notebooks/_synthetic.py`). An internal run with `ARORA_REAL_DATA=1` reads prod. Do not commit
its outputs: `tests/test_notebooks_offline.py` fails if you do.

**1. Desired coverage** (the report's gaps, ranks 1 to 9; each one is under the ICI terms):

- [x] 1. The 4 MMF weeks of November 2026. Loaded on 2026-11-29 by `ici_manual_load` (from the ICI weekly file).
      Backend checked all the loaded values on 2026-12-05: 0 missing, 0 different. Each new week needs a new ICI
      download, then the loader adds 18 rows.
- [ ] 2. The number of share classes of each MMF series: 18 series. This gap needs finding E first.
- [ ] 3. Weekly combined long-term fund flows and ETF net issuance: 9 series. Code first.
- [ ] 4. Weekly long-term mutual fund flows: 9 main series and 12 detail series. Code first.
- [ ] 5. Weekly ETF net issuance: not counted, mostly a subset of gap 3. Code first.
- [ ] 6. Monthly taxable MMF portfolio holdings: not counted. Code first. `usa_ofr()` has 42 monthly MMF series of OFR.
- [ ] 7. Monthly ETF assets, issuance and counts by type: from an HTML page only. Code first.
- [ ] 8. Quarterly worldwide fund assets, the US retirement market and closed-end funds: not counted. Code first.
      The report gives it a low value.
- [ ] 9. Monthly active and index data, ESG data and fund complex assets: not counted. Code first. Low value.

The operator can drop a gap in writing.

**2. Backend clean** (findings of the report):

- [x] A (high). The licence text of the registry and of the `ici` provider row says "publicly released; reuse with
      attribution". The ICI terms say personal use only, no mirror, and reuse only with the permission of ICI. Closed:
      main repo e502805 (2026-11-29) changed the text (`reports/coverage_2026-12-20/main_ici_proof.md`).
- [ ] B (high). `commercial_ok=False` stops only the scheduled sweep. `load_ici_file.py` writes to prod with no
      licence check. Document the manual load as an exception, or make the loader refuse.
- [x] C (medium). The weekly load is 4 weeks behind, and a long miss loses data for ever. Load the current file (gap
      1). This is a process fix: the reminder email already runs. Closed: the table was current on 2026-12-20 (the
      same proof). The load is still by hand.
- [ ] D (medium). The table-age monitor did not open an issue, although the table is about 700 hours old against a
      240-hour budget. Nobody found the cause yet.
- [ ] E (low). The parser gives only the total net assets, not the `# Classes` cells, and the registry declares no
      series.
- [ ] F (low). A holiday week can end on a Tuesday. `ici_expected_week` expects a Wednesday and sends a
      false reminder. `usa_ici()` does not move a date to a fixed weekday.
- [x] G (info). The loader writes nothing when the newest week is already stored, thus it does not load a revision to
      an older week. Dropped by the operator in writing, 2026-12-05.
- [x] H (info). The values are whole USD millions, thus the sums can differ by 1. The `usa_ici()` docstring and the
      notebook say so. Dropped by the operator in writing, 2026-12-05.
- [x] I (info). The download URL has the year 2025 in it. It is still the live link, and the main repo never fetches
      it. Dropped by the operator in writing, 2026-12-05.

The low and info findings (E to I) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [ ] a new proof after the Backend fixes and the new loads. Interim proof:
`reports/coverage_2026-12-20/main_ici_proof.md` (PASS, 2026-12-20). Waits for Control (the licence and the scope of
gaps 2 to 9), then Backend; target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 4.

**4. Notebook, docstring and tests:** [ ] the synthetic rerun and the update for the new data. A new ICI dataset (for
example the fund flows) needs its synthetic data in `notebooks/_synthetic.py` first, because the notebook must not
show real values.

**5. Reuse check:** [x] uses `_readers`. No quote: national totals, one daily rate gives a misleading value (D3).

**6. Human check:**

## cftc_cot() and cftc_cot_series(): panels/function_cftc_cot.ipynb

Coverage report: `reports/coverage_2026-11-28/cftc.md`. Plan row: none on the board yet.

`panels.snapshots` holds the CFTC futures-only legacy report (965 contracts, from 1986-01-15) and the disaggregated
report (663 contracts, from 2006-06-13), to 2026-11-17. The values that Coverage compared are equal to the CFTC.
On 2026-12-11 it also holds the TFF report and the futures-and-options combined reports (legacy, disaggregated and
TFF), from 2026-06-16 only (Coverage main_cftc_cot_proof.md, 2026-12-20): 6 datasets. cftc_contracts() gives the
contract names, units and commodity of each code (panels.cftc_contracts). CFTC data is in the public
domain, thus the notebook shows real values. `cftc_cot()` gives no rows and one warning for a stale contract
(operator, 2026-12-20).

**1. Desired coverage** (the report's gaps, ranks 1 to 8):

- [ ] 1 (high). The Traders in Financial Futures (TFF) report, futures only: 47,517 rows from 2006-06-13, 109
      contracts now. One component map and one source, with the same parser. 2026-12-11: `cot_tff_futures` holds
      99 contracts from 2026-11-10 only; the history from 2006-06-13 is not held. 2026-12-20: 110 contracts from
      2026-06-16 (the 180-day read); the older history is not held.
- [x] 2 (high). The contract name, units and commodity: in each CFTC row, but not stored. Done: CFTC-ADD stores them
      in panels.cftc_contracts, and cftc_contracts() gives them (integration wave 6). The text needs a place
      outside `measures` (a reference table, which is a migration). Then `cftc_cot()` can find a contract by name.
- [x] 3 (medium). The number of traders of each group: not stored, and it cannot be derived. 2026-12-11: stored in
      `measures` (`traders_long`, `traders_short`, `traders_spread`, and `traders` in the `total` group), but
      `cftc_cot()` does not give it. Done 2026-12-22: `cftc_cot()` gives it (stored from 2026-06-16 only).
- [x] 4 (medium). The concentration ratios (the 4 and 8 largest traders): not stored. 2026-12-11: stored in
      `measures` of the `total` group (`top4_gross_long` to `top8_net_short`), but `cftc_cot()` does not give them.
      Done 2026-12-22: `cftc_cot()` gives them (stored from 2026-06-16 only).
- [ ] 5 (medium). The futures-and-options combined reports (legacy from 1995, disaggregated, TFF): not held.
      2026-12-11: `cot_legacy_combined` (404 contracts), `cot_disaggregated_combined` (305) and `cot_tff_combined`
      (99) hold the reports from 2026-11-10 only; the history is not held. 2026-12-20: 444, 332 and 112 contracts from
      2026-06-16; the older history is not held.
- [x] 6 (low). The supplemental report of index traders (CIT) for 13 agricultural contracts: not held.
      Dropped by the operator in writing, 2026-11-28.
- [x] 7 (low). The old-crop and other-crop splits: not held. Dropped by the operator in writing, 2026-11-28.
- [x] 8 (low). The legacy `total.rept_short`: not stored. Open interest minus the nonreportable short gives it, but
      only within 1 contract. Dropped by the operator in writing, 2026-11-28.

The operator can drop a gap in writing.

**2. Backend clean** (findings of the report):

- [ ] A (medium). A stall is not visible: each Friday run writes the latest 180 days again, thus the job logs success
      and the table reads fresh while the CFTC data stops. `cftc_cot_series()` gives a stale flag for each contract.
- [ ] B (low). The job runs only on Friday, thus the data of a holiday week (released on a Monday) arrives 4 days
      late. Run the job each day, or add a Monday run.
- [ ] C (low). Not every measure is a number of contracts: to 2010-04-27, the grain rows under 12 old legacy codes
      (3,579 CFTC report rows, for example 001601) and the disaggregated 005603 (175) are in thousand bushels, and
      the table holds no unit. The `cftc_cot()` docstring and the notebook say so. Gap 2 fixes it.
- [ ] D (low). `docs/QUERY_GUIDE.md` §9 says that the CFTC feed has no contract name, and its counts are old.
- [ ] E (low). The 50,000-row cap of a 3-year window already cuts a deep run again from 2024. Use 1-year windows.
- [x] F (info). Revisions older than 180 days are not read again. Coverage found no late revision. Dropped by the
      operator in writing, 2026-12-05.
- [x] G (info). Before 1992-09-30 the report is semi-monthly, with mid-month errors that the CFTC cannot correct. The
      `cftc_cot()` docstring and the notebook say so. Dropped by the operator in writing, 2026-12-05.
- [x] H (info). `DataProvider("cftc").notes` names only the legacy dataset. Dropped by the operator in writing,
      2026-12-05.

The low and info findings (B to H) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [ ] a new proof after the Backend fixes and the new loads. Interim proof:
`reports/coverage_2026-12-20/main_cftc_cot_proof.md` (PASS for the values, 2026-12-20). Waits for Backend (the TFF and
combined history). X1 is fixed (2026-12-22): one statement for each dataset, not one for all contracts; target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 5.

**4. Notebook, docstring and tests:** [ ] the rerun and the update for the new data. A new dataset (for example TFF)
needs its trader groups in `tests/test_prod.py` `_COT_GROUPS`, and a stored name needs a name lookup in `cftc_cot()`.
2026-12-11: done for the 6 datasets of that day. Do it again when the history of the new datasets is loaded.

**5. Reuse check:** [x] uses `_readers`. The values are contracts, not money. `cftc_contracts()` names a code: the
caller can join.

**6. Human check:**

## usa_events() and usa_events_series(): feeds/function_usa_events.ipynb

Coverage report: `reports/coverage_2026-12-05/feeds.md`. Plan row: none on the board yet.

`feeds.events` holds 871 events in 3 feeds: 88 SEC press releases (2026-04-08 to 12-04, no gap in the release
numbers), 561 openFDA drug recalls (2026-04-29 to 11-25) and 222 NHTSA vehicle recalls (2021-08-05 to 2026-06-09, one
load). `feeds.event_tickers` links each NHTSA recall to 1 automaker ticker (222 links, all correct); the SEC and FDA
events have no ticker. The 3 sources are works of the US Government, thus the notebook shows real values. The
functions do not give the source record (`payload`) unless the caller asks for it.

**1. Desired coverage** (the report's gaps, ranks 1 to 8):

- [ ] 1. The FDA recall history: 17,641 of the 18,202 openFDA drug recalls from 2012-06-20 (97 %) are missing. Each
      run reads only the newest 100. About 19 calls of 1,000 records.
- [ ] 2. The FDA recalls that come late. In 2026-04-29 to 11-25 openFDA has 580 and we hold 560: 15 appeared late, 3
      with recall number "N/A" folded into 1 row and 1 blank (finding L), 1 cut at the edge of the first read
      (findings A and L). Read a long date window with paging, not the newest 100.
- [ ] 3. NHTSA: the recalls after the load of 2026-06-28, the models out of the matrix, model year 2026, and GM
      Silverado and Sierra (0 held: the matrix names do not match). Findings B and C.
- [ ] 4. FDA ticker links: 0 of 561. 21 events of 11 firms match an SEC company name by exact name.
- [ ] 5. The FDA fields that the parser does not store: 14 of 24 (for example `event_id`, `product_type`,
      `voluntary_mandated`, `product_quantity`).
- [ ] 6. The SEC press release history before release 2026-35 (the RSS holds about 2 months). HTML pages, not a feed.
- [ ] 7. SEC ticker links: 0 of 88. High cost for small value.
- [ ] 8. The NHTSA fields that the parser does not store: `Notes` and `overTheAirUpdate`.

The operator can drop a gap in writing.

**2. Backend clean** (findings of the report):

- [ ] A (medium). The FDA newest-100 window misses the recalls that FDA adds some weeks later: 15 in the weeks
      09-02 to 11-04 (week 10-07: 15 at FDA, 8 held). The publish date is not known: the classification came 1 to 57
      days after the report date. Gap 2 fixes it.
- [ ] B (medium). NHTSA is frozen since 2026-06-28, and no alarm shows it: the freshness rule is for the whole table,
      and the FDA and SEC feeds keep it green.
- [ ] C (low). The NHTSA matrix names `silverado` and `sierra` give 0 results. NHTSA sends an empty result as HTTP 400.
- [ ] D (low). The SEC "enforcement" label is often wrong: 8 of 25 have no action. The `usa_events()` docstring and the
      notebook say so.
- [ ] E (low). The FDA `status` stops when a recall leaves the newest 100: all 561 say "Ongoing". The `usa_events()`
      docstring says so.
- [ ] F (low). The UA of the SEC RSS fetch has a personal email address. Use the role address.
- [ ] G (low). In 4 of 30 sampled NHTSA recalls, the API now gives a date 1 day after the stored date. The cause is
      not known. The `usa_events()` docstring says so.
- [ ] H (info). No duplicate events.
- [ ] I (info). The SEC release numbers have no gaps (2026-35 to 2026-122).
- [ ] J (info). The job log counts the rows sent (124 each night), not the rows changed.
- [ ] K (info). Licence: the 3 provider rows say "public domain (US Government work)". Functions read the openFDA
      terms on 2026-12-05: CC0 1.0, with a credit line that the docstring, the README and the notebook give. Coverage
      confirmed the SEC terms. The NHTSA policy page does not exist (`raw/terms_nhtsa_nhtsa-website-policies.txt`);
      the basis is US federal work (17 U.S.C. 105).
- [ ] L (low). openFDA gives some new recalls the recall number "N/A" or a blank number. The parser stores "N/A" as
      the event id, thus all "N/A" recalls of a read fold into 1 row (3 recalls of FDA event 99860 on 2026-12-05),
      and it skips a blank number. Skip a number that does not start with "D-", and let the long window of gap 2 load
      the recall later.

The low and info findings (C to L) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [ ] a new proof after the Backend fixes and the new loads. Waits for Backend (the FDA history,
the late recalls, the NHTSA refresh); target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 7. Not changed by
the loads of 2026-12-20 and 2026-12-21.

**4. Notebook, docstring and tests:** [x] the first notebook run and the docstring (2026-12-05).

**5. Reuse check:** [x] uses `_readers`. Text only, no amounts.

**6. Human check:**

## usa_fund_holdings(), usa_etf_holdings() and their series: holdings/function_holdings.ipynb

Coverage report: `reports/coverage_2026-12-05/holdings.md`. Plan row: none on the board yet.

`holdings.fund_disclosures` holds the N-PORT reports of the 187 flagship mutual funds (5,308 reports, 2019-09-30 to
2026-09-30), and they agree with EDGAR. `holdings.etf_holdings_history` holds 4,750 ETFs (11,916 reports, 2023-08-31 to
2026-10-31), about 2.6 reports for each ETF. The functions read only the SEC rows (`source = 'edgar'`): they leave out
the FMP fund rows and the FMP rows of `holdings.etf_holdings`. They do not read
`holdings.etf_holdings`, because its SEC rows copy the newest report of the history. SEC N-PORT is public, thus the
notebook shows real values.

**1. Desired coverage** (the report's gaps, ranks 1 to 6):

- [x] 1. The ETF filings that the nightly job missed after the SEC ticker map changed: MDAA, ESBG and BIOY (filed
      11-20 to 11-25), and possibly MID. 6 live ETFs will miss their next filing (ESBG, MDAA, BIOY, USEW, TOAK, TSPX).
      Finding A. Closed by HOLD-A (`reports/coverage_2026-12-20/main_holdings_proof.md`, section 1).
- [ ] 2. The 573 trading ETFs that are not in the SEC ticker map: they have only the FMP rows of 07-13. 3 of 3
      checked file N-PORT as their own series with no ticker. Finding B.
- [ ] 3. The ETF history before 2026: about 46,000 filings and 11M rows (estimate; EDGAR has about 12.3 reports for
      each ETF, we hold 2.6). About 100,000 to 140,000 SEC calls. Finding C.
- [ ] 4. The FMP rows in `holdings.etf_holdings` (1,321 ETFs, no date). Finding D.
- [ ] 5. The filing of each fund report: accession number, filing date and form are not in
      `holdings.fund_disclosures`. Finding F.
- [ ] 6. The units of the lines in `holdings.etf_holdings` (only `shares_number`). Finding G. The functions read the
      history, which has `balance` and `units`.

The operator can drop a gap in writing. The report's scope note (more mutual funds than the 187 flagship funds) is
not a gap.

**2. Backend clean** (findings of the report):

- [x] A (medium). The nightly ETF job finds an ETF only through the SEC ticker map. When the map drops an ETF or
      points it to a new series with no filings, the job misses its filings. Use the (CIK, series) of the ledger.
      Fixed by HOLD-A, the ledger fallback (the same proof).
- [ ] B (medium). 573 trading ETFs are not in the SEC ticker map, thus they never get SEC rows. Add a second series
      lookup (the series name in the trust's header).
- [ ] C (medium). The ETF history holds 2.6 quarters for each ETF; EDGAR has about 12.3. Decide if the deep history
      is wanted.
- [ ] D (low). `holdings.etf_holdings` mixes 2 sources: 1,321 ETFs with only FMP rows, no date, frozen since 07-13.
      The functions do not read this table.
- [ ] E (low). No vacuum: `holdings.fund_disclosures` has 780,613 dead rows (the weekly job writes about 400K rows
      also when nothing changed), and `holdings.etf_holdings_history` has no vacuum and no analyze. This makes the
      skip scan of `usa_fund_holdings_series()` slow with a cold cache (3.5 s of the 5 s limit). 2026-12-22: the
      function reads in 5 parts now, thus the limit is no longer near; the vacuum is still open.
- [ ] F (low). `holdings.fund_disclosures` has no accession number, filing date or form. The `usa_fund_holdings()`
      docstring says so.
- [ ] G (low). `holdings.etf_holdings.shares_number` holds the face amount of the PA lines (#477).
- [ ] H (low). One HTTP 429 on the SEC fund map fails the whole ETF run (11-30). Retry the map.
- [ ] I (low). A code comment says that the ETF job is off, but it runs each night since 10-13.
- [ ] J (info). The freshness rules read the whole table, thus they do not see the lag of one ETF.
- [ ] K (info). The closed ETFs stay in the snapshot with no closed flag (205 with a newest date before 2026-07). The
      `usa_etf_holdings()` docstring says that `latest_date` shows it.
- [ ] L (info). 29 ETFs have SEC rows with no date in `holdings.etf_holdings` (before migration 133). The functions
      do not give them.
- [ ] M (info). The ledger is correct: the 11 errors are empty reports, and the 17 amended reports keep the
      amendment.
- [ ] N (info). The fund history is complete for the 187 flagship funds. The 2 gaps in a series are EDGAR gaps.
- [ ] O (info). `funds_failed=1` on 10-28 and 11-25: the log does not name the fund.
- [ ] P (info). No ETF run on 11-01 and 11-02: likely the database password outage.

The low and info findings (D to P) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [ ] a new proof after the Backend fixes and the new loads. Interim proof:
`reports/coverage_2026-12-20/main_holdings_proof.md` (PASS, 2026-12-20; N1, `usa_fund_holdings_series()` near the 5 s
timeout, is fixed: it reads the reports in 5 parts at the same time). Waits for Backend (gap 2) and a decision on gap
3 (the deep history); target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 8.

**4. Notebook, docstring and tests:** [x] the first notebook run and the docstring (2026-12-05).

**5. Reuse check:** [x] uses `_readers`, `forex()` and `_fxconv` (quote for the US dollar values, at the report date).
The notebook has no quote cell: it shows real SEC data, and a converted value would publish an FMP rate.

**6. Human check:**

## usa_institutional_holdings() and usa_institutional_holdings_series(): ownership/function_ownership.ipynb

Coverage report: `reports/coverage_2026-12-06/ownership.md`. Plan row: none on the board yet.

`ownership.institutional_holdings` holds the 13F positions of 72 superinvestors (a fixed CIK list): 3,715 quarters,
3,434 from FMP (2013-03-31 to 2025-09-30) and 281 from SEC EDGAR (177,937 rows, mostly 2025-12-31 to 2026-09-30).
The history agrees with EDGAR: 3,647 of 3,652 EDGAR quarters, and 76 of 76 sample filings by total value. The
functions read only the SEC rows (`source = 'edgar'`). They take the list of quarters from the SEC rows of
`ownership.institutional_filer_performance`. They do not read `ownership.institutional_holder_analytics` (FMP only)
or `ownership.institutional_positions_summary` (its `ownership_percent` uses FMP data). SEC 13F is public, thus the
notebook shows real values.

**1. Desired coverage** (the report's gaps, ranks 1 to 7):

- [ ] 1. The holder detail after 2026-03-31: `institutional_holder_analytics` has 7% of 2026-06-30 and no 2026-09-30.
      The bulk 13F data sets have every filer. Finding A. The functions do not read this table.
- [ ] 2. The superinvestors that moved CIK or stopped: Pershing Square 2026-06-30 and 2026-09-30 (new CIK
      0002026053). Decide on Oaktree (now in the Brookfield filing), Scion and Greenlight. Finding B.
- [ ] 3. The flow columns (new, increased, closed, reduced positions), `cik`, the put/call ratio changes and
      `ownership_percent` in the SEC rows of `institutional_positions_summary`. Finding C.
- [ ] 4. The option positions and the performance columns in the SEC rows of `institutional_filer_performance`.
      Finding D.
- [ ] 5. The ticker of the SEC holdings rows: the SEC CUSIP map has one list (2026q2) and only our tickers. 37 % of
      the SEC rows have no ticker (Citadel 2026-09-30: 51 %). Finding E.
- [ ] 6. The filing of each SEC quarter: `filing_date`, `accepted_date`, `filing_url` and `final_link` are empty.
      Finding F. The functions do not give these columns.
- [ ] 7. The summary quarter 2026-09-30: the SEC has not published its data set (01sep2026 to 30nov2026). The weekly
      job loads it after the SEC publishes it.

The operator can drop a gap in writing. A full SEC rebuild of the FMP quarters of `ownership.institutional_holdings` (about
3,700 filer quarters) is possible, but the report does not rank it as a gap.

**2. Backend clean** (findings of the report):

- [ ] A (medium). `institutional_holder_analytics` is frozen FMP data (one load on 07-14), and its newest quarter
      (2026-06-30) is 7% complete. The weekly job only updates rows and matches 0 rows.
- [ ] B (medium). The superinvestor list is a fixed CIK list and has drifted (Pershing Square, Oaktree, Scion,
      Greenlight). Add a check for a listed CIK that files 13F-NT or no 13F-HR for 2 quarters.
- [ ] C (medium). The SEC rows of `institutional_positions_summary` leave 15 of 37 columns empty.
- [ ] D (medium). `institutional_filer_performance` changes its definition at the source change: the SEC rows do not
      count the option positions, the FMP rows do (Citadel: $182.5B against a 13F total of $899.6B). The
      performance columns are empty. The functions use this table only for the list of quarters; the docstring says
      that a quarter with only option positions is not in the list.
- [ ] E (low). About half of the SEC holdings rows of the large filers have no ticker. The SEC map has no beat.
- [ ] F (low). The SEC holdings rows have no filing date, accepted date or link.
- [x] G (low). The catalog said that `institutional_holder_analytics` has SEC rows. Fixed in `arora_data`
      `catalog.py` in this change ("FMP only"). The backend `data_catalog.py:383` still says it.
- [ ] H (low). `put_call_share` is `Call`/`Put` in the SEC rows and `CALL`/`PUT` in the FMP rows. The functions give
      only the SEC rows; the docstring says so.
- [ ] I (low). A personal email address is in 2 SEC User-Agents of the main repo. Use the role address.
- [ ] J (low). The job reads only the 2 newest quarters of each filer, thus an amendment to an older quarter is
      lost. None so far.
- [ ] K (info). The summary job logs `partial` each week until the SEC publishes the next data set.
- [ ] L (info). 2026-03-31 and 2026-06-30 of the summary have 44 FMP rows among the SEC rows.
- [ ] M (info). FMP summary rows have `ownership_percent` above 100 % (85 to 483 for each quarter).
- [ ] N (info). XOM 2026-06-30 lost 19 % of its holders while its shares fell 1.5 %. Cause not found.

The low and info findings (E to N) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [ ] a new proof after the Backend fixes and the new loads. Waits for Backend (gaps 1 to 6: the
CIK drift and the tickers of the SEC rows first); target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 9.

**4. Notebook, docstring and tests:** [x] the first notebook run and the docstring (2026-12-06).

**5. Reuse check:** [x] uses `_read`, `_ticker` ("BRK.B" gives the rows of "BRK-B"), `forex()` and `_fxconv` (quote for
value, at the end of the quarter; the dollar rule is in Federal Register 2022-13936). The notebook has no quote cell: it
shows real SEC data, and a converted value would publish an FMP rate.

**6. Human check:**

## usa_report_sections(): sec_content/function_usa_report_sections.ipynb

Plan: `reports/functions_onDemand_2026-12-18/PLAN.md` (FN-ONDEMAND, phase P5, rules S1-S5; scope: answer Q8). No
table: the function reads the main document of each 10-K or 10-Q at call time (operator decision of 2026-12-18). The
filing list comes from `filings.filings`. SEC data is public, thus the notebook shows real values.

**1. Desired coverage:** [ ] the P5 pilot: 50 10-Ks and 50 10-Qs (about 110 SEC calls, a go of the operator). Gate:
all asked sections found on at least 95 % of the reports, and each failure listed with its rule. The pilot of 2026-12-26
(103 SEC calls) did NOT pass: 79 of 100, `reports/sec_text_2026-12-26/PILOT_SECTIONS.md`. The repair of the same day (new
rule S1, warnings S2, the EX-13 of a full submission) gave 95 of 100 (QA 2 found 1 more wrong report). The second
repair (a line of a sentence is not a heading) gives 96 of 100 on the same files (48 of 50 for each form). The rule was
made on these files, thus the gate needs a second sample of other companies (a go of the operator).

**2. Backend clean:** [x] nothing to load. The main repo stores only the list of the filings.

**3. Coverage proof:** [ ] the function output for a sample against the SEC files (section boundaries and text sizes),
after the pilot. Interim proof on 1 saved 10-K: `reports/coverage_2026-12-20/main_sections_proof.md` (PASS,
2026-12-20).

**4. Notebook, docstring and tests:** [x] the notebook run (2026-12-26) from the cache: 0 SEC calls, 0 errors. The
code and the offline tests are in P5 (no SEC call). Test fixture: the real main document of the AAPL 10-K
0000320193-26-000026. The 10-Q, the EX-13 and the plain-text cases are HAND-MADE (no real file is on disk).
[ ] Open: when a ticker goes to another company, the reports of both companies can come under it, and a row does not
show the company (the same limit as `usa_current_reports()`, which gives a warning).

**5. Reuse check:** [x] uses `usa_filings()`, `usa_industry()` and `_sec`. Text only, no amounts.

**6. Human check:**

## dividends(): market/function_dividends.ipynb

193,761 rows of 2,530 tickers on 2026-12-22 (after the ETF load), ex-dates from 1970-01-19 to 2027-12-15.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/dividends_proof.md` (PASS on values, row
counts, order and the docstring counts, 2026-12-20). 1 docstring deviation (D1): for one ticker, adj_dividend is not
dividend divided by the later split ratios in most of its rows. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 16 (a proposal of Coverage). Open (Control or the operator
decides): D1 of the ETF re-proof, 189 ETF rows with the amount already split-adjusted.

**2. Backend clean:** [ ] open: the units fix at load for these rows. DV1 (2026-12-22): 2 dividends with one ex-date
keep only one row, because the key is (ticker, ex_date); about 1,633 rows of 452 tickers are lost
(`reports/dividends_dv1_2026-12-22/REPORT.md`, with 2 options for the fix).

**3. Coverage proof:** [ ] the ETF rows are proved (`reports/coverage_2026-12-21/reproof_etf_dividends.md`: PASS for
the rows and dates, 3 findings on the FMP amounts); a new proof after the D1 decision.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-22. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`, `forex()` and `_fxconv` (quote, with the currency of the stored bar of the
ex-date). A dividend with no bar or with a price step below half of it has no known currency: no amount and a warning.

**6. Human check:**

## sector_pe() and sector_performance(): market/function_sector_pe.ipynb and market/function_sector_performance.ipynb

219,555 rows in each table on 2026-12-28, 11 sectors on 3 exchanges, from 1999-12-02.

**1. Desired coverage:** [x] Coverage reports: `reports/coverage_2026-12-20/sector_pe_proof.md` and
`reports/coverage_2026-12-20/sector_performance_proof.md` (PASS on values, row counts, order and the docstring counts,
2026-12-20, on the 220,357 rows before the re-sync). Deviations: S1, 934 rows on days with no trading (gone after the
re-sync of 2026-12-20); S2, the AMEX pairs miss trading days; S3, the stored history was older than the current FMP
series (the re-sync wrote it again). A new proof of the re-synced tables is necessary. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` rows 19 and 20 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] T1 (medium, 2026-12-22): the nightly job wrote a row for the current day before the market
opened. Fixed: it writes the last closed session (`_last_closed_session()` in the main repo). Coverage found no such row
on 2026-12-28.

**3. Coverage proof:** [x] `reports/coverage_2026-12-22/reproof_sector.md` (2026-12-22): PASS for all 11 sectors in the 2 tables.
[x] After the fix of T1: `reports/coverage_2026-12-28/short_proofs.md`
(PASS, 2026-12-28, 219,555 of 219,555 rows in each table).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28.

**5. Reuse check:** [x] uses `_readers`. Ratios and percent: never converted.

**6. Human check:**

## valuation(): market/function_valuation.ipynb

414,678 rows of 3,722 tickers on 2026-12-28, from 2026-04-10. 2026-08-06 has no rows, and April to July have few days
(findings file of 2026-12-19).

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/valuation_proof.md` (PASS on values, row
counts, order and the docstring counts, 2026-12-20). 1 small docstring deviation (D1): 2026-08-04 and 2026-08-05 are
partial days (2,747 and 5 rows, against about 3,100 on the other days). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 21 (a proposal of Coverage). No gap that a load can close: the
lost days cannot be read again (FMP gives no history).

**2. Backend clean:** [x] a freshness alarm for the snapshot table (`freshness.py` of the main repo). [ ] open, for
the operator: reported_currency is wrong after FMP changes the currency of a company, until the next read of its
statements. The rows written in those days keep the wrong currency. The docstring gives this limit (Control: OK as a
written limit, 2026-12-28).

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_notes_pay_valuation.md` (PASS, 2026-12-28, 414,678 of
414,678 rows).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28.

**5. Reuse check:** [x] uses `_readers`, `forex()` and `_fxconv` (quote for the 2 amounts, with reported_currency of the
row, which the main repo stores since 2026-12-22). A row with no currency gives no amounts and a warning. Ratios are
never converted.

**6. Human check:**

## enterprise_values(): market/function_enterprise_values.ipynb

74,878 annual rows of 3,688 tickers on 2026-12-28, fiscal year ends from 1983-07-31 to 2026-11-30.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/enterprise_values_proof.md` (PASS on
values, row counts, order and the EV identity, 2026-12-20). Gap G1: the main repo asked FMP for 10 annual values only.
The full FMP history is loaded since 2026-12-25, with quarterly rows. Docstring note
N1: for some companies the stock_price is never the close of its fiscal year end. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 18 (a proposal of Coverage). The function gives only the annual
rows; a period argument is a later step.

**2. Backend clean:** [ ] open (medium): about 3,800 annual rows of 249 tickers have a wrong old market cap from FMP (the
docstring warns). Backend's proposal: `reports/market_cap_history_2026-12-28/PROPOSAL.md`.
290 rows of 119 tickers have a date that no annual income statement has; the docstring says so.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_owner_earnings_enterprise_values.md`
(PASS for the function, 2026-12-28, 74,878 of 74,878 rows). [ ] A new check after the rule of item 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, with a new currency test. [ ] A rerun after the
rule of item 2.

**5. Reuse check:** [x] uses `_readers`, `forex()` and `_fxconv` (quote, with the currency of the `key_metrics()` row of
the same date). A row with no such row, or with a USD price under another label, has no amounts and a warning.

**6. Human check:**

## income_statements(): fundamentals/function_income_statements.ipynb

363,405 rows on 2026-12-28 (74,836 annual), period ends from 1983-07-31. quote (integration wave 2): every amount in
another currency at the rate of the period end, with the 7-day carry rule of forex().

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/income_statements_proof.md` (PASS on values,
row counts and order, 2026-12-20). Gaps G1 (the depth of the history) and G2 (2 FMP fields not held). Findings F2 and F3
confirmed. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 22 (a proposal of Coverage). G1 is closed: the
full FMP history is loaded since 2026-12-25. Open (Backend): G2, the FMP fields not held.

**2. Backend clean:** [ ] open: a limit for the operator to accept: 317 rows have a filing date before the period end
(one of the 2 dates is wrong at FMP). The docstring says so. No open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_statements_key_metrics.md` (PASS, 2026-12-28, 363,405 of
363,405 rows). [ ] A new check if the missing FMP fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, after the load of the full history. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `forex()` and `_fxconv` (quote, with the shared `check_quote` and `in_quote`). A flow uses
the closing rate of the period end (D5).

**6. Human check:**

## balance_sheets(): fundamentals/function_balance_sheets.ipynb

347,554 rows on 2026-12-28 (73,512 annual), period ends from 1983-06-30. quote as for income_statements().

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/balance_sheets_proof.md` (PASS,
2026-12-20). Gaps G1 (depth) and G2 (4 FMP fields not held). Docstring correction N1 (the most rows of a ticker) is
in. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 23 (a proposal of Coverage). G1 is closed: the full
FMP history is loaded since 2026-12-25. Open (Backend): G2, the FMP fields not held.

**2. Backend clean:** [ ] open: a limit for the operator to accept: 307 rows have a filing date before the period end
(one of the 2 dates is wrong at FMP). The docstring says so. No open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_statements_key_metrics.md` (PASS, 2026-12-28, 347,554 of
347,554 rows). [ ] A new check if the missing FMP fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, after the load of the full history. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `forex()` and `_fxconv` (quote, with the shared `check_quote` and `in_quote`).

**6. Human check:**

## cash_flow_statements(): fundamentals/function_cash_flow_statements.ipynb

344,562 rows on 2026-12-28 (71,735 annual), period ends from 1983-12-31. quote as for income_statements().

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/cash_flow_statements_proof.md` (PASS,
2026-12-20). Gaps G1 (depth) and G2 (2 FMP fields not held). F4 confirmed (one annual row with a period end after
today). Docstring corrections N1 (the most rows of a ticker) and N2 (the groups with 2 period ends) are in. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 24 (a proposal of Coverage). G1 is closed: the full FMP history is
loaded since 2026-12-25. Open (Backend): G2, the FMP fields not held.

**2. Backend clean:** [ ] open: F4, a limit for the operator to accept: 320 rows have a filing date before the period
end (one of the 2 dates is wrong at FMP). The docstring gives the numbers of the 3 tables.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_statements_key_metrics.md` (PASS, 2026-12-28, 344,562 of
344,562 rows). [ ] A new check if the missing FMP fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, after the load of the full history. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `forex()` and `_fxconv` (quote, with the shared `check_quote` and `in_quote`). A flow uses
the closing rate of the period end (D5).

**6. Human check:**

## usa_statements_as_reported(): fundamentals/function_usa_statements_as_reported.ipynb

The 8 as-reported tables, about 3,300 tickers on 2026-12-19, fiscal years from 2009.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/statements_as_reported_proof.md` (PASS,
2026-12-20). Gap G1: the quarterly rows are about 10 years only. Note N1 (fewer Q4 rows) is in the docstring; note N2
(tickers with no as-reported rows). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 25 (a proposal of
Coverage). Open (Backend): G1, the quarterly depth.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-19, with the corrections of the Coverage report. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. No quote: data mixes amounts, shares, ratios and text, and no field says
which key is money.

**6. Human check:**

## financial_ratios(): fundamentals/function_financial_ratios.ipynb

74,988 annual rows of 3,694 tickers on 2026-12-28, fiscal years 1983 to 2027.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/financial_ratios_proof.md` (PASS,
2026-12-20). Gaps G1 (the depth of the history), G2 (no quarterly rows) and G3 (31 FMP fields not held). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 26 (a proposal of Coverage). G1 is closed (Coverage, 2026-12-28):
the full FMP history is loaded since 2026-12-25. G2: the table has the quarterly rows too. The function gives only the
annual rows; a period argument is a later step. Open (Backend): G3, the FMP fields not held.

**2. Backend clean:** [ ] open (medium): the wrong old market caps of FMP, as in `enterprise_values()` (the docstring
warns). Backend's proposal: `reports/market_cap_history_2026-12-28/PROPOSAL.md`.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_growth_profiles_ratios.md` (PASS for the function,
2026-12-28, 74,988 of 74,988 rows). [ ] A new check after the rule of item 2. [ ] A new check if the missing FMP fields
are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, after the load of the full history. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Ratios: never converted.

**6. Human check:**

## financial_ratios_ttm(): fundamentals/function_financial_ratios_ttm.ipynb

About 94,170 rows of 3,715 tickers on 60 dates from 2026-04-11.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/financial_ratios_ttm_proof.md` (PASS,
2026-12-20). F5 confirmed (reported_currency None). Gaps G1 (6 weeks have no snapshot, and more weeks have only a few
tickers; they cannot be read again) and G2 (45 FMP fields not held). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 27 (a proposal of Coverage). Open (Backend): G2, the FMP fields
not held, and the currency (the lost weeks cannot be read again).

**2. Backend clean:** [ ] open: no currency (FMP does not send it). [x] a freshness alarm (an age limit in
`data_catalog.py` of the main repo; the daily report names a table that passes it).

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_growth_profiles_ratios.md` (PASS, 2026-12-28, 94,170 of
94,170 rows). [ ] A new check if the missing FMP fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, with the corrections of the Coverage report. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Ratios: never converted.

**6. Human check:**

## key_metrics(): fundamentals/function_key_metrics.ipynb

74,990 annual rows of 3,694 tickers on 2026-12-28, fiscal years 1983 to 2027.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/key_metrics_proof.md` (PASS, 2026-12-20). The
same gaps as financial_ratios: G1, G2 and G3 (8 FMP fields not held). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 28 (a proposal of Coverage). G1 and G2: the full FMP history is
loaded since 2026-12-25, with quarterly rows; its proof is in item 3. The function gives only the annual rows; a period
argument is a later step. Open (Backend): G3, the FMP fields not held.

**2. Backend clean:** [ ] open (medium): the wrong old market caps of FMP, as in `enterprise_values()` (the docstring
warns). Backend's proposal: `reports/market_cap_history_2026-12-28/PROPOSAL.md`.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_statements_key_metrics.md` (PASS for the function,
2026-12-28, 74,990 of 74,990 rows). [ ] A new check after the rule of item 2. [ ] A new check if the missing FMP fields
are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, after the load of the full history. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`, `forex()` and `_fxconv` (quote for the 10 amounts, with reported_currency of
the row) and `enterprise_values()` (its price test: market_cap and enterprise_value in USD under another label give no
value and a warning). Ratios and days are never converted.

**6. Human check:**

## key_metrics_ttm(): fundamentals/function_key_metrics_ttm.ipynb

About 94,170 rows of 3,715 tickers on 60 dates from 2026-04-11.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/key_metrics_ttm_proof.md` (PASS, 2026-12-20).
Deviation D1 (market_cap None before 2026-10-04) is in the docstring. Gaps G1 (6 weeks have no snapshot, and more weeks
have only a few tickers) and G2 (24 FMP fields not held). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row
29 (a proposal of Coverage). Open (Backend): G2, the FMP fields not held, and the currency (the lost weeks cannot be
read again).

**2. Backend clean:** [ ] open: no currency (FMP does not send it). [x] a freshness alarm (an age limit in
`data_catalog.py` of the main repo; the daily report names a table that passes it).

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_growth_profiles_ratios.md` (PASS, 2026-12-28, 94,173 of
94,173 rows). [ ] A new check if the missing FMP fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, with the corrections of the Coverage report. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`; no quote: the table has no currency in any row, because FMP does not send it.

**6. Human check:**

## financial_growth(): fundamentals/function_financial_growth.ipynb

74,989 annual and 283,496 quarterly rows on 2026-12-28.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/financial_growth_proof.md` (PASS,
2026-12-20). F1 (one quarter for each fiscal year) is fixed: the main repo fetched the quarters again on 2026-12-21
(growth step 3); older rows with no twin stay, and the docstring gives their number. Gaps G1 (the depth) and G2 (5 FMP
fields not held). Note N1 (2 fiscal years on one date) is in the docstring. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 30 (a proposal of Coverage). G1 is closed (Coverage, 2026-12-28):
the full FMP history is loaded since 2026-12-25. 6,003 quarters of 363 tickers have an income statement and no growth
row. Open (Backend): G2, the FMP fields not held.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_growth_profiles_ratios.md` (PASS, 2026-12-28, 74,989 of
74,989 annual and 283,496 of 283,496 quarterly rows, thus also the quarters of F1). [ ] A new check if the missing FMP
fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28, after the load of the full history. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Growth rates: never converted.

**6. Human check:**

## owner_earnings(): fundamentals/function_owner_earnings.ipynb

129,670 quarterly rows of 3,387 tickers on 2026-12-28, dates from 1995-03-31.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/owner_earnings_proof.md` (PASS,
2026-12-20). F1 is fixed (growth step 3, 2026-12-21; older rows with no twin stay, and the docstring gives their
number); F6 (average_ppe is not an amount) confirmed. N1 for Backend: remove the annual owner-earnings call after the
F1 fix. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 31 (a proposal of Coverage). The full FMP
history is loaded since 2026-12-25: at most the newest 50 quarters of a ticker, which is the limit of FMP.

**2. Backend clean:** [x] N1: the load asks only for quarters now (checked in the code of the main repo, 2026-12-28).

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_owner_earnings_enterprise_values.md`
(PASS, 2026-12-28, 129,670 of 129,670 rows).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-28.

**5. Reuse check:** [x] uses `_readers`, `forex()` and `_fxconv` (quote for the 4 amounts, with reported_currency of
the row). average_ppe is not converted: it is not an amount for most rows.

**6. Human check:**

## revenue_segments(): fundamentals/function_revenue_segments.ipynb

123,597 rows of 2,741 tickers on 2026-12-19, fiscal years 2009 to 2026.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/revenue_segments_proof.md` (PASS,
2026-12-20). Gap G1: no quarterly segments. Notes N1 (coverage) and N2 (the sums against the income statements).
Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 32 (a proposal of Coverage). Open (Backend): G1,
quarterly segments (a migration and a fetch).

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of 2026-12-19, with the corrections of the Coverage report. [ ] A rerun
after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`; no quote: the currency of each row is not known, and the test shows mixed
rows; a currency column of FMP would make it known.

**6. Human check:**

## company_profiles(): reference/function_company_profiles.ipynb

4,415 rows on 2026-12-28: each active ticker of reference.tickers and 277 inactive tickers. quote (integration wave
3): price, market_cap and last_dividend in another currency at the rate of as_of.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/company_profiles_proof.md` (PASS,
2026-12-20). D1 (the row count text) is in the docstring. Gap G1 (9 FMP fields not held). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 41 (a proposal of Coverage). Open (Control or the operator
decides): G1, the FMP fields not held; the profiles of the old inactive tickers.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_growth_profiles_ratios.md` (PASS, 2026-12-28, 4,415 of
4,415 rows). [ ] A new check if the missing FMP fields are added.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3. The notebook has no quote cell yet: its synthetic data has no forex pair.

**5. Reuse check:** [x] uses `forex()` and `_fxconv` (quote, with the shared `check_quote` and `in_quote`).

**6. Human check:**

## stock_peers(): reference/function_stock_peers.ipynb

41,708 rows of 3,512 tickers on 2026-12-19. By default only the peers of the newest read; all_reads=True gives every
row (operator decision of 2026-12-20).

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/stock_peers_proof.md` (PASS, 2026-12-20).
The old peer rows (35 % of the rows) are measured; the operator's decision is in the function. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 46 (a proposal of Coverage). Open (Control or the operator
decides): the active tickers with no peers.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [ ] a new proof of the default of the function (only the newest read), written after the proof.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. No quote: the currency is proved only for the peers with a bar in `stock()`;
a currency column would make it known.

**6. Human check:**

## etf_list(): reference/function_etf_list.ipynb

17,738 ETFs on 2026-12-19.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/etf_list_proof.md` (PASS, 2026-12-20). Note
N1: 62 old rows, some are not ETFs. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 52 (a proposal of
Coverage). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] the report of item 1: no backfill after it, only the regular runs.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read` and `_ticker`. Does not use `stock_list()`: that list has no ETFs. No amounts.

**6. Human check:**

## delisted_companies(): reference/function_delisted_companies.ipynb

13,183 rows on 2026-12-20, delisting dates from 2002-01-31.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/delisted_companies_proof.md` (PASS,
2026-12-20). G1 (each weekly read stops at 60 pages, so the old years are not complete) and G2 (1,314 inactive
universe tickers with no row). The old company_name count is corrected. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 54 (a proposal of Coverage). Open (Backend): G1, one deep read
to the empty page (the FULL-DEPTH plan, decided by the operator on 2026-12-21).

**2. Backend clean:** [ ] open: the 60-page cap of the weekly read.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_check_range`, `_read` and `_ticker`. No amounts.

**6. Human check:**

## symbol_changes(): reference/function_symbol_changes.ipynb

From 2026-02-19.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/symbol_changes_proof.md` (PASS,
2026-12-20). G1: the history starts on 2026-02-19 (the job sends no limit). G2: 4 active tickers still have their old
symbol. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 55 (a proposal of Coverage). Open (Backend): G1,
all the FMP changes from 1998 (the FULL-DEPTH plan, decided by the operator on 2026-12-21).

**2. Backend clean:** [ ] open: the weekly read sends no limit; G2, active tickers under an old symbol.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_read` and `_ticker`. No amounts.

**6. Human check:**

## index_constituents(): reference/function_index_constituents.ipynb

sp500, nasdaq and dowjones members as of a date, with their periods. The date is necessary (operator, 2026-12-26).

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/index_constituents_proof.md` (PASS,
2026-12-20). The 3 known findings are confirmed. N1 (one ticker, two companies) is in the docstring; N2 (the Dow with
29 members in 2 years). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 47 (a proposal of Coverage). No
load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] the report of item 1: no backfill after it, only the regular runs.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-26) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read`. Does not use `company_profiles()` or `usa_industry()` for the empty sector and CIK
of past members: that gives the values of today, or of another company. No amounts.

**6. Human check:**

## employee_counts(): reference/function_employee_counts.ipynb

57,236 rows of 3,381 tickers on 2026-12-20, from 1993.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/employee_counts_proof.md` (PASS,
2026-12-20). D1 (0 means no count) and D2 (jumps of 10 times) are in the docstring. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 45 (a proposal of Coverage). No load gap.

**2. Backend clean:** [ ] open: the correction of 154 old rows that the weekly load does not write (147 with 0, 7 with a
misread count). The load stores no count as None (D1), and since 2026-12-25 also a clear misread (D2). The first
weekly run with the D2 rule is on 2026-12-30. The rule covers only the clear misreads (58 rows). On 2026-12-25, 496
steps between two counts are 10 times or more. When the 58 rows are empty, 383 such steps stay, and some are real.
This item can close only after the correction of the 154 rows and the written OK of the operator for the steps that
stay.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Counts: never converted.

**6. Human check:**

## dcf_valuations(): reference/function_dcf_valuations.ipynb

From 2026-04-11, one row for each weekly read.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/dcf_valuations_proof.md` (PASS,
2026-12-20). reported_currency NULL is confirmed. N1 (negative dcf values) is in the docstring; N2 (180 active tickers
with no value). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 44 (a proposal of Coverage). Open
(Backend): the currency (0 rows on 2026-12-22), and the active tickers with no value; the levered DCF is a choice of
Control.

**2. Backend clean:** [ ] open: the parser does not store the currency.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. No quote: dcf and stock_price are not in one currency, and the table has
none; the Backend parser must store the 2 currencies.

**6. Human check:**

## financial_scores(): reference/function_financial_scores.ipynb

From 2026-04-11, one row for each weekly read.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/financial_scores_proof.md` (PASS,
2026-12-20). G1: reported_currency was NULL; the nightly load stores it since 2026-12-22, with no fill of the older rows. G2: 277 active tickers have no row. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 43 (a proposal of Coverage). Open (Backend): the
active tickers with no row.

**2. Backend clean:** [ ] the parser stores the currency: all 3,294 rows of the read of 2026-12-26 have it. Open: for
about 25 companies FMP gives market_cap in another currency, thus altman_z_score is wrong too
(`reports/financial_scores_currency_2026-12-28/REPORT.md`). The load must store no market_cap and no score for them.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [ ] uses `_readers`, and gives reported_currency (2026-12-22). A quote fits here: `forex()` and
`_fxconv` can convert the 7 amounts at the close of date, as in `key_metrics()`. The 2 scores are ratios: never
converted. Not built yet: it waits for the rule of item 2 (checked on 2026-12-28). A row with no currency (each row
before 2026-12-22) then has no amounts and a warning, as in `valuation()`. Limit: the statement
values belong to an older day than date, thus the rate is not exact.

**6. Human check:**

## consensus_estimates(): estimates/function_consensus_estimates.ipynb

One row for each fiscal year of a ticker, from the newest read. With 0 analysts of the revenue, revenue_estimate is
None. One warning names the future years whose last read is more than 30 days old. One warning comes when the past revenue estimates are typically
more than 2 times away from the revenue.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/consensus_estimates_proof.md` (PASS against
the table, 2026-12-20). F7 confirmed. E1 (new, for Backend): the fiscal_year label is wrong for fiscal years that end
in the first days of January (53 tickers); the docstring says so until the fix. G1 (annual only, about 10 years), G2
(16 FMP fields not held). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 33 (a proposal of Coverage).
Open (Backend): G1, quarterly estimates; G2, the FMP fields not held.

**2. Backend clean:** [ ] open: E1, the wrong fiscal_year label (384 rows on 2026-12-22, not fixed yet).

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [ ] After the change of 2026-12-30 (the 3 rules). [x] Before it, the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`; no quote: the currency of each row is not known, and the test shows mixed
rows; a currency column of FMP would make it known.

**The limits for the operator:** the currency of the estimates is not known. 1.2 % of the fiscal years have 0 analysts
of the revenue and show no revenue estimate. For 4 % of the tickers the past revenue estimates are far from the revenue: the values stay, with a
warning. EBITDA and EPS are not compared. The function has only yearly estimates.

**6. Human check:**

## earnings_surprises(): estimates/function_earnings_surprises.ipynb

Each earnings report of a ticker, with the estimated and the actual EPS and revenue.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/earnings_surprises_proof.md` (PASS,
2026-12-20). F8 confirmed (5 placeholder rows now). G1: only about 5 years for each ticker. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 34 (a proposal of Coverage). Open (Backend): G1, the full FMP
depth (the FULL-DEPTH plan, decided by the operator on 2026-12-21).

**2. Backend clean:** [ ] open: F8, the 5 placeholder rows of 1970-01-01 (still there on 2026-12-22).

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`; no quote: the currency of each row is not known, and the test shows mixed
rows; a currency column of FMP would make it known.

**6. Human check:**

## grades_consensus(): estimates/function_grades_consensus.ipynb

The daily grade counts of each ticker since 2026-06-14.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/grades_consensus_proof.md` (PASS,
2026-12-20). F9 confirmed. G1: 18 days with no snapshot (job pauses; a missed day cannot be read again). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 36 (a proposal of Coverage). No gap that a load can close: the
lost days cannot be read again (FMP gives no history).

**2. Backend clean:** [x] a freshness alarm for the snapshot table (an age limit in `data_catalog.py` of the main
repo; the daily report names a table that passes it).

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/short_proofs.md` (PASS, 2026-12-28, 511,628 of 511,628 rows).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read`, `_check_range`, `_ticker` and `_tickers`. Counts: never converted.

**6. Human check:**

## price_target_consensus(): estimates/function_price_target_consensus.ipynb

The daily price target consensus of each ticker since 2026-04-11.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/price_target_consensus_proof.md` (PASS,
2026-12-20). G1: 48 days with no snapshot (job pauses; a missed day cannot be read again). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 38 (a proposal of Coverage). No gap that a load can close: the
lost days cannot be read again (FMP gives no history).

**2. Backend clean:** [x] a freshness alarm for the snapshot table (`freshness.py` of the main repo).

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/short_proofs.md` (PASS, 2026-12-28, 564,401 of 564,401 rows).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-28) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read` and `_ticker`. No quote: the currency of the targets is not proved; a currency
column of FMP would make it known.

**6. Human check:**

## price_target_summary(): estimates/function_price_target_summary.ipynb

The daily price target summary of each ticker since 2026-06-14.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/price_target_summary_proof.md` (PASS,
2026-12-20). F10 confirmed (a mean of 0 when the count is 0; the docstring says so). G1: 18 days with no snapshot.
Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 39 (a proposal of Coverage). No gap that a load can
close: the lost days cannot be read again (FMP gives no history).

**2. Backend clean:** [ ] open: a freshness alarm; F10, a mean of 0 when the count is 0 (store None).

**3. Coverage proof:** [ ] a new proof after 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_read` and `_ticker`. No quote: the currency of the targets is not proved; a currency
column of FMP would make it known.

**6. Human check:**

## financial_ratings(): estimates/function_financial_ratings.ipynb

The daily FMP rating of each ticker.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/financial_ratings_proof.md` (PASS,
2026-12-20). G1: only about 1 year of history (FMP gives more records). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 40 (a proposal of Coverage). Open (Backend): G1, the full FMP
depth (the FULL-DEPTH plan, decided by the operator on 2026-12-21).

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open
items of 1 to 3.

**5. Reuse check:** [x] uses `_read` and `_ticker`. Scores: never converted.

**6. Human check:**

## usa_congress_trades(): gov/function_usa_congress_trades.ipynb

The STOCK Act trades of the Senate and the House.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/congress_trades_proof.md` (PASS,
2026-12-20). G1: the House has few rows before 2024, and the FMP call shows that it is our gap (a per-ticker backfill
for Backend, go-gated). N1 (the order ties) is fixed. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 57
(a proposal of Coverage). Open (Backend): G1, the paged backfill (go of the operator, 2026-12-20).

**2. Backend clean:** [ ] open: the page limit of the client is above the FMP maximum.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data; the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_check_range`, `_read` and `_ticker_forms` (shared with `cusip_tickers()`). amount is a
text range: no quote.

**6. Human check:**

## usa_fmp_insider_trades(): gov/function_usa_fmp_insider_trades.ipynb

The FMP insider transactions of a ticker, about the latest 500 to 600 for each.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/fmp_insider_trades_proof.md` (PASS,
2026-12-20). G1: the cause of the short history is found (a paged backfill for Backend, go-gated). N1 (the order ties)
is fixed; N2 (rows after today) is in the docstring. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 59
(a proposal of Coverage). Open (Backend): G1, the paged backfill of the full history.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data; the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_check_range`, `_read` and `_ticker`. No quote: the currency of price is not proved; a
currency in the form would make it known.

**6. Human check:**

## cusip_tickers(): reference/function_cusip_tickers.ipynb

The SEC and the OpenFIGI CUSIP maps of the 13F data. The notebook is synthetic until a person checks the OpenFIGI
terms.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/cusip_tickers_proof.md` (PASS, 2026-12-20).
D1 (the SEC map holds the old ticker after a rename, 18 active tickers, for Backend) and D2 (the SEC list is of
2026q2). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 56 (a proposal of Coverage). Open (Backend):
D2, the newest SEC list of each quarter.

**2. Backend clean:** [ ] open: D1, the SEC map keeps the old ticker after a rename.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data; the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_read` and `_ticker_forms` (shared with `usa_congress_trades()`). No amounts.

**6. Human check:**

## transcripts() and transcripts_series(): transcripts/function_transcripts.ipynb

The FMP earnings-call text, loaded once on 2026-07-13 (no job reads FMP again).

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/transcripts_proof.md` and
`reports/coverage_2026-12-20/transcripts_series_proof.md` (PASS, 2026-12-20). G1: no load after 2026-07-13 (a paged
read for Backend, go-gated); G2: tickers with no calls; D1: 852 'fiscal 2023 Q1' rows with a wrong call date
(corrected in the main repo on 2026-12-22; 1 is left). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` rows 60 and 61 (a
proposal of Coverage). Open (Backend): G1, the calls after 2026-07-13 (0 rows on 2026-12-22); G2, the active tickers
with no calls.

**2. Backend clean:** [ ] open: no job reads FMP again. D1, the wrong call dates, is corrected (2026-12-22).

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data; the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Text only, no amounts.

**6. Human check:**

## news(): news/function_news.ipynb

The NYT articles of the Top Stories and Most Popular APIs, with their tags and tickers.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/news_proof.md` (PASS, 2026-12-20). The
known findings are confirmed (the Eastern date edge, the NULL columns). G1: 2 Top Stories sections not read; G2: no
history before 2026-06; G3: 13 days with no run in 2026-06 and 07. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 62 (a proposal of Coverage). Open (Control or the operator
decides): G1, the sections, and G2, the archive.

**2. Backend clean:** [ ] open: G3, the days with no run.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22) on synthetic data; the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Does not check its tickers against `stock_list()`: the stored link is the
fact. No amounts.

**6. Human check:**

## industry_pe_history() and industry_performance_history(): market/function_industry_pe_history.ipynb and market/function_industry_performance_history.ipynb

The 2 tables hold about 1.7 million rows each, for 366 of the 435 industry and exchange pairs (2026-12-22, with the 3
industries that the main repo added on that day).

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/industry_pe_history_proof.md` and
`reports/coverage_2026-12-20/industry_performance_history_proof.md` (PASS, 2026-12-20). I1: holiday rows.
The 25 newer holidays are removed (2026-12-22, reports/sector_window_2026-12-22/w_holiday_rows_history.sql). Open: 1
pair has rows on 109 older days with no trading (the pair is in the QA 2 message of 2026-12-22); I2: AMEX gaps
about the 10th of each quarter month; I3: history from the 2026-06 full write (a risk, not measured). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` rows 63 and 64 (a proposal of Coverage). Open (Backend): the full
re-fetch, as for the sector tables (I3, old FMP values).

**2. Backend clean:** [ ] I1 is closed for the 25 newer holidays only (0 rows, 2026-12-22). Open: the 109 rows of 1
pair in each of the 2 tables (the pair is in the QA 2 message of 2026-12-22).

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22, on synthetic data); the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_check_range` and `_read`. Ratios and percent: never converted.

**6. Human check:**

## earnings_calendar(), dividends_calendar(), splits_calendar() and ipos_calendar(): events/function_<fn>.ipynb

The 4 FMP calendars, read each night from 7 days before to 90 days after the day.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/earnings_calendar_proof.md`,
`reports/coverage_2026-12-20/dividends_calendar_proof.md`, `reports/coverage_2026-12-20/splits_calendar_proof.md` and
`reports/coverage_2026-12-20/ipos_calendar_proof.md` (PASS, 2026-12-20). Earnings E1: the rows before 2026-12-06 were
read only far ahead of their date (no actuals, missing reports), E2: no history before 2026-08-11; the other 3: no
history before 2026-06-08; IPO P1: the status of past IPOs stays "Expected" (in the docstring), P2: 2 FMP fields not
held. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` rows 65 to 68 (a proposal of Coverage). Open
(Backend): earnings E1, the actual values and missing reports before 2026-12-06 (a catch-up, not loaded yet on
2026-12-22); IPO P2, 2 FMP fields; the history before the first load of each table is a choice of Control.

**2. Backend clean:** [ ] open: IPO P1, the status of past IPOs (654 rows still "Expected" on 2026-12-22).

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-22, on synthetic data); the
docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items of 1 to 3.

**5. Reuse check:** [x] uses `_check_range` and `_read`. No quote: the listings are of many exchanges, and the tables
have no currency; a currency for each listing would make it known.

**6. Human check:**

## cftc_contracts(): panels/function_cftc_contracts.ipynb

panels.cftc_contracts holds 6,342 versions of the text of 3,601 contracts (6 datasets) on 2026-12-20. 966 combined and
TFF contracts have no positions in panels.snapshots, thus cftc_cot() raises for them.

**1. Desired coverage:** [ ] Coverage report: `reports/coverage_2026-12-20/cftc_contracts_proof.md` (PASS, 2026-12-20;
the docstring counts are exact). X1: the combined and TFF positions start on 2026-06-16 (the docstrings now say so; a
backfill for Backend, public CFTC data); X2: the CFTC supplemental report is not held. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 69 (a proposal of Coverage). Open (Backend): X1, the combined
and TFF history before 2026-06-16 (public CFTC data).

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [ ] a new proof after 1 and 2.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-21, on real data: CFTC data is
public); the docstring states the facts of the Coverage report, with its corrections. [ ] A rerun after the open items
of 1 to 3.

**5. Reuse check:** [x] uses `_readers`. Text only, no amounts.

**6. Human check:**

## Graduated

### usa_usda() and usa_usda_series(): function_usa_usda.ipynb

Coverage report: `reports/coverage_2026-11-27/usda.md`. Plan row: USDA-ADD.

After USDA-ADD (main repo #317, #322 and #343; the last load on 2026-12-03), the table holds 72 series in 31
datasets, in 3 forms: 52 annual (13 of them NASS forecasts), 13 monthly and 7 point_in_time series. On 2026-12-04
it holds 19,572 rows. The Coverage proof of 2026-12-04 found 19,560 rows equal to the saved NASS rows of 2026-11-27
and 0 rows missing. The other 12 rows are newer than those files (11 October 2026 values and 1 NASS revision).
Main repo #347 (merged 2026-12-06, first load 2026-12-07) added gaps 10 and 11. On 2026-12-09 the table holds 95
series in 38 datasets, in 3 forms: 72 annual (33 of them NASS forecasts), 13 monthly and 10 point_in_time series,
20,601 rows.

**1. Desired coverage** (national NASS rows):

- [x] Monthly prices received for the 7 price series: 8,916 rows, and 642 marketing-year averages. The
      calendar-year prices start only in 1996 (hogs in 1988). Loaded by USDA-ADD: 8,923 monthly rows on
      2026-12-01 (the daily run added October 2026) and 642 marketing-year rows.
- [x] Acreage planted and harvested for corn, soybeans, wheat and cotton: 1,016 rows. Loaded by USDA-ADD: 8
      series, 1,016 rows.
- [x] Grain stocks on 4 dates each year for corn, soybeans and wheat: 1,105 rows. Loaded by USDA-ADD: 1,105
      rows.
- [x] Livestock inventory on given dates: 1,100 rows. Loaded by USDA-ADD: 4 series, 1,100 rows. The 2-row
      "HOGS - INVENTORY" series stays in `usda/hogs`.
- [x] Cattle price for 500 lb or more: 30 calendar-year rows and 2,291 monthly rows. Loaded by #343: 30
      calendar-year rows, and 2,293 monthly rows (1,407 for cattle and 886 for steers and heifers).
- [x] Monthly milk production: 1,009 rows. Loaded by #343: 1,009 rows, from 1930-01. The report gave 1,228 rows,
      because its count included 219 NASS quarter totals (Coverage proof of 2026-12-04, section 3).
- [x] M. Milk production quarter totals with no NASS months (1982 Q2 to Q4, 1986 to 1997): 51 rows. Dropped by the
      operator on 2026-12-04. The annual series has these years.
- [x] Slaughter: 238 calendar-year rows and 986 monthly rows. Loaded by #343: 238 and 986 rows (hogs; cattle
      calendar-year only).
- [x] Soybean crush and corn for ethanol: 281 monthly rows and 21 calendar-year rows. Loaded by #343: 283
      monthly rows and 21 calendar-year rows.
- [x] Crop production forecasts for corn and wheat: 356 rows. The report calls this gap optional: load it, or get
      the operator's decision in writing. Loaded by #343: 13 series, 356 rows.
- [x] 10. The optional rank-4 inventory series: "HOGS, BREEDING - INVENTORY" and "HOGS, MARKET - INVENTORY"
      (1963-2026), and "CATTLE, ON FEED - INVENTORY" with domain TOTAL (1 Jan and 1 Jul, 1965-2026): 500 rows. In
      scope (operator, 2026-12-04). Loaded by #347 (2026-12-07): 3 datasets, 500 rows (204 breeding, 204 market,
      92 cattle on feed total), read on prod 2026-12-09.
- [x] 11. The Crop Production forecasts and yields of soybeans and cotton: 529 rows in 20 series (4 datasets), counted
      from NASS on 2026-12-04 (usda_step4.md (b)). In scope (operator, 2026-12-04). Loaded by #347 (2026-12-07):
      20 series, 529 rows, read on prod 2026-12-09. The cotton forecasts also have DEC and JAN (the next year).

**2. Backend clean** (findings of the report):

- [x] A (high: it blocks gaps 2, 3, 4, 6, 8 and 9). The parser keys one row for each year. Monthly, point-in-time
      and marketing-year rows of one series get the same date, and the last row wins. Done in #322: each NASS
      form has its own series id and dates.
- [x] B (medium). A fetch of a full commodity can reach the 50,000-row cap of Quick Stats. Fetch each new series by its
      `short_desc`. Done in #322: 14 new sources, each with its own `short_desc`.
- [x] C (low). No USDA timeout or time budget. Done in #317.
- [x] D (info). NASS revises the current-year estimates, and the upsert writes over them with no history. Fix it, or
      get the operator's decision in writing. Dropped by the operator in writing, 2026-12-05.

**3. Coverage proof:** [x] `reports/coverage_2026-12-10/usda_proof.md` (2026-12-10; the run was on 2026-12-09,
22:01-22:14 ET): PASS for the 95 series in 38 datasets. All 20,601 prod rows are equal to NASS Quick Stats: 0
missing, 0 extra, 0 values differ. It also checked the 12 newer rows that the proof of 2026-12-04 did not check. 0
new Backend findings. The proof before gaps 10 and 11: [x] `reports/coverage_2026-12-04/usda_proof.md` (2026-12-04):
PASS for the 72 series.

**4. Notebook, docstring and tests:** [x] the rerun and the update for the new data (2026-12-04). [x] The rerun
for gaps 10 and 11 (2026-12-09): 95 series in 38 datasets, the forecast months of each crop, and a cotton forecast
table. test_prod pins the counts and the forecast months.

**5. Human check:** [x] OK, operator, 2026-12-11 (main 29890e8, simple notebook)

`usa_usda_series()` gives a `stale` flag, and `usa_usda()` gives no rows and one warning for a stale series (operator,
2026-12-20). The rule: 18 months after 12-31 of the next year for an annual series, 90 days after the end of the
next month for a monthly series.
On 2026-12-20 only the wheat yield September forecast (1990 to 1999) is stale.

### splits(): function_splits.ipynb

6,602 rows of 1,926 tickers on 2026-12-22 (after the ETF load), dates from 1930-05-25 to 2026-12-21.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/splits_proof.md` (PASS on values, row
counts, order, the docstring counts and the price check, 2026-12-20; 0 deviations). Gap table: 74 tickers were last
written from May to November (probably delisted; not checked one by one). Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 17 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/coverage_2026-12-22/reproof_splits.md` (2026-12-22): PASS for all 1,926 tickers, with the
ETF splits. S1 (the old docstring counts) is fixed.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors on synthetic data (FMP data is
internal) and on real data (2026-12-23, also with a list of tickers); the docstring states the facts of 2026-12-22.

**5. Reuse check:** [x] uses `_readers`. The values are share ratios: no amounts.

**6. Human check:** [x] OK, operator, 2026-12-25

### stock(): function_stock.ipynb

The bars adjusted for splits (operator, 2026-12-29), with the price, dividend and total return of each day,
adjusted_close, and the corrections of the main repo. The table stores the prices as traded: original price = close /
split_factor. quote: open and close in another currency with forex(); a bar before the first rate, or with no rate in
the 7 days up to it, stays with no prices and a warning (operator decisions of 2026-12-20). The known limits are in the
docstring of the module and in the notebook. The days of market.price_holds (they did not pass our checks) have no prices,
or lose only adjusted_close, dividend_return and total_return when only the total return did not pass, with a warning.

**1. Desired coverage:** [x] accepted by the operator, 2026-12-29: most delisted tickers have no bar, and the raw series
of 22 active tickers starts late, because FMP has no older raw bars. The histories from 1990 of the other active tickers
are loaded (2026-12-24). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 15 (a proposal of Coverage).
[x] With adjusted_close and the 3 returns: decided and accepted by the operator, 2026-12-29: "I accept the limits".

**2. Backend clean:** [x] the known limits in the docstring, with the split-adjusted prices: accepted by the operator,
2026-12-29. The table market.price_holds is live. The check that keeps the old bars when FMP changes a
history is live for all tickers since 2026-12-29 (main repo d4d71145), with the limits in the docstring.
[x] The new and changed limits (the days that did not pass our checks, the returns, the split days that do not agree
with the price) are accepted by the operator, 2026-12-29: "I accept the limits".

**3. Coverage proof:** [x] with the split-adjusted prices: `reports/coverage_2026-12-29/stock_post_split/RESULT.md` (PASS,
2026-12-29, 166 tickers, 868,724 bars, 0 differences, the splits of the last 12 months one by one).
[x] With the returns: `reports/coverage_2026-12-29/returns_check/RESULT.md` (2026-12-29: each day of all tickers against
Coverage's own code, no fault in the code). After it, the rules for a short fault and the warnings changed. QA 2
compared the last code with its own calculation for 213 tickers (2026-12-29): 0 differences.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors on synthetic data (FMP data is internal) and
on real data (2026-12-29), with the split-adjusted prices, adjusted_close and the 3 returns.

**5. Reuse check:** [x] uses `forex()` and `_fxconv` (quote, with the shared `check_quote`). Does not use `splits()`: the
factors come from the FMP price series. Its query reads `market.dividends` with the bars, for many tickers in one read:
`dividends()` takes one ticker. No other function calls `stock()`:
`dividends()` and `enterprise_values()` read the stored prices and factors in their SQL.

**6. Human check:** [x] OK, operator, 2026-12-29 (with the split-adjusted prices and with no column exchange).
[x] With adjusted_close, the 3 returns and the days that did not pass our checks: OK, operator, 2026-12-29: "looked good
to me" (the notebook).

**7. Its functions are finished:** [x] `forex()` is finished.

**Change of 2026-12-29: one row for each weekday.** Decided by the operator, 2026-12-29: a closed day has a copy of the
last close, with the column `filled`; an open day with no good price has a row with no prices.
[ ] Coverage proof. [ ] The operator looked at the changed notebook and accepts the changed limits.

### usa_filings() and usa_filings_series(): function_usa_filings.ipynb

Coverage report: `reports/coverage_2026-12-05/filings.md`. Earlier report: `reports/coverage_2026-11-24/sec_edgar.md`.
Plan row: none on the board yet.

`filings.filings` holds 1,899,397 SEC EDGAR filings of 3,590 tickers (3,420 CIKs), filed from 1994-01-04 to
2026-12-04, in 5 forms: "4", "8-K", "10-Q", "10-K" and "13F". In a sample of 20 companies, the table holds each
in-scope filing of the SEC's latest block (7,254 of 7,254), with 0 field differences. But the main repo reads only that
block, thus most older filings are missing (gap 1). The functions read the table by ticker through its ticker index,
and never read the `raw_text` column. SEC EDGAR data is public information, thus the notebook shows real values.
After the FIL-ADD backfill (done 2026-12-10), the table holds 3,504,455 rows of 3,759 tickers in 27 forms as the SEC
sends them, with the new fields `items`, `acceptance_datetime`, `is_xbrl` and `size_bytes` (Coverage P8 report
`reports/coverage_2026-12-10/filings.md`).

**1. Desired coverage** (the report's gaps, ranks 1 to 7):

- [x] 1. The older filing history (the SEC's `files[]` pages): in the sample, 13,830 of 14,687 older in-scope
      filings (94 %) are missing. The client already pages through them (`include_older=True`): one backfill.
      Loaded by the FIL-ADD backfill (2026-12-10): the first filing is equal to the SEC's for 3,611 of 3,611
      tickers, and the row counts for 25,039 of 25,042 (ticker, form) pairs (P8 report, check 1).
- [x] 2. The 8-K item codes: all 409,437 8-K rows. One column. Loaded by FIL-ADD (column `items`): only 1 8-K has
      no items (SPB, the SEC sends none), and 0 other forms have items (P8 report, section 3).
- [x] 3. The company SIC code for each CIK (3,420 CIKs), from the same SEC JSON. Then `industry_classification` can
      join to each filing through `cik`. Loaded by FIL-ADD (`filings.sec_companies`, 3,592 rows, 3,526 with a SIC
      that joins `industry_classification`). Read-only count by Functions (2026-12-10 20:32 ET): 3,597 of the 3,607
      polled tickers have filings, of 3,455 CIKs. All 3,455 CIKs have a row, and 3,393 have a SIC that joins. The
      other 62 CIKs (74 tickers, for example the BDCs ARCC, MAIN and PSEC) have no SIC: the client stores NULL when
      SEC's `sic` is empty or "0000". The 10 tickers with no filings are industry findings A and B (Backend).
- [x] 4. The forms of foreign issuers and the other forms (20-F, 40-F, 6-K, S-1, DEF 14A, SC 13D/G, Forms 3, 5 and
      144): 148 polled tickers have 0 rows. Loaded by FIL-ADD: 20-F, 40-F, 6-K and their /A, for 146 of 146 foreign
      filers (P8 report, section 2). The other forms are out of scope: the operator dropped them in writing on
      2026-12-05 ("drop gap 7 and the other forms", `reports/fil_add_2026-12-05/PLAN.md`, line 5).
- [x] 5. The amendments (10-K/A, 10-Q/A, 8-K/A, 4/A): 255 in the sample. Store the SEC form as it is. Loaded by
      FIL-ADD with the SEC form: for example 4/A 53,911, 8-K/A 16,995, 10-K/A 6,897 and 10-Q/A 5,744 rows (P8 report,
      section 3).
- [x] 6. The fields of each filing: `acceptanceDateTime` (the filing time), `isXBRL`, `size` and others. Loaded by
      FIL-ADD (`acceptance_datetime`, `is_xbrl`, `size_bytes`): only 3 Form 4 rows are blank, and the sample is equal
      to the SEC's on each field (P8 report, section 3).
- [x] 7. The filing text: all rows (`raw_text` is NULL in all rows). High cost. Dropped by the operator in writing,
      2026-12-10.

The operator can drop a gap in writing.

**2. Backend clean** (findings of the report, and one that Functions found):

- [x] A (medium). The history depth depends on how much a company files: the table stops at about the latest 1,000
      filings. The data catalog does not state this limit. Gap 1 fixes it. Fixed by the FIL-ADD backfill: the history
      is complete (P8 report, section 1).
- [x] B (low). Each form that starts with "13F" is stored as "13F", thus a 13F-HR and its amendment look the same.
      Fixed by FIL-ADD: 0 rows have the form "13F", and migration 147 validates the CHECK (P8 report, section 4).
- [x] C (low). After a CIK change, the history stays under the old CIK, and the old entity is not polled now (10
      polled tickers, for example XOM). Dropped by the operator in writing, 2026-12-10.
- [x] D (low). One accession can be in many tickers (share classes and notes of one CIK), thus a row count is about
      4.5 % more than the number of filings. Some Form 4 rows under a ticker are trades in another company's stock.
      Dropped by the operator in writing, 2026-12-10.
- [x] E (low). 155 polled tickers have no rows: 148 have no filing of the 5 forms (gap 4), and 7 are not in the SEC's
      ticker map. Dropped by the operator in writing, 2026-12-10.
- [x] F (info). `raw_text` is NULL and `parsed` is false in all rows. Dropped by the operator in writing, 2026-12-05.
- [x] G (info). `ingested_at` is not the time when a row was first seen: 92 % of the rows have 2026-11-27. Dropped by
      the operator in writing, 2026-12-05.
- [x] H (info). `filing_url` works. 1,749 URLs end at the folder, and a Form 4 URL opens the SEC's formatted view.
      Dropped by the operator in writing, 2026-12-05.
- [x] I (info). `period_of_report`: 2 NULL, and 46 after `filed_date`, as at the SEC. Dropped by the operator in
      writing, 2026-12-05.
- [x] J (info). The giant-table guards are safe after the statistics reset. Dropped by the operator in writing,
      2026-12-05.
- [x] K (low, Functions, 2026-12-05). Only 2,643 of the 58,645 table pages are all-visible, and the table has no
      vacuum or analyze on record. Thus the ticker list in `usa_filings_series()` reads one table page for each ticker:
      0.1 s with a warm cache, about 3 s with a cold one, near the 5 s timeout of `_db`. A VACUUM fixes it. Fixed by
      the VACUUM of FIL-ADD step P7 (2026-12-10 12:36 ET): 108,316 of 108,316 pages are all-visible
      (`reports/fil_add_147_2026-12-10/p7_after_out.txt`). The rows after the VACUUM brought the slow cold read back
      (2026-12-22: 5,459 pages from disk, 3.4 s, and one timeout). Thus `usa_filings_series()` reads the tickers in 5
      parts at the same time, with the same rows and order.

The low and info findings (B to K) close with a fix, or when the operator drops them in writing.

**3. Coverage proof:** [x] `reports/coverage_2026-12-10/filings.md` (2026-12-10): PASS. The history is equal to the
SEC's for 3,611 of 3,611 tickers, the 146 foreign filers have rows, the new fields have only 4 known blanks, and 0
rows have the legacy form "13F". Newest proof: `reports/coverage_2026-12-20/main_filings_proof.md` (PASS, 2026-12-20).

**4. Notebook, docstring and tests:** [x] the first notebook run and the docstring (2026-12-05). [x] The rerun after
FIL-ADD (2026-12-10): the new fields, the complete history, the foreign forms, the 13F forms, the 8-K items and the
acceptance time (P8-2). The notebook also runs with 0 errors on 2026-12-22 (`real_data`).

**5. Reuse check:** [x] uses `_check_range`, `_read` and `_ticker`. Does not use `usa_industry()`: its CIK is the latest
one only, wrong for old rows. No amounts.

**6. Human check:** [x] OK, operator, 2026-12-26

### usa_mergers_acquisitions(): function_usa_mergers_acquisitions.ipynb

5,038 rows on 2026-12-20, filing dates from 1994.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/mergers_acquisitions_proof.md` (PASS,
2026-12-20). G1: the FMP feed is thin (cash deals are not in it); the docstring says so. N1 (the order ties) is fixed:
id is the last ORDER BY column. Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 48 (a proposal of
Coverage). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] the report of item 1: no backfill after it, only the regular runs.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-26) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_check_range`, `_read` and `_ticker`, and no public function. Does not use
`usa_filings()`: it has no merger forms. No amounts.

**6. Human check:** [x] OK, operator, 2026-12-26

### analyst_grades(): function_analyst_grades.ipynb

Each grade of each analyst firm, for one ticker or a list, and for dates (operator, 2026-12-26).

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/analyst_grades_proof.md` (PASS,
2026-12-20). No data gap. N1 (the dotted ticker form) is fixed: the function uses the shared ticker rule. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 35 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/functions_checklist_2026-12-22/coverage_grades_1226.md` (2026-12-26): PASS for the
list of tickers and the dates.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-26) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read`, `_check_range`, `_ticker` and `_tickers`, and no public function. The rule for an
unknown ticker is that of `stock()`. Grades are words: no amounts. No other public function gives a correct value for
its fields.

**6. Human check:** [x] OK, operator, 2026-12-26

### grades_historical(): function_grades_historical.ipynb

The monthly grade counts of each ticker.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/grades_historical_proof.md` (PASS,
2026-12-20). G1 (about 8 years) and G2 (missing months) are FMP's own data. N1 (the start month) is in the docstring.
Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 37 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report.

**3. Coverage proof:** [x] `reports/functions_checklist_2026-12-22/coverage_grades_1226.md` (2026-12-26): PASS for the
list of tickers and the dates.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-26) on synthetic data (FMP data is
internal); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read`, `_check_range`, `_ticker` and `_tickers`, and no public function. Does not use
`grades_consensus()`: the 2 FMP sources do not agree and must not be mixed. Counts: never converted.

**6. Human check:** [x] OK, operator, 2026-12-26

### usa_beneficial_ownership(): function_usa_beneficial_ownership.ipynb

The Schedule 13D and 13G reports under a ticker. Each filing gives only the rows of its newest read (Control and the
operator, 2026-12-26: the table keeps old copies, 20 % of the rows). The default reads all the tickers of the company
(72 companies have reports under 2 or more tickers, and 82 % of these filings are under only one of them).
own_only (operator decision of 2026-12-20): by default only the reports about the company of the ticker.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/beneficial_ownership_proof.md` (PASS,
2026-12-20). The rows about other issuers are measured (8 % of the rows, 991 tickers); the default leaves them out. N1
(the order ties) is fixed: transaction_hash is the last ORDER BY column. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 58 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report. The loader keeps the old reads and has some wrong
old rows (backlog of Backend): the function does not give them when a newer read of the filing is there.

**3. Coverage proof:** [x] `reports/functions_checklist_2026-12-22/coverage_beneficial_ownership_1226.md`, last section
(2026-12-26): PASS for the newest read of each filing, all the tickers of one CIK, and the warning. The proof before it: `reports/coverage_2026-12-22/reproof_beneficial_ownership.md`
(2026-12-22): PASS for the default own_only=True. O1 (a changed CIK hides old reports with no sign): the function gives
a warning, by the rule of `reports/coverage_2026-12-22/o1_cik_cause.md`, on all the dates and all the tickers of the
company.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-26) on synthetic data; the
docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_check_range`, `_read` and `_ticker`, and no public data function. Does not use
`usa_filings()` for the older CIKs: it repairs only 4 of the 19 tickers with an empty list; the warning tells the caller.
Share counts and percent: never converted.

**6. Human check:** [x] OK, operator, 2026-12-26

### actively_trading(): function_actively_trading.ipynb

The symbols that traded on a date (the operator, 2026-12-26: the function must have an as-of date). 75,759 symbols in the
table on 2026-12-26; 72,363 of them trade.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/actively_trading_proof.md` (PASS,
2026-12-20). Note N1 (the reach of the table). Target: `reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 53, with
a weekly read in place of a daily one (operator, 2026-12-22: weekly is enough). No load gap.

**2. Backend clean:** [x] no open code finding in the Coverage report. Limit of the loader: a symbol that stopped and came
back keeps only its first date.

**3. Coverage proof:** [x] `reports/functions_checklist_2026-12-22/coverage_stock_list_1227.md` (2026-12-27): PASS for the
rule, the first date, the read date and the docstring.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-27) on synthetic data (FMP data is
internal).

**5. Reuse check:** [x] uses `_read`, `_ticker` and `today_et`, and no public function. No amounts.

**6. Human check:** [x] OK, operator, 2026-12-26

### stock_list(): function_stock_list.ipynb

The stocks that have daily prices in the database (the operator, 2026-12-26), in place of the full FMP list: 16,366 on
2026-12-27, 3,571 US and 12,795 foreign.

Added on 2026-12-27 (the operator asked for it): `listing_ended`, `new_ticker`, and the stocks that moved to the Texas
Stock Exchange. The Coverage proof and the human check of this addition:

- [x] Coverage: the days of `listing_ended` against the stored 8-K filings (items 2.01 and 3.01) and public releases.
  `reports/stock_list_stopped_2026-12-27/COVERAGE.md` (2026-12-28): 31 of 33 days right, 1 not proved to the day, 1 wrong
  (10 days late). The wrong day is corrected: the end is now the earlier of the end day and the day of the new ticker.
- [x] Human check of the addition: OK, operator, 2026-12-28.

**1. Desired coverage:** [x] `reports/functions_checklist_2026-12-22/coverage_stock_list_1227.md`, last section
(2026-12-27): PASS, each stock with daily prices is in the list. Target of the operator (2026-12-26): all the stocks in the
database.

**2. Backend clean:** [x] the same report: no fault in reference.international_listings. No job writes this table: it is a
load by hand (2026-12-26).

**3. Coverage proof:** [x] the same report, last section: PASS for the 16,366 rows with their 6 fields.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-27) on synthetic data (FMP data is
internal).

**5. Reuse check:** [x] uses `_read` and `_ticker`, and no public function. It joins the tables in SQL: `etf_list()`,
`company_profiles()` and `actively_trading()` would each read a full table. `delisted_companies()` and
`symbol_changes()` are not finished, thus it reads their tables directly. No amounts.

**6. Human check:** [x] OK, operator, 2026-12-26

### usa_industry() and usa_industries(): function_usa_industry.ipynb

Coverage report: `reports/coverage_2026-12-09/industry.md`. Plan row: IND-F.

`filings.industry_classification` holds the SEC list of SIC codes: 444 codes (`source = 'edgar'`), each with its
industry title and its SEC office. The main repo loaded it from the SEC on 2026-12-06 (SIC-SEC; before, the rows came
from FMP) and reads it again each Saturday. The SIC code of each company is in `filings.sec_companies`, which the
nightly filings poll fills. On 2026-12-11 it holds 3,592 CIKs: 3,526 with a SIC code and 3,458 with tickers.
`usa_industry()` finds the CIK of a ticker in the tickers of `filings.sec_companies` first (the highest CIK if 2 rows
hold it), else it takes the CIK of the latest filing of the ticker in `filings.filings`. The functions read only the
SEC rows. The notebook shows made-up companies (`_synthetic_usa_industry.py`) with 6 real lines of the SEC list.

**1. Desired coverage** (section 6 of the Coverage report):

- [x] 1. The SIC list: 444 of 444 codes.
- [x] 2. The current SIC code of each polled ticker that is in SEC's map and whose company has a SEC SIC code:
      `filings.sec_companies` filled by the poll (first on 2026-12-09).
- [x] 3. The SIC code of a polled ticker with no in-scope filing (PFBC, TLWR, VRSA; gap 1, finding A). Main repo
      #356 and #357 store the SEC tickers in `filings.sec_companies`, and arora_data reads them first (2026-12-11).
- [x] 4. Renamed tickers (BKH, KPTI, RLYB; gap 2, finding B). 2026-12-22: the 3 are inactive in the registry.
      `usa_industry()` finds them through their filings, with a note since 2026-12-27. N1 (active stocks in no
      `filings.sec_companies` row): 11 on 2026-12-27, and 2 of them have filings. The docstring states the limit by kind.
- Not available from SEC: a SIC code for BDCs, closed-end funds and banks that file with their bank regulator (63
  CIKs, 74 tickers on 2026-12-09), for example PFBC (Preferred Bank). SEC gives `sic` "" or "0000", and
  `usa_industry()` gives `sic_code` None. Also not available: SIC history (SEC gives only the current SIC) and NAICS codes.
- Not desired unless the operator asks: company counts over all SEC filers.

**2. Backend clean** (findings of the report):

- [x] A (medium). No ticker to CIK link except `filings.filings`. Fixed: main repo #356 (migration 150) and #357 store
      the SEC tickers; arora_data `usa_industry()` reads them first, with `filings.filings` as the fallback.
- [x] B (medium). Renamed registry tickers stay active, and the poll skips them. 2026-12-22: the 3 tickers of the
      report are inactive now. 2026-12-27: the note of `usa_industry()` says that the ticker can be old and names the
      stored SEC tickers. For companies with no stored SEC ticker (such as BKH) it says that none is stored.
      Closed by the operator in writing, 2026-12-27: the note is enough for `usa_industry()`. The general rule for
      renames in the main repo is not built.
- [x] C (low). A missing `sic` key wipes the stored code. Main repo #357 says that it fixes this; not yet checked.
      Checked in the code by Coverage (`reports/coverage_2026-12-20/main_industry_proof.md`): fixed.
- [x] D (low). `sec_companies` rows never leave, so `usa_industries()` counts keep CIKs of tickers that left. That is
      right, and the docstring says it. On 2026-12-27, 21 CIKs have only inactive tickers and 135 have no stored ticker.
- [x] E, F, G (info). Dropped by the operator in writing, 2026-12-27.
- [x] H (low, Functions). The `usa_industry.py` text: the docstrings, the note and the `ValueError` text now give the
      real state (2026-12-11).

**3. Coverage proof:** [x] `reports/coverage_2026-12-27/usa_industry_proof.md` (2026-12-27): PASS. 6,643 of 6,643 tickers and the 444
codes are equal to the stored SEC rows. Its text point (ETFs have no answer) is in the docstring. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 10.

**4. Notebook, docstring and tests:** [x] the first notebook run and the docstring (2026-12-06). [x] The
rerun of 2026-12-27, with a key for each column and an old ticker.

**5. Reuse check:** [x] `filings.filings` is already its second source of the CIK, in SQL. No amounts. It uses no public
function (condition 7).

**6. Human check:** [x] OK, operator, 2026-12-27

### usa_insider_trades(): function_usa_insider_trades.ipynb

Plan: `reports/functions_onDemand_2026-12-18/PLAN.md` (FN-ONDEMAND, phase P2). No table: the function reads the
content of each Form 3, 4 and 5 from SEC at call time (operator decision of 2026-12-18), with the main repo's parser
(`form345.py`, 07f1754). The filing list comes from `filings.filings` (Forms 4 and 4/A) and from the SEC submissions
JSON (Forms 3 and 5). SEC data is public, thus the notebook shows real values.

**1. Desired coverage:** [x] the P2 pilot (2026-12-19, 5b99c11): the full Form 3/4/5 history of AAPL, ERIE, CLH,
COMP and GE. `reports/functions_onDemand_2026-12-18/pilot/RESULT.md`: 11,465 filings, 32,819 rows, 0 refusals; 417
real Form 3, 3/A and 5 filings parse. 11,498 SEC calls in the day, 0 HTTP 403. 171 filings of 2001-2003 with no XML
are before the start dates (rule I2).

**2. Backend clean:** [x] nothing to load. Mig 153 (main repo PR #362) dropped the 4 `filings.insider_*` tables and
`form345.py`.

**3. Coverage proof:** [x] `reports/coverage_2026-12-19/insider_trades_proof.md` (2026-12-19): PASS. 60 filings
(244 rows) against the SEC XML: 0 value and 0 row-count differences. The `filings.filings` index of Forms 4 and 4/A
(2004 on) against the SEC submissions JSON: 10,798 against 10,798. The rerun from the cache gives the pilot counts. The
one deviation (the owners in CIK order, not in the filing order) is closed in 21b5169. This proof is from before the
change of 2026-12-26 (Forms 3 and 5 also from another CIK of the ticker), and its index check has only Forms 4 and 4/A.
[x] `reports/sec_text_2026-12-26/XOM_FORMS_3_5.md` (2026-12-26): PASS for the Forms 3, 3/A and 5 of XOM, a ticker
with 2 CIKs: 12 filings at SEC, 12 from the function, none two times, and the 21 rows are equal to the XML files.

**4. Notebook, docstring and tests:** [x] the first notebook run (2026-12-19 13:10 ET) and the rerun after the
owner-order fix (2026-12-19 13:44 ET, 21b5169), both from the cache: 0 SEC calls, 0 errors, no User-Agent or email in
the outputs. The docstring and the offline tests are in P2 (b6f5db0) and its fixes (5b99c11, 21b5169). The key of the
columns (2026-12-26) is in the notebook and in the docstring of `InsiderTrade`. [x] The run of the first table for the
key (2026-12-26 00:31 ET): from the cache, 0 SEC calls, 0 errors, the same 172 lines in 61 filings. The other tables are
from the run of 2026-12-19. The change of the filing list has offline tests and 1 production test (2026-12-26).

Known limit: when a ticker goes to another company, the filings of the old company can come under it for some months.
SATS was EchoStar before, and `filings.filings` has EchoStar filings under SATS to 2026-11-09. `issuer_cik` and
`issuer_name` show the company. When the stored filings of an old CIK that is not active overlap in time with the next
CIK, a later Form 3 or 5 of the old one can be missing.

**5. Reuse check:** [x] uses `usa_filings()`, `usa_industry()` and `_sec`. No quote: the form has no currency field; an SEC
text that sets the currency would make it known. Does not use `stock()` or `splits()`: the rows are as filed.

**6. Human check:** [x] OK, operator, 2026-12-26

### usa_filing_numbers(): function_usa_filing_numbers.ipynb

The name was `usa_company_facts()` until
2026-12-26 (the operator approved the new name).

Plan: `reports/functions_onDemand_2026-12-18/PLAN.md` (FN-ONDEMAND, phase P3, rules X1-X6). No table: the function
reads the SEC companyfacts JSON of one company at call time (operator decision of 2026-12-18), one call for each
company, and keeps it in the disk cache until `filings.filings` has a newer filing with XBRL for that CIK. SEC data is
public, thus the notebook shows real values.

**1. Desired coverage:** [x] the P3 pilot (2026-12-19 16:39 ET, 1edca9d): the 6 CIKs of the Coverage sample (JPM,
AAPL, CLH, ERIE, ASML, COMP). `reports/functions_onDemand_2026-12-18/pilot_p3/RESULT.md`: 6 SEC calls, all HTTP 200,
0 refusals. 5 fact counts equal `reports/coverage_2026-12-18/_src/samples.txt` (for example COMP 7,547). JPM has
55,879 against 55,850: 29 new 424B2 facts of 2026-12-18, filed after the Coverage fetch, and 1 frame that moved to a
newer fact. 0 facts lost.

**2. Backend clean:** [x] nothing to load. The main repo stores no XBRL facts.

**3. Coverage proof:** [x] `reports/coverage_2026-12-19/company_facts_proof.md` (2026-12-19): PASS. 143,990 rows of
the 6 companies against an own parse of the cached SEC files: 0 differences in 14 fields. The values, row counts,
cache key and rerun pass. The one deviation (the docstring text on frame: SEC gives each frame to one fact only) is
closed in this change.

**4. Notebook, docstring and tests:** [x] the first notebook run (2026-12-19 16:39 ET, outputs in 21226d1) from the
cache of the pilot: 0 SEC calls, 0 errors, no User-Agent or email in the outputs. The docstring and the offline tests
are in P3 (3ef0fdb) and its fix (1edca9d). Test fixture: the real COMP companyfacts file of 2026-12-18. The rerun with
the new name (2026-12-26), from the cache: 0 SEC calls, 0 errors, the same values.

**5. Reuse check:** [x] uses `usa_industry()`, `_read`, `_sec`, `forex()` and `_fxconv` (quote, operator decision D1 of
2026-12-22: value stays as filed, and quote_value has the amount at the close of end). The notebook has no quote cell:
it shows real SEC data, and a converted value would publish an FMP rate.

**6. Human check:** [x] OK, operator, 2026-12-26

### usa_current_reports(): function_usa_current_reports.ipynb

Plan: `reports/functions_onDemand_2026-12-18/PLAN.md` (FN-ONDEMAND, phase P4, rules E1-E5). No table: the function
reads the main document, the filing header and each EX-99 exhibit of each 8-K at call time (operator decision of
2026-12-18). The filing list and the item codes come from `filings.filings`. SEC data is public, thus the notebook
shows real values.

**1. Desired coverage:** [x] the P4 pilot (2026-12-20, a go of the operator): 100 8-Ks of 10 tickers, 255 SEC calls.
`reports/functions_onDemand_2026-12-18/pilot_p4/RESULT.md`: the gate passes (the item headings give the item codes on
95 of 98 judged filings, 96.9 %), and the 2 refusals are listed with their rules. The code handles both cases since
2026-12-20 (a0db6ac). 50 of the 100 filings have no header page at SEC, thus no exhibit rows: the docstring says it.

**2. Backend clean:** [x] nothing to load. The main repo stores only the item codes (`filings.filings.items`).

**3. Coverage proof:** [x] `reports/coverage_2026-12-20/main_current_proof.md` (P4-PROOF, 2026-12-20): PASS. 191 of
191 item rows and 31 of 31 exhibit rows against the SEC files of the pilot. The 2 low notes are fixed (2026-12-22):
P4-N1 (a full-submission `.txt` gives no SEC header block) and P4-N2 (its last item ends at the next document). The
proof is from before these 2 repairs and the 2 fallbacks of condition 1. QA 2 ran the 100 pilot filings again on
2026-12-27, from the saved pages with SEC closed: 99 give the same rows, and 1 is better (it gives its items now).

**4. Notebook, docstring and tests:** [x] the first notebook run (2026-12-26): the 3 filings of Apple from 2026-09-01 to
2026-12-18, 5 SEC calls (a go of the operator), then a run from the cache with 0 SEC calls and 0 errors. The code and
the offline tests are in P4 (no SEC call). Test fixtures: the real main document, EX-99.1 and filing header of the AAPL 8-K
0000320193-26-000024, and the real filing header of the BRC 8-K 0001213900-26-125525.

**5. Reuse check:** [x] uses `usa_filings()`, `usa_industry()` and `_sec`. Text only, no amounts.

**6. Human check:** [x] OK, operator, 2026-12-27

### share_float(): function_share_float.ipynb

One row for each week since 2026-06, dated on its Friday.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/share_float_proof.md` (PASS, 2026-12-20)
and `reports/coverage_2026-12-20/reproof_share_float.md` (PASS: G1 is fixed for the universe, 15 stale active tickers
are explained). One wrong float of FMP was open: the rule of 2026-12-28 in item 2 covers it. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 42 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] accepted by the operator, 2026-12-29: until 2026-12-19 the weekly read was cut, thus about
1,470 of 3,636 active stocks have fewer than 15 rows. FMP gives no history, so they cannot be read again (the docstring
says so). In place of a float that FMP copied from another ticker of the same company, the function gives the last good
float of the ticker with a warning on each call, or None when it has none: one general rule in the function (operator,
2026-12-28; the float on any date and the last good value: operator, 2026-12-29), with no change in the table. The rule
does not find each copy (see the docstring). The 13 delisted tickers are inactive (2026-12-21). On 2026-12-28 only 1
active US stock has an old last row and 1 has none.

**3. Coverage proof:** [x] `reports/coverage_2026-12-28/proofs_share_float_company_notes.md` (PASS, 2026-12-28), before
the rule for a copied float. [x] With the rule: `reports/coverage_2026-12-29/share_float/RESULT.md` (PASS, 2026-12-29:
285 tickers, 0 differences). [x] The last good value: `reports/coverage_2026-12-29/share_float/RESULT.md`, last part
(PASS, 2026-12-29).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors on synthetic data (FMP data is internal) and
on real data (2026-12-29); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_readers`. Share counts: never converted.

**6. Human check:** [x] OK, operator, 2026-12-29

**Change of 2026-12-29: one row for each week, dated on its Friday.** Decided by the operator. The date of FMP is in
the new column `value_date`. A week with no stored value has no row (operator, 2026-12-30: no repeated weeks). The marks
above are for the version before this change.
Limits, accepted by the operator on 2026-12-30, if QA and Coverage pass this version:
1. The date that FMP gives is up to 4 days before the Friday or 2 days after it.
2. About 35 % of the weeks of the active stocks have no row, almost all before 2026-12-20.
[x] Coverage proof (2026-12-30). [x] The notebook on real data.
[x] The operator, 2026-12-30: "looks good" for the notebook of the version with the repeated weeks. The operator then
ordered their removal, and said yes to the publication of the new version.

### usa_executive_compensation(): function_usa_executive_compensation.ipynb

370,997 rows of 2,959 tickers on 2026-12-28.

Coverage finding E1
(`reports/coverage_2026-12-22/nightly_check.md`): 44,544 groups with 47,133 extra rows are the same person, year and position,
with a text that differs only in punctuation, spaces or letter case. Decided by the operator (2026-12-22): a
clean-up in the table (Backend), and no rule in the reader. It ran: 45,471 rows are deleted, with a backup. 1,658 rows stay
on purpose (`reports/exec_pay_twins_2026-12-22/PLAN.md`), because no rule shows which row is right.

The rule of the operator (2026-12-28), in the function only: one row for each person and year, from the newest filing.
Two rows of this filing with equal amounts become one, and rows with different amounts stay. When it is not clear that
two names are one person, both stay.

**1. Desired coverage:** [x] Coverage report: `reports/coverage_2026-12-20/executive_compensation_proof.md` (PASS,
2026-12-20) and `reports/coverage_2026-12-20/reproof_executive_compensation.md` (PASS: D1, the duplicate rows, is
fixed). The old text is removed from the docstring, the README and the notebook. Target:
`reports/coverage_2026-12-21/DESIRED_COVERAGE.md` row 49 (a proposal of Coverage). No load gap.

**2. Backend clean:** [x] accepted by the operator, 2026-12-29: the known limits. A sum can still count a person two
times (5,479 persons and years have 2 or more rows with different amounts from one filing), and an amount can be wrong
at FMP (141 and 120 persons and years, see the docstring). The function gives 254,551 of the 370,997 rows (2026-12-29).
Also accepted by the operator, 2026-12-29: the four cases in which two persons with similar names can look like one (see
the docstring).
The table keeps the 1,658 held rows of E1 (see above). New loads write into the stored row (PR 386).

**3. Coverage proof:** [x] the report of item 1: no backfill after it, only the regular runs. [x] After the clean-up of
E1: `reports/coverage_2026-12-28/proofs_notes_pay_valuation.md` (PASS, 2026-12-28, 370,997 of 370,997 rows), before the
rule. [x] With the rule: `reports/coverage_2026-12-29/pay/RESULT.md` (PASS, 2026-12-29: all rows, and 50 pairs read by
hand).

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors on synthetic data (FMP data is internal) and
on real data (2026-12-29); the docstring states the facts of the Coverage report, with its corrections.

**5. Reuse check:** [x] uses `_read` and `_ticker`; no other function compares names of persons. No quote
(Control, D2): the table has no currency; a stored currency would make it known. Does not use `usa_filings()`: it has no proxy statements.

**6. Human check:** [x] OK, operator, 2026-12-29

### usa_company_notes(): function_usa_company_notes.ipynb

New source since 2026-12-29 (decision of the operator, 2026-12-28): the cover page of the last 10-K, 10-Q or 20-F at SEC
in place of the list of FMP, which has no date and is wrong for some companies. The function takes a date. The table
reference.company_notes is not used any more.

**1. Desired coverage:** [x] Coverage, 2026-12-29: the function takes the right report in 240 of 240 calls (60 companies,
4 dates). Accepted by the operator, 2026-12-29: "Yes I accept the limits". After this check, the choice of the report
changed (2026-12-29): the reports of the company that has the ticker now come first, also those under another ticker of
it. The new choice was compared with the old one for all tickers on 33 dates: the report changes only where the old one
was of another company, was missing, or was not the newest.
The changed rule (another company's report, with a warning, only when the company of today has none yet) is accepted by the
operator, 2026-12-29: "yes, I accept the changed rule".

**2. Backend clean:** [x] no table of its own: it reads the filing list (filings.filings).
The limits in the docstring (reports from 2019; as new as the last report; a subsidiary is not always named; no Form
40-F; only securities on an exchange) are accepted by the operator, 2026-12-29: "Yes I accept the limits".

**3. Coverage proof:** [x] Coverage PASS, 2026-12-29: 14 covers of 13 companies that the parser had not seen, 83
securities, 0 differences (title, symbol, exchange). Not in these covers: a security with a named subsidiary. Only the
covers that were used to write the parser show this case.

**4. Notebook, docstring and tests:** [x] the notebook runs with 0 errors (2026-12-29) on real SEC data (public); the
docstring gives the rules and the limits.

**5. Reuse check:** [x] uses `usa_industry` (the ticker), `_readers` and `_sec` (the SEC call and the cache). Its own
query on filings.filings, because `usa_filings()` reads one ticker, and a company can have its reports
under another one. Text only, no amounts.

**6. Human check:** [x] OK, operator, 2026-12-29: "looks good to me" (the notebook).
