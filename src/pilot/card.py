"""Portable, self-contained review. No messages, raw supplier IDs or tracking."""

from datetime import datetime, timezone
from html import escape

from src.engine.trace import decision_rates
from src.config.heuristics import BASIS_POINTS_PER_UNIT, ACCEPTANCE_MIN, CALIBRATION_MIN, CALIBRATION_SEEDS


JOINT_LABELS = {
    "rc2": "一般市場（RC2）",
    "hold": "很少讓步",
    "clearance": "清庫存",
    "rounded": "對半還價",
    "patient": "耐心等待",
}


def weights(values):
    return "、".join(f"{v:.1%}" for v in values)


def trust_test(name, test):
    if test is None:
        return f"<p>{name}還沒有可用紀錄。</p>"
    status = {
        "short": "可評分的回覆太少",
        "stale": "最近沒有新回覆",
        "unproven": "預測沒有贏過對照",
        "ahead": "預測贏過對照",
    }[test["reason"]]
    scores = test["scores"]
    summary = (
        f"{name} · {status}。先用 {test['warm']} 次回覆建立判斷，再檢查最近最多 {test['window']} 次。"
        f"目前可評分 {len(scores)} 次，至少需要 {test['minimum']} 次。"
    )
    if not scores:
        return f"<p>{summary}</p>"
    opponent = " 或 ".join(JOINT_LABELS[p] if p != "rc2" else "一般市場" for p in test["reference"].split("+"))
    rows = "".join(
        f"<li>紀錄第 {row['index'] + 1} 筆 · 讀牌 {row['prediction']:.3%}，對照 {row['reference']:.3%}</li>"
        for row in scores
    )
    return (
        f"<p>{summary} 目前最像「{JOINT_LABELS[test['leader']]}」。"
        f"讀牌得分是最強對照（{opponent}）的 {test['ratio']:.4g} 倍。</p>"
        f"<details><summary>核對{name}的預測</summary><ol>{rows}</ol></details>"
    )


def trust_note(info):
    test = info["test"]
    return (
        "<h2>這次能相信過去的紀錄嗎？</h2>"
        "<p>每一次都先預測，再看實際回覆。把每次預測分給實際結果的機率相乘，與一般市場以及十種隨機組合比較。"
        "每種組合每次從兩種打法等機率抽一種。得分倍數大於 1 代表贏過這些對照，並不代表成交機率。</p>"
        f"<p>市場或個別供應商須有足夠預測、最近 {test['fresh']} 筆有新資料、得分領先，且首選與候選打法相同。"
        f"這家最近一次有效回覆（限最近 {test['fresh']} 筆）或本單首次還價若在其他模型下的機率達候選的 "
        f"{test['veto']} 倍，就回到 RC2。</p>" + trust_test("市場", test["market"])
    )


def trust_choice(read):
    reasons = {
        "base": "原本就採用 RC2",
        "counter": "本單首次還價與預測衝突",
        "refusal": "本單出現明確拒絕，保留原報價不代表對方願意讓價",
        "recent": "最近一次回覆與預測衝突",
        "supplier": "這家供應商的歷史預測支持候選打法",
        "market": "市場的歷史預測支持候選打法",
        "both": "市場和這家供應商的預測都支持候選打法",
        "abstain": "市場與個別紀錄都未通過這個打法的檢查",
    }
    ratios = "".join(
        f" {name}在最符合的模型下出現的機率是候選的 {read[key]:.4g} 倍。"
        for key, name in (("recent_ratio", "最近一次回覆"), ("counter_ratio", "本單首次還價"))
        if read[key] is not None and read["candidate"] != "rc2"
    )
    return f"<p><strong>最後採用 {JOINT_LABELS[read['selected']]}</strong>。{reasons[read['decision']]}。{ratios}</p>"


def supplier_note(read):
    reason = {
        "few": "有效首輪回覆不足",
        "ordinary": "一般市場的權重最高",
        "uncertain": "沒有其他模型達到門檻",
        "supported": "這個模型的權重最高且達到門檻",
    }[read["reason"]]
    if read["conflict"]:
        reason += "。這家供應商最近的回覆與市場訊號相反，保留個別比重"
    elif read["corroborated"]:
        reason += "。至少兩家供應商近期都支持市場變化，這次直接依市場判斷"
    label = "初步候選" if "candidate" in read else "採用"
    candidate = read.get("candidate", read["selected"])
    current = ""
    if read["current"]:
        current = f"含本單首次還價，該回覆在各模型的機率為 {weights(read['likelihood'])}。"
    return (
        f"<p>{label} {JOINT_LABELS[candidate]}。{reason}。"
        f"這家供應商可用回覆共 {read['matched']} 次，個別判斷占 {read['weight']:.1%}，"
        f"市場占 {1 - read['weight']:.1%}。{current}</p>"
        f"<p>個別權重　{weights(read['local'])}<br>綜合權重　{weights(read['combined'])}</p>"
    )


