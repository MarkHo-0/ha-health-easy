#!/command/with-contenv bashio

export DB_PATH="${DB_PATH:-/data/health_easy.sqlite3}"

if [[ -n "${SUPERVISOR_TOKEN:-}" ]]; then
  export HA_INGRESS_ONLY="true"
fi

exec python3 /app/main.py
