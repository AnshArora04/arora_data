# arora_data

A typed, read-only Python function library that turns the AroraFund market-data platform into research-ready series:
Treasury curves, FRED, BLS and BEA macro data, New York Fed rates and Fed holdings, repo and money market funds,
federal debt, FX, commodities, crypto, equity indexes and Damodaran country risk.

```python
from datetime import timedelta
from arora_data.dates import today_et
from arora_data.sync import country_risk_premium, forex, fred, usa_treasury_curve

week = today_et() - timedelta(days=7)

usa_treasury_curve("4Y", week, method="monotone_convex")  # par yield and zero rate at 4 years, per day
fred("effective fed funds rate", week)                # by FRED id ("DFF") or by name, any case
forex("USD", "CAD", week)                             # daily FX bars
country_risk_premium("TUR")                           # the Damodaran edition in force today
```

## The platform behind it

AroraFund is a market-data platform I build and run on my own. Its ingestion code is private; this repository is the
research layer on top of it.

| | |
|---|---|
| Sources | 20, including FMP, FRED, SEC EDGAR, BLS, BEA, CFTC, FINRA, DBnomics, the NYT API and Damodaran |
| Storage | 115 tables in Supabase PostgreSQL, about 112M rows |
| Coverage | Equities, fundamentals, SEC filings, institutional positioning, FX, rates, commodities, macro and alternative data |
| Scheduling | About 75 daily and weekly jobs on Celery and Redis, with a FastAPI service |
| Data quality | Validation sweeps, an independent watchdog, and daily status emails on freshness and data quality |

```mermaid
flowchart LR
  SRC["20 data sources<br/>market · macro · filings · positioning"] --> ING["Ingestion<br/>Celery beat · ~75 jobs"]
  ING --> DB[("Supabase PostgreSQL<br/>116 tables · ~112M rows")]
  ING --> DQ["Validation sweeps<br/>watchdog · status emails"]
  DQ --> DB
  DB -->|readonly_user, read-only transactions| LIB["arora_data<br/>(this repo)"]
  LIB --> NB["Research notebooks"]
```

### How it runs

Five services on Railway. `beat` puts each scheduled job on the Redis queue and `worker` runs it, writing to Supabase.
The `watchdog` runs on its own, so a stuck worker can't silence it: it checks the data's freshness and the queue's
depth, and emails an alert when either goes wrong.

```mermaid
flowchart TB
  SRC["20 data sources"]
  subgraph RW["Railway"]
    direction TB
    beat["<b>beat</b><br/>Celery beat: schedules the jobs<br/><i>+ volume</i>"]
    api["<b>api</b><br/>FastAPI service"]
    watchdog["<b>watchdog</b><br/>independent monitor, every ~20 min"]
    redis[("<b>Redis</b><br/>job queue and cache<br/><i>+ volume</i>")]
    worker["<b>worker</b><br/>Celery worker: runs the jobs"]
  end
  DB[("<b>Supabase PostgreSQL</b><br/>116 tables · ~112M rows")]
  MAIL["Email"]

  SRC --> worker
  beat -- "queues jobs" --> redis
  api -- "cache" --> redis
  watchdog -- "queue depth" --> redis
  redis -- "delivers jobs" --> worker
  worker -- "writes" --> DB
  api -- "reads" --> DB
  watchdog -- "reads" --> DB
  worker -- "daily status email" --> MAIL
  watchdog -- "alerts" --> MAIL
```

### The database

115 tables in 19 schemas, about 112M rows (Postgres's own row estimates, November 2026; they do not include
`market.international_prices`, a history load of December 2026). Green schemas are the
ones `arora_data` reads (all 13 tables of `indicators`); a dashed border means it reads only some of their rows so far
(`panels`: the CFTC rows, not the FINRA rows).

```mermaid
flowchart LR
  subgraph PR["Prices"]
    direction TB
    market["<b>market</b><br/>14 tables · 38.1M rows, without international_prices<br/>stocks, dividends, splits, sector data<br/><i>stock(), splits(); industry_pe_history() and more (unfinished)</i>"]
    equity_indexes["<b>equity_indexes</b><br/>1 table · 0.5M rows<br/><i>index()</i>"]
    forex["<b>forex</b><br/>1 table · 1.0M rows<br/><i>forex()</i>"]
    commodities["<b>commodities</b><br/>1 table · 0.4M rows<br/><i>commodities()</i>"]
    crypto["<b>crypto</b><br/>1 table · 51K rows<br/><i>crypto()</i>"]
  end
  subgraph CO["Companies"]
    direction TB
    reference["<b>reference</b><br/>25 tables · 2.3M rows<br/>tickers, profiles, peers<br/><i>usa_mergers_acquisitions(), stock_list(), actively_trading() and 3 more; company_profiles() and 9 more (unfinished)</i>"]
    fundamentals["<b>fundamentals</b><br/>19 tables · 3.3M rows<br/>statements, ratios, segments<br/><i>income_statements() and 10 more (unfinished)</i>"]
    estimates["<b>estimates</b><br/>9 tables · 2.9M rows<br/>consensus, grades, targets<br/><i>analyst_grades(), analyst_rating_counts(); consensus_estimates() and 4 more (unfinished)</i>"]
    filings["<b>filings</b><br/>3 tables · 1.9M rows<br/>SEC filing metadata, SIC codes<br/><i>usa_filings(), usa_industry()</i>"]
    transcripts["<b>transcripts</b><br/>1 table · 0.1M rows<br/>earnings calls<br/><i>transcripts() (unfinished)</i>"]
  end
  subgraph OW["Ownership and positioning"]
    direction TB
    ownership["<b>ownership</b><br/>5 tables · 47.8M rows<br/>13F positions<br/><i>usa_institutional_holdings() (unfinished)</i>"]
    holdings["<b>holdings</b><br/>4 tables · 9.5M rows<br/>ETF and fund holdings<br/><i>usa_fund_holdings(), usa_etf_holdings() (unfinished)</i>"]
    panels["<b>panels</b><br/>2 tables · 3.7M rows<br/>CFTC COT, FINRA short volume<br/><i>cftc_cot(), cftc_contracts() (unfinished)</i>"]
    gov["<b>gov</b><br/>4 tables · 2.1M rows<br/>insider and Congress trades<br/><i>usa_beneficial_ownership(); usa_congress_trades() and usa_fmp_insider_trades() (unfinished)</i>"]
  end
  subgraph MA["Macro"]
    direction TB
    macro["<b>macro</b><br/>4 tables · 0.3M rows<br/><i>fred(), usa_treasury(), Damodaran</i>"]
    indicators["<b>indicators</b><br/>13 tables · 0.8M rows<br/><i>usa_bls(), usa_bea(), usa_nyfed(), usa_treasury_fiscal(), usa_ofr(), usa_eia(), usa_usda(), dbnomics() (unfinished), usa_census() (unfinished), usa_ici() (unfinished)</i>"]
  end
  subgraph EV["Events and news"]
    direction TB
    events["<b>events</b><br/>4 tables · 73K rows<br/>earnings, dividend, IPO calendars<br/><i>earnings_calendar() and 3 more (unfinished)</i>"]
    news["<b>news</b><br/>3 tables · 68K rows<br/>NYT articles<br/><i>news() (unfinished)</i>"]
    feeds["<b>feeds</b><br/>2 tables · 1K rows<br/>SEC, FDA, NHTSA events<br/><i>usa_events() (unfinished)</i>"]
  end
  PR ~~~ CO ~~~ OW ~~~ MA ~~~ EV
  market ~~~ equity_indexes ~~~ forex ~~~ commodities ~~~ crypto
  reference ~~~ fundamentals ~~~ estimates ~~~ filings ~~~ transcripts
  ownership ~~~ holdings ~~~ panels ~~~ gov
  macro ~~~ indicators
  events ~~~ news ~~~ feeds

  classDef read fill:#d3f0dc,stroke:#2e8b57,color:#111
  classDef part fill:#eef7f0,stroke:#2e8b57,stroke-dasharray:4 3,color:#111
  class equity_indexes,forex,commodities,crypto,macro,indicators read
  class panels,filings,feeds,holdings,ownership,fundamentals,reference,estimates,gov,transcripts,news,events,market part
```

