"""WSGI config for SAAKSHI Django project."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "saakshi_django.settings")
application = get_wsgi_application()
