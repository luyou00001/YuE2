# 新基模的三條流程

符號和前面相同：`y` 是歌詞和 style，`s` 是 ABC，`c'` 是 v9 語義碼，`z0` 是這條音頻自己的 VAE latent。解碼器指套上 `nar_lora_joint_v9` 之後再續訓的 NAR。

## 1. 新的基模訓練

```
歌詞和 style y ----+
                   |
SheetSage ABC s ---+
                   |
                   v
            原來的 YuE2-3B
            自回歸 → 原 NAR → VAE 解碼
                   |
                   v
               生成音頻
              /        \
             v          v
          v9 頭      VAE 編碼器
             |          |
             v          v
           語義碼 c'   latent z0

第一段，只續訓解碼器
y、s、c' 都是條件，目標是 z0
                   |
                   v
     NAR + v9 LoRA  --flow matching-->  z0
     VAE 凍結，自回歸凍結

第二段，訓練新的自回歸
y + s 是條件，c' 是目標
                   |
                   v
            新的自回歸 LM  ----->  c'
     解碼器這一段先不動

聽的時候用第二段的 LM，接第一段續訓過的解碼器，再接原來的 VAE。
```

## 2. 新基模用自家數據的預訓練

```
自家錄音
   |                 \
   v                  v
 v9 頭            SheetSage2
   |                  |
   v                  v
 語義碼 c'         ABC 樂譜 s

自家錄音
   |
   v
 VAE 編碼器
   |
   v
 latent z0

歌詞和 style y ----+
                   |
        s ---------+-------> 新的自回歸 LM -----> 預測 c'
                   |
        c' --------+-------> 續訓過的 NAR+v9 LoRA --flow matching--> z0
                   |
                   v
            同一套新基模繼續更新
            自回歸損失只算 c'
            解碼損失只算 z0
            VAE 仍然凍結
```

## 3. 新的推理

```
歌詞和 style y ----+
                   |
ABC 樂譜 s --------+
                   |
                   v
            新的自回歸 LM
                   |
                   v
              v9 語義碼 c'
                   |
                   v
         續訓過的 NAR + v9 LoRA
                   |
                   v
              latent z
                   |
                   v
              VAE 解碼器
                   |
                   v
           48 kHz 立體聲音頻
```

以後新的 LM 學會自己寫 ABC 時，推理的外部 `s` 拿掉，改由自回歸先寫 `s` 再寫 `c'`。解碼仍然走續訓過的 v9 LoRA。

本次沒有更新任何文件。
