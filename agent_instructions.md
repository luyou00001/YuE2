這次 64 卡作業是在啟動後立刻退出。8 個 rank 的錯誤都是：

`python: can't open file '.../20261210_v3/bash': No such file or directory`

`torchrun` 預設把下一個參數當成 Python 檔。我們的 rank 腳本是 bash，所以它去工作目錄找一個名叫 `bash` 的檔案，找不到就退出。舊的 ROMA 腳本後面接的是 `scripts/train_fsdp.py`，那是 Python，所以不用這個旗標。

已經在 `public/run_yue2_train_web_launch.sh` 的 torchrun 加上 `--no_python`。這樣才會執行 `bash public/run_yue2_train_web_rank.sh`，再由它把 RANK、WORLD_SIZE、LOCAL_RANK 傳給訓練程式。連線仍用平台的 29520。PyTorch 2.0 在 static rendezvous 下會把 store 留給訓練進程，訓練程式是去連那個 store，不會再綁一次同一個 port。

你貼上的命令不用改，仍是 `bash public/run_yue2_train_web.sh ...`。作業目錄 `20261210_v3` 裡的腳本要換成這一版，否則還是舊的 torchrun。

log 第一行 `cp: cannot create regular file '/home/ma-user/modelarts/lib/': Not a directory` 出現在我們的腳本印出 banner 之前，是命令框裡多出來的那行。這次沒有讓作業退出，腳本自己已經把那個路徑建成目錄。請把命令框裡 bash 上面的 cp 拿掉。

本次更新的文件：
- `public/run_yue2_train_web_launch.sh`
- `public/run_yue2_train_web_rank.sh`
- `tests/retrain/test_train_launch.py`
