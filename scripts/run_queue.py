"""连续开发队列 —— 逐卡串行跑 dev_local，可断点续跑。

用法:
    python scripts/run_queue.py 806 805 779

为什么要有这个文件（2026-09-01 教训，Daedalus 侧实证）：此前用
`nohup python - <<EOF ... &` 起队列，进程在调用返回时即被杀，队列**一张卡都
没跑**却显示「已发车」。落成文件 + 由后台任务托管，进度写进 PROGRESS 日志，
不再有隐形失败。

每张卡的开发实际发生在 `.claude/worktrees/dl-issue-<N>/`（独立 git worktree），
worker 是无头 claude CLI；本脚本只负责排队与记账，**不 push、不开 PR**。
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
PROGRESS = REPO_ROOT / ".claude" / "queue_progress.log"
PY = sys.executable

# 退出码语义。与 dev_local.py 一一对应 —— 改一处必须改另一处。
# 之所以逐码写清楚：2026-09-02 实测，日志把「跳过」打成「rc=0（0=验收过）」，
# 看日志的人会以为这张卡我们做过了。退出码是给人读的，含混就等于说谎。
_RC_MEANING = {
    0: "验收通过 —— 读 diff → 推 → 等 CI → 合",
    2: "网关钥匙缺失 —— 修配置，不是工人不行",
    3: "读卡失败 —— 网络/权限",
    4: "工人零产出 —— 看 result 的 tail，多半是卡本身描述不足",
    5: "验收未过（pytest 红）—— 看 acceptance_fail",
    6: "尝试用尽 —— **worktree 里可能有半成品，看 result 的 has_partial_work**",
    7: "跳过（卡已关）—— 不是失败也不是完成，多半别人先做掉了",
    8: "**工人超时被杀** —— worktree 里是半成品；验收结果仅供参考，必须人工逐项复核后才可推",
    9: "**引擎崩溃**（CLI 零轮次零开销）—— 不是做不出来，别改卡描述；查 CLI/网关后原样重派",
    10: "⛔ **网关后端故障**（No connected db）—— 工人一轮都没跑过。先修网关，别改卡、别重试",
    42: (
        "⛔ **开发组模型全部冷却/不可用**（worker-policy：额度用完 5h 后再试）"
        "—— 不跨组硬做，已写升级记录交 Claude Desktop"
    ),
}


def _safe_print(text: str, *, file=None) -> None:
    stream = sys.stdout if file is None else file
    try:
        print(text, file=stream, flush=True)
    except (LookupError, UnicodeEncodeError):
        enc = getattr(stream, "encoding", None) or "utf-8"
        try:
            safe = text.encode(enc, errors="replace").decode(enc, errors="replace")
        except LookupError:
            safe = text.encode("ascii", errors="replace").decode("ascii")
        if safe == text and enc.lower() not in ("ascii", "us-ascii"):
            safe = text.encode("ascii", errors="replace").decode("ascii")
        print(safe, file=stream, flush=True)


def note(msg: str) -> None:
    line = f"[{time.strftime('%m-%d %H:%M')}] {msg}"
    _safe_print(line)
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    with PROGRESS.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


_SHELL_NAMES = frozenset({"sh", "bash", "zsh"})
_PYTHON_EXE_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?(?:\.exe)?$")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PY_ARG_FLAGS = frozenset({"-W", "-X", "--check-hash-based-pycs"})
_UV_ARG_FLAGS = frozenset({
    "-p", "--python", "--with", "--with-editable", "--with-requirements",
    "--directory", "--project", "--package", "--extra", "--group",
    "--env-file", "--find-links", "--index", "--index-url",
    "--extra-index-url", "--default-index",
})
_TIMEOUT_ARG_FLAGS = frozenset({"-s", "--signal", "-k", "--kill-after"})
_SUDO_ARG_FLAGS = frozenset({
    "-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-T", "-U",
    "--user", "--group", "--chdir", "--prompt", "--role", "--type",
    "--other-user", "--command-timeout",
})


def _basename_lower(token: str) -> str:
    return token.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _unquote(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
        return token[1:-1]
    return token


def _tokenize_raw(cmdline: str) -> list[str]:
    try:
        return shlex.split(cmdline, posix=False)
    except ValueError:
        return []


def _split_shell_segments(script: str) -> list[str]:
    """按未加引号的 shell 分隔符切分命令行（用于 sh/bash/zsh -c 语义检查）。"""
    segs: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            elif ch == "\\" and quote == '"' and i + 1 < n and script[i + 1] in ('"', "\\"):
                buf.append(script[i + 1])
                i += 1
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(script[i + 1])
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch in (";", "\n"):
            segs.append("".join(buf))
            buf.clear()
            i += 1
            continue
        if ch in ("&", "|"):
            segs.append("".join(buf))
            buf.clear()
            i += 2 if (i + 1 < n and script[i + 1] == ch) else 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        segs.append("".join(buf))
    return [s.strip() for s in segs if s.strip()]


def _is_dev_local_tokens(raw_tokens: list[str], *, _depth: int = 0) -> bool:
    """判定 argv token 序列是否在真正执行 dev_local.py（排除 grep/cat/pytest 等）。"""
    if _depth > 8 or not raw_tokens:
        return False
    tokens = [_unquote(t) for t in raw_tokens]
    i = 0
    while i < len(tokens) and _ENV_ASSIGN_RE.match(tokens[i]):
        i += 1
    if i >= len(tokens):
        return False
    raw_tokens = raw_tokens[i:]
    tokens = tokens[i:]
    exe = _basename_lower(tokens[0])
    if exe == "dev_local.py":
        return True
    if exe == "exec":
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok == "-a":
                j += 2
                continue
            if tok.startswith("-"):
                j += 1
                continue
            break
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if exe == "sudo":
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in _SUDO_ARG_FLAGS:
                j += 2
                continue
            if tok.startswith("-") or _ENV_ASSIGN_RE.match(tok):
                j += 1
                continue
            break
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if _PYTHON_EXE_RE.match(exe):
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in _PY_ARG_FLAGS:
                j += 2
                continue
            if tok.startswith(("-W", "-X", "--check-hash-based-pycs=")):
                j += 1
                continue
            if tok in ("-c", "-m") or (
                tok.startswith("-")
                and not tok.startswith("--")
                and ("c" in tok[1:] or "m" in tok[1:])
            ):
                return False
            if tok.startswith("-"):
                j += 1
                continue
            return _basename_lower(tok) == "dev_local.py"
        return j < len(tokens) and _basename_lower(tokens[j]) == "dev_local.py"
    if exe in ("uv", "uv.exe"):
        if len(tokens) < 3 or tokens[1] != "run":
            return False
        j = 2
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in _UV_ARG_FLAGS:
                j += 2
                continue
            if tok.startswith("-"):
                j += 1
                continue
            break
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if exe in ("py", "py.exe"):
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in _PY_ARG_FLAGS:
                j += 2
                continue
            if tok.startswith(("-W", "-X", "--check-hash-based-pycs=", "-V:")) or re.match(
                r"^-[V]?\d", tok
            ):
                j += 1
                continue
            if tok in ("-c", "-m") or (
                tok.startswith("-")
                and not tok.startswith("--")
                and ("c" in tok[1:] or "m" in tok[1:])
            ):
                return False
            if tok.startswith("-"):
                j += 1
                continue
            break
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if exe == "env":
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in ("-u", "-C", "--unset", "--chdir"):
                j += 2
                continue
            if tok.startswith("-") or _ENV_ASSIGN_RE.match(tok):
                j += 1
                continue
            break
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if exe == "nice":
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in ("-n", "--adjustment"):
                j += 2
                continue
            if tok.startswith("-"):
                j += 1
                continue
            break
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if exe == "nohup":
        return _is_dev_local_tokens(raw_tokens[1:], _depth=_depth + 1)
    if exe == "timeout":
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                j += 1
                break
            if tok in _TIMEOUT_ARG_FLAGS:
                j += 2
                continue
            if tok.startswith("-"):
                j += 1
                continue
            break
        if j < len(tokens):
            j += 1
        if j < len(tokens) and tokens[j] == "--":
            j += 1
        return _is_dev_local_tokens(raw_tokens[j:], _depth=_depth + 1)
    if exe in _SHELL_NAMES:
        j = 1
        while j < len(tokens):
            tok = tokens[j]
            if tok == "--":
                return False
            if tok in ("-o", "+o"):
                j += 2
                continue
            if tok == "-c" or (
                tok.startswith("-")
                and not tok.startswith("--")
                and tok[1:].isalpha()
                and "c" in tok[1:]
            ):
                if j + 1 >= len(tokens):
                    return False
                script = (
                    tokens[j + 1] if len(raw_tokens) == j + 2 else " ".join(raw_tokens[j + 1 :])
                )
                return any(
                    _is_dev_local_tokens(_tokenize_raw(seg), _depth=_depth + 1)
                    for seg in _split_shell_segments(script)
                )
            if tok.startswith("-"):
                j += 1
                continue
            return False
        return False
    return False


def _is_dev_local_cmd(cmdline: str) -> bool:
    """命令行是否在执行 dev_local.py（排除 test_dev_local.py、grep/cat 等非执行进程）。"""
    if not cmdline or "dev_local.py" not in cmdline.lower():
        return False
    return _is_dev_local_tokens(_tokenize_raw(cmdline))


def _dedup_parent_pids(
    procs: dict[int, tuple[int, str | list[str]]],
    self_pid: int,
) -> int:
    """过滤 self_pid、匹配 dev_local.py 命令行，并按父子进程链计数叶节点。

    同一 shell 并发起多个 dev_local.py 子进程时，仅排除父 shell、保留每个子 worker
    （返回实际并发数而非 1）；1 对 1 启动包装器（uv/env/nice/nohup/timeout/py/sudo）
    同样只计子进程。
    """
    matched: dict[int, int] = {}
    for pid, (ppid, cmd) in procs.items():
        if pid == self_pid:
            continue
        is_match = _is_dev_local_tokens(cmd) if isinstance(cmd, list) else _is_dev_local_cmd(cmd)
        if is_match:
            matched[pid] = ppid
    matched_parents = {ppid for ppid in matched.values() if ppid in matched}
    return sum(1 for pid in matched if pid not in matched_parents)


def _count_from_proc(
    proc_root: pathlib.Path = pathlib.Path("/proc"),
    self_pid: int | None = None,
) -> int:
    if self_pid is None:
        self_pid = os.getpid()
    procs: dict[int, tuple[int, str | list[str]]] = {}
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return 0
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == self_pid:
            continue
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            rparen = stat_text.rfind(")")
            if rparen < 0:
                continue
            rest = stat_text[rparen + 1 :].split()
            if len(rest) < 2:
                continue
            state, ppid_str = rest[0], rest[1]
            if state == "Z" or not ppid_str.isdigit():
                continue
            raw_cmd = (entry / "cmdline").read_bytes()
        except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
            continue
        tokens = [tok.decode("utf-8", errors="replace") for tok in raw_cmd.split(b"\x00")]
        while tokens and not tokens[-1]:
            tokens.pop()
        if tokens:
            procs[pid] = (int(ppid_str), tokens)
    return _dedup_parent_pids(procs, self_pid)


def _count_from_ps(self_pid: int | None = None) -> int:
    if self_pid is None:
        self_pid = os.getpid()
    try:
        r = subprocess.run(
            ["ps", "-eo", "pid=,ppid=,stat=,args="],
            capture_output=True,
            text=True,
        )
    except OSError:
        return 0
    if r.returncode != 0:
        return 0
    procs: dict[int, tuple[int, str | list[str]]] = {}
    for line in (r.stdout or "").splitlines():
        parts = line.strip().split(None, 3)
        if len(parts) < 4:
            continue
        pid_s, ppid_s, state, args_s = parts
        if not (pid_s.isdigit() and ppid_s.isdigit()):
            continue
        if state.startswith("Z"):
            continue
        if re.search(r"(?:^|[/\\\s])ps(?:\s|$)", args_s.split()[0]):
            continue
        procs[int(pid_s)] = (int(ppid_s), args_s)
    return _dedup_parent_pids(procs, self_pid)


def running_dev_local() -> int:
    """当前有几个 dev_local 在跑。

    Windows 走 PowerShell Win32_Process JSON 并按父子 PID 链去重（排除 powershell.exe）。
    POSIX 优先读 /proc（保留 argv 边界并按父子 PID 去重、跳过僵尸），无 /proc 时回退 ps。
    """
    if sys.platform == "win32":
        try:
            r = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_Process | Where-Object { "
                    "$_.CommandLine -like '*dev_local.py*' -and $_.Name -ne 'powershell.exe' "
                    "} | Select-Object ProcessId,ParentProcessId,CommandLine | "
                    "ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                errors="replace",
            )
        except OSError:
            return 0
        if r.returncode != 0:
            return 0
        raw = (r.stdout or "").strip()
        if not raw:
            return 0
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return 0
        if isinstance(data, dict):
            items = [data]
        elif isinstance(data, list):
            items = data
        else:
            return 0
        self_pid = os.getpid()
        procs: dict[int, tuple[int, str | list[str]]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            pid_v = item.get("ProcessId")
            ppid_v = item.get("ParentProcessId")
            cmd = item.get("CommandLine")
            if not isinstance(cmd, str) or isinstance(pid_v, bool) or isinstance(ppid_v, bool):
                continue
            if isinstance(pid_v, int):
                pid = pid_v
            elif isinstance(pid_v, str) and pid_v.isdigit():
                pid = int(pid_v)
            else:
                continue
            if pid == self_pid:
                continue
            if isinstance(ppid_v, int):
                ppid = ppid_v
            elif isinstance(ppid_v, str) and ppid_v.isdigit():
                ppid = int(ppid_v)
            elif ppid_v is None:
                ppid = 0
            else:
                continue
            if _is_dev_local_cmd(cmd):
                procs[pid] = (ppid, cmd)
        return _dedup_parent_pids(procs, self_pid)
    proc_root = pathlib.Path("/proc")
    if proc_root.is_dir():
        return _count_from_proc(proc_root)
    return _count_from_ps()


def wait_for_idle(max_wait_s: int = 90 * 60, tolerate: int = 2) -> None:
    """等到并发的 dev_local 落到 tolerate 以下再开工。

    为什么要等：网关在多路长流并发时会掐线（Parthenon#785 实证），两个队列
    同时跑会互相拖垮。为什么容忍少量：别的会话/别的仓可能也在跑，不该被无限期挡住。
    """
    deadline = time.time() + max_wait_s
    announced = False
    while time.time() < deadline:
        n = running_dev_local()
        if n <= tolerate:
            if announced:
                note(f"并发已降到 {n}，开工")
            return
        if not announced:
            note(f"并发 {n} 高于 {tolerate}，等待…")
            announced = True
        time.sleep(60)
    note("等待超时，仍然开工（宁可撞车也不无限期饿死）")


def main() -> int:
    nums = [int(a) for a in sys.argv[1:]]
    if not nums:
        print(__doc__)
        return 1
    note(f"队列发车：{nums}")
    for i, n in enumerate(nums, 1):
        wait_for_idle()
        note(f"({i}/{len(nums)}) 开跑 #{n}")
        rc = subprocess.run([PY, "scripts/dev_local.py", str(n)], cwd=REPO_ROOT).returncode
        note(f"({i}/{len(nums)}) #{n} 结束 rc={rc} "
             f"（{_RC_MEANING.get(rc, '未知码')}）")
    note("队列跑完")
    return 0


if __name__ == "__main__":
    sys.exit(main())
