"""Independent shape diagnostic and secondary fixed-rule purchase trial."""

import json

import pytest

from research import acceptance_bound as capped, acceptance_inspection as shape, acceptance_study as study


def test_frozen_menu_bound_only_lowers_and_keeps_non_deals_in_proportion():
    menu = ((710, 0.65, 0.07, ((0.28, 850),)), (750, 0.72, 0.14, ((0.14, 870),)), (805, 0.6, 0.2, ((0.2, 860),)))
    revised = capped.bound(menu)
    assert [r[1] for r in revised] == [0.6] * 3
    assert revised[0][2] == pytest.approx(0.08)
    assert revised[0][3][0][0] == pytest.approx(0.32)
    assert revised[1][2] == pytest.approx(0.2)
    assert revised[2] == menu[2]
    assert capped.bound(revised) == revised
    assert capped.bound(((750, 1.0, 0.0, ()), menu[-1]))[0][1] == 1


def test_independent_menu_inspection_replays_selected_offers():
    counts = shape.audit(study.load(study.BIDS))
    assert counts == json.loads(shape.OUTPUT.read_text())
    assert sum(c["follow"]["comparable"] for c in counts.values()) == 8967


def test_fresh_price_bound_trial_replays():
    rows = study.load(capped.ORDERS_FILE)
    report = capped.summarize(rows)
    assert report == json.loads(capped.REPORT.read_text())
    assert not set(r["seed"] for r in rows).intersection(s for _, s in study.jobs())
    assert capped.block((study.PRIMARY[0], capped.PANELS[0])) == rows[: study.ORDERS]
    with pytest.raises(ValueError):
        capped.summarize(rows[1:])
