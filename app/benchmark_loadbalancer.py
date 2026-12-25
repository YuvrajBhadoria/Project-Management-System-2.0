"""TaskFlow Nginx horizontal scaling benchmark (local development only).
Compare one versus two API containers, both behind Nginx, with CacheX on
and rate limiting temporarily disabled. Uses read-only authenticated calls.
"""

import argparse
import asyncio
from collections import Counter, defaultdict
from getpass import getpass
import json
import hashlib
from pathlib import Path
import statistics
import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx


def parse_workloads(value):
    try:
        result = [tuple(map(int, item.split(":"))) for item in value.split(",")]
        if not result or any(c < 1 or n < c for c, n in result):
            raise ValueError
        return result
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("Use clients:requests, e.g. 1:1000,10:5000")


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * p
    lo = int(index)
    hi = min(lo + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo), 3)


def latency_stats(values):
    return {
        "mean_ms": round(statistics.mean(values), 3) if values else None,
        "p50_ms": percentile(values, 0.5),
        "p95_ms": percentile(values, 0.95),
        "p99_ms": percentile(values, 0.99),
    }


async def run_load(client, endpoints, clients, requests):
    async def worker(worker_id):
        results = defaultdict(list)
        failures = defaultdict(Counter)
        upstreams = Counter()
        for i in range(worker_id, requests, clients):
            name, path = endpoints[i % len(endpoints)]
            started = time.perf_counter()
            try:
                response = await client.get(path)
                elapsed = (time.perf_counter() - started) * 1000
                if response.status_code == 200:
                    results[name].append(elapsed)
                    upstreams[upstream_address(response)] += 1
                else:
                    failures[name][f"HTTP {response.status_code}"] += 1
            except httpx.RequestError as exc:
                failures[name][type(exc).__name__] += 1
        return results, failures, upstreams

    start = time.perf_counter()
    completed = await asyncio.gather(*(worker(i) for i in range(clients)))
    duration = time.perf_counter() - start
    samples = defaultdict(list)
    errors = defaultdict(Counter)
    upstreams = Counter()
    for result, failed, served in completed:
        upstreams.update(served)
        for name, values in result.items():
            samples[name].extend(values)
        for name, counts in failed.items():
            errors[name].update(counts)

    latencies = [v for values in samples.values() for v in values]
    success = len(latencies)
    result = {
        "clients": clients, "requests": requests, "successful": success,
        "failed": requests - success, "duration_seconds": round(duration, 3),
        "successful_rps": round(success / duration, 2),
        "attempted_rps": round(requests / duration, 2),
        "error_rate_pct": round(100 * (requests - success) / requests, 3),
        **latency_stats(latencies), "endpoints": {},
        "upstreams": dict(upstreams),
    }
    for name, _ in endpoints:
        good = len(samples[name])
        fail = sum(errors[name].values())
        result["endpoints"][name] = {
            "successful": good, "failed": fail, "errors": dict(errors[name]),
            **latency_stats(samples[name]),
        }
    return result


def upstream_address(response):
    # Nginx lists multiple addresses if it retries upstream connections.
    # Attribute a successful response to the final upstream.
    return response.headers.get("X-TaskFlow-Upstream", "unknown").rsplit(",", 1)[-1].strip() or "unknown"


def topology_ok(result, expected):
    upstreams = result["upstreams"]
    return "unknown" not in upstreams and len(upstreams) == expected


def display(result):
    print(f"\n{result['clients']} clients | {result['requests']:,} requests")
    print(f"OK: {result['successful']:,} | failed: {result['failed']:,} | "
          f"successful RPS: {result['successful_rps']:.2f} | "
          f"mean: {result['mean_ms']} ms | p95: {result['p95_ms']} ms | p99: {result['p99_ms']} ms")
    print(f"  Upstream distribution: {result['upstreams']}")
    print(f"  Error rate: {result['error_rate_pct']}%")
    for name, item in result["endpoints"].items():
        print(f"  {name:18} OK={item['successful']:>6} ERR={item['failed']:>5} "
              f"p95={item['p95_ms']} ms")
        if item["errors"]:
            print(f"    {item['errors']}")


