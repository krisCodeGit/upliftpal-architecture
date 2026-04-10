"""CLI entrypoint for the sanitized public reference service."""

from __future__ import annotations

import click
from flask.cli import with_appcontext

from app import create_app, db

app = create_app()


@app.cli.command("init-db")
@with_appcontext
def init_db() -> None:
    """Create database tables for local verification."""
    db.create_all()
    click.echo("Initialized the sanitized reference database.")


@app.cli.command("describe-stack")
@with_appcontext
def describe_stack() -> None:
    """Print the high-level deployment shape documented in this repo."""
    lines = [
        "Cloudflare -> Nginx -> Gunicorn -> Flask",
        "State: SQLite for local reference data, logs for traceability",
        "Focus: deployment patterns, reliability, and public-safe examples",
    ]
    for line in lines:
        click.echo(line)


if __name__ == "__main__":
    app.cli()
