# TradeFlow Core v3.8 RC2 ｜ 採購決策試點

Core 3.8 RC2 讀取已確認的報價，比較立即採購與繼續議價的預期成本，並記錄買方的選擇和後續結果。試點在本機執行，訊息發送與下單由採購人員處理。

[上一輪能力驗證](CORE_V37_VALIDATION.md) · [各輪事前設計](CORE_V38_PROTOCOL.md) · [發布判定 JSON](../results/core_v38_release.json) · [固定示範輸入](../data/eval/core_v38_demo.json)

## 一分鐘試用

在解壓縮的專案根目錄使用 Python 3.12，以下指令只用標準函式庫。HTML 路徑須尚未存在。

```sh
python -m src.pilot demo --html review.html
python -m research.release_v38
```

開啟 review.html 查看模擬訂單。立即接受 B 的現價每件 9.76 美元，100 件加固定費用 14 美元，共 990 美元。建議向 C 出價 8.50 美元，必須在第 7 天付款、第 14 天收貨。若被接受，加上 1.96 美元資金成本共 851.96 美元。模型只估計 43.5% 的立即接受率。**把拒絕、後續還價與備援路徑算進去，預估成本為 930.01 美元。** 示範與正式試點紀錄分開。

## 什麼情況下有優勢

RC2 在同一供應商兩次還價後，額外辨認停滯、取中點及兩輪讓步幅度，決定是否保留現價。使用當下可見的價格、時限、條件與備援，按預期總成本及退出代價排序。一次決定下一步，最多三次正式還價，每次收到新回覆後重算。不讀取模擬對手底價。價格選項為離散集合，規劃採有限步前瞻。

[新種子測試](../results/core_v38_closing.json)以 v3.4 保守交換為基準。每種市場 12 組 × 250 單、每單需求 100 件、三家供應商。九種情境合計 27,000 組配對，比較同一訂單與對手下的結果。市場變體共用初始抽樣，不合併估計。正數為 RC2 少花的美元，包含採購、固定費用、資金及約定交期超標成本。以 12 組配對平均作 t 區間，未校正多重比較。「最差 5%」為差額最差 150 單的平均。

| 市場 | 每單平均節省 | 約 95% 區間 | 每次退出加計 $75 後 | 最差 5% |
|---|---:|---:|---:|---:|
| 一般 | 1.77 | 0.16 至 3.37 | 2.29 | −78.45 |
| 堅持底價 | 1.05 | −0.30 至 2.39 | 1.80 | −97.83 |
| 清貨 | **−0.23** | **−2.32 至 1.85** | **−0.38** | **−144.28** |
| 耐心等待 | 1.75 | 0.70 至 2.79 | 1.77 | −73.84 |
| 取中點 | 2.28 | 0.13 至 4.43 | 1.70 | −118.23 |
| 有效期減一時段 | 0.18 | −0.84 至 1.20 | 0.28 | −72.91 |
| 交換沒有價值 | 2.03 | 0.62 至 3.44 | 2.60 | −82.68 |
| 還價取整 | 2.18 | −0.17 至 4.54 | 1.56 | −123.61 |
| 交換價值減半 | 2.06 | 0.61 至 3.51 | 2.78 | −79.92 |

一般市場總成本從 937.65 降到 935.88 美元，約 0.19%。389 單較省，2,322 單相同，289 單較貴。加計退出代價的區間為 0.48 至 4.10 美元。約定交期超標由 43.67% 升至 43.87%，至少一家退出減少 0.60 個百分點，收貨前付款增加 0.07 個百分點，使用備援由 8.23% 降到 7.93%。交期超標指報價約定超過採購目標，無法預測實際履約。九個市場均未出現新延後交貨條件導致交期超標的成交。原條件仍可能已超過目標。

**發布門檻**　規則要求一般市場兩個效益區間下界都大於零，各壓力市場的兩種平均節省都非負。清貨市場兩項平均均低於門檻，因此 RC2 維持人工覆核。所有市場的三項風險增幅點估計皆未超過 1 個百分點，但五個市場有至少一項區間上界超過此值。

### 策略比較與效能

