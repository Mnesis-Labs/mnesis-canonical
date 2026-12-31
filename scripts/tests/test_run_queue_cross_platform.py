"""Cross-platform tests for mnesis-canonical scripts/dev_local.py and scripts/run_queue.py."""
from __future__ import annotations

import os
import pathlib
import subprocess

import dev_local as dl
import run_queue as rq


def test_default_ops_dir_posix_and_windows(tmp_path, monkeypatch):
    monkeypatch.delenv("MNESIS_OPS_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(dl.sys, "platform", "linux")
    assert dl._default_ops_dir() == tmp_path / "xdg" / "mnesis"

    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(dl.pathlib.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert dl._default_ops_dir() == tmp_path / "home" / ".local" / "state" / "mnesis"

    monkeypatch.setattr(dl.sys, "platform", "win32")
    assert dl._default_ops_dir() == pathlib.Path("D:/Github/_ops")


def test_escalation_dir_guards_windows_drive_on_posix(tmp_path, monkeypatch):
    monkeypatch.delenv("MNESIS_ESCALATION_DIR", raising=False)
    monkeypatch.setenv("MNESIS_OPS_DIR", str(tmp_path / "ops"))
    win_pol = {"escalation": {"record_dir": "D:/Github/_ops/escalations"}}

    monkeypatch.setattr(dl.sys, "platform", "linux")
    assert dl.escalation_dir(win_pol) == tmp_path / "ops" / "escalations"

    monkeypatch.setattr(dl.sys, "platform", "win32")
    assert dl.escalation_dir(win_pol) == pathlib.Path("D:/Github/_ops/escalations")

    monkeypatch.setenv("MNESIS_ESCALATION_DIR", str(tmp_path / "override"))
    assert dl.escalation_dir(win_pol) == tmp_path / "override"


def test_gateway_env_respects_worker_home_env(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "resolve_gateway", lambda: ("https://gw.example", "tok", "test"))
    monkeypatch.setenv("WORKER_HOME", str(tmp_path / "wh"))
    env = dl.gateway_env("glm-5.2")
    assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "wh")


def test_rc_meaning_covers_all_dev_local_exit_codes():
    assert 42 in rq._RC_MEANING


def _mk_proc(
    proc_root: pathlib.Path,
    pid: int,
    ppid: int,
    state: str,
    argv: list[str],
    comm: str = "python3",
):
    d = proc_root / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "stat").write_text(f"{pid} ({comm}) {state} {ppid} 1 1 0 -1 0\n", encoding="utf-8")
    raw = b"\x00".join(a.encode("utf-8") for a in argv) + (b"\x00" if argv else b"")
    (d / "cmdline").write_bytes(raw)


def test_count_from_proc_handles_zombies_self_parent_child_and_noise(tmp_path, monkeypatch):
    self_pid = os.getpid()
    _mk_proc(tmp_path, self_pid, 1, "R", ["python3", "scripts/run_queue.py"])
    _mk_proc(tmp_path, 100, 1, "S", ["uv", "run", "python", "scripts/dev_local.py", "156"])
    _mk_proc(tmp_path, 101, 100, "S", ["python3", "scripts/dev_local.py", "156"])
    _mk_proc(tmp_path, 200, 1, "S", ["python3", "dev_local.py", "157"])
    _mk_proc(tmp_path, 300, 1, "Z", ["python3", "scripts/dev_local.py", "158"])
    _mk_proc(tmp_path, 400, 1, "S", ["pytest", "scripts/tests/test_dev_local_policy.py"])
    _mk_proc(tmp_path, 401, 1, "S", ["grep", "dev_local.py", "foo.txt"])
    _mk_proc(tmp_path, 402, 1, "S", [], comm="kworker (0:1)")
    bad = tmp_path / "500"
    bad.mkdir()
    (bad / "stat").write_text("500 (py) S 1 1\n", encoding="utf-8")
    orig_read_bytes = pathlib.Path.read_bytes

    def flaky_read_bytes(self):
        if self.parent.name == "500":
            raise PermissionError("denied")
        return orig_read_bytes(self)

    monkeypatch.setattr(pathlib.Path, "read_bytes", flaky_read_bytes)
    assert rq._count_from_proc(tmp_path, self_pid=self_pid) == 2


def test_running_dev_local_ps_fallback_when_no_proc(monkeypatch):
    monkeypatch.setattr(rq.sys, "platform", "linux")
    orig_is_dir = pathlib.Path.is_dir

    def fake_is_dir(self):
        if str(self) == "/proc":
            return False
        return orig_is_dir(self)

    monkeypatch.setattr(rq.pathlib.Path, "is_dir", fake_is_dir)
    self_pid = os.getpid()
    ps_out = "\n".join(
        [
            f"{self_pid} 1 R+ python3 scripts/run_queue.py",
            "100 1 S uv run python scripts/dev_local.py 156",
            "101 100 S python3 scripts/dev_local.py 156",
            "200 1 S python3 scripts/dev_local.py 157",
            "300 1 Z python3 scripts/dev_local.py 158",
            "400 1 S pytest scripts/tests/test_dev_local_policy.py",
            "500 1 R ps -eo pid=,ppid=,stat=,args=",
        ]
    )
    monkeypatch.setattr(
        rq.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a[0], 0, ps_out, ""),
    )
    assert rq.running_dev_local() == 2


def test_running_dev_local_windows_branch(monkeypatch):
    monkeypatch.setattr(rq.sys, "platform", "win32")
    monkeypatch.setattr(
        rq.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "6\n", ""),
    )
    assert rq.running_dev_local() == 3
