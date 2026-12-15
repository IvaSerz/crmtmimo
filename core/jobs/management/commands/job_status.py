import json
from uuid import UUID

from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils.timezone import now

from core.events.models import Outbox
from core.jobs.models import Job, State


class Command(BaseCommand):
    help = "Queue state and up to 50 quarantined IDs for one organization"

    def add_arguments(self, parser):
        parser.add_argument("--organization", type=UUID, required=True)

    def handle(self, *args, **options):
        org = options["organization"]
        jobs = Job.objects.filter(event__organization_id=org)
        counts = jobs.values("state").annotate(total=Count("pk"))
        dead = jobs.filter(state=State.DEAD).order_by("pk").values(
            "id", "consumer", "attempts", "error_code", "requeues",
        )[:50]
        self.stdout.write(json.dumps({
            "pending_dispatch": Outbox.objects.filter(
                organization_id=org, dispatched_at=None,
            ).count(),
            "states": {row["state"]: row["total"] for row in counts},
            "expired_leases": jobs.filter(state=State.LEASED, lease_until__lte=now()).count(),
            "quarantine": list(dead),
        }, default=str, sort_keys=True))
