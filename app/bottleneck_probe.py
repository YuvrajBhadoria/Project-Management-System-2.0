"""Local-only TaskFlow bottleneck diagnostic. Run in TaskFlow/app."""
import argparse
import asyncio
import contextvars
import getpass
import json
import os
import statistics
from collections import Counter, defaultdict
from contextlib import AsyncExitStack
from functools import wraps
from pathlib import Path
from time import perf_counter
from uuid import UUID

CLOCK = contextvars.ContextVar("probe_clock", default=None)
FIELDS = (
    "app_ms", "thread_wait_ms", "thread_work_ms", "cache_get_ms",
    "cache_pool_ms", "cache_wire_ms", "sql_ms", "db_pool_ms",
)
HEADER = {k: "x-probe-" + k.replace("_", "-") for k in FIELDS}


def timed(original, field):
    @wraps(original)
    def wrapped(*args, **kwargs):
        stats = CLOCK.get()
        if stats is None:
            return original(*args, **kwargs)
        start = perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            stats[field] += (perf_counter() - start) * 1000
    return wrapped


def instrument_threads():
    import anyio.to_thread
    original = anyio.to_thread.run_sync

    @wraps(original)
    async def run_sync(func, *args, **kwargs):
        stats = CLOCK.get()
        if stats is None:
            return await original(func, *args, **kwargs)

        queued = perf_counter()

        def work(*work_args):
            start = perf_counter()
            stats["thread_wait_ms"] += (start - queued) * 1000
            try:
                return func(*work_args)
            finally:
                stats["thread_work_ms"] += (perf_counter() - start) * 1000

        return await original(work, *args, **kwargs)

    anyio.to_thread.run_sync = run_sync


