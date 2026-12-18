import threading
from contextlib import contextmanager

from .client import CacheXClient


class ConnectionPool:

    def __init__(
        self,
        host="127.0.0.1",
        port=1234,
        max_connections=10,
        timeout=5.0
    ):
        if max_connections < 1:
            raise ValueError("Invalid pool size")

        self.host = host
        self.port = port
        self.max_connections = max_connections
        self.timeout = timeout

        self.available = []
        self.total_connections = 0
        self.closed = False

        self.condition = threading.Condition()

    def acquire(self):
        with self.condition:

            ready = self.condition.wait_for(
                lambda: (
                    self.closed
                    or bool(self.available)
                    or self.total_connections < self.max_connections
                ),
                timeout=self.timeout
            )

            if not ready:
                raise TimeoutError("Connection pool exhausted")

            if self.closed:
                raise RuntimeError("Pool is closed")

            if self.available:
                return self.available.pop()

            self.total_connections += 1

        # Establish TCP connection outside the lock
        try:
            client = CacheXClient(self.host, self.port)

        except BaseException:
            with self.condition:
                self.total_connections -= 1
                self.condition.notify()

            raise

        with self.condition:
            if self.closed:
                self.total_connections -= 1
                client.close()
                raise RuntimeError("Pool is closed")

        return client

    def release(self, client):
        with self.condition:

            discard = self.closed or client.sock is None

            if discard:
                self.total_connections -= 1
            else:
                self.available.append(client)

            self.condition.notify()

        if discard:
            client.close()

    @contextmanager
    def connection(self):
        client = self.acquire()

        try:
            yield client

        finally:
            self.release(client)

    def execute(self, *args):
        with self.connection() as client:
            return client.execute(*args)

    def get(self, key):
        return self.execute("get", key)

    def set(self, key, value):
        return self.execute("set", key, value)

    def delete(self, key):
        return self.execute("del", key)

    def close(self):
        with self.condition:
            self.closed = True

            clients = self.available[:]
            self.available.clear()

            self.total_connections -= len(clients)

            self.condition.notify_all()

        for client in clients:
            client.close()