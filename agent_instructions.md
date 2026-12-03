# 五條流程

符號：`y` 是歌詞和 style，`s` 是 ABC，`c` 是官方語義碼，`c'` 是 v9 語義碼，`z` 是 25 Hz × 64 的聲學 latent。語義碼在語言模型裡從 151853 起，一共 32768 個。

## 1. 原來的訓練

```
真實錄音
   |
   +----------------------+----------------------+
   |                      |                      |
   v                      v                      v
官方語義 tokenizer      SheetSage2            VAE 編碼器
（沒有公開）               |                      |
   |                      v                      v
   v                   ABC 樂譜 s             latent z
官方語義碼 c

歌詞和 style y --------+
                       |
                       v
              自回歸 LM（看不到 z）
              要預測的是 s 和 c
                       |
                       v
              NAR（看完整的 y、s、c，以及加噪的 z）
              要預測的是從噪聲走回 z 的速度
                       |
                       v
              損失 = 0.25 × 自回歸交叉熵 + flow matching
```

## 2. 原來的推理

```
有外部 ABC 時

歌詞和 style y ----+
                   |
ABC 樂譜 s --------+
                   |
                   v
              自回歸 LM
                   |
                   v
              官方語義碼 c
                   |
                   v
              NAR，32 步，條件是 y、s、c
                   |
                   v
              latent z
                   |
                   v
              VAE 解碼器
                   |
                   v
              48 kHz 立體聲音頻


沒有外部 ABC 時，同一條鏈的開頭改成：

歌詞和 style y
        |
        v
   自回歸 LM 先寫出 s，再寫出 c
        |
        v
      （後面的 NAR → z → VAE 不變）
```

## 3. 開源 v9 對應原來的哪幾格

```
音頻
  |
  v
【v9 頭】-------------------- 對應第 1 圖的「官方語義 tokenizer」
  |                          對應第 2 圖裡由音頻回收 c 的那一格
  v
新語義碼 c'

c'
  |
  v
【NAR + nar_lora_joint_v9】-- 對應第 2 圖的 NAR
  |                          LoRA 改的是 NAR 注意力、vae2llm、llm2vae
  v
latent z
  |
  v
VAE 解碼器 ------------------- 這一格沿用原來的，不換

不換的還有：歌詞、style、SheetSage 的 ABC、自回歸裡寫 ABC 的那一段。
v9 的編號不能填進凍結的原 NAR。
```

## 4. 新的訓練

```
階段 A，用老師做合成監督

歌詞和 style y ----+
                   |
SheetSage ABC s ---+
                   |
                   v
            原來的 YuE2-3B
            自回歸 LM → 原 NAR → VAE
                   |
                   v
               生成音頻
                   |
                   v
                 v9 頭
                   |
                   v
               新語義碼 c'

y 和 s 作為條件，c' 作為目標
                   |
                   v
              新的自回歸 LM
              只監督 c'，y 和 s 的位置不計損失
              解碼權重先不動


階段 B，自家數據接上同一個新 LM

自家錄音 ------+-------> v9 頭 -------> c'
               |
               +-------> SheetSage2 --> s
歌詞和 style y
               |
               v
        新的自回歸 LM 繼續訓
        條件仍是 y + s，目標仍是 c'
```

## 5. 新的完整推理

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
              NAR + nar_lora_joint_v9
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

以後若新的 LM 也學會自己寫 ABC，第 5 圖的外部 ABC 可以拿掉，改成和第 2 圖一樣先寫 `s` 再寫 `c'`。聽的時候仍然走 v9 LoRA，不走原來的 NAR。

本次沒有更新任何文件。
