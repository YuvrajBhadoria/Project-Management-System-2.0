"""TaskFlow Phase 7.10: HTTP benchmark with cache disabled vs enabled.

Install: python -m pip install httpx
Run this from TaskFlow/app while the API is running.

    python benchmarkCache_dedicated.py --mode disabled --task-id YOUR_TASK_UUID
    python benchmarkCache_dedicated.py --mode enabled --task-id YOUR_TASK_UUID
    python benchmarkCache_dedicated.py --compare dedicated_benchmark_disabled.json dedicated_benchmark_enabled.json

Set CACHE_ENABLED in TaskFlow's .env and restart the API before EACH run.
The mode flag labels results; it does not change the API configuration.
A token is prompted securely, or read from TASKFLOW_TOKEN. It is never saved.
For cookie authentication, add --cookie-name access_token (or the actual
cookie name in TaskFlow). Paste the exact cookie value when prompted.
"""

import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from getpass import getpass
from http.cookies import SimpleCookie
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import sys
import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx


DEFAULT_WORKLOADS = "1:1000,10:10000,50:10000,100:20000"


def parse_workloads(text):
    workloads = []
    try:
        for item in text.split(","):
            concurrency, requests = map(int, item.split(":"))
            if concurrency < 1 or requests < concurrency:
                raise ValueError
            workloads.append((concurrency, requests))
    except ValueError:
        raise argparse.ArgumentTypeError(
            "Use concurrency:requests pairs, e.g. 1:1000,10:10000"
        )
    if len(set(workloads)) != len(workloads):
        raise argparse.ArgumentTypeError("Workloads must not repeat")
    return workloads


def percentile(sorted_values, p):
    if not sorted_values:
        return None
    index = (len(sorted_values) - 1) * p
    lower = int(index)
    upper = min(lower + 1, len(sorted_values) - 1)
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (
        index - lower
    )


def stats(values):
    ordered = sorted(values)
    return {
        "avg_ms": statistics.mean(ordered) if ordered else None,
        "p50_ms": percentile(ordered, 0.50),
        "p95_ms": percentile(ordered, 0.95),
        "p99_ms": percentile(ordered, 0.99),
        "max_ms": ordered[-1] if ordered else None,
    }


