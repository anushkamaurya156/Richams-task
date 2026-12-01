from functools import wraps

from django.core.exceptions import PermissionDenied


def staff_required(view_func):
    """Allow only authenticated staff users; raise PermissionDenied (403) otherwise."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return _wrapped
