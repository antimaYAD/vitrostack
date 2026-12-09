from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, TypeDecorator, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

def _database_url() -> str:
    """DATABASE_URL, with the postgres:// / postgresql:// forms hosts hand out mapped to the psycopg 3 driver."""
    url = os.getenv("DATABASE_URL", "").strip() or "sqlite:///./vitrostack.db"
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")
if IS_SQLITE:
    _pool_opts: dict = {}
elif os.getenv("VERCEL"):
    # Serverless: each instance is short-lived, so don't hold a pool open; the host's pooled URL does the pooling.
    from sqlalchemy.pool import NullPool
    _pool_opts = {"poolclass": NullPool}
else:
    # Hosted Postgres drops idle connections; check before use and recycle well inside typical idle timeouts.
    _pool_opts = {"pool_pre_ping": True, "pool_recycle": 300, "pool_size": 5, "max_overflow": 5}
engine = create_engine(
    DATABASE_URL,
    # prepare_threshold=None: no server-side prepared statements, which PgBouncer-style poolers in
    # transaction mode (e.g. Supabase's port-6543 pooler) can't handle.
    connect_args={"check_same_thread": False} if IS_SQLITE else {"prepare_threshold": None},
    **_pool_opts,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

DEFAULT_ORG = "org_demo"
PLATFORM_ORG = "platform"  # organization_id of superadmin accounts; not a company


def now() -> datetime:
    return datetime.now(timezone.utc)


def uid() -> str:
    return uuid.uuid4().hex[:12]


class UTCDateTime(TypeDecorator):
    """SQLite drops tzinfo; always hand back aware UTC datetimes so the UI shows correct local times."""
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    name: Mapped[str] = mapped_column(String(200))
    client: Mapped[str | None] = mapped_column(String(200), nullable=True)
    city: Mapped[str] = mapped_column(String(100))
    building_height_m: Mapped[float] = mapped_column(Float)
    terrain: Mapped[int] = mapped_column(Integer, default=3)
    zone: Mapped[str] = mapped_column(String(20), default="typical")
    glass_spec: Mapped[str] = mapped_column(String(60), default="12mm_toughened")
    sealant_grade: Mapped[str] = mapped_column(String(40), default="dowsil_995")
    glazing_system: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    wind: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    silicone: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    cutting: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    bom: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    quote: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, onupdate=now)
    panels: Mapped[list["Panel"]] = relationship(back_populates="project", cascade="all, delete-orphan",
                                                 order_by="Panel.id")


class Panel(Base):
    __tablename__ = "panels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    tag: Mapped[str] = mapped_column(String(40))
    width_mm: Mapped[int] = mapped_column(Integer)
    height_mm: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    floor_level: Mapped[str | None] = mapped_column(String(40), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(200), nullable=True)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    shutters: Mapped[int | None] = mapped_column(Integer, nullable=True)  # sliding design: 2, 3 or 4
    project: Mapped[Project] = relationship(back_populates="panels")


class Offcut(Base):
    __tablename__ = "offcuts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    glass_spec: Mapped[str] = mapped_column(String(60))
    width_mm: Mapped[int] = mapped_column(Integer)
    height_mm: Mapped[int] = mapped_column(Integer)
    rack: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Number of identical pieces this row represents (nullable only so old databases can be migrated).
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True, default=1)
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="available")  # available | reserved | used
    reserved_for: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class AgentSession(Base):
    __tablename__ = "agent_sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    channel: Mapped[str] = mapped_column(String(20), default="web")
    user_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    project_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, onupdate=now)


class AgentMessage(Base):
    __tablename__ = "agent_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("agent_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant
    content: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class AgentToolLog(Base):
    __tablename__ = "agent_tool_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    session_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    tool: Mapped[str] = mapped_column(String(80))
    args: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class SiteEvent(Base):
    __tablename__ = "site_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    phone: Mapped[str] = mapped_column(String(30))
    direction: Mapped[str] = mapped_column(String(10))  # in | out
    text: Mapped[str] = mapped_column(Text)
    project_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    project_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(30))  # breakage | safety | info
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | approved | dismissed
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class PriceList(Base):
    """One editable price list per organisation (overrides on top of engine defaults)."""
    __tablename__ = "price_lists"
    organization_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, onupdate=now)


class PriceChange(Base):
    __tablename__ = "price_changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True)
    section: Mapped[str] = mapped_column(String(40))
    item: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    new_value: Mapped[float] = mapped_column(Float)
    changed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class WindowDesign(Base):
    """A window elevation drawn in the designer (frame, shape, mullion layout, opening types)."""
    __tablename__ = "window_designs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    project_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, onupdate=now)


class Organization(Base):
    """A customer company. Every tenant-scoped row's organization_id points at one of these."""
    __tablename__ = "organizations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | suspended
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="estimator")  # superadmin | admin | estimator | architect
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class Lead(Base):
    """A request for quote from the public landing page (no account needed)."""
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reference: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True, default=DEFAULT_ORG)
    full_name: Mapped[str] = mapped_column(String(120))
    company: Mapped[str] = mapped_column(String(160))
    role: Mapped[str] = mapped_column(String(20))  # architect | builder | contractor | buyer
    phone: Mapped[str] = mapped_column(String(20))
    city: Mapped[str] = mapped_column(String(100))
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str | None] = mapped_column(String(60), nullable=True)
    spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # values carried over from the quick specifier
    files: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{file_id, filename, size, rows, needs_review, error}]
    project_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # draft project made from the schedule
    status: Mapped[str] = mapped_column(String(20), default="new")  # new | contacted | quoted | won | lost
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, onupdate=now)


def _migrate():
    """Add new nullable columns to existing tables (lightweight; keeps existing data)."""
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing and col.nullable:
                    conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}"))


def init_db():
    Base.metadata.create_all(engine)
    _migrate()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
