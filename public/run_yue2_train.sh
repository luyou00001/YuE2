#!/bin/bash
# YuE2 整首 LM 訓練，給本機 V100。
# 雲道多機多卡用 public/run_yue2_train_web.sh。那個檔不改 LD_LIBRARY_PATH，也不會只留 node 0。
#
# 網頁端：把本檔全文貼進「執行命令」。不要在命令裡寫 /ttsingsh。
# 表單的輸入參數填 OBS 路徑，平台會下載到本機再讓這個腳本讀：
#   weights_root      /ttsingsh/sun_data_processing/yue2_files/
#   train_data        /ttsingsh/sun_data_processing/yue2_retrain/
#   train_output_dir  輸出的 OBS 路徑（平台自己回傳）
# songbench_files 是舊的 GRPO 任務用的。這個 LM 訓練不讀它，表單裡留著也不影響。
#
# V100 本機：
#   bash public/run_yue2_train.sh \
#     --weights_root=/cache/yue2_files \
#     --train_data=/cache/yue2_retrain \
#     --train_output_dir=/cache/yue2_ckpts/llm-full-v100
#
# 訓練本體是 public/h200_llm_train.py：fp16、單卡、一次一首歌。
# 預設讀 token/*.v9.npy。5 萬首生成樹目前只有 semantic.npy，要練那批時加 --codes=sampled。
set -u

if [ "${YUE2_LAUNCH_MODE:-}" = "web" ]; then
  # shellcheck source=public/run_yue2_train_web_launch.sh
  source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_yue2_train_web_launch.sh"
  prepare_modelarts_lib
fi

first_dir() {
  local found
  found=$(ls -d $1 2>/dev/null | head -1 || true)
  printf '%s' "$found"
}

WEIGHTS=${WEIGHTS:-}
TRAIN_DATA=${TRAIN_DATA:-}
OUT_ROOT=${OUT_ROOT:-}
GPU=${GPU:-0}
CODES=${CODES:-v9}
EPOCHS=${EPOCHS:-}
RANK=${RANK:-}
ALPHA=${ALPHA:-}
LR_LORA=${LR_LORA:-}
LR_CODEC=${LR_CODEC:-}
MAX_LEN=${MAX_LEN:-}
ACCUM=${ACCUM:-}
MICRO=${MICRO:-}
HOLDOUT_N=${HOLDOUT_N:-}
EVAL_EVERY=${EVAL_EVERY:-}
SAVE_EVERY=${SAVE_EVERY:-}
WARMUP=${WARMUP:-}
TOP_LAYERS=${TOP_LAYERS:-}
LR_LAYERS=${LR_LAYERS:-}
HOLDOUT_FILE=${HOLDOUT_FILE:-}
TRAIN_LIMIT=${TRAIN_LIMIT:-}
MEM_CAP=${MEM_CAP:-}
SMOKE=${SMOKE:-}
EVAL_ONLY=${EVAL_ONLY:-}
OVERWRITE=${OVERWRITE:-}
DRY_RUN=0
SONGBENCH=${SONGBENCH:-}
SUNO_JSONL=${SUNO_JSONL:-}
SUNO=${SUNO:-}
MODEL_DIR=${MODEL_DIR:-}

for arg in "$@"; do
  case "$arg" in
    --weights_root=*)     WEIGHTS="${arg#*=}" ;;
    --model=*)            MODEL_DIR="${arg#*=}" ;;
    --train_data=*)       TRAIN_DATA="${arg#*=}" ;;
    --suno_jsonl=*)       SUNO_JSONL="${arg#*=}" ;;
    --suno)               SUNO=1 ;;
    --train_output_dir=*) OUT_ROOT="${arg#*=}" ;;
    --songbench_files=*)  SONGBENCH="${arg#*=}" ;;
    --gpu=*)              GPU="${arg#*=}" ;;
    --codes=*)            CODES="${arg#*=}" ;;
    --epochs=*)           EPOCHS="${arg#*=}" ;;
    --rank=*)             RANK="${arg#*=}" ;;
    --alpha=*)            ALPHA="${arg#*=}" ;;
    --lr_lora=*)          LR_LORA="${arg#*=}" ;;
    --lr_codec=*)         LR_CODEC="${arg#*=}" ;;
    --max_len=*)          MAX_LEN="${arg#*=}" ;;
    --accum=*)            ACCUM="${arg#*=}" ;;
    --micro=*)            MICRO="${arg#*=}" ;;
    --holdout=*)          HOLDOUT_N="${arg#*=}" ;;
    --eval_every=*)       EVAL_EVERY="${arg#*=}" ;;
    --save_every=*)       SAVE_EVERY="${arg#*=}" ;;
    --warmup=*)           WARMUP="${arg#*=}" ;;
    --top-layers=*)       TOP_LAYERS="${arg#*=}" ;;
    --lr-layers=*)        LR_LAYERS="${arg#*=}" ;;
    --holdout_file=*)     HOLDOUT_FILE="${arg#*=}" ;;
    --train_limit=*)      TRAIN_LIMIT="${arg#*=}" ;;
    --mem_cap_gib=*)      MEM_CAP="${arg#*=}" ;;
    --smoke)              SMOKE=1 ;;
    --eval_only)          EVAL_ONLY=1 ;;
    --overwrite)          OVERWRITE=1 ;;
    --dry-run)            DRY_RUN=1 ;;
    --python=*)           PY="${arg#*=}" ;;
    --*) echo "[yue2] FATAL: unknown parameter: $arg" >&2; exit 1 ;;
  esac
