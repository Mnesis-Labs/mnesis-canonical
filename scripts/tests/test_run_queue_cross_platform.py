"""Cross-platform tests for mnesis-canonical scripts/dev_local.py and scripts/run_queue.py."""
from __future__ import annotations

import io
import os
import pathlib
import subprocess
import sys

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
    monkeypatch.setattr(
        rq.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "1\n", ""),
    )
    assert rq.running_dev_local() == 1
    monkeypatch.setattr(
        rq.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "0\n", ""),
    )
    assert rq.running_dev_local() == 0


def test_dedup_counts_multiple_workers_under_one_shell_and_rejects_non_exec(tmp_path):
    self_pid = os.getpid()
    procs = {
        10: (
            1,
            'sh -c "python3 scripts/dev_local.py 1 & '
            'python3 scripts/dev_local.py 2 & '
            'python3 scripts/dev_local.py 3 & wait"',
        ),
        11: (10, "python3 scripts/dev_local.py 1"),
        12: (10, "python3 scripts/dev_local.py 2"),
        13: (10, "python3 scripts/dev_local.py 3"),
        20: (1, 'bash -c "grep dev_local.py foo"'),
        21: (1, "python3 -c \"print('dev_local.py')\""),
        22: (1, "env FOO=dev_local.py grep bar"),
        23: (1, 'bash -c "echo \'a; python3 scripts/dev_local.py 1\'"'),
    }
    assert rq._dedup_parent_pids(procs, self_pid=self_pid) == 3
    assert rq._is_dev_local_cmd('bash -c "grep dev_local.py foo"') is False
    assert rq._is_dev_local_cmd("bash -c grep dev_local.py foo") is False
    assert rq._is_dev_local_cmd("python3 -Wonce scripts/dev_local.py 1") is True
    assert rq._is_dev_local_cmd("uv run --with foo python3 scripts/dev_local.py 1") is True
    assert rq._is_dev_local_cmd("timeout 60 nice -n 5 nohup python3 scripts/dev_local.py 1") is True
    assert rq._is_dev_local_cmd('bash -lc "cd /repo && python3 scripts/dev_local.py 1"') is True

    _mk_proc(
        tmp_path,
        10,
        1,
        "S",
        [
            "sh",
            "-c",
            "python3 scripts/dev_local.py 1 & python3 scripts/dev_local.py 2 & "
            "python3 scripts/dev_local.py 3 & wait",
        ],
        comm="sh",
    )
    _mk_proc(tmp_path, 11, 10, "S", ["python3", "scripts/dev_local.py", "1"])
    _mk_proc(tmp_path, 12, 10, "S", ["python3", "scripts/dev_local.py", "2"])
    _mk_proc(tmp_path, 13, 10, "S", ["python3", "scripts/dev_local.py", "3"])
    _mk_proc(tmp_path, 20, 1, "S", ["bash", "-c", "grep dev_local.py foo"], comm="bash")
    assert rq._count_from_proc(tmp_path, self_pid=self_pid) == 3


def test_note_handles_gbk_stdout_with_stop_emoji(tmp_path, monkeypatch):
    buf = io.BytesIO()
    wrapper = io.TextIOWrapper(buf, encoding="gbk", errors="strict")
    monkeypatch.setattr(rq, "PROGRESS", tmp_path / "queue.log")
    monkeypatch.setattr(rq.sys, "stdout", wrapper)
    rq.note(rq._RC_MEANING[42])
    wrapper.flush()
    assert "冷却" in buf.getvalue().decode("gbk")
    assert "⛔" in (tmp_path / "queue.log").read_text(encoding="utf-8")


