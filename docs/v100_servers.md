# V100 servers

The server list is `public/v100_servers.json`. `set_machine_id.ps1`, `sync_to_linux.ps1`, `open_panel_tunnel.ps1`, and `stop_panel_tunnels.ps1` read that file. Do not copy the hosts into another script.

Each host uses `user@host` from the file. The repo on each machine is `/home/ma-user/work/YuE2`. Code sync is one local git pull, then a push to every server in the list.

| Name | Port | Key | Git remote | Role |
| --- | --- | --- | --- | --- |
| hk-train-02 | 34456 | `C:/Users/c00871154/.ssh/Saxphone.pem` | `rl-node` | Daily view. SheetSage ABC. Panel tunnel `http://127.0.0.1:8765`. |
| hk-sun-dev-01 | 34178 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-34178` | v9 semantic codes and VAE latents. |
| hk-jukebox-qwen-01 | 39404 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-39404` | Spare. GPUs are busy with other work. |
| hk-jukebox-qwen-02 | 38337 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-38337` | Spare. GPUs are busy with other work. |
| hk-jukebox-qwen-03 | 33496 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-33496` | Spare. GPUs are busy with other work. |
| hk-rl-develop-01 | 31134 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-31134` | Spare. GPUs are busy with other work. |

Port 36398 was removed from the list.

SSH example:

```
ssh -i C:/Users/c00871154/.ssh/hk-develop.pem -p 39404 ma-user@10.155.175.163
```

Use `Saxphone.pem` only for port 34456.

```
.\set_machine_id.ps1
.\sync_to_linux.ps1
.\watch_sync_to_linux.ps1
.\open_panel_tunnel.ps1
.\stop_panel_tunnels.ps1
```

`open_panel_tunnel.ps1` restarts the panel on every server in the list and keeps one status line per server. The browser tunnel follows the server whose `role` is `view`, still `http://127.0.0.1:8765`.

## After a restart wiped /cache

A panel names itself from `/cache/yue2_panel/machine_id` (`node-<port>`). If `/cache` is empty the file is gone, the panel calls itself `local`, and the view panel never receives its status or diagnostics (only hk-train-02 answers). Reconnect from the Windows PC, in this order:

1. `.\sync_to_linux.ps1` (code to every server)
2. `.\open_panel_tunnel.ps1` (writes `machine_id`, restarts the panel, opens the tunnel)
3. In the panel, press "收集診斷". All six machines should answer.
4. Press "新服務器複製 yue2_files" (fans out to the five generation machines) and wait for `copy_done` on all five.
   Or press "全部複製 yue2_files" in the 服務器 toolbar (next to 全部看進度 / 全部看日誌): it starts `python copy_files_from_s3_roma_sh.py` in `/home/ma-user/work/YuE2/` on every machine in the list, the view machine 34456 included. A machine that is already copying is left alone.
5. Only then press the 5 萬首批量推理 button. It resumes from local `.ok` markers. Generation writes only to `/cache/yue2_retrain`; the machine uploads to OBS once, after its 10,000 songs are done (`upload_start`, `upload_progress`, `upload_done` in the job log). Until then OBS holds nothing new, so a wiped `/cache` loses the whole run.

In each server block of the panel, the button 看進度 / 看日誌 switches the right pane between the log and one bar per GPU (1,250 songs per GPU: 10,000 songs / 8 workers). The bars read `/cache/yue2_retrain/worker_progress/w<k>.json`, which only the new `yue2_retrain.py` writes. 重跑 of the retrain job asks for confirmation because it deletes the machine's `/cache` songs.

Upload tools (run on a V100 in the repo, `cd /home/ma-user/work/YuE2`):

- `python public/yue2_retrain.py --machine N --upload-only` sends whatever is in `/cache/yue2_retrain` for shard N. It skips songs listed in `/cache/yue2_retrain/uploaded.txt`.
- `python public/yue2_retrain.py --clean-obs` lists files that sit directly under `yue2_retrain/<kind>/` (the first flat layout, before the batch folders). Add `--yes` to delete them. Folders and files outside the kind folders are never touched.

Song layout, the same on `/cache/yue2_retrain`, on OBS `yue2_retrain/` and in the H200 tree `/public/sun/yue2_retrain`: `<kind>/batch_XXXXX/batch_YYYYY/<file>`. kind is `audio`, `prompt`, `abc`, `token`, `latent` or `meta`. XXXXX is the machine's 10,000-song block (batch_00000 ... batch_40000), YYYYY is the 100-song folder. Locally each `audio/.../batch_YYYYY` folder also holds the `.ok` markers, which are never uploaded. A rerun (`--fresh`) deletes everything old under `/cache/yue2_retrain`: the `<kind>` folders, `work`, `worker_progress`, `uploaded.txt`, `failures.tsv`, `shard.txt` and `prompts_*`.

`.\set_machine_id.ps1` still works alone if you only need the file back.

Do not start a second full ABC pass. hk-train-02 is already transcribing. hk-sun-dev-01 is extracting semantic codes and latents.
