左右兩個權重欄都固定 220px 高，內容多了就在欄裡捲，不會把整塊推理撐高或縮扁。左邊每個資料夾的標題佔 148px，多出來的字截掉，所以「基模」和各次訓練的名字對齊，不再因為路徑長短變成不同高度。

推理進度改成一個 GPU 一行。左邊是 GPU 0、GPU 1 這種等寬編號，中間是進度條，右邊是幾分之幾和目前在做的歌。不再擠在同一句裡。

對聽頁每條軌的標題欄固定 280px。歌名和下面那行說明都只留一行，長的路徑截掉，所以每首下面的基模標題一樣寬，右邊的「還沒生成」或播放器對齊。第 0 輪不再寫進標題。

本次更新的文件：
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
