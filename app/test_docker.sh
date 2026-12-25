#!/usr/bin/env bash

set -euo pipefail

dc() {
    docker compose --env-file .env.docker "$@"
}

URL="http://127.0.0.1:8000/docs"

# Restore services even if a test fails.
trap 'dc start api cachex >/dev/null 2>&1 || true' EXIT

check_api() {
    for i in {1..15}; do
        code=$(curl --max-time 5 -s -o /dev/null \
            -w "%{http_code}" "$URL" || true)

        if [ "$code" = "200" ]; then
            return 0
        fi

        sleep 2
    done

    echo "FAIL: API unavailable"
    exit 1
}

echo "TEST 1: API availability"
check_api
echo "PASS"

echo "TEST 2: Database migrations"
dc exec -T postgres sh -c \
    'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT version_num FROM alembic_version;"'
echo "PASS"

echo "TEST 3: Celery connectivity"
dc exec -T worker python -m celery \
    -A src.jobs.celery_app:celery_app \
    inspect ping --timeout=5 | grep pong
echo "PASS"

echo "TEST 4: Load balancing"

upstreams=$(
    for i in {1..6}; do
        curl -fsS -o /dev/null -D - "$URL" |
            grep -i '^X-TaskFlow-Upstream:' |
            tr -d '\r'
    done | sort -u
)

echo "$upstreams"

if [ "$(echo "$upstreams" | wc -l)" -lt 2 ]; then
    echo "FAIL: Expected two API instances"
    exit 1
fi

echo "PASS"

echo "TEST 5: API instance failure"
dc stop api
check_api
echo "PASS: Second instance handled requests"

dc start api
sleep 5

echo "TEST 6: CacheX failure"
dc stop cachex
check_api
echo "PASS: API remained available without CacheX"

echo "TEST 7: CacheX recovery"
dc start cachex

sleep 5

dc exec -T cachex /app/cachex-client \
    incr docker:test:counter 10000 |
    grep "(int)"

check_api
echo "PASS"

echo
echo "ALL DOCKER SMOKE TESTS PASSED"
