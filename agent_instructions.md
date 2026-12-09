淺藍色外面那一層拿掉了。批量推理自己一塊淺藍色，收集到的 id 放在這塊裡面。YuE2 訓練是下面另一塊淺藍色，標題不再叫 Suno 訓練。

可以開始正式訓練。短試已經在 V100 上跑完：自檢通過，峰值 11.4GB，2 步留出從 4.1284 到 4.1276。

下一步在 hk-train-02 的面板上：

- 服務器選 hk-train-02
- 模式選正式
- 基模選合併 L2
- 只勾一張空著的卡（先用 GPU 0）。全選會開八份互不合併的權重
- 其餘數字先維持畫面上的預設：輪數 2、rank 8、alpha 16、LoRA 學習率 0.0001、碼表學習率 0.0005、最長 token 14336、累積步數 8、暖身 20
- 按開始訓練

沒有 ABC 的 15783 首會跳過，大約 10 萬首會進入訓練。五台正在做 5 萬首推理的機器不要拿來練。正式跑的時候，進度條下面會出現訓練 loss 和留出 loss 兩條線。短試一步大約 7 秒，正式大約兩萬五千步，整次大概要兩天上下，以面板上的剩餘時間為準。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/machines.py`
- `tests/panel/browser_check.py`
