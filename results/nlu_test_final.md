### NLU evaluation - test set (final)

| Metric | Value |
|---|---|
| Utterances | 61 |
| Intent accuracy | 86.9% |
| Intent macro-F1 | 0.869 |
| Amount accuracy | 100.0% |
| Category accuracy | 90.2% |
| Full-frame accuracy | 83.6% |

| Intent | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| add_expense | 0.93 | 0.82 | 0.88 | 17 |
| add_income | 1.00 | 0.71 | 0.83 | 7 |
| check_missing | 1.00 | 1.00 | 1.00 | 3 |
| get_advice | 1.00 | 0.75 | 0.86 | 4 |
| greeting | 1.00 | 0.67 | 0.80 | 3 |
| load_profile | 1.00 | 1.00 | 1.00 | 3 |
| provide_amount | 0.50 | 1.00 | 0.67 | 4 |
| query_summary | 1.00 | 1.00 | 1.00 | 5 |
| revise_amount | 1.00 | 1.00 | 1.00 | 8 |
| skip_category | 1.00 | 0.75 | 0.86 | 4 |
| unknown | 0.50 | 1.00 | 0.67 | 3 |

Errors (gold -> predicted):

- "good morning": intent greeting -> unknown
- "I get about 2000 in dividends": intent add_income -> provide_amount; category Investments -> None
- "take home pay is 1 lakh": intent add_income -> add_expense
- "cab rides cost around 1800": category Transport -> None
- "wifi is 799 per month": intent add_expense -> provide_amount; category Utilities -> None
- "tuition is 4000": intent add_expense -> provide_amount; category Education -> None
- "netflix and spotify are 650": intent add_expense -> provide_amount; category Entertainment -> None
- "I don't spend anything on that": intent skip_category -> unknown
- "how do I improve my budget": intent get_advice -> unknown
- "advise me on savings": category None -> Savings
