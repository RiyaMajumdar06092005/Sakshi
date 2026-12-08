"""ASGI config for SAAKSHI Django project."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "saakshi_django.settings")
application = get_asgi_application()
