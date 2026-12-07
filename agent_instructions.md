已改好：每台 GPU 下多一條「內存」百分比條，生成進度條的粗度和利用率、顯存條統一成 6px。我用假資料在瀏覽器截圖確認過，條有出現、粗度一致；V100 真機沒驗證。

## 內存條
- 在每台 GPU 行下面多一行：標題「內存」、百分比、一條橫條。
- 條的深紫部分是生成進程的 RSS，淺紫部分是其他已用內存。滑鼠停在上面會顯示「已用 X / 總共 Y GB，生成進程 Z GB」。
- 進度頁的文字行不再寫內存，只剩生成數、上傳數和 ETA。
- 資料來自各台發佈的狀態，需要 V100 同步新代碼並自動重啟面板後才會出現。

## 進度條粗度
- 生成進度條原本 8px，利用率和顯存條是 6px，現在統一 6px，並加了測試防止以後再不一致。

## 測試
面板測試 41 個通過，瀏覽器檢查通過。

## 本次更新的文件
- `public/panelapp/gpuview.py`
- `public/panelapp/machines.py`
- `public/panelapp/static/panel.css`
- `tests/panel/test_status_and_page.py`
- `tests/panel/browser_check.py`
