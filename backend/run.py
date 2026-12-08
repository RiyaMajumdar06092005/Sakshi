"""Production WSGI entrypoint for the SAKSHI Django API server."""

from __future__ import annotations

import os
import sys

from django.core.management import execute_from_command_line
from waitress import serve

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "saakshi_django.settings")

from saakshi_django.wsgi import application  # noqa: E402


if __name__ == "__main__":
    # Ensure database migrations are applied before serving
    execute_from_command_line(["manage.py", "migrate", "--noinput"])

    host = os.environ.get("HOST", "0.0.0.0" if "--public" in sys.argv else "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    threads = int(os.environ.get("WEB_THREADS", "4"))

    print(f"Starting SAKSHI production WSGI server on http://{host}:{port} (threads={threads})")
    serve(application, host=host, port=port, threads=threads)
