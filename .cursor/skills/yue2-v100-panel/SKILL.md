---
name: yue2-v100-panel
description: >-
  Updates the YuE2 status panel (V100 fleet and H200 box) in public/panelapp/.
  Use when changing the panel layout, task buttons, markdown replies, git sync
  view, job start/stop/rerun, the H200 training monitor, or any panel web UI.
---

# YuE2 V100 面板

## 代碼在哪

入口檔 `public/v100_panel.py` 只有幾行，名稱不能改（啟動腳本、診斷、`stop_panel_tunnels.ps1` 都按這個名字找）。真正的代碼在 `public/panelapp/`：

| 文件 | 管什麼 |
|---|---|
| `config.py` | 路徑、兩個任務表 `JOBS`、共用狀態（`CURRENT`、各種 `*_COMMAND`、`STATE`） |
| `system.py` | git 摘要（快取 2 秒）、`ps` 快照（快取 1.5 秒）、nvidia-smi（快取 2 秒） |
| `logs.py` | 日誌列表、讀日誌、上傳日誌到 OBS |
| `machines.py` | 機器清單、OBS 快照、每台的顯示記錄 |
| `gpuview.py` | GPU 行和每張 GPU 的進度條 HTML |
| `progress.py` | 轉譜、語義、批量推理的進度計數 |
| `procs.py` | 進程查找、殺進程、跑任務、git 更新後重啟 |
| `fleet.py` | 本機快照、全機器視圖、遠端命令的記帳 |
| `jobs.py` | 啟動、停止、重跑、廣播到各台、OBS 命令的執行、發佈本機狀態的迴圈 |
| `diag.py` | 診斷按鈕 |
| `content.py` | 回答（Markdown、快取）、Git 同步步驟、代碼樹 |
| `h200.py` | H200 訓練監控；訓練清單來自 `pipeline_plan.json`，數字來自每個 `progress_<name>.json` 的 `metrics` |
| `views.py` | 任務卡 |
| `status.py` | `/api/status` |
| `server.py` | HTTP、頁面、路由、主迴圈 |
| `static/panel.html、panel.css、panel.js` | 頁面。不再是 Python 字串，可以直接改 |

模組之間用 `from . import machines` 這樣的整個模組引用，呼叫寫 `machines.remote_snapshots()`。測試時把函數換掉要換在被呼叫的模組上。共用的字典（`CURRENT` 等）只原地修改，不要重新賦值。需要重新賦值的值放進 `config.STATE`。

測試：`tests/panel/`（`pytest tests/panel`），不需要 GPU。改完面板先跑它，再用假資料開一次瀏覽器看。

輪詢 `/api/status` 只更新活動區塊，不要因為 git HEAD 變了就 `location.reload()`。`/api/status` 要保持小：回答不放進去（只有 `reply_stamp`，歷史走 `/api/replies` 和 `/api/reply/<n>`），代碼樹和工作日誌只在跟頁面手上的標記（`?tree=`、`?wl=`）不同時才附上。狀態裡的 nan 要寫成 null，不能把 `NaN` 放進 JSON，瀏覽器會當成無效資料。

## 版面

