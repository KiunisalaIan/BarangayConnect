from functools import wraps

from flask import abort
from flask_login import current_user, login_required


def roles_required(*roles):
    def wrap(fn):
        @wraps(fn)
        @login_required
        def inner(*args, **kwargs):
            if current_user.role not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return inner
    return wrap


def verified_required(fn):
    @wraps(fn)
    @login_required
    def inner(*args, **kwargs):
        if current_user.status != "verified":
            abort(403)
        return fn(*args, **kwargs)
    return inner
