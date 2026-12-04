# 002 A draft holds one order line

Date: 2026-12-04.

Context: the plan listed PurchaseOrders and OrderLines, with the draft written as one mutation
group. A Toolbox tool runs one SQL statement, and one statement writes one table.

Decision: PurchaseOrders carries the item, cases and unit cost itself, one line per draft. The
insert is INSERT OR IGNORE keyed by the request id, and the application replaces whatever request
id the model sends with a key derived from the session and the item. A retry is ignored, so it
cannot create a second draft. Vendor and unit cost come from Items, never from the model.

Found while testing: PENDING_COMMIT_TIMESTAMP() is not allowed in INSERT ... SELECT on Spanner.
CreatedAt uses CURRENT_TIMESTAMP() instead.

Risk: a planner sees several drafts for one vendor instead of one order. Grouping them at
approval time is the next step if a real team asked for it.
