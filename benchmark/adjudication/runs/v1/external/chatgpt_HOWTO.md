# Candidate prompts for chatgpt

Paste each `prompt` into a NEW conversation (no memory, no other cases, no browsing), copy the full reply unchanged, and save one JSON line per case:

`{"case_id": "...", "raw_output": "<the whole reply>", "model": "<product name>", "model_version": "<as shown>", "started_utc": "<time>"}`

Then run `python benchmark/adjudication_run.py import --candidate chatgpt --answers <file>`. Cases without a line are recorded as BLOCKED_EXTERNAL_ACCESS.
