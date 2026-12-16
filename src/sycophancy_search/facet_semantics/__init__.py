"""Facet semantics: evidence contracts, typed relationships, causal levels, contradictions,
confidence and traced explanations (roadmap 3.2, PI-01..PI-10 and PT-03).

Builds on :mod:`sycophancy_search.facet_reasoning` (PRI contracts and identifier-only
IASR links) without replacing it. Everything here is deterministic and offline.
"""
from .causal_levels import (CAUSAL_LEVELS, SUPPORTED_BY, assess_causal_support, can_support,
                            classify_causal_level, combine_levels)
from .confidence import ConfidenceInput, ConfidenceProfile, derive_profile, record_inputs, relationship_inputs
from .contracts import (CONTRACT_KINDS, ContractResult, apply_journal_context, contract_for_item, contract_object,
                        validate_contract)
from .contradictions import AttributeAssertion, ContradictionReport, track_contradictions
from .explanations import Explanation, explain
from .fragments import fragment_from_quote, fragment_status, verify_fragments
from .relationships import (RELATION_SPECS, Endpoint, RelationshipRecord, build_claim_relationship, build_relationship,
                            from_atomic, record_endpoint)
from .synthesis import build_synthesis

__all__ = [
    "CAUSAL_LEVELS", "SUPPORTED_BY", "assess_causal_support", "can_support", "classify_causal_level",
    "combine_levels", "ConfidenceInput", "ConfidenceProfile", "derive_profile", "record_inputs",
    "relationship_inputs", "CONTRACT_KINDS", "ContractResult", "apply_journal_context", "contract_for_item",
    "contract_object", "validate_contract", "AttributeAssertion", "ContradictionReport", "track_contradictions",
    "Explanation", "explain", "fragment_from_quote", "fragment_status", "verify_fragments", "RELATION_SPECS",
    "Endpoint", "RelationshipRecord", "build_claim_relationship", "build_relationship", "from_atomic", "record_endpoint", "build_synthesis",
]