- 頂端標題固定成一行，修訂號放在標題旁邊。Git 同步的 8 個步驟方塊在標題欄靠右。
- 版面左右各一欄，每一欄自己上下分。左欄是任務、推理，以及推理下面的自家數據對照。自家數據表按音頻和 prompt 列。prompt 指風格或歌詞。音頻加歌詞同時在的是 94 萬 parquet 的 938,761 列，以及 suno_134w 的 1,345,137 列。v210 和 94 萬是同一批，不要另加。suno_10w 是純音樂，有音頻和風格、沒有歌詞。240 萬 ABC 和 v9 提取在任務欄左側自己的一頁「提取 ABC 和 v9」，不放進批量推理。任務 id 是 `lisi_abc_v9`，勾機器後分給清單裡的機器。每台寫 `/cache/yue2_lisi_240w_abc_v9`，底下是 abc 和 token。audio、prompt、latent 不另寫。每台每個數據集一份 machine_N.jsonl，結束時合成該數據集的 jsonl。權重讀 `/cache/yue2_files`。提取進行時，右邊每台服務器每張 GPU 的進度條改顯示這台 240 萬的完成數，不顯示 5 萬首生成。卡數是 nvidia-smi 看到的張數，最多 8。提取頁的「安裝缺包」把 mir_eval、pretty_midi、mido、soundfile 裝進每台的 PyTorch-2.0.0。不要裝 SheetSage2 的 requirements.txt，那會把 torch 換成 2.8。指令框裡的 pip 不是這個環境。順序是 94 萬、suno_134w、suno_10w。網頁 64 卡命令 `bash public/run_lisi_abc_v9_web.sh` 先留著，目前資源收回，不要把它當成現在的啟動方式。右欄是服務器和本輪回答、重訓對照、代碼樹、診斷、H200。折疊後那一塊縮成標題，高度交回同一欄的另一塊，不要留半頁空白。任務、服務器、推理各有「展開」。展開只把那一塊加高到約一頁，不蓋住下面的區塊。整頁用視窗最右邊的捲軸往下看，右下角的回答區不要再自己出一條捲軸。對聽輸出選的不是本機時，不顯示「打開這個輸出的對聽」。任務卡、rank-8 LoRA 和最後 8 層的表單都用同一種藍底包著。任務欄裡 YuE2 訓練在六台批量推理上面。批量推理的進度條在任務卡的「生成進度」下面，左邊不再單獨放進度區塊。右上角標題左邊有 `website_pic.png`。右邊標題是服務器。對聽是獨立頁 `/train-listen`，不嵌在任務欄。每台第一行是 `主機:端口 名稱 任務`，例如批量轉譜中、複製s3文件中。不寫 `ssh://`，也不再單獨寫「日誌」。第二行左邊是快捷按鈕，閒置時放一個不能按的「閒置中」，右邊是日誌圖標和日期。下面左邊是直排 8 行 GPU，右邊是日誌內容。任務開始後，該台日誌自動打開這次的記錄。
- Git 同步步驟是標題欄右側一排 8 個不同顏色的方塊，左邊寫「同步：」，方塊只寫簡稱。左邊區塊標題是代碼樹，樹在同步狀態下面，高度 320px。
- 伺服器清單只在 `public/v100_servers.json`。同步、設機器編號、開關面板都讀這份，不要在腳本裡再寫一份主機表。說明在 `docs/v100_servers.md`。代碼同步先在公司電腦做一次 git pull，再推到清單裡的每一台。
- 本輪回答用 Markdown 畫出來，包含標題、`**粗體**`、行內程式碼、程式碼區塊、無序和有序清單、引用、連結，以及表格。表格要有框線，太寬時在回答區裡橫向捲動。回答日期旁邊有複製按鈕，複製的是這則 Markdown 原文，不是畫出來的 HTML。
- 日誌和回答的時間用同一種選單。上一則、下一則、回到最新一則都用圖標，高度和日期選單一樣。複製後的「已複製 N 字」跟複製按鈕同一行。
- 每台服務器的日誌在該台 GPU 右邊，並且佔比較寬的一欄。上一則、下一則、最新任務日誌、複製完整日誌用圖標，日期仍是選單。畫面只顯示最後 200 行。複製時讀完整檔；超過 10000 行就彈出視窗，可以下載檔案，也可以關閉不下載。
- 舊的內嵌對聽播放器、選擇題、推理和訓練兩條流程已經刪除（`panel_state.json`、`panel_flow.json`、`panel_questions.json` 也已刪），不要加回主頁。Suno 驗證在 `/suno-check`（音頻在 `<data>/yue2_listen/suno_check/`）。聽音頻用 `/listen`：波形可點、可拖，白線跟著播放，可改成頻譜或按長度對齊。重訓匯報用 `/review`。曲線、參數和 `REPORT.md` 在 `public/review/`。mp3 不進 git，解壓到這台機器的 `<data>/yue2_review/`（V100 是 `/cache/yue2_review/`）。壓縮檔在 H200 的 `/public/sunchoi/yue2_review_pack.zip`。
- 轉譜進程還在時，就算面板重開過，也要把該任務顯示成正在進行，不要再給出執行按鈕。

## 任務