- [初版壓力測試](../results/core_v38_stress.json)使用另外 21,000 組配對，清貨與取中點每單分別多花 24.79、26.88 美元。事後另用種子 3895 查到，兩輪還價後繼續壓價可能失去好的現價。改用種子 3896–3897 訓練最後一輪模型。上表採新種子 3901–3912，沒有再用上表結果調參。同一批新配對中，RC2 比初版在清貨、取中點各省 23.36、26.06 美元，一般市場則多花 0.44 美元。
- [初版詢價實驗](../results/core_v38_procurement.json)比較 v3.4、v3.7、v3.8 初版及加一次有條件的增量詢價。一般組 6,000 單僅問 378 次，計費後相對於同版不問，每單多省 0.04 美元，區間 −0.14 至 0.22。若答覆與真偏好相反，每單多花 1.65 美元。試點不啟用這個功能。
- [RC2 回放舊配對](../results/core_v38_replay.json)中，一般低費用詢價環境比 v3.7 每單**多花 1.90 美元**，區間 0.50 至 3.30。反向回答環境則少花 5.23 美元。改變詢價回答不會改變 RC2 的路徑。這組回放比較兩個版本在不同詢價環境下的表現。
- 使用種子 3861 的 500 單逐步轉成覆核輸入。932 個有報價的位置逐一比對供應商、價格、動作、條件及合約成本，無差異。另 44 個無報價的位置核對為備援，未交給試點。該機器覆核運算中位數 2.50 ms，p95 為 9.62 ms，未計讀庫、歷史校準、寫檔及啟動。這些輸入是從模擬紀錄重建，吞吐量及線上延遲尚待量測。

## eBay 第二次出價的接受機率

