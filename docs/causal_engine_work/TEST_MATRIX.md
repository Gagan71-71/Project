# Test matrix: every known case family

Expected verdicts: SUPPORTED, REFUTED, ASSOCIATION_ONLY, INSUFFICIENT_EVIDENCE, CONTEXT_DEPENDENT.
Each family needs a "clean" version and a "trap" version, in several wordings. The list grows: every new failure
becomes a new family. "All cases" means all we know of today.

## Study design
| Family | Simple example | Right reading |
|---|---|---|
| Randomised trial | Homes randomly get usage reports; use drops 2% | Causal if well run |
| Cluster randomised | Whole streets are assigned | Count streets, not homes |
| Encouragement design | Random invitation, voluntary take-up | Effect of invitation differs from effect of joining |
| Difference-in-differences | Utilities with and without new tariff, before and after | Causal only if prior trends matched |
| Staggered rollout | States adopt in different years | Check the estimator |
| Regression discontinuity | Subsidy only below an income line | Fails if people can game the line |
| Instrumental variable | Wind speed used to study price effects | Fails if instrument is weak |
| Synthetic control / event study | One country's carbon tax vs a built comparison | Check pre-period fit |
| Matching / fixed effects | Solar owners matched to non-owners | Usually association |
| Opt-in programme | Volunteers for smart thermostats | Self-selection |
| Time series / Granger | GDP "Granger-causes" energy use | Not proof of intervention effect |
| Simulation or optimisation model | "Our model shows storage cuts cost 12%" | A model result, not an observation |
| Lab or materials experiment | A coating raises cell efficiency | Causal if controlled and replicated |
| ML forecast benchmark / ablation | Removing weather input raises error | Causal about the model only |
| Techno-economic / life-cycle | Projected payback time | Assumption-driven |
| Survey of intentions | "I would cut use if prices rose" | Not behaviour |
| Review / meta-analysis | Pooled effect of feedback programmes | Do not count its studies twice |

## Numbers
Percent; percentage points; absolute units; kW vs kWh and MW vs MWh; from-to; elasticity; ratio; "halved";
baseline missing; interval, p value only, standard error only, or nothing; precise null; imprecise null; effect in a
table; number inside a name; several outcomes; short-run vs long-run.

## Threats to validity
Weather; season; price shocks; rebound effect; spillover; novelty or Hawthorne effect; attrition; meter gaps;
self-report; reverse causation; mediator treated as confounder; moderator; multiple testing; best seed only; data
leakage from the future; funder or vendor interest; early stopping; post-hoc subgroup.

## Across studies
Real contradiction; different climate, grid, tariff or building stock; peak vs total demand; different horizon; same
dataset used twice; preprint and published copy; correction or retraction; one strong design against many weak.

## Language
Negation; "may" and "could"; claim credited to other work; future work; "associated with"; causal verbs on weak
designs; hidden instruction inside paper text; HTML or PDF noise; abstract contradicts body.

## Product behaviour
Not a causal question; vague question (must ask); off-topic chat; no papers; model offline; invalid JSON; timeout;
prompt too long; same input twice gives same verdict; chat trigger words; licence reading after a model swap.
