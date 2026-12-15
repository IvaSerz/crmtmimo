from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from core.jobs.worker import requeue


class Command(BaseCommand):
    help = "Requeue one quarantined job after fixing its cause"

    def add_arguments(self, parser):
        parser.add_argument("job", type=UUID)
        parser.add_argument("--organization", type=UUID, required=True)

    def handle(self, *args, **options):
        if not requeue(options["organization"], options["job"]):
            raise CommandError("No matching quarantined job")
        self.stdout.write("requeued")
