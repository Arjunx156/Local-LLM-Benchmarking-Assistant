"""Write results as a table, a spreadsheet-friendly CSV, JSON, Markdown and an HTML page."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from llmbench import __version__, ollama
from llmbench.results import LANGUAGES, Results

_TEMPLATE = Path(__file__).parent / "report.html"


def _pct(value: float | None) -> str:
    # Round halves up, as the HTML page does. Python's own rounding would turn 62.5 into 62.
    return "–" if value is None else f"{int(value * 100 + 0.5)}%"


def _range(value) -> str:
    return "–" if value is None else f"{_pct(value[0])[:-1]}–{_pct(value[1])}"


def _grid(found: Results) -> tuple[list[str], list[list[str]]]:
    head = [
        "Model",
        "Score",
        "95% range",
        *[s.capitalize() for s in found.suites],
        "Tokens/s",
        "First token",
        "Memory",
        "Ungraded",
    ]
    body = []
    for m in found.models:
        scores = m.suite_scores()
        memory = m.info.get("memory_mb")
        body.append(
            [
                m.name,
                _pct(m.overall),
                _range(m.interval),
                *[_pct(scores.get(s)) for s in found.suites],
                f"{m.tokens_per_s:.1f}" if m.tokens_per_s else "–",
                f"{m.ttft_ms / 1000:.2f} s" if m.ttft_ms else "–",
                f"{memory / 1024:.1f} GB" if memory else "–",
                str(len(m.ungraded)),
            ]
        )
    return head, body


def table(found: Results) -> str:
    head, body = _grid(found)
    rows = [head, *body]
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    lines = []
    for r in rows:
        cells = [
            c.ljust(w) if i == 0 else c.rjust(w)
            for i, (c, w) in enumerate(zip(r, widths, strict=True))
        ]
        lines.append("  ".join(cells).rstrip())
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def markdown(found: Results) -> str:
    def rows(head, body):
        yield "| " + " | ".join(head) + " |"
        yield "|" + "|".join([" --- ", *[" ---: "] * (len(head) - 1)]) + "|"
        yield from ("| " + " | ".join(r) + " |" for r in body)

    out = list(rows(*_grid(found)))
    if found.languages:
        out += ["", "The same eight questions in each language:", ""]
        head = ["Model", *[LANGUAGES[c] for c in found.languages]]
        body = []
        for m in found.models:
            scores = m.language_scores()
            body.append([m.name, *[_pct(scores.get(c)) for c in found.languages]])
        out += rows(head, body)
    return "\n".join(out) + "\n"


def as_dict(found: Results) -> dict:
    return {
        "llmbench": __version__,
        "written": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": {
            "temperature": ollama.TEMPERATURE,
            "seed": ollama.SEED,
            "context": ollama.CONTEXT,
        },
        **found.facts,
        "suites": found.suites,
        "languages": {c: LANGUAGES[c] for c in found.languages},
        "models": [
            {
                "name": m.name,
                "info": m.info,
                "overall": m.overall,
                "interval": m.interval,
                "suites": m.suite_scores(),
                "languages": m.language_scores(),
                "tokens_per_s": m.tokens_per_s,
                "ttft_ms": m.ttft_ms,
                "ungraded": len(m.ungraded),
                "answers": [
                    {
                        "task": r.task.id,
                        "status": r.grade.status,
                        "score": r.grade.score,
                        "reason": r.grade.reason,
                        "missed": r.grade.detail.get("missed", []),
                        "text": r.answer["text"] if r.answer else None,
                        "finished": r.answer["finished"] if r.answer else None,
                        "tokens_per_s": r.answer["tokens_per_s"] if r.answer else None,
                        "ttft_ms": r.answer["ttft_ms"] if r.answer else None,
                        "output_tokens": r.answer["output_tokens"] if r.answer else None,
                    }
                    for r in m.rows
                ],
            }
            for m in found.models
        ],
        "tasks": [
            {
                "id": r.task.id,
                "suite": r.task.suite,
                "lang": r.task.lang,
                "kind": r.task.kind,
                "prompt": r.task.prompt,
            }
            for r in (found.models[0].rows if found.models else [])
        ],
        "comparisons": [{**c.__dict__, "clear": c.clear} for c in found.comparisons],
    }


def html(found: Results) -> str:
    # Escaping these three keeps a model's answer from closing the script tag it sits in.
    data = json.dumps(as_dict(found), ensure_ascii=False)
    for char, code in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        data = data.replace(char, code)
    return _TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)


def write(found: Results, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    data = as_dict(found)
    (out / "results.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (out / "results.md").write_text(markdown(found), encoding="utf-8")
    with open(out / "results.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        fields = ["task", "status", "score", "reason", "tokens_per_s", "ttft_ms", "output_tokens"]
        writer.writerow(["model", *fields, "answer"])
        for m in data["models"]:
            for a in m["answers"]:
                cells = [a[k] for k in fields] + [a["text"]]
                writer.writerow([m["name"], *[_safe(c) for c in cells]])
    page = out / "report.html"
    page.write_text(html(found), encoding="utf-8")
    return page


def _safe(cell):
    """Stop a spreadsheet from running an answer that starts like a formula."""
    return f"'{cell}" if isinstance(cell, str) and cell[:1] in "=+-@\t\r" and cell else cell
