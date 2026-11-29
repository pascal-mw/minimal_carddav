import base64
import binascii
from functools import wraps

from django.conf import settings
from django.contrib.auth import authenticate
from django.http import HttpResponse

# Permission a user needs to read the address book. Superusers have it
# implicitly. Override in settings.py, e.g. with a custom permission.
DEFAULT_PERMISSION = "minimal_carddav.view_contact"


def get_required_permission():
    return getattr(settings, "MINIMAL_CARDDAV_PERMISSION", DEFAULT_PERMISSION)


def _unauthorized():
    resp = HttpResponse("Unauthorized", status=401)
    resp["WWW-Authenticate"] = 'Basic realm="CardDAV", charset="UTF-8"'
    return resp


def _parse_basic_auth(header):
    """Return (username, password) from a Basic auth header, or None."""
    if not header:
        return None
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not encoded:
        return None
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None
    username, sep, password = decoded.partition(":")
    if not sep:
        return None
    return username, password


def basic_auth_required(view_func):
    """Protect a CardDAV view with HTTP Basic Auth plus a permission check.

    * no or invalid credentials -> 401 with WWW-Authenticate challenge
    * valid credentials but missing permission -> 403
    """

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        credentials = _parse_basic_auth(request.META.get("HTTP_AUTHORIZATION"))
        if credentials is None:
            return _unauthorized()

        username, password = credentials
        # Passing the request lets brute-force protection backends
        # (e.g. django-axes) and auth signals see the client.
        user = authenticate(request, username=username, password=password)
        if user is None or not user.is_active:
            return _unauthorized()

        if not user.has_perm(get_required_permission()):
            return HttpResponse("Forbidden", status=403)

        request.user = user
        return view_func(request, *args, **kwargs)

    return wrapper
