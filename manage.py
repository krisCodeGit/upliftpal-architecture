"""CLI entrypoint for the public architecture example app."""

from __future__ import annotations

import click
from flask.cli import with_appcontext

from app import create_app, db

app = create_app()


@app.cli.command("init-db")
@with_appcontext
def init_db() -> None:
    """Create database tables for local development."""
    db.create_all()
    click.echo("Initialized the local database.")


@app.cli.command("describe-stack")
@with_appcontext
def describe_stack() -> None:
    """Print the high-level deployment shape documented in this repo."""
    lines = [
        "Cloudflare -> Nginx -> Gunicorn -> Flask",
        "State: database-backed persistence and structured logs",
        "Focus: deployment patterns, reliability, and architectural boundaries",
    ]
    for line in lines:
        click.echo(line)


if __name__ == "__main__":
    app.cli()
