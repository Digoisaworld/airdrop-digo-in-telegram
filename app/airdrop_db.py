import os
from sqlalchemy import create_engine, String, Integer, DateTime, Boolean, BigInteger, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATABASE_URL = os.getenv("AIRDROP_DATABASE_URL", "").strip()
if not DATABASE_URL:
    raise RuntimeError("AIRDROP_DATABASE_URL must point to the dedicated digo_airdrop database")
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5)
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
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

def init_db():
    Base.metadata.create_all(engine)
