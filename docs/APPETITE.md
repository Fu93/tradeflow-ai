# 同樣能省 49 美元，為什麼這次該收手？

[中文首頁](README.zh-TW.md) ｜ [English overview](../README.md) ｜ [互動試算](demo/appetite.html) ｜ [對照結果](demo/appetite_results.html) ｜ [事前固定的實驗規則](APPETITE_PROTOCOL.md)

## 從買方面臨的選擇開始

你要買 100 件貨，目標 18 天內到貨。B 能在第 17 天交貨，現在買整單 **990 美元**。還剩一次議價機會。若把單價從 9.76 美元談到 9.27 美元，連同 14 美元運費，整單只要 941 美元。

C 報價 1,002.31 美元，五分鐘後到期。B 如果十分鐘後才回覆，拒絕折扣也不願保留原價，就只剩 A 的 1,215.13 美元和緊急補貨的 1,200 美元。選比較便宜的仍得多付 210 美元。

**撲克裡，同一手牌，能承擔的損失不同，打法也會不同。** 假設這批貨只是例行補貨，採購可以再試一次。換成生產線等著用的關鍵零件，買方可能寧可先確保供貨。TradeFlow 讓採購主管明確表達這種差別。

| 同一口價 9.27 美元 | 風險權重 | 出價評分 | 建議 |
|---|---:|---:|---|
| 固定 25% 的上一版 | 25.00% | 977.92 | 再談 |
| 一般補貨 | 67.74% | 988.56 | 再談 |
| **只改成關鍵訂單** | **80.77%** | **991.80** | **以 990 買入** |
| 關鍵訂單，B 改成第 10 天到貨 | 67.74% | 988.56 | 再談 |
| 關鍵訂單，B 立即回覆，C 還能接手 | 10.96% | 948.43 | 再談 |
| 關鍵訂單，損失參考額從 100 提高到 200 | 67.74% | 988.56 | 再談 |
| 關鍵訂單，B 拒絕折扣仍保留有效原價 | 80.77% | 951.42 | 再談 |

最後四列各自在關鍵訂單的基礎上改一個條件。示範使用 100 美元損失參考額，正式對戰使用 50 或 200 美元。**評分只用來比較，供應商收的是最後談成的價格。** [自行切換 48 種組合](demo/appetite.html)

## 買方能查到哪些計算？

1. **訂單的重要性由買方指定。** 關鍵訂單代表斷供可能影響營運。這次試算把改買價差加倍計入風險權重。這是事先設定的管理假設。
2. **交期壓力看還有多少餘裕。** 比較最低總成本方案的交期和目標日。還能準時、但只剩 0 至 6 天餘裕，就優先保住這個方案。餘裕至少 7 天，或本來就無法準時，緩衝額加倍。7 天取自系統可試算的一次交期讓步。已經晚到的方案仍要計入延誤成本。
3. **有幾家真的能接手？** 假設目前最便宜的供應商等到最長回覆時間後退出。其他報價必須仍有效、符合數量和預算、能在目標日內送到，整單價差在損失參考額內，且不貴過緊急採購，才算一家。緊急採購另計。能買但較晚到的方案仍可能是最便宜的改買選項。
4. **企業能承受多大損失？** 買方輸入一筆整單的損失參考額。金額越小，遇到高改買成本時越保守。若某金額絕不能超過，可以再設定單次改買上限，先排除超額方案。單次上限檢查的是對方退出、按最長假設等待後的立即改買價差，無法保證整張訂單累積損失。

### 用關鍵訂單重算一次