async def benchmark(args, endpoints, token):
    maximum = max(c for c, _ in args.workloads)
    limits = httpx.Limits(max_connections=maximum, max_keepalive_connections=maximum)
    async with httpx.AsyncClient(
        base_url=args.base_url, cookies={"access_token": token},
        limits=limits, timeout=args.timeout, trust_env=False,
    ) as client:
        print("Checking authentication and endpoints...")
        for name, path in endpoints:
            response = await client.get(path)
            if response.status_code != 200:
                raise RuntimeError(
                    f"{name}: preflight HTTP {response.status_code}. "
                    "Check token, resource IDs and permissions."
                )
            print(f"  PASS {name}")

        expected = 1 if args.mode == "single" else 2
        probe = await run_load(client, endpoints, 2, 12)
        if probe["failed"] or not topology_ok(probe, expected):
            raise RuntimeError(
                f"Expected {expected} upstream(s), got {probe['upstreams']}, "
                f"errors={probe['failed']}. Ensure Nginx DNS has refreshed and "
                "X-TaskFlow-Upstream is enabled."
            )
        print(f"Verified upstream topology: {probe['upstreams']}")

        runs = []
        for clients, requests in args.workloads:
            for repeat in range(args.repeat):
                if args.warmup:
                    warm = await run_load(
                        client, endpoints, min(clients, args.warmup), args.warmup
                    )
                    if warm["failed"]:
                        raise RuntimeError(f"Warm-up failed: {warm['failed']} requests")
                result = await run_load(client, endpoints, clients, requests)
                result["repeat"] = repeat + 1
                result["topology_ok"] = topology_ok(result, expected)
                runs.append(result)
                display(result)

        return {
            "mode": args.mode, "base_url": args.base_url,
            "distribution": "equal round robin across four GET endpoints",
            "endpoint_names": [name for name, _ in endpoints],
            "resource_signature": hashlib.sha256(json.dumps(endpoints).encode()).hexdigest(),
            "workloads": args.workloads, "repeat": args.repeat,
            "warmup": args.warmup, "timeout": args.timeout, "runs": runs,
        }


def compare(first, second):
    data = [json.loads(Path(p).read_text()) for p in (first, second)]
    configs = {d["mode"]: d for d in data}
    if set(configs) != {"single", "dual"}:
        raise ValueError("Provide one single and one dual results file")
    off, on = configs["single"], configs["dual"]
    for key in ("base_url", "endpoint_names", "resource_signature", "workloads", "repeat", "warmup", "timeout"):
        if off[key] != on[key]:
            raise ValueError(f"Benchmark configurations differ: {key}")
    print(f"{'Clients':>7} {'Requests':>10} {'SINGLE RPS':>12} {'DUAL RPS':>12} {'Speedup':>9} {'SINGLE p95':>11} {'DUAL p95':>10}")
    for clients, requests in off["workloads"]:
        a = [r for r in off["runs"] if r["clients"] == clients and r["requests"] == requests]
        b = [r for r in on["runs"] if r["clients"] == clients and r["requests"] == requests]
        if not a or not b or any(r["failed"] or not r.get("topology_ok") for r in a + b):
            print(f"{clients:>7} {requests:>10}  INVALID: failed requests or incorrect upstream topology")
            continue
        off_rps = statistics.median(r["successful_rps"] for r in a)
        on_rps = statistics.median(r["successful_rps"] for r in b)
        off_p95 = statistics.median(r["p95_ms"] for r in a)
        on_p95 = statistics.median(r["p95_ms"] for r in b)
        print(f"{clients:>7} {requests:>10} {off_rps:>12.2f} {on_rps:>12.2f} "
              f"{on_rps/off_rps:>8.2f}x {off_p95:>10.2f} {on_p95:>10.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["single", "dual"])
    parser.add_argument("--task-id", type=UUID)
    parser.add_argument("--project-id", type=UUID)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--workloads", type=parse_workloads,
                        default=parse_workloads("1:1000,10:5000,50:10000,100:20000,200:20000"))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--warmup", type=int, default=200)
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compare", nargs=2)
    args = parser.parse_args()
    if args.compare:
        compare(*args.compare)
        return
    if not args.mode:
        parser.error("--mode is required")
    if args.repeat < 1 or args.warmup < 0 or args.timeout <= 0:
        parser.error("Invalid repeat/warmup/timeout")
    parsed = urlsplit(args.base_url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        parser.error("Only a local HTTP API is allowed")
    task_id = args.task_id or UUID(input("Task UUID: ").strip())
    project_id = args.project_id or UUID(input("Project UUID: ").strip())
    token = getpass("Paste access_token cookie value: ").strip()
    if not token:
        parser.error("Access token required")
    endpoints = [
        ("Current user", "/users/me"),
        ("Task details", f"/tasks/{task_id}"),
        ("Project tasks", f"/projects/{project_id}/tasks?page=1&limit=20"),
        ("Notifications", "/notifications"),
    ]
    print(f"Mode label: {args.mode}. Confirm CACHE_ENABLED=true and rate limiting disabled for both configurations.")
    try:
        result = asyncio.run(benchmark(args, endpoints, token))
    except (RuntimeError, httpx.RequestError) as exc:
        parser.exit(1, f"Benchmark failed: {exc}\n")
    output = args.output or Path(f"loadbalancer_{args.mode}.json")
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\nResults saved to {output}")
    if any(r["failed"] or not r["topology_ok"] for r in result["runs"]):
        print("WARNING: Failed requests or incorrect upstream topology. Investigate before reporting speedup.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
