"""Replay decisions retain the source threshold without rerunning a model."""
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "toolkit" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_real_demo as demo
import build_real_evidence as evidence
import recompute_radioactive as radioactive


def _write_report(base, p, alpha=0.05):
    base.mkdir(parents=True, exist_ok=True)
    detection = {
        "p_value": p, "score": 1.0, "n": 4,
        "decision": "watermarked" if p < alpha else "clean",
        "alpha": alpha,
        "detail": {"alpha": alpha, "evidence": {"kind": "pairs", "pairs": []}},
    }
    (base / "report.json").write_text(json.dumps({
        "seed": 42, "detection": detection,
    }), encoding="utf-8")
    (base / "manifest.json").write_text("{}", encoding="utf-8")


def test_builder_separates_source_and_replay_decisions(tmp_path, monkeypatch):
    method = "canary_memory"
    monkeypatch.setattr(demo, "ROOT", tmp_path)
    monkeypatch.setattr(demo, "OUT", tmp_path / "replay.json")
    monkeypatch.setattr(demo, "META", {method: evidence.META[method]})
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    strong = tmp_path / "work/real_evidence_qwen50" / method
    _write_report(strong, 0.01835)
    _write_report(tmp_path / "work/real_grid_qwen" / method / "rho0.5/seed42", 0.01835)
    _write_report(tmp_path / "work/real_boundary/weak" / method / "rho0.1/seed42", 0.01)
    _write_report(tmp_path / "work/real_boundary/clean" / method / "rho0/seed42", 0.002)

    assert demo.main() == 0
    data = json.loads(demo.OUT.read_text(encoding="utf-8"))
    conditions = data["methods"][method]["conditions"]
    for cid, expected in [("strong", "clean"), ("weak", "clean"), ("clean", "watermarked")]:
        condition = conditions[cid]
        assert condition["alpha"] == data["meta"]["alpha"] == 0.01
        assert condition["decision"] == expected
        assert condition["source_alpha"] == condition["detail"]["alpha"] == 0.05
        assert condition["source_decision"] == "watermarked"
        assert condition["seeds"][0]["decision"] == expected
        assert condition["seeds"][0]["source_alpha"] == 0.05
    # Missing p is unclassified rather than silently treated as a negative.
    assert demo.replay_fields(None, 0.05, None)["decision"] is None


def test_shipped_replay_cases_use_explicit_threshold():
    data = json.loads((ROOT / "demo/llm/webdemo/real_demo.json").read_text(encoding="utf-8"))
    conditions = [c for m in data["methods"].values() for c in m["conditions"].values()]
    assert len(conditions) == 15
    seeds = []
    for condition in conditions:
        assert condition["detail"]["alpha"] == condition["source_alpha"]
        seeds.extend(condition["seeds"])
    # The content-memory negative control retains ten seeds; other cases have two.
    assert len(seeds) == 38
    for item in conditions + seeds:
        assert item["alpha"] == data["meta"]["alpha"]
        assert item["decision"] == ("watermarked" if item["p"] < item["alpha"] else "clean")
        assert item["source_decision"] == (
            "watermarked" if item["p"] < item["source_alpha"] else "clean")


def test_replay_viewer_renders_recorded_decision_and_dynamic_threshold():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to execute the replay viewer")
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const root = process.argv[1];
const html = fs.readFileSync(root + '/demo/llm/webdemo/real.html', 'utf8');
const data = JSON.parse(fs.readFileSync(root + '/demo/llm/webdemo/real_demo.json', 'utf8'));
const nodes = new Map();
function element() {
  return { innerHTML: '', textContent: '', children: [],
    classList: { contains: () => false, add() {} },
    appendChild(child) { this.children.push(child); return child; },
    setAttribute() {}, addEventListener() {} };
}
const document = {
  getElementById(id) { if (!nodes.has(id)) nodes.set(id, element()); return nodes.get(id); },
  createElementNS: () => element(), createElement: () => element(), body: element(),
};
const window = { location: { search: '' }, addEventListener() {} };
window.parent = window;
const context = vm.createContext({ data, document, window, setTimeout: () => 0,
  fetch: () => new Promise(() => {}) });
vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], context);
for (const [method, item] of Object.entries(data.methods)) {
  for (const condition of Object.keys(item.conditions)) {
    context.method = method; context.condition = condition;
    vm.runInContext('S.data=data; S.methodId=method; S.condId=condition; renderAll()', context);
    assert.match(nodes.get('metrics').innerHTML, /α=1%/);
    assert.match(nodes.get('condition').innerHTML, /原实验阈值 α = <b>5%/);
  }
}
const condition = data.methods.canary_memory.conditions.weak;
context.method = 'canary_memory'; context.condition = 'weak';
condition.alpha = .025; condition.p = .01835; condition.decision = 'watermarked';
vm.runInContext('S.methodId=method; S.condId=condition; renderAll()', context);
assert.match(nodes.get('metrics').innerHTML, /α=2\.5% <b>检出/);
condition.p = .025; condition.decision = null;
vm.runInContext('renderAll()', context);
assert.match(nodes.get('metrics').innerHTML, /α=2\.5% <b>未检出/);
condition.p = null;
vm.runInContext('renderAll()', context);
assert.match(nodes.get('metrics').innerHTML, /无法判定/);
"""
    result = subprocess.run([node, "-e", script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("alpha,expected", [(0.01, "clean"), (0.05, "watermarked"), (None, None)])
def test_radioactivity_recompute_preserves_report_threshold(tmp_path, monkeypatch, alpha, expected):
    report_dir = tmp_path / "token_statistics"
    report_dir.mkdir()
    detection = {"p_value": 0.9, "decision": "clean", "alpha": alpha,
                 "detail": {"evidence": {"items": [{"text": "saved output"}]}}}
    path = report_dir / "report.json"
    path.write_text(json.dumps({"detection": detection}), encoding="utf-8")
    before = path.read_bytes()
    (report_dir / "manifest.json").write_text('{"key": 5}', encoding="utf-8")

    fake_transformers = types.ModuleType("transformers")
    fake_transformers.AutoTokenizer = types.SimpleNamespace(
        from_pretrained=lambda *args, **kwargs: lambda *a, **k: {"input_ids": [1]})
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    from datamark.real import kgw
    monkeypatch.setattr(kgw, "global_green_counts", lambda batches, key, gamma, k:
                        {"green": 1 if key == 5 else 0, "n": 1, "flags": [True]})
    # One observed key plus 49 controls gives p=1/50=.02.
    monkeypatch.setattr(sys, "argv", ["recompute_radioactive", "--roots", str(report_dir),
                                      "--controls", "49", "--model", "fake-model"])
    assert radioactive.main() == 0
    if alpha is None:
        assert path.read_bytes() == before
    else:
        result = json.loads(path.read_text(encoding="utf-8"))["detection"]
        assert result["p_value"] == 0.02
        assert result["alpha"] == alpha
        assert result["decision"] == expected
