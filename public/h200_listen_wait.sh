#!/bin/bash
# Run one shard of the listening set on the first free H200 card among GPUs 4-7.
# Usage: h200_listen_wait.sh SHARD   (for example 0/4). Polls `gpus` every 30 s; a card counts as free
# when its line says "可直接用". One waiter claims a card at a time through a lock directory.
set -u
SHARD="$1"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOGS=/public/sunchoi/yue2_listen/sets/logs
LOCKS=/tmp/yue2_listen_gpu_locks
mkdir -p "$LOGS" "$LOCKS"
while true; do
  for gpu in 4 5 6 7; do
    if gpus | awk -v g="$gpu" '$1==g' | grep -q "可直接用"; then
      if mkdir "$LOCKS/$gpu" 2>/dev/null; then
        echo "$(date +%T) shard $SHARD on GPU $gpu" >> "$LOGS/waiter.log"
        PYTHONPATH="$ROOT/src" YUE2_SET_GPU=$gpu YUE2_SET_SHARD="$SHARD" GPU_PRIO=spot PATH=/public/sunchoi/bin:$PATH \
          /public/sunchoi/venv/bin/python "$ROOT/public/h200_listen_sets.py" run >> "$LOGS/shard_${SHARD%/*}.log" 2>&1
        code=$?
        rmdir "$LOCKS/$gpu"
        echo "$(date +%T) shard $SHARD exit=$code" >> "$LOGS/waiter.log"
        # exit 0 with "shard finished" is done; anything else (guard refusal, preemption) tries again
        if tail -n1 "$LOGS/shard_${SHARD%/*}.log" | grep -q "shard finished"; then exit 0; fi
      fi
    fi
  done
  sleep 30
done
