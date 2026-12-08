"""
Test settings: sqlite :memory:, SECRET_KEY fallback, fast password hashers.

Why: the base tests previously passed only with a manually exported SECRET_KEY
and a running postgres — reproducible CI without postgres was impossible.
How proved: `python manage.py test --settings=config.test_settings` is green in
CI (.github/workflows/test.yml) and locally without .env and without postgres.
"""
import os

# Set BEFORE importing base settings: enables the dev/test fallbacks there.
os.environ['RUNNING_TESTS'] = '1'

from .settings import *  # noqa: F401,F403

DEBUG = True

# Explicit sqlite in-memory — independent of base settings defaults.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# MD5 instead of PBKDF2: create_user() in tests is many times faster.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# In-memory email backend: allauth/dj-rest-auth must not touch SMTP in tests.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
