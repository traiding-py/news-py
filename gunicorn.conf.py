"""Gunicorn settings, read automatically by `gunicorn run:app`."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = 4
# The home page downloads every newspaper in parallel (up to 15 s each): avoid worker timeouts.
timeout = 120
