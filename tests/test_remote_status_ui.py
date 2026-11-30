"""U6 acceptance: UI statuses for remote jobs (FR-009, AS-3, T006/TS-1).

The frontend has no JS test runner, so these tests drive the public React
components through Node: esbuild bundles a tiny entry that server-renders
JobTable and JobDetailPage (react-dom/server) with a job fixture, and tsc
type-checks the status union exported by frontend/src/api/jobs.ts.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FRONTEND = REPO / "frontend"
NODE = shutil.which("node") or "node"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is required for frontend acceptance tests")

LABELS = {"awaiting_pc": "Waiting for PC", "sent_to_pc": "Sent to PC"}

BUILD_SCRIPT = r"""
const path = require("path")
const { createRequire } = require("module")
const frontend = process.argv[2]
const entry = process.argv[3]
const outfile = process.argv[4]
const req = createRequire(path.join(frontend, "package.json"))
const esbuild = req("esbuild")
const src = path.join(frontend, "src")

const shimPlugin = {
  name: "acceptance-shims",
  setup(build) {
    build.onResolve({ filter: /^@\// }, (args) => {
      const rel = args.path.slice(2)
      if (rel === "hooks/usePolling") return { path: "usePolling", namespace: "shim" }
      return build.resolve("./" + rel, { resolveDir: src, kind: args.kind })
    })
    build.onResolve({ filter: /^react$/ }, (args) => {
      if (args.importer && /JobDetailPage\.tsx$/.test(args.importer)) {
        return { path: "react-state", namespace: "shim" }
      }
      return undefined
    })
    build.onLoad({ filter: /.*/, namespace: "shim" }, (args) => {
      if (args.path === "usePolling") {
        return { contents: "export function usePolling() {}", loader: "js", resolveDir: frontend }
      }
      return {
        resolveDir: frontend,
        loader: "js",
        contents: `
          import * as R from "react"
          export * from "react"
          export default R
          export function useState(init) {
            const s = globalThis.__ACC_STATE__
            if (s && init === null && !s.jobUsed) { s.jobUsed = true; return [s.job, () => {}] }
            if (s && init === true && !s.loadingUsed) { s.loadingUsed = true; return [false, () => {}] }
            return R.useState(init)
          }
        `,
      }
    })
  },
}

esbuild.build({
  entryPoints: [entry],
  bundle: true,
  platform: "node",
  format: "cjs",
  outfile,
  jsx: "automatic",
  nodePaths: [path.join(frontend, "node_modules")],
  loader: { ".css": "empty", ".svg": "empty", ".png": "empty" },
  define: { "process.env.NODE_ENV": '"production"' },
  logLevel: "error",
  plugins: [shimPlugin],
}).catch((e) => { console.error(e); process.exit(1) })
"""

ENTRY = r"""
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter, Routes, Route } from "react-router-dom"
import { JobTable } from "@/components/JobTable"
import { JobDetailPage } from "@/pages/JobDetailPage"

function summary(id: string, status: string) {
  return {
    job_id: id, status, title: "Remote " + status, meeting_date: "2026-11-30",
    language: "en", created_at: "2026-11-30T10:00:00", source: "local-recorder", publish_status: null,
  }
}

function detail(status: string) {
  return {
    job_id: "job-remote-1", status, stage: null, error: null, title: "Laptop standup",
    meeting_date: "2026-11-30", language: "en", created_at: "2026-11-30T10:00:00", completed_at: null,
    audio_filename: "audio.wav", speakers: [], speaker_map: {}, segments: [],
    raw_transcript: "SPEAKER_00: hello", formatted_notes: null, confluence_url: null,
    matched_profiles: {}, source: "local-recorder", publish_status: null, publish_error: null,
    tracks: {}, learned_voices: [], publish_title: null, languages: {}, notes_context: null,
    notes_edited: false, name_suggestions: {}, note_format: null, note_format_override: null,
  }
}

function renderDetail(status: string) {
  ;(globalThis as any).__ACC_STATE__ = { job: detail(status), jobUsed: false, loadingUsed: false }
  const html = renderToStaticMarkup(
    <MemoryRouter initialEntries={["/jobs/job-remote-1"]}>
      <Routes><Route path="/jobs/:id" element={<JobDetailPage />} /></Routes>
    </MemoryRouter>
  )
  ;(globalThis as any).__ACC_STATE__ = null
  return html
}

function renderList(status: string) {
  return renderToStaticMarkup(
    <MemoryRouter><JobTable jobs={[summary("job-" + status, status) as any]} /></MemoryRouter>
  )
}

const out: Record<string, string> = {}
for (const s of ["awaiting_pc", "sent_to_pc", "failed", "processing"]) {
  out["list:" + s] = renderList(s)
  out["detail:" + s] = renderDetail(s)
}
process.stdout.write(JSON.stringify(out))
"""

TYPE_CHECK = """
import type { JobSummary, JobDetail } from "../src/api/jobs"

type Narrow<T> = string extends T ? false : true

