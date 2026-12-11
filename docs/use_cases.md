# Problem Definition, Requirements and Use Cases (D1)

## Problem

Budgeting tools usually start with a form: every category, every amount, all at once. People forget
whole categories (healthcare, savings), write amounts in their own way ("Rs. 4,500", "45k",
"1.2 lakh") and give up when a number changes. The Personal Budget Assistant replaces the form with
a conversation. It asks only for what is missing, applies corrections using the context of the
conversation, and ends with a complete monthly budget and concrete next steps.

*Domain: personal finance (project #14). Type: task-oriented, text-based, single-user assistant.*

## Target users

| User group | Need |
|---|---|
| First-time earners | Build a first monthly budget without knowing which categories to include |
| Students and young professionals on a fixed income | See quickly what is left each month and how much to save |
| People whose costs change often | Change one amount without starting again |

## Objectives

| # | Objective | Metric | Target | Phase I result |
|---|---|---|---|---|
| 1 | Understand budget statements in free text | Intent accuracy on the held-out NLU test set (61 utterances) | >= 85% | 86.9% |
| 2 | Read amounts exactly | Amount accuracy on the held-out NLU test set | >= 98% | 100% |
| 3 | Finish the task correctly | Scenarios whose final budget state is correct | 100% of 13 | 13/13 |
| 4 | Choose the right action each turn | Turn action accuracy over the scenarios | >= 95% | 100% (61 turns) |
| 5 | Feel instant | Mean time per turn | < 100 ms | about 0.35 ms |
| 6 | Stay reliable as the code changes | Automated tests passing | 100% | 80 passed |

## Functional requirements

| ID | Requirement | Implemented in |
|---|---|---|
| FR1 | Accept income and expenses as free text, including "65k", "1.2 lakh" and rupee symbols | `src/nlu.py`, `DialogueManager._apply_add` |
| FR2 | Ask for income, then for each missing essential category; let the user skip one | `DialogueManager._with_follow_up`, `_skip_category` |
| FR3 | Ask for the amount or the category when a message leaves it out | `DialogueManager._ask_amount`, `_resolve_category` |
| FR4 | Apply corrections that name a category ("change my rent to 18000") or rely on context ("make it 5000") | `DialogueManager._correct`, `_revise` |
| FR5 | Ask before changing an amount when the user enters a category twice (replace / add / keep) | `DialogueManager._resolve_confirmation` |
| FR6 | Reject empty, over-long, zero, negative and implausibly large input without changing the budget | `DialogueManager._respond`, `_amount_error` |
| FR7 | Load a synthetic profile and find its missing categories | `src/data_loader.py`, `DialogueManager._load_profile` |
| FR8 | Show a summary with totals, categories, net balance and what is still missing | `DialogueManager._summary_text` |
| FR9 | Give 50/30/20 recommendations with rupee amounts | `src/advisor.py` |
| FR10 | Save, resume and export a conversation | `src/persistence.py`, `src/cli.py` |

Non-functional requirements: Python standard library only at runtime, deterministic replies, no
network access or API keys, and synthetic data only.

## Five use cases

Each use case is a scripted conversation in `data/eval/dialogue_scenarios.json`. The full output is in
[transcripts.md](transcripts.md).

| ID | Scenario | Example input | Expected behaviour | Output | Success criteria |
|---|---|---|---|---|---|
| UC1 | Guided budget collection from scratch | "My salary is 65000", "18000", "metro pass is 1200", "skip" | Asks for each essential category in order; accepts bare numbers and sentences; allows a skip | Complete budget and a summary with net Rs 26,300.00 | Five expenses stored, Healthcare skipped, all actions correct |
| UC2 | Missing categories in a loaded profile | "Load profile USR-002", "what am I missing?", "none" | Finds Utilities, Healthcare and Savings missing and asks about each | Completed profile and advice to move Rs 3,000 into Savings | Utilities and Savings filled, Healthcare skipped |
| UC3 | Corrections and revisions | "Actually make it 13500", "no wait, groceries are 5500", "replace" | Corrects the right category while another question is open; confirms a duplicate | Old and new amount with the new net balance | Housing 13,500, Food 6,000, Salary 52,000; four revisions logged |
| UC4 | Summary, advice and acting on it | "give me a breakdown", "any tips to save more?", "set savings to 8400" | Gives a recommendation, applies the change, checks again | Budget reported as within the 50/30/20 guideline | Savings 8,400 and the final reply confirms the guideline is met |
| UC5 | Clarification and recovery | "I spent 450 on the gym", "I pay rent", "-15000", "blah blah" | Asks for the category or amount, rejects the negative amount, keeps the question open, recovers | Correct budget despite unclear input | Entertainment 450, Housing 15,000, Salary 40,000 stored |

## Scope

In scope: one monthly budget per conversation, English text, one amount per message, digits (not
number words). Out of scope in Phase I: bank connections, real personal data, payments, investment
advice and multi-user access. See [evaluation.md](evaluation.md) for known limitations.
