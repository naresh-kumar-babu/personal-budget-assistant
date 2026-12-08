# Architecture and Dialogue Design (D2)

## Overview

The system has three layers: an interface (`src/cli.py`), a conversation core (the dialogue manager
with the NLU, dialogue state and advisor) and a data layer (data loader and persistence).

![Figure 1](figures/fig1_architecture.png)

## Turn pipeline

`DialogueManager.handle(text)` processes one message and returns a `BotReply(text, intent, action)`.

![Figure 2](figures/fig2_turn_pipeline.png)

| Stage | What happens | Code |
|---|---|---|
| 1. Input guards | Reject empty or over-500-character input; handle 'reset'. An open question survives a rejected message | `_respond` |
| 2. NLU | Get intent, amount, category, transaction type and profile ID | `parse_utterance` |
| 3. Resolve pending | Try the message as the answer to the open question. If it is not an answer, drop the question | `_resolve_pending`, `_resolve_amount`, `_resolve_category`, `_resolve_confirmation` |
| 4. Intent policy | Choose the operation: add, correct, summary, missing, advice, profile, greeting or skip | `_apply_policy` |
| 5. Validate, update | Accept only 0 < amount <= Rs 1 crore; confirm duplicates; log revisions | `_amount_error`, `_apply_add`, `_revise` |
| 6. Respond | Build the reply and add the next question: income first, then missing essentials | `_with_follow_up` |

## Dialogue state

| Field | Purpose |
|---|---|
| `user_id` | Loaded synthetic profile, if any |
| `income`, `expenses` | The budget: category to monthly amount |
| `skipped` | Essential categories the user said do not apply, so the bot stops asking |
| `last_category` | Last category recorded or changed; gives "make it 5000" its meaning |
| `pending` | The single open question (`PendingAction`): kind, what is already known, and failed attempts |
| `income_prompted` | True if the last reply asked for income, so a bare "60000" is read as salary. Cleared by the next message that reaches the NLU |
| `revisions` | Log of changes with old and new amounts |
| `history` | All turns (user text, reply, intent, action) |

## The open question

![Figure 3](figures/fig3_dialogue_states.png)

The main design problem is deciding whether a message answers the open question. Suppose the bot has
just recorded Housing and is now asking about Food:

* **"5000"** answers the question, so Food becomes 5000.
* **"Actually make it 18000"** is a correction. The resolver returns `None` and the policy changes
  `last_category` (Housing). The bot then asks about Food again.
* **"I spent 500 on gym"** names something the NLU does not know. It must not become Food, so the bot
  asks for its category.
* **"I earn 5000"** is income, and the question was about an expense. The bot asks which income category.
* **"petrol is 2000"** names a different category. Transport is recorded and Food is asked again.
* **"show my summary"** changes the topic and drops the question.

Corrections are treated differently when the *user* opened the question. After "I pay rent" the bot
asks how much, and "actually 15000" is then the answer.

The bot asks an unanswered question up to three times in total and then lets it go, so the user is
never trapped. In a replace / add / keep question, an unclear reply such as "don't replace" is asked
again, not guessed.

**Known ambiguity.** "metro pass is 1200" is accepted as the answer to a Transport question even though
"metro pass" is not in the lexicon. For the same reason "gym is 500" would be accepted as the answer to
a Food question. Only "on ..." and "for ..." mark an unrecognised target.

## Module interfaces

| Module | Main interface | Used by |
|---|---|---|
| `src/data_loader.py` | `load_transactions()`, `load_budget_categories()` | NLU, dialogue manager |
| `src/nlu.py` | `parse_utterance(text, config) -> ParsedUtterance` | Dialogue manager |
| `src/state.py` | `DialogueState` (`set_amount`, `missing_essentials`, `summary`, `to_dict`, `from_dict`), `PendingAction`, `Turn` | Dialogue manager, persistence |
| `src/dialogue_manager.py` | `DialogueManager(state=None)`, `handle(text) -> BotReply`, `greeting() -> str` | CLI, evaluation |
| `src/advisor.py` | `analyze_budget(income, expenses, config)`, `format_advice(analysis)` | Dialogue manager |
| `src/formatting.py` | `format_inr(amount, decimals=2)` | Dialogue manager, advisor |
| `src/persistence.py` | `save_session`, `load_session`, `export_budget_csv`, `session_path` | CLI |
| `src/cli.py` | `main(argv=None)` | User |

## Technology decisions

| Decision | Chosen | Alternatives | Reason and trade-off |
|---|---|---|---|
| NLU | Ordered keyword and regex rules | Trained classifier, LLM | Exact amounts, explainable errors, no training data. Weaker on unseen words |
| Dialogue control | Frame-based state with one pending question | Fixed script, LLM agent | Users can answer out of order and correct earlier values. New behaviour needs new rules |
| Open question | One `PendingAction` | Stack of questions | Easy to explain and test. A dropped essential question is found again from the budget itself |
| Duplicates | Ask replace / add / keep | Always overwrite or always add | Avoids silent errors with money at the cost of one extra turn |
| Replies | Templates | Generated text | Deterministic and testable. Less varied wording |
| Storage | Versioned JSON files | Database | Readable and needs no setup. Single user only |
| Interface | Command line | Web application | Runs anywhere Python runs. A web interface can reuse `handle()` later |

## Error handling

| Situation | Behaviour |
|---|---|
| Empty or over-long message | Explains the problem; budget and open question unchanged |
| Zero, negative or above Rs 1 crore | Rejects the amount and says why; an open question stays open |
| Missing amount or category | Asks for the missing part |
| Message not understood | Shows example messages, or repeats the open question |
| Third unusable answer | Drops the question and shows help |
| Category already has an amount | Asks replace / add / keep |
| "Went up by 2000" with no earlier amount | Asks for the new total; stores nothing |
| Unknown profile | Lists the available profiles; keeps the current budget |
| Damaged session file | `load_session` raises `SessionError`; the CLI starts a new session |