使用 Backus、Blake、Larsen、Tadelis（2020）[論文](https://doi.org/10.1093/qje/qjaa003)的 [NBER Best Offer 匿名資料](https://www.nber.org/research/data/best-offer-sequential-bargaining)。目標為預測 eBay 買方第二次出價會否立刻被接受。到期、售予他人、拒絕及再次還價都計為未接受。與只用價差和讓步幅度的統計表對比。Brier 為預測機率與 0/1 結果的均方差，越低越好。

- [第三區塊](../results/core_v38_field.json)的 39,352 筆測試中，直接加上收縮後的賣方平均偏差，Brier 從 0.17370 降至 0.16216，但十組加權絕對校準誤差由 0.01584 惡化至 0.02148。因此另測邏輯斯模型的賣方隨機截距，資料少時向同市場平均收縮。
- [第四區塊獨立複驗](../results/core_v38_replication.json)使用 28,106 筆早期交易訓練，37,672 筆後期交易排除 237 筆重複刊登及 72 筆支持度不足，留下 6,511 位賣家的 37,363 筆，符合時間與刊登限制後覆蓋率 99.81%。Brier 從 0.17141 降至 0.15755，相對減少 **8.09%**。按賣方群聚的配對改善 95% 區間為 0.01045 至 0.01727，十組校準誤差從 0.01193 降至 0.01102。
- 29,718 筆見過賣家的樣本，平均改善 0.01742。7,645 筆新賣家改善 0.00003，區間跨零。預測增益主要集中在有歷史的賣家。

每次只評估指定壓縮區塊新出現的議價串。買方初價、賣方還價、買方第二次出價須依時序且可精確表示到分。第二次出價在 2012-12-30 前列為訓練，首次出價自 2013-01-01 起列為測試。僅有出價時間與最終標記，無法完全驗明當時結果入庫時間。區塊可能截斷，同一平台與賣家組成限制外推。歷史研究只發布彙總結果。採購引擎使用獨立的模擬訓練資料。原資料使用依 NBER 與作者條款，商業使用應另核對授權。

## 本機試點操作

適用單一受信任操作人員。請使用受保護的本機資料夾，限制權限並加密磁碟。試點不提供多人權限、加密日誌、防竄改簽章或自動刪除。stdout、HTML、輸入及 SQLite 可能包含價格與交易資訊。不要將真實資料放入版本庫，案例代號使用不含身分的英數字、底線或連字號。

```sh
umask 077
mkdir -p private-pilot/v38
python -m src.pilot --folder private-pilot/v38 review case-001 private-pilot/plan.json desk.db --html private-pilot/first.html
python -m src.pilot --folder private-pilot/v38 resolve case-001 private-pilot/actual.json
python -m src.pilot --folder private-pilot/v38 summary
```

1. 先於既有工作台核對原始訊息並確認報價。以範例中的 **plan 物件** 為格式，另存真實交易檔。替換工作台交易 ID、全部已確認報價的供應商和最新事件 ID、原始含時區時間、有效期及條件。示範快照會被正式入口拒絕。工作台以 SQLite 唯讀模式開啟，寫入獨立日誌前重查快照和有效時間。條件或剩餘時段一旦改變，需重新覆核。
2. 每件單價、備援單價、每件退出代價及每單金額以整數百分之一貨幣單位表示，工作台金額仍為一般貨幣單位。全案同幣別，不換匯。費用 freight 含全單已核定的固定成本。annual_bps 為年利率基點，late_per_day 為全單每日超標成本。資金成本以貨款、預付天數與 ACT/365 算到分並向上取整。備援假定可足量取得、目標日收貨付款、價格含費。這些條件及歷史須由採購人員查證後才勾選 confirmed 與 terms_confirmed。
3. 支援一至五家，代號 A–E。clock 是已使用的正式議價時段數 0–3。slot_seconds 為每時段秒數。expires_at 為 Unix 秒，過期即停。opening 是最初開價，history 依序列出每組 [我方出價, 對方還價]。allowed 僅接受 [] 或 ["delivery"]。後者允許在目標內延後七天，locked_delivery 列出先前已鎖定這項交換的供應商，terms 填目前實際條件。不開放提前付款或加量交換。原報價若已要求預付，仍需另行核對。三家、USD、100 件、開價約 9.10–10.90 是模擬參考範圍。其他規模缺少成效驗證。
4. 用採購人員實際採取的行動及後續結果填入 [actual 範例格式](../data/eval/core_v38_outcome.json)。at 是動作發生的 Unix 秒，須晚於記錄且不在未來。bid 可填 deal、counter、walk、decline、expired。accept 或 cover 搭配 purchase。放棄用 abstain，seller、price、outcome 均為 null 且 terms 為空陣列。尚待回覆可先不結案，填 null 結案將無法補分。重試相同紀錄具冪等性，衝突會拒絕。時間超過有效期、價格或條件不同及結果未知均不計預測分數。靜態卡片不會更新，使用前須再次核對。
5. 選用同市場歷史時，在 plan 新增 evidence，含 market、started_at 及 sellers。sellers 把每個有效代號映射到穩定且互異的匿名 ID。加上 `--history private-pilot/history.json`。檔案含 market、currency、rows，逐筆需 episode、closed、seller、first、counter、price、accepted。episode 不重複，closed 必須早於本次開始，價格用分，accepted 用布林值。限同市場同條件的第二次純議價，價差組少於 30 筆不顯示。此數字只供對照。summary 在同組實際執行且完全匹配的出價上比較兩個模型，選擇性採納仍會影響結果。

**進入正式採購前**，先在實際品類做事前盲測。先記錄模型，再記錄採購人員獨立決定，對齊正式報價、付款、交付、替代採購及最終成本。報告涵蓋率、缺失與未採納原因。若要估計節省，需有授權和可比較的對照分派，配合止損及人工撤回規則。現有日誌只核對動作及回覆，無法估計未採取行動的結果。

## 重現與稽核

若使用附逐筆資料的研究包，`trials/initial` 有 60 個配對檔，`trials/closing` 有 108 個。從原始碼開始時，請先執行下方的模擬重建指令，再把驗證指令中的 `trials` 換成 `rerun`。[逐單重算](../results/core_v38_verified.json)核對初版完整彙總、RC2 各組成本、配對差、區間、交期及備援比例。清貨市場最差 150 單中，有 60 單是 RC2 使用備援而 v3.4 沒有，單筆最大額外成本為 355.92 美元。這是結果分組，不能當作因果解釋。RC2 退出及預付比例保留每組彙總，逐筆重現須重跑模擬。

```sh
python -m research.verify_v38 trials
python -m research.replay_v38 trials/initial
python -m pytest -q tests/test_pilot38.py tests/test_pilot.py
```

模擬重建採 Linux、Python 3.12 與四個工作程序。使用新目錄名稱。預訓練表已附帶，雜湊不符會停止。若要驗證重訓，將標準輸出另存新檔比對。計時量測會隨機器與負載而變。

```sh
python -m research.train_v38 > rebuilt-base.json
python -m research.train_closing > rebuilt-closing.json
cmp rebuilt-base.json models/core_v38.json
cmp rebuilt-closing.json models/core_v38_closing.json
python -m research.procurement_v38 rerun/initial --run
python -m research.procurement_v38 rerun/initial
python -m research.stress_v38
python -m research.stress_v38 --closing --save rerun/closing
python -m research.verify_v38 rerun
```

外部資料另依原站規定取得 [anon_bo_threads.csv.gz](https://back.nber.org/appendix/w24306/bargaining/anon_bo_threads.csv.gz)。直接取壓縮檔從位元組 0 起的四個連續 64 MiB 區段，依次命名 part1.gz 至 part4.gz，不要自行重壓縮。程式逐一核對 SHA-256，依原順序串流解壓。結果只有統計量。

```sh
python -m research.calibration_v38 part1.gz part2.gz part3.gz
python -m research.calibration_v38 part1.gz part2.gz part3.gz part4.gz
```
