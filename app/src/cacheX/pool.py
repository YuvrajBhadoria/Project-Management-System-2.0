import threading
from contextlib import contextmanager
from .serializer import serialize, deserialize
from .client import CacheXClient


class ConnectionPool:

    def __init__(
        self,
        host="127.0.0.1",
        port=1234,
        max_connections=10,
        timeout=5.0,
        wait_timeout=1.0
    ):
        if max_connections < 1:
            raise ValueError("Invalid pool size")

        self.host = host
        self.port = port
        self.max_connections = max_connections
        self.timeout = timeout
        self.wait_timeout = wait_timeout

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
                timeout=self.wait_timeout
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
            client = CacheXClient(self.host, self.port,self.timeout)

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
    
        value = self.execute("get", key)
        
        if value is not None:
            return deserialize(value)
        
        return None
        

    def set(self, key, value, ttl_ms=None):

        if ttl_ms is not None and ttl_ms <= 0:
            raise ValueError("TTL must be positive")

        serialized = serialize(value)

        result = self.execute("set", key, serialized)

        if ttl_ms is not None:
            self.expire(key, ttl_ms)

        return result

    def delete(self, key):
        return self.execute("del", key)

    def expire(self, key, ttl_ms):
        return self.execute("pexpire", key, str(ttl_ms))


    def ttl(self, key):
        return self.execute("pttl", key)
    
    def incr(self, key, ttl_ms):
        return self.execute("incr", key, str(ttl_ms))
    
    def close(self):
        with self.condition:
            self.closed = True

            clients = self.available[:]
            self.available.clear()

            self.total_connections -= len(clients)

            self.condition.notify_all()

        for client in clients:
            client.close()