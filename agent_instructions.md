這次日誌是 songs/step 16、micro-batch 2、8 張卡。每卡每步只有 2 首，一次前向也是這 2 首，所以顯存停在 18GB 左右（權重約 7.4GB）。

新的預設把一次更新固定成 64 首，不跟卡數綁在一起：

- 8 張卡：每卡 8 首。一次前向 4 首，每步兩次前向。顯存大約會到 30GB 附近。若日誌出現記憶體不夠，把 micro-batch 改回 2，每步仍是 8 首，只是分四次前向，顯存回到現在這樣。
- 以後 64 張卡：每卡 1 首、一次前向。同樣是每步 64 首，但 64 首同時算，一步的時間會短很多。

其他預設：留出 500 首，eval every 500，save every 500。每 500 步寫一份 `adapter_step000500.pt` 這種檔，一份大約 550MB，10 輪大概三十多份。8 張卡預設全選。

可用歌 100339 首，留出 500 後每輪約 1560 步，10 輪約 15600 步。正在跑的那次仍是舊參數。要新設定就先停止，拉代碼、面板重開，再開始。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/panelapp/jobs.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
