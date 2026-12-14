同步代碼改成按服務器數一起送。清單裡 Sync 打開的每一台各開一個作業，同時 git push 到那台的倉庫，不再一台等完再下一台。hk-train-02 仍是 sync 關閉，不會進這一批。

推送直接用 ssh 網址，不再同時改本機的 git remote，所以多路一起跑不會搶同一份設定。某一台連不上會在大約 20 秒後記失敗，其他台繼續。全部結束後才印每台成功或失敗。有任何一台失敗，整次同步仍算失敗，面板不會重開。

推完之後重開各台面板也改成同時進行，同樣跳過 sync 關閉的機器。

這份腳本要在公司電腦上跑。這邊沒有 PowerShell，沒有實際連去推。公司電腦先 pull 這次的 sync_to_linux.ps1 和 open_panel_tunnel.ps1，正在跑的 watch_sync_to_linux.ps1 要重開才會用到新的並行推送。

本次更新的文件：
- `sync_to_linux.ps1`
- `open_panel_tunnel.ps1`
- `docs/v100_servers.md`
