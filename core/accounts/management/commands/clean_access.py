from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.utils.timezone import now

from core.accounts.models import RateBucket, Ticket


class Command(BaseCommand):
    help = "Remove expired sessions, challenges and rate limits"

    def handle(self, *args, **options):
        stamp = now()
        for model, column in ((Session, "expire_date"), (Ticket, "expires"), (RateBucket, "expires")):
            removed, _ = model.objects.filter(**{column + "__lte": stamp}).delete()
            self.stdout.write(f"{model.__name__}: {removed}")
