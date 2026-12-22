"""The daily P/E and the daily average price change of each stock industry, on each US exchange. Source: FMP, via
market.industry_pe_history and market.industry_performance_history.

The 2 tables have the same keys: at most one row for each industry, exchange and date, from 1999-10-04 to 2026-12-18
(1,743,455 rows each, measured on 2026-12-20 at 11:03 ET). FMP calculates the values from the stocks of the industry on
the exchange. The functions give the rows as the tables store them, with these rules:
- The dates are not exactly the trading days (Coverage proof of 2026-12-20, I1 and I2, on 15 pairs of 5 industries):
  - Holidays: a pair with the full history also has a row on 25 US market holidays, from 2024-05-27 to 2026-09-07. The
    average_change of these rows is not 0. Remove them before you add or compound average_change: if not, a holiday
    counts as a trading day.
  - Gaps: an AMEX pair can miss trading days. The AMEX pair with the longest history misses 95, most of them on the 10th
    to the 12th of a month. A pair with a short history can miss some hundreds. The full NASDAQ and NYSE pairs miss none.
- There are 142 industries (INDUSTRIES, the names of FMP) and 3 exchanges (EXCHANGES). Only 362 of the 426 pairs have
  rows (NASDAQ 139, NYSE 141, AMEX 82), thus an industry can have no rows on an exchange. The 2 tables have the same
  pairs, and each pair has the same number of rows, first date and last date in the 2 tables.
- Not all pairs continue to today: 278 pairs have a row on 2026-12-18. Many AMEX pairs have rows only from 2023-08-30 to
  2024-03-28. 5 industries have no row after 2026-11-10.
- pe is None when FMP gives 0 ("not applicable") or no value: 91,969 rows. 21 pairs have no pe in any row. No pe is 0
  or below 0, and the highest pe is 500 (1,434 rows).
- average_change is in percent (1.45 is +1.45 %), with 6 decimals. It is None when FMP gives no value, or a value above
  50 or below -50 (the main repo stores these as None): 261 rows. 86 rows are 50 or -50, and 6,849 rows are 0.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The names in the 2 tables on 2026-12-20, the same 142 as the list that the main repo reads from FMP. A constant, as in
# the main repo: a new FMP name gets rows only after the main repo adds it to its list (the prod test then fails).
INDUSTRIES = ("Advertising Agencies", "Aerospace & Defense", "Agricultural - Machinery", "Agricultural Farm Products",
              "Agricultural Inputs", "Airlines, Airports & Air Services", "Aluminum",
              "Apparel - Footwear & Accessories", "Apparel - Manufacturers", "Apparel - Retail", "Auto - Dealerships",
              "Auto - Manufacturers", "Auto - Parts", "Auto - Recreational Vehicles", "Banks", "Banks - Diversified",
              "Banks - Regional", "Beverages - Alcoholic", "Beverages - Non-Alcoholic",
              "Beverages - Wineries & Distilleries", "Biotechnology", "Broadcasting", "Business Equipment & Supplies",
              "Chemicals", "Chemicals - Specialty", "Coal", "Communication Equipment", "Computer Hardware",
              "Conglomerates", "Construction", "Construction Materials", "Consulting Services",
              "Consumer Electronics", "Copper", "Department Stores", "Discount Stores", "Diversified Utilities",
              "Drug Manufacturers - General", "Drug Manufacturers - Specialty & Generic",
              "Education & Training Services", "Electrical Equipment & Parts", "Electronic Gaming & Multimedia",
              "Engineering & Construction", "Entertainment", "Financial - Capital Markets",
              "Financial - Conglomerates", "Financial - Credit Services", "Financial - Data & Stock Exchanges",
              "Financial - Diversified", "Financial - Mortgages", "Food Distribution",
              "Furnishings, Fixtures & Appliances", "Gambling, Resorts & Casinos", "Gold", "Grocery Stores",
              "Hardware, Equipment & Parts", "Home Improvement", "Household & Personal Products",
              "Independent Power Producers", "Industrial - Distribution", "Industrial - Machinery",
              "Industrial - Pollution & Treatment Controls", "Industrial Materials",
              "Information Technology Services", "Insurance - Brokers", "Insurance - Diversified", "Insurance - Life",
              "Insurance - Property & Casualty", "Insurance - Reinsurance", "Insurance - Specialty",
              "Integrated Freight & Logistics", "Internet Content & Information",
              "Investment - Banking & Investment Services", "Leisure", "Luxury Goods",
              "Manufacturing - Metal Fabrication", "Manufacturing - Tools & Accessories", "Marine Shipping",
              "Medical - Care Facilities", "Medical - Devices", "Medical - Diagnostics & Research",
              "Medical - Distribution", "Medical - Equipment & Services", "Medical - Healthcare Information Services",
              "Medical - Healthcare Plans", "Medical - Instruments & Supplies", "Medical - Pharmaceuticals",
              "Medical - Specialties", "Oil & Gas Drilling", "Oil & Gas Energy", "Oil & Gas Equipment & Services",
              "Oil & Gas Exploration & Production", "Oil & Gas Integrated", "Oil & Gas Midstream",
              "Oil & Gas Refining & Marketing", "Other Precious Metals", "Packaged Foods", "Packaging & Containers",
              "Paper, Lumber & Forest Products", "Personal Products & Services", "Publishing", "Railroads",
              "Real Estate - Development", "Real Estate - Diversified", "Real Estate - General",
              "Real Estate - Services", "Regulated Electric", "Regulated Gas", "Regulated Water",
              "REIT - Diversified", "REIT - Healthcare Facilities", "REIT - Hotel & Motel", "REIT - Industrial",
              "REIT - Mortgage", "REIT - Office", "REIT - Residential", "REIT - Retail", "REIT - Specialty",
              "Renewable Utilities", "Rental & Leasing Services", "Residential Construction", "Restaurants",
              "Security & Protection Services", "Semiconductors", "Shell Companies", "Silver",
              "Software - Application", "Software - Infrastructure", "Software - Services", "Solar",
              "Specialty Business Services", "Specialty Retail", "Staffing & Employment Services", "Steel",
              "Technology Distributors", "Telecommunications Services", "Tobacco", "Travel Lodging",
              "Travel Services", "Trucking", "Uranium", "Waste Management")
EXCHANGES = ("AMEX", "NASDAQ", "NYSE")
_NAMES = {name.lower(): name for name in INDUSTRIES}

# The index (industry, date DESC) of each table serves these reads; exchange is a filter on its rows.
_PE_SQL = """
SELECT industry, exchange, date, pe
  FROM market.industry_pe_history
 WHERE industry = $1 AND date >= $2 AND date <= $3 AND ($4::text IS NULL OR exchange = $4)
 ORDER BY date, exchange
