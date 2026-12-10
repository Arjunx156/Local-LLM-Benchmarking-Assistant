import json
import re

import httpx
import pytest
from fake_ollama import FakeOllama

from llmbench import cli, report, results, runner, tasks
from llmbench.graders import graded
from llmbench.judge import Judge
from llmbench.ollama import Ollama, OllamaError
from llmbench.store import Store, answer_key, grader_key

FACTS = tasks.load("factual")


def clever(model, prompt, body):
    """alpha is right about everything in the factual suite, beta about nothing."""
    if model.startswith("beta"):
        return "no idea"
    for t in FACTS:
        if t.prompt == prompt:
            return str(t.grader.get("answer") or t.grader["accept"][0])
    return "no idea"


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "llmbench.db") as s:
        yield s


def collect(fake, store, names=("alpha", "beta"), chosen=FACTS):
    return runner.collect_answers(fake.client(), store, list(names), chosen, say=lambda _: None)


def grade(store, names=("alpha:latest", "beta:latest"), chosen=FACTS, **kwargs):
    return runner.grade_all(store, list(names), chosen, say=lambda _: None, **kwargs)


def test_a_full_run(store):
    fake = FakeOllama(clever)
    progress = collect(fake, store)
    assert progress.new == 20
    assert fake.calls == ["load", "unload"] * 2  # one model in memory at a time
    grade(store)
    found = results.gather(store, ["alpha:latest", "beta:latest"], FACTS)
    assert [(m.name, m.overall) for m in found.models] == [("alpha:latest", 1), ("beta:latest", 0)]
    assert found.comparisons[0].better == "alpha:latest"
    assert found.comparisons[0].clear
    assert found.models[0].info["memory_mb"] == 1024


def test_a_second_run_asks_nothing(store):
    collect(FakeOllama(clever), store)
    again = FakeOllama(clever)
    progress = collect(again, store)
    assert (progress.new, progress.reused) == (0, 20)
    assert again.prompts == []


def test_a_stopped_run_continues_where_it_left_off(store):
    asked = 0

    def stop_after_four(model, prompt, body):
        nonlocal asked
        asked += 1
        if asked == 5:
            raise KeyboardInterrupt
        return clever(model, prompt, body)

    fake = FakeOllama(stop_after_four)
    with pytest.raises(KeyboardInterrupt):
        collect(fake, store, ["alpha"])
    assert fake.calls[-1] == "unload"
    progress = collect(FakeOllama(clever), store, ["alpha"])
    assert (progress.new, progress.reused) == (6, 4)


def test_changed_weights_are_asked_again(store):
    digest = "sha-alpha"
    assert answer_key(digest, FACTS[0]) != answer_key("sha-alpha-v2", FACTS[0])
    assert answer_key(digest, FACTS[0]) != answer_key(digest, FACTS[1])


def test_a_failed_request_is_retried_then_reported_and_not_scored(store):
    tries = []

    def broken(model, prompt, body):
        if prompt == FACTS[0].prompt:
            tries.append(1)
            return RuntimeError("out of memory")
        return clever(model, prompt, body)

    progress = collect(FakeOllama(broken), store, ["alpha"])
    assert len(tries) == 2
    assert progress.failures == [f"alpha:latest {FACTS[0].id}: out of memory"]
    grade(store, ["alpha:latest"])
    model = results.gather(store, ["alpha:latest"], FACTS).models[0]
    assert len(model.ungraded) == 1
    assert model.overall == 1  # the missing answer is counted as missing, not as wrong


def test_a_missing_model_stops_before_any_work(store):
    fake = FakeOllama(clever)
    with pytest.raises(OllamaError, match="ollama pull gamma"):
        collect(fake, store, ["alpha", "gamma"])
    assert fake.prompts == []


def test_written_answers_wait_for_a_judge(store):
    chosen = tasks.load("summaries")[:2]
    collect(FakeOllama(lambda *a: "A summary."), store, ["alpha"], chosen)
    grade(store, ["alpha:latest"], chosen)
    model = results.gather(store, ["alpha:latest"], chosen).models[0]
    assert model.overall is None
    assert [r.grade.reason for r in model.ungraded] == ["needs a judge model"] * 2


