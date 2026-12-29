# Starting setup (29 Dec 2026)

**Model answers, rules cross-check, batch gate.** A SUPPORTED or REFUTED answer stands only if the rule
adjudicator reaches the same verdict on the same sources. The check can withhold, never raise.

## Measured on saved Claude answers (`scripts/causal_start_setup.py`)
| Set | Claude alone | Paired | Gate |
|---|---|---|---|
| v1 (60) | 54 correct, 4 critical | 58 correct, 0 critical | PROMISING (p = 0.125) |
| v2 (40) | 39 correct, 0 critical | 39 correct, 0 critical | NO_CHANGE |

Neither set is blind for the rules (they were developed with these cases or their gaps), so treat this as
optimistic. Claude's answers are the stored ones; no model was called.

## Pairings rejected
Requiring the strict safeguards (all three stated in the text) removed critical errors but lost many correct
answers: about 36/60 and 20/40. This was an approximation of the NeuroSync withholding rule, not a NeuroSync run.
**The app is unchanged; its strict rule stays on.** NeuroSync itself has not been scored on these sets.

## Energy: the first thing to fix
On 48 template energy cases (`scripts/causal_energy_cases.py`, rules only), 16 should get a firm verdict. The
rules agree on 4 with strict off and 0 with strict on. So the paired setup would currently withhold at least 12 of
16 correct firm energy verdicts, whatever the model says. Batch 1 targets exactly this.

## Run it
```bash
python scripts/causal_energy_cases.py energy.jsonl
python scripts/causal_start_setup.py --cases energy.jsonl --ollama qwen2.5:7b-instruct --out runs/energy_qwen
python scripts/causal_batch_gate.py runs/energy_qwen/model_alone.jsonl runs/energy_qwen/paired.jsonl
```
For Claude, use the benchmark's export and import steps, then score the saved answers:
```bash
A="--cases energy.jsonl --manifest runs/energy/manifest.json --run runs/energy"
python benchmark/adjudication_run.py $A freeze --name energy-dev-1
python benchmark/adjudication_run.py $A export --candidate claude     # one new conversation per prompt
python benchmark/adjudication_run.py $A import --candidate claude --answers answers.jsonl   # {"case_id","raw_output"}
python scripts/causal_start_setup.py --cases energy.jsonl --answers runs/energy/candidates/claude.jsonl --out runs/energy
```