export const summaryAwaiting: JobSummary["status"] = "awaiting_pc"
export const summarySent: JobSummary["status"] = "sent_to_pc"
export const detailAwaiting: JobDetail["status"] = "awaiting_pc"
export const detailSent: JobDetail["status"] = "sent_to_pc"
export const legacy: JobSummary["status"][] = ["pending", "processing", "completed", "failed", "reformatting"]
export const summaryIsUnion: Narrow<JobSummary["status"]> = true
export const detailIsUnion: Narrow<JobDetail["status"]> = true
"""


def _run(cmd: list[str], cwd: Path, timeout: int = 240) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=timeout)


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> dict[str, str]:
    tmp = tmp_path_factory.mktemp("u6_render")
    build_js = tmp / "build.cjs"
    entry = tmp / "entry.tsx"
    out = tmp / "out.cjs"
    build_js.write_text(BUILD_SCRIPT, encoding="utf-8")
    entry.write_text(ENTRY, encoding="utf-8")
    build = _run([NODE, str(build_js), str(FRONTEND), str(entry), str(out)], cwd=FRONTEND)
    assert build.returncode == 0, f"esbuild bundling failed:\n{build.stdout}\n{build.stderr}"
    run = _run([NODE, str(out)], cwd=FRONTEND)
    assert run.returncode == 0, f"rendering failed:\n{run.stderr[-4000:]}"
    return json.loads(run.stdout)


def _badge_class(html: str, label: str) -> str:
    m = re.search(r'<div class="([^"]*rounded-full[^"]*)">(?:(?!</div>).)*?' + re.escape(label) + r"\s*</div>", html, re.S)
    assert m, f"no badge with text {label!r} in:\n{html[:3000]}"
    return m.group(1)


def _assert_neutral(cls: str) -> None:
    assert "bg-red-500" not in cls and "text-red-400" not in cls, f"badge looks failed: {cls}"
    assert "amber" not in cls, f"badge uses the processing (amber) color: {cls}"
    assert "text-primary" not in cls, f"badge uses the completed (primary) color: {cls}"


@pytest.mark.parametrize("status", ["awaiting_pc", "sent_to_pc"])
def test_fr009_job_table_shows_readable_neutral_badge(rendered, status):
    html = rendered[f"list:{status}"]
    label = LABELS[status]
    assert label in html
    assert f">{status}<" not in html, "raw status string must not be shown"
    _assert_neutral(_badge_class(html, label))
    assert "animate-spin" not in html, "remote statuses must not show a processing spinner"


@pytest.mark.parametrize("status", ["awaiting_pc", "sent_to_pc"])
def test_ts1_job_table_has_no_retry_action(rendered, status):
    html = rendered[f"list:{status}"]
    assert LABELS[status] in html
    for word in ("Retry", "Re-transcribe", "Retranscribe"):
        assert word not in html


@pytest.mark.parametrize("status", ["awaiting_pc", "sent_to_pc"])
def test_fr009_job_detail_shows_same_label_in_neutral_badge(rendered, status):
    html = rendered[f"detail:{status}"]
    label = LABELS[status]
    assert "Laptop standup" in html
    assert label in html
    assert f">{status}<" not in html, "raw status string must not be shown"
    _assert_neutral(_badge_class(html, label))


@pytest.mark.parametrize("status", ["awaiting_pc", "sent_to_pc"])
def test_fr009_as3_job_detail_offers_no_local_processing_action(rendered, status):
    html = rendered[f"detail:{status}"]
    assert LABELS[status] in html
    for word in ("Retry notes only", "Re-transcribe from audio", "Re-transcribe", "Retry"):
        assert word not in html, f"{word!r} must not be offered for {status}"


@pytest.mark.parametrize("status", ["awaiting_pc", "sent_to_pc"])
def test_fr009_job_detail_not_treated_as_failed_or_processing(rendered, status):
    html = rendered[f"detail:{status}"]
    assert LABELS[status] in html
    assert "Processing failed" not in html
    assert "Processing your recording" not in html
    assert "Transcribing audio" not in html
    assert "animate-spin" not in html


def test_harness_sanity_failed_and_processing_still_render(rendered):
    assert "Re-transcribe from audio" in rendered["detail:failed"]
    assert "Processing your recording" in rendered["detail:processing"]
    assert LABELS["awaiting_pc"] in rendered["list:awaiting_pc"]


def test_fr009_status_union_includes_remote_statuses_and_typechecks():
    tsc = FRONTEND / "node_modules" / "typescript" / "bin" / "tsc"
    assert tsc.exists(), "run npm ci in frontend/ first"
    tmp = FRONTEND / f".acceptance-u6-{uuid.uuid4().hex[:8]}"
    tmp.mkdir()
    try:
        (tmp / "check.ts").write_text(TYPE_CHECK, encoding="utf-8")
        (tmp / "tsconfig.json").write_text(
            json.dumps(
                {
                    "extends": "../tsconfig.app.json",
                    "compilerOptions": {"incremental": False, "tsBuildInfoFile": None},
                    "include": ["../src", "check.ts"],
                }
            ),
            encoding="utf-8",
        )
        res = _run([NODE, str(tsc), "-p", str(tmp / "tsconfig.json"), "--noEmit"], cwd=FRONTEND)
        assert res.returncode == 0, f"tsc failed:\n{res.stdout[-4000:]}\n{res.stderr[-2000:]}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
