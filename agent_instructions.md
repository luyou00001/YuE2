對聽頁左上角加了和主面板一樣的圖，/listen、/infer-listen、/train-listen 都會看到。

llm-full-v100 是 rank-8 LoRA，12 萬那次是從合併 L2（llm-v9code-l2-merged）練的。之前選合併 L2 卻點不了它，是因為程式只在訓練紀錄的路徑裡看到字面 llm-v9code-l2-merged 才放行。紀錄沒寫路徑，或寫成另一份目錄拷貝，就會被置灰。現在同一目錄、路徑裡帶這個名字、或紀錄根本沒寫路徑，選合併 L2 都可以點。滑鼠停在那一列上會看到它記下的基模路徑。

加入按鈕左邊改成五欄，寬度一樣：基模、基模 STEP、LORA、LORA STEP、DECODER。英文標題是大寫。基模 STEP 列這份基模本身，以及從它合併出來的存檔。LORA STEP 列所選 LoRA 的 adapter step，預設停在最大的一步。按鈕改成「加入」，單行。

本次更新的文件：
- `public/panelapp/listen.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/progress.py`
- `public/panelapp/jobs.py`
- `tests/panel/test_train_button.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
