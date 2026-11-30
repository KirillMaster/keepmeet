# Quickstart: local ASR validation

1. `config.yaml`: `asr: {backend: local}` (or omit — local is default).
2. `uv run pytest -q` — all tests pass, incl. `tests/test_local_asr.py`.
3. `.venv\Scripts\keepmeet check`, local mode (empty `DEEPINFRA_API_KEY`): `[OK] ASR backend: local`, `[OK] Local ASR: faster-whisper on cuda` (no GPU: `[WARN] Local ASR: faster-whisper on cpu (slow)`); no DeepInfra failure.
4. `keepmeet check`, deepinfra mode (`asr: {backend: deepinfra}`): with a key — `[OK] ASR backend: deepinfra` and `[OK] DeepInfra API key set`; without a key — `[FAIL] Config:` mentioning DEEPINFRA_API_KEY and no ASR backend line.
5. AS-6: a job that failed at transcription with the DeepInfra backend. Switch to `backend: local`, restart `.venv\Scripts\keepmeet app`, open the failed job, retry (reprocess) — status reaches done; transcript has speakers and RU/EN text; notes generated.
6. NFR-1: process a 15-minute meeting in local mode on an 8 GB GPU — it must finish in under 5 min (transcribing + diarizing); no requests to api.deepinfra.com during the job.
