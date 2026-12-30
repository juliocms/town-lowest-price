#!/usr/bin/env bash
set -euo pipefail

COMPOSE_FILE="docker/docker-compose.yml"
MODE="${1:-dry-run}"

docker compose -f "$COMPOSE_FILE" build collector

if [[ "$MODE" == "--live" ]]; then
  docker compose -f "$COMPOSE_FILE" run --rm collector --all
else
  docker compose -f "$COMPOSE_FILE" run --rm collector --all --dry-run
fi

for manifest in storage/raw/*/manifest.json; do
  [[ -e "$manifest" ]] || continue
  docker compose -f "$COMPOSE_FILE" run --rm --entrypoint python collector -m services.collector.validate_manifest "/app/${manifest}"
done

if [[ "$MODE" == "--live" ]]; then
  docker compose -f "$COMPOSE_FILE" run --rm --entrypoint python collector -m services.collector.query_lowest_prices --limit 50
fi