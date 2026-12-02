# Step 0: checks before writing code

Paste this into Claude Code first. It writes no application code.

```text
Before we build anything, answer five questions by reading the current
docs. Read the sources, do not answer from memory. Write the answers to
docs/decisions.md, each with the link you read.

Sources:
- https://github.com/lightninglabs/aperture (README, sample-conf.yaml, docs/metering.md)
- https://github.com/lightninglabs/L402sdk (README, Python package docs, docs/tutorials/)
- https://github.com/lightninglabs/lightning-agent-tools (README, lnget and aperture skills)
- https://docs.lightning.engineering/the-lightning-network/l402

Questions:
1. Network name. Aperture's sample config shows network: "simnet".
   What is the correct value for regtest?
2. Python SDK surface. How do I create an l402 client in Python with an
   LND backend and a budget, and how do I use l402-langchain tools?
   If the Python docs are too thin to build on, say so plainly, and
   recommend writing the buyer in TypeScript with @lightninglabs/l402-ai.
3. Token reuse. A paid token stays valid until its timeout and clients
   cache it. What is the simplest way to charge per answer: a short
   timeout sold as a time pass, or Aperture metering? Recommend one.
4. Challenge header. What exactly does the 402 response contain? We
   will capture a real one in phase 1; note what to expect.
5. Document set. Can the Lightning docs be used as the demo knowledge
   base (licence, attribution)? If unclear, say so and I will use my
   own documents.

Finish with a short summary: what is confirmed, what is still unclear,
and anything that changes the plan in docs/architecture.md.
```

**Move on when:** docs/decisions.md has an answer and a link for each question.
