"""The llmbench command."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from llmbench import __version__, report, results, runner, tasks
from llmbench.judge import PASS_MARK, Judge
from llmbench.ollama import DEFAULT_HOST, Ollama, OllamaError
from llmbench.store import Store

DEFAULT_OUT = Path("results")


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog="llmbench", description="Compare local language models on your own machine."
    )
    top.add_argument("--version", action="version", version=f"llmbench {__version__}")
    commands = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, help_text: str, *, models=False, suites=False, ollama=False, judge=False):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        if models:
            sub.add_argument("--models", nargs="+", metavar="MODEL", required=models == "required")
        if suites:
            sub.add_argument("--suites", nargs="+", metavar="SUITE", help="default: all of them")
        if judge:
            sub.add_argument("--judge", metavar="MODEL", help="model that grades written answers")
            sub.add_argument(
                "--force-judge",
                action="store_true",
                help="use the judge even if it fails its check",
            )
        if ollama:
            sub.add_argument("--host", default=DEFAULT_HOST, help=f"default: {DEFAULT_HOST}")
        sub.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for results")
        return sub

    add("doctor", "Check that everything is ready.", ollama=True)
    add("suites", "List the benchmark suites.")
    add("run", "Ask, grade and report.", models="required", suites=True, ollama=True, judge=True)
    add("grade", "Grade saved answers again.", models=True, suites=True, ollama=True, judge=True)
    add(
        "check-judge",
        "Test whether models can be trusted as judges.",
        models="required",
        ollama=True,
    )
    add("report", "Write the report from saved results.", models=True, suites=True)
    return top


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles may not default to UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    args = _parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except (OllamaError, tasks.SuiteError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Everything so far is saved; run the same command to continue.")
        return 130


def _store(args) -> Store:
    return Store(args.out / "llmbench.db")


def doctor(args) -> int:
    print(f"llmbench {__version__}, Python {sys.version.split()[0]}")
    with Ollama(args.host) as client:
        print(f"Ollama {client.version()} at {client.host}")
        installed = client.models()
    if not installed:
        print("No models yet. Try: ollama pull llama3.2:1b")
        return 1
    for m in sorted(installed, key=lambda m: m.size_mb):
        print(f"  {m.name:<24} {m.parameters:>8}  {m.quantization:<8} {m.size_mb:>7.0f} MB")
    print(f"{len(tasks.load_many(None))} tasks in {len(tasks.available())} suites. Ready.")
    return 0


def suites(_args) -> int:
    for name in tasks.available():
        items = tasks.load(name)
        kinds = ", ".join(sorted({t.kind for t in items}))
        print(f"{name:<12} {len(items):>3} tasks   graded by: {kinds}")
    return 0


def run(args) -> int:
    chosen = tasks.load_many(args.suites)
    with Ollama(args.host) as client, _store(args) as store:
        progress = runner.collect_answers(client, store, args.models, chosen)
        names = [client.find(n).name for n in args.models]
        _grade(args, client, store, names, chosen)
        _finish(args, store, names, chosen)
    for failure in progress.failures:
        print(f"no answer: {failure}", file=sys.stderr)
    return 1 if progress.failures else 0


def grade(args) -> int:
    chosen = tasks.load_many(args.suites)
    with Ollama(args.host) as client, _store(args) as store:
        names = _names(args, store)
        _grade(args, client, store, names, chosen)
        _finish(args, store, names, chosen)
    return 0


def _names(args, store: Store) -> list[str]:
    saved = [m["name"] for m in store.models()]
    if not args.models:
        if not saved:
            raise OllamaError(f"nothing saved in {args.out} yet. Start with: llmbench run")
        return saved
    names = [n if n in saved else f"{n}:latest" for n in args.models]
    if missing := [n for n in names if n not in saved]:
        raise OllamaError(f"no saved answers for {', '.join(missing)}")
    return names


def _grade(args, client: Ollama, store: Store, names: list[str], chosen) -> None:
    judge, digest = None, None
    needs_judge = any(t.kind == "checklist" for t in chosen)
    if args.judge and needs_judge:
        result = runner.qualify(client, store, args.judge, tasks.load_many(None))
        if result.trusted or args.force_judge:
            found = client.find(args.judge)
            judge, digest = Judge(client, found.name), found.digest
            store.set_fact("judge", {"name": found.name, "digest": digest, **result.to_dict()})
        else:
            print(
                f"{args.judge} is right {result.balanced_accuracy:.0%} of the time on known "
                f"answers, below the {PASS_MARK:.0%} it needs. Written answers stay ungraded."
            )
    elif needs_judge and not store.fact("judge"):
        print("No judge model given, so written answers stay ungraded. Add one with --judge.")
    print("grading")
    progress = runner.grade_all(store, names, chosen, judge, digest)
    if judge:
        runner.quietly(client.unload, judge.model)
    for failure in progress.failures:
        print(f"not graded: {failure}", file=sys.stderr)


def check_judge(args) -> int:
    chosen = tasks.load_many(None)
    trusted = 0
    with Ollama(args.host) as client, _store(args) as store:
        for name in args.models:
            r = runner.qualify(client, store, name, chosen)
            runner.quietly(client.unload, name)
            trusted += r.trusted
            print(
                f"{name:<22} {r.balanced_accuracy:>4.0%} right overall   "
                f"covered points {r.covered_right}/{r.covered_total}   "
                f"missing points {r.missing_right}/{r.missing_total}   "
                f"{'good enough' if r.trusted else 'NOT good enough'}"
            )
    return 0 if trusted else 1


def write_report(args) -> int:
    chosen = tasks.load_many(args.suites)
    with _store(args) as store:
        _finish(args, store, _names(args, store), chosen)
    return 0


def _finish(args, store: Store, names: list[str], chosen) -> None:
    found = results.gather(store, names, chosen)
    print()
    print(report.table(found))
    written = report.write(found, args.out)
    print(f"\nReport: {written}")


COMMANDS = {
    "doctor": doctor,
    "suites": suites,
    "run": run,
    "grade": grade,
    "check-judge": check_judge,
    "report": write_report,
}
