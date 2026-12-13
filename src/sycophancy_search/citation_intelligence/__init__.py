from .analysis import extract_citation_contexts, adjudicate_claim, retraction_signals
__all__ = ["extract_citation_contexts", "adjudicate_claim", "retraction_signals"]
from .metadata import check_retraction_by_doi
__all__.append("check_retraction_by_doi")
from .llm_adapter import OpenAICompatibleEvidenceAdjudicator
__all__.append("OpenAICompatibleEvidenceAdjudicator")
from .identity import compare_works, normalize_doi, resolve_identities
from .reconciliation import build_reconciled_citation_graph, reconcile_citation_edges
from .expansion import expand_citation_frontier, expansion_observations
from .authors import build_coauthor_network, disambiguate_authors, normalize_orcid
from .scite import SciteAdapter, SciteUnavailable, parse_scite_statements
__all__ += ["compare_works", "normalize_doi", "resolve_identities", "build_reconciled_citation_graph",
            "reconcile_citation_edges", "expand_citation_frontier", "expansion_observations",
            "build_coauthor_network", "disambiguate_authors", "normalize_orcid",
            "SciteAdapter", "SciteUnavailable", "parse_scite_statements"]
