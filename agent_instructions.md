V100 面板的任務區加了 Suno 12 萬首訓練。H200 面板沒有這個區塊。拉到這次提交、面板重開之後，在 hk-train-02 的面板上用。

可以選：

- 模式：短試（6 首、2 步）或正式（有 ABC 的歌都練，沒有 ABC 的跳過）
- GPU：0 到 7，預設只勾 GPU 0。一張卡一個行程。勾多張會各練一份，權重分開寫，不會合成一個模型
- 基模：合併 L2（`/cache/yue2_ckpts/llm-v9code-l2-merged`）或原版 YuE2-3B

按「開始訓練」後，每張卡的步數、loss 和剩餘時間顯示在按鈕下面，數字來自該卡的 `progress.json`。停止訓練會停掉這台上所有訓練行程。

合併目錄還沒放到那台機器上的話，按鈕會說找不到基模。五台正在推理的機器不要在它們的面板上按這個。

本次更新的文件：
- `public/panelapp/jobs.py`
- `public/panelapp/procs.py`
- `public/panelapp/progress.py`
- `public/panelapp/status.py`
- `public/panelapp/server.py`
- `public/panelapp/machines.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
