import os
from datetime import UTC, datetime
from time import time

from sqlalchemy import JSON, DateTime, Float, String, UniqueConstraint, create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("vertical", "phone"), UniqueConstraint("vertical", "email"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    vertical: Mapped[str] = mapped_column(String(24))
    phone: Mapped[str | None] = mapped_column(String(16))
    email: Mapped[str | None] = mapped_column(String(254))
    score: Mapped[int]
    urgent: Mapped[bool]
    hot: Mapped[bool]
    status: Mapped[str] = mapped_column(String(24), default="new")
    email_state: Mapped[str] = mapped_column(String(24), default="unsent")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=lambda: datetime.now(UTC))
    data: Mapped[dict] = mapped_column(JSON)


class DiscoveryThrottle(Base):
    __tablename__ = "discovery_throttle"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    next_at: Mapped[float] = mapped_column(Float)


def reserve_nominatim_request(factory, duration):
    now = time()
    with factory.begin() as db:
        result = db.execute(text("""
            INSERT INTO discovery_throttle (provider, next_at) VALUES ('nominatim', :next_at)
            ON CONFLICT (provider) DO UPDATE SET next_at = excluded.next_at
            WHERE discovery_throttle.next_at <= :now
        """), {"now": now, "next_at": now + duration})
        return result.rowcount == 1


def sessions(url=None):
    if not url:
        url = os.getenv("DATABASE_URL")
        if not url and os.getenv("VERCEL"):
            raise RuntimeError("DATABASE_URL is required on Vercel.")
        if not url and os.getenv("RENDER"):
            raise RuntimeError("DATABASE_URL is required on Render.")
        url = url or "sqlite:///./leads.sqlite3"
    if url.startswith(("postgres://", "postgresql://")):
        url = make_url(url.replace("postgres://", "postgresql://", 1)).set(
            drivername="postgresql+psycopg"
        )
    sqlite = str(url).startswith("sqlite")
    options = {"pool_pre_ping": True, "pool_recycle": 300}
    if sqlite:
        options["connect_args"] = {"check_same_thread": False}
        if str(url).endswith(":memory:"):
            options["poolclass"] = StaticPool
        engine = create_engine(url, **options)
        Base.metadata.create_all(engine)
    else:
        engine = create_engine(url, pool_size=2, max_overflow=2, pool_timeout=4,
                               connect_args={"connect_timeout": 8}, **options)
        # Serialize first-run schema creation across cold starts.
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(58419203)"))
            Base.metadata.create_all(connection)
    return sessionmaker(engine, expire_on_commit=False)


def duplicate(db, lead):
    statement = select(Lead).where(Lead.vertical == lead.vertical)
    if lead.phone:
        match = db.scalar(statement.where(Lead.phone == lead.phone))
        if match:
            return match
    if lead.email:
        return db.scalar(statement.where(Lead.email == lead.email))
    return None

