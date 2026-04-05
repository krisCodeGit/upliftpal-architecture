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


@app.cli.command("sync-oura")
@with_appcontext
def sync_oura():
    """Pre-warm Oura vitality data for all active users.

    Designed to run as a cron job at ~5:30am so fresh edge states
    are ready before users open UpliftPal in the morning.

    Usage:
        flask --app manage:app sync-oura
        python manage.py sync-oura
    """
    import time
    from datetime import date

    from app.models import WearableConnection
    from app.wearables.vitality import _sync_from_oura

    connections = WearableConnection.query.filter_by(
        provider="oura", is_active=True
    ).all()

    if not connections:
        click.echo("No active Oura connections found.")
        return

    click.echo(f"Syncing Oura data for {len(connections)} active connection(s)...")

    synced = 0
    failed = 0

    for conn in connections:
        user = db.session.get(User, conn.user_id)
        if user is None:
            click.echo(f"  [skip] user_id={conn.user_id} not found")
            failed += 1
            continue

        try:
            signal = _sync_from_oura(user, conn, date.today())
            if signal:
                click.echo(
                    f"  [ok]   user={user.id} score={signal.vitality_score} "
                    f"tier={signal.vitality_tier}"
                )
                synced += 1
            else:
                click.echo(f"  [none] user={user.id} — no Oura data available yet")
                failed += 1
        except Exception as exc:
            click.echo(f"  [err]  user={user.id} — {exc}")
            failed += 1

        # Be respectful of Oura API rate limits
        if conn != connections[-1]:
            time.sleep(1)

    click.echo(f"\nDone. Synced: {synced}, Failed/skipped: {failed}")


if __name__ == "__main__":
    app.cli()