"""
_PERFORMANCE_SQL = """
SELECT industry, exchange, date, average_change
  FROM market.industry_performance_history
 WHERE industry = $1 AND date >= $2 AND date <= $3 AND ($4::text IS NULL OR exchange = $4)
 ORDER BY date, exchange
"""


class IndustryPE(_Row):
    """The P/E of one industry on one exchange on one day."""

    industry: str
    exchange: str
    date: dt.date
    pe: Decimal | None


class IndustryPerformance(_Row):
    """The average price change of one industry on one exchange on one day, in percent."""

    industry: str
    exchange: str
    date: dt.date
    average_change: Decimal | None


def _key(text: object) -> str:
    return " ".join(text.split()).lower() if isinstance(text, str) else ""


async def _industry_rows(sql: str, industry: str, start: dt.date, end: dt.date | None,
                         exchange: str | None) -> list[dict]:
    """The rows of one industry, read with sql. The industry and exchange names are in any case and spacing."""
    end = end or today_et()
    _check_range(start, end)
    name = _NAMES.get(_key(industry))
    if name is None:
        raise ValueError(f"{industry!r} is not an industry: use a name of INDUSTRIES ({len(INDUSTRIES)} names)")
    market = None if exchange is None else _key(exchange).upper()
    if market is not None and market not in EXCHANGES:
        raise ValueError(f"{exchange!r} is not an exchange: use one of {', '.join(EXCHANGES)}, or None for all")
    return await _read(sql, name, start, end, market)


async def industry_pe_history(industry: str, start: dt.date, end: dt.date | None = None,
                              exchange: str | None = None) -> list[IndustryPE]:
    """The daily P/E of one industry from start to end (default: today in US/Eastern), by date then exchange.
    Source: FMP.

    industry is one of INDUSTRIES, for example "Semiconductors" (any case and spacing). exchange is "NASDAQ", "NYSE" or
    "AMEX", or None for all 3. An industry has no rows on an exchange where FMP has no value. pe is None when FMP gives
    no P/E. Another industry or exchange raises ValueError.
    """
    return [IndustryPE(**r) for r in await _industry_rows(_PE_SQL, industry, start, end, exchange)]


async def industry_performance_history(industry: str, start: dt.date, end: dt.date | None = None,
                                       exchange: str | None = None) -> list[IndustryPerformance]:
    """The daily average price change of one industry in percent from start to end (default: today in US/Eastern), by
    date then exchange. Source: FMP.

    industry is one of INDUSTRIES, for example "Semiconductors" (any case and spacing). exchange is "NASDAQ", "NYSE" or
    "AMEX", or None for all 3. An industry has no rows on an exchange where FMP has no value. average_change is None
    when FMP gives no value, or a value above 50 or below -50. Another industry or exchange raises ValueError.
    Some rows are on US market holidays (2024-05-27 to 2026-09-07): remove them before you compound average_change.
    """
    return [IndustryPerformance(**r) for r in await _industry_rows(_PERFORMANCE_SQL, industry, start, end, exchange)]
