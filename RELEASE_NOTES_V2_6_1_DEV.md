# v2.6.1-dev — Evidence-grounded Advanced Search foundation

## Implemented
- Page-aware PDF extraction via PyMuPDF with pypdf fallback.
- Overlapping paragraph-oriented chunks with stable evidence IDs and source/page/character provenance.
- Local candidate passage retrieval using sentence-transformers embeddings when installed; optional FAISS inner-product indexing; TF-IDF cosine fallback otherwise.
- Advanced Search PDF upload and independent candidate passage retrieval for the standard question and each user interpretation.
- Provider-neutral model analysis adapter contract, prompt construction, strict output validation, and evidence-ID citation checks.
- Explicit separation between retrieval similarity and evidence support/contradiction.

## Validation
- Unit tests: 70 passed.
- Python compile check: passed.
- Synthetic ranking stress test: 10,000 records across 100 corpora; 0 failures.

## Not yet implemented / not claimed
- No live LLM calls; no API key required or used.
- No OCR for scanned PDFs.
- No verified causal or academic support verdict from the offline retrieval layer.
- No calibrated semantic alignment percentages.
- No evidence that the engine outperforms Consensus, Scopus, or Elicit.

## Install

```bash
pip install -e ".[app,evidence]"
streamlit run app.py
```

Sentence-transformer model weights are downloaded on first semantic run. If unavailable, retrieval uses the TF-IDF fallback. FAISS is optional. Uploaded PDFs are processed locally for the current app run and should only be supplied where the user has appropriate rights to process them.
