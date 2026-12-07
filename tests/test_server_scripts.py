"""The plant server's scripts: first start, deploy by commit hash, and the nightly backup."""
import shutil
import subprocess

import pytest

from app import ROOT

SERVER = ROOT / "server"
SCRIPTS = ("first-start.sh", "deploy.sh", "backup.sh")


def read(name):
    return (SERVER / name).read_text(encoding="utf-8")


def code(name):
    """The script without its comments, so a word in an explanation does not count as a command."""
    return "\n".join(line for line in read(name).splitlines() if not line.lstrip().startswith("#"))


@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_stop_on_the_first_error(name):
    assert read(name).startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in read(name) and "cd /srv/parts-ledger" in read(name)


@pytest.mark.skipif(not shutil.which("bash"), reason="bash is not installed")
@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_are_valid_bash(name):
    # Bytes, so Windows does not turn the line endings into CRLF on the way in.
    result = subprocess.run(["bash", "-n", "-"], check=False, input=read(name).encode(), capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_deploy_pulls_one_commit_takes_a_backup_first_and_never_builds():
    script = code("deploy.sh")
    assert "^[0-9a-f]{40}$" in script
    assert script.index("--backup /data/backups") < script.index("pull --quiet") < script.index("up -d --wait")
    assert "build" not in script
    assert "Previous version" in script  # the way back is printed every time
    assert "SSH_ORIGINAL_COMMAND" not in script  # client-run: nothing calls in


def test_first_start_runs_once_pins_a_commit_and_keeps_the_token_out_of_files():
    script = code("first-start.sh")
    assert "^[0-9a-f]{40}$" in script and "if [ -e .env ]" in script
    assert "umask 077" in script and "chmod 600 .env" in script
    assert "read -rsp" in script and "--password-stdin" in script
    env_block = script[script.index("{\n"):script.index("} > .env")]
    assert "token" not in env_block.lower()
    assert "chown -R 10001:10001 /data" in script  # the image's user owns the data folder
    assert "[ -e /data/workspace.json ] ||" in script  # an existing workspace is never replaced


def test_backup_uses_the_apps_online_backup():
    assert "exec -T parts-ledger python app.py --backup /data/backups" in code("backup.sh")
