"""Frozen serialization for historical migrations and verification."""
import hashlib
import json
from datetime import timezone
from uuid import UUID

GENESIS = "0" * 64


def checksum(change, position, previous, correlation, legacy):
    fields = [
        "audit.v1", UUID(str(change.organization_id)).hex, position, previous,
        UUID(str(change.pk)).hex, UUID(str(change.actor_id)).hex,
        change.action, UUID(str(change.target_id)).hex,
        UUID(str(change.related_id)).hex if change.related_id else None,
        change.created_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        UUID(str(correlation)).hex, legacy,
    ]
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()
