"""Print the live database facts used as delivery evidence.

Reads DATABASE_URL from the environment and prints the server version, the
alembic revision, the tables, their columns, the append-only triggers and the
row counts. No credential is printed.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine, inspect, text

TABLES = ("privacy_policy_versions", "privacy_consents", "privacy_consent_bindings")


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is required")
    engine = create_engine(url, future=True)

    with engine.connect() as connection:
        version = connection.execute(text("select version()")).scalar_one()
        database = connection.execute(text("select current_database()")).scalar_one()
        extensions = connection.execute(
            text("select extname, extversion from pg_extension order by extname")
        ).all()
        available = connection.execute(
            text(
                "select name, default_version from pg_available_extensions "
                "where name in ('vector', 'plpgsql') order by name"
            )
        ).all()
        revision = connection.execute(text("select version_num from alembic_version")).scalar_one()
        server_encoding = connection.execute(text("show server_encoding")).scalar_one()
        timezone = connection.execute(text("show timezone")).scalar_one()

    print("server.version: " + version)
    print("server.database: " + str(database))
    print("server.encoding: " + str(server_encoding))
    print("server.timezone: " + str(timezone))
    print("extensions: " + repr(extensions))
    print("extensions.available: " + repr(available))
    print("alembic.revision: " + revision)

    inspector = inspect(engine)
    for table in TABLES:
        columns = inspector.get_columns(table)
        print(f"table.{table}.columns: " + ", ".join(column["name"] for column in columns))
        checks = [check["name"] for check in inspector.get_check_constraints(table)]
        if checks:
            print(f"table.{table}.checks: " + ", ".join(sorted(checks)))

    with engine.connect() as connection:
        triggers = connection.execute(
            text(
                "select event_object_table, trigger_name, event_manipulation "
                "from information_schema.triggers where trigger_schema = 'public' "
                "order by event_object_table, event_manipulation"
            )
        ).all()
    for table, trigger, event in triggers:
        print(f"trigger.{table}.{trigger}: {event}")

    with engine.connect() as connection:
        for table in TABLES:
            count = connection.execute(text("select count(*) from " + table)).scalar_one()
            print(f"rows.{table}: {count}")

    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
