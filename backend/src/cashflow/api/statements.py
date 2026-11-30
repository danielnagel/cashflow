import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from cashflow.api.accounts import supported_account
from cashflow.api.auth import CurrentUser
from cashflow.db import DbSession
from cashflow.imports import (
    MAX_FILE_SIZE,
    ImportStatus,
    RejectReason,
    StatementCheck,
    check,
    store,
    stored_statements,
)
from cashflow.runtime import RuntimeDep
from cashflow.statement_pdf import StatementKind

router = APIRouter()

MAX_FILES = 200


class MatchOut(BaseModel):
    booking_date: date
    amount: Decimal
    statement_name: str
    statement_purpose: str
    fetched_name: str
    fetched_purpose: str


class StatementResultOut(BaseModel):
    file_name: str
    status: ImportStatus
    reason: RejectReason | None
    account_id: uuid.UUID | None
    account_name: str | None
    iban: str | None
    kind: StatementKind | None
    number: int | None
    period_start: date | None
    period_end: date | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    balanced: bool | None
    transaction_count: int | None
    new_count: int
    known_count: int
    matches: list[MatchOut]


class StoredStatementOut(BaseModel):
    id: uuid.UUID
    kind: StatementKind
    number: int
    period_start: date
    period_end: date
    opening_balance: Decimal
    closing_balance: Decimal
    transaction_count: int
    imported_at: datetime
    chain_broken: bool


def _out(result: StatementCheck) -> StatementResultOut:
    statement = result.statement
    return StatementResultOut(
        file_name=result.file_name,
        status=result.status,
        reason=result.reason,
        account_id=result.account_id,
        account_name=result.account_name,
        iban=statement.iban if statement else None,
        kind=statement.kind if statement else None,
        number=statement.number if statement else None,
        period_start=statement.period_start if statement else None,
        period_end=statement.period_end if statement else None,
        opening_balance=statement.opening_balance if statement else None,
        closing_balance=statement.closing_balance if statement else None,
        balanced=statement.balanced if statement else None,
        transaction_count=len(statement.bookings) if statement else None,
        new_count=result.new_count,
        known_count=result.known_count,
        matches=[MatchOut.model_validate(m, from_attributes=True) for m in result.matches],
    )


def _files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_file_count")
    # One byte more than allowed is enough to tell that a file is too large.
    return [(f.filename or "", f.file.read(MAX_FILE_SIZE + 1)) for f in files]


Files = Annotated[list[UploadFile], File()]


@router.post("/statements/preview")
def preview(files: Files, _: CurrentUser, session: DbSession) -> list[StatementResultOut]:
    return [_out(check(session, name, data)) for name, data in _files(files)]


@router.post("/statements")
def import_statements(
    files: Files, _: CurrentUser, runtime: RuntimeDep
) -> list[StatementResultOut]:
    """Imports every statement that passes the checks, each in its own transaction."""
    results = []
    for name, data in _files(files):
        with Session(runtime.engine) as session, session.begin():
            results.append(_out(store(session, name, data, runtime.clock())))
    return results


@router.get("/statements")
def list_statements(
    account_id: uuid.UUID, _: CurrentUser, session: DbSession
) -> list[StoredStatementOut]:
    supported_account(session, account_id)
    return [
        StoredStatementOut(
            id=s.statement.id,
            kind=StatementKind(s.statement.kind),
            number=s.statement.number,
            period_start=s.statement.period_start,
            period_end=s.statement.period_end,
            opening_balance=s.statement.opening_balance,
            closing_balance=s.statement.closing_balance,
            transaction_count=s.transaction_count,
            imported_at=s.statement.imported_at,
            chain_broken=s.chain_broken,
        )
        for s in stored_statements(session, account_id)
    ]
