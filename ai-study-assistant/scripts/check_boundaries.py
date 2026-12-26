"""Fails when a service reaches into another one. Services share only libs/asa_common and talk over HTTP and events.

    python scripts/check_boundaries.py
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {p.name: p for p in sorted((ROOT / "services").iterdir()) if p.is_dir()}
OWN = {"app", "scripts", "tests", "judge", "eval"}      # packages that exist per service
# The tests of practice judge with the real judge code, so a change of the judge cannot break practice unnoticed.
ALLOWED = {("services/practice/tests/practice_fixtures.py", "judge.runner")}


def imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.lineno, node.module


def problems():
    for name, folder in SERVICES.items():
        others = "|".join(n for n in SERVICES if n != name)
        for path in folder.rglob("*.py"):
            where = path.relative_to(ROOT).as_posix()
            for line, module in imports(path):
                parts = module.split(".")
                if (where, module) in ALLOWED:
                    continue
                if parts[0] == "services":
                    yield f"{where}:{line}: imports {module}"
                elif parts[0] in OWN:      # every service has a package `app`: it must mean its own
                    target = folder.joinpath(*parts)
                    if not (target.is_dir() or target.with_suffix(".py").is_file()):
                        yield f"{where}:{line}: {module} is not part of this service"
            for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(rf"services/(?:{others})/(?:app|judge)\b", text) and not text.lstrip().startswith("#"):
                    yield f"{where}:{number}: refers to the code of another service"
        for file in folder.glob("Dockerfile"):
            for number, text in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
                if re.match(rf"\s*(?:COPY|ADD)\b.*services/(?:{others})/", text):
                    yield f"{file.relative_to(ROOT).as_posix()}:{number}: copies another service into the image"
    for path in (ROOT / "libs" / "asa_common").rglob("*.py"):
        for line, module in imports(path):
            if module.split(".")[0] in OWN | {"services"}:
                yield f"{path.relative_to(ROOT).as_posix()}:{line}: the shared library imports {module}"


found = list(problems())
print("\n".join(found) or f"{len(SERVICES)} services, no service reaches into another one")
sys.exit(bool(found))
