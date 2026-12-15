import json
from uuid import UUID

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from core.audit.services import verify_chain


class Command(BaseCommand):
    help = "Verify one organization audit chain and output its checkpoint"

    def add_arguments(self, parser):
        parser.add_argument("--organization", type=UUID, required=True)
        parser.add_argument("--position", type=int)
        parser.add_argument("--head")

    def handle(self, *args, **options):
        try:
            position, head = options["position"], options["head"]
            if (position is None) != (head is None):
                raise CommandError("Use --position and --head together")
            checkpoint = None if position is None else (position, head)
            self.stdout.write(json.dumps(verify_chain(options["organization"], checkpoint=checkpoint)))
        except ValidationError as exc:
            raise CommandError(str(exc)) from None