def joint_note(info):
    labels = "、".join(JOINT_LABELS[k] for k in info["profiles"])
    evidence = []
    for (seat, obs), rates in zip(info["history"], info["likelihoods"], strict=True):
        if not obs:
            evidence.append("<li>無有效回覆，只降低舊資料影響。</li>")
            continue
        terms, gap, event = obs
        category = {"deal": "成交", "walk": "退出", "stall": "維持原價", "split": "接近對半"}.get(event)
        if category is None:
            category = "讓步區間 " + escape(event.removeprefix("cut"))
        evidence.append(
            f"<li>{escape(seat or '其他')}，{'原交期' if terms == 'price' else '延後交期'}，"
            f"要求折扣約 {gap}%，{category}。各模型機率 {weights(rates)}。</li>"
        )
    choices = trust_note(info) if "test" in info else ""
    for k, v in info["suppliers"].items():
        choices += f"<h3>供應商 {escape(k)}</h3>{supplier_note(v)}"
        if "test" in info:
            choices += trust_test("這家供應商", info["test"]["suppliers"].get(k)) + trust_choice(v)
    return (
        f"<h2>市場和各家供應商怎麼看？</h2><p>下列數字依序代表{labels}。"
        f"市場權重為 {weights(info['population'])}。權重用來挑選模型，成交機率另行估算。</p>{choices}"
        f"<details><summary>核對最近 {len(info['history'])} 筆訂單</summary>"
        f"<p>起始權重 {weights(info['prior'])}。每筆訂單先讓市場權重往起點回調 {info['reset']:.1%}，"
        f"個別權重回調 {info['local_reset']:.1%}。再乘以該回覆在各模型的機率，除以總和。"
        f"最低機率按最高的 1/{info['ratio']} 設下限。未聯絡的供應商只做回調。</p>"
        f"<p>個別比重為回覆數除以（回覆數＋{info['pool']}）。市場單一模型達 {info['dominant']:.0%} 時，"
        f"個別比重最多 {info['local_cap']:.0%}。累積 {info['minimum']} 次有效首輪回覆後，"
        f"其他模型綜合權重達 {info['threshold']:.0%} 才能取代 RC2。</p>"
        f"<p>若市場有明確方向，最近 {info['recent']} 筆至少兩家回覆在該市場出現的機率達一般市場的 "
        f"{info['support']} 倍，就直接採用市場模型。但同一家在最近 {info['conflict_age']} 筆或本單有相反證據時，"
        f"保留原個別比重。相反證據指另一模型的機率達市場模型的 {info['conflict']} 倍。"
        f"支持的供應商為 {escape('、'.join(info['supporters']) or '無')}。</p>"
        "<p>下列代號依本單座位重新對應。讓步區間 0 至 7 按開價降幅劃分，"
        "分界為 0.5%、1%、2%、3%、4%、6%、10%，含上界。</p>"
        f"<ol>{''.join(evidence)}</ol></details>"
    )


def market_note(info):
    names = {"rc2": "RC2", "hold": "很少讓步", "clearance": "清庫存", "rounded": "接近對半"}
    outcomes = {
        "deal": "成交",
        "walk": "退出",
        "small": "小幅讓步",
        "partial": "部分讓步",
        "split": "接近對半",
        "large": "讓步過半",
        "stall": "維持原價",
    }
    why = {
        "few": "可用回覆太少",
        "weak": "沒有足夠證據顯示市場改變",
        "mixed": "幾種解釋太接近",
        "supported": "同類回覆持續出現，達到切換門檻",
        "patient": "對方可能只是有耐心，目前無法確定他們堅持高價",
    }[info["reason"]]
    order = ("hold", "clearance", "rounded")
    scores = "、".join(f"{names[k]} {info['scores'][k]:+.2f}" for k in order)
    scores += f"、耐心等待 {info['patient']:+.2f}"
    lines = []
    for i, (obs, step) in enumerate(zip(info["history"], info["steps"], strict=True), 1):
        if obs is None:
            lines.append(f"<li>第 {i} 筆沒有可用的首次回覆，不加分。</li>")
            continue
        mode, gap, event = obs
        terms = "原交期" if mode == "price" else "延後交期"
        probs = "、".join(f"{p:.2%}" for p in step["probabilities"])
        points = "、".join(f"{v:+.2f}" for v in step["points"])
        lines.append(f"<li>{terms}，要求折扣約 {gap}%，{outcomes[event]}。機率 {probs}，分數 {points}。</li>")
    return (
        f"<h2>本單採用 {names[info['selected']]} 模型</h2><p>{why}。"
        f"最近 {len(info['history'])} 筆中有 {info['usable']} 筆可用。{scores}。</p>"
        f"<details><summary>市場判斷怎麼算？</summary><p>最多保留 {info['window']} 筆已結束的訂單，"
        f"至少要有 {info['minimum']} 次可用回覆。最高分必須超過 {info['threshold']}，"
        f"且領先第二名至少 {info['lead']} 分。"
        f"若判斷為很少讓步，還要領先耐心等待至少 {info['lead']} 分。耐心等待只供核對，不用來定價。"
        "本單結束前模型固定，每次收到新報價仍會重算出價。</p>"
        "<p>以下依序列出一般、很少讓步、清庫存、接近對半、耐心等待五種模擬市場出現該回覆的機率。"
        f"後四者各自除以一般市場的機率，取自然對數，每筆限制在正負 {info['clip']} 分內再加總。</p>"
        f"<ol>{''.join(lines)}</ol></details>"
    )


def confidence_note(info):
    title = {
        "reader": "採用讀牌",
        "ev": "採用整體機率",
        "blocked": "排除這個出價",
        "purchase": "直接購買",
        "unsupported": "無法估算",
    }[info["choice"]]
    why = {
        "no_history": "這家供應商還沒有回覆",
        "no_model": "缺少相應的預測資料",
        "no_local_cell": "找不到足夠相似的讓價紀錄",
        "refusal": "對方拒絕過新價，不能當成讓價訊號",
        "few_cases": "可核對的案例太少",
        "uncertain": "預測改善未超過抽樣波動",
        "bias": "成交或退出機率偏差過大",
        "both_optimistic": "兩種方法都過度高估成交機會",
        "validated": "在另一批案例中，讀牌預測較準，偏差也在限度內",
        "best_purchase": "比較可行方案後，直接買的評分最低或並列最低",
    }[info["reason"]]
    if info["reason"] == "uncertain" and info["gain"] < 0:
        why = "同類案例中，讀牌的平均誤差比整體估計更大"
    note = f"<p><strong>{title}</strong>　{why}。</p>"
    if "n" in info:
        note += f"<p>獨立驗證共 {info['n']:,} 筆相似模擬，至少需要 {info['minimum']} 筆。</p>"
    if "gain" in info:
        note += (
            f"<p>讀牌相對整體的預測改善為 {info['gain']:+.5f}（負數代表更差），"
            f"須大於兩倍標準誤 {info['margin']:.5f}。"
            f"驗證時實際成交 {info['actual_accept']:.1%}、退出 {info['actual_exit']:.1%}。"
            f"讀牌估計分別偏差 {info['accept_bias'] * 100:+.2f}、{info['exit_bias'] * 100:+.2f} 個百分點，"
            f"容許幅度為 {info['accept_limit'] * 100:g}、{info['exit_limit'] * 100:g} 個百分點。"
            f"整體估計的成交偏差為 {info['ev_accept_bias'] * 100:+.2f} 個百分點。正值代表高估。</p>"
        )
    return note


