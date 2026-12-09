任務區可以往下捲了，底部不會再被裁掉。已經做完的短試不再留在進度上。缺 ABC 的歌不會再逐首印 skip。

勾選的卡現在是同一次訓練，不是每張卡各練各的。開始時先用上次 OBS 檢查的缺檔清單，數出有 ABC 的歌。正式訓練大約 100339 首可用，15783 首沒有 ABC 不進清單。每一步按「累積步數」把這一批歌分給勾選的卡，梯度加總後更新同一份權重。面板只留一條進度，和一幅圖：綠線是訓練 loss，橙線是留出 loss。

拉到這次提交、面板重開後，在 hk-train-02 上可以開始正式訓練：模式選正式，基模選合併 L2，勾你要一起用的卡，其餘數字先用預設，按開始訓練。五台正在做 5 萬首推理的不要選。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/suno12w_train_data.py`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/retrain/test_suno_train_data.py`
- `tests/panel/test_train_button.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