class TimingMiddleware:
    """Time from ASGI entry to response start; measurements can overlap."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        stats = defaultdict(float)
        token = CLOCK.set(stats)
        started = perf_counter()

        async def send_with_timing(message):
            if message["type"] == "http.response.start":
                stats["app_ms"] = (perf_counter() - started) * 1000
                message = dict(message)
                headers = list(message.get("headers", []))
                headers += [
                    (HEADER[name].encode(), f"{stats[name]:.6f}".encode())
                    for name in FIELDS
                ]
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_timing)
        finally:
            CLOCK.reset(token)


def serve(args):
    # Local diagnostic only. No changes to .env or TaskFlow source files.
    os.environ["CACHE_ENABLED"] = "true" if args.mode == "enabled" else "false"
    if args.pool_size is not None:
        os.environ["CACHEX_POOL_SIZE"] = str(args.pool_size)

    import uvicorn
    from psycopg import Cursor
    from src.cacheX.client import CacheXClient
    from src.cacheX.pool import ConnectionPool
    from src.data.database import pool
    from src.main import app

    instrument_threads()
    ConnectionPool.get = timed(ConnectionPool.get, "cache_get_ms")
    ConnectionPool.acquire = timed(ConnectionPool.acquire, "cache_pool_ms")
    CacheXClient.execute = timed(CacheXClient.execute, "cache_wire_ms")
    Cursor.execute = timed(Cursor.execute, "sql_ms")
    pool.getconn = timed(pool.getconn, "db_pool_ms")

    @app.get("/__probe/async", include_in_schema=False)
    async def async_ping():
        return {"ok": True}

    @app.get("/__probe/sync", include_in_schema=False)
    def sync_ping():
        return {"ok": True}

    # Report the actual mode and the pool size created by the lifespan.
    @app.get("/__probe/config", include_in_schema=False)
    async def config():
        cache = app.state.cache
        return {
            "mode": "enabled" if isinstance(cache, ConnectionPool) else "disabled",
            "pool_size": getattr(cache, "max_connections", None),
        }

    print("Diagnostic routes are temporary and bound to localhost.")
    uvicorn.run(TimingMiddleware(app), host="127.0.0.1", port=args.port,
                access_log=False, workers=1)


def percentile(values, fraction):
    values = sorted(values)
    if not values:
        return None
    index = min(len(values)-1, max(0, int((len(values)-1)*fraction + 0.5)))
    return round(values[index], 4)


async def run_case(base_url, path, headers, clients, count, dedicated):
    import httpx

    async with AsyncExitStack() as stack:
        def client(limit):
            return httpx.AsyncClient(
                base_url=base_url, headers=headers, timeout=15,
                limits=httpx.Limits(max_connections=limit,
                                    max_keepalive_connections=limit,
                                    keepalive_expiry=30),
                follow_redirects=False, trust_env=False,
            )

        if dedicated:
            connections = [
                await stack.enter_async_context(client(1)) for _ in range(clients)
            ]
        else:
            shared = await stack.enter_async_context(client(clients))
            connections = [shared] * clients

        async def worker(conn, n):
            observations = []
            errors = Counter()
            for _ in range(n):
                started = perf_counter()
                try:
                    response = await conn.get(path)
                    elapsed = (perf_counter() - started) * 1000
                    if response.status_code != 200:
                        errors[str(response.status_code)] += 1
                        continue
                    sample = {name: float(response.headers[HEADER[name]]) for name in FIELDS}
                    sample["client_ms"] = elapsed
                    sample["outside_app_ms"] = elapsed - sample["app_ms"]
                    observations.append(sample)
                except httpx.RequestError as exc:
                    errors[type(exc).__name__] += 1
            return observations, errors

        async def run(total):
            return await asyncio.gather(*(
                worker(conn, total // clients + (i < total % clients))
                for i, conn in enumerate(connections)
            ))

        # Warm keep-alive connections and the task cache. Exclude warm-up.
        warm = await run(max(100, clients))
        if any(errors for _, errors in warm):
            raise RuntimeError(f"Warm-up failed for {path}: {[dict(e) for _, e in warm if e]}")
        started = perf_counter()
        results = await run(count)
        elapsed = perf_counter() - started

    rows = [row for samples, _ in results for row in samples]
    errors = Counter()
    for _, failures in results:
        errors.update(failures)
    report = {
        "clients": clients, "requests": count, "success": len(rows),
        "failed": count - len(rows), "errors": dict(errors),
        "duration_s": round(elapsed, 4),
        "rps": round(len(rows) / elapsed, 2),
    }
    for name in ("client_ms", "outside_app_ms", *FIELDS):
        values = [row[name] for row in rows]
        report[name] = {
            "avg": round(statistics.fmean(values), 4) if values else None,
            "p95": percentile(values, 0.95),
            "p99": percentile(values, 0.99),
        }
    return report


async def benchmark(args):
    import httpx

    base_url = f"http://127.0.0.1:{args.port}"
    token = os.getenv("TASKFLOW_TOKEN") or getpass.getpass("Paste access_token cookie value: ")
    if not token or any(c in token for c in '\r\n'):
        raise ValueError("An access_token cookie value is required")
    headers = {"Cookie": f"access_token={token}"}
    path = f"/tasks/{args.task_id}"
    async with httpx.AsyncClient(base_url=base_url, headers=headers,
                                 trust_env=False, timeout=15) as client:
        info = (await client.get("/__probe/config")).json()
        response = await client.get(path)
        if response.status_code != 200:
            raise RuntimeError(f"Task endpoint preflight returned HTTP {response.status_code}. Check cookie and task UUID.")
        if HEADER["app_ms"] not in response.headers:
            raise RuntimeError("Start this script with the server command first.")

    out = Path(args.output or f"bottleneck_{info['mode']}.json")
    report = {"server": info, "task_response_bytes": len(response.content), "runs": []}
    cases = [
        ("async_baseline", "/__probe/async", False),
        ("sync_baseline", "/__probe/sync", False),
        ("task_shared_client", path, False),
        ("task_dedicated_clients", path, True),
    ]

    # Interleave cases at each concurrency so they run close in time.
    for n in args.clients:
        for name, target, dedicated in cases:
            result = await run_case(base_url, target, headers, n,
                                    max(args.requests, n), dedicated)
            result["case"] = name
            report["runs"].append(result)
            out.write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(f"{n:3} clients | {name:23} | {result['rps']:8.2f} req/s | "
                  f"HTTP {result['client_ms']['avg']} ms | ASGI {result['app_ms']['avg']} ms | "
                  f"pool {result['cache_pool_ms']['avg']} ms | "
                  f"failed {result['failed']}", flush=True)
    print(f"Saved {out.resolve()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    server = sub.add_parser("server")
    server.add_argument("--mode", choices=["enabled", "disabled"], default="enabled")
    server.add_argument("--pool-size", type=int)
    server.add_argument("--port", type=int, default=8000)
    run = sub.add_parser("run")
    run.add_argument("--task-id", type=UUID, required=True)
    run.add_argument("--clients", type=int, nargs="+", default=[1, 10, 50, 100])
    run.add_argument("--requests", type=int, default=1000)
    run.add_argument("--port", type=int, default=8000)
    run.add_argument("--output")
    args = parser.parse_args()
    if args.command == "server":
        if args.pool_size is not None and args.pool_size < 1:
            parser.error("--pool-size must be positive")
        serve(args)
    else:
        if args.requests < 1 or any(n < 1 for n in args.clients):
            parser.error("requests and clients must be positive")
        asyncio.run(benchmark(args))


if __name__ == "__main__":
    main()