def acceptance_note(info):
    """Explain why a bid's probability moved, without presenting a weighted count as actual deals."""
    if info["reason"] != "matched":
        why = {
            "certain": "基準表缺乏未成交的樣本，無法拆分各種未成交結果",
            "refusal": "本單有明確拒絕，超出校準表的範圍",
            "sparse": f"同類模擬的加權樣本不足 {ACCEPTANCE_MIN}",
        }[info["reason"]]
        return f"<p>{why}，沿用 RC2 的成交機率 {info['raw']:.1%}。</p>"
    rows = "".join(
        f"<tr><td>{label}</td><td>{w:.2%}</td><td>{n:,}</td><td>{wins:,}</td></tr>"
        for label, w, (n, wins) in zip(JOINT_LABELS.values(), info["weights"], info["counts"], strict=True)
    )
    return (
        f"<p>當場成交機率從 RC2 的 {info['raw']:.1%} 調整為 <strong>{info['deal']:.1%}</strong>。"
        f"退出機率由 {info['raw_walk']:.1%} 調整為 {info['walk']:.1%}。</p>"
        "<details><summary>逐步核算成交機率</summary>"
        "<p>下表的權重只看已完成的訂單。本單還價用來找相似情況，重出同價和加價分開比。</p>"
        "<div style='overflow:auto'><table><thead><tr><th>打法</th><th>權重</th>"
        f"<th>出價數</th><th>成交數</th></tr></thead><tbody>{rows}</tbody></table></div>"
        f"<p>各權重先除以最大權重，再乘上對應的模擬次數。加權後約有 {info['support']:,.2f} 次出價，"
        f"{info['deals']:,.2f} 次成交。保留相當於 {info['prior']} 次出價的 RC2 估計。</p>"
        f"<p>（{info['deals']:,.2f} ＋ {info['prior']} × {info['raw']:.2%}）÷ "
        f"（{info['support']:,.2f} ＋ {info['prior']}）≈ {info['deal']:.2%}。</p>"
        f"<p>未成交各種結果的機率都乘上 {info['scale']:.4f}，保留它們之間的比例。"
        f"比對位置 {escape(str(info['key']))}，略過 {info['level']} 層。</p></details>"
    )


def calibration_note(check, money):
    phase, move, styles = check["group"].split("/")
    label = {
        "buy": "改為直接買入",
        "open": "改為出價",
        "switch": "換供應商",
        "terms": "改條件",
        "lower": "向同一家壓價",
        "raise": "向同一家加價",
    }
    why = {
        "cost": "計入實際虧損或退出代價後沒有優勢，沿用 RC2",
        "uncertain": "預估優勢小於或等於估計誤差，沿用 RC2",
        "sparse": "可比較紀錄不足，沿用 RC2",
        "supported": "兩項估計扣掉誤差後仍有優勢，採用讀牌方案",
    }
    style = "合併各種打法" if styles == "*" else "、".join(JOINT_LABELS[x] for x in styles.split("+"))
    text = (
        f"<h2>照過去的結果，這次值得改嗎？</h2><p><b>{why[check['reason']]}。</b></p>"
        f"<p>{'首輪' if phase == 'first' else '後續回合'} · {label[move]} · {style}。"
        f"共 {check['n']:,} 次可比較的模擬決策，來自 {check['seeds']} 條訂單序列。</p>"
    )
    if check["reason"] == "sparse":
        return text + f"<p>至少需要 {CALIBRATION_MIN} 次決策，分布在 {CALIBRATION_SEEDS} 條序列。</p>"
    loss = money(check["loss_when_worse"]) if check["loss_when_worse"] is not None else "無虧損樣本"
    return text + (
        f"<p>用今天直接買的成本 {money(check['reference'])} 換算，"
        f"平均可省 {money(check['gain'])}，減去平均損失 {money(check['loss'])}，"
        f"估計每次省 <b>{money(check['saving'])}</b>。兩項平均都包含零。負數代表多花。</p>"
        f"<p>改價後多花錢的比例為 {check['loss_probability']:.1%}。只看這些情況，平均多花 {loss}。"
        f"所有情況中最差 5% 的平均損失為 {money(check['worst_five'])}。</p>"
        f"<p>退出代價差額 {money(check['charge'])}，扣除後還剩 {money(check['net'])}。"
        f"採購節省和計入退出後的優勢，須分別大於 {money(check['cash_se'])} 和 {money(check['net_se'])}。"
        "這兩個門檻各取一個標準誤，按完整訂單序列估計。每收到新回覆就重新判斷。</p>"
        "<p>上述校準只用於判斷是否改變決定。以下保留原始估價，方便核對。</p>"
    )


