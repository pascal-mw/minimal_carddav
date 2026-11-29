import warnings


class DjangoBasicAuthMiddleware:
    """Deprecated no-op kept for backwards compatibility.

    Authentication used to be enforced by this middleware for *every* request
    of the host project (including /admin/ and all other apps). It is now done
    per CardDAV view by ``minimal_carddav.auth.basic_auth_required``, so this
    middleware does nothing and can be removed from ``MIDDLEWARE``.
    """

    def __init__(self, get_response):
        warnings.warn(
            "minimal_carddav.middleware.DjangoBasicAuthMiddleware is deprecated "
            "and does nothing; CardDAV views now authenticate themselves. "
            "Remove it from MIDDLEWARE.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)
