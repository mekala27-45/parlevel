# 004 Deploy with the ADK command line, package staged into the agent folder

Date: 2026-12-04.

Context: the Agent Platform SDK for Python is the PyPI package google-cloud-agentplatform (the
import is agentplatform). The plan named the package agentplatform, which does not exist on PyPI.

Decision: scripts/deploy_runtime.py stages a folder with agent.py, the parlevel package, pinned
requirements and a .env of non secret settings, then runs adk deploy agent_engine with the
runtime's own service account, Cloud Trace on and zero minimum instances.

Risk: the staged image pins google-adk 2.16.0. A version change is a deliberate edit.
