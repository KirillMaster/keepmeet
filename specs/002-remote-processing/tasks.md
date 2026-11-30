<!-- GENERATED FILE — DO NOT EDIT BY HAND.
     This file is rendered from the corresponding .yaml artifact and will be
     overwritten the next time it is regenerated. Edit the .yaml source instead. -->

# Tasks: Process laptop recordings on the home PC

## `T001` Add processing mode config [US1]

Config gets processing_mode ('local'|'remote', default 'local'), remote_host (default 'pc'), remote_root (default 'D:/Pet/keepmeet') from config.yaml section processing.

**Context**: Lets the laptop act as a recorder only while the PC stays a normal local installation.

- **Depends on**: —
- **Requirements**: FR-001
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Write failing tests** — Create new file tests/test_remote_processing.py: missing section -> local/pc/D:/Pet/keepmeet; mode remote with custom host/root parsed; invalid mode -> ConfigError naming allowed values. Follow the fixture style of tests/test_local_asr.py (load_config(env_path=..., yaml_path=...), HF_TOKEN set).
2. **Implement** — src/keepmeet/config.py: add defaulted dataclass fields processing_mode='local', remote_host='pc', remote_root='D:/Pet/keepmeet' after asr_backend; parse/normalize like asr.backend. Add processing example (mode: local) to config.yaml.example.

**Technical Notes**:

- `src/keepmeet/config.py`: asr_backend parsing is the pattern to copy.

**Acceptance Criteria**:

- [ ] `AC-1` Config tests pass, existing suite green.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: config.yaml with processing.mode remote
  - When: load_config()
  - Then: processing_mode == 'remote'; remote_host defaults to 'pc'
  - Verification: automated

## `T002` Gate local processing and add start-pending endpoint [US1]

In remote mode recordings become awaiting_pc jobs and are not run; add jobs.start_pending(job_id) with a running-set guard and POST /api/jobs/{id}/process.

**Context**: Laptop must never process; PC must start imported jobs exactly once.

- **Depends on**: T001
- **Requirements**: FR-002, FR-005
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Gate ingest** — src/keepmeet/server/ingest.py start_job_from_file: load_config(); if processing_mode == 'remote': record['status']='awaiting_pc' and do not call run_job. Keep signature. resume_interrupted_jobs in server/jobs.py already only resumes pending/processing; add a test proving awaiting_pc is untouched.
2. **Running guard** — src/keepmeet/server/jobs.py: module-level _running: set[str] + lock; run_job adds id before starting thread and _process removes it in finally. New start_pending(job_id) -> bool: returns False if id in _running or job status != 'pending' or audio missing; else run_job(...) and True.
3. **Endpoint** — src/keepmeet/server/routes.py: @router.post('/jobs/{job_id}/process'): 404 if missing; 409 if start_pending returns False; {'ok': True}.
4. **Tests** — tests/test_remote_processing.py: monkeypatch storage dirs to tmp_path (see how storage.DATA_DIR/JOBS_DIR/UPLOADS_DIR are defined) and run_job/_process to fakes; assert awaiting_pc status and no run in remote mode; start_pending twice -> True then False; FastAPI TestClient for /process 200 then 409.

**Technical Notes**:

- `src/keepmeet/server/ingest.py`: start_job_from_file is called by local_recorder._finalize.
- `src/keepmeet/server/storage.py`: JOBS_DIR/UPLOADS_DIR module constants.

**Acceptance Criteria**:

- [ ] `AC-1` Tests pass; local mode behaviour unchanged.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: remote mode; fake recording file
  - When: start_job_from_file
  - Then: job status awaiting_pc; run_job not called
  - Verification: automated

## `T003` PC import-job command [US3]

keepmeet import-job <dir>: dir contains job.json and recording files; moves files to data/uploads/<id>/, rewrites audio_path and tracks to the new paths, writes data/jobs/<id>.json with status pending, then POSTs http://127.0.0.1:6070/api/jobs/<id>/process if the server answers (ignore connection errors).

**Context**: Single entry point the laptop calls over ssh; keeps path rewriting on the PC side.

- **Depends on**: T002
- **Requirements**: FR-004, FR-007
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Implement import function** — New function import_job_dir(src: Path) -> str in src/keepmeet/server/ingest.py (or new module src/keepmeet/server/importer.py): read src/'job.json'; job_id = data['job_id']; if data/jobs/<id>.json exists and its status != 'awaiting_pc' -> treat as already imported, delete src, return id; move every file except job.json into UPLOADS_DIR/<id>/ (overwrite); audio_path -> new path of basename(audio_path); tracks values likewise; status='pending', stage=None, error=None, imported_from=data.get('device'); create_job; delete src dir.
2. **CLI** — src/keepmeet/cli.py: @cli.command('import-job') with click.argument dir; calls import_job_dir, then requests.post(.../process, timeout=5) in try/except requests.RequestException; echo 'imported <id>' (+ ' started' when 200).
3. **Tests** — tests/test_remote_processing.py: tmp storage; dir with job.json (laptop absolute paths C:/pet/keepmeet/data/uploads/<id>/x.m4a, tracks system/mic) and files; after import: files under uploads/<id>, json paths rewritten, status pending; second import of same id is a no-op success; CliRunner with requests.post mocked.

**Technical Notes**:

- `src/keepmeet/server/storage.py`: create_job/read_job/update_job.

**Acceptance Criteria**:

- [ ] `AC-1` Import tests pass including idempotency.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: job dir with laptop paths
  - When: import_job_dir
  - Then: paths rewritten to PC uploads; status pending; tracks kept
  - Verification: automated

## `T004` Laptop shipper module [P] [US2]

