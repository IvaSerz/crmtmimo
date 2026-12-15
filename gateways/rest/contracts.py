from rest_framework import serializers as s
from core.objects.models import Kind


class Strict(s.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise s.ValidationError({"non_field_errors": ["Unknown fields"]})
        return super().to_internal_value(data)


class Flag(s.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid", input=data)
        return data


class PageQuery(Strict):
    limit = s.IntegerField(default=25, min_value=1, max_value=100)
    offset = s.IntegerField(default=0, min_value=0, max_value=2147483648)


class Search(PageQuery):
    q = s.CharField(required=False, max_length=120)


class ObjectQuery(PageQuery):
    kind = s.CharField(required=False, max_length=80)
    team = s.UUIDField(required=False)


class LinkQuery(PageQuery):
    kind = s.ChoiceField(required=False, choices=Kind.choices)


class AuditQuery(PageQuery):
    correlation = s.UUIDField(required=False)
    action = s.CharField(required=False, max_length=64)


class ModuleQuery(PageQuery):
    enabled = s.ChoiceField(required=False, choices=("true", "false"))


class Identifier(s.Serializer):
    id = s.UUIDField()


class Named(Identifier):
    name = s.CharField()


class NewOrganization(Strict):
    name = s.CharField(max_length=160)
    administrator_id = s.UUIDField()


class NewTeam(Strict):
    name = s.CharField(max_length=120)


class Member(Identifier):
    email = s.EmailField()


class RoleUpdate(Strict):
    name = s.CharField(max_length=120)
    rules = s.DictField(child=Flag())


class NewRole(RoleUpdate):
    team = s.UUIDField(required=False, allow_null=True)


class Role(Identifier):
    name = s.CharField()
    rules = s.DictField(child=s.BooleanField())
    team = s.UUIDField(allow_null=True)
    system = s.BooleanField()
    assigned_to = s.ListField(child=s.UUIDField())


class Switch(Strict):
    enabled = Flag()


class Module(Switch):
    key = s.CharField()
    version = s.CharField()


class Transition(Identifier):
    state = Module()
    at = s.DateTimeField()
    actor = s.UUIDField()


class Revision(Strict):
    revision = s.IntegerField(min_value=1, max_value=9223372036854775807)


class Reference(Revision):
    object_id = s.UUIDField()


class Register(Strict):
    kind = s.CharField(max_length=80)
    team = s.UUIDField()
    local_id = s.UUIDField()


class ObjectInfo(Register):
    ref = Reference()
    archived_at = s.DateTimeField(allow_null=True)


class NewLink(Strict):
    target = s.UUIDField()
    kind = s.ChoiceField(choices=Kind.choices)


class Link(NewLink):
    id = s.UUIDField()
    source = s.UUIDField()


class AuditEntry(Identifier):
    position = s.IntegerField()
    correlation = s.UUIDField()
    actor = s.UUIDField()
    action = s.CharField()
    at = s.DateTimeField()
    target = s.UUIDField()
    related = s.UUIDField(allow_null=True)
    previous = s.CharField()
    digest = s.CharField()
    legacy = s.BooleanField()


class Upload(Strict):
    file = s.FileField()


class FileInfo(Named):
    size = s.IntegerField()
    sha256 = s.CharField()
    state = s.CharField()


class Profile(Strict):
    description = s.CharField(max_length=500, allow_blank=True)


class Entry(Named):
    description = s.CharField()


class Email(Strict):
    email = s.EmailField(max_length=254)


class Login(Email):
    password = s.CharField(trim_whitespace=False, max_length=1024)
    enroll = Flag(default=False)


class Token(Strict):
    token = s.CharField(max_length=128)


class ConfirmReset(Token):
    password = s.CharField(trim_whitespace=False, max_length=1024)


class AcceptInvite(Token):
    password = s.CharField(trim_whitespace=False, max_length=1024, required=False, default="")


class Factor(Strict):
    code = s.CharField(max_length=32)


class Index(s.Serializer):
    version = s.CharField()
    session = s.CharField()
    organizations = s.CharField()
    schema = s.CharField()


class SessionInfo(s.Serializer):
    authenticated = s.BooleanField()
    csrf = s.CharField()
    user_id = s.UUIDField(allow_null=True)


class Step(s.Serializer):
    step = s.ChoiceField(choices=("email", "factor", "confirm", "authenticated"))
    secret = s.CharField(required=False)
    uri = s.CharField(required=False)
    backup_codes = s.ListField(child=s.CharField(), required=False)


class ActiveSession(Identifier):
    current = s.BooleanField()
    started = s.DateTimeField()
    expires = s.DateTimeField()
    verified = s.BooleanField()


class Password(Strict):
    password = s.CharField(trim_whitespace=False, max_length=1024)


class Codes(s.Serializer):
    backup_codes = s.ListField(child=s.CharField())


class Accepted(s.Serializer):
    accepted = s.BooleanField()
