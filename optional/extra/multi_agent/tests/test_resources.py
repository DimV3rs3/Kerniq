from multi_agent.resources.capacity_planner import plan_capacity
from multi_agent.resources.model_estimator import estimate_model
from multi_agent.resources.monitor import format_report


def _settings(**extra):
    base = {
        "maximum_agents": 4,
        "parallel": True,
        "vram_limit_percent": 90,
        "ram_limit_percent": 90,
        "api_parallel": 2,
    }
    base.update(extra)
    return base


def test_local_capacity_is_zero_when_vram_is_at_the_ceiling_and_cloud_is_not():
    snap = {
        "vram_total_gb": 10,
        "vram_used_gb": 9.2,
        "ram_total_gb": 32,
        "ram_used_gb": 8,
    }
    estimate = estimate_model("qwen3-4b-q4", 8192)
    local = plan_capacity(snap, _settings(), estimate, local=True, shared_instance=True)
    cloud = plan_capacity(snap, _settings(), estimate, local=False, shared_instance=False)
    assert local.slots == 0
    assert any("VRAM" in reason for reason in local.reasons)
    assert cloud.slots > 0
    assert all("VRAM" not in reason for reason in cloud.reasons)


def test_ram_ceiling_blocks_local_workers():
    snap = {
        "vram_total_gb": 24,
        "vram_used_gb": 2,
        "ram_total_gb": 16,
        "ram_used_gb": 15,
    }
    estimate = estimate_model("qwen3-4b-q4", 8192)
    plan = plan_capacity(snap, _settings(), estimate, local=True)
    assert plan.slots == 0
    assert any("RAM" in reason for reason in plan.reasons)


def test_shared_instance_fits_more_workers_than_a_second_copy_of_the_weights():
    estimate = {
        "instance_gb": 5.6,
        "shared_extra_gb": 0.5,
        "kv_gb": 0.4,
        "runtime_gb": 0.45,
        "uncertain": False,
    }
    snap = {
        "vram_total_gb": 16,
        "vram_used_gb": 8,
        "ram_total_gb": 64,
        "ram_used_gb": 8,
    }
    # Headroom under 90% of 16 GB is 14.4 - 8 = 6.4 GB. One full copy fits, a second does not.
    shared = plan_capacity(snap, _settings(maximum_agents=8), estimate, local=True, shared_instance=True)
    separate = plan_capacity(snap, _settings(maximum_agents=8), estimate, local=True, shared_instance=False)
    assert shared.slots > separate.slots
    assert separate.slots == 1


def test_estimate_does_not_treat_q4_and_fp16_as_the_same_size():
    small = estimate_model("demo-7b-q4", 8192)
    large = estimate_model("demo-7b-fp16", 8192)
    assert small["weights_gb"] < large["weights_gb"]
    assert small["shared_extra_gb"] < small["instance_gb"]
    assert small["uncertain"] is False


def test_monitor_text_uses_the_numbers_it_was_given():
    text = format_report(
        {"cpu_percent": 12.5, "ram_used_gb": 3, "ram_total_gb": 8, "vram_used_gb": 1, "vram_total_gb": 4},
        {"background_model": "demo-1.7b", "worker_context": 0, "maximum_agents": 2, "model_strategy": "automatic", "enabled": False},
        type("Plan", (), {"slots": 0, "reasons": ["Not enough VRAM"]})(),
        {"running": 0, "queued": 3},
    )
    assert "demo-1.7b" in text
    assert "Not enough VRAM" in text
    assert "3 / 8 GB" in text
    assert "not selected" not in text
