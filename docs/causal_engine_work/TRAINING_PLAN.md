# Plan: batches, approaches and training

## Best starting approach
Fix what rules can fix, measure, and only then train. A model cannot repair a rule that discards its correct answer
(gaps 1-3 in ENGINE_MAP.md). Keep the model inside the floor and guardrails.

## Approaches to pair and compare
| Arm | What it is |
|---|---|
| A0 | Rules only |
| A1 | Claude inside the floor (today's NeuroSync) |
| A2 | qwen2.5 7B in Ollama inside the floor (today's chatbot) |
| A3 | Mistral instruct, untrained, inside the floor |
| A4 | Mistral fine-tuned, inside the floor |
| A5 | Rules + A4, ask Claude only when they disagree or abstain |
| A6 | A4 answering three times, abstain unless it agrees |
Score each on: correct status, direction, critical errors, abstention rate, seconds and cost per question.

## Batches
| Batch | Work | Done when |
|---|---|---|
| 0 | Build energy dev set (about 400) and frozen holdout (500+); score A0-A3; measure prompt sizes | Baseline table exists |
| 1 | Allocation wording, quasi-experimental designs, percent vs points | Gate says keep |
| 2 | Energy safeguard profile (**needs your approval**): e.g. parallel trends, assigned-group analysis, metered outcome | Gate says keep, medical cases unchanged |
| 3 | Chat: prompt batching or context size, trigger words; energy search sources | No truncation |
| 4 | Pair matchers and arms A0-A3, A6 | Failure list is mostly reading errors |
| 5 | Fine-tune round 1; score A4, A5 | Gate |
| 6 | New families from failures; fresh holdout; more rounds | GUARDRAILS section D |
| 7 | Real open-licence energy papers (**needs your approval**) | Human-checked labels |

Every batch now scores four streams (STREAMS.md); a loss in any stream rejects the change. Retrieval ideas from
COMPETITORS.md are queued after Batch 1 and need their own retrieval tests.

## Fine-tuning
- Start: Mistral 7B Instruct v0.3 (Apache 2.0). Before Batch 5, check whether a newer small Mistral is supported.
- Train on the engine's own tasks with its own system prompts and JSON answers: proposition extraction, query
  expansion, rerank, adjudicate, verify, plus chat and out-of-scope refusal.
- Alpaca (instruction, input, output) for one-shot JSON tasks; ShareGPT (multi-turn) for chat. These are **data
  layouts**. Convert both to the one Mistral chat template.
- Public dumps with those names have licence problems (Stanford Alpaca is non-commercial; ShareGPT dumps are copied
  ChatGPT chats). Write your own rows.
- **Where rows come from:** code templates with labels set by construction, your own writing, openly licensed text.
  **Not Claude's answers**: Anthropic's consumer terms restrict using its services to train models as part of
  building competing products. Read the terms that apply to your account before any Claude text enters training.
- Split by family and template, so the holdout is not a reworded training row.
- Start around 3,000-5,000 rows (a rule of thumb), LoRA, then look at failures before adding more.

## Unsloth to Ollama (Apple Silicon)
Unsloth trains on Apple Silicon through MLX (macOS 14+). After training:
```python
model.save_pretrained_gguf("energy_gguf", tokenizer, quantization_method="q4_k_m")
```
```bash
ollama create formidable-energy -f Modelfile   # Modelfile: FROM ./<exported>.gguf plus the SAME chat template
export SYCO_LOCAL_LLM_MODEL=formidable-energy
```
"Imported cleanly" means: same answers before and after export on 50 fixed cases, valid JSON, no stray template
tokens. Re-score after quantising; q4 can change answers.
