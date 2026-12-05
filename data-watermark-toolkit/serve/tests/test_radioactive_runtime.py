"""Both submission entry points preserve the independent reading configuration."""
import json

import pytest

from serve import server as chapter
import toolkit_server as standalone


@pytest.fixture()
def models(tmp_path):
    paths = []
    for name in ("student", "teacher"):
        path = tmp_path / name
        path.mkdir()
        (path / "config.json").write_text("{}", encoding="utf-8")
        paths.append(str(path))
    return paths


@pytest.mark.parametrize("server", [chapter, standalone])
def test_rewrite_model_has_independent_path_and_inherits_resolved_device(server, models):
    student, teacher = models
    runtime = server.normalize_runtime({
        "offline": True, "rewrite_model": teacher,
        "model": {"name": student, "device": "cpu", "dtype": "float32"},
    }, "token_statistics")
    assert runtime["rewrite_model"]["name"] == teacher
    assemble = chapter.build_config if server is chapter else standalone.make_config
    config = assemble("token_statistics", 10, {
        "detect_max_input_tokens": 1234, "max_new_tokens": 512,
    }, runtime)
    assert config["model"]["name"] == student
    assert config["rewrite_model"]["name"] == teacher
    assert config["rewrite_model"]["device"] == "cpu"
    assert config["rewrite_model"]["finetune"] == "full"
    assert config["rewrite_model"]["gradient_checkpointing"] is False
    assert config["methods"]["token_statistics"]["detect_max_input_tokens"] == 1234
    assert config["methods"]["token_statistics"]["protocol_version"] == "maryland-reading-v1"
    config["model"]["name"] = "changed"
    assert config["rewrite_model"]["name"] == teacher


@pytest.mark.parametrize("server", [chapter, standalone])
def test_rewrite_model_follows_selected_student_when_omitted(server, models):
    runtime = server.normalize_runtime({"model": {"name": models[0], "device": "cpu"}}, "token_statistics")
    assert runtime["rewrite_model"]["name"] == models[0]
    with pytest.raises(ValueError, match="改写模型"):
        server.normalize_runtime({"model": {"name": models[0], "device": "cpu"},
                                  "rewrite_model": "/definitely/missing/model"}, "token_statistics")


@pytest.mark.parametrize("assemble", [chapter.build_config, standalone.make_config])
@pytest.mark.parametrize("overrides", [
    {"detect_max_input_tokens": 0}, {"detect_max_input_tokens": 10.5},
    {"detect_max_input_tokens": float("inf")}, {"detect_max_input_tokens": True},
    {"gamma": 0}, {"gamma": 1}, {"gamma": float("nan")},
    {"delta": -0.1}, {"window_k": 1.5}, {"max_new_tokens": 0},
    {"lr": 0}, {"epochs": 0}, {"max_length": 2, "window_k": 2},
])
def test_invalid_reading_parameters_are_rejected_before_a_worker(assemble, overrides):
    with pytest.raises(ValueError):
        assemble("token_statistics", 0, overrides)


def test_weak_configuration_changes_fraction_with_the_same_reading_recipe():
    strong = json.loads(chapter.RADIO_CONFIG.read_text(encoding="utf-8"))
    weak_path = chapter.RADIO_CONFIG.with_name("real_qwen35_radio_weak.json")
    weak = json.loads(weak_path.read_text(encoding="utf-8"))
    assert strong["fraction"] == 0.5
    assert weak["fraction"] == 0.1
    assert strong["methods"] == weak["methods"]
    allowed = chapter.OVERRIDES["token_statistics"]
    assert "detect_max_input_tokens" in allowed
    assert "n_watermarked_texts" not in allowed
    assert "detect_tokens" not in allowed


def test_other_method_keeps_its_runtime_contract(models):
    runtime = chapter.normalize_runtime({"rewrite_model": {"ignored": "other method"},
                                         "model": {"name": models[0], "device": "cpu"}}, "canary_memory")
    assert "rewrite_model" not in runtime
    assert runtime["model"]["finetune"] == "lora"
