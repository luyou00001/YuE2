a、b、c 沒有放在同一批歌上比過。

圖上三條（init 0 不算）：

- a：開源 YuE2 出自己的碼，再用 YuE2 自己的 decoder。
- b：開源 YuE2 出自己的碼，再用開源 v9 decoder。
- c：H200 上約 1 萬首自蒸餾的 L2 出碼，再用開源 v9 decoder。

H200 的 Suno 驗證頁每首 4 條，順序是 `suno`、`suno_v9`、`base_v9`、`l2_v9`。

- 第一條是 Suno 原曲，對。
- 第二條不是 a、b、c。它把這首 Suno 原曲已經蒸好的 v9 碼，再用 v9 decoder 解回來，LM 沒有參與。
- 第三條 `base_v9` 是 b：開源模型重抽語意碼，v9 decoder 出 wav。
- 第四條 `l2_v9` 是 c：L2（`llm-v9code-l2` 的 adapter）重抽語意碼，同一個 v9 decoder。

a 不在這一頁。開源碼加開源 decoder 在另一份聽音集的 `base` 軌，那是當初生成時存下來的音頻，歌也不是 Suno 驗證這 6 首。所以 b 和 c 比過，a 沒有跟它們用同一首歌比過。

本次沒有更新任何文件。