def test_changing_the_judge_changes_the_grade_key():
    task = tasks.load("summaries")[0]
    assert grader_key(task, "one") != grader_key(task, "two")
    assert grader_key(FACTS[0], "one") == grader_key(FACTS[0], "two")


def test_grades_are_reused(store):
    collect(FakeOllama(clever), store)
    assert grade(store).new == 20
    second = grade(store)
    assert (second.new, second.reused) == (0, 20)


def test_judge_grades_are_grouped_by_task(store):
    chosen = tasks.load("summaries")[:2]
    collect(FakeOllama(lambda *a: "A summary."), store, chosen=chosen)
    fake = FakeOllama(lambda m, p, b: json.dumps(dict.fromkeys(b["format"]["required"], True)))
    grade(store, chosen=chosen, judge=Judge(fake.client(), "alpha"), judge_digest="j")
    assert len(fake.prompts) == 4
    first_point = [re.search(r"p1: (.*)", p).group(1) for _, p in fake.prompts]
    assert first_point[0] == first_point[1] != first_point[2] == first_point[3]


def test_a_truncated_stream_is_an_error():
    def cut_off(request):
        return httpx.Response(200, text='{"response": "half an ans", "done": false}\n')

    with pytest.raises(OllamaError, match="stopped before"):
        Ollama(transport=httpx.MockTransport(cut_off)).generate("m", "p")


def test_hidden_thinking_is_dropped():
    fake = FakeOllama(lambda *a: "<think>hmm, 7?</think>8")
    assert fake.client().generate("alpha", "p").text == "8"


def test_report_files(store, tmp_path):
    def hostile(model, prompt, body):
        return "=HYPERLINK(1) </script><script>alert(1)</script>"

    collect(FakeOllama(hostile), store)
    grade(store)
    found = results.gather(store, ["alpha:latest", "beta:latest"], FACTS)
    page = report.write(found, tmp_path / "out").read_text(encoding="utf-8")
    assert "</script><script>alert" not in page
    data = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    assert data["models"][0]["answers"][0]["text"].startswith("=HYPERLINK")
    assert "'=HYPERLINK" in (tmp_path / "out" / "results.csv").read_text(encoding="utf-8-sig")
    assert "| Model |" in (tmp_path / "out" / "results.md").read_text(encoding="utf-8")


def use(monkeypatch, fake):
    monkeypatch.setattr(cli, "Ollama", lambda host: fake.client())


def test_command_line_run(monkeypatch, tmp_path, capsys):
    use(monkeypatch, FakeOllama(clever))
    code = cli.main(
        ["run", "--models", "alpha", "beta", "--suites", "factual", "--out", str(tmp_path)]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "alpha:latest" in out and "100%" in out
    assert (tmp_path / "report.html").exists()
    assert cli.main(["report", "--suites", "factual", "--out", str(tmp_path)]) == 0


def test_a_bad_judge_is_turned_away(monkeypatch, tmp_path, capsys):
    use(monkeypatch, FakeOllama(lambda m, p, b: "7 out of 10"))
    args = ["run", "--models", "alpha", "--suites", "summaries", "--judge", "beta"]
    assert cli.main([*args, "--out", str(tmp_path)]) == 0
    assert "stay ungraded" in capsys.readouterr().out
    data = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert {a["score"] for a in data["models"][0]["answers"]} == {None}


def test_friendly_error_when_ollama_is_off(monkeypatch, capsys):
    def refuse(request):
        raise httpx.ConnectError("refused")

    off = httpx.MockTransport(refuse)
    monkeypatch.setattr(cli, "Ollama", lambda host: Ollama(host, transport=off))
    assert cli.main(["doctor"]) == 1
    assert "ollama serve" in capsys.readouterr().err


def test_a_stored_grade_comes_back_whole(store):
    store.save_grade("a", "g", graded(0.5, "half", missed=["x"]))
    assert store.grade("a", "g") == graded(0.5, "half", missed=["x"])
    assert store.grade("a", "other") is None