- 改買價差為 1,200 − 990 ＝ 210 美元。關鍵訂單加倍，得到 420。
- 緩衝額為損失參考額 ×（1 ＋ 可接手家數）× 交期係數。這筆只剩 1 天餘裕，係數為 1。100 ×（1 ＋ 0）× 1 ＝ 100。
- 風險權重為 420 ÷（420 ＋ 100）＝ **80.77%**。一般訂單則是 210 ÷（210 ＋ 100）＝ 67.74%。若改買沒有價差，權重設為零。
- 成交機率模型估計這次約有 88.15% 機會省下 49 美元，約有 11.85% 機會多付 210 美元。平均預期支出 971.70 美元。只把多付的那一邊乘上機率，平均多付額約 24.89 美元。
- 出價評分約為 971.70 ＋ 80.77% × 24.89 ＝ **991.80 美元**。立即購買只需 990，建議收手。兩種重要性的成交機率相同。

如果 B 只拒絕折扣而保留原報價，仍能以 990 買入。真正退出才會失去 B。這個例子裡，保價讓預期多付額從 24.89 降到 2.55 美元，風險權重維持 80.77%，建議改為再談。這說明供應商的回覆條件和企業的風險偏好可以分開查驗。

每輪只做一次上述壓力測試，用同一個權重比較所有候選出價。個別出價會再依各自供應商的報價、回覆時間、保價條件與成交機率，推演最多兩次出價的最終帳款。收到真實回覆後，系統更新時間與報價，重算當前最低成本和風險權重。計算使用整單美分，權重四捨五入至 0.01 個百分點。

## 兩批對戰的結果

4,096 張基礎訂單各放進五種市場。每種策略處理相同的 20,480 個情境，共執行 **81,920 次採購模擬**。這些是模擬資料，沒有向供應商發送報價。

正數代表動態偏好版較省，單位為每單美元。方括號是配對 95% 信賴區間。區間跨過零，還無法確認誰較省。

| 比較對象 | 第一批 | 第二批 |
|---|---:|---:|
| 預設 RC2 | +3.58 [+1.91, +5.24] | +3.27 [+0.77, +5.77] |
| 純期望值 EV | +1.11 [−0.94, +3.16] | +1.33 [−0.92, +3.57] |
| 相同成交率估法，風險權重固定 25% | −0.64 [−2.21, +0.92] | −0.78 [−2.12, +0.56] |

**沒有穩定勝出。** 對 RC2 有 7／10 項的區間完全高於零，對純 EV 有 0／10 項，合計 7／20。這是通過的市場比較數，與訂單勝率不同。本次改用全新訂單，且目標交期改成 14 或 28 天，無法直接用上輪的 13／20 判斷進退。預設維持 RC2。

[切換 21 種分組與三個對照，查看每項區間](demo/appetite_results.html) ｜ [完整統計](../results/appetite.json)

### 為什麼比較少賠，最後卻沒省更多？

把每張訂單的帳單與開局立即購買成本相比。省 10 美元，就在「有省下的部分」記 10，「多付的部分」記零。多花 5 美元就反過來記。兩者都以全部訂單為分母。**平均採購成本 ＝ 平均開局成本 − 有省下的部分 ＋ 多付的部分。**

和固定 25% 比，第一批每單的損失減少 2.09 美元，能省下的金額也減少 2.73 美元，相抵後每單多花 0.64 美元。第二批損失減少 1.96 美元，省下的金額減少 2.74 美元，相抵後每單多花 0.78 美元。這是同一批帳單的事後拆解，沒有推測供應商會如何回覆未提出的價格。差額由未四捨五入的數字計算。

| 每批 10,240 筆 | 第一批固定 | 第一批動態 | 第二批固定 | 第二批動態 |
|---|---:|---:|---:|---:|
| 平均採購成本 | 963.10 | 963.75 | 959.23 | 960.01 |
| 有省下的部分，平均每單 | 84.52 | 81.79 | 86.54 | 83.80 |
| 多付的部分，平均每單 | 11.51 | 9.42 | 11.81 | 9.85 |
| 比直接買更貴的比例 | 15.34% | 14.04% | 14.36% | 12.98% |
| 最差 5% 平均多付額 | 137.30 | 122.52 | 144.96 | 132.10 |
| 超過損失參考額 | 524 | 378 | 510 | 375 |
| 有議價的訂單 | 9,183 | 8,984 | 9,057 | 8,824 |
| 供應商退出次數 | 2,306 | 2,258 | 2,141 | 2,092 |
| 緊急採購 | 1,843 | 1,703 | 1,778 | 1,638 |
| 超過交期目標 | 4,360 | 4,391 | 4,162 | 4,227 |
| 遲交合計天數 | 36,349 | 36,728 | 36,886 | 37,394 |
| 遲交或緊急採購 | 6,203 | 6,094 | 5,940 | 5,865 |

