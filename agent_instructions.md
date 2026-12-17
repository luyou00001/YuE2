## 輸出格式

根目錄是各台的 `/cache/yue2_lisi_abc_v9`。三個數據集各一個文件夾，行號各自從 0 算，所以 `batch_00000` 不會跨數據集重疊。

實際名字是：

- `canonical_94w`
- `suno_134w`
- `suno_10w`

每個底下是 `abc` 和 `v9`，不是 `token`。

```
/cache/yue2_lisi_abc_v9/canonical_94w/abc/batch_00000/batch_00000/0000000_<id>.abc
/cache/yue2_lisi_abc_v9/canonical_94w/v9/batch_00000/batch_00000/0000000_<id>.sem.npy
```

外層 `batch_00000` 每 10000 行進一位，五位數。內層 `batch_00000` 每 100 行進一位，也是五位數。檔名前面的七位數是該數據集自己的行號。

本次沒有更新任何文件。
