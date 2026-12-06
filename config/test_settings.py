import os

os.environ.setdefault("GYM_DEBUG", "1")

from .settings import *  # noqa: E402,F403

DATABASES["default"]["NAME"] = ":memory:"  # noqa: F405
DATABASES["default"]["OPTIONS"] = {}  # noqa: F405
AXES_ENABLED = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
