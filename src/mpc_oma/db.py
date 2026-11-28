"""SQLite database schema (SQLAlchemy 2.0 ORM) and session management."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

SCHEMA_VERSION = "1"


def utcnow() -> datetime:
    return datetime.now().replace(microsecond=0)


class Base(DeclarativeBase):
    pass


class Meta(Base):
    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Institution(Base):
    __tablename__ = "institutions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    normalized_name: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    opportunities: Mapped[list["Opportunity"]] = relationship(back_populates="institution")


class RawImport(Base):
    """One imported file or pasted block, preserved exactly as received."""

    __tablename__ = "raw_imports"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(500))
    source_type: Mapped[str] = mapped_column(String(20))  # text|markdown|csv|json|docx|pdf
    origin_label: Mapped[Optional[str]] = mapped_column(String(100))  # internal only, never published
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    content: Mapped[str] = mapped_column(Text)
    archived_copy: Mapped[Optional[str]] = mapped_column(String(1000))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|processed|repeat|failed
    repeat_of_id: Mapped[Optional[int]] = mapped_column(ForeignKey("raw_imports.id"))
    error: Mapped[Optional[str]] = mapped_column(Text)
    stats: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    source_records: Mapped[list["SourceRecord"]] = relationship(back_populates="raw_import")


class Opportunity(Base):
    """One opportunity *cycle* (a new application cycle is a new row)."""

    __tablename__ = "opportunities"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(500))
    normalized_title: Mapped[str] = mapped_column(String(500), index=True)
    institution_id: Mapped[Optional[int]] = mapped_column(ForeignKey("institutions.id"))
    category: Mapped[str] = mapped_column(String(40))  # Category enum name
    category_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    category_overridden: Mapped[bool] = mapped_column(Boolean, default=False)
    category_hint: Mapped[Optional[str]] = mapped_column(String(200))

    country: Mapped[Optional[str]] = mapped_column(String(200))
    location: Mapped[Optional[str]] = mapped_column(String(300))
    who_can_apply: Mapped[Optional[str]] = mapped_column(Text)
    eligible_levels: Mapped[list[str]] = mapped_column(JSON, default=list)
    levels_basis: Mapped[Optional[str]] = mapped_column(Text)
    disciplines: Mapped[list[str]] = mapped_column(JSON, default=list)
    restrictions: Mapped[list[str]] = mapped_column(JSON, default=list)
    nigeria_eligibility: Mapped[str] = mapped_column(String(20), default="UNKNOWN")
    nigeria_basis: Mapped[Optional[str]] = mapped_column(Text)
    eligibility_overridden: Mapped[bool] = mapped_column(Boolean, default=False)

    description: Mapped[Optional[str]] = mapped_column(Text)
    offers: Mapped[Optional[str]] = mapped_column(Text)
    funding: Mapped[str] = mapped_column(String(20), default="UNKNOWN")
    funding_overridden: Mapped[bool] = mapped_column(Boolean, default=False)
    cost_details: Mapped[Optional[str]] = mapped_column(Text)

    deadline: Mapped[Optional[date]] = mapped_column(Date)
    deadline_text: Mapped[Optional[str]] = mapped_column(String(300))
    deadline_type: Mapped[str] = mapped_column(String(20), default="unknown")
    deadline_note: Mapped[Optional[str]] = mapped_column(String(300))
    opportunity_status: Mapped[str] = mapped_column(String(20), default="UNKNOWN")

    application_url: Mapped[Optional[str]] = mapped_column(String(2000))
    application_url_labelled: Mapped[bool] = mapped_column(Boolean, default=True)
    official_source: Mapped[Optional[str]] = mapped_column(String(2000))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    why_worth_exploring: Mapped[Optional[str]] = mapped_column(Text)
    why_generated: Mapped[bool] = mapped_column(Boolean, default=False)

    quality_status: Mapped[str] = mapped_column(String(40), index=True)
    quality_issues: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list)
    missing_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text)
    review_notes: Mapped[Optional[str]] = mapped_column(Text)
    republish_reason: Mapped[Optional[str]] = mapped_column(Text)

    cycle_label: Mapped[Optional[str]] = mapped_column(String(100))
    previous_cycle_id: Mapped[Optional[int]] = mapped_column(ForeignKey("opportunities.id"))
    merged_into_id: Mapped[Optional[int]] = mapped_column(ForeignKey("opportunities.id"))

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    last_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    institution: Mapped[Optional[Institution]] = relationship(back_populates="opportunities")
    sources: Mapped[list["SourceRecord"]] = relationship(
        back_populates="opportunity", order_by="SourceRecord.id"
    )
    events: Mapped[list["Event"]] = relationship(back_populates="opportunity", order_by="Event.id")
    previous_cycle: Mapped[Optional["Opportunity"]] = relationship(
        remote_side="Opportunity.id", foreign_keys=[previous_cycle_id]
    )

    @property
    def institution_name(self) -> Optional[str]:
        return self.institution.name if self.institution else None


class SourceRecord(Base):
    """The original text block an opportunity was extracted from (traceability)."""

    __tablename__ = "source_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    raw_import_id: Mapped[int] = mapped_column(ForeignKey("raw_imports.id"))
    opportunity_id: Mapped[Optional[int]] = mapped_column(ForeignKey("opportunities.id"))
    block_text: Mapped[str] = mapped_column(Text)
    extracted: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    disposition: Mapped[str] = mapped_column(String(40), default="created")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    raw_import: Mapped[RawImport] = relationship(back_populates="source_records")
    opportunity: Mapped[Optional[Opportunity]] = relationship(back_populates="sources")


class DuplicateFlag(Base):
    __tablename__ = "duplicate_flags"
    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    other_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    classification: Mapped[str] = mapped_column(String(20))  # DuplicateClass name
    score: Mapped[float] = mapped_column(Float)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|resolved
    resolution: Mapped[Optional[str]] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    opportunity: Mapped[Opportunity] = relationship(foreign_keys=[opportunity_id])
    other: Mapped[Opportunity] = relationship(foreign_keys=[other_id])


class Publication(Base):
    __tablename__ = "publications"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_id: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    output_dir: Mapped[str] = mapped_column(String(1000))
    total: Mapped[int] = mapped_column(Integer, default=0)
    counts: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)
    files: Mapped[list[str]] = mapped_column(JSON, default=list)

    items: Mapped[list["PublicationItem"]] = relationship(
        back_populates="publication", order_by="PublicationItem.serial", cascade="all, delete-orphan"
    )


class PublicationItem(Base):
    __tablename__ = "publication_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    publication_id: Mapped[int] = mapped_column(ForeignKey("publications.id"), index=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    serial: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(40))
    title_snapshot: Mapped[str] = mapped_column(String(500))

    publication: Mapped[Publication] = relationship(back_populates="items")
    opportunity: Mapped[Opportunity] = relationship()


class Event(Base):
    """Audit trail: imports, consolidations, edits, approvals, rejections..."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[Optional[int]] = mapped_column(ForeignKey("opportunities.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    detail: Mapped[Optional[str]] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    opportunity: Mapped[Optional[Opportunity]] = relationship(back_populates="events")


