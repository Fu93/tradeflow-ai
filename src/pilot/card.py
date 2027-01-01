"""Portable, self-contained review. No messages, raw supplier IDs or tracking."""

from datetime import datetime, timezone
from html import escape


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
            f" ＋ 資金成本 {amount(row['funding'])} ＋ 延誤 {amount(row['delay'])} ＝ {amount(row['total'])}"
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
                event = "拒絕新價，" + {
                    "confirmed": "原價仍可買",
                    "released": "原價已撤回",
                    "unknown": "保價未確認，暫不列入備案",
                    "expired": "等到回覆時原價已到期",
                }[reason]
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
            if b["exits"]:
                html += (
                    f"<small>預期退出次數　{b['probability']:.3%} × {b['exits']:.6f}"
                    f" ≈ {b['probability'] * b['exits']:.6f}</small>"
                )
            if nxt and nxt["bid"]:
                html += f"<details><summary>推算下一次出價</summary>{breakdown(nxt)}</details>"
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
    omitted = "、".join(label(dict(v, bid=True)) for v in audit["unsupported"]) or "無"
    options = "".join(
        f"<details><summary>{i}　{label(row)}　評分 {amount(row['score'])}</summary>{breakdown(row)}</details>"
        for i, row in enumerate(rows, 1)
    )
    order = audit["inputs"]["order"]
    grid = "、".join(str(x) + "%" for x in audit["grid"])
    return f"""<section class="trace"><h2>為什麼選這個方案？</h2>
    <p>預期支出 {amount(first["expected"])} ＋ 退出風險成本 {amount(first["risk"])}
    ≈ 評分 {amount(first["score"])}。{why}</p>
    <p>每次退出按 {price} 計算，用來排序，不計入貨款。預期退出次數包括最多再一次出價的風險。</p>
    <details><summary>查看每家報價、出價限制與未評分方案</summary>
    <p>數量上限 {order["max_units"]} 件，最晚第 {order["latest_days"]} 天交付。
    資金成本按年利率 {order["annual_bps"] / 100}% 和預付天數除以 365 計算，進位到分。
    超過目標日每天增加 {amount(order["late_per_day"])}。</p>
    <p>按現價的 {grid} 試算，向下取到分。上次出價是下限，也列入比較。
    單價上限 {amount(audit["inputs"]["ceiling"])}。現買只取總成本最低者參與排名。</p>
    {current}<p>缺乏模擬資料而排除的方案　{omitted}</p></details>
    <details><summary>展開全部 {len(rows)} 個方案的排名與計算</summary>
    <p>逐條路徑以回應機率乘上預期成本，加總後再計退出風險。評分越低越好，排名用未四捨五入的數字。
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
        <div>現金支出含固定費用 <b>{money(item["cash"])}</b></div>
        <div>資金成本 <b>{money(item["funding"])}</b></div><div>延期費 <b>{money(item["delay"])}</b></div>
        <div class="total">若成交的總成本 <b>{money(item["total"])}</b></div></article>"""

    forecast = d["forecast"]
    timing = d.get("audit", {}).get("inputs", {}).get("timing")
    note = ""
    if forecast:
        note = f"""<p>模型預測接受率 {forecast["deal"]:.1%}，退出率 {forecast["walk"]:.1%}。
        估算依據為 {forecast["samples"]:,} 筆相似的模擬出價。</p>"""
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
            計入退出風險後，再出價的估計優勢為 {money(risk["score_margin"])}。
            請先確認備用方案與可承受的損失。</aside>"""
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
            details[w["seller"]] = f"{stamp(w['expires_at'])} ／ {w['reply_seconds']} 秒 ／ {holds[w['hold']]}"
        note += """<p>出一次價用掉一次機會，立即回覆可以是 0 秒。等待時間是試算假設。
        未確認保留的原價不列入拒絕後的備案。即使確認保留，到期或對方退出後也不能沿用。
        收到新報價時請更新條件並重算。</p>"""
    rows = "".join(
        f"<tr><td>{escape(k)}</td><td>{money(v['price'])}</td><td>{v['turn']}</td>"
        f"<td>{details.get(k, v['through'])}</td></tr>"
        for k, v in d["quotes"].items()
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
{note}{audit_panel(d.get("audit"))}<details open><summary>報價、回覆與期限</summary><table><thead><tr>
<th>供應商</th><th>單價</th><th>還價次數</th><th>{timing_header}</th></tr></thead><tbody>{rows}</tbody></table></details>
<footer>建立於 {stamp(d["recorded_at"])}<br>自 {stamp(d["valid_until_exclusive"])} 起或任一條件變動時失效。
使用前請核對工作台最新報價、付款與交期。</footer></main></html>"""
