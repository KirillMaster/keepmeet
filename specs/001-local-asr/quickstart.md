# Quickstart: local ASR validation

1. `config.yaml`: `asr: {backend: local}` (or omit — local is default).
2. `uv run pytest -q` — all tests pass, incl. `tests/test_local_asr.py`.
3. `.venv\Scripts\keepmeet check` — shows `ASR backend: local` and CUDA; no DeepInfra failure even with empty key.
4. `.venv\Scripts\keepmeet app` → open a failed job → Reprocess → status reaches done; transcript has speakers and RU/EN text; notes generated.
5. Expected: 15-min meeting processed in < 5 min; no requests to api.deepinfra.com during the job.
