"""Privacy guarantees, enforced: no network access and no report text in any output.

Two kinds of checks:
- Static: the code in src/ imports no network library, never prints, never logs and
  never writes files. A future change that needs one of these must change this test,
  which makes the decision visible in review.
- Runtime: the linter, autocomplete and Layer 2 run over many synthetic reports with
  the network blocked and every output channel captured. Nothing may try to connect,
  and nothing may be printed, logged or warned.

The Python-level guard cannot see network calls made inside llama.cpp's C code. The
model is loaded from a local file path only (see autocomplete/model.py), and the
opt-in test at the end checks that loading and running it prints no report text.
"""

from __future__ import annotations

import ast
import logging
import os
import socket
import warnings
from pathlib import Path

import pytest

from autocomplete.history import HistoryIndex
from autocomplete.model_fallback import ModelCompleter
from autocomplete.suggest import Autocompleter
from autocomplete.templates import load_templates
from core.normalize import turkish_lower
from eval.generate import generate_reports
from eval.inject import apply_injection
from eval.model_compare import cut_points
from linter import Linter
from linter.semantic import SemanticChecker

SRC = Path(__file__).resolve().parent.parent / "src"

NETWORK_MODULES = {
    "aiohttp", "ftplib", "http", "httpx", "huggingface_hub", "imaplib", "poplib",
    "requests", "smtplib", "socket", "socketserver", "ssl", "telnetlib", "urllib",
    "urllib3", "websocket", "websockets", "xmlrpc",
}
OUTPUT_MODULES = {"logging", "warnings"}
# Calls that open connections or download weights, whatever module they come from.
NETWORK_CALLS = {"create_connection", "from_pretrained", "open_connection", "start_server", "urlopen"}
WRITE_CALLS = {"write_text", "write_bytes"}


# --- static checks ----------------------------------------------------------------

def _source_files() -> list[Path]:
    files = sorted(SRC.rglob("*.py"))
    assert files, "no source files found"
    return files


def _violations(path: Path, root: Path = SRC) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        where = f"{path.relative_to(root)}:{getattr(node, 'lineno', '?')}"
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules = [node.module]
        for module in modules:
            top = module.split(".")[0]
            if top in NETWORK_MODULES:
                found.append(f"{where}: imports network module {module}")
            if top in OUTPUT_MODULES:
                found.append(f"{where}: imports {module} (could log report text)")
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name == "print":
                found.append(f"{where}: print()")
            if name in NETWORK_CALLS:
                found.append(f"{where}: {name}() opens a connection or downloads")
            if name in WRITE_CALLS:
                found.append(f"{where}: {name}() writes a file")
            if name == "open" and _opens_for_writing(node):
                found.append(f"{where}: open() for writing")
        if isinstance(node, ast.Attribute) and node.attr in {"stdout", "stderr"}:
            found.append(f"{where}: uses sys.{node.attr}")
    return found


def _opens_for_writing(call: ast.Call) -> bool:
    mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
    if mode is None:
        return False  # the default mode is "r"
    if not isinstance(mode, ast.Constant) or not isinstance(mode.value, str):
        return True  # a mode chosen at runtime: treat it as writing
    return any(c in mode.value for c in "wax+")


def test_source_uses_no_network_and_writes_no_output() -> None:
    found = [v for path in _source_files() for v in _violations(path)]
    assert not found, "\n".join(found)


@pytest.mark.parametrize(
    "code, expected",
    [
        ("import socket", "network module socket"),
        ("from urllib.request import urlopen", "network module urllib.request"),
        ("import logging", "imports logging"),
        ("print('x')", "print()"),
        ("open(p, 'w')", "open() for writing"),
        ("open(p, mode=m)", "open() for writing"),
        ("Llama.from_pretrained('x')", "from_pretrained()"),
        ("sys.stderr.write('x')", "sys.stderr"),
        ("p.write_text('x')", "write_text()"),
    ],
)
def test_static_check_catches_each_violation(tmp_path: Path, code: str, expected: str) -> None:
    path = tmp_path / "module.py"
    path.write_text(code + "\n", encoding="utf-8")
    found = _violations(path, tmp_path)
    assert any(expected in v for v in found), found


def test_static_check_allows_reading_files(tmp_path: Path) -> None:
    path = tmp_path / "module.py"
    path.write_text("with open(p, 'rb') as f:\n    pass\nopen(p)\n", encoding="utf-8")
    assert _violations(path, tmp_path) == []


# --- runtime checks ---------------------------------------------------------------

