# Practice

Exercises for me to do by hand, with no assistant. Each has a checker. Answers live in answers/
and I open them only after my own attempt passes or I am stuck for an hour.

| # | Exercise | Checker |
|---|---|---|
| 1 | Write the query: latest order per item per store, plus a seven day rolling average, on the partitioned table, under a byte limit | `uv run python practice/check.py 1` dry runs exercises/ex1.sql and checks the partition filter and the byte estimate |
| 2 | Add one Toolbox tool with a bounded parameter and its test | `uv run pytest tests/test_tools_file.py` |
| 3 | Add one feature to the model and prove it cannot see the target | `uv run pytest tests/test_model.py` |
| 4 | Change the lateness rule in the stream and fix the test that breaks | `uv run pytest -m stream` |
| 5 | Build a small preprocessing object for a table with skewed numbers, large categories and missing values | `uv run python practice/check.py 5` |
| 6 | Bring the system up and down from the runbook, alone | the sentinel issue stays closed the next morning |
| 7 | Build one small agent by hand in the visual agent designer of the console, then write five lines on what the console gives you and what code gives you | exercises/ex7.md has five lines |
