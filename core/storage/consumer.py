"""Only the trusted registry imports this module during settings initialization."""
from core.jobs.consumers import Consumer


def authorize(actor, event):
    from core.permissions.policy import allowed
    from .services import pending_blob

    blob = pending_blob(event)
    return bool(blob and allowed(actor, event.context.organization, "files.upload", blob.team_id))


def inspect(event):
    from .services import inspect_pending

    inspect_pending(event)


INSPECT = Consumer("core.inspect_file", "core", ("file.uploaded",), inspect, authorize)
