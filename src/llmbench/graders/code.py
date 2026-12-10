"""Grade code by running it against test cases.

The answer's code runs in a separate Python process with a time limit, an empty environment
and a throwaway folder. On Linux and macOS it also gets memory and file-size limits. That stops
accidents, such as an endless loop, but it is not a security boundary against hostile code.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from llmbench.graders import Grade, graded, ungraded

TIMEOUT_S = 10
_FENCE = re.compile(r"```([^\n`]*)\n(.*?)(?:```|\Z)", re.DOTALL)
_PYTHON = {"", "python", "py", "python3"}

# Runs inside the child process. It never imports llmbench.
_CHILD = r"""
import contextlib, io, json, sys
job = json.load(open("job.json", encoding="utf-8"))
try:
    import resource
    mb = 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (job["timeout"], job["timeout"] + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (mb, mb))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (512 * mb, 512 * mb))
except (ImportError, ValueError, OSError):
    pass

def finish(**result):
    with open("result.json", "w", encoding="utf-8") as f:
        json.dump(result, f)
    sys.exit(0)

scope = {"__name__": "answer"}
crash = None
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    try:
        exec(compile(job["code"], "answer.py", "exec"), scope)
    except BaseException as exc:  # a crash after the function is defined still leaves it usable
        crash = f"{type(exc).__name__}: {exc}"
    function = scope.get(job["function"])
    passed, failure = 0, None
    if callable(function):
        for case in job["cases"]:
            try:
                got = function(*case["args"])
                want = case["returns"]
                if isinstance(got, tuple):
                    got = list(got)
                if isinstance(got, list):
                    got = [list(x) if isinstance(x, tuple) else x for x in got]
                ok = got == want and isinstance(got, bool) == isinstance(want, bool)
            except BaseException as exc:
                ok, got = False, f"{type(exc).__name__}: {exc}"
            if ok:
                passed += 1
            elif failure is None:
                args = ", ".join(repr(a) for a in case["args"])
                call = f"{job['function']}({args})"
                failure = f"{call} gave {got!r}, expected {case['returns']!r}"[:300]
finish(found=callable(function), passed=passed, failure=failure, crash=crash)
"""


def extract(answer: str) -> str | None:
    """Collect the Python in an answer.

    Models often put the function in one block and the call in another, so every block that
    parses as Python is kept, in order. A block cut off by the token limit is kept if it parses.
    """
    blocks = []
    for lang, body in _FENCE.findall(answer):
        if lang.strip().lower() in _PYTHON and _parses(body):
            blocks.append(body.strip("\n"))
    if blocks:
        return "\n\n".join(blocks)
    return answer if _parses(answer) and "def " in answer else None


def _parses(source: str) -> bool:
    try:
        ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    return bool(source.strip())


def run(answer: str, function: str, cases: list[dict], timeout: int = TIMEOUT_S) -> Grade:
    source = extract(answer)
    if source is None:
        return graded(0, "no Python code that parses")

    with tempfile.TemporaryDirectory(prefix="llmbench-", ignore_cleanup_errors=True) as folder:
        job = {"code": source, "function": function, "cases": cases, "timeout": timeout}
        Path(folder, "job.json").write_text(json.dumps(job), encoding="utf-8")
        Path(folder, "child.py").write_text(_CHILD, encoding="utf-8")
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            subprocess.run(
                [sys.executable, "-I", "child.py"],
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout + 2,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return graded(0, f"still running after {timeout} seconds")
        except OSError as exc:
            return ungraded(f"could not start Python to run the code: {exc}")
        try:
            result = json.loads(Path(folder, "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return graded(0, "the code killed its own process or ran out of time or memory")

    total = len(cases)
    if not result["found"]:
        why = f" ({result['crash']})" if result["crash"] else ""
        return graded(0, f"no function called {function}{why}"[:300], passed=0, total=total)
    if result["passed"] == total:
        return graded(1, f"passed all {total} cases", passed=total, total=total)
    reason = f"passed {result['passed']} of {total} cases: {result['failure']}"
    return graded(0, reason, passed=result["passed"], total=total)
