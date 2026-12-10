# Sourced by run_yue2_train.sh when YUE2_LAUNCH_MODE=web.
# One process per local GPU, its own process group. Rank is node_index * gpus + local gpu.

prepare_modelarts_lib() {
  # A copy onto this path turns it into a file. The next copy then says
  # "Not a directory", and the OBS SDK cannot load. Old jobs mkdir the directory
  # and do not copy a .so onto the name "lib".
  local lib=${YUE2_MODELARTS_LIB:-/home/ma-user/modelarts/lib}
  local root
  root=$(dirname "$lib")
  if [ "$lib" = "/home/ma-user/modelarts/lib" ] && [ ! -d /home/ma-user ] && [ ! -e "$lib" ]; then
    return 0
  fi
  if [ -e "$root" ] && [ ! -d "$root" ]; then
    rm -f "$root"
    echo "[yue2] removed file $root"
  fi
  if [ -e "$lib" ] && [ ! -d "$lib" ]; then
    rm -f "$lib"
    echo "[yue2] removed file $lib"
  fi
  mkdir -p "$lib"
  echo "[yue2] modelarts lib = $lib"
}

web_launch() {
  prepare_modelarts_lib
  local node nodes hosts master gpus world g rank first last py logs log fail pid tail_pid
  node=${VC_TASK_INDEX:-0}
  nodes=${VC_WORKER_NUM:-${MA_NUM_HOSTS:-}}
  if [ -z "$nodes" ]; then
    echo "[yue2] FATAL: web launch needs VC_WORKER_NUM (how many nodes). Refusing to run world=1." >&2
    env | grep -E '^(VC_|MA_)' >&2 || true
    exit 1
  fi
  hosts=${VC_WORKER_HOSTS:-}
  master=${YUE2_MASTER_ADDR:-${hosts%%,*}}
  if [ -z "$master" ]; then
    if [ "$nodes" = "1" ]; then
      master=127.0.0.1
    else
      echo "[yue2] FATAL: $nodes nodes but VC_WORKER_HOSTS is empty, so there is no master address." >&2
      exit 1
    fi
  fi
  if [ -n "${YUE2_WEB_GPUS:-}" ]; then
    gpus=$YUE2_WEB_GPUS
  else
    gpus=$(nvidia-smi -L 2>/dev/null | wc -l | tr -d ' ')
  fi
  if [ -z "$gpus" ] || [ "$gpus" -lt 1 ]; then
    echo "[yue2] FATAL: this node reported no GPU." >&2
    exit 1
  fi
  world=$((nodes * gpus))
  first=$((node * gpus))
  last=$((first + gpus - 1))
  echo "[yue2] web node=$node/$nodes local_gpus=$gpus world=$world master=$master port=${YUE2_MASTER_PORT:-29531}"
  echo "[yue2] web ranks on this node: $(seq -s, "$first" "$last")"
  echo "[yue2] web does not change LD_LIBRARY_PATH, LD_PRELOAD, or conda"
  if [ "$DRY_RUN" = "1" ]; then
    return 0
  fi
  if ! command -v setsid >/dev/null 2>&1; then
    echo "[yue2] FATAL: setsid is missing; each GPU needs its own process group." >&2
    exit 1
  fi
  py=${PY:-$(command -v python || command -v python3)}
  logs="$CKPT/logs"
  mkdir -p "$logs" "$CKPT/suno_cache"
  export YUE2_WORLD="$world"
  export YUE2_MASTER_ADDR="$master"
  export YUE2_MASTER_PORT="${YUE2_MASTER_PORT:-29531}"
  export YUE2_DIST_TIMEOUT_MIN="${YUE2_DIST_TIMEOUT_MIN:-15}"
  export YUE2_SUNO_CACHE="$CKPT/suno_cache"
  cd "$ROOT"
  tail_pid=""
  if [ "$node" = "0" ]; then
    : > "$logs/rank0000.log"
    tail -n +1 -F "$logs/rank0000.log" &
    tail_pid=$!
  fi
  local -a pids=()
  for ((g=0; g<gpus; g++)); do
    rank=$((first + g))
    log=$(printf '%s/rank%04d.log' "$logs" "$rank")
    setsid env \
      CUDA_VISIBLE_DEVICES="$g" \
      YUE2_DIST_RANK="$rank" \
      YUE2_TRAIN_GPU="$g" \
      "$py" public/h200_llm_train.py \
      >"$log" 2>&1 &
    pids+=($!)
  done
  fail=0
  for pid in "${pids[@]}"; do
    if ! wait "$pid"; then
      fail=1
    fi
  done
  if [ -n "$tail_pid" ]; then
    sleep 1
    kill "$tail_pid" 2>/dev/null || true
    wait "$tail_pid" 2>/dev/null || true
  fi
  exit "$fail"
}
