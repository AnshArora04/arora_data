"""Country risk premiums: the extra equity premium Damodaran adds for investing in each country. Source: Aswath
Damodaran, NYU Stern, via macro.damodaran_country_risk.

Each row has his two estimates, as he published them and never recomputed, in fractions (0.0061 is 0.61%):
- crp: from the country's rating. Its default spread (sovereign_spread()) times the edition's equity-to-bond
  volatility multiplier (damodaran_editions()). The US is the exception: its crp is its raw default spread, unscaled.
  Countries without a Moody's rating get a spread from their PRS score (sovereign_rating()).
- cds_crp: from the market. The 10-year sovereign CDS spread, net of the edition's benchmark (Switzerland in 2026),
  times the same multiplier. NULL where no CDS trades.
Known source issue: in the 2026-07-01 edition Barbados's Moody's rating is typed as Belarus's in his file, so it
carries Belarus's values (crp 0.2720). Rows are stored as he published them.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _damodaran


class CountryRiskPremium(_damodaran.CountryRow):
    crp: Decimal | None
    cds_crp: Decimal | None


async def country_risk_premium(country: str | None = None, on: dt.date | None = None,
                               revision: int | None = None) -> list[CountryRiskPremium]:
    """Country risk premiums from the Damodaran edition in force on on (default: today in US/Eastern), ordered by
    entity_code. Source: Aswath Damodaran, NYU Stern.

    country is an ISO alpha-3 code, AE-AZ, AE-RK or AE-SH for the emirates, or a name from that edition (any case);
    None gives every country. revision defaults to the edition's newest (damodaran_editions() lists them). An unknown
    country or revision, or a date before the first edition, raises ValueError.

    The edition is picked by its edition_date and its newest revision, not by the date he posted it. Thus a backtest
    can see values that were not public on on: on=2026-01-05 gives revision 4 of the 2026-01-01 edition, first seen
    on 2026-02-17. For the revision that was public on a date, give revision=. damodaran_editions() has first_seen_at,
    the first evidence we have of each revision: for an edition that the backfill found, it is the backfill date
    (2026-11-12), not the post date. Before the first revision of an edition was seen (for the 2026-01-01 edition,
    revision 1 on 2026-01-07), give an earlier on, which picks the edition before it.
    """
    rows = await _damodaran._rows(country, on, revision)
    return [CountryRiskPremium(**r.model_dump(include=set(CountryRiskPremium.model_fields))) for r in rows]
