"""Architecture rules should fail on bad edges, even without importing the application."""

import json
import subprocess
import sys

import pytest

from scripts.check_architecture import ROOT, modules, violations


def test_repository_graph():
    graph = modules(ROOT)
    assert {"src.pilot.review", "src.engine.policy", "src.engine.decision", "src.sim"} <= graph.keys()
    assert not violations(graph)


def test_indirect_import_and_relative_submodule_are_resolved(tmp_path):
    for name, body in {
        "src/__init__.py": "",
        "src/pilot/__init__.py": "",
        "src/pilot/review.py": "from ..engine import helper",
        "src/engine/__init__.py": "",
        "src/engine/helper.py": "def later():\n    from src import sim",
        "src/sim/__init__.py": "",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    errors = violations(modules(tmp_path))
    assert "Decision boundary: src.pilot.review -> src.engine.helper -> src.sim" in errors


@pytest.mark.parametrize(
    "source,target",
    [
        ("src.engine.policy", "src.pilot.review"),
        ("src.engine.position", "research.lab"),
        ("src.config.heuristics", "src.engine.exchange"),
        ("src.desk.service", "src.pilot.loop"),
        ("src.desk.service", "src.sim.exchange"),
        ("src.pilot.review", "src.pilot.journal"),
        ("src.pilot.verify", "src.pilot.confirmed"),
        ("src.pilot.verify", "src.pilot.intake"),
        ("src.pilot.report", "src.pilot.mandate"),
        ("src.engine.policy", "src.engine.decision"),
        ("src.engine.reserve", "src.engine.position"),
        ("src.pilot.loop", "sqlite3"),
        ("src.pilot.intake", "smtplib"),
        ("src.pilot.journal", "requests"),
        ("src.pilot.report", "src.transport"),
        ("src.engine.decision", "src.legacy.orchestrator"),
    ],
)
def test_forbidden_boundaries(source, target):
    assert violations({source: {target}})


def test_indirect_cycle_and_allowed_storage():
    graph = {
        "src.pilot.__main__": {"src.pilot.confirmed", "src.pilot.journal", "src.pilot.review"},
        "src.pilot.confirmed": {"sqlite3"},
        "src.pilot.journal": {"sqlite3"},
        "src.pilot.review": {"src.engine.policy"},
        "src.engine.policy": {"src.engine.exchange"},
        "src.engine.exchange": set(),
        "src.app.demo_data": {"src.sim.scenarios"},
    }
    assert not violations(graph)
    graph["src.engine.exchange"].add("src.engine.policy")
    assert any("Decision cycle" in error for error in violations(graph))


def test_planning_and_replay_work_without_database_or_simulator_imports():
    # A fresh interpreter also exercises the package's lazy imports.
    code = """
import json, sys
from pathlib import Path
from src.pilot.loop import QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify
sample = json.loads(Path('data/eval/core_v38_demo.json').read_text())
args = sample['snapshot'], sample['plan'], sample['as_of']
reviewed = review(*args, demo=True)
assert verify(reviewed) == 1
assert QuoteLoop(*args, demo=True).explain() == reviewed
for name in ['src.sim', 'src.legacy', 'src.transport', 'src.desk', 'src.app', 'sqlite3', 'research']:
    assert name not in sys.modules, name
"""
    subprocess.run([sys.executable, "-S", "-c", code], cwd=ROOT, check=True)


def test_walkthrough_embeds_the_complete_published_ranking():
    page = (ROOT / "docs/demo/architecture.html").read_text(encoding="utf-8")
    record = json.loads((ROOT / "results/core_v38_demo.json").read_text(encoding="utf-8"))
    rows = json.loads(page.split('<script type="application/json" id="ranking">')[1].split("</script>")[0])
    assert len(rows) == 17
    assert rows == record["audit"]["ranking"]
    assert "default-src 'none'" in page
