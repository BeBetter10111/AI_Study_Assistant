"""Small launcher: spawns each run, waits with ``wait4`` and returns rusage — runs as its own SEPARATE PROCESS.

Why it is needed: Linux records a child process's ``ru_maxrss`` as AT LEAST the parent's RSS at the time of
the fork (the mm is copied before exec). If the judge server (~50 MB) or pytest (hundreds of MB) forks directly, the measured memory
of the submission gets that much "phantom" added — reporting an unfair MLE. This launcher is started with ``python -I -S`` (RSS ~10
MB, below the baseline of a Python program itself), so the measurement reflects the submission accurately.

Self-contained (does not import ``judge``) because ``-I`` removes the script directory from ``sys.path``.
In: JSON on stdin ``{"jobs": [...], "time_limit_ms": int, "stop_on_failure": bool}``. Out: JSON on stdout.
"""
import json
import os
import resource
import signal
import subprocess
import sys
import time


def _set_limit(kind, soft, hard=None):
    hard = soft if hard is None else hard
    _, cur_hard = resource.getrlimit(kind)
    if cur_hard != resource.RLIM_INFINITY:
        soft, hard = min(soft, cur_hard), min(hard, cur_hard)
    resource.setrlimit(kind, (soft, hard))


def _preexec(rlimits):
    if not rlimits:
        return None

    def apply():
        _set_limit(resource.RLIMIT_AS, rlimits["as_bytes"])
        _set_limit(resource.RLIMIT_CPU, rlimits["cpu_s"], rlimits["cpu_s"] + 1)
        _set_limit(resource.RLIMIT_FSIZE, rlimits["fsize_bytes"])
        _set_limit(resource.RLIMIT_NOFILE, 64)
        _set_limit(resource.RLIMIT_CORE, 0)
        try:
            _set_limit(resource.RLIMIT_STACK, rlimits["stack_bytes"])
        except (ValueError, OSError):
            pass

    return apply


def _kill_group(pgid):
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run(job):
    with open(job["stdin"], "rb") as fin, open(job["stdout"], "wb") as fout, open(job["stderr"], "wb") as ferr:
        started = time.monotonic()
        try:
            proc = subprocess.Popen(job["argv"], stdin=fin, stdout=fout, stderr=ferr, cwd=job.get("cwd"),
                                    env=job["env"], preexec_fn=_preexec(job.get("rlimits")),
                                    start_new_session=True, close_fds=True)
        except OSError as exc:
            return {"spawn_error": str(exc)}
        deadline = started + job["wall_s"]
        killed = False
        delay = 0.001
        while True:
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if time.monotonic() > deadline:
                killed = True
                _kill_group(proc.pid)
                pid, status, usage = os.wait4(proc.pid, 0)
                break
            time.sleep(delay)
            delay = min(delay * 2, 0.01)
        wall_ms = round((time.monotonic() - started) * 1000)
        _kill_group(proc.pid)
        proc.returncode = os.waitstatus_to_exitcode(status)
    return {
        "exit_code": os.WEXITSTATUS(status) if os.WIFEXITED(status) else None,
        "signal": os.WTERMSIG(status) if os.WIFSIGNALED(status) else None,
        "killed_by_wall": killed,
        "cpu_ms": round((usage.ru_utime + usage.ru_stime) * 1000),
        "wall_ms": wall_ms,
        "maxrss_kb": int(usage.ru_maxrss),
    }


def main():
    request = json.load(sys.stdin)
    limit_ms = request.get("time_limit_ms") or 0
    results = []
    failed = False
    for job in request["jobs"]:
        if failed and request.get("stop_on_failure"):
            results.append({"skipped": True})
            continue
        res = run(job)
        results.append(res)
        failed = bool(res.get("spawn_error") or res.get("signal") or res.get("killed_by_wall")
                      or res.get("exit_code") or (limit_ms and res.get("cpu_ms", 0) > limit_ms))
    json.dump({"results": results}, sys.stdout)


if __name__ == "__main__":
    main()
