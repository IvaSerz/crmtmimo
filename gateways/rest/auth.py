from rest_framework.authentication import SessionAuthentication


class Session(SessionAuthentication):
    def authenticate_header(self, request):
        return "Session"

    def authenticate(self, request):
        result = super().authenticate(request)
        # DRF's default session authenticator only checks CSRF after login.
        if result is None and request.method not in ("GET", "HEAD", "OPTIONS"):
            if getattr(request.parser_context["view"], "public_form", False):
                self.enforce_csrf(request)
        return result
