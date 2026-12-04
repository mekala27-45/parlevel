# 001 Two Toolbox services, one identity per data path

Date: 2026-12-04. Role play written by the engineer; the client is fictional.

Context: the plan asked for one tools file. A Toolbox service runs as one identity, and the
Spanner source has no setting to act as another identity. With one service, the identity that
reads stock would also hold write access for drafts.

Options: one service with Spanner write access for every tool; Spanner fine grained access
control with database roles; two services.

Decision: two Cloud Run services. toolbox-read runs as parlevel-toolbox-read with Spanner
database reader, and reaches BigQuery by impersonating parlevel-bq-reader. toolbox-write runs as
parlevel-toolbox-write and its tools file holds exactly one tool, create_draft_order. Both run
with zero minimum instances, so the second service costs nothing while idle.

Risk: two files to keep in step. tests/test_tools_file.py and scripts/check_security.py check
that no write tool appears in the read file and that every parameter is bounded.
