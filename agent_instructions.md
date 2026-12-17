## 進度條

提取進行時，右邊每台服務器點「看進度」，每張 GPU 的條改成這次 240 萬的完成數，不再畫 5 萬首生成。上面一行是這台八張卡加總。

每張卡的總數是它分到的行數。正在跑的這輪是舊代碼，檔裡還沒有這個總數，所以條上先是完成數。同步後重跑提取，才會變成「完成 / 這卡的總數」和百分比。

批量推理再跑的時候，右邊仍回到生成進度。

本次更新的文件：
- `public/lisi_abc_v9.py`
- `public/panelapp/progress.py`
- `public/panelapp/gpuview.py`
- `public/panelapp/machines.py`
- `tests/retrain/test_lisi_abc_v9.py`
- `tests/panel/test_jobs.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
