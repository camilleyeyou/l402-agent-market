# Spending limits for paying agents

Source: original notes written for this demo, 2026-12
Summary: Where an agent's budget should be enforced and how to treat a refusal.

An agent that can pay needs a ceiling it cannot talk itself past. The limit belongs in the payment client, outside the model, so that no prompt or clever plan can raise it.

Useful limits come in layers: a maximum for any single payment, a total for the task, and sometimes a cap per hour or per site. The check must run before money moves, not after.

Hitting a limit should be treated as a normal result. A well-built agent hears "that would exceed the budget", stops buying, and finishes the job with what it already has. Showing that refusal is often the most convincing part of a demo.
