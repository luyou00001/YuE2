export USER=ma-user;
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:/usr/local/cuda/extras/CUPTI/lib64:/usr/local/nvidia/lib:/usr/local/nvidia/lib64:/usr/lib/x86_64-linux-gnu/
export LD_LIBRARY_PATH=/usr/local/openmpi/lib:$LD_LIBRARY_PATH;
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True;

cd /home/ma-user/modelarts/user-job-dir/muse-nar-0918-online-data-style-v1;
source ~/anaconda3/etc/profile.d/conda.sh
conda activate muse

pip install av==12.2.0
pip install pypinyin
pip install pyloudnorm
pip install encodec
pip install muq==0.1.0

NNODES=${VC_WORKER_NUM:-1}
NODE_RANK=${VC_TASK_INDEX:-0}

if [ -n "${VC_WORKER_HOSTS}" ]; then
    MASTER_ADDR=$(echo ${VC_WORKER_HOSTS} | cut -d "," -f 1 | cut -d ":" -f 1)
else
    MASTER_ADDR="127.0.0.1"
fi

torchrun \
  --nnodes "${NNODES}" \
  --node_rank "${NODE_RANK}" \
  --master_addr "${MASTER_ADDR}" \
  --master_port "${MASTER_PORT:-29520}" \
  --nproc_per_node 8 \
  scripts/train_fsdp.py \
  --train.per_device_batch_size 1 \
  --train.gradient_accumulation_steps 1 \
  --train.bf16 false \
  --train.fp16 true \
  --train.activation_checkpointing true \
  --config "configs/sun_0831_v2_4b.yaml"

#### 以下參數將通過 ROMA 網頁端進行傳參
# --model_pretrained_backbone="/ttsingsh/sun_data_processing/muse/muse-4b/"
# --data_audio_config_dir="/ttsingsh/l00956912/datasets/sh1-acctask-180w-acc-cfgs/"
# --train_mucodec_ckpt_path="/ttsingsh/sun_data_processing/muse_ckpt/infer/ckpt/mucodec.pt"
# --train_audio_ldm_path="/ttsingsh/sun_data_processing/muse_ckpt/infer/audioldm_48k.pth"
# --train_muencoder_ckpt_path="/ttsingsh/sun_data_processing/muse_ckpt/infer/muq.pt"
# --train_restore_muq_mulan="/ttsingsh/sun_data_processing/muq_mulan/"
# --train_output_dir=/ttsingsh/sun_data_processing/muse_nar_outputs/model_base_0924_final_2/
# 續訓則加上：
# --train_resume_from="/ttsingsh/sun_data_processing/muse_nar_outputs/model_base_0918_final_12/checkpoint-8250/"
