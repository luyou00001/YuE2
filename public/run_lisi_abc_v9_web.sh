#!/bin/bash
# 雲道多機多卡提取 ABC 和 v9。64 卡是 8 台、每台 8 卡，由平台的節點數決定。
# 命令只留下面這一行。不要在前面加 cp、conda 或 /ttsingsh。
#
#   bash public/run_lisi_abc_v9_web.sh
#
# 表單填 OBS 路徑，平台掛到本機之後這個腳本才讀：
#   weights_root      /ttsingsh/sun_data_processing/yue2_files/
#                     裡面要有 MERT-v2-FullSong、SheetSage2、
#                     yue2-mothersuperior-realaudio-tokenizer-v4/tokenizer_head_joint_v9.safetensors
#   train_data        可留空。留空時腳本用 mox 複製三份 parquet。
#                     若這個目錄裡已經有那三個檔名，就直接讀，不再複製。
#   train_output_dir  新的輸出目錄，例如
#                     /ttsingsh/sun_data_processing/yue2_lisi_240w_abc_v9/
# songbench_files 不用填。
#
# 順序是 94 萬、suno_134w、suno_10w。已有的 .abc 和 .sem.npy 會跳過。
set -u

here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=public/run_yue2_train_web_launch.sh
source "$here/run_yue2_train_web_launch.sh"
prepare_modelarts_lib

for arg in "$@"; do
  case "$arg" in
    *ttsingsh*)
      echo "[lisi] FATAL: 命令裡寫了 /ttsingsh。OBS 路徑填在表單，不要寫進命令。" >&2
      exit 1
      ;;
    --dry-run) DRY_RUN=1 ;;
    --weights_root=*) WEIGHTS="${arg#*=}" ;;
    --train_data=*) TRAIN_DATA="${arg#*=}" ;;
    --train_output_dir=*) OUT_ROOT="${arg#*=}" ;;
    --*) echo "[lisi] FATAL: unknown parameter: $arg" >&2; exit 1 ;;
  esac
done

first_dir() {
  local found
  found=$(ls -d $1 2>/dev/null | head -1 || true)
  printf '%s' "$found"
}

IN_ROOT=${IN_ROOT:-/home/ma-user/modelarts/inputs}
WEIGHTS=${WEIGHTS:-}
TRAIN_DATA=${TRAIN_DATA:-}
OUT_ROOT=${OUT_ROOT:-}
if [ -d "$IN_ROOT" ]; then
  [ -n "$WEIGHTS" ] || WEIGHTS=$(first_dir "$IN_ROOT"/weights_root*)
  [ -n "$TRAIN_DATA" ] || TRAIN_DATA=$(first_dir "$IN_ROOT"/train_data*)
fi
if [ -z "$OUT_ROOT" ] && [ -d /home/ma-user/modelarts/outputs ]; then
  OUT_ROOT=$(first_dir /home/ma-user/modelarts/outputs/train_output_dir*)
fi

if [ -z "$WEIGHTS" ] || [ -z "$OUT_ROOT" ]; then
  echo "[lisi] FATAL: need weights_root and train_output_dir" >&2
  exit 1
fi

MERT="$WEIGHTS/MERT-v2-FullSong"
SHEET="$WEIGHTS/SheetSage2"
HEAD="$WEIGHTS/yue2-mothersuperior-realaudio-tokenizer-v4/tokenizer_head_joint_v9.safetensors"
if [ ! -d "$MERT" ] || [ ! -d "$SHEET" ] || [ ! -f "$HEAD" ]; then
  echo "[lisi] FATAL: weights_root 缺少 MERT-v2-FullSong、SheetSage2 或 v9 head" >&2
  echo "[lisi]   looked in $WEIGHTS" >&2
  exit 1
fi

if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
else
  ROOT=""
fi
JOB_DIR=$(first_dir /home/ma-user/modelarts/user-job-dir/*/)
if [ -n "$JOB_DIR" ] && [ -f "$JOB_DIR/public/lisi_abc_v9.py" ]; then
  ROOT=${JOB_DIR%/}
fi
if [ ! -f "$ROOT/public/lisi_abc_v9.py" ]; then
  echo "[lisi] FATAL: cannot find public/lisi_abc_v9.py" >&2
  exit 1
fi

node=${VC_TASK_INDEX:-0}
nodes=${VC_WORKER_NUM:-${MA_NUM_HOSTS:-}}
if [ -z "$nodes" ]; then
  echo "[lisi] FATAL: web launch needs VC_WORKER_NUM. Refusing to run world=1." >&2
  exit 1
fi
hosts=${VC_WORKER_HOSTS:-}
master=${YUE2_MASTER_ADDR:-${hosts%%,*}}
master=${master%%:*}
if [ -z "$master" ]; then
  if [ "$nodes" = "1" ]; then
    master=127.0.0.1
  else
    echo "[lisi] FATAL: $nodes nodes but VC_WORKER_HOSTS is empty." >&2
    exit 1
  fi
fi
if [ -n "${YUE2_WEB_GPUS:-}" ]; then
  gpus=$YUE2_WEB_GPUS
else
  gpus=$(nvidia-smi -L 2>/dev/null | wc -l | tr -d ' ')
fi
if [ -z "$gpus" ] || [ "$gpus" -lt 1 ]; then
  echo "[lisi] FATAL: this node reported no GPU." >&2
  exit 1
fi
world=$((nodes * gpus))
first=$((node * gpus))
last=$((first + gpus - 1))
port=${MASTER_PORT:-${YUE2_MASTER_PORT:-29521}}
roma_library_path

echo "[lisi] weights_root = $WEIGHTS"
echo "[lisi] train_data   = ${TRAIN_DATA:-<mox copy of the three parquets>}"
echo "[lisi] output       = $OUT_ROOT"
echo "[lisi] order        = canonical_94w suno_134w suno_10w"
echo "[lisi] web node=$node/$nodes local_gpus=$gpus world=$world master=$master port=$port"
echo "[lisi] web ranks on this node: $(seq -s, "$first" "$last")"
echo "[lisi] web ld_library_path = $LD_LIBRARY_PATH"
echo "[lisi] web torchrun --nnodes=$nodes --node_rank=$node --master_addr=$master --master_port=$port --nproc_per_node=$gpus --no_python bash $ROOT/public/run_lisi_abc_v9_rank.sh"

export ROOT
export USER=${USER:-ma-user}
export PY=${PY:-$(command -v python || command -v python3)}
export YUE2_WEIGHTS="$WEIGHTS"
export YUE2_TRAIN_DATA="$TRAIN_DATA"
export YUE2_OUTPUT="$OUT_ROOT"
export YUE2_MASTER_ADDR="$master"
export YUE2_MASTER_PORT="$port"
mkdir -p "$OUT_ROOT"

if [ "${DRY_RUN:-0}" = "1" ]; then
  echo "[lisi] dry-run: not starting torchrun"
  exit 0
fi
if ! command -v torchrun >/dev/null 2>&1; then
  echo "[lisi] FATAL: torchrun is not on PATH." >&2
  exit 1
fi
cd "$ROOT"
torchrun \
  --nnodes "$nodes" \
  --node_rank "$node" \
  --master_addr "$master" \
  --master_port "$port" \
  --nproc_per_node "$gpus" \
  --no_python \
  bash "$ROOT/public/run_lisi_abc_v9_rank.sh"
exit $?
