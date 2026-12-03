# 環境自動激活，以及外網打開 H200 面板

`~/.bashrc` 先沒改。最後那一行 `export PATH="$HOME/.local/bin:$PATH` 少了一個結束引號，後面的 `source` 和兩個 `export` 被收進同一個字串，所以每次開終端都不會執行。

準備只把檔案最後改成這四行，其餘不動：

```bash
export PATH="$HOME/.local/bin:$PATH"

source /public/sun/venv/bin/activate
export YUE2_DATA=/public/sun
export PATH="/public/sun/bin:$PATH"
```

確認後我再寫進 `~/.bashrc`。新開一個 bash 終端就會生效。

H200 面板已經聽在這台的 `0.0.0.0:8765`。登入密碼已改成 `sun123`，帳號填 `sun`。`8766` 不是伺服器上的端口，它只是公司電腦做 SSH 隧道時用的本機端口。

從外網連 `http://47.82.163.12:8765/` 目前仍會超時。雲端只把 `31399` 轉到 SSH，我在機器裡改不了這條轉發。要讓同事直接打開這個網址，需要在安全組或端口映射裡把外網 `8765` 轉到這台的 `8765`。

在轉發還沒開之前，公司電腦可以用：

```powershell
ssh -p 31399 -L 8766:127.0.0.1:8765 sun@47.82.163.12
```

然後瀏覽器開 http://127.0.0.1:8766/ ，帳號 `sun`，密碼 `sun123`。

本次沒有改 `~/.bashrc`。本次更新的文件：`public/panel_replies.jsonl`
