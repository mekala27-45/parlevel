# Rules for AI coding tools in this repository

Parlevel is a personal learning project by Ajay Mekala. It runs on his own Google Cloud
project with public data. Any AI tool that edits this repository follows these rules.

## Hard rules

1. Real or not claimed. A capability is listed in the README or on the results page only if
   evidence/ledger.yaml holds an entry for it with status `ran_on_gcp` or `local_only`, and the
   entry points at a raw output file under evidence/runs/. Tests enforce this.
2. No number from the model. Every figure in an agent answer must appear in a tool result from
   the same turn. The verifier in parlevel/agents/verifier.py checks this in plain code.
3. Nothing left running. Every billable resource carries the label `app=parlevel`.
   infra/down.sh removes every tier that bills while idle. The sentinel workflow checks daily.
4. No keys. GitHub Actions signs in through workload identity federation. Never create or commit
   a service account key, an API key or a token. Never ask the owner for a credential.
5. No free form SQL. Agents reach data only through the fixed statements in
   parlevel/tools/tools.yaml. Every parameter is typed and bounded.
6. A person approves every order. The only write tool creates a DRAFT. Approval is application
   code in parlevel/orders.py, never a model tool.
7. Nothing from any employer: no data, no code, no names. The client in engagement/ is fictional.
8. No em dashes anywhere. No marketing words (see scripts/check_text.py). Plain words.
9. Never invent a result, a blocker, a status note or a log entry.

## Working here

- Python 3.12 or newer, uv, ruff, mypy strict, pytest.
- `uv run ruff check . && uv run mypy && uv run pytest` must pass before a commit.
- One logical change per commit, short imperative subject in lower case.
- Keep BUILD_STATE.md current: the step reached, what comes next, what is blocked.
- Product names: use the names in the Google Cloud documentation on the day. The first time a
  renamed product appears in a document, put the former Vertex AI name in brackets.
