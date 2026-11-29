import os

from sqlalchemy import (
    create_engine, String, Integer, DateTime, Boolean,
    BigInteger, SmallInteger, Text, ForeignKey,
    UniqueConstraint, CheckConstraint, Index, func, text
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    DeclarativeBase, Mapped, mapped_column, sessionmaker
)

DATABASE_URL = os.getenv("AIRDROP_DATABASE_URL", "").strip()

if not DATABASE_URL:
    raise RuntimeError(
        "AIRDROP_DATABASE_URL must point to the dedicated digo_airdrop database"
    )

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Applicant(Base):
    __tablename__ = "airdrop_applicants"

    __table_args__ = (
        UniqueConstraint("telegram_id", name="uq_airdrop_telegram_id"),
        UniqueConstraint("wallet_address", name="uq_airdrop_wallet_address"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    telegram_username: Mapped[str] = mapped_column(String(100), default="")
    first_name: Mapped[str] = mapped_column(String(150), default="")
    wallet_address: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="eligible", index=True)
    reward_digo: Mapped[int] = mapped_column(Integer, default=1000)
    channel_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    group_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[object] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[object] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )


class LedgerEntry(Base):
    __tablename__ = "airdrop_ledger"

    __table_args__ = (
        CheckConstraint(
            "amount_base_units > 0",
            name="ck_airdrop_ledger_amount_positive"
        ),
        UniqueConstraint(
            "idempotency_key",
            name="uq_airdrop_ledger_idempotency"
        ),
        Index("idx_airdrop_ledger_applicant", "applicant_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    applicant_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("airdrop_applicants.id"),
        nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(30), nullable=False)
    amount_base_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference_type: Mapped[str] = mapped_column(String(30), nullable=False)
    reference_id: Mapped[str | None] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(150), nullable=False)
    created_at: Mapped[object] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Payout(Base):
    __tablename__ = "airdrop_payouts"

    __table_args__ = (
        CheckConstraint(
            "amount_base_units > 0",
            name="ck_airdrop_payouts_amount_positive"
        ),
        CheckConstraint(
            "token_decimals BETWEEN 0 AND 18",
            name="ck_airdrop_payouts_decimals"
        ),
        CheckConstraint(
            "attempts >= 0",
            name="ck_airdrop_payouts_attempts"
        ),
        CheckConstraint(
            "status IN ('pending','submitted','confirmed','failed','review')",
            name="ck_airdrop_payouts_status"
        ),
        UniqueConstraint("applicant_id", name="uq_airdrop_payout_applicant"),
        UniqueConstraint("idempotency_key", name="uq_airdrop_payout_idempotency"),
        UniqueConstraint("transaction_signature", name="uq_airdrop_payout_signature"),
        Index("idx_airdrop_payouts_status", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    applicant_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("airdrop_applicants.id"),
        nullable=False
    )
    wallet_address: Mapped[str] = mapped_column(String(64), nullable=False)
    mint_address: Mapped[str] = mapped_column(String(64), nullable=False)
    token_decimals: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    amount_base_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )
    idempotency_key: Mapped[str] = mapped_column(String(150), nullable=False)
    transaction_signature: Mapped[str | None] = mapped_column(String(100))
    signed_transaction: Mapped[str | None] = mapped_column(Text)
    recent_blockhash: Mapped[str | None] = mapped_column(String(100))
    last_valid_block_height: Mapped[int | None] = mapped_column(BigInteger)
    locked_by: Mapped[str | None] = mapped_column(String(100))
    lease_expires_at: Mapped[object | None] = mapped_column(
        DateTime(timezone=True)
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[object] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )
    confirmed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "airdrop_audit_events"

    __table_args__ = (
        Index("idx_airdrop_audit_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(100))
    details: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[object] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def init_db():
    Base.metadata.create_all(engine)