def payoff_note(report):
    def money(x):
        return f"{x / 100:,.2f}"

    def bid(item):
        if item is None:
            return "沒有可比較的讀牌方案"
        return (
            escape(item["seller"] or "備援")
            + (" 出價 " if item["bid"] else " 買入 ")
            + money(item["price"])
            + ("，延後交貨 7 天" if item["terms"] else "")
        )

    reason = {
        "no_read": "沒有符合條件的讀牌，沿用 RC2",
        "same": "兩種方法選了相同動作，沿用 RC2",
        "unsupported": "有情境缺乏估價資料，沿用 RC2",
        "stop": "原始估價建議改價，經歷史核對後沿用 RC2",
        "worth": "預期支出較低，計入退出代價後仍有利，採用讀牌方案",
        "protect": "至少一項未能省錢，沿用 RC2",
    }
    why = {
        "no_read": "缺乏可用的跨單判斷",
        "sparse": "同組案例太少",
        "refusal": "本單曾明確拒絕",
        "conflict": "首次還價與原判斷衝突",
        "displaced": "校準後其他打法更可能",
        "candidate": "可試算",
    }
    text = (
        f"<h2>這一手值得改嗎？</h2><p>{reason[report['reason']]}。</p>"
        f"<p>RC2　{bid(report['safe'])}<br>讀牌　{bid(report['read'])}</p>"
    )
    if check := report.get("calibration"):
        text += calibration_note(check, money)
        if "/switch/" in check["group"]:
            sources = []
            for side in ("safe", "read"):
                seller = report[side]["seller"]
                style = report["estimates"][seller]["profile"]
                label = "未判定，沿用 RC2" if style == "rc2" else JOINT_LABELS[style]
                sources.append(f"{escape(seller)} 採用「{label}」")
            text += (
                f"<p>{'，'.join(sources)}。歷史分組只記錄已判定的打法，可能同時包含只判斷一家和兩家都有判斷的案例。</p>"
            )
    v = report["value"]
    if v:
        text += (
            "<p>讀對打法與實際省錢是兩件事。下列金額是模擬估計，市場快速變動時可能高估。"
            "請先檢查改買的成本與報價期限。</p>"
        )
        threshold = v["break_even"]
        balance = (
            f"計入退出代價後，打平需要 {threshold:.2%} 的命中率，另需預期支出下降。"
            if threshold is not None
            else "兩種情況未形成一正一負的取捨，直接比較預期差額。"
        )
        text += (
            f"<p>估計讀對的機率為 {v['probability']:.2%}。{balance}</p>"
            f"<p>讀對時平均省 {money(v['right_gain'])}，讀錯時平均多花 {money(v['wrong_loss'])}。"
            "負數表示方向相反。這兩個數字都尚未乘上機率。</p>"
            f"<p>整單預期支出　RC2 {money(v['safe_cost'])}，讀牌 {money(v['read_cost'])}。</p>"
            f"<p>保守可能錯失 {money(v['opportunity'])}，減去改出價可能多付的 {money(v['downside'])}，"
            f"平均省 {money(v['expected_saving'])}。再扣除退出風險差額 {money(v['extra_charge'])}，"
            f"淨優勢為 {money(v['net'])}。機會成本已計入一次。</p>"
            f"<p>各打法平均成本中，最大不利差額為 {money(v['worst_loss'])}。單筆損失仍可能更高。</p>"
            "<details><summary>逐種打法核對兩個方案</summary>"
            "<p>同一家只套用一種打法。比較不同家時，假設兩家獨立。下一步都用 RC2 推演。"
            "表中支出未含退出代價，淨優勢已扣除差額，顯示值經四捨五入。</p>"
            "<div style='overflow:auto'><table><thead><tr><th>假設</th><th>機率</th><th>RC2</th>"
            "<th>讀牌</th><th>淨優勢</th></tr></thead><tbody>"
        )
        for r in report["scenarios"]:
            names = "、".join(escape(k) + " " + JOINT_LABELS[n] for k, n in r["world"].items())
            text += (
                f"<tr><td>{names}{'（命中）' if r['correct'] else ''}</td><td>{r['mass']:.3%}</td>"
                f"<td>{money(r['safe_cost'])}</td><td>{money(r['read_cost'])}</td><td>{money(r['net'])}</td></tr>"
            )
        text += "</tbody></table></div></details>"
    text += (
        "<details><summary>校準用的舊模擬紀錄</summary>"
        "<p>按領先打法、權重區間和上一版檢查結果分組。低於 65% 為低，90% 起為高。"
        f"每組至少 {report['minimum']} 次。各種打法的次數各加一後除以新總數，本單首次還價可再更新一次。"
        "依序為一般、強硬、清庫存、對半、耐心。</p>"
    )
    for k, info in report["estimates"].items():
        text += f"<p>{escape(k)}　{why[info['reason']]}，試算模型為 {JOINT_LABELS[info['profile']]}。"
        if info["group"]:
            text += f"組別 {escape(info['group'])}，次數 {escape(str(info['counts']))}。"
        if info["probabilities"]:
            text += f"本輪機率 {weights(info['probabilities'])}。"
        text += "</p>"
    return text + "</details>"


def appetite_note(policy, money):
    """Show the reason for the risk preference, even when the recommendation is to stop."""
    weight = policy["weight_bps"] / BASIS_POINTS_PER_UNIT
    header = f"<h2>這一輪為什麼用 {weight:.2%} 的風險權重？</h2>"
    if not policy["seller"]:
        return header + "<p>緊急採購已是最低成本方案，失去供應商不會提高改買成本。</p>"
    label = "關鍵訂單" if policy["critical"] else "一般訂單"
    slack = policy["slack_days"]
    delivery = f"比目標晚 {-slack} 天" if slack < 0 else f"比目標早 {slack} 天" if slack else "剛好趕上目標"
    n = len(policy["alternatives"])
    text = (
        f"<p>{label}。目前最低價的 {escape(policy['seller'])} 預計{delivery}。"
        f"若等 {policy['wait_seconds']} 秒後這家退出，改買成本從 {money(policy['immediate'])} "
        f"升至 {money(policy['fallback'])}，差額 {money(policy['gap'])}。</p>"
        f"<p>能準時交貨、屆時報價仍有效且價格可接受的其他供應商有 {n} 家。"
        "緊急採購另計。下列試算只改變排名。損失參考額不會禁止出價，若需限制請另設改買上限。</p>"
    )
    for rival in policy["rivals"]:
        issues = []
        if not rival["active"]:
            issues.append("屆時已過期")
        if not rival["on_time"]:
            issues.append("晚於目標")
        if not rival["affordable"]:
            issues.append("高於緊急採購或超出參考額")
        reason = "、".join(issues) or "可替代"
        text += f"<p>{escape(rival['seller'])}　{money(rival['total'])}　{reason}</p>"
    text += (
        f"<p>關鍵訂單將改買差額加倍。這次為 {money(policy['gap'])} × {2 if policy['critical'] else 1}"
        f" ＝ {money(policy['exposure'])}。交期仍可達標且餘裕少於 {policy['extension_days']} 天時，"
        "保留原來的緩衝額，其他情況緩衝額加倍。</p>"
        f"<p>緩衝額 ＝ 損失參考額 {money(policy['loss_tolerance'])} × (1 ＋ {n}) × "
        f"{1 if policy['tight'] else 2} ＝ {money(policy['buffer'])}。</p>"
    )
    if not policy["gap"]:
        return header + text + "<p>改買沒有價差，本輪權重為零。</p>"
    x, y = money(policy["exposure"]), money(policy["buffer"])
    return header + text + f"<p>權重 ＝ {x} ÷ ({x} ＋ {y}) ≈ {weight:.2%}。收到實際回覆後再重算。</p>"