@pytest.fixture
def network_attempts(monkeypatch) -> list[str]:
    """Block the network and record every attempt (our code may swallow the error)."""
    attempts: list[str] = []

    def refuse(name: str):
        def blocked(*args, **kwargs):
            attempts.append(name)
            raise ConnectionRefusedError(f"network access blocked in tests: {name}")
        return blocked

    for name in ("connect", "connect_ex", "bind", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse(f"socket.{name}"))
    for name in ("create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, name, refuse(name))
    return attempts


class _CompletionModel:
    """Stands in for llama.cpp in autocomplete. `fail` makes every call raise."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def complete(self, prompt, *, max_tokens, stop, should_stop=None, **kwargs) -> str:
        self.calls += 1
        if self.fail:
            raise RuntimeError(prompt[-40:])  # an error that carries report text
        return " doğal görünümdedir. Sağ"


class _SemanticModel:
    """Stands in for llama.cpp in Layer 2: flags every sentence, quoting the report."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def complete_constrained(self, prompt, *, grammar, max_tokens, should_stop=None, prefixes=()) -> str:
        self.calls += 1
        if self.fail:
            raise RuntimeError(prompt[-40:])
        sentence = prompt.rsplit("Sonuç cümlesi:", 1)[-1].strip().splitlines()[0]
        return (
            '{"contradiction": true, "findings_quote": "izlendi", '
            f'"conclusion_quote": "{sentence[:20]}"}}'
        )


def _reports() -> list[tuple[str, object]]:
    """Clean synthetic reports and a copy of each with every kind of injected error."""
    reports = generate_reports(8, seed=7)
    items = [(r.text, r.context) for r in reports]
    for report in reports:
        items += [apply_injection(report, injection) for injection in report.injections]
    return items


def _exercise_everything() -> dict[str, int]:
    """Run every public path over the synthetic reports; return call counts."""
    items = _reports()
    history = HistoryIndex(min_count=1)
    for text, context in items[:6]:
        history.add_report(text, context)
    templates = load_templates()
    linter = Linter()
    counts = {"lint": 0, "suggest": 0, "model": 0, "semantic": 0}
    for fail in (False, True):
        completion = _CompletionModel(fail)
        semantic = _SemanticModel(fail)
        checker = SemanticChecker(semantic)
        engines = [
            Autocompleter(templates, history, ModelCompleter(completion), mode=mode)
            for mode in ("word", "sentence")
        ]
        for text, context in items[6:]:
            linter.lint(text, context)
            counts["lint"] += 1
            checker.check(text, context, final=True)
            for cut in cut_points(text)[::5]:
                for typed in (cut, cut + 2):  # after a space, and inside a word
                    for engine in engines:
                        engine.suggest(text[:typed], typed, context)
                        counts["suggest"] += 1
        counts["model"] += completion.calls
        counts["semantic"] += semantic.calls
    return counts


def test_no_network_access(network_attempts: list[str]) -> None:
    counts = _exercise_everything()
    assert min(counts.values()) > 0, counts  # every path really ran
    assert network_attempts == []


def test_nothing_is_printed_logged_or_warned(capfd, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        counts = _exercise_everything()
    assert min(counts.values()) > 0, counts
    out, err = capfd.readouterr()
    assert out == ""
    assert err == ""
    assert caplog.records == []
    assert [str(w.message) for w in caught] == []


def test_the_network_guard_works(network_attempts: list[str]) -> None:
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("192.0.2.1", 80), timeout=0.1)
    assert network_attempts == ["create_connection"]


# --- with the real model (opt-in) ---------------------------------------------------

@pytest.mark.skipif(not os.environ.get("RUN_MODEL_TESTS"), reason="set RUN_MODEL_TESTS=1 (needs the weights)")
def test_real_model_makes_no_connection_and_prints_no_report_text(network_attempts: list[str], capfd) -> None:
    from autocomplete.model import load_model

    report = generate_reports(1, seed=11)[0]
    completer = ModelCompleter(load_model("qwen3.5-2b-base"))
    engine = Autocompleter(model=completer, mode="word")
    for cut in cut_points(report.text)[:8]:
        engine.suggest(report.text[:cut], cut, report.context)
    out, err = capfd.readouterr()
    printed = turkish_lower(out + err)
    words = {turkish_lower(w.strip(".,:;")) for w in report.text.split()}
    leaked = sorted(w for w in words if len(w) >= 6 and w in printed)
    assert leaked == []
    assert network_attempts == []