New src/keepmeet/remote.py: reachable(cfg, run) -> bool; ship_job(job_id, cfg, run) -> bool; ship_waiting(cfg, run=subprocess.run) -> list[str] shipping awaiting_pc jobs oldest first.

**Context**: Moves waiting recordings to the PC when it is reachable; retried by the autopilot loop.

- **Depends on**: T002
- **Requirements**: FR-003, FR-007
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Implement** — reachable: run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=5',host,'echo ok']) rc==0. ship_job: build local staging dir in data/outbox/<id>/ = copy of uploads/<id>/* + job.json (the job record plus 'device': socket.gethostname()); remote = f'{root}/data/incoming'; run ssh host "mkdir -p '<remote>/<id>.partial'"; run scp -r -q <outbox>/<id>/. host:<remote>/<id>.partial/ (Windows scp needs host:D:/... form); run ssh host "mv '<remote>/<id>.partial' '<remote>/<id>' && '<root>/.venv/Scripts/keepmeet.exe' import-job '<remote>/<id>'"; on all rc==0 -> update_job(id, status='sent_to_pc', sent_at=iso now), remove outbox dir, True; any failure -> log, leave awaiting_pc, False. Every subprocess call uses creationflags CREATE_NO_WINDOW on Windows and timeout 600.
2. **Tests** — tests/test_remote_processing.py: fake run recording argv lists; unreachable -> no scp; success -> mkdir, scp, mv+import in order, status sent_to_pc; scp failure -> status stays awaiting_pc, no import call; two waiting jobs shipped oldest first by created_at.

**Technical Notes**:

- `src/keepmeet/server/storage.py`: list_jobs returns summaries with status/created_at.

**Acceptance Criteria**:

- [ ] `AC-1` Shipper tests pass with fake runner.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: fake runner: ssh ok, scp fails
  - When: ship_waiting
  - Then: job stays awaiting_pc; import not invoked
  - Verification: automated

## `T005` Autopilot integration on both devices [US3]

tools/autopilot.py: in remote mode call remote.ship_waiting every 30 s (outside keepmeet server); in local mode start keepmeet when it is down and any job json has status pending, and treat that like a call for idle stop.

**Context**: Hands-free handover on the laptop and auto-start for imported jobs on the PC.

- **Depends on**: T004, T003
- **Requirements**: FR-003, FR-006
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Refactor loop into testable step** — Extract one iteration into def step(state, now, deps) where deps provides in_call(), up(), busy(), start(), stop(), pending_jobs(), ship_waiting(); keep main() calling it every POLL seconds; state holds had_call, idle_since, started_at, last_ship.
2. **Add behaviour** — Load config once (keepmeet.config.load_config). If processing_mode == 'remote' and now - last_ship >= 30: ship_waiting(cfg); log shipped ids. If not in_call and not up and pending_jobs() and processing_mode == 'local': start(); had_call = True (so idle-stop applies).
3. **Tests** — Create new file tests/test_autopilot.py importing tools/autopilot.py via importlib (sys.path insert of tools); fake deps: pending job + down -> start called once; remote mode -> ship_waiting called at most once per 30 s; existing behaviour: call -> start; idle 300 s after call -> stop.

**Technical Notes**:

- `tools/autopilot.py`: Current loop and start/stop helpers.

**Acceptance Criteria**:

- [ ] `AC-1` Autopilot tests pass.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: local mode; keepmeet down; one pending job
  - When: step()
  - Then: start called; had_call True
  - Verification: automated

## `T006` UI statuses for remote jobs [P] [US2]

Web UI shows 'Waiting for PC' (awaiting_pc) and 'Sent to PC' (sent_to_pc) badges and hides Retry for them.

**Context**: User must see that a laptop recording is queued or handed over.

- **Depends on**: —
- **Requirements**: FR-009
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Find status rendering** — Grep frontend/src for status rendering (JobTable.tsx, job detail page) and the status type union in frontend/src/api/jobs.ts.
2. **Implement** — Add the two statuses to the union and label/color map (neutral color); ensure Retry/Retranscribe buttons are not shown for them. Run `npm run build` in frontend/ (tsc must pass).

**Technical Notes**:

- `frontend/src/components/JobTable.tsx`: Job list badges.

**Acceptance Criteria**:

- [ ] `AC-1` Frontend type-checks and builds.

**Test Scenarios**:

- `TS-1` (e2e)
  - Given: job with status awaiting_pc
  - When: Job list renders
  - Then: badge 'Waiting for PC'; no retry action
  - Verification: manual

## `T007` PC UI shortcut and docs [US4]

tools/pc-ui.ps1 opens an ssh tunnel to the PC and the browser; README documents remote mode.

**Context**: Notes live on the PC; laptop needs one-click access.

- **Depends on**: T005
- **Requirements**: FR-008
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Script** — Create new file tools/pc-ui.ps1: param host='pc', port=16070; if no listener on port start hidden `ssh -N -o ExitOnForwardFailure=yes -L <port>:127.0.0.1:6070 <host>` (Start-Process -WindowStyle Hidden); wait up to 10 s for the port; Start-Process http://localhost:<port>.
2. **Docs** — README.md: section 'Recording on a laptop, processing on the PC' with processing.mode remote config, autopilot install on both devices, pc-ui.ps1. Run uv run pytest -q.

**Technical Notes**:

- `README.md`: Add after the Local transcription section.

**Acceptance Criteria**:

- [ ] `AC-1` Full test suite passes; README updated.

**Test Scenarios**:

- `TS-1` (integration)
  - Given: all tasks done
  - When: uv run pytest -q
  - Then: exit code 0
  - Verification: automated

