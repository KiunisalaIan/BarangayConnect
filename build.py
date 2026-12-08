"""Vercel build step (see pyproject.toml). Prepares the database on each deploy.

Runs only when a database URL is configured. Set SEED_DEMO=1 to load demo data into an empty database.
"""
import os
import sys


def main():
    if not (os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")):
        print("build: no DATABASE_URL/POSTGRES_URL, skipping database setup")
        return
    from bcapp import create_app
    from bcapp.cli import setup
    app = create_app()
    with app.app_context():
        print("build:", setup(seed_demo=os.environ.get("SEED_DEMO") == "1"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # show a clear message in the Vercel build log
        print(f"build: database setup failed: {exc}", file=sys.stderr)
        raise
