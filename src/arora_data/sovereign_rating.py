"""Sovereign credit ratings: the rating behind each country's spread and premiums. Source: Aswath Damodaran, NYU
Stern, via macro.damodaran_country_risk.

Each row is as he published it, never recomputed:
- basis: which way he rated the country, 'rating' (Moody's) or 'prs' (no Moody's rating, so the PRS Group's
  composite country risk score stands in).
- moodys_rating: the Moody's rating he uses (Aaa best, C worst), set exactly when basis is 'rating'. Where Moody's
  has none or withdrew it, his file maps S&P's rating onto Moody's scale: in 2026-07-01 Venezuela's Moody's rating
  is withdrawn, so its rating is S&P's, on Moody's scale.
- prs_score: the PRS composite score, 0 to 100 (higher is safer), set exactly when basis is 'prs'.
sovereign_spread() turns the rating or score into a default spread. The values are Moody's and PRS's: the Moody's
terms forbid the republication of its ratings, and PRS sells its scores, thus the committed notebooks and tests
show only made-up ones.
Known source issue: in the 2026-07-01 edition Barbados's Moody's rating is typed as Belarus's in his file (a
different rating in 2026-04-01), so it carries Belarus's values: a default spread of 0.1750, crp 0.2720 and erp 0.3140.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _damodaran


class SovereignRating(_damodaran.CountryRow):
    basis: str
    moodys_rating: str | None
    prs_score: Decimal | None


async def sovereign_rating(country: str | None = None, on: dt.date | None = None,
                           revision: int | None = None) -> list[SovereignRating]:
    """Sovereign ratings from the Damodaran edition in force on on (default: today in US/Eastern), ordered by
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
    return [SovereignRating(**r.model_dump(include=set(SovereignRating.model_fields))) for r in rows]
