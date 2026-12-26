"""PostgreSQL access."""
from contextlib import contextmanager

import pandas as pd
import psycopg

from .config import DATABASE_URL, SQL

URL = DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")


@contextmanager
def connect():
    """One transaction: everything is saved, or nothing is."""
    with psycopg.connect(URL, connect_timeout=10) as connection:
        yield connection


def prepare():
    with connect() as c:
        for name in ("01_schema.sql", "02_views.sql"):
            c.execute((SQL / name).read_text(encoding="utf-8"))


def load(connection, table, frame, clear="ALL"):
    """Replace rows with the fast COPY command. `clear` is ALL, None or a WHERE clause."""
    if clear is not None:
        connection.execute(f"DELETE FROM {table}" + ("" if clear == "ALL" else f" WHERE {clear}"))
    clean = frame.astype(object).where(frame.notna(), None)
    with connection.cursor().copy(f"COPY {table} ({', '.join(frame.columns)}) FROM STDIN") as copy:
        for row in clean.itertuples(index=False, name=None):
            copy.write_row(row)


def query(sql, params=None, connection=None):
    """A table as a DataFrame. With `connection` it also sees rows of that transaction that are not saved yet."""
    if connection is None:
        with connect() as connection:
            return query(sql, params, connection)
    cursor = connection.execute(sql, params)
    frame = pd.DataFrame(cursor.fetchall(), columns=[d.name for d in cursor.description])
    numeric = [d.name for d in cursor.description if d.type_code == 1700]  # numeric -> float
    return frame.astype({name: float for name in numeric})
