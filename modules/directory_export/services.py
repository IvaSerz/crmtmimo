import json
from uuid import UUID

from core.activations import require_module
from modules.directory.services import entries

from .manifest import DIRECTORY_EXPORT


def export_json(actor, org: UUID) -> str:
    require_module(actor, org, DIRECTORY_EXPORT.key)
    return json.dumps([
        {"id": str(row.id), "name": row.name, "description": row.description}
        for row in entries(actor, org)
    ], ensure_ascii=False)
