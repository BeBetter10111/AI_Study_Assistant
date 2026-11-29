"""Danh mục ngôn ngữ judge hỗ trợ.

Thêm ngôn ngữ = thêm một ``LanguageSpec``. Ví dụ Java (chưa bật — chỉ thêm khi thật sự cần, và phải cài JDK
vào ``Dockerfile.judge`` + bind-mount thư mục JDK trong ``runner.NsjailRunner``)::

    "java": LanguageSpec(
        name="java", source_name="Main.java",
        compile_cmd=["/usr/bin/javac", "-encoding", "UTF-8", "Main.java"],
        run_cmd=["/usr/bin/java", "-Xss64m", "-XX:+UseSerialGC", "Main"],
        # JVM tự dự trữ nhiều bộ nhớ ảo: giới hạn bằng -Xmx thay vì RLIMIT_AS.
    ),
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Callable, List, Optional

# Interpreter used INSIDE the sandbox. In the judge image this is the slim image's python.
SANDBOX_PYTHON = "/usr/local/bin/python3"


@dataclass(frozen=True)
class CompileCheck:
    ok: bool
    message: str = ""
    line: Optional[int] = None


def _python_compile_check(source: str) -> CompileCheck:
    """Bắt lỗi cú pháp KHÔNG cần chạy code: ``compile()`` chỉ parse + sinh bytecode, không thực thi gì.

    Nhờ vậy lỗi biên dịch (CE) được báo ngay, kèm số dòng, mà không tốn một lần khởi động sandbox.
    """
    try:
        compile(source, "main.py", "exec", dont_inherit=True)
    except SyntaxError as exc:  # includes IndentationError / TabError
        where = f"dòng {exc.lineno}" if exc.lineno else "không rõ dòng"
        return CompileCheck(False, f"{type(exc).__name__}: {exc.msg} ({where})", exc.lineno)
    except (ValueError, MemoryError, RecursionError) as exc:  # NUL bytes, absurdly nested expressions
        return CompileCheck(False, f"{type(exc).__name__}: {exc}")
    return CompileCheck(True)


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    source_name: str
    run_cmd: List[str]
    # In-process syntax check (safe: does not execute code). None = the language has no fast check.
    compile_check: Optional[Callable[[str], CompileCheck]] = None
    # Command run once (inside the sandbox) before the tests, e.g. javac. Not used by Python.
    compile_cmd: List[str] = field(default_factory=list)


LANGUAGES = {
    "python": LanguageSpec(
        name="python",
        source_name="main.py",
        # -I: isolated mode (ignore PYTHON* env vars and user site-packages); -B: do not write .pyc
        # (the code directory is mounted read-only); -S: skip `site` => faster start-up.
        run_cmd=[SANDBOX_PYTHON, "-I", "-B", "-S", "-X", "utf8", "main.py"],
        compile_check=_python_compile_check,
    ),
}


def get_language(name: str) -> LanguageSpec:
    try:
        return LANGUAGES[name]
    except KeyError as exc:
        raise ValueError(f"Unsupported language '{name}'. Supported: {', '.join(sorted(LANGUAGES))}") from exc


def local_run_cmd(spec: LanguageSpec) -> List[str]:
    """Lệnh chạy cho runner ``subprocess`` (dev/test): dùng interpreter hiện tại thay vì đường dẫn trong sandbox."""
    if spec.name == "python":
        return [sys.executable, *spec.run_cmd[1:]]
    return list(spec.run_cmd)
