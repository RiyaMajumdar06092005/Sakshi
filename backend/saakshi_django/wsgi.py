"""WSGI config for SAKSHI Django project."""

import os
from pathlib import Path

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "saakshi_django.settings")
application = get_wsgi_application()

# On Vercel serverless cold starts with /tmp SQLite, ensure auth tables exist.
if os.environ.get("VERCEL"):
    from django.conf import settings
    from django.core.management import call_command

    db_file = Path(str(settings.DATABASES["default"]["NAME"]))
    if not db_file.exists():
        call_command("migrate", verbosity=0, interactive=False)