- 可執行的任務都要有「執行」和「重跑」。正在跑的任務要有「殺死進程」和「重跑」。這兩個快捷按鈕放在右邊該台服務器的標題上，不放在任務欄。
- 一次只跑一個任務。殺死進程要殺掉整個行程群組，包含它拉起的子行程。重跑是先殺再啟動同一個任務。
- 5 萬首生成（`retrain_50k`）：任務卡上「這次用」勾選哪些機器。全勾時機器編號是它在 `public/v100_servers.json` 的順序，`shards` 是 6。只勾一部分時，勾選的機器按清單順序重編 0..n-1，`shards` 是勾選數，沒勾的不跑。單台快捷「執行」仍用它在完整清單裡的編號。重跑只是停掉再開始，**不刪資料**（不再傳 `--fresh`）。總數從 `/cache/yue2_retrain/shard.txt` 第二行的 `mine=`+`kept=` 讀。機器列顯示可用內存和生成進程的 RSS（`system.memory_info`）。
- 「上傳到 OBS」對清單裡每一台送 `yue2_retrain.py --upload-only --machine <清單編號>`。日誌和別的任務一樣，出現在該台的日誌區。
- 「收集已完成 id」讓每台把 `/cache/yue2_retrain/audio` 裡 `.ok` 的檔名放到 OBS，面板合成一份可複製的清單。使用者自己貼進 `public/retrain_done_ids.txt`。id 清單不放進 `/api/status`。
- YuE2 訓練在任務區，標題就叫 YuE2 訓練。收集 id 在批量推理那一塊裡面。預設是正式、10 輪、8 張卡全選、songs/step 64、micro-batch 4、holdout 500、eval every 500、save every 500、codec lr 8e-5、warmup 500。推理區打開時已填入 `public/listen_fixed/` 的 wsb_000、wsb_001、wsb_002，三首都在。預設是每個選定的權重組合各抽一個隨機 seed，只換抽碼，樂譜仍共用。選「固定全部 seed」才回到歌上的那一個數字。abc 空著時仍用 cot=full 現寫樂譜。`llm-suno12w/20261210_v4_copy_1` 裡每個 `adapter_step*.pt` 都出現在 LORA 的 step 欄，名稱 suno12w，掛在合併 L2 上。不自動加入右邊的組合。欄位同時寫中文和英文：server、mode、base model、output、epochs、rank、alpha、lr、codec lr、max length、songs/step、micro-batch、eval every、warmup、save best。輸出路徑可以改，但必須在 `yue2_ckpts` 裡面，不能指到基模目錄。沒改過的路徑帶啟動時間，形如 `full-YYYYMMDD-HHMMSS`。勾選的卡是同一次訓練：每張卡一個行程組，每步把 songs/step 按卡分下去，一張卡再按 micro-batch 捆成一次前向，梯度加總，只寫一份權重。曲線有刻度、網格和 step，滑鼠停在線或點上會顯示該 step 的數值。除了 loss 還畫 grad norm、learning rate、step time、labelled tokens，以及留出分段。已完成的短試不留在進度上，還沒完成的也只留最新的一份進度和它的曲線。任務區不放「複製目前日誌」，那個按鈕留在每台服務器的日誌和完成視窗。訓練日誌最上面是這次的啟動指令和全部參數。每步另有一行和舊網頁任務相同的 `throughput per GPU (TFLOP/s/GPU)`。訓練區的時間選單會換成那次的進度、曲線和權重，不是一直停在最新一次。基模選單裡除了原版和合併 L2，還有每次訓練存下的 step 權重。選中一個 step 就標成續訓工作，把那次的參數填上並鎖住，開始按鈕改成從該 step 續訓。輸出路徑旁可以改成最新時間，或沿用舊目錄；舊目錄裡若還有更高的 step，會提示可能蓋掉。Adam 動量不在權重裡，續訓後重新累積。推理可多選 GPU。一段是一首歌配一個權重（基模或某個 step），段數少於勾選的卡時多的卡空著。幾首和 prompt id 可填。對聽是獨立頁 `/train-listen`，不嵌在任務欄。每首歌基模在最上，step 由小到大。訓練曲線一行兩張，高度都是 220px。標題在圖外，色點和最新數值畫在圖內上方。滑鼠移過時只留一個白點，畫下一點之前先清掉上一點。曲線上方寫這次訓練記下的基模路徑。推理在左欄下方，寬度和任務一樣。選權重在加入按鈕左邊是五欄等寬：基模、基模 STEP、LORA、LORA STEP、DECODER。按鈕文字是加入。基模 STEP 列這份基模的存檔，LORA STEP 列所選 LoRA 的存檔。訓練紀錄寫了 llm-v9code-l2-merged，或沒寫路徑，選合併 L2 時該 LoRA 可以點。中間有「加入組合」。lora 列出這台的 adapter。只有訓練基模和目前選的基模相同才能點，其餘置灰。不用 LoRA 時 step 是「只用基模」。點一個 LoRA 後 step 停在最大的一步。點基模時 decoder 回到 v9。長名稱滑鼠停上去看全名。欄位標題的底色和選中列的底色要分開。本輪選擇沒選時，「還沒有組合」是置灰並且置中。右邊的組合可以刪。清單跟所選服務器走。推理上方是服務器及輸出路徑並排。對聽輸出另有服務器及輸出資料夾並排，進度跟所選資料夾走。遠端生成完成後可同步到本機 /cache 再對聽。填畫面時不要讓推理區塊的錯誤擋掉各台日誌。同步代碼到華北一先選哪台跑日誌。指令框記住 cd，並可一鍵回到 YuE2。合併 L2 就是 `llm-v9code-l2-merged`，清單裡只留一顆。推理區沒有 a b c 那一排。歌曲 seed 可以固定成同一個，或每首各抽一個隨機數，用「自動填充」寫進每一首。本輪選擇沒選時就顯示置中的「還沒有組合」。任務和服務器的標題列有倒三角，收起時卡片縮成標題，展開時內容填滿那一格。推理進度每個 GPU 一行。對聽頁每條軌的標題欄固定 280px。輸出在 `<data>/yue2_inference_outputs/` 下面，路徑可改，最新時間按鈕換時間後綴。對聽用輸出資料夾選單打開 `/infer-listen`。自訂輸入是 prompt（風格描述，可以是一句話）加歌詞，讀 `<data>/test_prompts/*.json` 的 prompt 或 tags、lyrics、seed。樂譜用合併 L2 先寫。對聽進度在推理區塊裡。對聽頁播放區保持原樣。整頁右邊另有一欄，每首歌的歌詞上下排成一列，一行歌詞一行，這一欄可以捲動。頁首有藍色「批量下載全部 mp3」，推理 `/infer-listen`、訓練 `/train-listen`、`/listen`、`/abc`、`/suno-check` 只要已經有 mp3 就會出現。提取時右邊每張 GPU 同時寫完成數、這卡總數和百分比，例如 `GPU 0　提取 6 / 10　60.0%`。本機啟動前去掉 `LD_LIBRARY_PATH` 裡的 `/usr/local/cuda/compat`。雲道多機用 `public/run_yue2_train_web.sh`。動態庫路徑和 `torchrun --nnodes --node_rank --nproc_per_node` 跟 `public/old_scripts/train_0831_v2_4b_roma.sh` 一樣，不進 muse，也不進本機的 PyTorch-2.0.0。若 `/home/ma-user/modelarts/lib` 被抄成檔案，啟動時先刪掉再建成目錄。
- V100 每台日誌下方有指令框。在該台倉庫目錄用 bash 跑多行指令，輸出進該台日誌。一次一台只跑一個任務（上傳、生成、指令互斥）。H200 面板沒有這個框。
- 已完成的任務卡收起。新任務一開始，把已完成的任務卡收起。
- 正在跑的細節寫在生成任務卡的「生成進度」那一行，不要把整份日誌塞進任務卡，也不要在任務角標寫「正在跑」。左邊不要再加回「進度」區塊。
- Git 更新時先彈出「正在更新代碼，請等待更新完成」，這時不要重整按鈕。同步狀態變成已完成後，才改成可以按「重整畫面」。任務結束時彈出視窗，帶「複製目前日誌」。兩個視窗都要蓋住畫面並置中。完成視窗的標題用任務名稱。
- 有任務在跑時，不要因為 git 更新而重啟面板。不要叫使用者在任務進行中對面板按 Ctrl+C。

