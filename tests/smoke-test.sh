#!/usr/bin/env bash
# End-to-end test of the running stack. Starts from an empty database:
#   docker compose down -v && docker compose up -d --build --wait && ./tests/smoke-test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

VOTE=http://localhost:8082
RESULT=http://localhost:8081
COOKIES=$(mktemp -d)
trap 'rm -rf "$COOKIES"' EXIT

# vote <person> <choice>: prints the HTTP status. Each person has their own cookies.
vote() {
    curl -s -o /dev/null -w '%{http_code}' -b "$COOKIES/$1" -c "$COOKIES/$1" --data-urlencode "vote=$2" "$VOTE/"
}

page_of() { curl -fsS -b "$COOKIES/$1" "$VOTE/"; }

results() { curl -s "$RESULT/api/results" || true; }

expect() { # expect <what> <wanted> <actual>
    if [ "$2" != "$3" ]; then
        echo "FAIL: $1: expected '$2', got '$3'"
        exit 1
    fi
    echo "ok: $1"
}

expect_results() { # waits, because the worker saves votes in the background
    local now
    for _ in $(seq 1 40); do
        now=$(results)
        [ "$now" = "$2" ] && break
        sleep 1
    done
    expect "$1" "$2" "$now"
}

expect_results "starts empty" '{"a":0,"b":0}'

expect "Aya votes cats" 303 "$(vote aya a)"
expect "Ben votes dogs" 303 "$(vote ben b)"
expect "Cleo votes cats" 303 "$(vote cleo a)"
expect_results "three votes are counted" '{"a":2,"b":1}'

page_of aya | grep -q 'You voted for <strong>Cats' || { echo "FAIL: Aya should be told Cats"; exit 1; }
echo "ok: a returning voter sees their own choice"

expect "Aya changes to dogs" 303 "$(vote aya b)"
expect_results "a changed vote replaces the old one" '{"a":1,"b":2}'

expect "an unknown option is refused" 400 "$(vote dan fish)"
expect "an empty vote is refused" 400 "$(vote dan '')"
docker compose exec -T redis redis-cli rpush votes 'not json' '{"voter_id": 5}' >/dev/null
expect "Dan votes cats after nonsense in the queue" 303 "$(vote dan a)"
expect_results "nonsense does not stop the worker" '{"a":2,"b":2}'

docker compose stop db
expect "voting works while the database is down" 303 "$(vote eve a)"
expect "results say unavailable, not 0-0" 503 "$(curl -s -o /dev/null -w '%{http_code}' "$RESULT/api/results")"
docker compose start db
expect_results "the vote is counted when the database is back" '{"a":3,"b":2}'

docker compose kill worker redis
expect "voting fails honestly without the queue" 503 "$(vote fay a)"
docker compose start redis
sleep 2
expect "Fay votes while the worker is down" 303 "$(vote fay a)"
sleep 2 # Redis writes to disk once a second
docker compose kill redis
docker compose up -d --wait
expect_results "queued votes survive a crash" '{"a":4,"b":2}'

echo "All checks passed"
