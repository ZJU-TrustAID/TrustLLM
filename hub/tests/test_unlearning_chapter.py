from pathlib import Path

from trustllm_hub.registry import scan_registry


def test_unlearning_chapter_follows_alignment_and_precedes_guardrail():
    root = Path(__file__).resolve().parents[2]
    registry = scan_registry([root / name for name in ("alignment_toolkit", "unlearning_toolkit", "guardrail_toolkit")])
    assert [chapter.toolkit for chapter in registry.all()] == ["alignment", "unlearning", "guardrail"]
    chapter = registry.get("unlearning")
    assert chapter.chapter == "5-1"
    assert registry.get("guardrail").chapter == "5-2"
    assert chapter.frontend_proxy_path == "/proxy/unlearning/"
    assert chapter.backend_command[-4:] == ["--config", "{yaml}", "--output-dir", "{output_dir}"]
