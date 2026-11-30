<!-- GENERATED FILE — DO NOT EDIT BY HAND.
     This file is rendered from the corresponding .yaml artifact and will be
     overwritten the next time it is regenerated. Edit the .yaml source instead. -->

# Implementation Plan: Process laptop recordings on the home PC

**Branch**: `002-remote-processing`

## Summary

Laptop in processing.mode=remote stores finished recordings as awaiting_pc jobs; a shipper (tools/autopilot.py loop -> keepmeet.remote) copies job files over scp to the PC staging dir, renames atomically and runs `keepmeet import-job` there over ssh; the PC imports as pending and starts processing via a new POST /api/jobs/{id}/process, or its autopilot starts keepmeet which resumes pending jobs.

## Technical Context

- **Language/Version**: Python 3.12; TypeScript/React 19 for the UI badge
- **Primary Dependencies**: OpenSSH client (ssh/scp) over Tailscale, alias pc, FastAPI server (existing), click CLI (existing)
- **Storage**: Filesystem: data/jobs/<id>.json, data/uploads/<id>/, new data/incoming/<id>[.partial]/ on PC
- **Testing**: pytest with subprocess runner injected/mocked; no real ssh in tests
- **Target Platform**: Windows 11 on both devices; PC remote shell is Git Bash
- **Project Type**: single_project
- **Performance Goals**: Handover of a 30-min recording (~30 MB m4a + tracks) under 2 min
- **Constraints**: No open network ports; key-based ssh only; idempotent import
- **Scale/Scope**: One user, two devices

## Constitution Check

| Principle | Status | Justification |
|---|---|---|
| `P1` | pass | — |
| `P2` | pass | — |
| `P3` | pass | — |

## Project Structure

**Layout**: single_project

config.py gains processing.{mode,remote_host,remote_root}; server/ingest.py gates local run in remote mode; server/jobs.py gets start_pending(job_id) with an in-memory running-set guard; server/routes.py adds POST /jobs/{id}/process; new src/keepmeet/remote.py (reachable, ship_job, ship_waiting) with an injectable runner; cli.py adds import-job; tools/autopilot.py calls ship_waiting on the laptop and starts keepmeet for pending jobs on the PC; tools/pc-ui.ps1 opens the tunnel; frontend JobTable shows new statuses.

**Directories**:

- `src/keepmeet/`
- `src/keepmeet/server/`
- `tools/`
- `frontend/src/components/`
- `tests/`