async def run_requests(clients, path, concurrency, requests):
    # Each worker owns one client and reuses its own keep-alive connection.
    # No retries: failures count as failed requests.
    successful_ms = []
    errors = Counter()

    async def worker(client, count):
        latencies = []
        failures = Counter()
        for _ in range(count):
            start = time.perf_counter()
            try:
                response = await client.get(path)
                elapsed_ms = (time.perf_counter() - start) * 1000
                if response.status_code == 200:
                    latencies.append(elapsed_ms)
                else:
                    failures[f"HTTP {response.status_code}"] += 1
            except httpx.RequestError as exc:
                failures[type(exc).__name__] += 1
        return latencies, failures

    start = time.perf_counter()
    results = await asyncio.gather(
        *(worker(clients[i], requests // concurrency + (i < requests % concurrency))
          for i in range(concurrency))
    )
    duration = time.perf_counter() - start

    for latencies, failures in results:
        successful_ms.extend(latencies)
        errors.update(failures)

    success = len(successful_ms)
    return {
        "concurrency": concurrency,
        "requests": requests,
        "successful": success,
        "failed": requests - success,
        "error_rate_pct": (requests - success) / requests * 100,
        "error_types": dict(errors),
        "duration_s": duration,
        "attempted_rps": requests / duration,
        "successful_rps": success / duration,
        **stats(successful_ms),
    }


def fmt(n, decimals=2):
    return "n/a" if n is None else f"{n:,.{decimals}f}"


def print_result(result):
    print(
        f"  {result['successful']:,}/{result['requests']:,} OK | "
        f"{fmt(result['successful_rps'])} req/s | "
        f"avg {fmt(result['avg_ms'])} ms | "
        f"P50 {fmt(result['p50_ms'])} | P95 {fmt(result['p95_ms'])} | "
        f"P99 {fmt(result['p99_ms'])} | max {fmt(result['max_ms'])} ms"
    )
    if result["failed"]:
        print(f"  FAILED: {result['error_types']}")


async def benchmark(args, path, token):
    # Credentials go only to the explicitly selected API (no redirects).
    if args.cookie_name:
        cookie = SimpleCookie()
        cookie[args.cookie_name] = token
        headers = {"Cookie": cookie.output(header="").strip()}
    else:
        headers = {"Authorization": f"Bearer {token}"}
    result = {
        "mode": args.mode,
        "client_strategy": "dedicated",
        "auth_mode": "cookie" if args.cookie_name else "bearer",
        "cookie_name": args.cookie_name,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "base_url": args.base_url.rstrip("/"),
        "path": path,
        "workloads": [list(pair) for pair in args.workloads],
        "repeat": args.repeat,
        "warmup": args.warmup,
        "http_timeout_s": args.timeout,
        "response_sha256": None,
        "runs": [],
    }

    for concurrency, requests in args.workloads:
        print(f"\n{args.mode.upper()} | {concurrency} clients | {requests:,} requests")
        for repeat in range(1, args.repeat + 1):
            async with AsyncExitStack() as stack:
                clients = [
                    await stack.enter_async_context(httpx.AsyncClient(
                        base_url=args.base_url,
                        headers=headers,
                        timeout=args.timeout,
                        limits=httpx.Limits(
                            max_connections=1,
                            max_keepalive_connections=1,
                            keepalive_expiry=30,
                        ),
                        follow_redirects=False,
                        trust_env=False,
                    ))
                    for _ in range(concurrency)
                ]
                response = await clients[0].get(path)
                if response.status_code != 200:
                    raise RuntimeError(
                        f"Preflight returned HTTP {response.status_code}. "
                        "Check the API, JWT, resource ID and permissions."
                    )
                try:
                    # Detect changed task data or different cached/uncached
                    # responses without storing the original response body.
                    content = response.json()
                    fingerprint = hashlib.sha256(
                        json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
                    ).hexdigest()
                except ValueError as exc:
                    raise RuntimeError("Preflight did not return valid JSON") from exc
                if result["response_sha256"] is None:
                    result["response_sha256"] = fingerprint
                elif fingerprint != result["response_sha256"]:
                    raise RuntimeError("Response changed during the benchmark. Keep test data unchanged.")

                # Warm the DB, client connections and (when enabled) cache.
                # Warm-up is excluded from timing and must succeed.
                warm_count = max(concurrency, args.warmup)
                warm = await run_requests(clients, path, concurrency, warm_count)
                if warm["failed"]:
                    raise RuntimeError(f"Warm-up failed: {warm['error_types']}")
                print(f"Run {repeat}/{args.repeat} (warm-up: {warm_count})")
                run = await run_requests(clients, path, concurrency, requests)
                run["repeat"] = repeat
                result["runs"].append(run)
                print_result(run)

    return result


def load_results(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def median_metric(runs, key):
    values = [run[key] for run in runs if run.get(key) is not None]
    return statistics.median(values) if values else None


def compare_results(first, second):
    by_mode = {r["mode"]: r for r in (first, second)}
    if set(by_mode) != {"disabled", "enabled"}:
        raise ValueError("Comparison requires one disabled and one enabled result.")
    disabled = by_mode["disabled"]
    enabled = by_mode["enabled"]

    for key in ("base_url", "path", "workloads", "repeat", "warmup", "http_timeout_s", "auth_mode", "cookie_name", "client_strategy"):
        if disabled.get(key) != enabled.get(key):
            raise ValueError(f"Benchmark settings differ: {key}. Repeat with identical settings.")
    if disabled["response_sha256"] != enabled["response_sha256"]:
        raise ValueError("Preflight responses differ. Check data and cache correctness before comparing.")

    print("\nTASKFLOW: CACHE DISABLED vs ENABLED")
    print("Metrics are medians across runs (latency is in milliseconds).")
    print(f"{'Clients':>7} {'Requests':>10} {'Off req/s':>12} {'On req/s':>12} {'Speedup':>9} {'Off P95':>10} {'On P95':>10}")
    print("-" * 77)
    had_errors = False
    for concurrency, requests in disabled["workloads"]:
        def matching(data):
            return [r for r in data["runs"] if r["concurrency"] == concurrency
                    and r["requests"] == requests]

        off, on = matching(disabled), matching(enabled)
        if len(off) != disabled["repeat"] or len(on) != enabled["repeat"]:
            raise ValueError("Missing benchmark runs.")
        off_rps, on_rps = median_metric(off, "successful_rps"), median_metric(on, "successful_rps")
        off_p95, on_p95 = median_metric(off, "p95_ms"), median_metric(on, "p95_ms")
        bad = sum(x["failed"] for x in off + on)
        had_errors |= bool(bad)
        ratio = f"{on_rps / off_rps:.2f}x" if off_rps and not bad else "n/a"
        print(f"{concurrency:>7} {requests:>10,} {fmt(off_rps):>12} {fmt(on_rps):>12} {ratio:>9} {fmt(off_p95):>10} {fmt(on_p95):>10}")
        for name, rows in (("OFF", off), ("ON", on)):
            print(
                f"  {name}: avg {fmt(median_metric(rows, 'avg_ms'))} | "
                f"P50 {fmt(median_metric(rows, 'p50_ms'))} | "
                f"P99 {fmt(median_metric(rows, 'p99_ms'))} | "
                f"errors {sum(r['failed'] for r in rows):,}"
            )
    if had_errors:
        print("\nWARNING: Some requests failed. Speedup is suppressed for those workloads; investigate before reporting performance.")
    return not had_errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["enabled", "disabled"])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--cookie-name", help="Authenticate via this exact cookie name instead of an Authorization header")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--task-id", type=UUID)
    target.add_argument("--project-id", type=UUID)
    target.add_argument("--path", help="Relative GET endpoint, e.g. /projects/UUID/tasks?page=1&limit=5")
    parser.add_argument("--workloads", type=parse_workloads, default=parse_workloads(DEFAULT_WORKLOADS))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compare", nargs=2, metavar=("DISABLED_JSON", "ENABLED_JSON"))
    args = parser.parse_args()

    if args.compare:
        return 0 if compare_results(*(load_results(p) for p in args.compare)) else 2
    if not args.mode:
        parser.error("--mode is required unless using --compare")
    if args.repeat < 1 or args.warmup < 1 or args.timeout <= 0:
        parser.error("--repeat, --warmup and --timeout must be positive")
    url = urlsplit(args.base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error("Provide an HTTP(S) base URL without credentials, query or fragment.")

    if args.path:
        path = args.path
    elif args.project_id:
        # Smaller page sizes help stay below CacheX's current 4096-byte limit.
        path = f"/projects/{args.project_id}/tasks?page=1&limit=5"
    elif args.task_id:
        path = f"/tasks/{args.task_id}"
    else:
        path = f"/tasks/{UUID(input('Task UUID: ').strip())}"
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        parser.error("--path must be a relative API path beginning with a single /")

    if args.cookie_name and not re.fullmatch(r"[A-Za-z0-9_!#$%&'*+.^`|~-]+", args.cookie_name):
        parser.error("Invalid cookie name. Enter the exact name shown in browser DevTools.")
    prompt = f"Paste the value of cookie {args.cookie_name}: " if args.cookie_name else "Paste your TaskFlow access token: "
    token = (os.getenv("TASKFLOW_TOKEN") or getpass(prompt)).strip()
    if not args.cookie_name and token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token or any(c in token for c in ("\r", "\n")):
        parser.error("A valid access token or cookie value is required.")

    print(f"Target: {args.base_url.rstrip('/')}{path}")
    print(f"Mode label: {args.mode}. Ensure CACHE_ENABLED matches and Uvicorn was restarted.")
    result = asyncio.run(benchmark(args, path, token))
    output = args.output or Path(f"dedicated_benchmark_{args.mode}.json")
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\nSaved results: {output}")
    if any(run["failed"] for run in result["runs"]):
        print("Some requests failed. Do not report these as clean performance results.")
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, httpx.RequestError) as exc:
        print(f"Benchmark failed: {exc}", file=sys.stderr)
        sys.exit(1)
