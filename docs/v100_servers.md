# V100 servers

All seven hosts are `ma-user@10.155.175.163`. The repo on each machine is `/home/ma-user/work/YuE2`. Code sync is one local git pull, then a push to every server, from `sync_to_linux.ps1`.

| Port | Key | Git remote | Role |
| --- | --- | --- | --- |
| 34456 | `C:/Users/c00871154/.ssh/Saxphone.pem` | `rl-node` | Daily view. SheetSage ABC. Panel tunnel `http://127.0.0.1:8765`. |
| 34178 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-34178` | v9 semantic codes and VAE latents. |
| 39404 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-39404` | Spare. GPUs are busy with other work. |
| 38337 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-38337` | Spare. GPUs are busy with other work. |
| 33496 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-33496` | Spare. GPUs are busy with other work. |
| 36398 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-36398` | Spare. GPUs are busy with other work. |
| 31134 | `C:/Users/c00871154/.ssh/hk-develop.pem` | `v100-31134` | Spare. GPUs are busy with other work. |

SSH example:

```
ssh -i C:/Users/c00871154/.ssh/hk-develop.pem -p 39404 ma-user@10.155.175.163
```

Use `Saxphone.pem` only for port 34456.

Machine id on a server, so the panel can tell the machines apart:

```
mkdir -p /cache/yue2_panel
printf '%s\n' node-39404 > /cache/yue2_panel/machine_id
```

Replace `39404` with that server's port. 34456 is `node-34456`. 34178 is `node-34178`.

Do not start a second full ABC pass on these machines. 34456 is already transcribing. 34178 is extracting semantic codes and latents.