**多付金額下降有較一致的證據。** 分別降低 18.1% 和 16.6%，減少金額的區間是 [1.42, 2.75] 和 [1.52, 2.40] 美元。最差 5% 是各策略損失最大的 512 筆。開局平均風險權重為 32.74% 和 33.50%。這也帶來另一個問題。假如固定在接近平均值的 33%，能否達到類似效果？

**交期有代價。** 兩批各少 140 次緊急採購，卻分別多了 31 和 65 筆遲交。模擬把緊急補貨視為準時。每百單遲交變動為 +0.30 [−0.07, +0.67] 和 +0.63 [+0.13, +1.14] 筆。遲交或緊急採購合計則分別少 109 和 75 筆。企業應分別評估停線與緊急補貨的代價。對比 RC2，動態版兩批仍多了 470 和 506 次供應商退出，未估算長期合作關係的價值。

### 加做一次固定 33% 對照

看到兩批合計的開局平均權重 33.12% 後，再取整數 33% 加做一組。這個策略使用相同成交率估法，每輪都把預期多付額的 33% 加入排名。相同的 20,480 個情境再各談一次，使用獨立談判紀錄。[原始結果](../results/appetite_fixed33.csv.gz)和[統計](../results/appetite_fixed33.json)另存。此組是事後探索，沒有改變原本的判定標準。

| 動態版相對固定 33% | 第一批 | 第二批 |
|---|---:|---:|
| 每單省下的美元 | +0.05 [−1.14, +1.25] | −0.41 [−1.56, +0.74] |
| 每單減少的多付額 | 1.52 [0.91, 2.12] | 1.44 [1.15, 1.74] |
| 超過損失參考額的訂單 | 少 118 筆 | 少 111 筆 |
| 緊急採購 | 少 97 筆 | 少 97 筆 |
| 超過目標交期 | 多 28 筆 | 多 41 筆 |

把固定權重提高到相近的開局水準後，動態版仍減少了多付金額，但未觀察到明確的平均成本優勢。這提供了額外線索，顯示按訂單調整權重可能有用。兩種策略後續各輪的平均權重、行動與歷史仍有差異。

### 哪些情境值得留意？

下列是分組觀察，用於找出可能的原因。保留兩批結果，沒有依結果重新選規則。

| 開局最低價的交期 | 對固定 25% 每單省下，第一批 | 第二批 | 第一批損失減少 | 第二批損失減少 |
|---|---:|---:|---:|---:|
| 還能準時，餘裕不足 7 天 | +1.29 | +0.74 | 3.71 | 2.95 |
| 已經晚於目標 | −1.33 | −0.93 | 1.63 | 2.18 |
| 餘裕至少 7 天 | −1.77 | −2.85 | 2.31 | 1.25 |

交期只剩 0 到 6 天餘裕時，兩批都觀察到成本較低，但區間為 [−1.14, +3.73] 和 [−1.73, +3.20]，仍不確定。若回覆可能立即、也可能等十分鐘，動態版相較純 EV 在兩批分別多花 2.62 和 2.41 美元。等待時間值得仔細查核。若買方有實際的最晚到貨限制，應直接設定最晚交期，避免單靠提高風險權重來保證履約。

### 企業可以怎麼用？

