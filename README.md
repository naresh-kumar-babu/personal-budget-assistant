# Personal Budget Assistant

A task-oriented conversational AI assistant that helps a user build a monthly budget through
conversation. It collects synthetic income and expenses, asks about missing essential categories,
applies corrections when amounts change, and ends with a summary and 50/30/20 recommendations
the user can act on.

*Conversational AI (S1-26_AIMLCZG521) - Assignment 1, Phase I - project #14 (Finance).*

| | |
|---|---|
| Runtime dependencies | **None** (Python 3.10+ standard library) |
| Interface | Command-line chat: `python -m src.cli` |
| Tests | 80 automated tests (`python -m pytest`) |
| Phase I results | 13/13 scenario tests pass (5 use cases + 8 negative/edge); held-out NLU intent accuracy 86.9% |
| Phase I tag | `assignment-1` |

## Quick start

```bash
# 1. Python 3.10 or newer
python --version

# 2. (optional) virtual environment
python -m venv .venv
# Windows PowerShell:  .venv\Scripts\Activate.ps1
# Linux / macOS:       source .venv/bin/activate

# 3. Install the test runner (the assistant itself needs nothing)
pip install -r requirements.txt

# 4. Chat
python -m src.cli
```

No `.env` file or API key is needed. `.env.example` documents this and lists placeholders for
optional Phase II settings.

### CLI options and commands

```bash
python -m src.cli                    # new conversation
python -m src.cli --session alice    # auto-save to sessions/alice.json; rerun to resume
python -m src.cli --debug            # print intent, action and dialogue state every turn
```

Inside the chat: `export` writes the budget to `exports/<session>.csv`, `reset` starts over,
`quit` exits.

### Example

```text
You: My salary is 60000
Bot: Got it - Salary: Rs 60,000.00 per month (income). You haven't told me about Housing yet - how much do you spend on Housing per month? (say 'skip' if it doesn't apply)
You: 15000
Bot: Got it - Housing: Rs 15,000.00 per month (expense). You haven't told me about Food yet - ...
You: Actually make it 18000
Bot: Updated Housing from Rs 15,000.00 to Rs 18,000.00. Your net balance is now Rs 42,000.00. You haven't told me about Food yet - ...
You: any advice?
Bot: Budget check (50/30/20 guideline): ...
```

Things you can say: income ("My salary is 65k", "I make 1.2 lakh"), expenses ("I spend 4500 on
groceries", "petrol is 2500"), corrections ("Actually make it 5000", "No, my rent is 17000",
"Change my salary to 70000"), questions ("What am I missing?", "Show my summary", "Any advice?"),
and synthetic profiles ("Load profile USR-001" / USR-002 / USR-003).

## Running tests and evaluation

```bash
python -m pytest -v                                # 80 unit + scenario tests
python -m scripts.evaluate_nlu --split test        # NLU metrics on the held-out test set
python -m scripts.evaluate_nlu --split dev         # NLU metrics on the development set
python -m scripts.evaluate_dialogue --repeats 5    # 13 end-to-end scenarios + latency
```

`evaluate_dialogue` also regenerates `docs/transcripts.md` and `docs/test_results.md`. Figures and
the technical report need the dev extras:

```bash
pip install -r requirements-dev.txt
python -m scripts.make_figures                     # docs/figures/*.png
python -m scripts.build_report                     # docs/report/Technical_Report_Phase1.pdf + .html (git-ignored)
```

## Repository structure

```text
personal-budget-assistant/
├── src/
│   ├── data_loader.py        # load, clean and validate synthetic transactions        (M1)
│   ├── persistence.py        # atomic JSON sessions, schema check, CSV export          (M1)
│   ├── nlu.py                # preprocessing, intent rules, amount/category extraction (M2)
│   ├── state.py              # DialogueState, PendingAction, Turn                      (M3)
│   ├── dialogue_manager.py   # turn handling, slot filling, corrections, errors        (M3)
│   ├── advisor.py            # 50/30/20 analysis and recommendations                   (M4)
│   ├── formatting.py         # Indian rupee formatting                                 (M4)
│   └── cli.py                # command-line interface                                  (M4)
├── data/
│   ├── synthetic_transactions.csv   # 22 synthetic transactions, 3 profiles
│   ├── budget_categories.json       # categories + 50 aliases
│   └── eval/                        # NLU dev/test sets, dialogue scenarios
├── scripts/                  # evaluate_nlu, evaluate_dialogue, make_figures, build_report
├── tests/                    # pytest suites (one per module)
├── results/                  # generated metrics (JSON/Markdown)
├── docs/
│   ├── use_cases.md          # D1 problem definition, objectives, requirements, 5 use cases
│   ├── architecture.md       # D2 diagrams, pipeline, state design, interfaces, tech decisions
│   ├── evaluation.md         # D4 metrics, procedure, results, defects, limitations, Phase II
│   ├── transcripts.md        # generated conversation transcripts (all 13 scenarios)
│   ├── test_results.md       # generated test table: expected vs actual, PASS/FAIL
│   ├── contribution_matrix.md# D5 module ownership and contribution matrix
│   └── figures/              # architecture, pipeline, state machine, NLU results
├── requirements.txt          # pytest (pinned)
├── requirements-dev.txt      # + matplotlib, Pygments, PyMuPDF (figures/report only)
├── pyproject.toml
└── .env.example
```

## How it works (summary)

Each message goes through **input guards -> NLU -> pending-question resolver -> intent policy ->
validation and state update -> reply + follow-up question**. The dialogue state keeps the budget,
the last category discussed (for "make it 5000"), the single question the bot is waiting on, a
revision log and the turn history. Details, diagrams and the technology decision table are in
[docs/architecture.md](docs/architecture.md).

## Data and privacy

All records in `data/` are **synthetic**, created for development and testing. No real
credentials, bank data or personally identifiable information are used. Sessions and exports are
written only to local, git-ignored folders (`sessions/`, `exports/`). Advice is general guidance
based on rules of thumb, not personal financial advice.

## Reproducibility

* Python 3.12.10 (developed and tested), requires >= 3.10; pytest 9.2.0; matplotlib 3.10.9,
  Pygments 2.21.0 and PyMuPDF 1.26.7 for figures/report only. The report PDF is printed by a
  headless Microsoft Edge or Google Chrome (set `PBA_BROWSER` if it is not found).
* The NLU and dialogue manager are deterministic (no models, no randomness, no network), so
  evaluation numbers reproduce exactly. Latency varies by machine; the scripts record the
  environment in `results/dialogue_eval.json`.