done

refuse_obs_path() {
  case "$1" in
    *ttsingsh*)
      echo "[yue2] FATAL: $2 寫了 /ttsingsh。那是網頁表單上的 OBS 路徑，V100 上打不開。" >&2
      echo "[yue2]   本機請改傳 /cache/... ；網頁端把 /ttsingsh 填在表單裡，不要寫進命令。" >&2
      exit 1
      ;;
  esac
}
refuse_obs_path "$WEIGHTS" weights_root
refuse_obs_path "$TRAIN_DATA" train_data
refuse_obs_path "$OUT_ROOT" train_output_dir
refuse_obs_path "$SONGBENCH" songbench_files
refuse_obs_path "$SUNO_JSONL" suno_jsonl
refuse_obs_path "$MODEL_DIR" model

IN_ROOT=${IN_ROOT:-/home/ma-user/modelarts/inputs}
if [ -d "$IN_ROOT" ]; then
  [ -n "$WEIGHTS" ] || WEIGHTS=$(first_dir "$IN_ROOT"/weights_root*)
  [ -n "$TRAIN_DATA" ] || TRAIN_DATA=$(first_dir "$IN_ROOT"/train_data*)
  [ -n "$SONGBENCH" ] || SONGBENCH=$(first_dir "$IN_ROOT"/songbench_files*)
fi
if [ -z "$OUT_ROOT" ] && [ -d /home/ma-user/modelarts/outputs ]; then
  OUT_ROOT=$(first_dir /home/ma-user/modelarts/outputs/train_output_dir*)
fi
if [ -z "$WEIGHTS" ] && [ -d /cache/yue2_files ]; then
  WEIGHTS=/cache/yue2_files
fi
if [ -z "$TRAIN_DATA" ] && [ -d /cache/yue2_retrain ]; then
  TRAIN_DATA=/cache/yue2_retrain
fi
if [ -z "$OUT_ROOT" ] && [ -d /cache ]; then
  OUT_ROOT=/cache/yue2_ckpts/llm-full-v100
fi

if [ -z "$OUT_ROOT" ] || { [ -z "$WEIGHTS" ] && [ -z "$MODEL_DIR" ]; } || { [ -z "$TRAIN_DATA" ] && [ -z "$SUNO_JSONL" ]; }; then
  echo "[yue2] FATAL: need a model, train_output_dir, and train_data or --suno_jsonl" >&2
  echo "[yue2]   V100 tree: --weights_root=/cache/yue2_files --train_data=/cache/yue2_retrain --train_output_dir=/cache/yue2_ckpts/llm-full-v100" >&2
  echo "[yue2]   Suno 12w:  --model=/cache/yue2_ckpts/llm-v9code-l2-merged --suno_jsonl=/cache/suno_12w/suno_12w.jsonl --train_output_dir=/cache/yue2_ckpts/llm-suno12w" >&2
  exit 1
fi

if [ -n "$MODEL_DIR" ]; then
  MODEL="$MODEL_DIR"
elif [ -n "$WEIGHTS" ] && [ -f "$WEIGHTS/llm-v9code-l2-merged/config.json" ]; then
  MODEL="$WEIGHTS/llm-v9code-l2-merged"
elif [ -n "$WEIGHTS" ] && [ -f "$WEIGHTS/config.json" ]; then
  MODEL="$WEIGHTS"
else
  MODEL="$WEIGHTS/YuE2-3B"
fi
if [ "$SUNO" = "1" ] && [ -z "$SUNO_JSONL" ]; then
  if [ -n "${TRAIN_DATA:-}" ] && [ -f "$TRAIN_DATA/suno_12w.jsonl" ]; then
    SUNO_JSONL="$TRAIN_DATA/suno_12w.jsonl"
  elif [ -n "${TRAIN_DATA:-}" ] && [ -f "$TRAIN_DATA/suno_12w/suno_12w.jsonl" ]; then
    SUNO_JSONL="$TRAIN_DATA/suno_12w/suno_12w.jsonl"
  elif [ -f /cache/suno_12w/suno_12w.jsonl ]; then
    SUNO_JSONL=/cache/suno_12w/suno_12w.jsonl
  else
    echo "[yue2] FATAL: --suno 但找不到 suno_12w.jsonl。請把 jsonl 放在 train_data 裡。" >&2
    exit 1
  fi
