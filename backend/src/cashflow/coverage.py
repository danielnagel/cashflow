"""Coverage of an account: the days for which some source delivered the transactions.

Sources are fetches (stored as fetch periods) and imported account statements. Everything
between the oldest and the newest covered day that no source covers is a gap, no matter why.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cashflow.models import Account, CoverageGap, FetchPeriod, Statement

ONE_DAY = timedelta(days=1)


@dataclass(frozen=True, order=True)
class Period:
    start: date
    end: date


def merge(periods: Iterable[Period]) -> list[Period]:
    """Joins overlapping and adjacent periods."""
    merged: list[Period] = []
    for period in sorted(periods):
        if merged and period.start <= merged[-1].end + ONE_DAY:
            last = merged[-1]
            merged[-1] = Period(last.start, max(last.end, period.end))
        else:
            merged.append(period)
    return merged


def gaps_between(merged: list[Period]) -> list[Period]:
    return [
        Period(before.end + ONE_DAY, after.start - ONE_DAY) for before, after in pairwise(merged)
    ]


def add_fetch_period(session: Session, account_id: uuid.UUID, start: date, end: date) -> None:
    stored = list(session.scalars(select(FetchPeriod).where(FetchPeriod.account_id == account_id)))
    merged = merge([Period(p.period_start, p.period_end) for p in stored] + [Period(start, end)])
    for row in stored:
        session.delete(row)
    session.add_all(
        FetchPeriod(account_id=account_id, period_start=p.start, period_end=p.end) for p in merged
    )
    session.flush()


def sources(session: Session, account_id: uuid.UUID) -> list[Period]:
    fetched = session.execute(
        select(FetchPeriod.period_start, FetchPeriod.period_end).where(
            FetchPeriod.account_id == account_id
        )
    ).all()
    statements = session.execute(
        select(Statement.period_start, Statement.period_end).where(
            Statement.account_id == account_id
        )
    ).all()
    return [Period(start, end) for start, end in [*fetched, *statements]]


def refresh(session: Session, account: Account, now: datetime) -> None:
    """Derives coverage and gaps of the account from all its sources."""
    merged = merge(sources(session, account.id))
    account.covered_from = merged[0].start if merged else None
    account.covered_to = merged[-1].end if merged else None

    gaps = gaps_between(merged)
    stored = list(session.scalars(select(CoverageGap).where(CoverageGap.account_id == account.id)))
    keep = {Period(g.gap_from, g.gap_to) for g in stored} & set(gaps)
    session.execute(
        delete(CoverageGap).where(
            CoverageGap.account_id == account.id,
            CoverageGap.id.in_([g.id for g in stored if Period(g.gap_from, g.gap_to) not in keep]),
        )
    )
    session.add_all(
        CoverageGap(account_id=account.id, gap_from=g.start, gap_to=g.end, detected_at=now)
        for g in gaps
        if g not in keep
    )
    session.flush()
