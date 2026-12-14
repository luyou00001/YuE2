任務子頁拿掉藍底框，選中的只留一條左邊線。訓練表單也不再套「正在跑」的藍卡片。

權重改成勾選列表，一組裡兩欄並排，勾在名字旁邊。GPU 排成一行，不再每個獨佔一行。

版面改成左右各一半。左上是任務，右上是服務器，兩個都先只佔一半高，按鈕都叫「展開」，展開後佔滿那一欄。推理在左下，寬度和任務一樣。重訓對照、代碼樹、診斷、H200，還有本輪回答，都放到右下、服務器下面。

YuE2 可以用 prompt。模型吃的是一段風格描述再加歌詞，風格描述可以是一句話，不只是逗號隔開的 tag。表單上的 prompt 就是這段描述。json 裡的 `prompt` 或 `tags` 都會填進去；如果只有 `raw_prompt`，會從裡面拆出 `[Tags]` 和後面的歌詞，不會把整段包裝原文直接送進模型。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `tests/panel/browser_check.py`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
