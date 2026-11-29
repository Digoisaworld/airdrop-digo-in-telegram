#!/usr/bin/env bash
# Airdrop payout worker periodic tick
# Runs the worker once, with a lock to prevent concurrent runs.

set -u
cd /opt/airdrop-digo-in-telegram || exit 1

LOCK=/var/lock/digo-airdrop-worker.lock
exec 9>"$LOCK" || { echo "cannot open lockfile $LOCK"; exit 1; }
if ! flock -n 9; then
    echo "$(date -u +%FT%TZ) SKIP: another worker tick still running"
    exit 0
fi

U=$(id -u anpardaz); G=$(id -g anpardaz)

echo "$(date -u +%FT%TZ) TICK_START uid=$U gid=$G"

docker-compose --env-file .env.airdrop -p digo-airdrop -f docker-compose.airdrop.yml \
  run --rm --no-deps \
  --user "$U:$G" \
  -v /home/anpardaz/.config/digo-airdrop/hot-wallet.json:/run/secrets/digo-hot-wallet.json:ro \
  airdrop-worker \
  2>&1 | tee -a /var/log/digo-airdrop-worker.log | tail -20

echo "$(date -u +%FT%TZ) TICK_END rc=${PIPESTATUS[0]}"
