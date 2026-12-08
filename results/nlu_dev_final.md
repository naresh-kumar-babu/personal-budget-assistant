### NLU evaluation - dev set (final)

| Metric | Value |
|---|---|
| Utterances | 61 |
| Intent accuracy | 100.0% |
| Intent macro-F1 | 1.000 |
| Amount accuracy | 100.0% |
| Category accuracy | 98.4% |
| Full-frame accuracy | 98.4% |

| Intent | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| add_expense | 1.00 | 1.00 | 1.00 | 16 |
| add_income | 1.00 | 1.00 | 1.00 | 7 |
| check_missing | 1.00 | 1.00 | 1.00 | 3 |
| get_advice | 1.00 | 1.00 | 1.00 | 4 |
| greeting | 1.00 | 1.00 | 1.00 | 4 |
| load_profile | 1.00 | 1.00 | 1.00 | 3 |
| provide_amount | 1.00 | 1.00 | 1.00 | 4 |
| query_summary | 1.00 | 1.00 | 1.00 | 5 |
| revise_amount | 1.00 | 1.00 | 1.00 | 8 |
| skip_category | 1.00 | 1.00 | 1.00 | 4 |
| unknown | 1.00 | 1.00 | 1.00 | 3 |

Errors (gold -> predicted):

- "how can I save more money?": category None -> Savings
