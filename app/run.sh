#!/command/with-contenv bashio

export DB_PATH="${DB_PATH:-/data/health_easy.sqlite3}"
export LENGTH_UNIT="$(bashio::config 'length_unit')"
export WEIGHT_UNIT="$(bashio::config 'weight_unit')"

if [[ -n "${SUPERVISOR_TOKEN:-}" ]]; then
  export HA_INGRESS_ONLY="true"
fi

exec python3 /app/main.py
