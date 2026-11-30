from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# U5: README documents the local backend
def test_u5_readme_documents_asr_backend_setting():
    text = _read("README.md")
    assert "asr:" in text
    assert "backend: local" in text
    assert "backend: deepinfra" in text


def test_u5_readme_states_key_only_for_deepinfra_and_gpu_expectations():
    text = _read("README.md")
    lower = text.lower()
    assert "DEEPINFRA_API_KEY" in text
    assert "only" in lower and "deepinfra" in lower
    assert "int8_float16" in text
    assert "8 gb" in lower
    assert "faster-whisper on cpu (slow)" in lower
    assert any(s in lower for s in ("hugging face cache", "huggingface cache", "hf cache", ".cache/huggingface", "hf_home"))


# U5 / NFR-1, AS-6, FR-008: quickstart manual validation covers both modes
def test_u5_quickstart_covers_manual_validation_in_both_modes():
    text = _read("specs/001-local-asr/quickstart.md")
    lower = text.lower()
    assert "ASR backend: local" in text
    assert "ASR backend: deepinfra" in text
    assert "15" in text and "5 min" in lower
    assert "nfr-1" in lower
    assert "as-6" in lower
    assert "deepinfra" in lower and ("retry" in lower or "reprocess" in lower)
