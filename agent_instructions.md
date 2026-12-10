對聽改回獨立頁面，不再嵌在任務欄裡。推理按鈕旁邊的「對聽頁」會開 `/train-listen`，並帶上目前選的那次訓練。

任務欄改到頁面左上：

- 寬度等於重訓對照加上本輪 Agent 回答，也就是左邊和中間兩欄加起來。右邊服務器維持原位、維持整頁高。
- 高度先等於目前的本輪 Agent 回答。重訓對照、Git、進度在它下面的左欄；本輪回答在它下面的中欄。
- 標題上的「放大高度」把任務欄拉到這兩欄的整頁高，方便看完整訓練曲線和其他任務。再按一次「收回高度」回到原來的一半。右邊服務器不會被蓋住。

正在跑的訓練不用停。這次只改頁面，拉代碼後重整瀏覽器就會看到。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