def _init_git_repo(repo: pathlib.Path) -> str:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_is_live_worktree_rejects_empty_dir_inside_parent_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_git_repo(repo)
    empty_dir = repo / ".claude" / "worktrees" / "dl-issue-9"
    empty_dir.mkdir(parents=True)
    assert subprocess.run(["git", "rev-parse", "--git-dir"], cwd=empty_dir).returncode == 0
    assert dl._is_live_worktree(empty_dir) is False

    real_wt = tmp_path / "real-wt"
    subprocess.run(
        ["git", "worktree", "add", "-b", "wt-branch", str(real_wt), "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    assert dl._is_live_worktree(real_wt) is True


def test_main_accepts_committed_worker_output_over_base_sha(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_git_repo(repo)
    wt = repo / ".claude" / "worktrees" / "dl-issue-7"
    subprocess.run(
        ["git", "worktree", "add", "-b", "claude/dl-issue-7", str(wt), "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv("MNESIS_DEV_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("MNESIS_ESCALATION_DIR", str(tmp_path / "esc"))
    monkeypatch.setattr(dl, "REPO_ROOT", repo)
    monkeypatch.setattr(dl, "resolve_gateway", lambda: ("https://gw.example", "tok", "test"))
    monkeypatch.setattr(dl, "pick_live_model", lambda preferred, chain: (preferred, "ok"))
    monkeypatch.setattr(dl, "model_in_cooldown", lambda model: (False, 0.0))
    monkeypatch.setattr(dl, "fetch_comments", lambda n: "")
    accepted: list[pathlib.Path] = []
    monkeypatch.setattr(dl, "acceptance", lambda path: (accepted.append(path) or True, ""))

    orig_sh = dl.sh

    def fake_sh(args, cwd=None, env=None, timeout=3600, check=False):
        if args[:3] == ["gh", "issue", "view"]:
            return subprocess.CompletedProcess(
                args, 0, '{"number":7,"title":"T","body":"B","state":"OPEN"}', ""
            )
        return orig_sh(args, cwd=cwd, env=env, timeout=timeout, check=check)

    def commit_worker(prompt, model, cwd, timeout=5400):
        (pathlib.Path(cwd) / "worker.txt").write_text("done\n", encoding="utf-8")
        subprocess.run(["git", "add", "worker.txt"], cwd=cwd, check=True)
        subprocess.run(["git", "commit", "-m", "worker commit"], cwd=cwd, check=True)
        return 0, "committed"

    monkeypatch.setattr(dl, "sh", fake_sh)
    monkeypatch.setattr(dl, "run_claude", commit_worker)
    monkeypatch.setattr(sys, "argv", ["dev_local.py", "7", "--max-attempts", "1"])
    assert dl.main() == 0
    assert accepted == [wt]


def test_git_fetch_failure_logs_warning(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MNESIS_DEV_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("MNESIS_ESCALATION_DIR", str(tmp_path / "esc"))
    monkeypatch.setenv("MNESIS_BASE_REF", "origin/offline-branch")
    monkeypatch.setattr(dl, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(dl, "resolve_gateway", lambda: ("https://gw.example", "tok", "test"))
    monkeypatch.setattr(dl, "pick_live_model", lambda preferred, chain: (preferred, "ok"))
    monkeypatch.setattr(dl, "model_in_cooldown", lambda model: (False, 0.0))
    monkeypatch.setattr(dl, "fetch_comments", lambda n: "")
    monkeypatch.setattr(dl, "run_claude", lambda *a, **k: (0, "ok"))

    def fake_sh(args, cwd=None, env=None, timeout=3600, check=False):
        if args[:3] == ["gh", "issue", "view"]:
            return subprocess.CompletedProcess(
                args, 0, '{"number":2,"title":"T","body":"B","state":"OPEN"}', ""
            )
        if args[:2] == ["git", "fetch"]:
            return subprocess.CompletedProcess(args, 128, "", "network unreachable")
        if args[:2] == ["git", "rev-parse"]:
            return subprocess.CompletedProcess(args, 1, "", "")
        if args[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(dl, "sh", fake_sh)
    monkeypatch.setattr(sys, "argv", ["dev_local.py", "2", "--max-attempts", "1"])
    assert dl.main() == 4
    out = capsys.readouterr().out
    assert "git fetch origin/offline-branch 失败" in out
    assert "rc=128" in out
