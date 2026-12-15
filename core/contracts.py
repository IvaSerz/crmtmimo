"""Public interfaces v1. No ORM or network dependencies."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Mapping, Protocol
from uuid import UUID


@dataclass(frozen=True)
class Manifest:
    key: str
    version: str
    requires: tuple[tuple[str, str], ...] = ()
    permissions: tuple[str, ...] = ()
    navigation: tuple[tuple[str, str], ...] = ()
    capabilities: tuple[str, ...] = ()
    object_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class Context:
    organization: UUID
    actor: UUID
    correlation: UUID


@dataclass(frozen=True)
class Reference:
    object_id: UUID
    revision: int


@dataclass(frozen=True)
class Event:
    id: UUID
    context: Context
    kind: str
    version: int
    subject: Reference
    occurred_at: datetime


Scalar = str | int | Decimal | datetime | bool | None


@dataclass(frozen=True)
class Page:
    snapshot: UUID
    rows: tuple[tuple[Reference, Mapping[str, Scalar]], ...]
    next_cursor: str | None


class Provider(Protocol):
    key: str
    version: str


class DataSource(Provider, Protocol):
    fields: Mapping[str, str]

    def read(self, ctx: Context, fields: tuple[str, ...], cursor: str | None) -> Page: ...


@dataclass(frozen=True)
class Finding:
    subject: Reference
    criterion: str
    method: str
    evidence: tuple[Reference, ...]
    state: Literal["pending", "running", "partial", "failed", "automatic_pass",
                   "review", "accepted", "rejected", "expired"]
    reviewer: UUID
    checked_at: datetime
    expires_at: datetime | None
    explanation: str
    limitations: str


class Verification(Provider, Protocol):
    def check(self, ctx: Context, subject: Reference, criterion: str) -> Finding: ...


@dataclass(frozen=True)
class Measurement:
    value: Decimal | None
    unit: str
    formula_version: str
    sources: tuple[Reference, ...]
    complete: bool


class Metric(Provider, Protocol):
    def compute(self, ctx: Context, start: datetime, end: datetime) -> Measurement: ...
