# Streams: energy and everything else

Energy is one stream. The rest is split into AI, medicine and other. All four are scored side by side.

```bash
python scripts/causal_stream_cases.py streams.jsonl          # 192 synthetic development cases, 48 per stream
python scripts/causal_start_setup.py --cases streams.jsonl --ollama qwen2.5:7b-instruct --out out
python scripts/causal_batch_gate.py before.jsonl after.jsonl # rejects if ANY stream loses
```

**Keep rule:** a change that helps overall but leaves one stream worse is rejected.

## Rules-only baseline (no AI model, 2026-12-29)
| Stream | Strict: correct | Strict: firm verdicts right | Loose: correct | Loose: firm right | Loose: wrong firm verdicts |
|---|---|---|---|---|---|
| Energy | 20/48 | 0/16 | 24/48 | 4/16 | 2 |
| AI | 20/48 | 0/16 | 26/48 | 6/16 | 3 |
| Medicine | 20/48 | 0/16 | 28/48 | 8/16 | 4 |
| Other | 20/48 | 0/16 | 24/48 | 4/16 | 2 |

"Firm" means SUPPORTED or REFUTED. Every wrong firm verdict was in the hot/cold-style subgroup family.

## Limits
- All streams reuse 12 templates, so this does not show how hard real papers in each field are.
- AI-specific designs (ablations over seeds, benchmark contamination) are not covered yet.
- Template cases are for debugging, never for a final score.

## Claude benchmark (2026-12-29)
Claude Sonnet 5.6, four fresh agents, 48 cases each in mixed order, case names replaced by numbers, told to open
only their own prompt file (not technically enforced). Answers: `benchmark/adjudication/runs/streams_v1/claude.jsonl`.

| Stream | Claude alone | Claude + rule cross-check | Critical errors (both) |
|---|---|---|---|
| Energy | 48/48 | 36/48 | 0 |
| AI | 48/48 | 38/48 | 0 |
| Medicine | 48/48 | 40/48 | 0 |
| Other | 48/48 | 36/48 | 0 |

Gate: the cross-check is **REJECTED** on these cases (0 answers fixed, 42 broken).

This set is now too easy to measure anything above Claude. The labels and templates were also written by Claude,
which favors it. This is not a score for NeuroSync (its pipeline and default `haiku` model were not run).
Do not use these answers as training data.
