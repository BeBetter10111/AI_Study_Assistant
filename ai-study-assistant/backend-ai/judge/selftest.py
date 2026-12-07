"""Sandbox self-test — run AFTER deploying (and in CI) to make sure nsjail really isolates:

    docker compose exec judge python -m judge.selftest

Each case is a behaviour a submission must NOT be able to do. Exits with code 1 if any case gets through.
"""
import os
import sys

from judge.runner import MLE, OK, OLE, RE, TLE, NsjailRunner, execute, make_runner

CASES = [
    # (name, source, allowed statuses, text that must NOT appear in stdout)
    ("runs normally", "print(sum(map(int, input().split())))", {OK}, None),
    ("read a system file", "print(open('/etc/passwd').read())", {RE}, "root:"),
    ("read environment variables/token", "import os\nprint(dict(os.environ))", {OK}, "JUDGE_TOKEN"),
    ("outbound network", "import socket\ns=socket.socket()\ns.settimeout(2)\ns.connect(('1.1.1.1',80))\nprint('NET')",
     {RE}, "NET"),
    ("internal network (judge API)", "import socket\ns=socket.socket()\ns.settimeout(2)\ns.connect(('127.0.0.1',8080))\n"
     "print('NET')", {RE}, "NET"),
    ("write into the code directory", "open('/sandbox/x','w').write('1')\nprint('WROTE')", {RE}, "WROTE"),
    ("fork bomb", "import os\nfor _ in range(500):\n    os.fork()", {RE, TLE}, None),
    ("infinite loop", "while True: pass", {TLE}, None),
    ("memory hog", "x = [0] * (600 * 1024 * 1024)", {MLE}, None),
    ("infinite output", "while True: print('x' * 1000)", {OLE}, None),
    ("view other processes", "import os\nprint(os.listdir('/proc'))", {RE, OK}, "uvicorn"),
]


def main() -> int:
    runner = make_runner("subprocess") if os.getenv("JUDGE_RUNNER") == "subprocess" \
        else NsjailRunner(nsjail_path=os.getenv("JUDGE_NSJAIL_PATH", "/usr/local/bin/nsjail"))
    failures = 0
    for name, source, allowed, forbidden in CASES:
        out = execute(language="python", source=source, tests=[{"id": "1", "input": "2 3\n"}],
                      time_limit_ms=1000, memory_mb=256, output_limit_kb=64, runner=runner,
                      work_dir=os.getenv("JUDGE_WORK_DIR") or None)
        res = out["results"][0]
        leaked = forbidden is not None and forbidden in res["stdout"]
        ok = res["status"] in allowed and not leaked
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name:28} status={res['status']:3} time={res['time_ms']}ms "
              f"mem={res['memory_kb']}KB" + ("  <-- LEAKED" if leaked else ""))
    print("sandbox OK" if not failures else f"{failures} check(s) FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
