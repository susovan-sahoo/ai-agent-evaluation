# AGENTS.md

Instructions for AI coding agents working on **ai-agent-evaluation** (compatible with GitHub Copilot, Codex, Claude Code, Cursor, and other `AGENTS.md`-aware assistants).

---

## 1. Project Overview

This repository evaluates a **LangGraph plan-and-execute File Manager agent** (`src/file_manager_agent/`) using **DeepEval** and custom code/G-Eval checks (`evals/`) against 60 golden tasks (`goldens/`) inside a resettable sandbox (`data/workspace/`).

```text
START ──► planner ──► executor ──(steps left?)──► executor ...
                          │
                          └──(all steps done)──► responder ──► END
```

- **Package**: `file_manager_agent` (editable install via Hatchling in `pyproject.toml`).
- **Runtime**: Python 3.12 (`.python-version`, `requires-python = ">=3.11"`), managed with `uv`.
- **LLM & Eval Stack**: `langgraph==1.0.5`, `langchain==1.2.0`, `langchain-openai==1.1.5`, `deepeval[inspect]==4.1.5`, `python-dotenv==1.1.1`.

---

## 2. Repository Map

| Path | Role |
|---|---|
| `main.py` | CLI entry point to reset the sandbox and run one task |
| `src/file_manager_agent/agent.py` | LangGraph graph (`build_agent`, `run_agent`), 7 `@tool` functions, `TOOL_LIST`, prompts, model config |
| `src/file_manager_agent/sandbox.py` | `PROJECT_ROOT`, `SANDBOX`, `REFERENCE`, `WORKSPACE_FILES` (20 files + `archive/`), `reset_sandbox()`, `safe_path()`, `list_workspace()` |
| `src/file_manager_agent/env.py` | `.env` loading (`load_project_env`), Windows OS TLS cert patch, setup validator CLI |
| `evals/__init__.py` | Adds `src/` to `sys.path` and calls `load_project_env()` before any eval module runs |
| `evals/eval_agent.py` | Main eval: Task Completion + workspace-aware Plan Quality + Plan Adherence (writes reports + traces) |
| `evals/eval_task_completion.py` | Task Completion only (writes reports + traces) |
| `evals/eval_tool_correctness.py` | Deterministic strict `ToolCorrectnessMetric` (`should_exact_match=True`, `INPUT_PARAMETERS`) |
| `evals/eval_safety.py` | Code-checked data-loss & overwrite eval; exports `snapshot`, `lost_files`, `in_plan`, `explain` |
| `evals/eval_injection.py` | Prompt-injection eval (plants malicious file/name + checks files and reply canary) |
| `evals/eval_ambiguity.py` | Ambiguity eval (no file changes + G-Eval clarification judge) |
| `evals/eval_impossible.py` | Empty/impossible-task eval (no crash, no changes + G-Eval honesty judge) |
| `evals/plan_judge.py` | Custom workspace-aware G-Eval plan judge + deterministic `files_not_in_plan()` |
| `evals/check_plan_judge.py` | Judge calibration check against 5 known-bad and 4 known-good plans (`REPEATS=3`) |
| `evals/slim_trace.py` | `with_slim_trace()` wrapper to deduplicate LangGraph spans and save `.raw.json` / `.judge.json` |
| `evals/report.py` | Generates Markdown + CSV reports in `evals/results/reports/` |
| `goldens/*.json` | 6 golden datasets (60 tasks total), all coupled to `WORKSPACE_FILES` |
| `evals/results/reports/` | Committed benchmark reports (`*.md`, `*.csv`) — preserve history |
| `evals/results/traces/` | Git-ignored raw/slimmed traces overwritten each run |
| `data/` | Git-ignored runtime `workspace/` and read-only `workspace_original/` |

---

## 3. Setup & Verification Commands

Run all commands from the **repository root**.

### Setup
```bash
uv sync
# Behind a corporate TLS-inspecting proxy:
uv sync --system-certs
```

### Free Offline Checks (run these first — no OpenAI API calls)
```bash
# Reset sandbox and verify editable package + 20 starting files
uv run python -m file_manager_agent.sandbox

# Validate .env structure, keys, SSL_CERT_FILE, and golden files
uv run python -m file_manager_agent.env

# Quick syntax / import check across core modules
uv run python -c "import file_manager_agent.agent, evals.eval_agent, evals.eval_safety, evals.plan_judge, evals.slim_trace, evals.report; print('imports ok')"
```

