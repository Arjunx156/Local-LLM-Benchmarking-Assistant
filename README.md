# llmbench

Compare small language models on your own computer, and see how far to trust the scores.

llmbench asks local models 80 questions through [Ollama](https://ollama.com), marks the answers
and writes a report you can open in a browser. Nothing leaves your machine. If it can't mark an
answer, it says so. It never fills in a score.

![The report: six models ranked, with error bars and scores by suite](docs/report.png)

## What I got wrong the first time

The first version of this project gave Llama 3 **12 out of 30** for coding. I rebuilt the grader
and marked the same saved answers again: **27 out of 30**. The model was never the problem. My
test was.

| What version 1 did | What went wrong | What it does now |
| --- | --- | --- |
| Ran only the longest code block in an answer | Llama 3 often puts the function in one block and the call in the next, so correct code scored 0 | Joins the blocks, then calls the function on several test cases |
| Compared printed text, ignoring punctuation | `[1, 2, 3, [4, 5], 6]` passed as a flat list | Compares real values |
| Gave 0.5 when the judge model failed | One run has ten summaries, all scored exactly 0.5 | Leaves the answer unmarked, and counts it in the report |
| Trusted TinyLlama as the judge | It is right 49% of the time, no better than a coin | Tests a judge on answers with known verdicts, and turns it away below 80% |

Those 30 answers are now [a test](tests/test_version_1.py), so the old mistakes can't come back.

## Results

Six small models, on two CPU cores with no graphics card.

| Model | Score | 95% range | Coding | Factual | Languages | Reasoning | Summaries | Tokens/s | Memory |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen 2.5 3B | **69%** | 57–76% | 90% | 90% | 25% | 50% | 90% | 7 | 2.3 GB |
| Qwen 2.5 1.5B | **63%** | 51–70% | 90% | 90% | 23% | 30% | 80% | 13 | 1.3 GB |
| Gemma 3 1B | **61%** | 50–69% | 50% | 100% | 35% | 30% | 88% | 22 | 1.2 GB |
| Llama 3.2 1B | **52%** | 41–61% | 60% | 80% | 30% | 10% | 78% | 21 | 1.8 GB |
| Qwen 2.5 0.5B | **45%** | 34–54% | 50% | 80% | 15% | 0% | 78% | 31 | 0.6 GB |
| TinyLlama 1.1B | **29%** | 21–40% | 20% | 70% | 3% | 0% | 54% | 31 | 0.7 GB |

Qwen 3B also marked the summaries, including its own, so its 90% there deserves some doubt.

**The top three are too close to call.** Qwen 3B, Qwen 1.5B and Gemma 1B each clearly beat
Qwen 0.5B and TinyLlama, but the gaps between the three could be luck.

**Most of them fall apart outside English.** Each model got the same eight questions in five
languages. Llama 3.2 got six right in English and one in Malayalam. Only Gemma held steady.

| Model | English | Hindi | Malayalam | Telugu | Tamil |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen 2.5 3B | 5 of 8 | 2 of 8 | 1 of 8 | 1 of 8 | 1 of 8 |
| Qwen 2.5 1.5B | 5 of 8 | 2 of 8 | 0 of 8 | 1 of 8 | 1 of 8 |
| Gemma 3 1B | 3 of 8 | 2 of 8 | 3 of 8 | 2 of 8 | 4 of 8 |
| Llama 3.2 1B | 6 of 8 | 2 of 8 | 1 of 8 | 2 of 8 | 1 of 8 |
| Qwen 2.5 0.5B | 3 of 8 | 2 of 8 | 0 of 8 | 0 of 8 | 1 of 8 |
| TinyLlama 1.1B | 0 of 8 | 1 of 8 | 0 of 8 | 0 of 8 | 0 of 8 |

Eight questions is a small test, and no native speaker has checked the translations yet.

**Most small models can't judge.** Asked whether an answer covers a given point, four of the five
I tried said yes too often, or at random.

| Model | Spots a point that is there | Spots a point that is missing | Right overall |
| --- | ---: | ---: | ---: |
| Qwen 2.5 3B | 70 of 70 | 66 of 80 | **91%** |
| Qwen 2.5 1.5B | 67 of 70 | 41 of 80 | 73% |
| Llama 3.2 1B | 49 of 70 | 27 of 80 | 52% |
| Gemma 3 1B | 65 of 70 | 6 of 80 | 50% |
| TinyLlama 1.1B | 68 of 70 | 1 of 80 | 49% |

"Right overall" averages the two columns, so a judge that always says yes scores 50%.

## Try it

You need Python 3.10 or newer and [Ollama](https://ollama.com/download).

```bash
git clone https://github.com/Arjunx156/Local-LLM-Benchmarking-Assistant
cd Local-LLM-Benchmarking-Assistant
pip install -e .

ollama pull llama3.2:1b
ollama pull qwen2.5:3b

llmbench doctor
llmbench run --models llama3.2:1b qwen2.5:3b --judge qwen2.5:3b
```

Then open `results/report.html`. You can stop a run with Ctrl+C at any point. The same command
picks up where it left off, and never asks a model the same question twice.

| Command | What it does |
| --- | --- |
| `llmbench doctor` | Checks that Ollama is running and lists your models |
| `llmbench suites` | Lists the question sets |
| `llmbench run` | Asks, marks and reports |
| `llmbench grade` | Marks saved answers again, without asking the models |
| `llmbench check-judge` | Tests whether a model can be trusted as a judge |
| `llmbench report` | Rebuilds the report |

## How marking works

| Suite | Questions | Marked by |
| --- | ---: | --- |
| Coding | 10 | Running the function on test cases |
| Factual | 10 | Reading the number or name in the answer |
| Reasoning | 10 | Reading the number or choice in the answer |
| Languages | 40 | Reading the number or choice, in any of five scripts |
| Summaries | 10 | A judge model, which checks five points one by one |

- **Score** is the average of the five suites, so each counts the same.
- **The 95% range** shows how much the score could move with different questions. It is wide,
  because 80 questions is not many.
- **Comparisons** use a paired test on the same questions, corrected for comparing many pairs.
- **Speed** is measured one question at a time, after the model has loaded, using Ollama's own
  timings. Memory is the model's own, not the whole machine's.

## Limits

- **It runs code that a model wrote.** That code gets its own process, a time limit and no access
  to your environment variables. On Linux and macOS it also gets memory and file-size limits. This
  stops accidents, but it is not a sandbox. If you don't trust a model, use a container.
- **The judge check is a minimum.** It uses easy cases, so passing doesn't make a judge good.
- **One answer per question.** Randomness is turned off, so it doesn't show how much a model varies.
- **Speeds only compare on one machine.** Don't set them against numbers from elsewhere.

## Add your own questions

Put a JSON file in `src/llmbench/suites/`:

```json
{
  "name": "geography",
  "tasks": [
    {
      "id": "geography-01",
      "prompt": "How many states does India have? Answer with just the number.",
      "grader": { "type": "number", "answer": 28 }
    }
  ]
}
```

The graders are `number`, `choice`, `text`, `code` and `checklist`. Mistakes in the file are
reported before any model runs.

## Work on it

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

The tests use a stand-in for Ollama, so they need no models. The first version, with its web
dashboard, is on the [`v1` branch](https://github.com/Arjunx156/Local-LLM-Benchmarking-Assistant/tree/v1).