採購主管先確認哪些材料缺貨會造成停線、誰真的能接手、改買報價有效到何時，以及超出目標交期每天會損失多少。對於必須遵守的預算、最晚交貨日與改買上限，先用硬限制排除不合格出價。再用歷史訂單和新進報價平行試算，分開追蹤實付總成本、超出參考額、遲交和緊急採購。先由買方覆核，避免將模擬節省直接換算成年效益。

## 如何驗證

- **先固定規則。** 在 Git 版本 `6d0310a` 保存[實驗設計](APPETITE_PROTOCOL.md)和算法，再執行新訂單。開發檢查只使用種子 11921。正式兩批分別為 12101–12116 和 12201–12216，每條序列有 128 張連續訂單。
- **同一筆需求交給四種策略。** 每八單都涵蓋一般或關鍵、目標 14 或 28 天、參考額 50 或 200 美元的八種組合，順序獨立打散。最晚允許 35 天，超出目標日後每天計 3.50 美元。每種策略受到相同的合約限制和交期成本。改變關鍵性與參考額只影響新策略如何評分。
- **同樣的供應商和回覆抽樣。** 每張基礎訂單都進入五種市場。原報價 5、10 或 15 分鐘有效，期限當秒失效。未成交回覆可能即時、等 10 分鐘，或以 60% 和 40% 混合這兩種情況。原價只有明確保價且仍有效時才能在拒絕折扣後保留。還價取代舊價。接受買方出價視為當場成交。時間和保價假設詳見[上一輪實驗設計](DOWNSIDE_PROTOCOL.md)。
- **策略的差別。** RC2 根據模擬回覆表估計機率，每次主動退出在排名中加計 75 美元。純 EV 依整體資料估計回覆機率，選擇最低期望採購成本。固定 25% 版和動態版使用同一套[成交機率校準](ACCEPTANCE.md)，各自保留最近 24 張已結訂單的首輪觀察。各自出價不同，後續可學到的紀錄也可能不同。沒有額外改買上限。
- **比較實際帳單。** 貨款、運費、資金和延誤成本或緊急採購全數計入，排除只用於排名的風險加價。從未出價的訂單同樣計入。先在每條序列內計算每單配對差，再用 16 個差額的平均值和雙側 95% t 區間判定。五個市場沿用相同訂單，合併報告時同一序列留在一起。分組差額給每條序列同等權重，成本水準按訂單平均。不同分組的筆數不可直接相加。
- **能核對到哪裡？** [逐單資料](../results/appetite_orders.csv.gz)保存開局、權重、每個策略的帳款和事件次數。[獨立驗算](../research/appetite_verify.py)重建供應商和可行交易路徑。[另一套決策樹](../research/appetite_audit.py)核對 24 個局面共 1,520 個候選方案，包括兩層決策和保價情境。彙總資料只能確認存在符合紀錄的交易路徑。個別出價與完整分支需由原始輸入或相同序列重播。

### 程式怎麼用

在買方已確認的訂單計畫中選用 `strategy="dynamic"`，同時設定 `exit_cost=0` 和 `appetite={"critical": True, "loss_tolerance": 10000}`。這裡的 10000 代表整單 100 美元。若需另加每次 50 美元的改買上限，使用 `max_extra=5000`。若想固定權重，移除 `appetite` 後改用 `loss_weight_bps=2500`。兩個欄位不能同時使用。未指定策略時沿用 RC2。

在專案根目錄以 Python 3.12 執行離線例子，讓買方只改重要性。

```python
from research.appetite_demo import example
from src.pilot.verify import verify

for critical in (False, True):
    record = example(critical, 17, 600, 10000, "released")
    assert verify(record) == 1
    print(record["appetite"], record["suggestion"])
```

[單筆試算](../src/pilot/review.py)與[連續談判](../src/pilot/loop.py)都會保留[買方偏好計算](../src/engine/appetite.py)。`current()` 顯示即時建議，`explain()` 展開各候選方案的付款與損失。每次呼叫 `receive()` 請傳入實際回覆時間。改變訂單需求或新增供應商要重新確認資料。需由人員確認出價和下單。

