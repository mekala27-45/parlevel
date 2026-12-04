# 005 Workflows push evidence branches; they are merged by script

Date: 2026-12-04.

Context: the plan asked each workflow to commit its evidence through a pull request. A new
repository does not let the workflow token open pull requests unless the owner changes a setting.

Decision: every ops run pushes a branch named ops/TASK-RUN_ID with its raw output and its log,
whether the run passed or failed. scripts/merge_evidence.py copies the run files and takes the
newer ledger entry for each key. Failed runs keep their logs, which is where most of the blocker
log came from.

Also: infra/project.env is committed instead of repository variables. It holds ids only, and the
workload identity provider accepts tokens from this repository and nothing else.
