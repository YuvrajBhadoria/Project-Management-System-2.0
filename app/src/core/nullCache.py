class NullCache:

    def get(self, key):
        return None

    def set(self, key, value, ttl_ms=None):
        return None

    def delete(self, key):
        return 0

    def close(self):
        pass