# TradeFlow AI ｜ 多輪採購議價代理

買方需要 100 件貨物，最多能出價三次。供應商可能還價、退出，原本最便宜的報價也會到期。TradeFlow 把每一次出價視為採購決策，同時計算運費、最低採購量、付款日、交期與失去備援的風險。

[互動議價實驗室](demo/negotiation.html) · [一分鐘示範](demo/negotiation-lab.mp4) · [技術案例](NEGOTIATION_LAB.md) · [完整驗證報告](CORE_V38.md) · [English](../README.md)

![用七天交期換取降價的議價介面](screenshots/negotiation-lab.png)

## 先玩一筆訂單

在 GitHub 開啟 [negotiation.html](demo/negotiation.html)，按 **Download raw file**，下載後用瀏覽器開啟，右上角切換「繁中」。檔案內含 Python 引擎預先計算的分支，可離線操作，無須登入或 API 金鑰。

| 案例 | 可以試的決定 |
|---|---|
| 交期交換 | A 標價較低，為什麼直接接受 B 的報價反而更省？試著讓 B 晚七天交貨，再比較出價。 |
| 供應商退出 | 當 A 退出時，為了買到 100 件，是否值得向 C 買足最低訂量 110 件？ |
| 清貨風險 | 在第三輪出價前直接接受現價。比較你的成本與引擎繼續壓價的結果。 |

每筆訂單的雙方使用相同的模擬供應商與隨機抽樣。三個案例特別挑選來展示決策差異，包含一次引擎失誤。

## 怎麼驗證

- **真實議價紀錄。** 以 37,363 筆 eBay 第二次出價驗證，加入賣家歷史後，接受機率的 Brier 誤差相對降低 8.09%。增益主要集中在曾出現的賣家。[驗證數據](../results/core_v38_replication.json)
- **採購模擬。** 九種市場共 27,000 組配對情境。一般市場每單平均比 v3.4 保守策略少花 1.77 美元，清貨市場則多花 0.23 美元。一般市場最差的 5% 訂單平均多花 78.45 美元。[逐市場結果](../results/core_v38_closing.json)
- **發布判斷。** 清貨市場未達預設門檻。Core 3.8 RC2 試點目前只提供人工覆核，無自動發信或下單功能。尚無實際工廠採購節省的驗證。[發布檢查](../results/core_v38_release.json)

## 在本機重現

在專案根目錄用 Python 3.12 執行，以下三個指令只用標準函式庫。

```sh
python -m research.lab --check
python -m src.pilot demo --html review.html
python -m research.release_v38
```

第一個指令比對互動頁與引擎重新生成的結果。第二個建立一張獨立的示範覆核卡，輸出檔名須尚未存在。第三個讀取已存的研究數據並檢查門檻。若要重跑模擬，請見[重現與稽核](CORE_V38.md#重現與稽核)。

[系統架構](../ARCHITECTURE.md) · [版本研究紀錄](CORE_HISTORY.md) · [測試方式](../CONTRIBUTING.md) · [授權](../LICENSE)