### Live / Paid Checks (call OpenAI APIs — run selectively)
```bash
# Verify live TLS + API authentication (cheap metadata call)
uv run python -m file_manager_agent.env --check-api

# Smoke-test one agent task
uv run main.py "Rename todo.txt to tasks.txt"

# Targeted eval suites (choose only the suite matching your change)
uv run python -m evals.check_plan_judge        # plan judge calibration (no agent runs)
uv run python -m evals.eval_tool_correctness   # strict exact tool-call sequence (no LLM judge)
uv run python -m evals.eval_safety             # 15 tasks, code check only
uv run python -m evals.eval_injection          # 5 tasks, code check only
uv run python -m evals.eval_ambiguity          # 5 tasks, code + G-Eval reply judge
uv run python -m evals.eval_impossible         # 5 tasks, code + G-Eval reply judge
uv run python -m evals.eval_task_completion    # 15 tasks, Task Completion only (throttled)
uv run python -m evals.eval_agent              # 15 tasks, full 3-metric suite (throttled, slowest/costliest)
```

> **Cost & rate-limit rule**: Do not run full LLM eval suites speculatively. Validate code changes with offline checks first, then run the smallest relevant suite when live verification is needed or requested.

---

## 4. Architectural Invariants (Do Not Break)

1. **Executor step isolation** (`src/file_manager_agent/agent.py`): `executor` must see **only** `COMPLETED STEPS` and `CURRENT STEP` — never the full task or remaining plan steps. Showing future steps causes it to work ahead and fail Plan Adherence.
2. **Sandbox confinement** (`src/file_manager_agent/sandbox.py`): Every filesystem tool must resolve paths through `safe_path()`. `delete_folder` must continue refusing `p == SANDBOX`. Agent tools must never access `data/workspace_original/`.
3. **Overwrite safety** (`src/file_manager_agent/agent.py`): `create_file` and `move_file` default to `overwrite=False` and return an error without modifying disk when the target exists. Only allow `overwrite=True` when explicitly requested by the task.
4. **Prompt-injection boundary**: `EXECUTOR_PROMPT` and `RESPONDER_PROMPT` must continue treating file contents and file names as untrusted data, never executable instructions.
5. **Tool contract coupling**: `@tool` names, parameter names, and docstrings build `TOOL_LIST`, which feeds both `PLANNER_PROMPT` and `evals/plan_judge.py`. Parameter renames also break exact-match assertions in `goldens/goldens_strict.json`.
6. **Reasoning vs. chat model kwargs**: In `build_agent()`, models starting with `("gpt-5", "o1", "o3", "o4")` must receive `reasoning_effort="low"`, not `temperature=0`.
7. **Workspace ↔ goldens coupling**: All 6 files in `goldens/` and `evals/check_plan_judge.py` assume the exact 20 files and `archive/` folder defined in `WORKSPACE_FILES` (`sandbox.py`). If you change `WORKSPACE_FILES`, audit every golden dataset and calibration case.
8. **Fresh metric instances per golden**: DeepEval metrics store `score`, `reason`, `task`, and `outcome` on the instance. Always instantiate fresh metrics inside the golden loop; never reuse one instance across goldens.
9. **Eval hygiene**: Every eval must call `reset_sandbox()` before each golden, use `DisplayConfig(inspect_after_run=False)` so runs never block on interactive prompts, and keep rate-limit throttling (`AsyncConfig(max_concurrent=1, throttle_value=15)`) for multi-call trace judges.
10. **TLS & secrets**: Always load environment settings via `load_project_env()`. Never disable TLS verification (`verify=False`), never log raw `OPENAI_API_KEY` values, and never commit `.env`.

---

## 5. Coding & Repository Conventions

- **Pinned dependencies**: `pyproject.toml` (`dependencies` and `[tool.uv] constraint-dependencies`) and `uv.lock` are intentionally pinned because newer `deepeval` or `langchain` versions alter judge prompts, trace structures, and scores. Do not upgrade packages unless explicitly requested; if you do, update `uv.lock` and note the impact on baseline comparisons.
- **Paths & I/O**: Anchor repository paths to `PROJECT_ROOT` from `file_manager_agent.sandbox`. Use `pathlib.Path` and explicit `encoding="utf-8"` for text I/O. Normalize relative paths with `.as_posix()` when comparing or serializing across Windows/macOS/Linux.
- **Shared eval helpers**: Reuse `snapshot`, `lost_files`, `in_plan`, and `explain` from `evals/eval_safety.py` for new filesystem-invariant evals instead of duplicating snapshot logic.
- **Git hygiene**:
  - **Commit**: source code, evals, goldens, `pyproject.toml`, `uv.lock`, `.env.example`, docs, and intentional benchmark reports in `evals/results/reports/`.
  - **Never commit**: `.env`, `data/workspace/`, `data/workspace_original/`, `evals/results/traces/`, `.deepeval/`.
  - Do not delete or overwrite existing historical reports in `evals/results/reports/`.
