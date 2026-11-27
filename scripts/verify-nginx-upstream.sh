#!/usr/bin/env bash
# =============================================================================
# verify-nginx-upstream.sh
#
# What it proves
#   frontend/nginx.conf re-resolves the `backend` upstream on every request
#   (`resolver 127.0.0.11 valid=10s` + a variable upstream,
#   `set $backend_upstream "backend:8000"`), instead of keeping the address it
#   saw when nginx started. The old, literal `proxy_pass http://backend:8000`
#   pinned that startup IP for the life of the container, so every backend
#   recreation turned /api and /ws into 502s until the frontend restarted.
#
# How
#   The backend container is torn down and RECREATED (that is the point of the
#   test; it is left running at the end). Its previous IP is handed straight to
#   a throwaway decoy container on the compose network, so the new backend
#   cannot land on the old address. Then the script prints one PASS line per
#   assertion: baseline healthy, decoy holding the old IP, and
#     1. the backend really moved to a different IP;
#     2. the frontend container was never restarted (.State.StartedAt identical),
#        so nothing but a fresh lookup inside nginx can explain what follows;
#     3. http://localhost:8080/api/health/ is back to 200 within 20s of the
#        backend answering directly, i.e. after at most a couple of valid=10s
#        cache windows. A pinned IP would still be 502 at that point.
#
# Run it from the repo root: bash scripts/verify-nginx-upstream.sh
# Needs a running stack (`docker compose up -d`) and the postgres image already
# present locally; it never pulls anything.
# =============================================================================
set -euo pipefail

DECOY_NAME="nginx-upstream-decoy"
DECOY_IMAGE="postgres:16-alpine"   # already local, used only as a sleeping body
DECOY_TTL_SECONDS=600
BACKEND_UP_SECONDS=90             # daphne boot + first /api/health/ answer
FRONTEND_OK_SECONDS=20            # > valid=10s: a stale cached IP must be gone
touched_stack=0                   # set the moment the teardown starts

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." || exit 1

