import sys
import types

import pytest
from click.testing import CliRunner

from keepmeet import cli as cli_mod


def _fake_torch(cuda: bool):
    torch = types.ModuleType("torch")
    props = types.SimpleNamespace(total_memory=8 * 1024**3)
    torch.cuda = types.SimpleNamespace(
        is_available=lambda: cuda,
        get_device_name=lambda i: "Fake RTX 8GB",
        get_device_properties=lambda i: props,
    )
    return torch


@pytest.fixture
def run_check(monkeypatch, tmp_path):
    def run(backend: str | None, key: str | None, cuda: bool = True):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("HF_TOKEN", "hf-test")
        if key is None:
            monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
        else:
            monkeypatch.setenv("DEEPINFRA_API_KEY", key)
        text = f"asr:\n  backend: {backend}\n" if backend else ""
        (tmp_path / "config.yaml").write_text(text, encoding="utf-8")
        monkeypatch.setitem(sys.modules, "torch", _fake_torch(cuda))
        monkeypatch.setitem(sys.modules, "whisperx", types.ModuleType("whisperx"))
        result = CliRunner().invoke(cli_mod.cli, ["check"])
        assert result.exception is None, result.output
        return result.output

    return run


# U4 / FR-008, FR-002, AS-5: local + no key + cuda
def test_u4_local_no_key_cuda_shows_backend_and_gpu_without_failure(run_check):
    out = run_check("local", None, cuda=True)
    assert "[OK] ASR backend: local" in out
    assert "[OK] Local ASR: faster-whisper on cuda" in out
    assert "[FAIL] DEEPINFRA_API_KEY" not in out
    assert "DEEPINFRA_API_KEY" not in out
    assert "DeepInfra API key" not in out
    assert "All checks passed" in out


# U4 / FR-008, AS-5: local is the default backend when asr section is absent
def test_u4_default_backend_is_local_in_check(run_check):
    out = run_check(None, None, cuda=True)
    assert "[OK] ASR backend: local" in out
    assert "All checks passed" in out


# U4 / FR-008: local + no cuda -> WARN, does not fail the check
def test_u4_local_without_cuda_warns_but_passes(run_check):
    out = run_check("local", None, cuda=False)
    assert "[OK] ASR backend: local" in out
    assert "[WARN] Local ASR: faster-whisper on cpu (slow)" in out
    assert "on cuda" not in out
    assert "All checks passed" in out


# U4 / AS-4: deepinfra + no key -> Config FAIL mentioning the key, no backend line
def test_u4_deepinfra_without_key_fails_config_without_backend_line(run_check):
    out = run_check("deepinfra", None)
    fail_lines = [line for line in out.splitlines() if line.startswith("[FAIL] Config:")]
    assert len(fail_lines) == 1 and "DEEPINFRA_API_KEY" in fail_lines[0]
    assert "ASR backend" not in out
    assert "Local ASR" not in out
    assert out.count("DEEPINFRA_API_KEY") == 1
    assert "Some checks failed" in out


# U4 / FR-009: deepinfra + key -> backend line and key OK line
def test_u4_deepinfra_with_key_shows_backend_and_key_ok(run_check):
    out = run_check("deepinfra", "di-secret")
    assert "[OK] ASR backend: deepinfra" in out
    assert "[OK] DeepInfra API key set" in out
    assert "Local ASR" not in out
    assert "All checks passed" in out
