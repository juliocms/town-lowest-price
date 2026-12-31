#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${ROOT_DIR}/docker/docker-compose.yml"
LOCK_FILE="${ROOT_DIR}/storage/run_etl.lock"
LOG_DIR="${ROOT_DIR}/storage/logs"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
LOG_FILE="${LOG_DIR}/etl_${TS}.log"

MODE="${1:-all}"
EXTRA_ARGS=()

for arg in "$@"; do
  case "$arg" in
    --force|--dry-run) EXTRA_ARGS+=("$arg") ;;
  esac
done

mkdir -p "$(dirname "$LOCK_FILE")" "$LOG_DIR"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "Outra execucao do ETL ja esta em andamento (lock: $LOCK_FILE)" >&2
  exit 2
fi

run_one() {
  local mercado_id="$1"
  local rc=0
  docker compose -f "$COMPOSE_FILE" run --rm collector --mercado-id "$mercado_id" "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}" || rc=$?
  echo "RESUMO mercado=${mercado_id} exit_code=${rc}" | tee -a "$LOG_FILE"
  return "$rc"
}

FAILURES=0
if [[ "$MODE" == "--mercado-id" && -n "${2:-}" ]]; then
  run_one "$2" || FAILURES=$((FAILURES + 1))
else
  for cfg in "${ROOT_DIR}"/config/supermercados/*.yaml; do
    [[ -e "$cfg" ]] || continue
    mercado_id="$(basename "$cfg" .yaml)"
    run_one "$mercado_id" || FAILURES=$((FAILURES + 1))
  done
fi

if (( FAILURES > 0 )); then
  echo "ALERTA: ${FAILURES} mercado(s) falharam. Log: ${LOG_FILE}" >&2
  exit 1
fi

echo "OK: ETL concluido sem falhas. Log: ${LOG_FILE}"