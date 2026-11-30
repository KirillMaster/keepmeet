<!-- GENERATED FILE — DO NOT EDIT BY HAND.
     This file is rendered from the corresponding .yaml artifact and will be
     overwritten the next time it is regenerated. Edit the .yaml source instead. -->

# Implementation Plan: Local speech transcription on the user's GPU

**Branch**: `001-local-asr`

## Summary

Add a local ASR backend (faster-whisper large-v3, int8_float16 on CUDA) returning the same chunk-result shape as asr/deepinfra.py, selected by config.yaml asr.backend (default local); in local mode transcriber runs chunks sequentially with one model per job, before diarization, and frees VRAM afterwards.

## Technical Context

- **Language/Version**: Python 3.12
- **Primary Dependencies**: faster-whisper (already a dependency, used by asr/language.py), torch 2.10 cu128, pyannote.audio 3.1 (unchanged)
- **Storage**: N/A (existing data/jobs on filesystem)
- **Testing**: pytest (uv run pytest), models mocked
- **Target Platform**: Windows 11, NVIDIA RTX 3070 8 GB
- **Project Type**: single_project
- **Performance Goals**: 15-minute meeting end-to-end under 5 minutes locally
- **Constraints**: Peak VRAM under 8 GB: ASR and diarization never resident at the same time
- **Scale/Scope**: Single user, one job at a time

## Constitution Check

| Principle | Status | Justification |
|---|---|---|
| `P1` | pass | — |
| `P2` | pass | — |
| `P3` | pass | — |

## Project Structure

**Layout**: single_project

New module src/keepmeet/asr/local.py mirrors asr/deepinfra.py (transcribe -> normalized dict) with a LocalWhisper context manager (load once, free_gpu_memory on exit); backend selection in config.py (asr.backend, DEEPINFRA key optional when local); transcriber.py branches on backend (local: sequential chunks then diarize; deepinfra: unchanged thread pool); cli.py check prints backend; tests in tests/test_local_asr.py.

**Directories**:

- `src/keepmeet/asr/`
- `src/keepmeet/`
- `tests/`
