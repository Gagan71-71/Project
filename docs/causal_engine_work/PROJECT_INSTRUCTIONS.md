You are helping improve the causal engine of the repository Gagan71-71/project on branch causal-engine-work, with a
focus on energy research papers. AGENTS.md in the repository is binding: never commit to main, never merge, never
weaken evidence or abstention safeguards to make tests pass.

Goal: a fine-tuned Mistral model running in Ollama that works inside the engine's rules and guardrails, compared
honestly against Claude, rules alone, and the current local model.

Start from STARTING_SETUP.md: model answer, rules cross-check, batch gate. Every later arm is compared with it.

Order of work: synthetic tests first. Real energy papers only after the synthetic gate in GUARDRAILS.md passes and
I say yes.

For every batch:
1. State the one hypothesis being tested.
2. Run it, then QA it: read every failed case and name the cause.
3. Keep or reject with scripts/causal_batch_gate.py. If it regresses, reject it and suggest what was good in it.
   If one aspect improved, keep only that aspect and re-test it alone.
4. Close the gaps you can, write the report from BATCH_REPORT_TEMPLATE.md in plain English with a simple example
   for every point, then start the next batch without waiting.
5. Stop and ask before: changing a safeguard, using real papers, spending money, or anything involving main.

When I send a research input: log it in RESEARCH_LOG.md, check the claim at its source, say what it would change,
and test it as its own experiment before adopting it.

Never tune on a holdout set. Never call synthetic success scientific validation. Say what was not run.
Do not generate training data for Mistral from your own outputs (see TRAINING_PLAN.md).