重新驗算既有檔案只需第一行。重跑整批模擬使用 Linux，會改寫結果檔，請在副本執行。

```bash
python -S research/appetite_verify.py
python -S -m research.appetite_study
python -S -m research.appetite_report
python -S -m research.appetite_control
python -S -m research.appetite_control_report
python -S -m research.appetite_dashboard
python -S -m research.appetite_demo
python -S -m research.appetite_audit
```

### 研究依據

1. [英國財政部 Orange Book](https://www.gov.uk/government/publications/orange-book/the-orange-book-management-of-risk-principles-and-concepts) A3、D6、D15 討論風險偏好的授權、比較和監控。企業先設定可接受的規則，系統才按訂單調整。
2. [英國關鍵進口與供應鏈策略](https://www.gov.uk/government/publications/uk-critical-imports-and-supply-chains-strategy/critical-imports-and-supply-chains-strategy-html-version)以供應中斷的影響評估重要性。低價零件也可能影響整條產線。
3. [美國採購規則 FAR 11.404](https://www.acquisition.gov/far/11.404) 區分希望和必須達成的交期。[FAR 9.104-1](https://www.acquisition.gov/far/9.104-1) 要求評估廠商能否履行時程。這裡用於設計一般採購試算，實際契約以買方適用的規則為準。
4. [英國供應鏈韌性框架](https://www.gov.uk/government/publications/supply-chain-resilience/dit-supply-chains-resilience-framework)說明供應資訊與多元來源的重要性。此處先查每家可執行的條件，再數替代家數。
5. [MOSEK 對基準以下損失的度量](https://docs.mosek.com/portfolio-cookbook/riskmeasures.html#downside-deviation-measures)提供只計算不利結果的數學基礎。採購情境中計算的是高於立即購買成本的部分。

上述資料支持風險管理的考量方向。兩倍係數、7 天分界和金額組合是專案選用的試算假設。部署前需用企業自己的履約、備援和停線資料測試。

## English summary

The buyer reviews the full cost of buying now, then asks what would remain if that supplier withdrew after its longest modeled wait. A critical order and a narrow delivery window increase the importance of protecting a viable purchase. Affordable, timely substitutes and greater tolerance for loss allow more aggressive bidding. One weight applies throughout the two-bid projection. The next observed reply starts a fresh calculation.

In the $990 example, offering $9.27 per unit has an estimated mean procurement cost of $971.70. With the same quotes and probabilities, switching from routine to critical supply changes the weight from 67.74% to 80.77%. The recommendation switches from bidding to buying now. The $100 reference amount in this illustration expresses a preference. Buyers can set a separate hard limit on the immediate replacement cost of each bid.

The two simulated panels contained 20,480 matched scenarios and 81,920 purchases. The contextual agent saved $3.58 and $3.27 per order against RC2, and $1.11 and $1.33 against pure EV. Both pooled intervals against pure EV crossed zero. It passed 7 of 10 market checks against RC2 and 0 of 10 against pure EV. RC2 remains the default.

With the same forecast method, average positive excess above buying immediately fell by 18.1% and 16.6% relative to a fixed 25% weight. Lower gains on successful negotiations offset those savings. Mean cost was $0.64 and $0.78 higher, with both intervals crossing zero. There were 140 fewer emergency purchases per panel, alongside 31 and 65 more late orders. The average starting weight was about 33%. An exploratory follow-up ran a fixed 33% control on the same 20,480 scenarios. The contextual buyer still reduced positive excess by $1.52 and $1.44 per order. Savings of $0.05 and −$0.41 against this control were inconclusive, and there were 28 and 41 more late orders. The control matched the approximate opening average only. It was chosen after seeing the main results and does not count toward the 20 primary tests.