def downside_note(row):
    """Amounts are already whole-order minor units and include procurement risk in the mean."""

    def money(value):
        return f"{round(value) / 100:,.2f}"

    risk = row["downside"]
    rate = risk["weight_bps"] / BASIS_POINTS_PER_UNIT
    return (
        f"<p>以現在可買的 {money(risk['anchor'])} 為準，"
        f"接下來最多兩次出價，估計有 <strong>{risk['probability']:.1%}</strong> 的機會多付。"
        f"模擬路徑中最多多付 {money(risk['worst'])}。</p>"
        f"<p>把每種結果超過基準的部分乘上機率，合計 {money(risk['loss'])}。"
        f"買方設定的風險加價為 {money(risk['loss'])} × {rate:.2%} ≈ {money(risk['premium'])}。</p>"
        f"<p>預期支出 {money(row['expected'])} ＋ 風險加價 {money(row['risk'])} "
        f"≈ 評分 {money(row['score'])}。加價只影響排名，帳單不會多收這筆費用。</p>"
    )


def audit_panel(audit):
    if not audit:
        return "<aside>舊版紀錄缺少逐項計算，無法重新核對排名。</aside>"

    def amount(value):
        return f"{round(value) / 100:,.2f}"

    def label(row):
        name = escape(row["seller"] or "備援")
        action = "出價" if row["bid"] else "購買"
        return f"{action} {name} · {amount(row['price'])}" + (" · 延後 7 天" if row["delivery"] else "")

    rows = audit["ranking"]
    first = rows[0]
    price = amount(audit["exit_fee"])
    why = "只剩目前成本最低的採購方案，沒有可評分的出價。"
    if len(rows) > 1:
        delta = rows[1]["score"] - first["score"]
        gap = "兩者同分。" if delta == 0 else "差額不到一分。" if delta < 1 else f"首選評分低 {amount(delta)}。"
        why = f"第二名為 {label(rows[1])}，評分 {amount(rows[1]['score'])}。{gap}"

    def cost(row):
        if not row["seller"]:
            return f"備援含全部費用 {amount(row['total'])}"
        return (
            f"貨款 {amount(row['price'] * row['units'])} ＋ 固定費 {amount(row['freight'])}"
            + (f" ＋ 關稅 {amount(row['duty'])}" if "duty" in row else "")
            + f" ＋ 資金成本 {amount(row['funding'])} ＋ 延誤 {amount(row['delay'])} ＝ {amount(row['total'])}"
        )

    def breakdown(row):
        html = f"<p>{cost(row)}</p>"
        if not row["bid"]:
            return html
        source = "最後一次出價表" if row["table"] == "closing" else "一般回覆表"
        match = f"改用較廣的分組，略過 {row['broader_by']} 層" if row["broader_by"] else "採用最細的分組"
        fields = (
            ("價差", "首次讓步", "第二次讓步", "出價進度", "初始價差", "上次出價變動")
            if row["table"] == "closing"
            else ("輪次", "價差", "累計讓步", "首次出價", "出價進度")
        )
        matched = "、".join(fields[: len(row["key"])])
        html += (
            f"<p>相似模擬 {row['samples']:,} 筆，接受 {row['accepted']:,} 筆，退出 {row['walked']:,} 筆。"
            f"{source}依{matched}分組，{match}。查表位置 {escape(row['mode'])} / {escape(str(row['key']))}</p>"
        )
        if row["table"] == "reading":
            w, pool = row["weight"], row["pooled"]
            html = f"<p>{cost(row)}</p>" + (
                f"<p>相似情境 {row['samples']:,} 筆，接受 {row['accepted']:,} 筆，退出 {row['walked']:,} 筆。"
                f"同輪次、價差及交期的整體樣本 {pool[0]:,} 筆，接受 {pool[1]:,} 筆，退出 {pool[2]:,} 筆。"
                f"接受率 ＝ {w:.1%} × {row['accepted'] / row['samples']:.1%} ＋ "
                f"{1 - w:.1%} × {pool[1] / pool[0]:.1%} ≈ {row['accept_rate']:.1%}。"
                f"退出率同法計算，約 {row['walk_rate']:.1%}。分組 {escape(str(row['key']))}</p>"
            )
        if "acceptance" in row:
            html += acceptance_note(row["acceptance"])
        if "profile" in row:
            html += f"<p>本輪試算採用 {JOINT_LABELS[row['profile']]}。</p>"
        if "supplier_read" in row and "acceptance" not in row:
            html += supplier_note(row["supplier_read"])
        if "confidence" in row:
            html += confidence_note(row["confidence"])
        if "desk_risk" in row:
            html += f"<p>工作台的增量風險 {row['desk_risk']:.2%}，另按買方上限把關。</p>"
        for b in row["branches"]:
            event = {
                "accept": "接受",
                "exit": "退出",
                "expired": "還價時已到期",
                "counter": "還價",
                "no_deal": "拒絕新價，原價不可依賴",
                "held": "拒絕新價，原價仍可買",
            }[b["event"]]
            if reason := b.get("original_offer"):
                event = (
                    "拒絕新價，"
                    + {
                        "confirmed": "原價仍可買",
                        "released": "原價已撤回",
                        "unknown": "保價未確認，暫不列入備案",
                        "expired": "等到回覆時原價已到期",
                    }[reason]
                )
            if b["counter"] is not None:
                event += " " + amount(b["counter"])
            if "available" in b:
                live = "、".join(b["available"]) or "僅備援"
                event += f"（等待 {b['wait_seconds']} 秒，可選 {escape(live)}）"
            nxt = b.get("then")
            if nxt:
                event += " → " + label(nxt)
            html += (
                f"<p>{event}　{b['probability']:.3%} × {amount(b['cost'])} ≈ {amount(b['probability'] * b['cost'])}</p>"
            )
            if "loss" in b:
                html += (
                    f"<small>多付部分對試算的影響　{b['probability']:.3%} × {amount(b['loss'])} "
                    f"≈ {amount(b['probability'] * b['loss'])}</small>"
                )
            if b["exits"]:
                html += (
                    f"<small>預期退出次數　{b['probability']:.3%} × {b['exits']:.6f}"
                    f" ≈ {b['probability'] * b['exits']:.6f}</small>"
                )
            if nxt and nxt["bid"]:
                html += f"<details><summary>推算下一次出價</summary>{breakdown(nxt)}</details>"
        if "downside" in row:
            return html + downside_note(row)
        return (
            html + f"<p>預期支出 {amount(row['expected'])} ＋ 退出風險成本 "
            f"（{row['exits']:.6f} 次 × {price}）≈ {amount(row['score'])}</p>"
        )

    status = {
        "available": "可延後 7 天",
        "past_target": "延後會超過交期目標",
        "locked_original": "已鎖定原交期",
        "locked_extended": "已鎖定延後交期",
        "limits": "超出限制",
        "closed": "已無出價機會",
        "disabled": "未授權延後",
    }
    current = "".join(
        f"<p>{label(p)}　{status.get(p.get('extension'), '')}<br>{cost(p)}</p>" for p in audit["purchases"]
    )
    reasons = {"risk": "超過風險上限", "loss": "備援價差超限"}
    omitted = (
        "、".join(
            label(dict(v, bid=True))
            + (
                confidence_note(v["confidence"]).replace("<p>", "<span>").replace("</p>", "</span>")
                if "confidence" in v
                else "（" + reasons.get(v.get("reason"), "樣本不足") + "）"
            )
            for v in audit["unsupported"]
        )
        or "無"
    )
    options = "".join(
        f"<details><summary>{i}　{label(row)}　評分 {amount(row['score'])}</summary>{breakdown(row)}</details>"
        for i, row in enumerate(rows, 1)
    )
    order = audit["inputs"]["order"]
    grid = "、".join(str(x) + "%" for x in audit["grid"])
    part = "風險加價" if "downside" in first else "退出風險"
    charge = "風險加價" if "downside" in first else "退出風險成本"
    how = (
        "每條路徑只在最後採購時計算多付的部分。接到實際回覆後，重新查詢還可買到的最低價。"
        if "downside" in first
        else f"每次退出按 {price} 計算，用來排序，不計入貨款。預期退出次數包括最多再一次出價的風險。"
    )
    return f"""<section class="trace"><h2>為什麼選這個方案？</h2>
    <p>預期支出 {amount(first["expected"])} ＋ {charge} {amount(first["risk"])}
    ≈ 評分 {amount(first["score"])}。{why}</p>
    <p>{how}</p>
    <details><summary>查看每家報價、出價限制與未評分方案</summary>
    <p>數量上限 {order["max_units"]} 件，最晚第 {order["latest_days"]} 天交付。
    資金成本按年利率 {order["annual_bps"] / 100}% 和預付天數除以 365 計算，進位到分。
    超過目標日每天增加 {amount(order["late_per_day"])}。</p>
    <p>按現價的 {grid} 試算，向下取到分。出價不能倒退，若上次遭明確拒絕，須提高出價或改選其他方案。
    單價上限 {amount(audit["inputs"]["ceiling"])}。現買只取總成本最低者參與排名。</p>
    {current}<p>排除的方案　{omitted}</p></details>
    <details><summary>展開全部 {len(rows)} 個方案的排名與計算</summary>
    <p>逐條路徑以回應機率乘上預期成本，加總後再計{part}。評分越低越好，排名用未四捨五入的數字。
    平手時依序優先退出較少、直接買、少改條件、較低單價及供應商代號。</p>{options}</details></section>"""