class LinkCheck(Base):
    __tablename__ = "link_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    field: Mapped[str] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(String(2000))
    reachable: Mapped[bool] = mapped_column(Boolean)
    status_code: Mapped[Optional[int]] = mapped_column(Integer)
    final_url: Mapped[Optional[str]] = mapped_column(String(2000))
    note: Mapped[Optional[str]] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    try:
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()
    except Exception:  # non-sqlite engines
        pass


class Database:
    """Owns the engine and hands out sessions."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{path}", future=True)
        Base.metadata.create_all(self.engine)
        self._sessionmaker = sessionmaker(self.engine, expire_on_commit=False)
        with self.session() as s:
            if s.get(Meta, "schema_version") is None:
                s.add(Meta(key="schema_version", value=SCHEMA_VERSION))
                s.commit()

    def session(self) -> Session:
        return self._sessionmaker()

    def dispose(self) -> None:
        self.engine.dispose()


def get_or_create_institution(session: Session, name: Optional[str]) -> Optional[Institution]:
    from mpc_oma.normalize import normalize_institution

    if not name or not name.strip():
        return None
    norm = normalize_institution(name)
    if not norm:
        return None
    inst = session.scalar(select(Institution).where(Institution.normalized_name == norm))
    if inst is None:
        inst = Institution(name=name.strip(), normalized_name=norm)
        session.add(inst)
        session.flush()
    return inst


def add_event(session: Session, opp: Optional[Opportunity], kind: str, detail: str = "") -> None:
    session.add(Event(opportunity_id=opp.id if opp else None, kind=kind, detail=detail))
