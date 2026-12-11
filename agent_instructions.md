最後 8 層的曲線現在也是一行兩張，和 rank-8 LoRA 一樣。

圖上面的字改成兩行固定高度。第一行只留短標題，例如「損失」「留出分段」。第二行是色點加最新數值，不換行，超出就裁掉。這樣每張圖的標題區都是 36px，曲線本體都是 160px，不會因為字變成兩行而把某一張撐高。

滑鼠在圖上移動時，會先對到最近的 step，再在該 step 裡離滑鼠最近的那條曲線上畫一個白點，旁邊仍是 step 和各條線的數值。

本次更新的文件：
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/browser_check.py`
