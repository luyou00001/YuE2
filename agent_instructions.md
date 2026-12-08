音頻沒有放進 git。54 個 mp3 打成一個壓縮檔，在 H200 上。曲線、參數和匯報摘要在倉庫裡，代碼同步後 V100 面板就能看。音頻要你把壓縮檔解壓到指定路徑。

## 壓縮檔
- 位置：H200 的 `/public/sun/yue2_review_pack.zip`，292MB，54 個 mp3，沒有再壓縮（mp3 本身已經壓過）。
- H200 面板代碼同步並重整後，重訓對照那一塊有「下載音頻壓縮檔」，網址是 `/review/pack.zip`。

## 放到哪裡
只需要放在你打開的那台面板，也就是 **hk-train-02**（10.155.175.163，端口 34456，使用者 ma-user）。其他五台不用放。

在那台機器上解壓到 `/cache`，完成後必須能看到這個檔：

`/cache/yue2_review/sets/manifest.json`

壓縮檔的最外層資料夾就叫 `yue2_review`，所以在 `/cache` 裡解壓即可，不要再套一層。

在你的電腦上下載之後，可以這樣傳：

```
scp -P 34456 -i C:/Users/c00871154/.ssh/Saxphone.pem yue2_review_pack.zip ma-user@10.155.175.163:/cache/yue2_review_pack.zip
ssh -p 34456 -i C:/Users/c00871154/.ssh/Saxphone.pem ma-user@10.155.175.163 "cd /cache && unzip -o yue2_review_pack.zip && ls yue2_review/sets/manifest.json"
```

然後重整 V100 面板，打開 `/listen`。6 首歌、每首 9 軌。

## 面板上已經有的
- `/review`：四組參數、每一輪的留出集 loss、12 張曲線、匯報用的文字。這些在 git 裡，約 3MB，同步代碼就看得到，不用等壓縮檔。
- 最好的留出集 loss：L2 2.952（第 4 輪）、L3 2.964（第 7 輪）、L4 2.966（第 5 輪）、L1 2.969（第 5 輪）。未重訓 3.851。四組相差 0.016。第 8 輪都沒有更好。
- 主頁左邊最上面有「重訓對照（L1–L4）」，裡面有這兩個連結，也寫了解壓路徑。
- 音頻沒放上去之前，`/listen` 會顯示「還沒生成」，並寫出這台機器該放的路徑。

## 我核對過的
- 壓縮檔裡 54 個 mp3，`unzip -t` 通過。
- 倉庫裡的 `public/review` 現在 3.2MB，沒有 mp3。`.gitignore` 擋住 `public/review/**/*.mp3`。
- 面板測試 67 通過、1 跳過。H200 上還沒解壓時，聽音頁仍讀 `/public/sun/yue2_listen/sets`，原來的 54 軌還在。

本次更新的文件：
- `public/panelapp/review.py`（新）
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/export_review_pack.py`（新）
- `public/review/`（曲線、參數、REPORT.md、每軌的 json，不含 mp3）
- `tests/panel/test_review.py`（新）
- `tests/panel/test_listen.py`
- `tests/panel/test_http.py`
- `.gitignore`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
