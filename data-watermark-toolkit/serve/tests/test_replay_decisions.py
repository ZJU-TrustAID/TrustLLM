"""Published replay statistics, plots and decisions share alpha=1%."""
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
        "detail": {"alpha": alpha, "df": 10, "threshold_delta": 0.5,
                   "mean_delta": 0.2, "evidence": {"kind": "pairs", "pairs": []}},
    }
    (base / "report.json").write_text(json.dumps({
        "seed": 42, "detection": detection,
    }), encoding="utf-8")
    (base / "manifest.json").write_text("{}", encoding="utf-8")


def test_builder_recalibrates_statistics_without_rewriting_reports(tmp_path, monkeypatch):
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

    before = {p: p.read_bytes() for p in tmp_path.rglob("report.json")}
    assert demo.main() == 0
    assert all(p.read_bytes() == content for p, content in before.items())
    data = json.loads(demo.OUT.read_text(encoding="utf-8"))
    conditions = data["methods"][method]["conditions"]
    for cid, expected in [("strong", "clean"), ("weak", "clean"), ("clean", "watermarked")]:
        condition = conditions[cid]
        assert condition["alpha"] == data["meta"]["alpha"] == 0.01
        assert condition["decision"] == expected
        assert condition["detail"]["alpha"] == 0.01
        assert condition["detail"]["threshold_delta"] == pytest.approx(
            0.5 * 2.7637694581126953 / 1.8124611228107335, abs=1e-6)
        assert "source_alpha" not in condition
        assert "source_decision" not in condition
        assert condition["seeds"][0]["decision"] == expected
        assert condition["seeds"][0]["alpha"] == 0.01
        assert "source_alpha" not in condition["seeds"][0]
    # Missing p is unclassified rather than silently treated as a negative.
    assert demo.replay_fields(None)["decision"] is None


def test_shipped_replay_cases_use_explicit_threshold():
    data = json.loads((ROOT / "demo/llm/webdemo/real_demo.json").read_text(encoding="utf-8"))
    conditions = [c for m in data["methods"].values() for c in m["conditions"].values()]
    assert len(conditions) == 15
    seeds = []
    for condition in conditions:
        assert condition["detail"]["alpha"] == 0.01
        seeds.extend(condition["seeds"])
    # The content-memory negative control retains ten seeds; other cases have two.
    assert len(seeds) == 38
    for item in conditions + seeds:
        assert item["alpha"] == data["meta"]["alpha"] == 0.01
        assert item["decision"] == ("watermarked" if item["p"] < item["alpha"] else "clean")
        assert "source_alpha" not in item
        assert "source_decision" not in item


def test_shipped_plot_statistics_use_one_percent_critical_values():
    data = json.loads((ROOT / "demo/llm/webdemo/real_demo.json").read_text(encoding="utf-8"))
    # Independent Student-t 99th-percentile reference values (SciPy 1.17).
    critical = {11: 2.7180791838138614, 75: 2.3771018123902574, 93: 2.3671151937236976}
    for item in data["methods"]["canary_memory"]["conditions"].values():
        detail = item["detail"]
        assert detail["threshold_delta"] == pytest.approx(
            critical[detail["df"]] * detail["standard_error"], abs=1e-6)
    for item in data["methods"]["token_statistics"]["conditions"].values():
        evidence = item["evidence"]
        assert evidence["band_alpha"] == .01
        assert evidence["critical_z"] == pytest.approx(2.5758293035489004, abs=1e-12)


def test_standalone_viewer_uses_fixed_threshold_and_99_percent_band():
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
function element(tag = 'div') {
  return { tag, attrs: {}, _html: '', textContent: '', children: [],
    set innerHTML(value) { this._html = value; this.children = []; },
    get innerHTML() { return this._html; },
    classList: { contains: () => false, add() {} },
    appendChild(child) { this.children.push(child); return child; },
    setAttribute(key, value) { this.attrs[key] = String(value); }, addEventListener() {} };
}
const document = {
  getElementById(id) { if (!nodes.has(id)) nodes.set(id, element()); return nodes.get(id); },
  createElementNS: (_, tag) => element(tag), createElement: (tag) => element(tag), body: element(),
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
    assert(!nodes.get('condition').innerHTML.includes('原实验'));
    assert(!nodes.get('metrics').innerHTML.includes('原实验'));
    if (method === 'token_statistics') {
      const c = item.conditions[condition], n = c.evidence.flags.length, gamma = c.evidence.gamma;
      const band = nodes.get('chart').children.find((x) => x.tag === 'path' && x.attrs.d?.endsWith('Z'));
      const points = [...band.attrs.d.matchAll(/[ML]([-+\deE.]+),([-+\deE.]+)/g)].map((x) => [Number(x[1]), Number(x[2])]);
      const se = Math.sqrt(gamma * (1 - gamma) / n), z = 2.5758293035489004;
      assert(Math.abs(points[n - 1][1] - (34 + 388 * (1 - Math.min(1, gamma + z * se)))) < 1e-8);
      assert(Math.abs(points[n][1] - (34 + 388 * (1 - Math.max(0, gamma - z * se)))) < 1e-8);
    }
  }
}
const condition = data.methods.canary_memory.conditions.weak;
context.method = 'canary_memory'; context.condition = 'weak';
condition.alpha = .05; data.meta.alpha = .05; condition.p = .01835; condition.decision = 'watermarked';
vm.runInContext('S.methodId=method; S.condId=condition; renderAll()', context);
assert.match(nodes.get('metrics').innerHTML, /α=1% <b>未检出/);
condition.p = .01; condition.decision = 'watermarked';
vm.runInContext('renderAll()', context);
assert.match(nodes.get('metrics').innerHTML, /α=1% <b>未检出/);
condition.p = null;
vm.runInContext('renderAll()', context);
assert.match(nodes.get('metrics').innerHTML, /无法判定/);
"""
    result = subprocess.run([node, "-e", script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("alpha", [0.01, 0.05, None])
def test_radioactivity_recompute_defaults_to_one_percent(tmp_path, monkeypatch, alpha):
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
    result = json.loads(path.read_text(encoding="utf-8"))["detection"]
    assert result["p_value"] == 0.02
    assert result["alpha"] == result["detail"]["alpha"] == 0.01
    assert result["decision"] == "clean"
