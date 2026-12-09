# D5 - Member-Owned Modules and Contribution Matrix

The system is split into **four modules of comparable size**. Each one is a real technical
component with its own files, functions, tests and a technical challenge to present. Each member
must commit their module **from their own GitHub account** and must be able to explain and run it
in the video and in a viva.

## Module ownership

| Module | Owner | Files | Key functions / classes | Tests owned | Technical challenge and resolution (talking point) |
|---|---|---|---|---|---|
| **M1 - Data layer and persistence** | Member 1: NARESH KUMAR B | `src/data_loader.py`, `src/persistence.py`, `data/synthetic_transactions.csv`, `data/budget_categories.json` | `load_transactions`, `parse_amount`, `normalize_date`, `normalize_category`, `save_session`, `load_session`, `export_budget_csv`, `session_path` | `tests/test_data_loader.py`, `tests/test_persistence.py` | *Messy synthetic data* (`03/11/2026`, `₹16,500.00`, `rent`) normalised to ISO dates, floats and canonical categories. *Crash-safe sessions*: atomic write (temp file + `os.replace`), schema version, corrupt-file detection, path-traversal-safe session names |
| **M2 - NLU and NLU evaluation** | Member 2: CHETHAN S | `src/nlu.py`, `data/eval/nlu_dev.jsonl`, `data/eval/nlu_test.jsonl`, `scripts/evaluate_nlu.py` | `parse_utterance`, `extract_amount`, `extract_category`, `extract_user_id`, `evaluate` | `tests/test_nlu.py` | *Rule-order conflicts*: e.g. "how much money is **left**" was read as `check_missing`; "1.2 lakh" parsed as 1.2. Fixed by rule ordering, phrase keywords and multipliers, guided only by the dev set. The held-out test set went from 73.8% to 86.9% intent accuracy |
| **M3 - Dialogue state and dialogue manager** | Member 3: CHARU SHUKLA | `src/state.py`, `src/dialogue_manager.py` | `DialogueState`, `PendingAction`, `DialogueManager.handle`, `_resolve_pending`, `_revise`, `_apply_add`, `_with_follow_up` | `tests/test_dialogue_manager.py` | *Context vs open question*: "Actually make it 18000" while the bot asks about Food must correct the **previous** category (Housing), and "I spent 500 on gym" must not fill the Housing question. Resolved with the pending-question resolver rules (correction, unrecognised target, topic change) |
| **M4 - Advisor, interface and end-to-end evaluation** | Member 4: SUMUKH S | `src/advisor.py`, `src/formatting.py`, `src/cli.py`, `data/eval/dialogue_scenarios.json`, `scripts/evaluate_dialogue.py`, `scripts/make_figures.py` | `analyze_budget`, `format_advice`, `format_inr`, `cli.main`, `run_scenario`, `evaluate` | `tests/test_advisor.py`, `tests/test_formatting.py`, `tests/test_cli.py` | *Actionable, correct advice*: turning 50/30/20 into exact rupee recommendations (cuts from the largest discretionary categories first; deficit handling). *Reproducible evaluation*: 13 scripted conversations, repeated latency timing, determinism check |

Shared documents (each member also commits the doc for their area):

| Document | Committed by |
|---|---|
| `README.md`, `.gitignore`, `requirements*.txt`, `pyproject.toml`, `.env.example` | M1 |
| `docs/evaluation.md`, `results/nlu_*` | M2 |
| `docs/use_cases.md`, `docs/architecture.md` | M3 |
| `docs/figures/*`, `docs/transcripts.md`, `docs/test_results.md`, `results/dialogue_eval.json`, `scripts/build_report.py`, `docs/contribution_matrix.md` | M4 |

> Already in history: commit `daba275` (naresh-kumar-babu) added the original data loader and
> data; commits `bb62b07` (naresh-kumar-babu), `4f85d73` and `423dc8b` (Chethan) built the first
> NLU version. Cite these in the matrix rows of whoever made them.

## Contribution matrix (fill in for the report)

| Member | Registration No. | Technical contribution | Video timestamp | Demonstrated component | Repository evidence |
|---|---|---|---|---|---|
| Member 1 (NARESH KUMAR B) | 2025AA05095 | M1 - Data layer and persistence | [mm:ss-mm:ss] | Loading USR-002 with messy rows; `--session` resume; `export` CSV; `pytest tests/test_data_loader.py tests/test_persistence.py` | https://github.com/naresh-kumar-babu/personal-budget-assistant/commits/master/?author=naresh-kumar-babu |
| Member 2 (CHETHAN S) | 2025AA05407 | M2 - NLU and NLU evaluation | [mm:ss-mm:ss] | `parse_utterance` on sample inputs; `python -m scripts.evaluate_nlu --split test` | https://github.com/naresh-kumar-babu/personal-budget-assistant/commits/master/?author=Chethan-1471 |
| Member 3 (CHARU SHUKLA) | 2024AC05823 | M3 - Dialogue state and manager | [mm:ss-mm:ss] | UC3 corrections and UC5 clarification live in `python -m src.cli --debug`; `pytest tests/test_dialogue_manager.py` | https://github.com/naresh-kumar-babu/personal-budget-assistant/commits/master/?author=2024ac05823-dev |
| Member 4 (SUMUKH S) | 2025AA05405 | M4 - Advisor, interface, end-to-end evaluation | [mm:ss-mm:ss] | UC4 advice live; `python -m scripts.evaluate_dialogue` | https://github.com/naresh-kumar-babu/personal-budget-assistant/commits/master/?author=sumukhsumu |
