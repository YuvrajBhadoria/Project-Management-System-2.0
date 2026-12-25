# TaskFlow

A containerized project management backend built with FastAPI, PostgreSQL, Celery, RabbitMQ, WebSockets, and a custom C++ in-memory cache called [CacheX](https://github.com/YuvrajBhadoria/Cache-It-Built-Redis-from-scratch-).

TaskFlow supports organizations, teams, projects, tasks, comments, activity logs, background report generation, and realtime notifications. The backend is designed to operate across multiple API instances, with shared state and explicit failure-handling mechanisms.

## Highlights

- JWT cookie-based authentication and role-based access control.
- Layered architecture: routes, services, data access, and models.
- Cache-aside reads, TTLs, version-based invalidation, and graceful cache failure handling.
- Custom CacheX Python SDK with a thread-safe connection pool and a binary TCP protocol.
- Distributed fixed-window rate limiting using an atomic increment-with-TTL command.
- Asynchronous reports and scheduled deadline reminders using Celery and RabbitMQ.
- PostgreSQL advisory locks, atomic report claiming, fencing tokens, lease recovery, and bounded attempts.
- Transactional outbox for reliable asynchronous event publication.
- RabbitMQ fanout and authenticated WebSockets across API instances.
- Docker Compose deployment with Nginx load balancing, persistent storage, and automatic schema migrations.

## Architecture

```mermaid
flowchart TD
    C["HTTP and WebSocket clients"] --> N["Nginx reverse proxy"]
    N --> A["FastAPI instance 1"]
    N --> B["FastAPI instance 2"]
    A <--> D[("PostgreSQL")]
    B <--> D
    A <--> X["CacheX"]
    B <--> X
    D --> O["Transactional outbox publisher"]
    O --> R["RabbitMQ"]
    S["Celery Beat"] --> R
    R --> W["Celery worker processes"]
    W <--> D
    R -->|"Notification fanout"| A
    R -->|"Notification fanout"| B
    M["Alembic migration job"] --> D
```

PostgreSQL is the source of truth. Both API instances share the same database, cache, broker and JWT signing configuration. The notification consumer and WebSocket connection registry run independently in each API process.

## Technology stack

| Component | Technology |
| --- | --- |
| API | Python 3.14, FastAPI, Uvicorn |
| Database | PostgreSQL 18, psycopg 3, psycopg_pool |
| Migrations | Alembic |
| Authentication | JWT cookies, Argon2 password hashing |
| Cache | CacheX (C++17), custom Python SDK |
| Background jobs | Celery |
| Messaging | RabbitMQ, Kombu, aio-pika |
| Realtime updates | WebSockets |
| Reverse proxy | Nginx |
| Deployment | Docker, Docker Compose |
| Testing | pytest, integration and E2E tests, shell smoke tests |

## Key engineering decisions

| Problem | Approach |
| --- | --- |
| Expensive repeated queries | Cache-aside reads and cached access lookups |
| Invalidation of filtered/paginated task lists | Versioned cache keys and TTLs |
| Cache service unavailable | Bounded socket/pool timeouts and fail-open fallback |
| Concurrent requests across replicas | Atomic increment plus TTL in CacheX |
| Duplicate scheduled jobs | PostgreSQL advisory locks |
| Duplicate report execution | Atomic database claims |
| Abandoned report processing | Lease expiry, recovery, attempt limits and fencing tokens |
| Database write succeeds but message publication fails | Transactional outbox and retry |
| Notification delivered to the wrong API process | RabbitMQ fanout and per-process WebSocket registries |
| API process unavailable | Nginx routes to the remaining healthy/reachable instance |

### Report generation

```mermaid
sequenceDiagram
    participant C as Client
    participant A as FastAPI
    participant D as PostgreSQL
    participant O as Outbox publisher
    participant R as RabbitMQ
    participant W as Celery worker
    C->>A: Request project report
    A->>D: Create report record and outbox event
    A-->>C: Report ID and initial status
    O->>D: Claim pending outbox event
    O->>R: Publish report job
    O->>D: Record publication after confirmation
    R->>W: Deliver job
    W->>D: Atomically claim report
    W->>D: Generate and persist report with fencing check
    C->>A: Fetch report status/result
    A->>D: Read report
    A-->>C: Report status and result
```

### Notification delivery

```mermaid
flowchart LR
    W["Celery worker"] --> D["PostgreSQL notification + outbox event"]
    D --> O["Outbox publisher"]
    O --> R["RabbitMQ fanout exchange"]
    R --> A["API 1 notification consumer"]
    R --> B["API 2 notification consumer"]
    A --> S1["Matching local WebSocket connections"]
    B --> S2["Matching local WebSocket connections"]
```

WebSockets carry event and notification identifiers; clients fetch notification details from the REST API. Offline notifications remain available through PostgreSQL. WebSocket delivery itself is best-effort; it is not an exactly-once delivery guarantee.

### CacheX

CacheX is a separate C++ learning project integrated into TaskFlow. Its implementation uses an event loop, hash tables, an expiration heap and supporting data structures. Its Python SDK handles request framing, response decoding, serialization and pooled TCP connections.

The rate limiter uses one atomic server-side operation to update the counter and establish its expiry, rather than a separate GET/SET sequence. The current policy is a fixed window of 100 requests per 60 seconds, identified by verified JWT subject or client IP. The API remains available if CacheX is unavailable, with rate limiting temporarily disabled.

## Run locally with Docker

### Prerequisites

- Docker Engine and Docker Compose
- Git
- Both TaskFlow and CacheX source repositories, including their Dockerfiles

Clone both repositories into a common parent directory:

```bash
git clone https://github.com/YuvrajBhadoria/Project-Management-System-2.0.git TaskFlow
git clone https://github.com/YuvrajBhadoria/Cache-It-Built-Redis-from-scratch-.git CacheX
```

Build the two local images used by Compose:

```bash
docker build -t taskflow-api:1.0 ./TaskFlow/app
docker build -t cachex:1.0 ./CacheX/src

cd TaskFlow/app
```

Create a local `.env.docker` file (do not commit it):

```dotenv
POSTGRES_USER=taskflow
POSTGRES_PASSWORD=REPLACE_WITH_RANDOM_HEX
POSTGRES_DB=TaskFlow

RABBITMQ_DEFAULT_USER=taskflow
RABBITMQ_DEFAULT_PASS=REPLACE_WITH_RANDOM_HEX

JWT_SECRET_KEY=REPLACE_WITH_RANDOM_HEX

CACHE_ENABLED=true
```

Generate distinct random values for each secret, for example with `openssl rand -hex 32`. The Compose connection URLs expect URL-safe credentials (otherwise encode username/password components). The existing native development `.env` file can remain separate.

Validate and launch:

```bash
docker compose --env-file .env.docker config --quiet
docker compose --env-file .env.docker up -d
docker compose --env-file .env.docker ps -a
```

- API documentation: http://127.0.0.1:8000/docs
- RabbitMQ administration: http://127.0.0.1:15673
- Notification WebSocket: ws://127.0.0.1:8000/ws/notifications

The one-shot `migrate` service exits successfully after applying the schema. The database is initially empty on a fresh volume; register a user and create test data through the API.

Inspect logs and stop services:

```bash
docker compose --env-file .env.docker logs -f api api2 worker outbox
docker compose --env-file .env.docker down
```

Avoid `down -v` unless intentionally deleting the persistent database and broker volumes. This local deployment binds the public-facing API and management UI to loopback and does not terminate TLS.

## API overview

Swagger/OpenAPI provides the authoritative request/response schemas.

| Endpoint | Purpose |
| --- | --- |
| `POST /register` | Register |
| `POST /login` | Login and set access-token cookie |
| `GET /users/me` | Current user |
| `POST /organizations` | Create organization |
| `POST /projects/{project_id}/tasks` | Create task |
| `GET /projects/{project_id}/tasks` | List, filter, search and paginate tasks |
| `GET /tasks/{task_id}` | Fetch task details |
| `PATCH /tasks/{task_id}` | Update task |
| `PATCH /tasks/{task_id}/assign` | Assign task |
| `PATCH /tasks/{task_id}/status` | Update status |
| `DELETE /tasks/{task_id}` | Archive task |
| `POST /projects/{project_id}/reports` | Request report |
| `GET /reports/{report_id}` | Retrieve report status/result |
| `/ws/notifications` | Authenticated notification stream |

## Performance

Local task-detail endpoint benchmark, cache disabled vs. enabled:

| Concurrent clients | Requests | Cache off (req/s) | Cache on (req/s) | Throughput speedup | Off p95 (ms) | On p95 (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,000 | 148.92 | 214.12 | 1.44x | 11.36 | 7.27 |
| 10 | 5,000 | 225.59 | 445.78 | 1.98x | 68.37 | 33.43 |
| 50 | 10,000 | 212.53 | 351.93 | 1.66x | 346.56 | 393.48 |
| 100 | 20,000 | 212.61 | 306.60 | 1.44x | 609.94 | 985.20 |

Cache-enabled throughput improved in all four measured configurations. Tail latency improved at 1 and 10 clients but increased at 50 and 100 clients. These are local development measurements, not production throughput or SLA guarantees. They predate the final Nginx deployment and should not be presented as a load-balanced benchmark.

### Horizontal Scaling Benchmark — Nginx Load Balancing

To evaluate horizontal scaling, TaskFlow was benchmarked with one
FastAPI instance and two FastAPI instances behind Nginx.

Both configurations shared the same PostgreSQL, CacheX and RabbitMQ
infrastructure and ran on the same machine.

#### Benchmark Configuration

- **Architecture:** Docker Compose + Nginx
- **Load balancing:** Round-robin
- **Caching:** Enabled
- **Rate limiting:** Temporarily disabled for benchmarking
- **Workload:** Authenticated read-only API requests
- **Total measured requests:** 112,000

#### Benchmark Results

| Concurrent Clients | Requests | Single RPS | Dual RPS | Speedup | Single p95 (ms) | Dual p95 (ms) |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1,000 | 166.31 | 168.53 | 1.01x | 10.31 | 8.78 |
| 10 | 5,000 | 383.93 | 612.28 | 1.59x | 36.29 | 38.29 |
| 50 | 10,000 | 343.44 | 446.15 | 1.30x | 213.54 | 307.85 |
| 100 | 20,000 | 210.06 | 406.67 | 1.94x | 1437.96 | 690.55 |
| 200 | 20,000 | 254.22 | 347.63 | 1.37x | 2228.45 | 1633.46 |

#### Key Achievements

- Achieved up to **1.94x throughput improvement** through horizontal scaling.
- Reached a peak throughput of **612.28 requests per second**.
- Reduced p95 latency by **52%** at 100 concurrent clients.
- Achieved **96.8% of ideal two-replica linear scaling** at 100 clients.
- Improved throughput across all tested concurrency levels.
- Verified request distribution and API instance failover through Nginx.

#### Analysis

Horizontal scaling significantly improved throughput, especially under
higher concurrent workloads. However, improvements were not consistently
linear, and p95 latency increased at 10 and 50 concurrent clients.

Both API instances share physical hardware and backend infrastructure.
Potential bottlenecks include CPU contention, database connection pools,
CacheX processing capacity and network overhead.

These results represent local, single-run benchmarks rather than
production capacity guarantees.

## Testing

Development testing includes unit tests for auth, services, caching, scheduled jobs and WebSockets; database integration tests; and isolated end-to-end tests with separate PostgreSQL database and RabbitMQ vhost.

Run the unit suite from `app/` with the local development dependencies installed:

```bash
python -m pytest Tests/unit -v
```

Live integration/E2E tests require their isolated test database, migrations and broker configuration. Do not point destructive or fault-injection tests at a database containing important data.

The containerized smoke suite exercises the running local deployment:

```bash
chmod +x test_docker.sh
./test_docker.sh
```

Reported smoke test results: **7/7 passed** — API availability, migration revision, Celery connectivity, load balancing, API instance failure, CacheX outage handling, CacheX restart. It temporarily stops services and should only be run against a development stack.

Additional manual checks cover authenticated requests, shared rate limiting and WebSocket fanout.

## Project layout

```text
app/
├── src/
│   ├── routes/          # HTTP and WebSocket routes
│   ├── service/         # Business logic
│   ├── data/            # PostgreSQL access
│   ├── models/          # Request/response models
│   ├── core/            # Auth, cache helpers, rate limiting, WebSocket manager
│   ├── cacheX/          # Python SDK
│   ├── jobs/            # Celery tasks, worker lifecycle, outbox, consumer
│   ├── alembic/         # Database migrations
│   └── main.py          # FastAPI lifecycle
├── Tests/
├── nginx/
├── Dockerfile
├── compose.yaml
├── requirements.txt
└── test_docker.sh
```

## Scope and limitations

TaskFlow is a production-oriented learning project, not a fully highly available production deployment. The API tier is horizontally replicated, but PostgreSQL, RabbitMQ, CacheX, and Nginx each remain single instances. Cache restart resets in-memory data and rate-limit counters. Outbox delivery can be retried and duplicated; atomic claims, constraints and idempotency handle relevant duplicate processing. Fixed-window rate limiting permits bursts near window boundaries.

For public deployment, additional work would include TLS, managed secret handling, security review, monitoring/alerts, backup and restore testing, resource limits, and replication/failover of critical infrastructure. The local upstream diagnostic response header should be removed before public deployment.

## Author

Yuvraj Bhadoria — [GitHub](https://github.com/YuvrajBhadoria)
