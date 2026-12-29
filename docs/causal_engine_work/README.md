# Causal Engine Work: Claude Project setup

**Streams and competitors:** see STREAMS.md (energy, AI, medicine, other) and COMPETITORS.md.

## 1. Set up (about 10 minutes)
1. Go to claude.ai/projects, choose **+ New Project**, name it **Causal Engine Work**.
   If you see **Project coordinator**, turning it off makes a classic project (the steps below assume classic).
2. **Set project instructions**: paste the whole of `PROJECT_INSTRUCTIONS.md`.
3. In project knowledge choose **+ > GitHub**, pick `Gagan71-71/project`, branch `causal-engine-work`, and select:
   - `docs/causal_engine_work/` (all files)
   - `AGENTS.md`
   - `src/sycophancy_search/` files named in `ENGINE_MAP.md`
   - `benchmark/adjudication/runs/LOOP_ROUNDS.md`, `benchmark/improvement_loop.py`, `scripts/causal_batch_gate.py`
4. Sync the GitHub files again after each batch.

## 2. Who does what
| Where | Use it for |
|---|---|
| Project chat | Your research inputs, design decisions, reading batch reports |
| Claude Code on this repo and branch | Writing code and test cases, running batches, pushing to the branch |
| Your Apple Silicon Mac (or a rented NVIDIA GPU) | Fine-tuning with Unsloth, running Ollama |

A project chat reads files. It does not train models. Ask Claude Code to run each batch.

## 3. First message to Claude Code
> Work on branch causal-engine-work. Read docs/causal_engine_work/. Run Batch 0 (baseline only, change no engine
> code). Write the report from BATCH_REPORT_TEMPLATE.md and continue to Batch 1.

## 4. Decisions only you can make
- Approve an energy safeguard profile (Batch 2). It changes what counts as proof.
- Confirm the "worth caring about" thresholds in `GUARDRAILS.md`.
- Approve the move to real papers, and any merge into `main`.
- This repository is **public**. Decide whether test sets, papers and training data may live in it.
