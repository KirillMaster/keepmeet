import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "pc-ui.ps1"
TITLE = "Recording on a laptop, processing on the PC"


def _readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def _section() -> str:
    lines = _readme().splitlines()
    idx = next(i for i, l in enumerate(lines) if l.startswith("#") and l.rstrip().endswith(TITLE))
    level = len(lines[idx]) - len(lines[idx].lstrip("#"))
    out = []
    for l in lines[idx + 1:]:
        if l.startswith("#") and len(l) - len(l.lstrip("#")) <= level:
            break
        out.append(l)
    return "\n".join(out)


# FR-008 / AS-7: shortcut script params
def test_fr008_script_params_and_defaults():
    src = SCRIPT.read_text(encoding="utf-8")
    assert "$RemoteHost = 'pc'" in src or '$RemoteHost = "pc"' in src
    assert "$Port = 16070" in src


# FR-008 / AS-7: hidden loopback-only ssh tunnel, browser, timeout error
def test_fr008_script_starts_hidden_loopback_ssh_tunnel():
    src = SCRIPT.read_text(encoding="utf-8")
    assert "ExitOnForwardFailure=yes" in src
    assert "BatchMode=yes" in src
    assert "-N" in src
    assert "127.0.0.1:${Port}:127.0.0.1:6070" in src or "127.0.0.1:$Port:127.0.0.1:6070" in src
    assert "-WindowStyle Hidden" in src
    assert "http://localhost:$Port" in src or "http://localhost:${Port}" in src
    assert "exit 1" in src
    assert "10" in src


# FR-008: PowerShell parser accepts the script
@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="PowerShell not available")
def test_fr008_script_parses_without_errors():
    assert SCRIPT.exists()
    cmd = (
        "$e=$null;$t=$null;"
        f"[void][System.Management.Automation.Language.Parser]::ParseFile('{SCRIPT}',[ref]$t,[ref]$e);"
        "$e.Count"
    )
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", cmd],
                         capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "0", out.stdout + out.stderr


# FR-008 README: section placed after Local transcription
def test_readme_section_after_local_transcription():
    text = _readme()
    local = text.index("### Local transcription")
    sec = text.index(TITLE)
    layout = text.index("## 🗂️ Project layout")
    assert local < sec < layout


# README: processing.mode remote config
def test_readme_section_documents_remote_config():
    s = _section()
    assert "processing:" in s
    assert "mode: remote" in s
    assert "remote_host" in s
    assert "remote_root" in s


# README: ssh key alias 'pc' over Tailscale
def test_readme_section_documents_ssh_alias_tailscale():
    s = _section()
    assert "Tailscale" in s
    assert "ssh" in s.lower()
    assert "pc" in s


# README: autopilot on both devices, statuses, pc-ui.ps1 usage
def test_readme_section_documents_autopilot_both_devices_and_statuses():
    s = _section()
    assert "autopilot" in s.lower()
    assert "laptop" in s.lower() and "PC" in s
    assert "awaiting_pc" in s
    assert "sent_to_pc" in s
    assert "pc-ui.ps1" in s
