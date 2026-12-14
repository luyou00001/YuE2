左下角的基模以前只掃主機自己的磁碟，所以選了 rl-00 也看不到它剛合併的目錄。現在每台面板會把自己的合併目錄放進回報。選哪台服務器，基模清單就用那台的。

公司電腦拉到這次提交並同步之後，等 hk-rl-develop-00 不再是尚未回報，再選它。基模那一欄應出現 `merged-step005501` 這類目錄，以及這台上有的合併 L2 和原版。

目錄要在 `/cache/yue2_ckpts` 下面，並且和 `config.json` 放在一起有 `merge_info.json`。合併腳本會寫這個檔。如果只把權重拷進別的路徑，清單裡不會出現。

本次更新的文件：
- `public/panelapp/progress.py`
- `public/panelapp/fleet.py`
- `public/panelapp/machines.py`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
