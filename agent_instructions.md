top-8 之前選不了，是因為推理只會套 rank-8 的 LoRA。最後 8 層存的是整層權重，而且是在它自己的基模上訓的，不能套到另一個基模上。

現在推理是任務區塊下面、重訓對照上面的一個區塊。權重清單會列出合併 L2、原版，以及每一次訓練的 step，top-8 那次會標成最後 8 層，並寫它是基於哪個基模。勾選幾個，就用同一首歌各推一次。top-8 的 step 會先載入 train_config 裡記下的基模，再把那一步的層權重換上去。

曲線圖上方也會寫目前這次訓練是基於哪個基模。有記下最後幾層的，會一起寫出來。

自訂輸入用 tags、歌詞和 seed，對應那三個 json 裡的這三個欄位。raw_prompt 是另一套包裝，YuE2 不吃那串字。把 json 放在 V100 的 /cache/test_prompts/，按「載入 test_prompts」會填進表單，也可以自己改、再加一首。樂譜先用合併 L2 寫一次，後面每個權重都用這份樂譜抽語意碼，這樣對聽的是權重，不是各寫各的譜。也可以改填已有的 prompt id。推完打開對聽頁並排聽。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `public/panelapp/server.py`
- `public/panelapp/progress.py`
- `public/train_step_listen.py`
- `public/h200_listen_pairs.py`
- `tests/panel/test_custom_listen.py`
- `tests/panel/browser_check.py`
- `tests/retrain/test_layer_patch.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
