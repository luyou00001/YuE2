## 推理區

`/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1` 裡每一個 `adapter_step*.pt` 都會出現在推理的 LORA step 欄。LORA 那一欄的名稱是 `suno12w`，它掛在「合併 L2」上。step 寫成 `step 000501`、`step 001001`，一直到 `step 005501`。沒有自動加入右邊的組合，要哪一個自己點了再按加入。

三首固定 prompt 在打開推理區時就填上：`wsb_000`、`wsb_001`、`wsb_002`，seed 都是 831001。不用再點「載入固定三首」。那個按鈕還在，點了會重新填這三首。

公司電腦先 pull，再跑同步，然後重整。選的服務器要是放著這批 `.pt` 的那台。先選基模「合併 L2」，再點 LORA 的 `suno12w`，右邊的 step 欄就是全部 adapter。

本次更新的文件：

- `public/panelapp/progress.py`
- `public/panelapp/static/panel.js`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
