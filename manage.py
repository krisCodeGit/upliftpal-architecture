"""CLI entrypoint for running the Flask app and handy commands."""

from app import create_app, db
from app.models import User, Subscription, Preference
from flask.cli import with_appcontext
import click

app = create_app()

@app.cli.command("init-db")
@with_appcontext
def init_db():
    db.create_all()
    click.echo("Initialized the database.")

if __name__ == "__main__":
    app.cli()
