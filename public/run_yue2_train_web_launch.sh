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

roma_library_path() {
  # Same library list as public/old_scripts/train_0831_v2_4b_roma.sh.
  # The image torch looks here. Do not drop /usr/local/cuda/lib64 and do not preload another libcuda.
  export LD_LIBRARY_PATH=/usr/local/cuda/lib64:/usr/local/cuda/extras/CUPTI/lib64:/usr/local/nvidia/lib:/usr/local/nvidia/lib64:/usr/lib/x86_64-linux-gnu/
  export LD_LIBRARY_PATH=/usr/local/openmpi/lib:$LD_LIBRARY_PATH
  unset LD_PRELOAD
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
  master=${master%%:*}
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
  port=${MASTER_PORT:-${YUE2_MASTER_PORT:-29520}}
  roma_library_path
  echo "[yue2] web node=$node/$nodes local_gpus=$gpus world=$world master=$master port=$port"
  echo "[yue2] web ranks on this node: $(seq -s, "$first" "$last")"
  echo "[yue2] web ld_library_path = $LD_LIBRARY_PATH"
  # torchrun always runs its next argument with python, unless --no_python is set.
  # The rank script is bash, so without this flag python looks for a file named bash.
  echo "[yue2] web torchrun --nnodes=$nodes --node_rank=$node --master_addr=$master --master_port=$port --nproc_per_node=$gpus --no_python bash $ROOT/public/run_yue2_train_web_rank.sh"
  if [ "$DRY_RUN" = "1" ]; then
    return 0
  fi
  py=${PY:-$(command -v python || command -v python3)}
  mkdir -p "$CKPT/suno_cache"
  export USER=${USER:-ma-user}
  export PY="$py"
  export YUE2_WORLD="$world"
  export YUE2_MASTER_ADDR="$master"
  export YUE2_MASTER_PORT="$port"
  export YUE2_DIST_TIMEOUT_MIN="${YUE2_DIST_TIMEOUT_MIN:-15}"
  export YUE2_SUNO_CACHE="$CKPT/suno_cache"
  cd "$ROOT"
  if ! command -v torchrun >/dev/null 2>&1; then
    echo "[yue2] FATAL: torchrun is not on PATH. The ROMA job starts with torchrun, like train_0831_v2_4b_roma.sh." >&2
    exit 1
  fi
  torchrun \
    --nnodes "$nodes" \
    --node_rank "$node" \
    --master_addr "$master" \
    --master_port "$port" \
    --nproc_per_node "$gpus" \
    --no_python \
    bash "$ROOT/public/run_yue2_train_web_rank.sh"
  exit $?
}
