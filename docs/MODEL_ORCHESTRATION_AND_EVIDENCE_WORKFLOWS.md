# Model orchestration and evidence workflows

## Configuration
Set these variables in `.env` (the file is git-ignored):

- `RESEARCH_LLM_ENDPOINT`: HTTPS OpenAI-compatible base URL, such as `https://provider.example/v1`, or the full `/chat/completions` URL.
- `RESEARCH_LLM_API_KEY`: provider API key.
- `RESEARCH_LLM_MODEL`: model identifier supported by that endpoint.

No credentials are bundled. Model calls are disabled until all three values are present.

## Implemented workflows

### Scientific paper extraction
The Evidence Lab extracts PDF text with page-level provenance, then asks the configured model for claims, study design, population, intervention, comparator, outcomes, timeframe, measurement and limitations. Every retained claim must include a quote that matches text in the supplied evidence chunk. This validates quote provenance only; it does not prove that the model interpreted the paper correctly. Human review remains required.

### Claim assessment
A researcher supplies a precise claim and evidence passages as JSON. The configured verifier classifies each passage as supporting, contradicting, neutral or insufficient, and every relation must cite the exact supplied evidence ID. Similarity alone never creates a factual verdict. The verifier is not calibrated until evaluated against expert-labelled cases.

### Study disagreement investigation
Two PDFs are extracted separately. The workflow extracts study descriptors and claims, then asks the model for potential methodological/contextual explanations. Every retained hypothesis must cite at least one valid evidence ID from each study. Unsupported references are rejected. These are hypotheses, not causal findings.

### Project-aware chat
A chat linked to a project sends recent chat history and bounded project context (saved papers, searches, IASR and PRI outputs) to the configured model. The system prompt instructs the model not to fabricate citations and to identify missing evidence. Model output still requires researcher review.

### Semantic roadmap placement
The configured model can propose assignments of saved sources to existing roadmap sections. The app validates source IDs and section numbers and labels assignments as suggestions. The researcher remains responsible for final editorial placement.

## Data handling
The model endpoint receives the user question and the relevant selected project or PDF text. Use only a provider approved for the data being processed. Never put API credentials in project exports or public archives. Local project/chat persistence remains on the machine running the app.

## Known limits
- No provider-specific model endpoint has been tested with live credentials in this build.
- No blinded expert evaluation or calibration has been completed.
- Table and figure extraction remains incomplete; PDF text extraction does not preserve all layout semantics.
- The app does not generate a publishable manuscript, audio book, video or presentation from the roadmap.
- Model outputs are advisory and do not replace systematic-review adjudication or domain-expert assessment.
