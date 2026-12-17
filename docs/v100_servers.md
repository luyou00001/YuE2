# V100 servers

The server list is `public/v100_servers.json`. `set_machine_id.ps1`, `sync_to_linux.ps1`, `open_panel_tunnel.ps1`, and `stop_panel_tunnels.ps1` read that file. Do not copy the hosts into another script.

Each host uses `user@host` from the file. The repo on each machine is `/home/ma-user/work/YuE2`. Code sync is one local git pull, then a push to every server in the list.

| Name | Port | Key | Git remote | Role |
| --- | --- | --- | --- | --- |
| hk-sun-dev-01 | 34178 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-34178` | Daily view (machine 0). Panel tunnel `http://127.0.0.1:8765`. |
| hk-jukebox-qwen-01 | 39404 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-39404` | Spare. |
| hk-jukebox-qwen-02 | 38337 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-38337` | Spare. |
| hk-jukebox-qwen-03 | 33496 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-33496` | Spare. |
| hk-rl-develop-00 | 36398 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-36398` | Spare. |
| hk-rl-develop-01 | 31134 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-31134` | Spare. |
| hk-train-02 | 34456 | `C:/Users/c00871154/.ssh/Saxphone.pem` | `rl-node` | Spare, `sync` false. Shut down, so code sync and panel restart skip it. |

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

`sync_to_linux.ps1` pushes the same commit to every synced server at the same time, one job per server. A server that does not accept SSH is skipped and marked 未開啟 on the panel. That does not stop the sync or the panel. `open_panel_tunnel.ps1` restarts those panels the same way, then keeps one status line per server. The browser tunnel prefers the server whose role is view (hk-sun-dev-01, port 34178). If that machine is down, the next server that accepts SSH is used, still at `http://127.0.0.1:8765`. An already-open tunnel is kept only while it still points at the view server, or while the view server is down. When the view server accepts SSH again, the next sync closes the spare tunnel and opens 34178. `sync_to_linux.ps1` runs that restart itself after a successful push (`-RestartOnly`, no status loop), so the sync window does not have to switch over and run it again. A window that is already showing the status lines can stay open.

## After a restart wiped /cache

A panel names itself from `/cache/yue2_panel/machine_id` (`node-<port>`). If `/cache` is empty the file is gone, the panel calls itself `local`, and the view panel never receives its status or diagnostics (only hk-train-02 answers). Reconnect from the Windows PC, in this order:

1. `.\sync_to_linux.ps1` (code to every server, then restarts each panel and opens the tunnel)
2. `.\open_panel_tunnel.ps1` only if you also want the status lines in a window. The sync already restarted the panels.
3. In the panel, press "收集診斷". All six machines should answer.
4. Press "新服務器複製 yue2_files" (fans out to the five generation machines) and wait for `copy_done` on all five.
   Or press "全部複製 yue2_files" in the 服務器 toolbar (next to 全部看進度 / 全部看日誌): it starts `python copy_files_from_s3_roma_sh.py` in `/home/ma-user/work/YuE2/` on every machine in the list, the view machine 34178 included. A machine that is already copying is left alone.
5. Only then press the 5 萬首批量推理 button. Every machine in the list generates: 8 workers per machine, one per GPU. The machine's number is its position in `v100_servers.json` (0 hk-sun-dev-01, 1 qwen-01, 2 qwen-02, 3 qwen-03, 4 rl-develop-00, 5 rl-develop-01, 6 hk-train-02); worker number `g = machine*8 + gpu`. The panel sends the number and the count (7) with every start, so start every machine from one panel, or all with the 全部 button.
   The songs to make are the 50,000-song list (`choose_rows()` order) minus `public/retrain_done_ids.txt` (591 songs finished by the first run, the ones that still sit in `/cache` on the old machines) minus whatever has an `.ok` marker locally. The remaining ones are dealt round-robin to the 48 workers (1,029 or 1,030 each), every machine computes the same deal and writes only its own `/cache/yue2_retrain/plan/w<g>.jsonl`. `shard.txt` line 2 prints `remaining=… mine=… kept=… sha256=…`; the `remaining` and `sha256` must be identical on every machine in the list, or the code on one machine is different.
   Pressing start or 重跑 again never deletes songs: it kills the processes and starts again, and every worker skips songs that have an `.ok` marker. At most one song per worker (8 per machine) is lost.
   Generation writes only to `/cache/yue2_retrain`; the machine uploads to OBS once, after all its songs are done (`upload_start`, `upload_progress`, `upload_done` in the job log). Until then OBS holds nothing new, so a wiped `/cache` loses that machine's songs. If a machine's `/cache` is wiped, its songs in `retrain_done_ids.txt` are lost too; run `yue2_data_report.py` to count before restarting.
   Memory guard (the first run died with 50–61 GB RSS per worker, 502 GB RAM, no swap): a worker exits with code 75 and the supervisor starts a fresh process (the next one continues the same plan) after `YUE2_RECYCLE_SONGS` songs (default 6), when its RSS passes `YUE2_RSS_LIMIT_GB` (default 40, or first-song RSS + 15 if higher), or when free RAM is below `YUE2_AVAIL_LIMIT_GB` (default 60) and the worker holds more than 15 GB. Workers run with `MALLOC_ARENA_MAX=2` and call `gc.collect()` plus `malloc_trim(0)` after each song. Each `done=` log line carries `rss=…GB avail=…GB life=…`. A worker that fails 3 songs in a row exits with code 76 and is restarted after 20 s; after 3 crashes in a row that worker is given up, the others go on. A song that failed twice is skipped.

In each server block of the panel, the button 看進度 / 看日誌 switches the right pane between the log and one bar per GPU (about 1,030 songs per GPU, from the machine's plan). The bars read `/cache/yue2_retrain/worker_progress/w<k>.json`, which only the new `yue2_retrain.py` writes. 重跑 of the retrain job asks for confirmation, but keeps the songs. The machine row shows free RAM and the summed RSS of the generation processes.

Upload tools (run on a V100 in the repo, `cd /home/ma-user/work/YuE2`):

- `python public/yue2_retrain.py --machine N --upload-only` sends whatever is in `/cache/yue2_retrain` for shard N. It skips songs listed in `/cache/yue2_retrain/uploaded.txt`.
- `python public/yue2_retrain.py --clean-obs` lists files that sit directly under `yue2_retrain/<kind>/` (the first flat layout, before the batch folders). Add `--yes` to delete them. Folders and files outside the kind folders are never touched.

Song layout, the same on `/cache/yue2_retrain`, on OBS `yue2_retrain/` and in the H200 tree `/public/sunchoi/yue2_retrain`: `<kind>/batch_XXXXX/batch_YYYYY/<file>`. kind is `audio`, `prompt`, `abc`, `token`, `latent` or `meta`. XXXXX is the song's position in the 50,000-song list, rounded down to 10,000 (batch_00000 ... batch_40000), YYYYY is the 100-song folder. Locally each `audio/.../batch_YYYYY` folder also holds the `.ok` markers, which are never uploaded. Only the command-line flag `--fresh` deletes everything old under `/cache/yue2_retrain`; the panel never passes it.

`.\set_machine_id.ps1` still works alone if you only need the file back.

Do not start a second full ABC pass. hk-train-02 is already transcribing. hk-sun-dev-01 is extracting semantic codes and latents.
