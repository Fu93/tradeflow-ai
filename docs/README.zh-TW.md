# TradeFlow AI ｜ 多輪採購議價代理

**該接受現價，還是再壓一次價？** TradeFlow 比較各家報價、運費、最低採購量和付款條件，估算放寬交期能換到多少折扣，以及多談一輪可能失去哪些報價。採購人員決定是否下單。

[互動議價實驗室](demo/negotiation.html) · [一分鐘示範](demo/negotiation-lab.mp4) · [技術案例](NEGOTIATION_LAB.md) · [完整驗證報告](CORE_V38.md) · [English](../README.md)

![用七天交期換取降價的議價介面](screenshots/negotiation-lab.png)

## 先玩一筆訂單

在 GitHub 開啟 [negotiation.html](demo/negotiation.html)，按 **Download raw file**，下載後用瀏覽器開啟，右上角切換「繁中」。你和引擎會遇到同一組模擬供應商，離線就能比較兩條議價路徑。

| 案例 | 可以試的決定 |
|---|---|
| 交期交換 | A 標價較低，為什麼直接接受 B 的報價反而更省？試著讓 B 晚七天交貨，再比較出價。 |
| 供應商退出 | 當 A 退出時，為了買到 100 件，是否值得向 C 買足最低訂量 110 件？ |
| 清貨風險 | 在第三輪出價前直接接受現價。比較你的成本與引擎繼續壓價的結果。 |

## 驗證結果

**預測接受機率**　以 37,363 筆 eBay 買方第二次出價做時間切分驗證。基準模型使用價差和讓步幅度，加入賣家歷史後，Brier 誤差從 0.17141 降到 0.15755，相對減少 **8.09%**。改善主要來自曾出現的賣家。[驗證數據](../results/core_v38_replication.json)

**模擬採購**　Core 3.8 RC2 與 v3.4 保守策略在九種市場進行 27,000 組配對模擬。以下每組 3,000 單，每單需要 100 件。正數代表 RC2 較省。

| 市場 | 每單平均節省（美元） | 95% 區間（美元） |
|---|---:|---:|
| 一般 | +1.77 | +0.16 至 +3.37 |
| 取中點還價 | +2.28 | +0.13 至 +4.43 |
| 清貨 | −0.23 | −2.32 至 +1.85 |

清貨市場平均每單多花 0.23 美元，未達預設門檻。試點保留人工覆核。[逐市場結果](../results/core_v38_closing.json) · [發布檢查](../results/core_v38_release.json)

## 在本機重現

在專案根目錄用 Python 3.12 執行，以下三個指令只用標準函式庫。

```sh
python -m research.lab --check
python -m src.pilot demo --html review.html
python -m research.release_v38
```

第一個指令比對互動頁與引擎重新生成的結果。第二個建立一張獨立的示範覆核卡，輸出檔名須尚未存在。第三個讀取已存的研究數據並檢查門檻。若要重跑模擬，請見[重現與稽核](CORE_V38.md#重現與稽核)。

[系統架構](../ARCHITECTURE.md) · [版本研究紀錄](CORE_HISTORY.md) · [測試方式](../CONTRIBUTING.md) · [授權](../LICENSE)
