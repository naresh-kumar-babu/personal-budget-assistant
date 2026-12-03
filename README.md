# Personal Budget Assistant

A task-oriented conversational AI application that helps users collect synthetic income and expenses, identify missing budget categories, and revise their budget dynamically when amounts change.

## Repository Structure

```text
personal-budget-assistant/
├── data/
│   ├── budget_categories.json       # Standard income/expense categories & aliases
│   └── synthetic_transactions.csv   # Synthetic personal finance records
├── src/
│   ├── __init__.py
│   └── data_loader.py               # Synthetic data loading, cleaning & validation
├── tests/
│   └── test_data_loader.py          # Unit tests for data loading and budget summaries
├── .env.example                     # Environment variable template
├── .gitignore
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Setup

1. Create and activate a Python 3.10+ virtual environment:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux/macOS:
   source .venv/bin/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Configure environment variables (optional for Phase I core):
   ```bash
   cp .env.example .env
   ```

## Running Tests

```bash
python -m pytest -v
```

## Synthetic Data

All records in `data/synthetic_transactions.csv` are synthetic transaction entries created for development and testing. No real credentials or personally identifiable information (PII) are included.
