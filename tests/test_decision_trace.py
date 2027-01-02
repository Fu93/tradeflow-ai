"""Exercise the public audit trail independently of hidden simulated responses."""

from copy import deepcopy
from dataclasses import replace
import json

from playwright.sync_api import sync_playwright
import pytest

from research import lab
from src.engine.trace import audit
from src.pilot import __main__ as cli
from src.pilot.card import render
from src.pilot.review import review
from src.pilot.verify import verify


def check_cost(row, fee):
    assert row["total"] == row["price"] * row["units"] + row["freight"] + row["funding"] + row["delay"]
    if not row["bid"]:
        assert row["expected"] == pytest.approx(row["total"])
        assert row["exits"] == 0
        return
    paths = row["branches"]
    assert sum(b["probability"] for b in paths) == pytest.approx(1)
    expected = exits = 0
    for b in paths:
        if b["event"] == "accept":
            amount = row["total"]
            assert round(b["probability"] * row["samples"]) == row["accepted"]
        else:
            check_cost(b["then"], fee)
            amount = b["then"]["expected"]
            exits += b["probability"] * (b["then"]["exits"] + int(b["event"] == "exit"))
        assert b["cost"] == amount
        expected += b["probability"] * amount
    assert row["expected"] == pytest.approx(expected)
    assert row["exits"] == pytest.approx(exits)
    assert row["score"] == pytest.approx(expected + fee * exits)


@pytest.mark.parametrize("example", lab.EXAMPLES)
def test_audit_all_candidates(example):
    case = lab.build(*example)
    for node in case["nodes"]:
        receipt = node["audit"]
        rows = receipt["ranking"]
        assert len(rows) == node["considered"]
        assert [r["score"] for r in rows] == sorted(r["score"] for r in rows)
        assert node["actions"][node["pick"]]["rank"] == 0
        assert min(p["total"] for p in receipt["purchases"]) == next(r["total"] for r in rows if not r["bid"])
        for a in node["actions"]:
            assert a["score"] == round(rows[a["rank"]]["score"])
        for r in rows:
            check_cost(r, receipt["exit_fee"])
        for hidden in ('"floor"', '"draws"', '"outcome"', '"winner"'):
            assert hidden not in json.dumps(receipt)


def test_inconsistent_plan_is_not_explained():
    case = lab.scenario(*lab.EXAMPLES[0])
    position = lab.conservative(lab.Book(case.board, case.packages, lab.LIMITS)).start()
    model = lab.ClosingMenus()
    rows = lab.Negotiator(model, lab.EXIT_COST).rank(position)
    rows[0] = replace(rows[0], expected=rows[0].expected + 1, score=rows[0].score + 1)
    with pytest.raises(ValueError, match="disagree"):
        audit(position, case.packages.order, model, lab.EXIT_COST, rows)


def test_record_replays_and_fails_if_changed():
    result = cli.demo()
    assert verify(result) == 1
    assert "supplier-" not in json.dumps(result)
    assert "退出風險成本" in render(result)
    assert "未評分方案" in render(result)
    for field in ("price", "total", "accepted", "risk", "score"):
        changed = deepcopy(result)
        changed["audit"]["ranking"][0][field] += 1
        with pytest.raises(ValueError, match="mismatch"):
            verify(changed)
    for key in ("forecast", "immediate", "suggestion", "audit", "order", "rank", "fee"):
        changed = deepcopy(result)
        if key == "audit":
            changed[key]["ranking"][0]["branches"][0]["probability"] += 0.01
        elif key == "rank":
            changed["audit"]["ranking"].reverse()
        elif key == "fee":
            changed["audit"]["inputs"]["exit_per_unit"] += 1
        elif key == "order":
            changed["audit"]["inputs"]["order"]["annual_bps"] += 100
        elif key == "forecast":
            changed[key]["deal"] = 0
        else:
            changed[key]["funding"] += 1
        with pytest.raises(ValueError):
            verify(changed)


def test_closed_and_locked_orders_replay():
    d = json.loads(cli.DEMO.read_text())
    p = d["plan"]
    p["locked_delivery"] = ["B"]
    for clock in (1, 2, 3):
        p["clock"] = clock
        data = review(d["snapshot"], p, d["as_of"], demo=True)
        assert verify(data) == 1
        entries = data["audit"]["purchases"]
        assert entries[1]["extension"] == ("closed" if clock == 3 else "locked_extended")
    assert len(data["audit"]["ranking"]) == 1
    assert data["audit"]["ranking"][0]["exits"] == 0


def test_browser_explains_decision_and_exports_only_observed_rounds(tmp_path):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        def download():
            with page.expect_download() as item:
                page.click("#export")
            item.value.save_as(tmp_path / "session.json")
            return json.loads((tmp_path / "session.json").read_text())

        page.goto(lab.OUTPUT.as_uri() + "#zh")
        assert "$3.49" in page.inner_text(".proof")
        first = download()
        assert len(first["rounds"]) == 1 and first["rounds"][0]["observed"] is None
        assert verify(first) == 1
        for _ in range(2):
            page.click("#allOptions summary")
            page.click("#constraints summary")
            page.locator("#math > details summary").first.click()
            page.locator("#math .branch details summary").first.click()
            assert page.locator("[data-rank]").count() == 25
            for width in (320, 390, 768, 1280):
                page.set_viewport_size(dict(width=width, height=900))
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
            page.click('[data-rank="1"]')
            assert "$7.60" in page.inner_text("#math")
            assert "$7.12" in page.inner_text("#preview")
            page.click("#lang")
        page.click("#play")
        page.click("#play")
        page.click("#allOptions summary")
        assert "79 筆" in page.inner_text("#math") and "$842.96" in page.inner_text("#math")
        assert "$0.25" in page.inner_text(".proof")
        assert "$16.09" in page.inner_text("#lastRisk")
        assert "$162.69" in page.inner_text("#lastRisk")
        page.click("#play")
        page.select_option("#trailRound", "0")
        assert "$8.85" in page.inner_text("#evidence")
        record = download()
        assert verify(record) == 3
        record["rounds"][0]["observed"]["reply"] -= 1
        with pytest.raises(ValueError):
            verify(record)
        target = tmp_path / "card.html"
        target.write_text(render(cli.demo()))
        page.goto(target.as_uri())
        page.locator(".trace details").evaluate_all("items=>items.forEach(e=>e.open=true)")
        for width in (320, 1280):
            page.set_viewport_size(dict(width=width, height=920))
            assert page.evaluate("document.body.scrollWidth<=innerWidth")
        assert not errors
        browser.close()


def test_trace_on_fresh_standard_and_clearance_orders():
    """Reconcile every candidate on the chosen path, even after an exit or expiry."""
    positions = candidates = 0
    for seed, mode in ((4931, "original"), (4932, "clearance")):
        for index in range(60):
            case = lab.scenario(seed, index, mode)
            pos = lab.conservative(lab.Book(case.board, case.packages, lab.LIMITS)).start()
            while True:
                model = lab.ClosingMenus()
                ranked = lab.Negotiator(model, lab.EXIT_COST).rank(pos)
                record = audit(pos, case.packages.order, model, lab.EXIT_COST, ranked)
                for row in record["ranking"]:
                    check_cost(row, record["exit_fee"])
                positions += 1
                candidates += len(record["ranking"])
                move = ranked[0].proposal
                step, _ = lab.resolve_step(case, pos, move)
                if step.outcome not in ("counter", "walk", "deadline"):
                    break
                pos = pos.advance(move, step.reply)
    assert (positions, candidates) == (228, 3018)
