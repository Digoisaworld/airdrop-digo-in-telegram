import os
import hmac

from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Query
from sqlalchemy import select, func

from app.airdrop_db import (
    init_db,
    SessionLocal,
    Applicant,
    LedgerEntry,
    Payout,
    AuditEvent,
)


ADMIN_TOKEN = os.getenv("AIRDROP_ADMIN_TOKEN", "").strip()

PAYOUT_ENABLED = (
    os.getenv("AIRDROP_PAYOUT_ENABLED", "false").strip().lower() == "true"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="DIGO Telegram Airdrop API",
    version="2.0.0",
    lifespan=lifespan
)


def require_admin(token: str):
    if not ADMIN_TOKEN or not hmac.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "DIGO Telegram Airdrop API"
    }


@app.get("/admin/airdrop/summary")
def summary(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)

    db = SessionLocal()
    try:
        total = db.scalar(
            select(func.count(Applicant.id))
        ) or 0

        eligible = db.scalar(
            select(func.count(Applicant.id)).where(
                Applicant.status == "eligible"
            )
        ) or 0

        paid = db.scalar(
            select(func.count(Applicant.id)).where(
                Applicant.status == "paid"
            )
        ) or 0

        ledger_count = db.scalar(
            select(func.count(LedgerEntry.id))
        ) or 0

        payout_counts = {}
        for status in ("pending", "submitted", "confirmed", "failed", "review"):
            payout_counts[status] = db.scalar(
                select(func.count(Payout.id)).where(Payout.status == status)
            ) or 0

        return {
            "total": total,
            "eligible_waiting": eligible,
            "paid": paid,
            "reward_per_applicant": 1000,
            "ledger_entries": ledger_count,
            "payouts": payout_counts,
            "payout_enabled": PAYOUT_ENABLED
        }
    finally:
        db.close()


@app.get("/admin/airdrop/applicants")
def applicants(
    x_admin_token: str = Header(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0)
):
    require_admin(x_admin_token)

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(Applicant)
            .order_by(Applicant.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return [
            {
                "id": r.id,
                "telegram_id": r.telegram_id,
                "username": r.telegram_username,
                "wallet": r.wallet_address,
                "status": r.status,
                "reward_digo": r.reward_digo,
                "created_at": r.created_at
            }
            for r in rows
        ]
    finally:
        db.close()


@app.get("/admin/airdrop/ledger")
def ledger(
    x_admin_token: str = Header(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0)
):
    require_admin(x_admin_token)

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(LedgerEntry)
            .order_by(LedgerEntry.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return [
            {
                "id": r.id,
                "applicant_id": r.applicant_id,
                "entry_type": r.entry_type,
                "amount_base_units": r.amount_base_units,
                "reference_type": r.reference_type,
                "reference_id": r.reference_id,
                "idempotency_key": r.idempotency_key,
                "created_at": r.created_at
            }
            for r in rows
        ]
    finally:
        db.close()


@app.get("/admin/airdrop/payouts")
def payouts(
    x_admin_token: str = Header(default=""),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0)
):
    require_admin(x_admin_token)

    allowed = {"pending", "submitted", "confirmed", "failed", "review"}

    if status is not None and status not in allowed:
        raise HTTPException(status_code=400, detail="Invalid payout status")

    db = SessionLocal()
    try:
        query = select(Payout)

        if status:
            query = query.where(Payout.status == status)

        rows = db.scalars(
            query.order_by(Payout.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return [
            {
                "id": r.id,
                "applicant_id": r.applicant_id,
                "wallet_address": r.wallet_address,
                "mint_address": r.mint_address,
                "token_decimals": r.token_decimals,
                "amount_base_units": r.amount_base_units,
                "status": r.status,
                "transaction_signature": r.transaction_signature,
                "attempts": r.attempts,
                "last_error": r.last_error,
                "created_at": r.created_at,
                "updated_at": r.updated_at,
                "confirmed_at": r.confirmed_at
            }
            for r in rows
        ]
    finally:
        db.close()


@app.get("/admin/airdrop/audit")
def audit_events(
    x_admin_token: str = Header(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0)
):
    require_admin(x_admin_token)

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AuditEvent)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return [
            {
                "id": r.id,
                "actor": r.actor,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "details": r.details,
                "created_at": r.created_at
            }
            for r in rows
        ]
    finally:
        db.close()
