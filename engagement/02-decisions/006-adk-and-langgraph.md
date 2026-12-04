# 006 Agent Development Kit here, LangGraph in Readback

Date: 2026-12-04. Kept short and factual; Readback is my earlier project built with LangGraph.

| Concern | Agent Development Kit 2 (this project) | LangGraph (Readback) |
|---|---|---|
| State | session state plus node outputs; a context variable carries the run ledger through nested agent calls | a typed state object passed between nodes |
| Pause for a person | a node yields RequestInput; the run resumes in the same session when a function response with the interrupt id arrives | interrupt, then resume from the checkpoint with a command |
| Checkpoints | the session service stores events; Agent Runtime manages sessions | a checkpointer you choose and run |
| Deployment | adk deploy agent_engine to Agent Runtime, sessions and tracing included | you host the server |
| Agents as tools | AgentTool runs a specialist as a nested call | a subgraph or a tool node |

Decision: the Agent Development Kit, because the role targets Agent Runtime and the kit deploys
there with sessions and tracing, and its pause and resume fits the approval step directly.
