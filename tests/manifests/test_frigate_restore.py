"""The restore scripts decrypt the camera's off-site copy with nothing from the house."""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
FRIGATE = REPO_ROOT / "apps" / "production" / "frigate"
RESTORE = FRIGATE / "restore"
MAIN_HOST = "[*.your-storagebox.de]:23"


def _keys(text):
    """(type, key) pairs of a known_hosts text, without host names."""
    return sorted(tuple(line.split()[1:3]) for line in text.splitlines() if line and not line.startswith("#"))


def test_known_hosts_pin_the_main_host_with_the_uploaders_keys():
    pinned = (RESTORE / "known_hosts").read_text(encoding="utf-8")
    assert {line.split()[0] for line in pinned.splitlines() if line} == {MAIN_HOST}
    configmap = next(d for d in yaml.safe_load_all((FRIGATE / "uploader-configmap.yaml").read_text(encoding="utf-8")) if d)
    # Same server as the uploader's: the host keys it pins, checked against a live scan.
    assert _keys(pinned) == _keys(configmap["data"]["known_hosts"])


@pytest.mark.parametrize("name", ["restore.ps1", "restore.sh"])
def test_scripts_keep_secrets_off_disk(name):
    script = (RESTORE / name).read_text(encoding="utf-8")
    # Remotes only in the environment; never an rclone.conf with the obscured password.
    assert "config create" not in script
    assert "RCLONE_CONFIG_CAM_REMOTE" in script and "hz:frigate/data" in script
    assert "RCLONE_CONFIG_HZ_KNOWN_HOSTS_FILE" in script
    # The box name comes from the caller, never from the script.
    assert ".your-storagebox.de" in script
    assert set(re.findall(r"\bu\d{6}\b", script)) == {"u123456"}  # only the usage example
    # The box password, the crypt password and the salt: asked for hidden, handed over obscured.
    hidden, obscured = (("-AsSecureString", "& $rc obscure (Plain $") if name.endswith(".ps1")
                        else ("read -rsp ", '$(rclone obscure "$'))
    assert script.count(hidden) == 3
    assert script.count(obscured) == 3
    assert "ENC[" not in script and "PRIVATE KEY" not in script


def test_bash_script_parses():
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    subprocess.run([bash, "-n", str(RESTORE / "restore.sh")], check=True)


def test_powershell_script_parses():
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell not installed")
    check = (
        "$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{RESTORE / 'restore.ps1'}', [ref]$null, [ref]$e); if ($e) {{ $e | ForEach-Object Message; exit 1 }}"
    )
    subprocess.run([shell, "-NoProfile", "-Command", check], check=True)


WRONG_PASSWORD = "the password or the salt is wrong"


def check_listing(result, status):
    """rclone's own error is shown; only exit 3, a folder not found, points at the password."""
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "rclone says why" in output
    assert (WRONG_PASSWORD in output) == (status == 3), output
    assert (f"exit {status}" in output) == (status != 3), output


# Stands in for rclone: the listing fails with $LSF_STATUS, or gives one day.
FAKE_RCLONE = """
rclone() {
  case "$*" in
    obscure*) echo obscured ;;
    *lsf*) [ "$LSF_STATUS" -eq 0 ] || { echo "rclone says why" >&2; return "$LSF_STATUS"; }
           echo 2026-10-16/ ;;
  esac
}
"""


def run_bash(tmp_path, status):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    shebang, rest = (RESTORE / "restore.sh").read_text(encoding="utf-8").split("\n", 1)
    (tmp_path / "restore.sh").write_text(f"{shebang}\n{FAKE_RCLONE}\n{rest}", encoding="utf-8", newline="\n")
    return subprocess.run([bash, "restore.sh"], cwd=tmp_path, input="password\nsalt\n", capture_output=True, text=True,
                          timeout=60, env={**os.environ, "STORAGE_BOX": "u123456", "LSF_STATUS": str(status)})


@pytest.mark.parametrize("status", [1, 3])
def test_bash_script_tells_a_failed_login_from_a_wrong_password(tmp_path, status):
    check_listing(run_bash(tmp_path, status), status)


def test_bash_script_lists_the_days(tmp_path):
    result = run_bash(tmp_path, 0)
    assert result.returncode == 0, result.stderr
    assert "  2026-10-16\n" in result.stdout


def run_powershell(tmp_path, shell, status):
    if not shutil.which(shell):
        pytest.skip(f"{shell} not installed")
    if os.name == "nt":
        (tmp_path / "rclone.cmd").write_text(
            "@echo off\nif \"%1\"==\"obscure\" (echo obscured& exit /b 0)\n"
            "if %LSF_STATUS%==0 (echo 2026-10-16/& exit /b 0)\n"
            "echo rclone says why>&2\nexit /b %LSF_STATUS%\n", encoding="utf-8")
    else:
        (tmp_path / "rclone").write_text(f'#!/bin/sh\n{FAKE_RCLONE}\nrclone "$@"\n', encoding="utf-8")
        (tmp_path / "rclone").chmod(0o755)
    command = ("function Read-Host { ConvertTo-SecureString 'secret' -AsPlainText -Force }; "
               f"& '{RESTORE / 'restore.ps1'}' -StorageBox u123456; exit $LASTEXITCODE")
    return subprocess.run([shutil.which(shell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
                               "USERPROFILE": str(tmp_path), "LSF_STATUS": str(status)})


@pytest.mark.parametrize("shell", ["pwsh", "powershell"])
@pytest.mark.parametrize("status", [1, 3])
def test_powershell_script_tells_a_failed_login_from_a_wrong_password(tmp_path, shell, status):
    check_listing(run_powershell(tmp_path, shell, status), status)


@pytest.mark.parametrize("shell", ["pwsh", "powershell"])
def test_powershell_script_lists_the_days(tmp_path, shell):
    result = run_powershell(tmp_path, shell, 0)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "  2026-10-16\n" in result.stdout
