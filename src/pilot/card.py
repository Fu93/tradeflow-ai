"""Portable, self-contained review. No messages, raw supplier IDs or tracking."""

from datetime import datetime, timezone
from html import escape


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
    note = ""
    if forecast:
        note = f"""<p>模型預測接受率 {forecast["deal"]:.1%}，退出率 {forecast["walk"]:.1%}。
        估算依據為 {forecast["samples"]:,} 筆相似的模擬出價。</p>"""
        if risk := forecast.get("last_bid"):
            condition = "未成交且報價到期" if risk["expires_now"] else "這家供應商退出"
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
    rows = "".join(
        f"<tr><td>{escape(k)}</td><td>{money(v['price'])}</td><td>{v['turn']}</td><td>{v['through']}</td></tr>"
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
footer{{color:#475d68;font-size:.9rem}}@media(max-width:680px){{.grid{{grid-template-columns:1fr}}th,td{{font-size:14px}}}}
</style><header><section><small>TRADEFLOW　/　CORE 3.8　 ·　{status}</small>
<h1>採購覆核　·　{escape(d["currency"])}</h1>
時段 {d["clock"]} / 3　 ·　交期目標 {d["target_days"]} 天　 ·　現金上限 {money(d["budget"])}
</section></header><main>
<b style="float:none">僅供人工覆核</b>　沒有發出訊息或下單。{warning}
<div class="grid">{panel(first, "建議動作")}{panel(now, "立即採購的比較基準")}</div>
<h2>估計最終成本　{money(d["expected_cost"])}</h2>
<p>預估值按各種回覆的機率計算，包含後續還價與備援採購成本。</p>
{note}<details open><summary>報價與剩餘時段</summary><table><thead><tr>
<th>供應商</th><th>單價</th><th>還價次數</th><th>最後時段</th></tr></thead><tbody>{rows}</tbody></table></details>
<footer>建立於 {stamp(d["recorded_at"])}<br>自 {stamp(d["valid_until_exclusive"])} 起或任一條件變動時失效。
使用前請核對工作台最新報價、付款與交期。</footer></main></html>"""
