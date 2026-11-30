from pathlib import Path

import pytest
import yaml

from keepmeet.config import Config, ConfigError, load_config

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    monkeypatch.setenv("HF_TOKEN", "hf-test")
    return tmp_path


def _load(tmp_path: Path, text: str | None) -> Config:
    path = str(tmp_path / "config.yaml")
    if text is not None:
        Path(path).write_text(text, encoding="utf-8")
    return load_config(env_path=str(tmp_path / "missing.env"), yaml_path=path)


def _load(tmp_path: Path, text: str | None) -> Config:
    yaml_file = tmp_path / "config.yaml"
    if text is not None:
        yaml_file.write_text(text, encoding="utf-8")
    return load_config(env_path=str(tmp_path / "missing.env"), yaml_path=str(yaml_file))


# FR-001, AS-3, FR-002 (a)
def test_no_asr_section_no_key_defaults_to_local(env):
    cfg = _load(env, "speakers:\n  profiles_dir: ./p\n")
    assert cfg.asr_backend == "local"
    assert cfg.deepinfra_api_key == ""


# AS-3: no config.yaml at all
def test_missing_yaml_file_defaults_to_local(env):
    cfg = _load(env, None)
    assert cfg.asr_backend == "local"
    assert cfg.deepinfra_api_key == ""


# FR-001 (b)
@pytest.mark.parametrize(
    "text",
    [
        "asr:\n",
        "asr: null\n",
        "asr:\n  backend: null\n",
        "asr:\n  backend: \"\"\n",
        "asr:\n  backend: \" Local \"\n",
        "asr:\n  backend: LOCAL\n",
    ],
)
def test_null_or_messy_backend_normalized_to_local(env, text):
    cfg = _load(env, text)
    assert cfg.asr_backend == "local"
    assert cfg.deepinfra_api_key == ""


# FR-002 inverse (c): deepinfra still requires the key, same message as before
def test_deepinfra_without_key_raises(env):
    assert _load(env, "asr:\n  backend: local\n").asr_backend == "local"
    with pytest.raises(ConfigError) as exc:
        _load(env, "asr:\n  backend: deepinfra\n")
    assert str(exc.value) == "DEEPINFRA_API_KEY is required in .env for transcription"


# (d)
@pytest.mark.parametrize("value", ["deepinfra", " DeepInfra "])
def test_deepinfra_with_key_kept(env, monkeypatch, value):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "di-secret")
    cfg = _load(env, f"asr:\n  backend: \"{value}\"\n")
    assert cfg.asr_backend == "deepinfra"
    assert cfg.deepinfra_api_key == "di-secret"


# local mode with a key present: key is kept, backend stays local
def test_local_with_key_keeps_key(env, monkeypatch):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "di-secret")
    cfg = _load(env, "asr:\n  backend: local\n")
    assert cfg.asr_backend == "local"
    assert cfg.deepinfra_api_key == "di-secret"


# (e) only local|deepinfra accepted; error names the bad value and the allowed ones
@pytest.mark.parametrize("value", ["cloud", "foo"])
def test_invalid_backend_raises(env, monkeypatch, value):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "di-secret")
    with pytest.raises(ConfigError) as exc:
        _load(env, f"asr:\n  backend: {value}\n")
    msg = str(exc.value)
    assert value in msg
    assert "local" in msg
    assert "deepinfra" in msg


# Check order: backend validated before DEEPINFRA_API_KEY
def test_invalid_backend_checked_before_key(env):
    with pytest.raises(ConfigError) as exc:
        _load(env, "asr:\n  backend: cloud\n")
    assert "cloud" in str(exc.value)
    assert "DEEPINFRA_API_KEY" not in str(exc.value)


# Check order: HF_TOKEN checked first
def test_hf_token_checked_before_backend(env, monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    with pytest.raises(ConfigError) as exc:
        _load(env, "asr:\n  backend: cloud\n")
    assert "HF_TOKEN" in str(exc.value)
    monkeypatch.setenv("HF_TOKEN", "hf-test")
    with pytest.raises(ConfigError) as exc:
        _load(env, "asr:\n  backend: cloud\n")
    assert "cloud" in str(exc.value)


# Dataclass shape: asr_backend is the last field, default "local"
def test_config_asr_backend_last_field_with_default():
    fields = __import__("dataclasses").fields(Config)
    names = [f.name for f in fields]
    assert names[-4:] == ["asr_backend", "processing_mode", "remote_host", "remote_root"]
    assert fields[names.index("asr_backend")].default == "local"


# config.yaml.example has asr.backend: local and keeps whisper block
def test_config_example_has_local_backend():
    data = yaml.safe_load((REPO_ROOT / "config.yaml.example").read_text(encoding="utf-8"))
    assert data["asr"] == {"backend": "local"}
    assert data["whisper"]["model"] == "medium"
