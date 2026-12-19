"""Temporary TaskFlow profiler. Put this file in TaskFlow/app."""
import argparse
import json
import os
from collections import Counter, defaultdict
from contextvars import ContextVar
from pathlib import Path
from time import perf_counter

# A mutable list gets propagated to FastAPI's synchronous worker threads.
request_events = ContextVar("request_events", default=None)


def key_kind(key):
    key = str(key)
    if key.startswith("user:"):
        return "user"
    if key.startswith("task:"):
        return "task"
    if key.startswith(("org:", "organization:")) and ":member:" in key:
        return "organization_member"
    if key.startswith("project:"):
        if ":member:" in key:
            return "project_member"
        if ":access:" in key:
            return "project_access"
        if ":tasks:" in key:
            return "project_tasks"
        return "project"
    if key.startswith("acl:"):
        return "project_access"
    return "other"


def timed_call(original, operation, *args, key=None, **kwargs):
    events = request_events.get()
    if events is None:
        return original(*args, **kwargs)

    started = perf_counter()
    status = "ok"
    try:
        result = original(*args, **kwargs)
        if operation == "cache_get":
            status = "miss" if result is None else "hit"
        return result
    except Exception:
        status = "error"
        raise
    finally:
        elapsed = (perf_counter() - started) * 1000
        kind = key_kind(key) if key is not None else "all"
        events.append((operation, kind, status, elapsed))


class Profile:
    def __init__(self):
        self.requests = 0
        self.http_statuses = Counter()
        self.sql_per_request = Counter()
        self.counts = Counter()
        self.ms = defaultdict(float)
        self.api_ms = 0.0

    def record(self, events, status, api_ms):
        self.requests += 1
        self.http_statuses[str(status)] += 1
        self.api_ms += api_ms
        sql_count = 0
        for operation, kind, outcome, elapsed in events:
            bucket = (operation, kind, outcome)
            self.counts[bucket] += 1
            self.ms[bucket] += elapsed
            if operation == "sql_execute":
                sql_count += 1
        self.sql_per_request[sql_count] += 1

    def stats(self, operation, kind=None):
        counts = Counter()
        elapsed = 0.0
        for bucket, count in self.counts.items():
            op, category, outcome = bucket
            if op == operation and (kind is None or category == kind):
                counts[outcome] += count
                elapsed += self.ms[bucket]
        calls = sum(counts.values())
        result = {
            "calls": calls,
            "outcomes": dict(counts),
            "average_ms": round(elapsed / calls, 4) if calls else None,
        }
        if operation == "cache_get":
            result["hit_rate_pct"] = round(100 * counts["hit"] / calls, 2) if calls else None
        return result

    def summary(self, mode):
        kinds = sorted({kind for op, kind, status in self.counts if op == "cache_get"})
        sql_calls = sum(count * n for count, n in self.sql_per_request.items())
        return {
            "actual_cache_mode": mode,
            "profiled_requests": self.requests,
            "http_statuses": dict(self.http_statuses),
            "average_api_ms": round(self.api_ms / self.requests, 4) if self.requests else None,
            "average_sql_queries_per_request": round(sql_calls / self.requests, 4) if self.requests else None,
            "requests_by_sql_count": dict(sorted(self.sql_per_request.items())),
            "cache_get": self.stats("cache_get"),
            "cache_get_by_key_type": {kind: self.stats("cache_get", kind) for kind in kinds},
            "cache_set": self.stats("cache_set"),
            "postgresql_execute": self.stats("sql_execute"),
            "postgresql_pool_acquire": self.stats("pool_acquire"),
        }


def install_profiler(app, cache_class, cursor_class, db_pool, profile, requested_mode):
    original_get = cache_class.get
    original_set = cache_class.set
    original_execute = cursor_class.execute
    original_getconn = db_pool.getconn

    def cache_get(self, key, *args, **kwargs):
        return timed_call(original_get, "cache_get", self, key, *args, key=key, **kwargs)

    def cache_set(self, key, *args, **kwargs):
        return timed_call(original_set, "cache_set", self, key, *args, key=key, **kwargs)

    def execute(self, *args, **kwargs):
        return timed_call(original_execute, "sql_execute", self, *args, **kwargs)

    def getconn(*args, **kwargs):
        return timed_call(original_getconn, "pool_acquire", *args, **kwargs)

    cache_class.get = cache_get
    cache_class.set = cache_set
    cursor_class.execute = execute
    db_pool.getconn = getconn

    @app.middleware("http")
    async def measure(request, call_next):
        # Only profile the endpoint used by the existing benchmark.
        path = request.url.path
        if request.method != "GET" or not path.startswith("/tasks/") or path.count("/") != 2:
            return await call_next(request)

        actual_mode = "enabled" if isinstance(app.state.cache, cache_class) else "disabled"
        if actual_mode != requested_mode:
            raise RuntimeError(f"Requested {requested_mode}, but actual cache mode is {actual_mode}")

        events = []
        token = request_events.set(events)
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            request_events.reset(token)
            profile.record(events, status, (perf_counter() - started) * 1000)
            if profile.requests % 1000 == 0:
                print(f"Profiled {profile.requests} requests; "
                      f"SQL/request: {profile.summary(actual_mode)['average_sql_queries_per_request']}",
                      flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["enabled", "disabled"], required=True)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    # Set the mode before TaskFlow imports or starts its lifespan.
    os.environ["CACHE_ENABLED"] = "true" if args.mode == "enabled" else "false"

    import uvicorn
    from psycopg import Cursor
    from src.cacheX.pool import ConnectionPool
    from src.data.database import pool
    from src.main import app

    profile = Profile()
    install_profiler(app, ConnectionPool, Cursor, pool, profile, args.mode)

    output = Path(f"cache_profile_{args.mode}.json")
    print(f"Profiling TaskFlow with cache {args.mode}. Press Ctrl+C after benchmarking.")

    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    finally:
        actual_cache = getattr(app.state, "cache", None)
        actual_mode = (
            "enabled" if isinstance(actual_cache, ConnectionPool)
            else "disabled" if actual_cache is not None
            else "unknown"
        )
        report = profile.summary(actual_mode)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        print(f"Saved {output.resolve()}")


if __name__ == "__main__":
    main()
