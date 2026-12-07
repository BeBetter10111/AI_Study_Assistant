"""Run a program on a set of inputs, measure time/memory and classify the raw result.

Two runners with the same interface ``Runner.run(...)``:

* ``NsjailRunner`` (the real environment, inside the ``judge`` container): each run is a process in its own namespaces
  (PID, mount, network, user, IPC, UTS), the root filesystem is an empty tmpfs with only ``/usr`` + ``/lib*`` bind-mounted READ-ONLY
  + the code directory, no network (not even loopback), no ``/proc``, running as uid 99999, with limits on CPU / virtual memory /
  size of files written / number of processes / number of open files.
* ``SubprocessRunner`` (dev/test): rlimit only, NO filesystem/network isolation => NOT safe for untrusted code.
  The judge server refuses to use it unless ``JUDGE_ALLOW_UNSAFE=true`` is set.

stdout/stderr are written to a FILE (not a pipe): ``RLIMIT_FSIZE`` stops a program that prints forever (=> OLE) while
the judge process does not have to hold gigabytes of output in RAM.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Sequence

from judge.languages import LanguageSpec, get_language, local_run_cmd

logger = logging.getLogger(__name__)

# Raw run statuses (the backend turns these into verdicts after comparing outputs).
OK = "OK"
TLE = "TLE"          # time limit exceeded (CPU time over the limit, or killed by the wall-clock timer)
MLE = "MLE"          # memory limit exceeded
RE = "RE"            # runtime error (non-zero exit / killed by a signal)
OLE = "OLE"          # output limit exceeded
SE = "SE"            # system error: the sandbox itself failed — never the student's fault

STDERR_KEEP_BYTES = 4096
# Python needs some virtual address space beyond the heap it actually uses (interpreter, shared libraries, arenas).
# RLIMIT_AS = memory limit + this headroom; real usage is then checked against ru_maxrss.
AS_HEADROOM_MB = 96
STACK_MB = 64            # deep recursion in Python solutions (sys.setrecursionlimit) needs a large C stack.

LAUNCHER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher.py")
SAFE_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": "/tmp"}


@dataclass(frozen=True)
class Limits:
    time_limit_ms: int
    memory_mb: int
    output_limit_kb: int = 1024

    @property
    def cpu_rlimit_s(self) -> int:
        # The kernel limit is a backstop in whole seconds; the precise check uses measured CPU time.
        return max(1, math.ceil(self.time_limit_ms / 1000) + 1)

    @property
    def wall_limit_s(self) -> float:
        # Wall-clock backstop for programs that sleep / block on input instead of burning CPU.
        return max(2.0 * self.time_limit_ms / 1000, self.time_limit_ms / 1000 + 1.0)


@dataclass
class RunOutcome:
    status: str
    stdout: str
    stderr: str
    time_ms: int
    wall_ms: int
    memory_kb: int
    exit_code: Optional[int] = None
    signal: Optional[int] = None

    def to_dict(self) -> Dict:
        return asdict(self)


def _tail(data: bytes, keep: int) -> str:
    if len(data) > keep:
        data = b"...\n" + data[-keep:]
    return data.decode("utf-8", errors="replace")


def classify(
    *,
    killed_by_wall: bool,
    sig: Optional[int],
    exit_code: Optional[int],
    cpu_ms: int,
    memory_kb: int,
    stdout_bytes: int,
    stderr_text: str,
    limits: Limits,
) -> str:
    """Priority order: OLE > TLE > MLE > RE > OK (like most online judges)."""
    if sig == signal.SIGXFSZ or stdout_bytes > limits.output_limit_kb * 1024:
        return OLE
    if killed_by_wall or sig == signal.SIGXCPU or cpu_ms > limits.time_limit_ms:
        return TLE
    if memory_kb > limits.memory_mb * 1024 or "MemoryError" in stderr_text:
        return MLE
    if sig == signal.SIGKILL and cpu_ms >= 0.9 * limits.time_limit_ms:
        return TLE  # hard CPU rlimit reached
    if sig is not None or (exit_code or 0) != 0:
        return RE
    return OK


class Runner:
    """Base: prepare the IO files, hand over to ``launcher.py`` (a small, separate process) to spawn + measure, then classify.

    Measured by the launcher instead of forking directly from this process: see the docstring of ``judge/launcher.py``.
    """

    name = "base"

    def argv(self, cmd: Sequence[str], code_dir: str, limits: Limits, log_path: str) -> List[str]:
        raise NotImplementedError

    def rlimits(self, limits: Limits) -> Optional[Dict[str, int]]:
        """rlimits the launcher sets on the child process (None = the runner handles it itself, like nsjail)."""
        return None

    def cwd(self, code_dir: str) -> Optional[str]:
        return code_dir

    def interpret(self, log_path: str, sig: Optional[int], exit_code: Optional[int]):
        """Hook for a wrapping runner (nsjail) to translate its own exit code => (sig, exit_code, killed, system_error)."""
        return sig, exit_code, False, None

    def run(self, cmd: Sequence[str], code_dir: str, stdin: bytes, limits: Limits) -> RunOutcome:
        return self.run_batch(cmd, code_dir, [stdin], limits)[0]

    def run_batch(self, cmd: Sequence[str], code_dir: str, stdins: List[bytes], limits: Limits,
                  stop_on_failure: bool = False) -> List[Optional[RunOutcome]]:
        """Run the same program on several inputs. An element of ``None`` = skipped (``stop_on_failure``)."""
        batch_dir = tempfile.mkdtemp(prefix="io-", dir=os.path.dirname(code_dir))
        try:
            jobs, paths = [], []
            for i, data in enumerate(stdins):
                io_dir = os.path.join(batch_dir, str(i))
                os.mkdir(io_dir)
                p = {n: os.path.join(io_dir, n) for n in ("stdin", "stdout", "stderr", "sandbox.log")}
                with open(p["stdin"], "wb") as f:
                    f.write(data)
                paths.append(p)
                jobs.append({
                    "argv": self.argv(cmd, code_dir, limits, p["sandbox.log"]),
                    "cwd": self.cwd(code_dir), "env": dict(SAFE_ENV), "rlimits": self.rlimits(limits),
                    "stdin": p["stdin"], "stdout": p["stdout"], "stderr": p["stderr"],
                    "wall_s": limits.wall_limit_s + 0.5,
                })
            raw = self._launch(jobs, limits, stop_on_failure)
            return [None if r.get("skipped") else self._outcome(r, p, limits) for r, p in zip(raw, paths)]
        finally:
            shutil.rmtree(batch_dir, ignore_errors=True)

    def _launch(self, jobs: List[Dict], limits: Limits, stop_on_failure: bool) -> List[Dict]:
        request = {"jobs": jobs, "time_limit_ms": limits.time_limit_ms, "stop_on_failure": stop_on_failure}
        budget = sum(j["wall_s"] for j in jobs) + 30
        try:
            proc = subprocess.run([sys.executable, "-I", "-S", LAUNCHER], input=json.dumps(request).encode(),
                                  capture_output=True, timeout=budget, env=dict(SAFE_ENV))
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.decode(errors="replace")[-1000:])
            results = json.loads(proc.stdout)["results"]
            if len(results) != len(jobs):
                raise RuntimeError("launcher returned a wrong number of results")
            return results
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError, KeyError) as exc:
            logger.error("Launcher failed: %s", exc)
            return [{"spawn_error": f"launcher failed: {exc}"} for _ in jobs]

    def _outcome(self, raw: Dict, p: Dict[str, str], limits: Limits) -> RunOutcome:
        if raw.get("spawn_error"):
            return RunOutcome(SE, "", f"sandbox spawn failed: {raw['spawn_error']}"[:500], 0, 0, 0)
        sig, exit_code, killed_inner, system_error = self.interpret(p["sandbox.log"], raw.get("signal"),
                                                                    raw.get("exit_code"))
        killed_by_wall = bool(raw.get("killed_by_wall")) or killed_inner
        cpu_ms, wall_ms, memory_kb = int(raw["cpu_ms"]), int(raw["wall_ms"]), int(raw["maxrss_kb"])
        stdout_size = os.path.getsize(p["stdout"])
        keep = limits.output_limit_kb * 1024
        with open(p["stdout"], "rb") as f:
            stdout_bytes = f.read(keep + 1)
        with open(p["stderr"], "rb") as f:
            f.seek(max(0, os.path.getsize(p["stderr"]) - STDERR_KEEP_BYTES))
            stderr_text = _tail(f.read(), STDERR_KEEP_BYTES)

        if system_error:
            return RunOutcome(SE, "", system_error, cpu_ms, wall_ms, memory_kb, exit_code, sig)

        status_name = classify(
            killed_by_wall=killed_by_wall, sig=sig, exit_code=exit_code, cpu_ms=cpu_ms, memory_kb=memory_kb,
            stdout_bytes=stdout_size, stderr_text=stderr_text, limits=limits,
        )
        return RunOutcome(
            status=status_name,
            stdout=stdout_bytes[:keep].decode("utf-8", errors="replace"),
            stderr=stderr_text,
            time_ms=cpu_ms,
            wall_ms=wall_ms,
            memory_kb=memory_kb,
            exit_code=exit_code,
            signal=sig,
        )


class SubprocessRunner(Runner):
    """rlimit only — for test/dev. Does not block file reads or network access!"""

    name = "subprocess"

    def argv(self, cmd, code_dir, limits, log_path):
        return list(cmd)

    def rlimits(self, limits: Limits) -> Dict[str, int]:
        mb = 1024 * 1024
        return {
            "as_bytes": (limits.memory_mb + AS_HEADROOM_MB + STACK_MB) * mb,
            "cpu_s": limits.cpu_rlimit_s,
            "fsize_bytes": limits.output_limit_kb * 1024 + 1,
            "stack_bytes": STACK_MB * mb,
        }


_NSJAIL_SIGNAL = re.compile(r"terminated with signal: \w+ \((\d+)\)")
_NSJAIL_EXIT = re.compile(r"exited with status: (\d+)")
_NSJAIL_TIME = re.compile(r"run time >= time limit")
_NSJAIL_FATAL = re.compile(r"^\[[EF]\]", re.MULTILINE)


class NsjailRunner(Runner):
    name = "nsjail"

    def __init__(self, nsjail_path: str = "/usr/local/bin/nsjail", sandbox_uid: int = 99999,
                 extra_ro_mounts: Sequence[str] = ()):
        self.nsjail_path = nsjail_path
        self.sandbox_uid = sandbox_uid
        self.ro_mounts = [p for p in ("/usr", "/lib", "/lib64", "/bin", "/etc/ld.so.cache") if os.path.exists(p)]
        self.ro_mounts += list(extra_ro_mounts)

    def cwd(self, code_dir):
        return None

    def _id_map(self) -> str:
        # As root, map the sandbox uid to the SAME unprivileged uid outside. As non-root we may only map our own uid.
        outside = self.sandbox_uid if os.geteuid() == 0 else os.geteuid()
        return f"{self.sandbox_uid}:{outside}:1"

    def argv(self, cmd, code_dir, limits, log_path):
        out_mb = max(1, math.ceil((limits.output_limit_kb * 1024 + 1) / (1024 * 1024)))
        gid_out = self.sandbox_uid if os.geteuid() == 0 else os.getegid()
        args = [
            self.nsjail_path, "--mode", "o", "--log", log_path,
            "--hostname", "judge", "--cwd", "/sandbox",
            "--user", self._id_map(), "--group", f"{self.sandbox_uid}:{gid_out}:1",
            "--time_limit", str(math.ceil(limits.wall_limit_s)),
            "--rlimit_as", str(limits.memory_mb + AS_HEADROOM_MB + STACK_MB),
            "--rlimit_cpu", str(limits.cpu_rlimit_s),
            "--rlimit_fsize", str(out_mb),
            "--rlimit_nofile", "64",
            "--rlimit_nproc", "64",
            "--rlimit_stack", str(STACK_MB),
            "--max_cpus", "1",
            "--disable_proc",
            "--iface_no_lo",
        ]
        for key, value in SAFE_ENV.items():
            args += ["--env", f"{key}={value}"]
        for path in self.ro_mounts:
            args += ["-R", path]
        args += ["-R", f"{code_dir}:/sandbox", "-T", "/tmp", "--"]
        return args + list(cmd)

    def interpret(self, log_path, sig, exit_code):
        try:
            with open(log_path, "r", errors="replace") as f:
                log = f.read()
        except OSError:
            log = ""
        killed = bool(_NSJAIL_TIME.search(log))
        m_sig = _NSJAIL_SIGNAL.search(log)
        m_exit = _NSJAIL_EXIT.search(log)
        if m_sig:
            return int(m_sig.group(1)), None, killed, None
        if m_exit:
            return None, int(m_exit.group(1)), killed, None
        if killed:
            return signal.SIGKILL, None, True, None
        if _NSJAIL_FATAL.search(log) or exit_code == 255:
            # nsjail could not even start the child (namespaces not permitted, bad mount...).
            logger.error("nsjail failed: %s", log[-2000:])
            return sig, exit_code, False, "sandbox failed to start (see judge logs)"
        return sig, exit_code, False, None


# ---------------------------------------------------------------------------------------------------------------
# Batch execution: one program against many inputs.
# ---------------------------------------------------------------------------------------------------------------

MAX_SOURCE_BYTES = 64 * 1024
MAX_TESTS = 60
MAX_INPUT_BYTES = 4 * 1024 * 1024
MAX_TOTAL_INPUT_BYTES = 16 * 1024 * 1024


class RequestError(ValueError):
    """Invalid request (too large, unknown language...) — the server returns 400."""


def _command_for(spec: LanguageSpec, runner: Runner) -> List[str]:
    return local_run_cmd(spec) if isinstance(runner, SubprocessRunner) else list(spec.run_cmd)


def execute(
    *,
    language: str,
    source: str,
    tests: List[Dict[str, str]],
    time_limit_ms: int,
    memory_mb: int,
    runner: Runner,
    output_limit_kb: int = 1024,
    stop_on_first_failure: bool = False,
    work_dir: Optional[str] = None,
) -> Dict:
    """Run ``source`` on each ``tests[i]["input"]``.

    Returns ``{"compile": {"ok", "message", "line"}, "results": [{"id", "status", "stdout", ...}]}``.
    Compile error => ``results`` is empty. ``stop_on_first_failure`` => tests after the first non-OK one are skipped
    (used for contests; practice runs everything for diagnosis).
    """
    try:
        spec = get_language(language)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise RequestError(f"Source code is larger than {MAX_SOURCE_BYTES // 1024} KB.")
    if not 1 <= len(tests) <= MAX_TESTS:
        raise RequestError(f"Between 1 and {MAX_TESTS} tests are required.")
    sizes = [len(t.get("input", "").encode("utf-8")) for t in tests]
    if max(sizes) > MAX_INPUT_BYTES or sum(sizes) > MAX_TOTAL_INPUT_BYTES:
        raise RequestError("Test input is too large.")
    if not (50 <= time_limit_ms <= 15000) or not (16 <= memory_mb <= 2048):
        raise RequestError("Limits out of range.")

    if spec.compile_check is not None:
        check = spec.compile_check(source)
        if not check.ok:
            return {"compile": {"ok": False, "message": check.message, "line": check.line}, "results": []}

    limits = Limits(time_limit_ms=time_limit_ms, memory_mb=memory_mb, output_limit_kb=output_limit_kb)
    job_dir = tempfile.mkdtemp(prefix="job-", dir=work_dir)
    try:
        code_dir = os.path.join(job_dir, "code")
        os.mkdir(code_dir)
        src_path = os.path.join(code_dir, spec.source_name)
        with open(src_path, "w", encoding="utf-8") as f:
            f.write(source)
        # The sandbox user must be able to traverse/read the code (it is mounted read-only).
        os.chmod(job_dir, 0o755)
        os.chmod(code_dir, 0o755)
        os.chmod(src_path, 0o644)

        outcomes = runner.run_batch(_command_for(spec, runner), code_dir,
                                    [t.get("input", "").encode("utf-8") for t in tests], limits,
                                    stop_on_failure=stop_on_first_failure)
        results = []
        for i, (test, outcome) in enumerate(zip(tests, outcomes)):
            test_id = str(test.get("id", i))
            if outcome is None:
                results.append({"id": test_id, "status": "SKIPPED", "stdout": "", "stderr": "", "time_ms": 0,
                                "wall_ms": 0, "memory_kb": 0, "exit_code": None, "signal": None})
            else:
                results.append({"id": test_id, **outcome.to_dict()})
        return {"compile": {"ok": True, "message": "", "line": None}, "results": results}
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


def make_runner(kind: str, **kwargs) -> Runner:
    kind = (kind or "nsjail").strip().lower()
    if kind == "nsjail":
        return NsjailRunner(**kwargs)
    if kind == "subprocess":
        return SubprocessRunner()
    raise ValueError(f"Unknown runner '{kind}' (nsjail | subprocess)")
