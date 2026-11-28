import os
import hmac
from contextlib import asynccontextmanager
from fastapi import FastAPI, Header, HTTPException, Query
from sqlalchemy import select, func
from app.airdrop_db import init_db, SessionLocal, Applicant

ADMIN_TOKEN = os.getenv("AIRDROP_ADMIN_TOKEN", "").strip()

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(title="DIGO Telegram Airdrop API", version="1.0.0", lifespan=lifespan)

def require_admin(token: str):
    if not ADMIN_TOKEN or not hmac.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized")

@app.get("/health")
def health():
    return {"ok": True, "service": "DIGO Telegram Airdrop API"}

@app.get("/admin/airdrop/summary")
def summary(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    db = SessionLocal()
    try:
        total = db.scalar(select(func.count(Applicant.id))) or 0
        eligible = db.scalar(select(func.count(Applicant.id)).where(Applicant.status == "eligible")) or 0
        paid = db.scalar(select(func.count(Applicant.id)).where(Applicant.status == "paid")) or 0
        return {"total": total, "eligible_waiting": eligible, "paid": paid, "reward_per_applicant": 1000, "payout_enabled": False}
    finally:
        db.close()

@app.get("/admin/airdrop/applicants")
def applicants(x_admin_token: str = Header(default=""), limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)):
    require_admin(x_admin_token)
    db = SessionLocal()
    try:
        rows = db.scalars(select(Applicant).order_by(Applicant.created_at.desc()).limit(limit).offset(offset)).all()
        return [{"id":r.id,"telegram_id":r.telegram_id,"username":r.telegram_username,"wallet":r.wallet_address,"status":r.status,"reward_digo":r.reward_digo,"created_at":r.created_at} for r in rows]
    finally:
        db.close()