def render(data):
    def money(cents):
        return f"{cents // 100:,}.{cents % 100:02d}"

    def stamp(x):
        return datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    d = data
    first = d["suggestion"]
    now = d["immediate"]
    actions = {"bid": "提出還價", "accept": "接受現價", "cover": "核對備援採購"}
    warnings = {
        "beyond_target": "約定交期超過目標日",
        "payment_before_receipt": "收貨前須付款",
        "verify_cover": "需另外確認備援採購仍可用",
        "outside_benchmark_scale": "幣別、數量或價格超出模擬評估範圍",
    }
    status = "示範資料 · 固定回放" if d["demo"] else "已確認報價 · 唯讀副本"
    warning = "　／　".join(warnings[f] for f in d["flags"])
    if warning:
        warning = f"<aside>{warning}</aside>"

    def panel(item, label):
        seat = escape(item["seller"] or "備援")
        title = actions[item["action"]]
        condition = "延後交貨 7 天，仍在目標內" if item["terms"] else "沿用原條件"
        if item["action"] == "cover":
            condition = "假設目標日到貨，含全部費用"
        return f"""<article><small>{label}</small><h2>{seat}　{title}</h2>
        每件 <strong>{money(item["price"])}</strong> × {item["units"]} 件
        <p>{condition}</p><p>第 {item["lead"]} 天交貨 · 第 {item["pay"]} 天付款</p>
        <div>現金支出含固定費用及關稅 <b>{money(item["cash"])}</b></div>
        <div>資金成本 <b>{money(item["funding"])}</b></div><div>延期費 <b>{money(item["delay"])}</b></div>
        <div class="total">若成交的總成本 <b>{money(item["total"])}</b></div></article>"""

    forecast = d["forecast"]
    timing = d.get("audit", {}).get("inputs", {}).get("timing")
    note = ""
    if forecast:
        note = f"""<p>模型預測接受率 {forecast["deal"]:.1%}，退出率 {forecast["walk"]:.1%}。
        估算依據為 {forecast["samples"]:,} 筆相似的模擬出價。</p>"""
        if "acceptance" in d:
            note = acceptance_note(d["acceptance"])
        if timing and any(w.get("late_bps") for w in timing["windows"]):
            note += "<p>以下備援比較採最長等待時間。期望成本則按各種等待時間的機率加權。</p>"
        if risk := forecast.get("last_bid"):
            condition = "未成交且報價到期" if risk["expires_now"] else "這家供應商退出"
            if timing:
                condition = "這家供應商退出或原價不再可用"
            if refusal := forecast.get("if_declined"):
                status_text = "仍可按原價買" if refusal["held"] else "不把原價當作可用選項"
                next_seller = escape(refusal["seller"] or "備援")
                note += f"<p>如果只拒絕新價，{status_text}。最低成本為 {next_seller} 的 {money(refusal['total'])}。</p>"
            note += f"""<aside><b style="float:none">最後一次出價</b>　若{condition}，
            下一輪最低可用採購成本為 {money(risk["fallback_total"])}，
            比現在直接買多 {money(risk["extra_if_lost"])}。
            計入{"風險加價" if "downside" in d else "退出風險"}後，再出價的估計優勢為 {money(risk["score_margin"])}。
            請先確認備用方案與可承受的損失。</aside>"""
    if "downside" in d:
        ranked = d["audit"]["ranking"]
        chosen = ranked[0]
        explanation = "<h2>這次議價可能多付多少？</h2>"
        if chosen["bid"]:
            explanation += downside_note(chosen)
        elif len(ranked) > 1:
            alt = ranked[1]
            explanation += (
                f"<p>建議直接買。次選方案向 {escape(alt['seller'])} 出價 {money(alt['price'])}。這是它的風險。</p>"
                + downside_note(alt)
            )
        else:
            explanation += "<p>目前只剩直接採購，沒有符合限制且可評估的出價。</p>"
        note = explanation + note
        if "appetite" in d:
            note = appetite_note(d["appetite"], money) + note
    if d.get("profiles"):
        strategy = "讀牌試算" if d["strategy"] == "reader" else "只看整體機率的對照組"
        signal = {
            "decline": "明確拒絕，原價保留",
            "stall": "維持原價",
            "small": "讓步較小",
            "split": "對半分價差",
            "partial": "部分讓步",
            "large": "讓步超過一半",
        }
        if d["strategy"] in ("payoff", "calibrated"):
            strategy = "收益校準" if d["strategy"] == "calibrated" else "出價得失試算"
            rates = decision_rates(d)
            blend = ""
            if rates and rates["components"]:
                table = "".join(
                    f"<tr><td>{JOINT_LABELS[c['profile']]}</td><td>{c['weight']:.2%}</td>"
                    f"<td>{c['deal']:.2%}</td><td>{c['walk']:.2%}</td></tr>"
                    for c in rates["components"]
                )
                blend = (
                    f"<p><b>綜合各種打法後，這次出價估計有 {rates['deal']:.2%} 機會直接成交，"
                    f"{rates['walk']:.2%} 機會讓對方退出。</b>事後核對成交預測時，採用這個加權成交率。</p>"
                    "<details><summary>這個機率怎麼算？</summary>將各種打法的機率乘以對應回覆率，再加總。"
                    "<table><thead><tr><th>打法</th><th>機率</th><th>接受</th><th>退出</th></tr></thead>"
                    f"<tbody>{table}</tbody></table></details>"
                )
            note = payoff_note(d["payoff"]) + blend + "<h2>選定方案所用的單一模型</h2>" + note
            note += "<p>以下估價與回覆率按該方案的原始模型列出。上方決策已另外考慮讀錯的可能。</p>"
            note += (
                "<details><summary>上一版如何判斷？此處僅用於分組校準</summary>"
                + joint_note(d["market"])
                + "</details>"
            )
        if d["strategy"] in ("joint", "trust"):
            strategy = "市場與個別供應商"
            note += joint_note(d["market"])
        if d["strategy"] in ("acceptance", "dynamic"):
            strategy = "動態風險定價" if d["strategy"] == "dynamic" else "成交機率校準"
            if "appetite" in d:
                strategy = "動態風險偏好"
            market = d["market"]
            note += (
                f"<p>最近 {len(market['history'])} 張訂單中有 {market['n']} 次可用的首輪回覆。"
                "每次出價和下一輪試算都重新估計。若樣本不足就沿用 RC2。</p>"
                "<details><summary>市場與個別權重怎麼來？</summary>"
                f"<p>權重依序代表{'、'.join(JOINT_LABELS[k] for k in market['profiles'])}。"
                f"起始比重 {weights(market['prior'])}，每張訂單先朝起點回調，市場回調 {market['reset']:.1%}，"
                f"個別供應商回調 {market['local_reset']:.1%}。再用觀察到的回覆更新。</p>"
                f"<p>整體市場權重 {weights(market['population'])}。</p>"
            )
            for seat, info in market["suppliers"].items():
                note += (
                    f"<p>{escape(seat)} 的個別權重 {weights(info['local'])}，"
                    f"個別占 {info['weight']:.1%}，其餘參考市場。合併後為 {weights(info['combined'])}。</p>"
                )
            note += "</details>"
        if d["strategy"] == "stream":
            strategy = "市場變化試算"
            note += market_note(d["market"])
        if d["strategy"] == "adaptive":
            strategy = "逐筆檢查讀牌"
            note += confidence_note(d["confidence"])
        note += f"<h2>{strategy} · 本單看到了什麼？</h2>"
        for seat, read in d["profiles"].items():
            moves = []
            for obs in read["evidence"]:
                moves.append(
                    f"原價 {money(obs['ask'])}，我方出 {money(obs['bid'])}，回覆 {money(obs['reply'])}，"
                    f"讓了價差的 {obs['closed']:.1%}（{signal[obs['signal']]}）"
                )
            empty = (
                "尚未回覆，參考市場和已確認的往來紀錄。"
                if d["strategy"] in ("joint", "trust", "payoff", "calibrated", "acceptance", "dynamic")
                else "還沒有回覆，先參考整體樣本。"
            )
            note += f"<p><strong>{escape(seat)}</strong>　" + (" → ".join(moves) or empty) + "</p>"
        if d["strategy"] in ("joint", "trust", "payoff", "calibrated", "acceptance", "dynamic"):
            note += "<p>本單確認後才會更新跨單紀錄。推演中的還價只用來比較方案。</p>"
        elif d["strategy"] == "stream":
            note += "<p>前面訂單的首輪回覆用來選模型，本單的讓價紀錄用來估計下一步。</p>"
        elif d["strategy"] in ("reader", "adaptive"):
            note += (
                "<p>價差是原價減我方出價。只看這筆訂單，對半分價差單獨計算。"
                "相似樣本不足 60 筆就擴大分組。相似組權重為筆數除以（筆數＋100），其餘用整體樣本。"
                "沒有可用線索或遇到單純拒絕時，用整體機率。</p>"
            )
        else:
            note += "<p>只用輪次、價差和交期估算機率，前面觀察到的讓步幅度僅供檢視。</p>"
    reasons = {
        "blocked": "工作台已停用此報價",
        "expired": "已到期",
        "exit": "已退出",
        "mandate": "超出預算、單價、數量或交期限制",
        "unheld": "原價未保留",
    }
    for seat, reason in d.get("excluded", {}).items():
        note += f"<p>已排除 {escape(seat)}（{reasons[reason]}）。</p>"
    local = d.get("local_estimate")
    if local:
        if local["status"] == "reference_only":
            note += f"""<p>同市場歷史估計接受率 {local["probability"]:.1%}，依據 {local["support"]} 筆同組還價，
            賣家歷史共 {local["seller_samples"]} 筆。只供比較，未改變出價。</p>"""
        else:
            note += "<p>這個價格或輪次的歷史樣本不足。</p>"
    timing_header = "最後時段"
    details = {}
    if timing:
        timing_header = "到期時間 UTC ／ 預估等待 ／ 拒絕後原價"
        holds = {"confirmed": "確認保留", "released": "不保留", "unknown": "未確認"}
        for w in timing["windows"]:
            wait = f"{w['reply_seconds']} 秒"
            if w.get("late_bps"):
                wait += f"（{1 - w['late_bps'] / 10000:.1%}）或 {w['late_seconds']} 秒（{w['late_bps'] / 10000:.1%}）"
            details[w["seller"]] = f"{stamp(w['expires_at'])} ／ {wait} ／ {holds[w['hold']]}"
            if w.get("refusal_bps"):
                note += f"<p>假設 {escape(w['seller'])} 有 {w['refusal_bps'] / 10000:.1%} 的還價情形改為直接拒絕。</p>"
        if timing.get("risk"):
            note += f"<p>工作台的增量風險上限 {timing['risk']['cap']:.2%}，和模擬退出率分開計算。</p>"
        if "max_extra" in timing:
            note += f"<p>假設對方在最長等待後退出，改買的額外成本不得超過 {money(timing['max_extra'])}。</p>"
        note += """<p>出一次價用掉一次機會，立即回覆可以是 0 秒。等待時間是試算假設。
        未確認保留的原價不列入拒絕後的備案。即使確認保留，到期或對方退出後也不能沿用。
        收到新報價時請更新條件並重算。</p>"""
    rows = "".join(
        f"<tr><td>{escape(k)}</td><td>{money(v['price'])}</td><td>{v['turn']}</td>"
        f"<td>{details.get(k, v['through'])}</td></tr>"
        for k, v in d["quotes"].items()
    )
    alternate = ""
    if d.get("payoff_audit", {}).get("alternative"):
        alternate = (
            "<details><summary>另一套模型的原始排名與分支</summary>"
            + audit_panel(d["payoff_audit"]["alternative"])
            + "</details>"
        )
    expiry = d["valid_until_exclusive"]
    validity = (
        f"自 {stamp(expiry)} 起或任一條件變動時失效。"
        if expiry is not None
        else "已無有效報價，請另行確認備援採購金額。"
    )
    return f"""<!doctype html>
<html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>TradeFlow 3.8 ｜ 採購覆核</title>
<style>
*{{box-sizing:border-box}}body{{margin:auto;background:#f2f5f3;color:#143449;font:16px/1.6 system-ui,sans-serif;
font-variant-numeric:tabular-nums}}header{{color:white;background:#102f42;border-top:5px solid #2ecead}}
main,header section{{max-width:990px;margin:auto;padding:26px 5%}}small{{font-weight:700;letter-spacing:.07em}}
header small{{color:#86dfd2}}h1,h2,p{{margin:6px 0}}h1{{font-size:clamp(24px,4vw,34px)}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:15px;margin:15px 0}}
article,aside,details{{border:1px solid #d5e0dc;border-radius:10px;background:white;padding:20px}}
article:first-child{{border-top:4px solid #007967}}article small,strong{{color:#057563}}
strong{{font-size:1.5rem}}b{{float:right}}article div{{padding:6px 0}}.total{{border-top:1px solid #c6d5d4}}
aside{{background:#fff0d6;color:#7c3b13;margin:12px 0}}details{{margin:17px 0}}
summary{{cursor:pointer;font-weight:700}}table{{width:100%;text-align:right;border-collapse:collapse}}
th,td{{padding:8px 4px;border-bottom:1px solid #d5e0dc}}th:first-child,td:first-child{{text-align:left}}
.trace{{overflow-wrap:anywhere}}.trace details details{{padding:10px;margin:8px 0}}
footer{{color:#475d68;font-size:.9rem}}@media(max-width:680px){{.grid{{grid-template-columns:1fr}}th,td{{font-size:14px}}}}
</style><header><section><small>TRADEFLOW　/　CORE 3.8　 ·　{status}</small>
<h1>採購覆核　·　{escape(d["currency"])}</h1>
已出價 {d["clock"]} / 3　 ·　交期目標 {d["target_days"]} 天　 ·　現金上限 {money(d["budget"])}
</section></header><main>
<b style="float:none">僅供人工覆核</b>　沒有發出訊息或下單。{warning}
<div class="grid">{panel(first, "建議動作")}{panel(now, "立即採購的比較基準")}</div>
<h2>估計最終成本　{money(d["expected_cost"])}</h2>
<p>預估值按各種回覆的機率計算，包含後續還價與備援採購成本。</p>
{note}{audit_panel(d.get("audit"))}{alternate}<details open><summary>報價、回覆與期限</summary><table><thead><tr>
<th>供應商</th><th>單價</th><th>已談輪數</th><th>{timing_header}</th></tr></thead><tbody>{rows}</tbody></table></details>
<footer>建立於 {stamp(d["recorded_at"])}<br>{validity}
使用前請核對工作台最新報價、付款與交期。</footer></main></html>"""
