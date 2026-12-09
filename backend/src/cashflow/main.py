import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from cashflow.api import (
    accounts,
    allowance,
    auth,
    bank,
    fixed_costs,
    health,
    ledger,
    review,
    rules,
    statements,
    testing,
)
from cashflow.auth import Clock
from cashflow.classify import classify
from cashflow.config import Mode, Settings
from cashflow.db import make_engine
from cashflow.models import Account
from cashflow.runtime import Runtime

logger = logging.getLogger(__name__)


def configure_logging() -> None:
    # Debug output of python-fints contains raw FinTS messages including the PIN.
    logging.getLogger("fints").setLevel(logging.WARNING)


def utc_now() -> datetime:
    return datetime.now(UTC)


def classify_all(engine: Engine) -> None:
    """Brings the classification of all transactions up to date, e.g. after an update that
    changed the recognition. Fetches and imports keep it up to date afterwards."""
    try:
        with Session(engine) as session, session.begin():
            for account_id in session.scalars(select(Account.id)):
                classify(session, account_id)
    except SQLAlchemyError:
        logger.exception("Classifying the transactions failed")


def create_app(settings: Settings | None = None, clock: Clock = utc_now) -> FastAPI:
    settings = settings or Settings()
    if settings.mode is Mode.E2E:
        clock = testing.AdjustableClock(clock)
    configure_logging()
    engine = make_engine(settings)
    runtime = Runtime(settings, engine, clock)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.mode is Mode.E2E:
            testing.ensure_test_user(runtime)
        classify_all(engine)
        yield
        runtime.fetcher.join()
        engine.dispose()

    app = FastAPI(
        title="cashflow", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.runtime = runtime

    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api/auth")
    app.include_router(bank.router, prefix="/api")
    app.include_router(accounts.router, prefix="/api")
    app.include_router(ledger.router, prefix="/api")
    app.include_router(statements.router, prefix="/api")
    app.include_router(review.router, prefix="/api")
    app.include_router(rules.router, prefix="/api")
    app.include_router(allowance.router, prefix="/api")
    app.include_router(fixed_costs.router, prefix="/api")
    if settings.mode is Mode.E2E:
        app.include_router(testing.router, prefix="/api/_test")
    return app
