推理區現在橫向分成四欄，中間是「加入組合」。

1. 基模。清單跟所選服務器走：合併 L2、原版 YuE2-3B、帶 merge_info 的目錄，以及這台 `yue2_ckpts` 裡有 `adapter_step*.pt` 的訓練目錄。
2. step。純基模只有「只用基模」。訓練目錄會列出每個存檔，點基模時預設停在最大的一步，也可以改選較小的 step，或改回「只用基模」。
3. decoder。兩項：v9 decoder、官方 decoder。每點一次基模，decoder 都會回到 v9。
4. 本輪選擇。顯示已加入的「基模 · step · decoder」，每一條可以刪。開始推理時只跑右邊這些組合，每條用自己的 decoder。

a、b、c 仍是這四欄底下另外一排，不進組合。那一排的「生成 a b c」會在所選服務器上跑。

所選服務器要先跑到這次的面板，基模和 step 才會出現。還沒回報時，第一欄寫「尚未回報」。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `public/panelapp/fleet.py`
- `public/panelapp/machines.py`
- `public/train_step_listen.py`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
