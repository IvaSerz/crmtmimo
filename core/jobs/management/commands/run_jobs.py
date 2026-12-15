import json
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from core.jobs.worker import run_batch


class Command(BaseCommand):
    help = "Dispatch outbox rows and process a bounded batch of database jobs"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--seconds", type=int, default=40)
        parser.add_argument("--organization", type=UUID)

    def handle(self, *args, **options):
        limit, seconds = options["limit"], options["seconds"]
        if not 1 <= limit <= 1000 or not 1 <= seconds <= 300:
            raise CommandError("Expected --limit 1..1000 and --seconds 1..300")
        stats = run_batch(limit=limit, seconds=seconds, org=options["organization"])
        self.stdout.write(json.dumps(stats, sort_keys=True))
