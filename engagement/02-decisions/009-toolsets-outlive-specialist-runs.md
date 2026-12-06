# 009 Toolbox toolsets outlive each specialist run

Date: 2026-12-05.

Context: the first golden set run scored 4 of 60. Most stock, vendor and demand questions came back
as "I do not have access to any tools". Session one guessed that the tools with secure parameters
(planner id, planning date) failed inside Agent Runtime. That guess was wrong.

What the logs said: the Agent Runtime log, searched for the Agent Development Kit's own error, showed
"Agent stock_orders will run without the tools from toolset ToolboxToolset, which failed to load:
Session is closed", for every specialist, from the second specialist call on.

Cause: AgentTool runs each specialist in its own runner and closes that runner when the specialist
returns. Closing a runner closes every toolset of the agent. ToolboxToolset.close closes its HTTP
session but keeps the client object, and the agents are built once per process. So the first
specialist call worked and the next ones found a closed session. The Agent Development Kit then runs
the agent without that toolset and logs an error, so the model answered as if it had no tools.

Decision: a small subclass of ToolboxToolset whose close does nothing. The HTTP session lives as
long as the process. Identity tokens are still fetched per request, so a long lived session does not
mean a long lived token. A test checks that closing the toolset leaves the client open.

Result: the rerun with this fix and no prompt change answered 30 of 30 numeric questions and 45 of
60 overall (workflow run 47582456076, raw file evidence/runs/golden-eval-20261205T2327.json). The
drafting cases still failed; decision 010 covers them.

What I would do differently: read the framework's own error log first. The tool level guess cost a
session; the log search took two minutes.