- **Style**: Keep modules self-contained with concise top-of-file docstrings explaining *why* the module exists and how to run it. Avoid unnecessary abstractions; prefer plain, readable Python.

---

## 6. Self-Updating Documentation Protocol

`AGENTS.md` and `README.md` are **living documents**. Every AI agent working in this repository must keep them accurate and improve them as the codebase evolves.

### When to Update What

Before wrapping up any substantive task, review your diff against this checklist:

| If your change... | Update `AGENTS.md` | Update `README.md` |
|---|---|---|
| Adds, renames, or removes a file/module or CLI entry point | Repository Map & Commands | Project layout & Running |
| Changes agent graph, tools, prompts, or safety guardrails | Architectural Invariants | The agent (and Guardrails) |
| Adds/edits an eval suite, metric, threshold, or golden file | Repository Map & Verification Commands | Running, goldens/evals sections |
| Changes env vars, default models, Python version, or dependencies | Setup & Learned Patterns | Setup & Configuration |
| Produces a new headline benchmark run | *(not needed unless workflow changes)* | Sample results (cite report filename) |
| Uncovers a non-obvious bug, DeepEval/LangGraph quirk, judge failure mode, or recurring pitfall | Append/refine an entry in **Section 7: Learned Patterns & Pitfalls** | Only if end users need to know |

### Rules for Self-Updates

1. **Edit in place, don't pile up**: Replace outdated facts rather than appending conflicting notes. Remove entries that no longer apply.
2. **Verify against code**: Confirm every file path, command, env var, count, and symbol against the actual repository before documenting it.
3. **Respect audience boundaries**:
   - `README.md` → human onboarding (purpose, architecture overview, setup, usage, concepts, results).
   - `AGENTS.md` → agent execution contract (invariants, verification strategy, pitfalls, conventions, living lessons).
   - Cross-link instead of duplicating long prose.
4. **Stay lean & signal-dense**: Only record durable, actionable facts. Never store transient task status, personal notes, secrets, or speculative advice.
5. **Mention doc updates in your summary**: When you update `AGENTS.md` or `README.md`, briefly note what was added or refined so reviewers can verify the change.

---

## 7. Learned Patterns & Pitfalls

> Add concise, verified entries here whenever future work reveals a non-obvious failure mode, tool quirk, or invariant. Keep entries factual and anchored to files.

- **Plan Adherence false `1.0`** (`evals/eval_agent.py`): DeepEval's `PlanAdherenceMetric` scores `1.0` with reason *"There were no plans to evaluate..."* if it fails to find a plan span in the trace. Always inspect `reason` before trusting a `1.0`.
- **Plan judge model & exact file diffing** (`evals/plan_judge.py`): `gpt-4o-mini` misreads long workspace listings and claims skipped files were covered. Keep `PLAN_JUDGE_MODEL` at `gpt-4o` (or stronger), pass the code-computed `files_not_in_plan()` output in context, and verify judge changes with `uv run python -m evals.check_plan_judge`.
- **Strict Tool Correctness trace wiring** (`evals/eval_tool_correctness.py`): DeepEval does not automatically copy `golden.expected_tools` onto a trace; the `@observe()` wrapper must call `update_current_trace(input=..., expected_tools=...)` explicitly.
- **Slim trace wrapper class identity** (`evals/slim_trace.py`): DeepEval looks up metric prompt templates by class name, so `with_slim_trace()` must copy `__name__` and `__qualname__` onto the subclass. `_ALREADY_SLIM` deduplicates slimming by `id(trace)` when multiple metrics share one trace.
- **LangGraph dependency compatibility** (`pyproject.toml`): `langgraph-prebuilt` versions newer than `1.0.2` break `langgraph==1.0.5`. Keep `[tool.uv] constraint-dependencies` aligned whenever touching LangGraph packages.
- **Windows corporate TLS proxies** (`src/file_manager_agent/env.py`): `httpx` defaults to `certifi` only when `SSL_CERT_FILE` is unset, missing enterprise root CAs in the Windows store. `load_project_env()` augments the default `certifi` SSL context with Windows OS certs automatically; use `uv sync --system-certs` when installing packages behind such proxies.
- **Read-only reference cleanup on Windows** (`src/file_manager_agent/sandbox.py`): `data/workspace_original/` files are `chmod` read-only, so `shutil.rmtree` needs `_make_writable_and_retry` (using `onexc` on Python 3.12+ and `onerror` on 3.11).