compose() { docker compose "$@"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
pass() { printf 'PASS: %s\n' "$*"; }

container_ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1" 2>/dev/null || true; }
network_of() { docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}' "$1" 2>/dev/null || true; }
http_code() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$1" 2>/dev/null || echo 000; }

# The proxied route has to be read on every poll, so these are functions rather
# than an inline command substitution: a substitution would freeze the first
# value and then poll the same answer forever.
backend_up() { [ "$(http_code "$BACKEND_URL")" = "200" ]; }
backend_addressed() {
    new_backend_id=$(compose ps -q backend 2>/dev/null | head -n1 || true)
    new_ip=$(container_ip "${new_backend_id:-}")
    [ -n "$new_ip" ]
}

# wait_until <deadline_seconds> <poll_seconds> <description> <command...>
wait_until() {
    local deadline=$1 poll=$2 desc=$3
    shift 3
    local start now
    start=$(date +%s)
    while ! "$@"; do
        now=$(date +%s)
        if (( now - start >= deadline )); then
            printf 'timed out after %ss waiting for %s\n' "$deadline" "$desc" >&2
            return 1
        fi
        sleep "$poll"
    done
}

cleanup() {
    local rc=$?
    [ "$touched_stack" = "1" ] || exit "$rc"
    if [ -n "$(docker ps -aq --filter "name=^${DECOY_NAME}$" 2>/dev/null)" ]; then
        docker rm -f "$DECOY_NAME" >/dev/null 2>&1 && echo "CLEANUP: removed ${DECOY_NAME}"
    fi
    # The backend is expected to stay up; restore it if the run stopped short.
    local backend_id running
    backend_id=$(compose ps -q backend 2>/dev/null | head -n1 || true)
    running=$([ -n "$backend_id" ] && docker inspect -f '{{.State.Running}}' "$backend_id" 2>/dev/null || echo false)
    if [ "$running" != "true" ]; then
        echo "CLEANUP: backend not running, bringing it back up"
        compose up -d backend >/dev/null 2>&1 || echo "CLEANUP: run 'docker compose up -d backend' by hand" >&2
    fi
    exit "$rc"
}
trap cleanup EXIT

# --- preflight ---------------------------------------------------------------
for tool in docker curl; do
    command -v "$tool" >/dev/null 2>&1 || fail "$tool is required but not on PATH"
done

backend_id=$(compose ps -q backend 2>/dev/null | head -n1 || true)
frontend_id=$(compose ps -q frontend 2>/dev/null | head -n1 || true)
[ -n "$backend_id" ] || fail "no backend container in this compose project; run 'docker compose up -d' first"
[ -n "$frontend_id" ] || fail "no frontend container in this compose project; run 'docker compose up -d' first"
docker image inspect "$DECOY_IMAGE" >/dev/null 2>&1 || fail "image ${DECOY_IMAGE} is not available locally (this script does not pull)"

network=$(network_of "$backend_id")
[ -n "$network" ] || fail "could not read the compose network of ${backend_id}"

# Host ports come from the running stack, so FRONTEND_PORT in .env is honoured.
frontend_port=$(compose port frontend 80 2>/dev/null | head -n1 | sed 's/.*://')
backend_port=$(compose port backend 8000 2>/dev/null | head -n1 | sed 's/.*://')
FRONTEND_URL="http://localhost:${frontend_port:-8080}/api/health/"
BACKEND_URL="http://localhost:${backend_port:-8000}/api/health/"

# --- 1. baseline: the stack is healthy and nginx has the old IP cached -------
[ "$(http_code "$FRONTEND_URL")" = "200" ] || fail "baseline: ${FRONTEND_URL} is not 200 before the test; fix the stack first"
[ "$(http_code "$BACKEND_URL")" = "200" ] || fail "baseline: ${BACKEND_URL} is not 200 before the test"

old_ip=$(container_ip "$backend_id")
[ -n "$old_ip" ] || fail "the backend has no address on ${network}"
frontend_started_before=$(docker inspect -f '{{.State.StartedAt}}' "$frontend_id")
pass "baseline: ${FRONTEND_URL} and ${BACKEND_URL} both 200; backend on ${old_ip} in ${network}, frontend .State.StartedAt=${frontend_started_before}"

# --- 2. free the backend address, then hand it to a decoy --------------------
touched_stack=1
compose stop backend >/dev/null 2>&1 || fail "could not stop the backend service"
compose rm -f backend >/dev/null 2>&1 || fail "could not remove the backend container"

docker run -d --name "$DECOY_NAME" --network "$network" --ip "$old_ip" \
    --entrypoint sleep "$DECOY_IMAGE" "$DECOY_TTL_SECONDS" >/dev/null 2>&1 \
    || fail "could not start ${DECOY_NAME} on ${old_ip} in ${network}"

decoy_ip=$(container_ip "$DECOY_NAME")
[ "$decoy_ip" = "$old_ip" ] || fail "the decoy took ${decoy_ip} instead of ${old_ip}: the old address is not occupied, so a recreated backend could reuse it and the test would prove nothing"
pass "${DECOY_NAME} owns ${old_ip} in ${network}: the recreated backend cannot get that address back"

# --- 3. recreate the backend (the event nginx has to survive) ----------------
compose up -d backend >/dev/null 2>&1 || fail "'docker compose up -d backend' failed; check 'docker compose ps'"
wait_until 15 1 "the recreated backend to have an address" backend_addressed \
    || fail "the recreated backend never appeared on ${network}"

# --- 4. assertions -----------------------------------------------------------
[ "$new_ip" != "$old_ip" ] || fail "the backend kept ${old_ip} even though the decoy holds it; Docker did not move it, so nothing was re-resolved"
pass "backend moved to a new address: ${old_ip} -> ${new_ip} (${DECOY_NAME} still holds ${old_ip})"

frontend_started_after=$(docker inspect -f '{{.State.StartedAt}}' "$frontend_id")
[ "$frontend_started_after" = "$frontend_started_before" ] \
    || fail "the frontend restarted (${frontend_started_before} -> ${frontend_started_after}); a restart clears the pinned IP and would invalidate the whole test"
pass "frontend nginx was never restarted: .State.StartedAt stayed ${frontend_started_before}"

# One loop, so the moment the backend answers directly and the moment nginx
# starts reaching it through the proxy are measured against each other.
start=$(date +%s)
backend_up_at=0
while_down=0
while_first=""
while_last=""
trace=""
while :; do
    now=$(date +%s)
    if (( backend_up_at == 0 )) && backend_up; then
        backend_up_at=$now
    fi
    code=$(http_code "$FRONTEND_URL")
    if (( backend_up_at == 0 )); then
        while_down=$(( while_down + 1 ))
        [ -n "$while_first" ] || while_first="$code"
        while_last="$code"
    else
        trace="${trace:+$trace }$(( now - backend_up_at ))s:${code}"
    fi
    if (( backend_up_at > 0 )) && [ "$code" = "200" ]; then
        reached=$(( now - backend_up_at ))
        break
    fi
    if (( backend_up_at == 0 )); then
        (( now - start < BACKEND_UP_SECONDS )) \
            || fail "the recreated backend did not answer on ${BACKEND_URL} within ${BACKEND_UP_SECONDS}s (the proxied route answered ${while_first}..${while_last} meanwhile)"
    else
        (( now - backend_up_at <= FRONTEND_OK_SECONDS )) \
            || fail "${FRONTEND_URL} never returned 200 within ${FRONTEND_OK_SECONDS}s of the backend coming up (codes seen: ${trace}); nginx is still talking to the address it pinned at startup"
    fi
    sleep 1
done
pass "nginx re-resolved the upstream without a restart: ${FRONTEND_URL} -> 200 ${reached}s after ${BACKEND_URL} answered (codes seen: ${trace}; while the backend was down the proxy answered ${while_down} times, ${while_first} first / ${while_last} last)"

echo "RESULT: PASS - proxy_pass through a variable adopts a new backend IP within the valid=10s window, with no frontend restart"
