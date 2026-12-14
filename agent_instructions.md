權重改成左右兩個固定欄。左邊點一個資料夾，右邊才列出那個資料夾的基模和 step，用勾選。換到另一個資料夾時，已經勾過的還在，下面會寫已勾了哪些。

每次推理有自己的輸出路徑，預設是 `/cache/yue2_inference_outputs/infer_時間`。路徑可以改。「最新時間」會把結尾換成現在的時間，格式像 `infer_20261214-113900`。路徑必須在 `yue2_inference_outputs` 裡面。

推理區塊下面有一個輸出資料夾選單。選好以後按「打開這個輸出的對聽」，會進 `/infer-listen?run=資料夾名`，只聽那一次生成的歌。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `public/panelapp/status.py`
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
