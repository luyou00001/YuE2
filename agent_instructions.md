A、B、E、F 都做完了，`public/v100_panel.py` 檔名保留，現在只是一個薄入口。H200 面板已用新代碼在 8765 跑著，L1–L4 訓練沒受影響。V100 那邊我沒辦法實機驗證，請你同步後照下面清單看一遍。

## 前後對比（H200 真實面板量的）

| 項目 | 之前 | 現在 |
|---|---|---|
| `/api/status` 大小 | 384 KB | 36.8 KB（帶快取標記時 7.4 KB） |
| `/api/status` 耗時 | 約 1.0 秒 | 約 0.03 秒 |
| 首頁 HTML | 760 KB | 34 KB（CSS、JS 另存，快取一年，用 `?v=` 版本號更新） |
| 每次刷新的子進程 | 約 33 個（25 次 `pgrep`） | 2 個（一次 `ps`、一次 `git status`，各自短快取） |
| 程式碼 | 一個 5,411 行檔案（其中 1,510 行是內嵌頁面字串） | 16 個 Python 模組共約 3,500 行，最大 `jobs.py` 529 行；頁面拆成 `panel.html`、`panel.css`（192 行）、`panel.js`（813 行） |
| 測試 | 無 | 26 個 pytest（H200 進度、狀態與頁面、任務啟停、HTTP）＋ 1 個瀏覽器檢查 |

## 做了什麼
- **A 效能**：回覆歷史不再塞進 status，改成按需取 `/api/replies`、`/api/reply/<n>`；檔案樹和 worker 日誌只在有變化時才傳；`ps`、`git`、GPU 資料各做短快取。
- **B 拆檔**：新套件 `public/panelapp/`（config、system、procs、logs、machines、gpuview、progress、fleet、jobs、diag、content、h200、views、status、server）加 `static/`。
- **E 結構化進度**：`h200_llm_train.py` 現在把 step、loss、lr、epoch、每輪 holdout、ETA 資料寫進 `progress_<run>.json`（出錯只會忽略，不會中斷訓練）；面板讀這個檔，運行清單由 `pipeline_plan.json` 驅動，已為 L1–L4 加了中文標籤。**正在跑的 L1–L4 是舊代碼，面板對它們走日誌解析的退路，數字已核對過。**
- **F 刪舊加測**：刪掉問答、流程、試聽播放器與頻譜、`h200_demo`、`semantic_probe`、H200 殺進程路徑、`/audio` 路由，以及 `panel_state.json`、`panel_flow.json`、`panel_questions.json`。V100 的任務表只留 4 個：`sheetsage_12w`、`semantic_12w`、`copy_yue2_files`、`retrain_50k`；其他任務名回 404。`docs/` 和 skill 文件已同步改。
- C（任務表去重）和 D（profile 分拆）沒動，照你說的之後再談。

## 需要你在 V100 上驗收
同步後依序看：
1. 面板有自動重啟（正在跑生成的機器要等任務停了或手動重啟，舊進程才會換新代碼）。
2. 伺服器區塊顯示 6 台。
3. 任務卡是複製、50k 生成、sheetsage、semantic 四張，按鈕能按。
4. 「全部複製 yue2_files」能用。
5. 回覆選單能切換上一則／最新。
6. 診斷按鈕有結果。
7. 正在跑的任務還被認出來（現在改用 `ps` 判斷，這點只有真機才驗得到）。

我加了舊版 git 的退路（沒有 `status --porcelain=v2` 時改用三個小指令）。

## L1–L4 進度
目前 35%（約 3410/9744 步），每步約 4.8 秒（L3 約 9.6 秒），預計 12/7 23:20 左右跑完。holdout 基線 3.8509，最新：L1 2.9787、L2 2.9585、L3 2.9796、L4 2.9730。

## 要老實說的一件事
清理測試用的面板時，我用 `pgrep -f` 的名字比對，把真正的 H200 面板（8765）也殺了，停了約一分鐘，之後用新代碼重啟。訓練是獨立進程，沒受影響。之後我改成只按精確 pid 殺。

## 還在等你
- V100 停機的原因資料。
- 每 500 首上傳一次要不要做。
- 資源取樣器要不要做。

## 本次更新的文件
- `public/v100_panel.py`
- `public/panelapp/`（16 個模組，加 `static/panel.html`、`panel.css`、`panel.js`）
- `public/h200_llm_train.py`
- `public/h200_pipeline.py`
- 刪除：`public/panel_state.json`、`public/panel_flow.json`、`public/panel_questions.json`
- `docs/training-flow.md`、`docs/inference-flow.md`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
- `tests/panel/`（含 `browser_check.py`）
- `/public/sun/yue2_retrain/pipeline_plan.json`（加標籤，倉庫外）
