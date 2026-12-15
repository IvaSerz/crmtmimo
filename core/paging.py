"""A bounded window over an already authorized and ordered result set."""
from dataclasses import dataclass, field
import re

from django.db.models import QuerySet


def name_contains(rows, query):
    """SQLite LIKE folds ASCII only. Treat Unicode search terms as literals too."""
    if query.isascii():
        return rows.filter(name__icontains=query)
    return rows.filter(name__iregex=re.escape(query))


@dataclass
class Window:
    offset: int = 0
    limit: int = 25
    count: int = field(init=False, default=0)

    def select(self, rows):
        if not 0 <= self.offset <= 2**31 or not 1 <= self.limit <= 100:
            raise ValueError("Invalid window")
        self.count = rows.count() if isinstance(rows, QuerySet) else len(rows)
        return rows[self.offset:self.offset + self.limit]