## 程式

- 面板綁 `127.0.0.1:8765`。網頁圖標是 `public/website_pic.png`。日誌在 `/cache/yue2_panel/logs`。
- 面板上只有兩個任務：`copy_yue2_files`（只留給「全部複製 yue2_files」按鈕，沒有任務卡）和 `retrain_50k`，定義在 `config.JOBS`。分批轉譜（`sheetsage_12w`）和語義與 latent（`semantic_12w`）已完成，2026-12-07 從面板刪掉，對應的路由回 404。H200 面板沒有任務按鈕，訓練由 `public/h200_pipeline.py` 管。
- H200 訓練監控：`h200_llm_train.py` 把 `step、total、epoch、loss、skipped、step_s、base、latest、best、epoch_holdout、done` 寫進 `progress_<run>.json` 的 `metrics`；面板只讀這些數字。沒有 `metrics` 的舊訓練退回去解析訓練日誌。每個 run 的中文名在 `pipeline_plan.json` 的 `label`，對照說明在 `reference_text`。剩餘時間 = 剩餘步數乘以 `step_s`（這個平均已含評估時間，不要再另加）。11.6 萬首轉 ABC 和 v9 的進度在同一個 H200 區塊最上方：每張卡一行，數字來自 `suno_12w/logs_abc_v9/groupN.log`，ABC 和 v9 的總數是目錄裡的檔案數，剩餘時間用最近每首秒數。
- 每張 GPU 佔兩行。利用率、顯存和 GPU 名稱的兩行使用同一行高，上下對齊。名稱、文字、百分比條之間都是 8px。百分比條固定 200px，每一條一樣長。名稱含 `V100-` 時從那裡換行。日誌黑底的底部對齊最後一張 GPU，打開時停在最後一行。往上翻之後就留在原處，回到底部會再跟著最新內容。
- `set_machine_id.ps1`、`sync_to_linux.ps1`、`open_panel_tunnel.ps1`、`stop_panel_tunnels.ps1` 都讀 `public/v100_servers.json`。機器編號是 `node-端口`。`watch_sync_to_linux.ps1` 只留這一份。`stop_panel_tunnels.ps1` 停本機 8765 和清單上每台的面板。`open_panel_tunnel.ps1` 重開清單上每台面板，瀏覽器隧道優先連 role 為 view 的 hk-sun-dev-01。它連不上才用下一台。8765 已經開着、但連的是備用機，而下一次同步時 view 主機又能 SSH，就把舊隧道關掉並改連 34178。終端每台一行。`sync_to_linux.ps1` 推送成功後用 `-RestartOnly` 做同樣的重開，不進入狀態迴圈。連不上的機器略過，並在面板上標成未開啟，不讓同步結束不了，也不關掉已經開好的面板。清單裡 `sync` 為 false 的機器不推送、也不重開面板，除非它被選成當次主機。不要再留按端口拆開的副本腳本。
- 看各台已生成多少：診斷區的「數據報告」按鈕。請求走診斷的 OBS 通道（`diag_request.json` 帶 `mode`：`short`、`full`、`data`），每台的面板跑 `public/yue2_data_report.py` 的 `build_report`，結果回到 `diag.txt`，面板合成一份，用「複製全部」複製。舊程式的面板會回普通診斷，面板會認出來並提示。腳本也能單獨在機器上跑：`python public/yue2_data_report.py`（只讀，標準庫）。
- 每一輪完整回答追加到 `public/panel_replies.jsonl`。V100 和 H200 面板都讀這份文件，顯示在「本輪Agent回答」。狀態輪詢帶 `reply_stamp`，變了就去 `/api/replies` 重新讀，新的一則會出現在選單裡。
- H200 的清單在 `public/h200_server.json`，不進 `public/v100_servers.json`，也不寫 V100 的機器狀態。資料根目錄只能是 `/public/sunchoi`，分層是 `yue2_files`、`yue2_outputs`、`yue2_panel`。不要寫到 `/public` 的其他子目錄。它自己的面板用 `YUE2_STANDALONE=1`，只顯示這一台，並用本機密碼檔做登入。
