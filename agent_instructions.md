圓點會一直疊在一起，是因為清上一點時用了縮放後的座標，舊點沒被擦掉。現在每次先把那層畫布清乾淨，再在對到的曲線上畫一個白點。

標題改成 16px，只留在圖外面。色點和對應數值改畫在每張曲線圖裡面的上方，不再佔圖外的一行。每張圖高度從 160px 加到 220px，兩種訓練都一樣。

最後 8 層全參數裡，權重推理的 prompt 輸入框之前沒套到寬度，所以很窄。現在和 rank-8 LoRA 一樣拉滿這一行。

本次更新的文件：
- `public/panelapp/static/panel.js`
- `public/panelapp/static/panel.css`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
