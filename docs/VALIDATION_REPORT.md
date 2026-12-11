# Validation report

## Automated checks

- Unit tests: 12 checks covering stop-word removal, multiword phrase preservation, AI-vs-human/neuroscience separation, DOI deduplication, direct-only query expansion, benchmark metrics, and mocked OpenAlex/Crossref/Semantic Scholar response parsing, and local PDF extraction.
- Synthetic stress test: 100 independently shuffled corpora × 100 records each = 10,000 ranked records. Each corpus contains 40 direct AI-sycophancy papers, 30 adjacent AI-behaviour papers and 30 human-only neuroscience/social-sycophancy papers.
- Acceptance condition: at least 18 of the top 20 are direct and zero human-only irrelevant records appear in the top 20.
- Result: 100/100 corpora passed; 0 failures.

## Interpretation

This demonstrates deterministic separation on the constructed test distribution. It is not a real-world accuracy estimate and must not be represented as one. Real-world relevance requires human-labelled results from the live scholarly indexes, and independent review of abstracts/full text.

## External integration status

The provider adapters were tested with mocked API responses. Live API integration was not executed in this environment because outbound network access is unavailable to the build runtime. The first run on a network-enabled machine should verify API rate limits, abstract coverage, and response schema changes. The app records provider errors instead of silently treating a failed provider as an empty corpus.

## Outstanding benchmark

No Scopus AI result export was supplied, and this build did not log in to Scopus AI. Therefore, no comparative accuracy numbers against Scopus AI, Elicit or Consensus are claimed. Import their result exports and a human-labelled pooled gold set to calculate the metrics reproducibly.
