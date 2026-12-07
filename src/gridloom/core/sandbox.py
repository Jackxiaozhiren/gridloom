"""Restricted Python execution boundary for agent-generated analysis code.

Execution happens in a fresh, isolated subprocess with:

* a hard wall-clock timeout that kills the whole process group;
* AST preflight that rejects imports and calls outside the declared boundary;
* address-space and CPU resource limits on POSIX;
* a whitelisted builtins mapping;
* structured exception and traceback capture via a JSON sidecar.

The sandbox is intended for analysis snippets and exported reports, not as a
general security container for hostile code. It is intentionally local-only.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_POSIX = os.name == "posix"

_DEFAULT_IMPORTS = (
    "__future__",
    "math",
    "statistics",
    "json",
    "itertools",
    "collections",
    "duckdb",
    "pyarrow",
    "pandas",
    "polars",
    "numpy",
)

_WRAPPER = r"""
from __future__ import annotations

import ast
import builtins
import io
import json
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout

code_path, result_path, policy_json = sys.argv[1], sys.argv[2], sys.argv[3]
policy = json.loads(policy_json)
allowed = set(policy["allowed_imports"])
max_output = int(policy["max_output_chars"])

try:
    import resource

    memory = int(policy["memory_limit_mb"]) * 1024 * 1024
    cpu = max(1, int(float(policy["timeout_seconds"])) + 1)
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
except Exception:
    pass

FORBIDDEN_CALLS = {
    "open", "eval", "exec", "compile", "__import__", "system", "popen",
    "remove", "unlink", "rmtree", "connect", "urlopen", "request",
    "load_library", "fork", "spawn", "kill",
}
FORBIDDEN_ATTRS = {
    "system", "popen", "remove", "unlink", "rmtree", "urlopen",
    "request", "load_library", "fork", "spawn", "kill", "subprocess",
    "socket", "ctypes",
}
BUILTIN_NAMES = (
    "print", "len", "range", "min", "max", "sum", "abs", "round", "pow",
    "divmod", "int", "float", "str", "bool", "list", "tuple", "set",
    "frozenset", "dict", "sorted", "enumerate", "zip", "map", "filter",
    "any", "all", "repr", "format", "ord", "chr", "isinstance",
    "issubclass", "hash", "id", "Exception", "ValueError", "TypeError",
    "RuntimeError", "ZeroDivisionError", "KeyError", "IndexError",
)

real_import = builtins.__import__


def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = name.split(".")[0]
    if root not in allowed:
        raise ImportError(f"import of {root!r} is not allowed in the sandbox")
    return real_import(name, globals, locals, fromlist, level)


safe_builtins = {name: getattr(builtins, name) for name in BUILTIN_NAMES}
safe_builtins["__import__"] = guarded_import


def preflight(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in allowed:
                    raise ValueError(
                        f"forbidden import: {alias.name!r}; allowed: {sorted(allowed)}"
                    )
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root not in allowed:
                raise ValueError(
                    f"forbidden import: {root!r}; allowed: {sorted(allowed)}"
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                raise ValueError(f"forbidden call: {node.func.id}()")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTRS or (
                node.attr.startswith("__") and node.attr.endswith("__")
            ):
                raise ValueError(f"forbidden attribute: {node.attr}")


result: dict[str, Any] = {
    "ok": False,
    "stdout": "",
    "stderr": "",
    "exception": None,
    "traceback": None,
}
out = io.StringIO()
err = io.StringIO()
try:
    source = open(code_path, encoding="utf-8").read()
    tree = ast.parse(source, filename="sandbox_code.py")
    preflight(tree)
    compiled = compile(tree, "sandbox_code.py", "exec")
    with redirect_stdout(out), redirect_stderr(err):
        exec(compiled, {"__name__": "__main__", "__builtins__": safe_builtins})
    result["ok"] = True
except BaseException as exc:  # noqa: BLE001 - structured capture is the point
    err.write(f"{type(exc).__name__}: {exc}\n")
    result["exception"] = f"{type(exc).__name__}: {exc}"
    result["traceback"] = "".join(
        traceback.format_exception(type(exc), exc, exc.__traceback__)
    )
finally:
    result["stdout"] = out.getvalue()[:max_output]
    result["stderr"] = err.getvalue()[:max_output]
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False)
"""


@dataclass(frozen=True)
class SandboxPolicy:
    """Boundaries applied to one execution."""

    timeout_seconds: float = 5.0
    memory_limit_mb: int = 1024
    allowed_imports: tuple[str, ...] = _DEFAULT_IMPORTS
    max_output_chars: int = 20_000


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    stdout: str
    stderr: str
    exit_code: int
    duration_ms: float
    exception: str | None = None
    traceback: str | None = None
    timed_out: bool = False


def _terminate(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if not _POSIX or not hasattr(os, "killpg"):
        process.kill()
        return
    try:
        os.killpg(process.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except (ProcessLookupError, PermissionError, OSError):
        process.kill()


def run_python(
    code: str,
    timeout_seconds: float = 5.0,
    *,
    policy: SandboxPolicy | None = None,
) -> SandboxResult:
    """Execute *code* in a hardened subprocess and return a structured result."""
    active = policy or SandboxPolicy(timeout_seconds=timeout_seconds)
    if not code.strip():
        return SandboxResult(False, "", "empty code", -1, 0.0)

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="gridloom-sandbox-") as folder:
        base = Path(folder)
        code_path = base / "code.py"
        wrapper_path = base / "wrapper.py"
        result_path = base / "result.json"
        code_path.write_text(code, encoding="utf-8")
        wrapper_path.write_text(_WRAPPER, encoding="utf-8")
        payload = json.dumps(
            {
                "allowed_imports": list(active.allowed_imports),
                "max_output_chars": active.max_output_chars,
                "memory_limit_mb": active.memory_limit_mb,
                "timeout_seconds": active.timeout_seconds,
            }
        )
        environment = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
        }
        process: subprocess.Popen[str] | None = None
        popen_kwargs: dict[str, Any] = {
            "cwd": folder,
            "env": environment,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
        }
        if _POSIX:
            # Windows has no process groups; a plain process.kill() fallback is used.
            popen_kwargs["start_new_session"] = True
        try:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(wrapper_path),
                    str(code_path),
                    str(result_path),
                    payload,
                ],
                **popen_kwargs,
            )
            stdout, stderr = process.communicate(timeout=active.timeout_seconds)
        except subprocess.TimeoutExpired:
            if process is not None:
                _terminate(process)
                stdout, stderr = process.communicate()
            duration = (time.perf_counter() - started) * 1000
            return SandboxResult(
                False,
                "",
                (
                    f"execution timed out after {active.timeout_seconds:g}s; "
                    "the process group was forcibly terminated"
                ),
                -2,
                duration,
                exception="SandboxTimeout",
                timed_out=True,
            )
        except OSError as exc:
            duration = (time.perf_counter() - started) * 1000
            return SandboxResult(False, "", str(exc), -3, duration)

        duration = (time.perf_counter() - started) * 1000
        if not result_path.exists():
            return SandboxResult(
                False,
                stdout,
                stderr or "sandbox did not produce a result document",
                process.returncode if process else -4,
                duration,
            )
        try:
            document: dict[str, Any] = json.loads(result_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return SandboxResult(False, stdout, str(exc), -5, duration)

        return SandboxResult(
            bool(document.get("ok")),
            str(document.get("stdout") or ""),
            str(document.get("stderr") or ""),
            process.returncode if process else -4,
            duration,
            exception=document.get("exception"),
            traceback=document.get("traceback"),
        )