## Functions

Every function is `async`; `arora_data.sync` has a blocking version of each for notebooks and scripts. Results are
pydantic models, and `arora_data.frames.to_df` turns a list of them into a Polars DataFrame.
Join two of these tables with `pl.concat(tables, how="vertical_relaxed")`: the plain `pl.concat` rounds, with no
error, to the decimals of the first table.

| Function | Returns |
|---|---|
| `usa_treasury(start, end=None, tenor=None)` | Treasury par yields by tenor, or every tenor. When the newest stored day is more than 10 business days old, it gives no rows and one warning |
| `usa_treasury_curve(maturity, start, end=None, method="flat_forward")` | Par yield and zero rate at any maturity from 1M to 30Y. When the newest stored day is more than 10 business days old, it gives no rows and one warning |
| `fred(series, start, end=None)`, `fred_series()` | 120 curated FRED series, by id or name. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `usa_bls(series, start, end=None)`, `usa_bls_series()` | BLS series, by id or name. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `usa_bea(series, start, end=None)`, `usa_bea_series()` | Six BEA NIPA datasets, by id or name. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `usa_nyfed(series, start, end=None)`, `usa_nyfed_series()` | New York Fed reference rates (SOFR, EFFR...) and the Fed's holdings by type, by id or name. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `usa_treasury_fiscal(series, start, end=None)`, `usa_treasury_fiscal_series()` | Treasury's daily federal debt (Debt to the Penny) and its two parts, by id or name. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `usa_ofr(series, start, end=None)`, `usa_ofr_series()` | The OFR Short-term Funding Monitor (repo, money market funds, primary dealers, reference rates, Treasury yields) and the OFR Financial Stress Index, by id or name. The series list gives an `ended` flag (no value in the last 120 days) and the shared `stale` flag, and an ended or stale series gives no rows and one warning |
| `usa_eia(series, start, end=None)`, `usa_eia_series(dataset=None, frequency=None)` | EIA energy data: monthly crude, product and Henry Hub spot prices and US crude production; weekly petroleum stocks, refinery utilization, product supplied and natural gas storage. By id or name; the series list filters by dataset or frequency. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `usa_usda(series, start, end=None)`, `usa_usda_series(dataset=None, frequency=None)` | USDA NASS agriculture data: the US production, yield, acreage and price received for corn, soybeans, wheat, cotton, cattle, hogs and milk, yearly and monthly; grain stocks and livestock inventories; slaughter, milk production, soybean crush and corn for fuel alcohol; and the NASS crop forecasts of corn, soybeans, wheat and cotton. By id or name; the series list filters by dataset or frequency. The series list gives a stale flag, and a stale series gives no rows and one warning |
| `dbnomics(series, start, end=None)`, `dbnomics_series(dataset=None, frequency=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). International macro series via DBnomics (OECD leading indicators and confidence, Eurostat, BIS, AMECO, World Bank and ECB). By id or name; a stale series gives no rows and one warning. The series list gives each series' country and a stale flag, and filters by dataset or frequency |
| `usa_census(series, start, end=None, dataset=None)`, `usa_census_series(dataset=None, frequency=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). US Census Bureau data: the Annual Survey of Manufactures, the Business Dynamics Statistics, the Annual Survey of Public Pensions and monthly goods trade by end-use category. By id or name, with `dataset=` for an id in two datasets; the series list gives each series' table, an ended flag and a stale flag, and filters by dataset or frequency. An ended or a stale series gives no rows and one warning |
| `usa_ici(series, start, end=None)`, `usa_ici_series(dataset=None, frequency=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). ICI weekly money market fund total net assets, for all funds, institutional and retail, by fund category. By id (`retail.total`) or name; the series list gives the 2 parts of each id and a stale flag, and filters by dataset or frequency. A stale series gives no rows and one warning. ICI data is for internal use only: the public outputs are synthetic |
| `cftc_cot(contract, start, end=None, dataset=None)`, `cftc_cot_series(dataset=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). CFTC Commitments of Traders: the weekly futures positions of each trader group, from the legacy report (1986 on) and the disaggregated report (2006 on), with the numbers of traders and the shares of the 4 and 8 largest traders from 2026-06-16. By CFTC contract code, with `dataset=` for a code in both reports; the contract list gives each contract's report dates and a stale flag, and filters by dataset. A stale contract gives no rows and one warning |
| `usa_filings(ticker, start, end=None, form=None)`, `usa_filings_series()` | SEC EDGAR filings of each company: form, filing date, report period, CIK, accession number, the link to the filing at www.sec.gov, the acceptance time (US/Eastern; not the filing date), the 8-K item codes, the XBRL flag and the size. The complete history from the start of EDGAR (1994). By ticker, with `form=` for one form ("4", "8-K", "10-Q", "10-K", the amendments, 20-F, 40-F, 6-K and 27 forms in all); `form="13F"` gives each 13F form (13F-HR, 13F-HR/A, 13F-NT ...); the series list gives the tickers. The functions give the list of the filings, not their content; for the content see `usa_insider_trades()`, `usa_filing_numbers()` and `usa_current_reports()`, and 2 unfinished functions: `usa_report_sections()` and `usa_institutional_holdings()` (the 13F positions of 72 managers) |
| `usa_events(provider=None, start=None, end=None, ticker=None, payload=False)`, `usa_events_series()` | **UNFINISHED** (see `notebooks/unfinished/README.md`). Dated events of US government agencies: SEC press releases (each day from 2026-04), openFDA drug recalls (each day from 2026-04) and NHTSA vehicle recalls of 5 automakers (one load, 2021 to 2026-06). Each event has its date, type, title, summary, link and the tickers that it names. Filter by provider, dates or ticker; the record of the source only with `payload=True`. The series list gives each feed's number of events and its first and latest dates |
| `usa_fund_holdings(fund, date=None, quote=None)`, `usa_fund_holdings_series()`, `usa_etf_holdings(etf, date=None, quote=None)`, `usa_etf_holdings_series()` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The holdings of US mutual funds and ETFs from the public SEC report of each fiscal quarter (Form N-PORT), line by line: the holding's ticker, name, CUSIP and ISIN, the number of shares or the face amount, the value in US dollars and the part of the fund in percent. With `quote` (such as "EUR"), a fund row has the converted value in `value_quote` and keeps `value_usd`; an ETF row has it in `market_value`. About 187 flagship mutual funds (from 2019) and 4,750 ETFs (from 2023, 1 to 4 reports each). One report: the latest on or before `date`. The series lists give each fund and ETF with its number of reports and its first and latest report dates. SEC rows only |
| `usa_institutional_holdings(filer=None, ticker=None, date=None, quote=None)`, `usa_institutional_holdings_series()` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The 13F holdings of 72 large investment managers (superinvestors) from the public SEC report of each quarter (Form 13F-HR), one row for each position: the CUSIP, the ticker, the issuer, the number of shares or the principal amount, put or call, and the value in US dollars (or in `quote`, such as "EUR"). Most filers have the 4 quarters from 2025-12-31 to 2026-09-30. All the positions of one filer (by CIK), the position of each filer in one ticker, or both; one quarter: the latest on or before `date`. The series list gives each filer with its number of quarters and its first and latest quarter. SEC rows only |
| `usa_industry(ticker)`, `usa_industries()` | The SEC list of SIC codes (Standard Industrial Classification): 444 codes, each with its industry title and the SEC office that reviews its filings, and the number of companies (CIKs) of each code. The SIC code, title and office of one company, by ticker: the CIK that holds the ticker at SEC, else the CIK of its latest filing. The SIC code of each company comes from `filings.sec_companies` (the companies of the filings poll). The SEC gives no SIC code for some companies (BDCs, closed-end funds and banks that file with their bank regulator): then `sic_code` is None. A ticker that only a filing finds gives a `note`: it can be old. ETFs and some listed stocks have no answer and raise `ValueError` (see the docstring) |
| `usa_insider_trades(ticker, start, end=None, form=None)` | The lines of the SEC Forms 3, 4 and 5 of one company, from SEC EDGAR at call time (set `ARORA_SEC_USER_AGENT`, below): one row for each line of Table I (shares) and Table II (options and other derivatives), with the date, the transaction code, the shares, the price, the shares after the trade, the reporting owners (in the filing order) and the footnote texts. Exact numbers as in the XML. Forms 4 and 4/A from `filings.filings`, Forms 3 and 5 from the SEC filing list of the company. A first call for a long history takes minutes; the disk cache makes the next call fast. A filing that a cleaning rule refuses raises `ValueError` with the rule id and the accession |
| `usa_filing_numbers(ticker, tag=None, taxonomy=None, quote=None)` | The numbers that one company tagged in its SEC filings (XBRL facts), from the SEC companyfacts JSON at call time (set `ARORA_SEC_USER_AGENT`, below): one row for each reported value of the standard taxonomies (`us-gaap`, `ifrs-full`, `dei` and others), with the unit, the period, the exact value, the accession, the form and the filed date. A value that a later filing repeats is a row again with that accession, so the first-reported value stays (point-in-time use). With `quote` (such as "EUR"), `quote_value` has each amount at the closing rate of the last day of its period, and `value` stays as filed. No segments and no custom tags. One SEC call for each company. A company with no XBRL filing at SEC raises `ValueError` |
| `usa_current_reports(ticker, start, end=None, items=None, exhibits=True)` | The text of the SEC Forms 8-K and 8-K/A of one company, from SEC EDGAR at call time (set `ARORA_SEC_USER_AGENT`, below): one row for each item of the report (code `2.02`, the heading, the text) and one row for each EX-99 exhibit (the press release). The filing list and the item codes come from `filings.filings`, so the `items` filter sends no SEC call. About 3 SEC calls for each filing (1 with `exhibits=False`); the disk cache makes the next call fast. When the headings of a report do not give its item codes, the report is one row with code None and a warning. An old 8-K with no header page at SEC (or a header page that stays busy after the retries) gives its items only (50 of 100 filings in a test, all from April 2014 or before); a stored link that SEC does not serve now reads the full submission text; a paper filing, or a filing with no file at SEC, gives no row (a warning with the accession each). When the filings have more than one CIK (a new CIK, or another company with the same ticker), a warning names the CIKs. A filing that a cleaning rule refuses raises `ValueError` with the rule id and the accession |
| `usa_report_sections(ticker, start, end=None, form="10-K", sections=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The narrative sections of the SEC Forms 10-K and 10-Q of one company, from SEC EDGAR at call time (set `ARORA_SEC_USER_AGENT`, below): for a 10-K (and a 10-K405, until 2003) the Items 1 (business), 1A (risk factors), 1C (cybersecurity), 7 (MD&A) and 7A (market risk); for a 10-Q Part I Item 2 (MD&A) and Part II Item 1A (risk factors). One row for each section, with the heading and the text. One SEC call for each report (2 more when an item refers to the annual report, Exhibit 13); the disk cache makes the next call fast. A section that a report does not have gives no row and a warning; a paper filing gives no row and a warning. A report that a rule refuses raises `ValueError` with the rule id and the accession |
| `stock(ticker, start, end=None, quote=None)` | FMP daily stock bars, adjusted for splits: open, high, low, close and volume. Original price = close / `split_factor`. All the older prices change after a new split. `adjusted_close` is the close less the later dividends. Each day has its `price_return`, `dividend_return` and `total_return` (price + dividend) as a fraction. From 1990. One row for each Monday to Friday: on a holiday, the row has the last close, volume 0, returns of 0 and `filled` = True (about 261 rows a year, not 252). An open day with no stored bar, or with a price or a `split_factor` that did not pass our checks, has a row with no prices; when only the total return did not pass, `adjusted_close`, `dividend_return` and `total_return` are None. One warning names these days. The checks do not find each error: read the known limits in the notebook. One ticker or a list of tickers per call (one query), in any case and spacing ("BRK.B" is "BRK-B"). With `quote="EUR"` (any currency that `forex()` can price), open and close are converted with the rate of the day or the latest earlier rate, and high and low are None; the rate of a day is at most 7 days old, and a bar with no such rate has no prices and a warning. An unknown ticker raises `ValueError`; in a list with known tickers it gives a warning. FMP data is for internal use only: the public outputs are synthetic |
| `dividends(ticker, start=None, end=None, quote=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP dividends of one stock by ex-date: the amount per share, the amount adjusted for later splits, the record, payment and declaration dates, the yield and FMP's frequency label. Declared dividends have future ex-dates. `quote="EUR"` gives the amounts in another currency; a dividend that the price does not show has no amount then. FMP data is for internal use only: the public outputs are synthetic |
| `splits(ticker, start=None, end=None)` | FMP stock splits of one stock or a list of stocks: numerator new shares for denominator old shares (a reverse split has numerator < denominator), from 1930. FMP also lists many spin-offs as a split, with the change of the price as the ratio. FMP data is for internal use only: the public outputs are synthetic |
| `sector_pe(sector, start, end=None, exchange=None)`, `sector_performance(sector, start, end=None, exchange=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP daily P/E and daily average price change (in percent) of each of 11 stock sectors (`SECTORS`) on NASDAQ, NYSE and AMEX, from 1999-12. One sector per call, in any case and spacing; filter by exchange. FMP data is for internal use only: the public outputs are synthetic |
| `valuation(ticker, start=None, end=None, quote=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP daily valuation ratios of one stock (P/E, PEG, P/B, P/S, EV/EBITDA, EV/revenue) with the enterprise value and the market cap, from 2026-04-10 (all trading days from 2026-07-30). `quote="EUR"` gives the 2 amounts in another currency, on the rows with a `reported_currency` (stored since 2026-12-22). FMP data is for internal use only: the public outputs are synthetic |
| `enterprise_values(ticker, start=None, end=None, quote=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP enterprise value of one company at each fiscal year end, with its parts (price, shares, market cap, cash, debt), from 1983. `quote="EUR"` gives the amounts in another currency. FMP data is for internal use only: the public outputs are synthetic |
| `income_statements(ticker, period="annual", quote=None)`, `balance_sheets(...)`, `cash_flow_statements(...)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP standardized financial statements of one company, annual or quarterly, the full history (from 1983), oldest period end first. One ticker per call, in any case and spacing ("BRK.B" is "BRK-B"). With `quote="EUR"` (any currency that `forex()` can price), every amount (not the share counts) is converted at the rate of the period end, at most 7 days old; a row with no such rate keeps its row with the amounts None, and a warning. A row with no reported currency makes a quote raise `ValueError`. FMP data is for internal use only: the public outputs are synthetic |
| `usa_statements_as_reported(ticker, statement="income", period="annual")` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP statements as the company filed them (the XBRL items in a dict), for `"income"`, `"balance"`, `"cash_flow"` or `"full"`, from 2009. No quote argument (the items mix amounts, counts and text). FMP data is for internal use only: the public outputs are synthetic |
| `financial_ratios(ticker)`, `key_metrics(ticker, quote=None)`, `financial_ratios_ttm(ticker)`, `key_metrics_ttm(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP ratios and key metrics of one company for each fiscal year (from 1983), and the trailing twelve months of each week (from 2026-04-11). `quote="EUR"` gives the amounts of `key_metrics()` in another currency; the others have no quote argument. FMP data is for internal use only: the public outputs are synthetic |
| `financial_growth(ticker, period="annual")`, `owner_earnings(ticker, quote=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP growth rates and owner earnings of one company. For a quarterly series, keep the rows with `fiscal_quarter` > 0: an older quarterly row can have 0. `quote="EUR"` gives the amounts of `owner_earnings()` in another currency. FMP data is for internal use only: the public outputs are synthetic |
| `revenue_segments(ticker, segment_type=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP revenue of one company by product or geographic segment for each fiscal year, from 2009. No quote argument (no stored currency). FMP data is for internal use only: the public outputs are synthetic |
| `company_profiles(ticker=None, quote=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP profile of each universe ticker: name, sector, industry, exchange, CIK, ISIN, CUSIP, CEO, employees, and price, market cap and volume on `as_of` (no history). Inactive tickers keep their last profile. With `quote="EUR"` (any currency that `forex()` can price), price, market cap and last dividend are converted at the rate of `as_of`, at most 7 days old; a row with no such rate keeps its row with these values None, and a warning. FMP data is internal: the public outputs are synthetic |
| `actively_trading(as_of, symbol=None)` | The symbols that traded on a date, on all exchanges, from the FMP list that the platform reads each Saturday. `read_date` is the date of the read that the answer comes from. The date is necessary; the first one is 2026-07-18. A symbol that did not trade then gives an empty list and a `UserWarning` with its dates. A symbol that stopped and came back shows no gap. FMP data is internal: the public outputs are synthetic |
| `stock_list(symbol=None)` | Each stock that has daily prices in the database, US and foreign, with no ETFs (16,366 stocks on 2026-12-27): ticker, name, country of the company, exchange, currency, whether it trades now, and for a stock that does not trade the day on which its trades on the exchange ended (not the legal end; it can be wrong by 1 or 2 trading days; empty when FMP has no day that fits) and its new ticker (empty does not prove that there is none). 9 stocks that moved to the Texas Stock Exchange (TXSE) show that exchange and trade, but the database has no TXSE prices. Another stock that moved can show its old exchange. `"SAP.DE"` and `"SAP-DE"` are the same. `stock()` does not give the foreign prices yet. FMP data is internal: the public outputs are synthetic |
| `etf_list(symbol=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). Each ETF of the FMP ETF list on all exchanges, with its name and `as_of` (the date of its last read). An ETF that leaves the FMP list stays, with an older `as_of`. FMP data is internal: the public outputs are synthetic |
| `delisted_companies(ticker=None, start=None, end=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The delistings that FMP lists on all exchanges: symbol, name, exchange, IPO date and delisting date, by symbol or by a range of delisting dates. A date can be in the future (an announced delisting). Not complete before 2021. FMP data is internal: the public outputs are synthetic |
| `symbol_changes(ticker=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The ticker symbol changes that FMP lists: old symbol, new symbol, date and FMP name of the security, all or those of one ticker (as the old or the new symbol). Only from 2026-02-19. FMP data is internal: the public outputs are synthetic |
| `consensus_estimates(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The analysts' consensus of one company for each fiscal year (revenue, EBITDA and EPS, with the analyst count), the row of the newest read. With 0 analysts of the revenue, `revenue_estimate` is `None`. The call gives a warning when the last read of a future year is more than 30 days old, and when the past revenue estimates are typically more than 2 times away from the revenue. No quote argument (no stored currency). FMP data is internal: the public outputs are synthetic |
| `earnings_surprises(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The estimated against the actual EPS and revenue of each earnings report of one company, oldest first. A future report has no actual values, and a report can also have an old row on its planned date. No quote argument (no stored currency). FMP data is internal: the public outputs are synthetic |
| `analyst_grades(ticker, start=None, end=None)` | Each grade of each analyst firm for one ticker or a list of tickers (new and previous grade, action), by ticker and then the oldest first. FMP data is internal: the public outputs are synthetic |
| `analyst_rating_counts(ticker, start=None, end=None)` | The buy, hold and sell counts of the analysts for one ticker or a list, one row for each month (most tickers from 2019): one series with the history and each new month. The counts are those of FMP, which does not name their source. FMP data is internal: the public outputs are synthetic |
| `price_target_consensus(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The high, low, median and consensus price target of the analysts for one company, one row for each day of a read since 2026-04-11. No quote argument (no stored currency). FMP data is internal: the public outputs are synthetic |
| `price_target_summary(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The count and the mean price target of the last month, quarter, year and all time, with the publishers, one row for each day of a read since 2026-06-14. A mean is 0 when its count is 0. No quote argument. FMP data is internal: the public outputs are synthetic |
| `financial_ratings(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP's letter rating of one company and its 7 component scores (1 to 5), one row for each trading day (about 1 year of history). FMP data is internal: the public outputs are synthetic |
| `usa_beneficial_ownership(ticker, start=None, end=None, own_only=True)` | FMP SEC Schedule 13D and 13G reports under one ticker, one row for each reporting person: shares, voting and dispositive power, percent of class, filing date. Each filing gives only the rows of its newest read. By default only the reports about the company of the ticker (its CIK in `reference.company_profiles`), from all its tickers (GOOG and GOOGL give the same list); `own_only=False` also gives the schedules that the company filed about other issuers. A `UserWarning` names the rows that the default leaves out when they can be about the company itself, under an old CIK. FMP data is internal: the public outputs are synthetic |
| `usa_congress_trades(chamber, ticker=None, start=None, end=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP stock trades that members of the Senate or the House disclose (STOCK Act reports): member, transaction and disclosure dates, owner, asset, type and the amount range as text. By chamber, ticker (all 3 forms of a share class) and transaction-date range. The House has few rows before 2024. FMP data is internal: the public outputs are synthetic |
| `usa_fmp_insider_trades(ticker, start=None, end=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP insider transactions of one ticker from Forms 3, 4 and 5, one flat row each: insider, role, SEC code, shares, price, shares owned after, filing link. Stored rows only, about the latest 500 to 600 for each ticker; for the full SEC history use `usa_insider_trades()`. FMP data is internal: the public outputs are synthetic |
| `cusip_tickers(cusip=None, ticker=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The ticker of a CUSIP, or the CUSIPs of a ticker, from the 2 maps of the 13F ownership data: the SEC 13F Securities List (universe share classes) and OpenFIGI (fallback). The SEC rows first; `source` tells the map. A CUSIP can have a different ticker in each map. The notebook is synthetic until the OpenFIGI terms are checked |
| `transcripts(symbol, start=None, end=None)`, `transcripts_series()` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP earnings-call text of one symbol, oldest first, with the fiscal year and quarter and the call date; the series list gives each symbol with its call count and first and latest dates. The table was loaded once (2026-07-13). FMP data is internal: the public outputs are synthetic |
| `news(start=None, end=None, ticker=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). New York Times articles (Top Stories and Most Popular APIs), each with its NYT tags and the tickers that it names; filter by US/Eastern dates or ticker. The NYT API terms do not allow publishing the data: the public outputs are synthetic |
| `industry_pe_history(industry, start, end=None, exchange=None)`, `industry_performance_history(industry, start, end=None, exchange=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP daily P/E and daily average price change (in percent) of each of 145 stock industries (`INDUSTRIES`) on NASDAQ, NYSE and AMEX, from 1999-10. One industry per call, in any case and spacing; filter by exchange. FMP data is internal: the public outputs are synthetic |
| `earnings_calendar(start, end=None, symbol=None)`, `dividends_calendar(...)`, `splits_calendar(...)`, `ipos_calendar(...)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The market-wide FMP calendars of earnings dates (EPS and revenue estimates and actuals), dividends (by ex-date), stock splits and IPOs, also future dates. By date range, with an optional symbol (the FMP symbol, a dot suffix kept). The default end is today: give a later end for the events to come. FMP data is internal: the public outputs are synthetic |
| `cftc_contracts(dataset=None, search=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). CFTC Commitments of Traders contract list: the names, units and commodity of each contract code, one row for each version of the text, with its first and last report date and a `latest` flag. Filter by dataset, and search the code and the names in any case; then give the code and dataset to `cftc_cot()` |
| `index_constituents(index_name, date)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). The members of the S&P 500 (`sp500`), the Nasdaq-100 (`nasdaq`) or the Dow Jones Industrial Average (`dowjones`) as of a date (the date is necessary), with the date each member came in and went out. The history is not complete before about 2018. FMP data is internal: the public outputs are synthetic |
| `usa_company_notes(ticker, date=None)` | The securities that one company registers under Section 12(b) (shares, notes, preferred shares, units, warrants) as of a date: the table on the cover page of its last Form 10-K, 10-Q or 20-F filed on or before the date, with the symbol, the exchange, the form, the filing date and the accession number. From SEC EDGAR at call time (set `ARORA_SEC_USER_AGENT`, below), one SEC call for each report; the disk cache makes the next call fast. From about 2019: a report with no tagged cover page raises an error |
| `employee_counts(ticker)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP number of employees of one ticker at the end of each fiscal year, from the annual report at SEC (10-K, 20-F, 40-F), with the form, filing date and link, oldest first. FMP data is internal: the public outputs are synthetic |
| `usa_executive_compensation(ticker, year=None)` | The pay of the named executives of one company by fiscal year, from the proxy statement: salary, bonus, stock and option awards, incentive plan, other and total, with the filing. One row for each person and year, from the newest filing; a person can still come two times when the names or the amounts are not clear. No quote argument (no stored currency). FMP data is internal: the public outputs are synthetic |
| `usa_mergers_acquisitions(ticker=None, start=None, end=None)` | Merger and acquisition filings at SEC (for example S-4), as FMP lists them: the acquirer, the target and the link to the filing, by filing date. A ticker matches the acquirer or the target. A list of filings, not of closed deals. FMP data is internal: the public outputs are synthetic |
| `share_float(ticker, start=None, end=None)` | FMP free float (percent), float shares and shares outstanding of one ticker since 2026-06, one row for each week with a value, dated on its Friday, oldest first. `value_date` is the date that FMP gives for the value. A week with no stored value has no row: for the active stocks about 35 % of the weeks, almost all before 2026-12-20. Thus look at `date` before you use a change from row to row. FMP values can jump with no corporate action. In place of a float that the rule finds as a copy from another ticker of the same company, the row has the last good float of the ticker (None when it has none), with a warning on each call. FMP data is internal: the public outputs are synthetic |
| `fmp_stock_peers(ticker, all_reads=False)` | The peer companies of one ticker. The peers are chosen by FMP, not by us: the peer's ticker and name, and its price and market cap on `as_of` (no history). By default only the peers of the newest read; `all_reads=True` gives every stored row, also the peers of older reads. A newest read of more than 30 days gives a warning. The market cap is `None` when it is 0, or, with a warning, below 0.8 or above 1.25 times the one in the peer's profile of the same day. No quote argument (no stored currency). FMP data is internal: the public outputs are synthetic |
| `dcf_valuations(ticker, start=None, end=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP discounted cash flow value of one share against the share price, one row for each weekly read since 2026-04-11, oldest first. `dcf` can be None. No quote argument (no stored currency). FMP data is internal: the public outputs are synthetic |
| `financial_scores(ticker, start=None, end=None)` | **UNFINISHED** (see `notebooks/unfinished/README.md`). FMP Altman Z-score and Piotroski score (0 to 9) of one ticker, with the statement values that FMP used, one row for each weekly read since 2026-04-11, oldest first. Values in the statement currency, but for about 25 companies FMP gives the market cap in another currency, and then the Altman score is wrong too. `reported_currency` names it on rows since 2026-12-22: it is None on the older rows, and can be None on a new row. No quote argument. FMP data is internal: the public outputs are synthetic |
| `forex(base, quote, start, end=None)` | Daily FX bars for any currency pair |
| `commodities(base, start, end=None, quote="USD")` | Commodity bars, in USD or any FX currency. Lumber, feeder and live cattle, orange juice and cocoa start on 2023-09-05: FMP dates their older bars 1 day early |
| `crypto(base, start, end=None, quote="USD")` | Crypto bars, in USD or any FX currency |
| `index(base, start, end=None, quote=None)` | Equity index bars, as stored or in any FX currency |
| `sovereign_rating`, `sovereign_spread`, `country_risk_premium`, `equity_risk_premium` | Damodaran country risk data, each taking `(country=None, on=None, revision=None)`. When the newest edition is more than 15 months old, they give no rows and one warning |
| `damodaran_editions()` | Every Damodaran edition and revision on record |
| `list_schemas()`, `list_tables()`, `list_columns()`, `list_series()` | A catalog of what the database holds |
| `check_fresh(series)` | Whether a series' latest point is recent enough for its frequency |

**Breaking change (2026-12):** the rows of `crypto()`, `forex()` and `index()` have no `vwap` field any
more. In most rows, it was the plain average of open, high, low and close.

**Breaking change (2026-12):** `grades_historical()` has the name `analyst_rating_counts()` now, with the same rows.

**Breaking change (2026-12):** `stock_peers()` is now `fmp_stock_peers()`, because FMP chooses the peers. The old name is
gone. The peers do not change. A market cap can now be `None`, and there are 2 new warnings.

### Treasury curve methods

`usa_treasury_curve` interpolates the stored par curve five ways:

| Method | How |
|---|---|
| `flat_forward` (default) | Bootstrapped zero curve with flat forwards between tenors |
| `monotone_convex` | Hagan-West monotone convex forwards, solved per day |
| `linear_par` | Linear interpolation on par yields |
| `cubic_par` | Natural cubic spline on par yields |
| `nss` | Nelson-Siegel-Svensson fit per day |

A method with a known weakness emits a `MethodWarning` on every call. For example, `nss` is a fitted curve and misses
the stored tenors, and `cubic_par` can overshoot between them.

## Design

- **Read-only by construction.** The only way into the database is `readonly_user` or `site_reader` (a login that can read
  only some tables), through the transaction pooler, inside read-only transactions. The library refuses to connect
  under any other user.
- **Edition in force.** The Damodaran functions return the edition in force on a given date (`on=`), at its newest
  revision unless an earlier one is pinned with `revision=`. The newest revision can be one first seen after `on`,
  so this is not an as-known-then view.
- **Exact values.** Values come back as `Decimal`, as stored. Two curve methods, `monotone_convex` and `nss`, do
  their math in floats and return `Decimal`; the others stay in `Decimal` throughout.
- **Forgiving lookups.** Series, countries, commodities, coins and indexes match by id or name, ignoring case and
  extra spaces, and currencies by code in any case: `fred("DFF")`, `fred("dff")` and
  `fred(" effective FED funds rate ")` are the same call.
- **No stale data.** A series is stale when today (US/Eastern) is after the end of the period after its latest
  period, plus a release lag: 10 business days (daily), 45 days (weekly), 90 days (monthly), 120 days (quarterly) or
  18 months (annual); 13 series have their own lag (`_readers._RELEASE_LAG`, each with its reason). Thus a quarterly series with Q3 as its latest quarter is served
  until 120 days after the end of Q4. The value function then gives no rows and one warning; the series list still
  gives the series with `stale=True`.
  Census keeps its own rule, Treasury yields stop after 10 business days and the Damodaran data after 15 months.

## Tests

The tests have three layers:

- **Offline tests** run against a mocked connection, so they need no database.
- **`tests/test_prod*.py`** run small read-only checks against production when credentials are present, and
  skip otherwise.
- **`tests/mutation_check.py`** breaks one source line at a time and confirms that some test fails. It runs the offline
  tests first, so a caught mutation costs seconds.

## Notebooks

`notebooks/` has one notebook per reader, with outputs saved. They are the quickest way to see what each function
returns. `notebooks/unfinished/` holds the notebooks of functions that are not finished, with the reason in its
README. They are in one folder for each prod schema of their table, for example `notebooks/unfinished/indicators/`.

The FRED, BLS, BEA, New York Fed, Treasury fiscal, OFR, EIA, USDA, DBnomics (unfinished), Census (unfinished), CFTC COT
(unfinished) and Damodaran notebooks show real data, run against production. The FMP-sourced notebooks (forex,
commodities, crypto, index, stock, splits, analyst_grades, analyst_rating_counts, stock_list, fmp_stock_peers,
actively_trading, usa_beneficial_ownership, usa_mergers_acquisitions, usa_treasury and usa_treasury_curve) and the ICI
notebook (unfinished) show synthetic data: the terms of FMP and ICI don't allow displaying their data publicly, so their
outputs come from made-up data in `notebooks/_synthetic.py` (for stock, splits, the grades functions, stock_list,
fmp_stock_peers, actively_trading, usa_mergers_acquisitions and usa_beneficial_ownership, `_synthetic_stock.py`,
`_synthetic_splits.py`, `_synthetic_grades.py`, `_synthetic_stock_list.py`, `_synthetic_peers.py`,
`_synthetic_actively_trading.py`, `_synthetic_mergers.py` and `_synthetic_usa_beneficial_ownership.py` in the same
folder), run through the functions' own, unchanged code. The usa_industry notebook also shows made-up data
(`_synthetic_usa_industry.py`), but its real data is public SEC data. The owners of 27 FRED series (for example the ICE
BofA bond indexes and S&P CoreLogic Case-Shiller) hold their copyright, thus the FRED notebook shows made-up values for
them (`FRED_COPYRIGHTED` in `notebooks/_synthetic.py`). The other FRED series are in the public domain and stay real.
The Damodaran sovereign_rating and sovereign_spread notebooks show made-up values in 2 columns: `moodys_rating` and
`prs_score`. Damodaran's file repeats these third-party values, but the Moody's terms forbid the republication of its
ratings, and the PRS Group sells its scores. His own values stay real. An internal run with `ARORA_REAL_DATA=1` reads
the real data, and `tests/test_notebooks_offline.py` fails if such a run is saved.

The New York Fed data in `function_usa_nyfed.ipynb` stays under the New York Fed's Terms of Use at newyorkfed.org, not
this repository's terms, and the notebook carries its full notice. arora_data is not affiliated with the New York Fed.
The New York Fed does not sanction, endorse, or recommend any products or services offered by arora_data.

The OFR data in `function_usa_ofr.ipynb` comes from the Office of Financial Research Short-term Funding Monitor and the
OFR Financial Stress Index. The notebook has the OFR citation and disclaimer. Some of this data is not from OFR. The
primary dealer statistics and the reference rates are New York Fed data, under the New York Fed terms, and the
notebook has the New York Fed notice. The Treasury yields are Treasury data. `usa_ofr()` does not give the OFR Hedge Fund
Monitor until a person checks the terms of its sources. arora_data has no affiliation with the OFR or the New York
Fed, and they do not endorse it.

The EIA data in `function_usa_eia.ipynb` comes from the U.S. Energy Information Administration. EIA data is public
domain. The notebook has the EIA acknowledgment with its date. arora_data has no affiliation with EIA, and EIA does
not endorse it.

The USDA data in `notebooks/function_usa_usda.ipynb` comes from the USDA National Agricultural Statistics
Service (NASS) Quick Stats. This product uses the NASS API but is not endorsed or certified by NASS. arora_data has
no affiliation with USDA or NASS.

The DBnomics data in `notebooks/unfinished/indicators/function_dbnomics.ipynb` is retrieved via DBnomics. DBnomics' own
datasets are under the Open Database License (ODbL), and each series keeps the licence of its original provider:
OECD (CC BY 4.0), Eurostat (free reuse with the source acknowledged), BIS (free use with BIS cited; a commercial
product must not charge its users more because the BIS data is in it), European Commission AMECO (free reuse),
World Bank (CC BY 4.0) and ECB (free reuse with the source quoted). The notebook has these terms. arora_data has no
affiliation with DBnomics or with these providers, and they do not endorse it.

The Census data in `notebooks/unfinished/indicators/function_usa_census.ipynb` comes from the U.S. Census Bureau. This product uses
the Census Bureau Data API but is not endorsed or certified by the Census Bureau. The Census timeseries data is under
CC0 1.0. arora_data has no affiliation with the Census Bureau.

The ICI data of `usa_ici()` comes from the Investment Company Institute (ICI), Money Market Fund Assets
(https://www.ici.org/research/stats/mmf). It is for internal use only: the ICI terms
(https://www.ici.org/copyright-and-linking-policies) permit storage for personal use only, and a reuse or a public
display needs the permission of ICI. Thus `notebooks/unfinished/indicators/function_usa_ici.ipynb`, the tests and the docs show
synthetic data only. arora_data has no affiliation with ICI, and ICI does not endorse it.

The CFTC data in `notebooks/unfinished/panels/function_cftc_cot.ipynb` comes from the U.S. Commodity Futures Trading
Commission (CFTC), Commitments of Traders. CFTC data is a work of the US Government and is in the public domain; the
CFTC asks for an acknowledgement as the source. arora_data has no affiliation with the CFTC, and the CFTC does not
endorse it.

The SEC filing data in `notebooks/function_usa_filings.ipynb` comes from SEC EDGAR. The information on
the SEC web site is public information, and a user can copy and distribute it without the permission of the SEC.
arora_data has no affiliation with the SEC, and the SEC does not endorse it. The notebook shows real data, run
against production.

The event data in `notebooks/unfinished/feeds/function_usa_events.ipynb` comes from 3 US government agencies: the SEC
press releases (www.sec.gov), the FDA drug enforcement reports via openFDA (open.fda.gov) and the NHTSA recalls
(www.nhtsa.gov). The information on the SEC web site is public information, and a user can copy and distribute it
without the permission of the SEC. The openFDA data is in the public domain (CC0 1.0 dedication): data provided by
the U.S. Food and Drug Administration (https://open.fda.gov). The NHTSA recalls are a work of the US Government.
arora_data has no affiliation with the SEC, the FDA or NHTSA, and they do not endorse it. The notebook shows real
data, run against production.

The holdings data in `notebooks/unfinished/holdings/function_holdings.ipynb` comes from SEC EDGAR (Form N-PORT). The
information on the SEC web site is public information, and a user can copy and distribute it without the permission
of the SEC. The functions do not give the holdings rows from FMP. arora_data has no affiliation with the SEC, and the
SEC does not endorse it. The notebook shows real data, run against production.

The 13F data in `notebooks/unfinished/ownership/function_ownership.ipynb` comes from SEC EDGAR (Form 13F). The
information on the SEC web site is public information, and a user can copy and distribute it without the permission
of the SEC. The functions do not give the 13F rows from FMP. arora_data has no affiliation with the SEC, and the SEC
does not endorse it. The notebook shows real data, run against production.

The SIC data of `usa_industry()` and `usa_industries()` comes from SEC EDGAR (the SEC list of SIC
codes and the SEC data of each company). The information on the SEC web site is public information, and a user can
copy and distribute it without the permission of the SEC. arora_data has no affiliation with the SEC, and the SEC does
not endorse it. `notebooks/function_usa_industry.ipynb` shows 6 real lines of the SEC list; its companies are made up.

The cover pages in `notebooks/function_usa_company_notes.ipynb` come from SEC EDGAR (Forms 10-K, 10-Q and 20-F). The
information on the SEC web site is public information, and a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it. The notebook shows real data.

## Running it

The library reads from AroraFund's database, which is private, so running it needs read-only credentials that aren't
public.

```bash
pip install -e ".[dataframe,test]"
cp .env.example .env   # then set ARORA_READONLY_DSN, or set it in the environment (the environment wins)
pytest
```

### SEC filing content at call time

Some functions get the content of a filing from SEC EDGAR when you call them; the database holds only the list of
filings. SEC asks each automated client for a name and an email in its User-Agent, so set it before the first call:

```bash
export ARORA_SEC_USER_AGENT="Jane Doe jane@example.com"
```

With no value (or no name, no email, or a character that is not ASCII), the function raises and sends no call. The
package sends at most 10 calls per second, with at most 4 open at one time. It tries again when SEC is busy (HTTP 429,
500, 502, 503 or 504) or does not answer (a timeout or a network error). It stops all calls in the process after an
HTTP 403 (wait 10 minutes, then restart Python). Run one notebook or script at a time: 2 processes on one host can
pass the SEC limit together.

Each file is kept in a disk cache: `ARORA_SEC_CACHE`, else `$XDG_CACHE_HOME/arora_data/sec`, else
`~/.cache/arora_data/sec`. A filing never changes, so its file is fetched once. The SEC filing list of a company is
fetched again each day. The companyfacts file of a company is fetched again when `filings.filings` has a newer
filing with XBRL for it (else each day). `sec_cache_info()` gives the folder, the number of files and their size;
`clear_sec_cache()` removes the folder. The cache has no size limit.

## Contributing: quality gate

Each push to `main` must pass the AroraFund quality gate first. The gate needs a QA-PASS on the exact commit sha,
and the `quality/gate` check must show success on that sha. A new commit after the pass (an amend, a rebase or a
fix) needs a new gate run.

## License and use

You're very welcome to read the code and fork it on GitHub to explore it. If you'd like to use any of it in your
own work, or just talk about it, I'd be glad to hear from you at ansh.aro@outlook.com.
