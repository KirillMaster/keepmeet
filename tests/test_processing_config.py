from pathlib import Path

import pytest

from keepmeet.config import Config, ConfigError, load_config

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_TOKEN", "hf-test")
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _load(tmp_path: Path, text: str | None) -> Config:
    yaml_file = tmp_path / "config.yaml"
    if text is not None:
        yaml_file.write_text(text, encoding="utf-8")
    return load_config(env_path=str(tmp_path / "missing.env"), yaml_path=str(yaml_file))


# FR-001: section missing -> defaults
def test_fr001_processing_section_missing_defaults(env):
    cfg = _load(env, "asr:\n  backend: local\n")
    assert cfg.processing_mode == "local"
    assert cfg.remote_host == "pc"
    assert cfg.remote_root == "D:/Pet/keepmeet"


# FR-001: no config.yaml at all -> defaults
def test_fr001_no_yaml_file_defaults(env):
    cfg = _load(env, None)
    assert (cfg.processing_mode, cfg.remote_host, cfg.remote_root) == ("local", "pc", "D:/Pet/keepmeet")


# FR-001: empty processing section -> defaults
def test_fr001_empty_processing_section_defaults(env):
    cfg = _load(env, "processing:\n")
    assert (cfg.processing_mode, cfg.remote_host, cfg.remote_root) == ("local", "pc", "D:/Pet/keepmeet")


# FR-001: mode remote with custom host/root -> parsed values
def test_fr001_remote_mode_custom_host_and_root(env):
    cfg = _load(env, "processing:\n  mode: remote\n  remote_host: homepc\n  remote_root: E:/apps/keepmeet\n")
    assert cfg.processing_mode == "remote"
    assert cfg.remote_host == "homepc"
    assert cfg.remote_root == "E:/apps/keepmeet"


# FR-001 / TS-1: mode remote, host/root omitted -> defaults for host/root
def test_fr001_remote_mode_default_host_and_root(env):
    cfg = _load(env, "processing:\n  mode: remote\n")
    assert cfg.processing_mode == "remote"
    assert cfg.remote_host == "pc"
    assert cfg.remote_root == "D:/Pet/keepmeet"


# FR-001: mode normalized (strip/lower) like asr.backend
def test_fr001_mode_is_normalized(env):
    cfg = _load(env, "processing:\n  mode: 'Remote '\n")
    assert cfg.processing_mode == "remote"


# FR-001: invalid mode -> ConfigError naming allowed values
def test_fr001_invalid_mode_raises_config_error_naming_allowed_values(env):
    with pytest.raises(ConfigError) as exc:
        _load(env, "processing:\n  mode: cloud\n")
    msg = str(exc.value)
    assert "local" in msg
    assert "remote" in msg


# FR-001: dataclass fields are defaulted and placed after asr_backend
def test_fr001_dataclass_field_order_and_defaults():
    import dataclasses

    fields = [f.name for f in dataclasses.fields(Config)]
    i = fields.index("asr_backend")
    assert fields[i + 1:i + 4] == ["processing_mode", "remote_host", "remote_root"]
    defaults = {f.name: f.default for f in dataclasses.fields(Config)}
    assert defaults["processing_mode"] == "local"
    assert defaults["remote_host"] == "pc"
    assert defaults["remote_root"] == "D:/Pet/keepmeet"


# FR-001: config.yaml.example documents the processing section and still loads as local
def test_fr001_config_example_has_processing_section(env):
    text = (REPO_ROOT / "config.yaml.example").read_text(encoding="utf-8")
    assert "processing:" in text
    assert "mode: local" in text
    assert "remote_host" in text
    assert "remote_root" in text
    cfg = _load(env, text)
    assert cfg.processing_mode == "local"
