from contextlib import contextmanager
from psycopg.rows import tuple_row
from src.data.database import pool


@contextmanager
def advisory_lock(lock_id):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=tuple_row) as cur:
                cur.execute(
                    "SELECT pg_try_advisory_xact_lock(%s)",
                    (lock_id,)
                )
                acquired = cur.fetchone()[0]

            if not acquired:
                yield None
                return

            yield conn