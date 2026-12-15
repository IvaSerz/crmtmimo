import pytest
from django.contrib.auth import authenticate
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.timezone import now

from core.identity.models import User
from core.organizations.models import Membership, Organization, Team
from core.organizations.services import workspaces

pytestmark = pytest.mark.django_db


def test_email_login():
    user = User.objects.create_user("Demo@Example.org", "synthetic-password")
    assert user.password.startswith("argon2$argon2id$")
    assert authenticate(email="DEMO@example.org", password="synthetic-password") == user
    assert authenticate(email=user.email, password="invalid") is None
    with pytest.raises(ValidationError):
        User.objects.create_user("demo@example.org")


def test_isolation_and_revocation(django_assert_num_queries):
    a = Organization.objects.create(name="КАИРО")
    b = Organization.objects.create(name="ТИМиМО")
    user = User.objects.create_user("member@example.org")
    other = User.objects.create_superuser("operator@example.org")
    Membership.objects.create(user=user, organization=a)
    Membership.objects.create(user=other, organization=b)
    assert workspaces(AnonymousUser()) == ()
    assert [w.id for w in workspaces(other)] == [b.id]
    assert [w.id for w in workspaces(user)] == [a.id]
    link = Membership.objects.create(user=user, organization=b)
    with django_assert_num_queries(1):
        assert {w.id for w in workspaces(user)} == {a.id, b.id}
    link.active = False
    link.save()
    assert [w.id for w in workspaces(user)] == [a.id]
    User.objects.filter(pk=user.pk).update(is_active=False)
    assert workspaces(user) == ()
    b.archived_at = now()
    b.save()
    assert workspaces(other) == ()


def test_constraints():
    user = User.objects.create_user("test@example.org")
    for name in ("A", "B"):
        org = Organization.objects.create(name=name)
        for model, kwargs in [(Membership, {"user": user}), (Team, {"name": "Lab"})]:
            model.objects.create(organization=org, **kwargs)
            with pytest.raises(IntegrityError), transaction.atomic():
                model.objects.create(organization=org, **kwargs)
