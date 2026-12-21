from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def createEvent(conn, event_type, payload):

    query = """
        INSERT INTO outbox_events (
            event_type,
            payload
        )
        VALUES (%s, %s)
        RETURNING *;
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            query,
            (event_type, Jsonb(payload))
        )

        return cur.fetchone()
    

def getNextEvent(conn):

    query = """
        SELECT *
        FROM outbox_events
        WHERE published_at IS NULL
          AND next_attempt_at <= NOW()
        ORDER BY next_attempt_at, created_at, id
        LIMIT 1
        FOR UPDATE SKIP LOCKED;
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query)
        return cur.fetchone()
    
    
def markPublished(conn, event_id):

    query = """
        UPDATE outbox_events
        SET published_at = NOW(),
            attempts = attempts + 1,
            error_message = NULL
        WHERE id = %s
          AND published_at IS NULL;
    """

    with conn.cursor() as cur:
        cur.execute(query, (event_id,))
        

def scheduleEventRetry(conn, event_id, delay, error_message):

    query = """
        UPDATE outbox_events
        SET attempts = attempts + 1,
            next_attempt_at =
                NOW() + (%s * INTERVAL '1 second'),
            error_message = %s
        WHERE id = %s
          AND published_at IS NULL;
    """

    with conn.cursor() as cur:
        cur.execute(
            query,
            (delay, error_message, event_id)
        )