fi
CKPT="$OUT_ROOT/llm-full-v100"
TB="$OUT_ROOT/tb"
PROGRESS="$OUT_ROOT/progress.json"

# The repo is either this file's parent (public/run_yue2_train.sh) or the
# directory ROMA copied into user-job-dir.
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
else
  ROOT=""
fi
JOB_DIR=$(first_dir /home/ma-user/modelarts/user-job-dir/*/)
if [ -n "$JOB_DIR" ] && [ -f "$JOB_DIR/public/h200_llm_train.py" ]; then
  ROOT=${JOB_DIR%/}
elif [ ! -f "$ROOT/public/h200_llm_train.py" ]; then
  echo "[yue2] FATAL: cannot find public/h200_llm_train.py" >&2
  exit 1
fi

NODE=${VC_TASK_INDEX:-0}
if [ "${YUE2_LAUNCH_MODE:-local}" != "web" ] && [ "$NODE" != "0" ]; then
  echo "[yue2] node $NODE exits; this trainer is one process on node 0" >&2
  exit 0
fi

echo "=============================================================="
echo "[yue2] weights_root = $WEIGHTS"
echo "[yue2] model        = $MODEL"
echo "[yue2] train_data   = ${TRAIN_DATA:-<unused>}"
if [ -n "$SUNO_JSONL" ]; then
  echo "[yue2] suno_jsonl   = $SUNO_JSONL"
  if [ -z "${YUE2_DATA_SOURCE:-}" ]; then
    if [ "${YUE2_LAUNCH_MODE:-local}" = "web" ]; then
      YUE2_DATA_SOURCE=local
    else
      YUE2_DATA_SOURCE=mox
    fi
  fi
  case "$YUE2_DATA_SOURCE" in
    local)
      echo "[yue2] suno_read    = local $(dirname "$SUNO_JSONL") ; no mox and no cache copy"
      ;;
    mox|s3|obs)
      echo "[yue2] suno_obs     = abc + sem.npy per song, missing ABC is skipped"
      ;;
    *)
      echo "[yue2] FATAL: YUE2_DATA_SOURCE must be local or mox, not $YUE2_DATA_SOURCE" >&2
      exit 1
      ;;
  esac
fi
echo "[yue2] output       = $CKPT"
echo "[yue2] codes        = $CODES"
if [ "${YUE2_LAUNCH_MODE:-local}" = "web" ]; then
  echo "[yue2] gpu          = one process per local GPU"
else
  echo "[yue2] gpu          = $GPU"
fi
echo "[yue2] accum        = ${ACCUM:-<trainer default>}"
echo "[yue2] micro        = ${MICRO:-<trainer default>}"
echo "[yue2] holdout      = ${HOLDOUT_N:-<trainer default>}"
echo "[yue2] eval_every   = ${EVAL_EVERY:-<trainer default>}"
echo "[yue2] save_every   = ${SAVE_EVERY:-<trainer default>}"
echo "[yue2] warmup       = ${WARMUP:-<trainer default>}"
if [ -n "$TOP_LAYERS" ]; then
  echo "[yue2] top_layers   = last $TOP_LAYERS  lr_layers=${LR_LAYERS:-2e-5}"
fi
if [ -n "$SONGBENCH" ]; then
  echo "[yue2] songbench    = $SONGBENCH (not used by this LM run)"
fi
echo "=============================================================="

if [ "$DRY_RUN" = "1" ]; then
  if [ ! -f "$MODEL/config.json" ]; then
    echo "[yue2] dry-run: model config not found at $MODEL/config.json"
  fi
  echo "[yue2] dry-run: cd $ROOT && python public/h200_llm_train.py"
  if [ "${YUE2_LAUNCH_MODE:-local}" = "web" ]; then
    # shellcheck source=public/run_yue2_train_web_launch.sh
    source "$ROOT/public/run_yue2_train_web_launch.sh"
    web_launch
  fi
  exit 0
fi

if [ ! -f "$MODEL/config.json" ]; then
  echo "[yue2] FATAL: missing $MODEL/config.json" >&2
  exit 1
fi
mkdir -p "$CKPT" "$TB"

export USER=${USER:-ma-user}
if [ "${YUE2_LAUNCH_MODE:-local}" != "web" ]; then
# /usr/local/cuda/compat 會把驅動報成 11.4，torch 2.3 就拒絕啟動。改用系統上的 libcuda。只在本機做。
CLEAN_LIB=""
IFS=':' read -r -a _libparts <<< "${LD_LIBRARY_PATH:-}"
for _part in "${_libparts[@]}"; do
  case "$_part" in
    ""|*compat*|/usr/local/cuda/lib64) ;;
    *) CLEAN_LIB="${CLEAN_LIB:+$CLEAN_LIB:}$_part" ;;
  esac
done
unset _libparts _part
for _cuda in /usr/lib/x86_64-linux-gnu/libcuda.so.1 /usr/lib64/libcuda.so.1; do
  if [ -f "$_cuda" ]; then
    export LD_PRELOAD="$_cuda${LD_PRELOAD:+:$LD_PRELOAD}"
    CLEAN_LIB="$(dirname "$_cuda")${CLEAN_LIB:+:$CLEAN_LIB}"
    break
  fi
done
unset _cuda
export LD_LIBRARY_PATH="$CLEAN_LIB"
unset CLEAN_LIB
fi
export PYTORCH_CUDA_ALLOC_CONF=${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export PYTHONUNBUFFERED=1
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

export YUE2_MODEL="$MODEL"
export YUE2_TREE="${TRAIN_DATA:-/cache/yue2_retrain}"
if [ -n "$SUNO_JSONL" ]; then
  export YUE2_SUNO_JSONL="$SUNO_JSONL"
  if [ "${YUE2_DATA_SOURCE}" = "local" ]; then
    export YUE2_SUNO_LOCAL="$(cd "$(dirname "$SUNO_JSONL")" && pwd)"
    unset YUE2_SUNO_CACHE
  else
    unset YUE2_SUNO_LOCAL
  fi
  export YUE2_DATA_SOURCE
fi
export YUE2_CKPT="$CKPT"
export YUE2_TB="$TB"
export YUE2_PROGRESS="$PROGRESS"
export YUE2_TRAIN_GPU="$GPU"
export YUE2_CODES="$CODES"
[ -n "$EPOCHS" ] && export YUE2_EPOCHS="$EPOCHS"
[ -n "$RANK" ] && export YUE2_RANK="$RANK"
[ -n "$ALPHA" ] && export YUE2_ALPHA="$ALPHA"
[ -n "$LR_LORA" ] && export YUE2_LR_LORA="$LR_LORA"
[ -n "$LR_CODEC" ] && export YUE2_LR_CODEC="$LR_CODEC"
[ -n "$MAX_LEN" ] && export YUE2_MAX_LEN="$MAX_LEN"
[ -n "$ACCUM" ] && export YUE2_ACCUM="$ACCUM"
[ -n "$MICRO" ] && export YUE2_MICRO="$MICRO"
[ -n "$HOLDOUT_N" ] && export YUE2_HOLDOUT="$HOLDOUT_N"
[ -n "$EVAL_EVERY" ] && export YUE2_EVAL_EVERY="$EVAL_EVERY"
[ -n "$SAVE_EVERY" ] && export YUE2_SAVE_EVERY="$SAVE_EVERY"
[ -n "$WARMUP" ] && export YUE2_WARMUP="$WARMUP"
[ -n "$TOP_LAYERS" ] && export YUE2_TOP_LAYERS="$TOP_LAYERS"
[ -n "$LR_LAYERS" ] && export YUE2_LR_LAYERS="$LR_LAYERS"
[ -n "$HOLDOUT_FILE" ] && export YUE2_HOLDOUT_FILE="$HOLDOUT_FILE"
[ -n "$TRAIN_LIMIT" ] && export YUE2_TRAIN_LIMIT="$TRAIN_LIMIT"
[ -n "$MEM_CAP" ] && export YUE2_MEM_CAP_GIB="$MEM_CAP"
[ "$SMOKE" = "1" ] && export YUE2_SMOKE=1
[ "$EVAL_ONLY" = "1" ] && export YUE2_EVAL_ONLY=1
[ "$OVERWRITE" = "1" ] && export YUE2_OVERWRITE=1

if [ "${YUE2_LAUNCH_MODE:-local}" = "web" ]; then
  # shellcheck source=public/run_yue2_train_web_launch.sh
  source "$ROOT/public/run_yue2_train_web_launch.sh"
  web_launch
fi

if [ -z "${PY:-}" ]; then
  if [ -f "$HOME/anaconda3/etc/profile.d/conda.sh" ] && [ -x "$HOME/anaconda3/envs/PyTorch-2.0.0/bin/python" ]; then
    set +u
    # shellcheck disable=SC1091
    source "$HOME/anaconda3/etc/profile.d/conda.sh"
    conda activate PyTorch-2.0.0
    set -u
  fi
  PY=$(command -v python || command -v python3)
fi

cd "$ROOT"
exec "$PY" public/h200_llm_train.py
