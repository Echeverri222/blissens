#!/usr/bin/env bash
# Arranca Toxiproxy (perfil `latencia` de docker-compose) y deja un proxy 127.0.0.1:5434 -> db:5432 con retraso en
# ambos sentidos. Uso: LATENCIA_MS=35 ./scripts/latencia.sh   (35 ms por sentido ≈ 70 ms de ida y vuelta, como Render -> Supabase)
# Es idempotente: si el proxy ya existe, lo recrea con la latencia pedida. Solo local; no toca la base ni sus datos.
set -euo pipefail
cd "$(dirname "$0")/.."
LATENCIA_MS="${LATENCIA_MS:-35}"
API="http://127.0.0.1:8474"

docker compose up -d --wait db
docker compose --profile latencia up -d toxiproxy

for _ in $(seq 1 50); do
  curl -fs "$API/version" >/dev/null 2>&1 && break
  sleep 0.2
done
curl -fs "$API/version" >/dev/null || { echo "Toxiproxy no responde en $API" >&2; exit 1; }

curl -fs -X DELETE "$API/proxies/db" >/dev/null 2>&1 || true
curl -fs -X POST "$API/proxies" -d '{"name":"db","listen":"0.0.0.0:5434","upstream":"db:5432","enabled":true}' >/dev/null
for sentido in upstream downstream; do
  curl -fs -X POST "$API/proxies/db/toxics" \
    -d "{\"name\":\"latencia_$sentido\",\"type\":\"latency\",\"stream\":\"$sentido\",\"toxicity\":1.0,\"attributes\":{\"latency\":$LATENCIA_MS,\"jitter\":0}}" >/dev/null
done
echo "Proxy de la base listo: 127.0.0.1:5434 (+${LATENCIA_MS} ms por sentido, ≈ $((LATENCIA_MS * 2)) ms de ida y vuelta)"
