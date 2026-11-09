"""`paralax waha up|down|status`: the docker compose wrapper (docker itself is never run here)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from paralax import cli, waha_local

SECRET_VALUES = {
    "WAHA_API_KEY": "key-should-never-print",
    "WAHA_DASHBOARD_PASSWORD": "dash-should-never-print",
    "WAHA_WEBHOOK_SECRET": "hook-should-never-print",
}


class Recorder:
    def __init__(self, stdout: str = "") -> None:
        self.calls: list[list[str]] = []
        self.stdout = stdout

    def __call__(self, cmd, **kw):  # type: ignore[no-untyped-def]
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=self.stdout, stderr="")


@pytest.fixture
def env_file(tmp_path, monkeypatch) -> Path:
    f = tmp_path / ".env"
    f.write_text("# test\n")
    monkeypatch.setattr(waha_local, "ENV_FILE", f)
    for k, v in SECRET_VALUES.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("WAHA_BASE_URL", "http://127.0.0.1:9")  # nothing listens: unreachable
    return f


def test_compose_file_is_pinned_local_and_signed() -> None:
    text = waha_local.COMPOSE_FILE.read_text()
    assert waha_local.COMPOSE_FILE.as_posix().endswith("deploy/waha/docker-compose.yml")
    assert "devlikeapro/waha:${WAHA_IMAGE_TAG:-gows-2026.10.1}" in text and ":latest" not in text
    assert '"127.0.0.1:3000:3000"' in text
    assert "WHATSAPP_HOOK_HMAC_KEY" in text and "message,message.ack,session.status" in text
    assert "paralax_waha_sessions:/app/.sessions" in text
    for v in SECRET_VALUES.values():
        assert v not in text


def test_up_wraps_docker_compose(env_file) -> None:
    run = Recorder()
    assert waha_local.up(run) == 0
    assert run.calls == [
        ["docker", "compose", "-f", str(waha_local.COMPOSE_FILE), "--env-file", str(env_file), "up", "-d"]
    ]


def test_up_refuses_without_keys(env_file, monkeypatch, capsys) -> None:
    monkeypatch.setenv("WAHA_DASHBOARD_PASSWORD", "")
    run = Recorder()
    assert waha_local.up(run) == 2 and run.calls == []
    assert "WAHA_DASHBOARD_PASSWORD" in capsys.readouterr().err


def test_down_keeps_the_session_volume(env_file) -> None:
    run = Recorder()
    waha_local.down(run)
    assert run.calls[0][-1] == "down" and "-v" not in run.calls[0] and "--volumes" not in run.calls[0]


def test_status_prints_no_secrets(env_file, capsys) -> None:
    run = Recorder(stdout='{"Name":"paralax-waha","State":"running","Health":""}\n')
    code = waha_local.status(run)
    out = capsys.readouterr().out
    assert code == 1  # API unreachable in the test
    assert "running" in out and "WAHA_API_KEY: set" in out and "not reachable" in out
    for v in SECRET_VALUES.values():
        assert v not in out


def test_cli_parser_has_waha() -> None:
    args = cli.build_parser().parse_args(["waha", "status"])
    assert args.action == "status"
