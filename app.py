from __future__ import annotations
import importlib.util
import sys, json, csv, io, hashlib, os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/"src"))
import streamlit as st
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent/".env")
except ImportError:
    pass
from sycophancy_search.engine import run_search
from sycophancy_search.recommendations import generate_recommendations
from sycophancy_search.intent_alignment import advanced_rerank
from sycophancy_search.workspace_store import WorkspaceStore
from sycophancy_search.roadmap import MODES, build_roadmap
from sycophancy_search.safe_links import safe_external_url
from sycophancy_search.benchmark import evaluate as evaluate_benchmark
from sycophancy_search.model_orchestration import (OpenAICompatibleClient, ModelConfigurationError, project_chat_reply, extract_scientific_evidence, explain_study_disagreement, semantic_roadmap_assignments, model_assisted_iasr, model_assisted_pri, extract_pdf_figures)
from sycophancy_search.evidence_intelligence import EvidenceIntelligence, OpenAICompatibleVerifier
from sycophancy_search.claim_verification import verify_claim_checked
from sycophancy_search.scientific_context import interpret_record_claim
from sycophancy_search.local_claim_verifier import local_verifier_status
from sycophancy_search.causal_ingestion import adjudicate_causal_propositions, assign_source_evidence_ids, extract_causal_propositions
from sycophancy_search.disagreement_engine import study_finding_from_extraction, synthesize_study_findings
from sycophancy_search.study_appraisal import recommend_risk_of_bias_framework
from sycophancy_search.scientific_assurance import (build_reproducibility_manifest, verify_reproducibility_manifest, assign_doi_heldout_splits, validate_doi_split_leakage, adjudicate_reviewer_labels, evaluate_adjudicated_cases, assess_causal_claims, validate_study_appraisal, align_study_contexts)
from sycophancy_search.evidence_integrity_profile import build_evidence_integrity_profile, summarize_sample_size_distribution
from sycophancy_search.dataset_provenance import build_dataset_provenance_manifest, verify_dataset_provenance_manifest
from sycophancy_search.causal_ingestion import SYSTEM_PROMPT as CAUSAL_EXTRACTION_PROMPT, GATEKEEPER_SYSTEM_PROMPT
from sycophancy_search.citation_graph import build_citation_graph  # noqa: F401 (public API kept)
from sycophancy_search.citation_intelligence import build_reconciled_citation_graph
from sycophancy_search.systematic_review import validate_protocol, deduplicate_records, adjudicate_screening, prisma_flow, validate_extraction_rows
from sycophancy_search.roadmap_export import roadmap_markdown, roadmap_pdf
from sycophancy_search.access_resolver import resolve_paper_access
from sycophancy_search.hierarchical_evidence import map_reduce_documents, synthesize_evidence_with_model
from sycophancy_search.research_currency import check_paper_currency
from sycophancy_search.research_map.store import ResearchMapStore
from sycophancy_search.research_map.service import ResearchMapService
from sycophancy_search.ui_role import OWNER, TESTER, current_role, install_tester_filters, model_status_text, set_session_role
from sycophancy_search.access_control import (AccessControl, AccessError, LOCAL_PRINCIPAL, ROLES, apply_retention,
    delete_workspace_data, export_workspace, has_permission)
from sycophancy_search.access_control.app_support import action_violation, nav_for, upload_violation
from sycophancy_search import workspace_layout as layout
from sycophancy_search.workspace_sidebar import render_sidebar, DELIVERABLES
from sycophancy_search.workspace_exports import chat_export_bytes, project_export_bytes
from sycophancy_search.research_discovery import (
    FACET_TREE, FACET_BY_ID, ARTICLE_DEFAULT_FIELDS, selected_provider_facets,
    field_scoped_records, worth_looking_papers, suggested_search_rows,
)

st.set_page_config(page_title="Research Workspace",page_icon="🔎",layout="wide",initial_sidebar_state="expanded")
st.markdown("""<style>
.block-container{padding-top:1.4rem;padding-bottom:3rem;max-width:1450px}
/* Sidebar styling */
[data-testid="stSidebar"]{border-right:1px solid rgba(128,128,128,.18)}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h1{font-size:1.3rem;font-weight:700}
/* Metric cards */
[data-testid="stMetric"]{background:rgba(128,128,128,.07);padding:14px;border-radius:12px}
/* Buttons and expanders */
div.stButton>button{border-radius:9px} div[data-testid="stExpander"]{border-radius:10px}
/* Primary buttons red accent */
div.stButton>button[kind="primary"],
div.stFormSubmitButton>button[kind="primary"],
button[kind="primary"]{background-color:#c62828;border-color:#c62828}
/* Quick-select source type buttons */
.source-btn-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.source-btn-row .active{background:#c62828!important;color:#fff!important;border-color:#c62828!important}
/* Facet chips */
.facet-chip{display:inline-flex;align-items:center;gap:4px;background:rgba(198,40,40,.08);
border:1px solid rgba(198,40,40,.25);border-radius:18px;padding:4px 12px;font-size:.85rem;
margin:3px 4px;color:#c62828;font-weight:500}
/* Suggested search dimension labels */
.dim-label{display:inline-block;padding:2px 10px;border-radius:4px;font-size:.78rem;
font-weight:600;min-width:68px;text-align:center}
.dim-causal{background:#c62828;color:#fff} .dim-method{background:#1565c0;color:#fff}
.dim-data{background:#2e7d32;color:#fff} .dim-policy{background:#e65100;color:#fff}
.dim-application{background:#6a1b9a;color:#fff} .dim-other{background:#546e7a;color:#fff}
/* Worth looking badges */
.access-badge{display:inline-block;padding:2px 10px;border-radius:4px;font-size:.75rem;
font-weight:600;border:1px solid rgba(198,40,40,.3);color:#c62828;background:rgba(198,40,40,.06)}
/* Search results header */
.results-header{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px}
.results-count{font-size:1.3rem;font-weight:700;color:#333}
.results-actions{display:flex;gap:8px;align-items:center}
.small-muted{opacity:.68;font-size:.88rem}
</style>""",unsafe_allow_html=True)
# Tester role (FORMIDABLE_UI_ROLE=tester): message text is scrubbed of gateway addresses,
# setting names and model names; the wrappers are inert for the owner.
set_session_role(None)  # cleared each run; invitation mode sets it after sign-in
install_tester_filters(st)
UI_ROLE=current_role()
STORE=WorkspaceStore()
try:
    STORE.migrate_legacy_research_maps()
except ValueError as exc:
    st.warning(f"Legacy research maps were not migrated: {exc}. Existing data was left untouched.")
RAW_STORE=STORE  # whole-store operations (backup/restore) stay administrator-only

# Access control: local single-user mode unless FORMIDABLE_ACCESS_DIR is set
# (docs/TESTER_ACCESS_AND_SECURITY.md). In invitation mode nothing below runs
# until a valid session exists, and STORE becomes a workspace-scoped view.
ACCESS=AccessControl.from_env()
def access_gate(access):
    token=st.session_state.get("access_session_token")
    if token:
        try:
            return access.accounts.authenticate(token)
        except AccessError as exc:
            st.session_state.pop("access_session_token",None)
            access.audit.record("auth.session_rejected",outcome="failure",detail={"surface":"app","reason":str(exc)})
            st.warning(exc.public_message)
    st.title("Research Workspace")
    st.caption("Access is by invitation only.")
    sign_in_tab,redeem_tab=st.tabs(["Sign in","Accept an invitation"])
    with sign_in_tab:
        with st.form("access_sign_in"):
            email=st.text_input("Email",key="access_email")
            passphrase=st.text_input("Passphrase",type="password",key="access_passphrase")
            submitted=st.form_submit_button("Sign in",type="primary")
        if submitted:
            try:
                access.abuse.check_auth_attempt("app:"+email.strip().casefold())
                token,principal=access.accounts.login(email,passphrase)
                access.log("auth.login",principal,detail={"surface":"app"})
                st.session_state["access_session_token"]=token
                st.rerun()
            except AccessError as exc:
                access.audit.record("auth.login_failed",outcome="failure",detail={"surface":"app","reason":str(exc)})
                st.error(exc.public_message)
    with redeem_tab:
        with st.form("access_redeem"):
            invite_token=st.text_input("Invitation code",type="password",key="access_invite_token")
            invite_email=st.text_input("Email the invitation was sent to",key="access_invite_email")
            new_passphrase=st.text_input("Choose a passphrase (12 characters or more)",type="password",key="access_new_passphrase")
            confirm_passphrase=st.text_input("Repeat the passphrase",type="password",key="access_confirm_passphrase")
            redeem=st.form_submit_button("Create account")
        if redeem:
            if new_passphrase!=confirm_passphrase:
                st.error("The passphrases do not match.")
            else:
                try:
                    access.abuse.check_auth_attempt("app:"+invite_email.strip().casefold())
                    user=access.accounts.redeem_invite(invite_token,invite_email,new_passphrase)
                    access.audit.record("auth.invite_redeemed",actor=user["id"],role=user["role"],detail={"surface":"app"})
                    st.success("Account created. Sign in with your email and passphrase.")
                except AccessError as exc:
                    access.audit.record("auth.invite_redeemed",outcome="failure",detail={"surface":"app"})
                    st.error(exc.public_message)
                except ValueError as exc:
                    st.error(str(exc))
    st.stop()
PRINCIPAL=LOCAL_PRINCIPAL
if ACCESS is not None:
    PRINCIPAL=access_gate(ACCESS)
    STORE=ACCESS.scoped_store(RAW_STORE,PRINCIPAL)
def can(permission): return has_permission(PRINCIPAL.role,permission)
if ACCESS is not None:
    # A signed-in user without the diagnostics permission gets the tester view everywhere.
    set_session_role(OWNER if can("view.diagnostics") else TESTER)
    UI_ROLE=current_role()
def file_uploader(label,*args,**kwargs):
    """st.file_uploader plus per-role upload limits and audit (no-op in local mode)."""
    value=st.file_uploader(label,*args,**kwargs)
    problem=upload_violation(ACCESS,PRINCIPAL,value,st.session_state,label=str(label))
    if problem:
        st.error(problem)
        return [] if kwargs.get("accept_multiple_files") else None
    return value
def action_allowed(action,permission="search.run"):
    problem=action_violation(ACCESS,PRINCIPAL,action,permission=permission)
    if problem: st.error(problem)
    return problem is None
NAV=nav_for(ACCESS,PRINCIPAL.role,list(layout.NAV_ORDER))
if "page" not in st.session_state: st.session_state.page="New Research"
if st.session_state.page not in NAV: st.session_state.page="New Research" if "New Research" in NAV else NAV[0]
if "active_project" not in st.session_state: st.session_state.active_project=None
if st.session_state.active_project is None:
    _existing_projects = STORE.list_projects()
    if _existing_projects:
        st.session_state.active_project = _existing_projects[0]["id"]
if "last_result" not in st.session_state: st.session_state.last_result=None
if "last_pri" not in st.session_state: st.session_state.last_pri=None
if "last_iasr" not in st.session_state: st.session_state.last_iasr=None

def research_map_count(pid):
    """Count saved maps without creating folders (read-only, so sidebar renders never write)."""
    folder=STORE.root/"research_maps"/str(pid)
    try: return sum(1 for f in folder.glob("map_*.json") if not f.is_symlink()) if folder.is_dir() and not folder.is_symlink() else 0
    except OSError: return 0
def active_project_record():
    pid=st.session_state.get("active_project")
    if not pid: return None
    try: return STORE.get_project(pid)
    except Exception: return None

render_sidebar(st, STORE, NAV, access=ACCESS, principal=PRINCIPAL, raw_store=RAW_STORE, export_workspace_fn=export_workspace)

page=st.session_state.page

def page_heading(page_id):
    """Title plus one line saying where this step sits, and an honest note on its limits."""
    info=layout.page_info(page_id)
    if info is None:
        st.title(page_id); return
    pos=layout.stage_position(page_id)
    st.caption(f"{info.group} · step {pos[0]} of {pos[1]}" if pos and info.group!="Workspace" else info.group)
    st.title(info.label)
    if page_id != "New Research":
        with st.expander("About this workspace step",expanded=False):
            st.markdown(f"**Purpose:** {info.purpose}")
            st.markdown(f"**Answers:** {info.answers}")
            st.markdown(f"**Does not prove:** {info.limits}")
            if info.needs: st.markdown("**Needs:** "+", ".join(info.needs))
            st.caption(layout.readiness_text(page_id)+(f" · Formerly called {info.former_name}." if info.former_name and info.former_name!=info.label else ""))

def project_picker(label="Save to project"):
    ps=STORE.list_projects()
    if not ps: st.warning("Create a project first in Projects."); return None
    labels={p["name"]:p["id"] for p in ps}
    default=next((i for i,x in enumerate(labels) if labels[x]==st.session_state.active_project),0)
    name=st.selectbox(label,list(labels),index=default,key=label+"_select")
    return labels[name]


def run_workspace_search(query, config):
    """Run the existing scholarly engine plus selected cross-facet provider adapters."""
    from sycophancy_search.engine import merge_records
    from sycophancy_search.facets.search import run_facet_search

    result = {"papers": [], "top_results": [], "capability_status": {},
              "convergence_note": "Results combine the existing scholarly engine and selected research-facet providers."}
    papers, restricted = [], []
    if config.get("run_articles"):
        causal_client = None
        if config.get("causal_analysis"):
            try:
                causal_client = OpenAICompatibleClient()
            except Exception:
                causal_client = None
        result = run_search(
            query, config["iterations"], config["per_provider"], True,
            use_embeddings=config["embeddings"], use_reranker=config["reranker"],
            use_llm_verifier=False, verify_records=True,
            exact_query_only=config["exact"], use_research_dimensions=True,
            top_k=config["top_k"], causal_extraction_client=causal_client,
            causal_extraction_limit=config["causal_limit"] if causal_client else 0,
        )
        papers.extend(result.get("papers", []))
    provider_facets = config.get("provider_facets") or []
    facet_result = None
    if provider_facets:
        provider_selection = {}
        if "clinical" in (config.get("selected_categories") or []) and not config.get("all_facets"):
            # The clinical facet maps to the primary-sources adapter family, but must
            # not fan out into unrelated government, court, archive or SEC providers.
            provider_selection["primary_sources"] = ["ClinicalTrials.gov"]
        facet_result = run_facet_search(
            query, provider_facets, per_provider=config["per_provider"],
            providers=provider_selection or None,
        )
        def as_record(ranked):
            item = ranked["item"]
            row = item.to_model_record()
            coverage = float((ranked.get("relevance") or {}).get("query_term_coverage") or 0)
            row.update({
                "relevance_score": float((ranked.get("relevance") or {}).get("relevance") or 0),
                "relevance_band": "direct" if coverage >= 0.60 else "adjacent",
                "access_level": item.access_status,
                "access_status": item.access_status,
                "license_status": item.license_status,
                "sources": [item.provider],
                "facet_relevance": ranked.get("relevance"),
                "facet_credibility": ranked.get("credibility"),
            })
            return row
        papers.extend(as_record(row) for row in facet_result.get("results", []))
        restricted.extend(as_record(row) for row in facet_result.get("restricted_results", []))
        result["facet_provider_diagnostics"] = facet_result.get("provider_diagnostics", [])
        result["facet_status"] = facet_result.get("facet_status", {})
        result["facet_duplicates_merged"] = facet_result.get("duplicates_merged", [])
    if not config.get("all_facets"):
        papers = field_scoped_records(papers, query, config.get("selected_fields", []))
    unique = merge_records(papers)
    result["papers"] = unique
    result["top_results"] = unique[:config["top_k"]]
    result["restricted_papers"] = restricted
    result["facet_selection"] = {
        "all": bool(config.get("all_facets")),
        "categories": list(config.get("selected_categories") or []),
        "fields": list(config.get("selected_fields") or []),
        "provider_facets": provider_facets,
    }
    if config.get("run_articles") and not unique and papers == []:
        result["field_scope_warning"] = "No records matched the selected metadata fields. Broaden the field selection or choose All."
    pri = generate_recommendations(query, unique, max_recommendations=8)
    return result, pri


if page=="New Research":
    page_heading("New Research")
    st.caption("Search scholarly sources, inspect relevance, explore research directions and preserve the work in a project.")
    pending_query = st.session_state.pop("pending_search_query", None)
    if pending_query:
        st.session_state["research_question"] = pending_query
    query = st.text_area("Research question", value="", key="research_question",
                         placeholder="Enter a precise research question or topic", height=90)

    # --- Research Facets: quick-select buttons + selected facet chips ---
    all_facet_ids = [f["id"] for f in FACET_TREE]
    all_facet_labels = {f["id"]: f["label"] for f in FACET_TREE}
    # Quick-select source type categories
    _quick_select_cats = ["articles", "patents", "datasets", "clinical"]
    _other_cats = [fid for fid in all_facet_ids if fid not in _quick_select_cats]
    st.markdown("#### Research Facets")
    st.caption("Select the types of research material and specific fields to include in the search.")
    # Initialise selected categories in session state
    if "rcc_selected_cats" not in st.session_state:
        st.session_state["rcc_selected_cats"] = ["articles"]
    # Quick-select row
    qs_cols = st.columns([1.2] + [1]*len(_quick_select_cats) + [0.6])
    qs_cols[0].markdown("**Quick select:**")
    for qi, qcat in enumerate(_quick_select_cats, 1):
        label = all_facet_labels.get(qcat, qcat).title()
        is_active = qcat in st.session_state["rcc_selected_cats"]
        btn_label = f"{'✓ ' if is_active else ''}{label}" + (" (default)" if qcat == "articles" and is_active else "")
        if qs_cols[qi].button(btn_label, key=f"qs_{qcat}", type="primary" if is_active else "secondary"):
            if is_active:
                st.session_state["rcc_selected_cats"] = [c for c in st.session_state["rcc_selected_cats"] if c != qcat]
            else:
                st.session_state["rcc_selected_cats"].append(qcat)
            st.rerun()
    # "All" / other categories toggle
    all_facets = False
    with qs_cols[-1].popover("···"):
        st.markdown("**Additional source types**")
        if st.checkbox("Search all source types", value=False, key="research_facets_all"):
            all_facets = True
        else:
            for ocat in _other_cats:
                olabel = all_facet_labels.get(ocat, ocat)
                is_sel = ocat in st.session_state["rcc_selected_cats"]
                if st.checkbox(olabel, value=is_sel, key=f"qs_other_{ocat}"):
                    if not is_sel:
                        st.session_state["rcc_selected_cats"].append(ocat)
                else:
                    if is_sel:
                        st.session_state["rcc_selected_cats"] = [c for c in st.session_state["rcc_selected_cats"] if c != ocat]
    if all_facets:
        selected_categories = list(all_facet_ids)
    else:
        selected_categories = list(st.session_state["rcc_selected_cats"])
    # Field selection — expandable facet tree with chip display
    selected_fields = []
    if selected_categories:
        # Build default field selections
        _default_field_set = set()
        for facet in FACET_TREE:
            if facet["id"] not in selected_categories:
                continue
            for fid, _ in facet["fields"]:
                if facet["id"] == "articles" and fid in ARTICLE_DEFAULT_FIELDS:
                    _default_field_set.add(fid)
                elif facet["id"] != "articles":
                    _default_field_set.add(fid)
        # Show selected facets as chips
        _all_field_labels = {}
        for facet in FACET_TREE:
            for fid, flabel in facet["fields"]:
                _all_field_labels[fid] = flabel
        if "rcc_selected_fields" not in st.session_state:
            st.session_state["rcc_selected_fields"] = list(_default_field_set)
        active_fields = st.session_state["rcc_selected_fields"]
        if active_fields:
            chip_html = '<div style="margin:6px 0 10px 0"><strong style="font-size:.88rem;color:#555">Selected facets</strong><br>'
            for fid in active_fields:
                flabel = _all_field_labels.get(fid, fid).replace("_", " ").title()
                chip_html += f'<span class="facet-chip">{flabel} ✕</span>'
            chip_html += '</div>'
            st.markdown(chip_html, unsafe_allow_html=True)
        with st.expander("Customise search fields", expanded=False):
            st.caption("By default, all fields within each selected source type are searched. Narrow the search by selecting specific fields below.")
            for facet in FACET_TREE:
                if facet["id"] not in selected_categories:
                    continue
                field_options = [fid for fid, _ in facet["fields"]]
                field_labels = {fid: flabel for fid, flabel in facet["fields"]}
                default_fields = [fid for fid in field_options
                                  if facet["id"] == "articles" and fid in ARTICLE_DEFAULT_FIELDS] or field_options
                chosen = st.multiselect(
                    facet["label"],
                    options=field_options,
                    default=default_fields,
                    format_func=lambda x, fl=field_labels: fl.get(x, x),
                    key=f"facet_fields_{facet['id']}",
                )
                selected_fields.extend(chosen)
            st.session_state["rcc_selected_fields"] = list(selected_fields)
        if not selected_fields:
            # Fallback: include all fields for selected categories
            for facet in FACET_TREE:
                if facet["id"] in selected_categories:
                    selected_fields.extend(fid for fid, _ in facet["fields"])
    if all_facets:
        provider_facets = selected_provider_facets([], all_facets=True)
        run_articles = True
    else:
        provider_facets = selected_provider_facets(selected_categories)
        run_articles = any(x in selected_categories for x in ("articles", "citations", "funding", "identifiers"))
    if not all_facets and not selected_categories:
        st.warning("Choose at least one source type to search.")

    with st.form("search_form"):
        a,b,c=st.columns(3)
        iterations=a.slider("Discovery depth",1,8,4,key="search_discovery_depth")
        per_provider=b.select_slider("Records per source",options=[10,20,30,40,50,75,100],value=40,key="search_records_per_source")
        top_k=c.select_slider("Results to display",options=[10,20,30,50,75,100],value=50,key="search_results_to_display")
        with st.expander("Search controls"):
            embeddings=st.checkbox("Use local semantic embeddings when installed",True,key="search_embeddings")
            reranker=st.checkbox("Use local cross-encoder reranking when installed",True,key="search_reranker")
            if importlib.util.find_spec("sentence_transformers") is None:
                st.caption('Semantic ranking is not installed here, so searches use the available lexical ranking. To add it, run: pip install -e ".[semantic]"')
            exact=st.checkbox("Exact query baseline",False,key="search_exact_baseline")
            causal_analysis=st.checkbox(
                "Extract causal relationships from retrieved abstracts",
                value=False,
                key="search_causal_extraction",
                help="Uses the configured model on a bounded number of abstracts. Exact quotations are checked against each abstract; methods and limitations remain unassessed."
            )
            causal_limit=st.slider("Maximum papers for causal extraction",1,20,8,
                                   disabled=not causal_analysis,key="search_causal_limit")
        submitted=st.form_submit_button("Search literature",type="primary")
    if submitted and not query.strip():
        st.warning("Enter a research question before searching.")
    if (submitted or pending_query) and query.strip() and action_allowed("literature_search"):
        if not all_facets and not selected_categories:
            st.warning("Choose at least one research facet before searching.")
        else:
            config = {
                "iterations": iterations, "per_provider": per_provider, "top_k": top_k,
                "embeddings": embeddings, "reranker": reranker, "exact": exact,
                "causal_analysis": causal_analysis, "causal_limit": causal_limit,
                "all_facets": all_facets, "selected_categories": list(selected_categories),
                "selected_fields": list(selected_fields), "provider_facets": list(provider_facets),
                "run_articles": run_articles,
            }
            with st.spinner("Searching selected research facets, expanding citations and ranking evidence…"):
                try:
                    result, pri = run_workspace_search(query.strip(), config)
                    st.session_state.last_result=result
                    st.session_state.last_query=query.strip()
                    st.session_state.last_pri=pri
                    st.session_state.last_iasr=None
                    st.session_state.last_search_config=config
                except Exception as exc:
                    st.error(f"Search failed: {type(exc).__name__}: {exc}")
    with st.expander("Causal question: run the causal engine", expanded=False):
        st.caption("Searches PubMed, has Claude rerank and judge the papers inside Formidable's rules and guardrails, "
                   "then appraises the evidence. Abstract-level reading, not an expert review. Uses Claude Code "
                   "(your subscription) and live PubMed access.")
        with st.form("causal_engine_form"):
            cq=st.text_area("Causal question",value="",height=70,
                placeholder="In adults with atrial fibrillation, does warfarin compared with placebo reduce stroke?")
            cverify=st.checkbox("Second Claude check of each deciding statement (one more call)",True)
            csubmit=st.form_submit_button("Run causal engine")
        if csubmit and cq.strip() and action_allowed("causal_engine",permission="evidence.run"):
            with st.spinner("Searching PubMed and reading the papers…"):
                try:
                    from sycophancy_search.causal_engine_service import answer_causal_question
                    st.session_state.causal_engine_result=answer_causal_question(cq.strip(),verify=cverify)
                except Exception as exc:
                    st.error(f"The causal engine could not run: {type(exc).__name__}: {exc}")
        ce=st.session_state.get("causal_engine_result")
        if ce:
            summ=ce.get("summary") or {}
            st.markdown(f"**Verdict:** {summ.get('verdict')} · direction {summ.get('direction')} · "
                        f"strength {summ.get('strength')} · certainty {summ.get('certainty') or 'not rated'}")
            if summ.get("source")=="observational_rated_up":
                st.caption("Carried by observational studies rated up for a large effect or dose-response: low certainty.")
            for r in summ.get("reasons") or []: st.caption(f"Why not stronger: {r}")
            for a in summ.get("absolute") or []:
                nn=(a.get("number_needed") or {}).get("text")
                st.caption(f"Absolute: {a['risk_exposure_pct']}% vs {a['risk_comparator_pct']}%"
                           + (" a year" if a.get("per_year") else "") + (f", {nn}" if nn else "") + f" ({a['paper_id']})")
            for h in summ.get("harms") or []:
                st.markdown(f"**Harm checked: {h['outcome']}:** {h.get('verdict') or h.get('error')}"
                            + (f" · certainty {h['certainty']}" if h.get("certainty") else ""))
            for r in summ.get("review_check") or []:
                if r.get("reading") in ("agrees","disagrees"): st.caption(f"Systematic review {r['reading']}: {r.get('title')}")
            for ev in summ.get("evidence") or []:
                st.markdown(f"- {ev['role']}: {ev['snippet']}" + (f" ([PubMed]({ev['url']}))" if ev.get("url") else ""))
            st.caption(f"{ce.get('pool_size',0)} papers searched. {summ.get('note','')}")
    result=st.session_state.last_result
    if result:
        papers=result.get("papers",[]); pri=st.session_state.last_pri or {}
        st.divider()
        # Search Results header with count and action buttons
        sr_left, sr_right = st.columns([3, 2])
        with sr_left:
            st.markdown(f'<div class="results-header"><span class="results-count">Search Results</span>'
                        f'<span style="font-size:1rem;color:#666;font-weight:500;margin-left:12px">{len(papers)} results</span></div>',
                        unsafe_allow_html=True)
        with sr_right:
            ac1, ac2, ac3 = st.columns(3)
            ac1.button("📥 Export ▾", key="rcc_export_results", disabled=not papers)
            pid = st.session_state.get("active_project")
            ac2.button("💾 Save to Project", key="rcc_save_to_project", disabled=not papers or not pid)
            ac3.button("🔗 Synthesize", key="rcc_synthesize", disabled=not papers)
        x,y,z=st.columns(3); x.metric("Unique papers",len(papers)); y.metric("Direct matches",sum(p.get("relevance_band")=="direct" for p in papers)); z.metric("Adjacent matches",sum(p.get("relevance_band")=="adjacent" for p in papers))
        st.caption(result.get("convergence_note","Results are ordered by the configured relevance policy."))
        causal_status=result.get("capability_status",{})
        for model_warning in ((result.get("model_diagnostics") or {}).get("warnings", []) if can("view.diagnostics") else []):
            st.warning(model_warning)
        if causal_status.get("causal_extraction_requested"):
            st.info(
                f"Causal extraction processed {causal_status.get('causal_extraction_processed',0)} paper abstracts; "
                f"the contextual Gatekeeper reviewed {causal_status.get('causal_gatekeeper_processed',0)} claims "
                f"({causal_status.get('causal_gatekeeper_failed_or_pending',0)} pending/failed). "
                "Directional ranking uses only quote-validated claims that pass the Gatekeeper policy. Abstract-only analysis does not assess methods, results tables or full-text limitations; it is not independent scientific validation."
            )
        search_graph = result.get("causal_graph") or {}
        if search_graph.get("edges"):
            from sycophancy_search.causal_graph import find_causal_paths
            st.markdown("#### Causal evidence graph across retrieved papers")
            sg1, sg2, sg3 = st.columns(3)
            sg1.metric("Entities", len(search_graph.get("nodes", [])))
            sg2.metric("Evidence edges", len(search_graph.get("edges", [])))
            sg3.metric("Papers represented", len({edge.get("paper_id") for edge in search_graph.get("edges", [])}))
            with st.expander("Explore multi-paper causal paths", expanded=False):
                sp1, sp2, sp3 = st.columns([2, 2, 1])
                search_graph_start = sp1.text_input("Starting entity", key="search_causal_graph_start")
                search_graph_end = sp2.text_input("Target entity", key="search_causal_graph_end")
                search_graph_hops = sp3.number_input("Maximum hops", min_value=1, max_value=8, value=3, step=1, key="search_causal_graph_hops")
                if st.button("Trace causal evidence path", key="search_trace_causal_path", disabled=not (search_graph_start.strip() and search_graph_end.strip())):
                    try:
                        st.session_state["search_causal_graph_paths"] = find_causal_paths(
                            search_graph, search_graph_start, search_graph_end,
                            max_hops=int(search_graph_hops),
                        )
                    except Exception as graph_exc:
                        st.error(f"Graph path retrieval failed: {type(graph_exc).__name__}: {graph_exc}")
                if st.session_state.get("search_causal_graph_paths") is not None:
                    paths = st.session_state["search_causal_graph_paths"]
                    st.write(f"Evidence paths found: {len(paths)}")
                    for path_index, path in enumerate(paths, 1):
                        with st.expander(f"Path {path_index} · {path['hop_count']} hops"):
                            for edge in path["edges"]:
                                st.caption(f"{edge['paper_id']} · {edge['evidence_id']} · {edge['relationship_type']}")
                                st.info(edge["exact_quote"])
        with st.expander("IASR — compare interpretations",expanded=False):
            standard=st.text_input("Standard research question",value=st.session_state.get("last_query",""),key="iasr_standard")
            i1=st.text_area("Interpretation 1",placeholder="Describe the first meaning or research angle",key="iasr_1")
            i2=st.text_area("Interpretation 2",placeholder="Describe a distinct second meaning or research angle",key="iasr_2")
            if st.button("Run IASR",disabled=not (standard and (i1 or i2))):
                st.session_state.last_iasr=advanced_rerank(papers,standard,[v for v in [i1,i2] if v.strip()])
            if st.button("Run AI-assisted interpretation alignment", key="model_iasr", disabled=not (standard.strip() and (i1.strip() or i2.strip()) and papers)):
                try:
                    client = OpenAICompatibleClient()
                    model_iasr = model_assisted_iasr(client, standard.strip(), [v.strip() for v in (i1, i2) if v.strip()], papers)
                    st.session_state["model_iasr_result"] = model_iasr
                    st.session_state.last_iasr = {"results": [{"title": row["paper_id"], "advanced_alignment_score": row["alignment_score"], "advanced_alignment_report": row} for ev in model_iasr["evaluations"] for row in ev["papers"]], "model_assisted": model_iasr}
                except Exception as exc:
                    st.error(f"AI-assisted IASR unavailable: {type(exc).__name__}: {exc}")
            if st.session_state.get("model_iasr_result"):
                st.caption(st.session_state["model_iasr_result"].get("warning", ""))
                st.json(st.session_state["model_iasr_result"].get("evaluations", []))
            if st.session_state.last_iasr:
                st.write("Interpretation-level alignment results")
                st.dataframe([{"Rank":r.get("advanced_display_rank"),"Title":r.get("title"),"Alignment score":r.get("advanced_alignment_score")} for r in st.session_state.last_iasr.get("results",[])],use_container_width=True,hide_index=True)
                st.caption("IASR scores are heuristic alignment scores, not calibrated probabilities or scientific-quality ratings.")
        pri_rows = suggested_search_rows(pri)
        worth_rows = worth_looking_papers(
            list(result.get("restricted_papers") or []) + list(papers)
        )
        if worth_rows:
            suggested_col, worth_col = st.columns(2)
        else:
            suggested_col = st.container()
            worth_col = None
        with suggested_col:
            st.markdown("#### 🔍 Suggested searches")
            st.caption("Refined queries to explore related angles across dimensions.")
            if st.button("Generate AI-assisted research directions", key="model_pri", disabled=not papers):
                try:
                    client = OpenAICompatibleClient()
                    st.session_state["model_pri_result"] = model_assisted_pri(
                        client, st.session_state.get("last_query", query), papers
                    )
                    st.session_state.last_pri = {**pri, "model_assisted": st.session_state["model_pri_result"]}
                except Exception as exc:
                    st.error(f"AI-assisted PRI unavailable: {type(exc).__name__}: {exc}")
            model_pri = st.session_state.get("model_pri_result") or {}
            if model_pri:
                st.caption(model_pri.get("warning", ""))
                for direction in model_pri.get("directions", []):
                    with st.container(border=True):
                        st.markdown(f"**{direction.get('title', 'Research direction')}**")
                        st.write(direction.get("description", ""))
                        st.caption("Proposed question: " + str(direction.get("proposed_question") or "Not supplied"))
                        proposed = str(direction.get("proposed_question") or "").strip()
                        if proposed and st.button("Run this direction", key="model_pri_run_" + __import__("hashlib").sha256(proposed.encode()).hexdigest()[:12]):
                            st.session_state["pending_search_query"] = proposed
                            st.rerun()
            # Dimension label CSS class map
            _dim_css = {"causal": "dim-causal", "method": "dim-method", "data": "dim-data",
                        "policy": "dim-policy", "application": "dim-application"}
            for row in pri_rows:
                with st.container(border=True):
                    dim_raw = str(row.get("dimension") or "other").lower()
                    dim_class = _dim_css.get(dim_raw, "dim-other")
                    dim_display = dim_raw.title()
                    st.markdown(f'<span class="dim-label {dim_class}">{dim_display}</span>', unsafe_allow_html=True)
                    st.write(row["query"])
                    if row.get("coverage_status"):
                        st.caption("Current corpus coverage: " + str(row["coverage_status"]).replace("_", " "))
                    key = "pri_suggested_" + __import__("hashlib").sha256(row["query"].encode("utf-8")).hexdigest()[:16]
                    if st.button("▸ Run", key=key):
                        st.session_state["pending_search_query"] = row["query"]
                        st.rerun()
        if worth_col is not None:
            with worth_col:
                st.markdown("#### ⭐ Worth looking")
                st.caption("High-value papers with restricted access (license or purchase) and strong relevance.")
                for index, paper in enumerate(worth_rows, 1):
                    with st.container(border=True):
                        title_text = paper.get('title') or 'Untitled paper'
                        # Truncate long titles
                        if len(title_text) > 80:
                            title_text = title_text[:77] + "…"
                        access_status = paper.get('worth_looking_access_status', 'restricted access')
                        access_label = access_status.replace("_", " ").title()
                        st.markdown(f"**{index}. {title_text}**")
                        year_text = paper.get('year') or 'Year unavailable'
                        # Show journal if available
                        journal = paper.get('journal') or paper.get('source') or ''
                        meta_parts = [str(journal)] if journal else []
                        meta_parts.append(str(year_text))
                        st.caption(" · ".join(meta_parts))
                        st.markdown(f'<span class="access-badge">{access_label}</span>', unsafe_allow_html=True)
                        safe_url = safe_external_url(paper.get("url"))
                        url_col, save_col = st.columns([1, 1])
                        if safe_url:
                            url_col.link_button("Publisher / source record", safe_url)
                        if save_col.button("Save paper", key="worth_save_" + str(paper.get("doi") or paper.get("title") or index)):
                            pid = st.session_state.get("active_project")
                            if not pid:
                                st.warning("Choose a project before saving this paper.")
                            else:
                                STORE.save_item(pid, paper)
                                st.success("Saved to project.")
        st.markdown("#### Papers")
        for p in result.get("top_results",[]):
            title=p.get("title") or "Untitled paper"
            with st.expander(f"{p.get('relevance_band','').upper()} · {title}"):
                st.write(p.get("abstract") or "No abstract supplied by the source.")
                st.caption(f"Year: {p.get('year') or 'Unknown'} · Sources: {', '.join(p.get('sources',[]))}")
                st.caption(f"Content access: {p.get('access_level','UNKNOWN')} · Methodological assessment: {p.get('methodological_assessment_status','NOT_ASSESSED')}")
                identity_audit = p.get("integrity_audit") or {}
                if identity_audit:
                    st.markdown("**Publication identity verification (automatic backend check)**")
                    st.caption(f"DOI registry: {identity_audit.get('integrity_status','unknown')} · Decision: {identity_audit.get('publication_decision','unknown')}")
                    for identifier, check in (identity_audit.get('identifier_checks') or {}).items():
                        if identifier == "doi":
                            st.write(f"DOI / Crossref: {check.get('status','not_checked')} · registered title: {check.get('registry_title','not returned')}")
                    metadata_detail = identity_audit.get("doi_metadata") or {}
                    if metadata_detail:
                        st.write(f"Year match: {metadata_detail.get('year_match','not_assessed')} · Authors match: {metadata_detail.get('authors_match','not_assessed')} · Metadata consistency: {metadata_detail.get('consistency','not_assessed')}")
                    if identity_audit.get("doi_metadata"):
                        resolver = identity_audit["doi_metadata"].get("doi_resolver_check") or {}
                        st.write(f"DOI resolver: {'YES' if resolver.get('status') == 'reachable' else ('NO' if resolver.get('status') not in ('unknown_network_error', 'blocked_egress_proxy_unconfigured') else 'UNKNOWN')} · {resolver.get('status','not_checked')}")
                    if identity_audit.get("link_check"):
                        st.write(f"Publication landing page: {identity_audit['link_check'].get('status','not_checked')}")
                else:
                    st.caption("Publication identity verification: no audit details returned.")
                from sycophancy_search.licensing.paper_licensing import summarize_paper_licence
                licence_record = dict(p)
                if not any(licence_record.get(k) for k in ("license", "licence", "license_id", "licence_id", "rights", "license_name")):
                    declared_terms = []
                    for provider_access in (licence_record.get("source_access") or {}).values():
                        for term in ((provider_access.get("licence") or {}).get("terms") or []):
                            if term.get("term"):
                                declared_terms.append(term["term"])
                    if declared_terms:
                        licence_record["license"] = list(dict.fromkeys(declared_terms))
                licence = summarize_paper_licence(licence_record)
                st.markdown("**Reuse licence**")
                st.write(f"Status: {licence.get('state','UNKNOWN_HOLD')} · {licence.get('reuse_decision','HOLD')}")
                for declared in licence.get("declared_licences") or []:
                    st.write(f"Declared licence: {declared}")
                if licence.get("license_url"):
                    st.link_button("View licence terms", licence["license_url"])
                st.caption("Open access does not itself grant reuse rights. Confirm licence scope and third-party material.")
                doi_url = ("https://doi.org/" + str(p.get("doi","")).strip()) if p.get("doi") else ""
                if doi_url:
                    st.link_button("Open DOI resolver", doi_url)
                browser_key = "browser_access_" + __import__("hashlib").sha256(str(p.get("doi") or p.get("url") or title).encode()).hexdigest()[:16]
                if st.button("Check browser accessibility", key=browser_key):
                    try:
                        from sycophancy_search.browser_compatibility import browser_engine_check
                        import asyncio
                        target = doi_url or safe_external_url(p.get("url"))
                        if not target:
                            raise ValueError("No safe HTTPS DOI or publication URL is available for browser testing.")
                        allowed_hosts = {__import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(target).hostname}
                        allowed_hosts.discard(None)
                        publisher_url = safe_external_url(p.get("url"))
                        if publisher_url:
                            allowed_hosts.add(__import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(publisher_url).hostname)
                        browser_rows = {}
                        for engine_name in ("chromium", "firefox", "webkit"):
                            report = asyncio.run(browser_engine_check(engine_name, [target], allowed_hosts, workers=1, timeout_ms=12000))
                            browser_rows[engine_name] = report
                        st.session_state[browser_key + "_results"] = browser_rows
                    except Exception as browser_exc:
                        st.session_state[browser_key + "_error"] = type(browser_exc).__name__
                browser_rows = st.session_state.get(browser_key + "_results") or {}
                if browser_rows:
                    for engine_name, label in (("chromium","Chrome / Chromium"),("firefox","Firefox"),("webkit","Safari engine / WebKit")):
                        report = browser_rows.get(engine_name) or {}
                        entries = report.get("results") or []
                        nav = (entries[0].get("navigation") or {}) if entries else {}
                        state = "YES" if nav.get("state") == "loaded" else ("NO" if nav.get("state") == "failed" else "NOT TESTED")
                        st.write(f"{label}: {state} · {report.get('availability') or nav.get('error','')}")
                        tested_url = nav.get("final_url") or doi_url or safe_external_url(p.get("url"))
                        if tested_url:
                            st.markdown(f"[Open tested DOI / publication link]({tested_url})")
                    st.caption("WebKit is a Safari-engine proxy, not native Safari. Native Safari must be tested on macOS; browser unavailability is not a failed DOI.")
                if st.session_state.get(browser_key + "_error"):
                    st.caption("Browser test unavailable: " + st.session_state[browser_key + "_error"])
                st.write(p.get("explanation",""))
                causal_claims=p.get("causal_propositions") or []
                if causal_claims:
                    st.markdown("**Causal relationship evidence (abstract-only)**")
                    st.caption("Each displayed quotation is traceable to the supplied abstract. Relationship labels remain model-assisted interpretations and require researcher review.")
                    for claim in causal_claims:
                        with st.expander(
                            f"{claim.get('relationship_type','unclassified')}: "
                            f"{claim.get('cause','?')} → {claim.get('effect','?')}"
                        ):
                            st.write(claim.get("normalized_text") or claim.get("proposition") or "")
                            st.write("Exact source quotation:", claim.get("exact_quote",""))
                            st.write("Evidence tier (extractor label, not a quality score):", claim.get("evidence_tier","unassessed"))
                            st.write("Gatekeeper status:", claim.get("gatekeeper_status","pending_or_not_run"))
                            assessment=claim.get("gatekeeper_assessment") or {}
                            if assessment.get("reasoning"):
                                st.write("Gatekeeper reasoning:", assessment["reasoning"])
                            if claim.get("gatekeeper_error"):
                                st.warning("Gatekeeper review did not complete: "+str(claim["gatekeeper_error"]))
                            st.write("Directional query alignment:", p.get("causal_alignment_status","not_assessed"))
                            if claim.get("caveats"):
                                st.write("Caveats:", claim["caveats"])
                elif p.get("causal_extraction_context") == "ABSTRACT_ONLY":
                    st.caption("No quote-validated structured causal proposition was extracted from this abstract; no causal-direction boost was applied.")
                safe_url=safe_external_url(p.get("url"))
                if safe_url: st.link_button("Open source record",safe_url)
                with st.popover("🔖 Save to deliverable"):
                    pid=st.session_state.get("active_project")
                    deliverable=st.selectbox("Organise this paper under",DELIVERABLES,key="save_deliverable_"+str(p.get("doi") or title)[:60])
                    if st.button("Save paper",key="save_"+str(p.get("doi") or title)[:90],disabled=not pid):
                        item={k:p.get(k) for k in ["title","doi","url","year","abstract","authors","venue","relevance_score","relevance_band","sources","tags","access_level","access_status","license_status","source_access","integrity_audit","evidence_completeness_status","methodological_assessment_status","discovery_assessment_basis","discovery_assessment_confidence","causal_propositions","causal_global_anchor","causal_gatekeeper_summary","causal_extraction_status","causal_extraction_context","causal_alignment_status","causal_alignment_score"]}
                        item["deliverables"]=[deliverable]
                        saved_project=STORE.save_item(pid, {**item, "causal_propositions": p.get("causal_propositions"), "causal_global_anchor": p.get("causal_global_anchor"), "causal_gatekeeper_summary": p.get("causal_gatekeeper_summary"), "causal_extraction_status": p.get("causal_extraction_status"), "causal_extraction_context": p.get("causal_extraction_context")})
                        saved_item=next((x for x in saved_project.get("saved_items",[]) if
                                         str(x.get("doi") or x.get("url") or x.get("title") or "").casefold()==
                                         str(p.get("doi") or p.get("url") or title or "").casefold()),None)
                        if saved_item:
                            STORE.assign_item_deliverable(pid,saved_item["id"],deliverable)
                        st.success("Saved and organised under "+deliverable+".")
        with st.expander("Save this search and its IASR / PRI context",expanded=True):
            pid=project_picker()
            if st.button("Save search to project",type="primary",disabled=not pid):
                STORE.add_search(pid,st.session_state.get("last_query",""),result,pri=pri,iasr=st.session_state.last_iasr)
                st.success("Search, results, PRI recommendations and available IASR output saved to the project.")
        st.download_button("Export results JSON",json.dumps(result,ensure_ascii=False,indent=2,default=str),file_name="research-results.json",mime="application/json")
        with st.expander("Phase 1 benchmark — compare another research tool",expanded=False):
            current_rows=[{"title":p.get("title",""),"doi":p.get("doi","")} for p in result.get("top_results",[])]
            def csv_bytes(rows):
                buf=io.StringIO(); w=csv.DictWriter(buf,fieldnames=list(rows[0].keys()) if rows else ["title","doi"]); w.writeheader(); w.writerows(rows); return buf.getvalue().encode()
            st.download_button("Download this search for comparison",csv_bytes(current_rows),file_name="workspace_results.csv",mime="text/csv")
            gold_template=[{"title":"Paste exact paper title","doi":"10.xxxx/example","label":2,"reviewer_note":"Why directly relevant"},{"title":"Adjacent example","doi":"","label":1,"reviewer_note":"Related but not direct"},{"title":"Irrelevant example","doi":"","label":0,"reviewer_note":"Reason for exclusion"}]
            st.download_button("Download gold-label template",csv_bytes(gold_template),file_name="gold_labels_template.csv",mime="text/csv")
            st.caption("Use one frozen research question and the same time cutoff for every tool. Label 2 = directly relevant, 1 = adjacent, 0 = irrelevant. Have reviewers label results without seeing which tool produced them.")
            competitor_file=file_uploader("Competitor results CSV (title, DOI)",type=["csv"],key="competitor_csv")
            gold_file=file_uploader("Human-labelled gold CSV (title, DOI, label)",type=["csv"],key="gold_csv")
            if competitor_file and gold_file:
                try:
                    comp=list(csv.DictReader(io.StringIO(competitor_file.getvalue().decode("utf-8-sig"))))
                    gold=list(csv.DictReader(io.StringIO(gold_file.getvalue().decode("utf-8-sig"))))
                    ours_metrics=evaluate_benchmark(current_rows,gold)
                    competitor_metrics=evaluate_benchmark(comp,gold)
                    st.markdown("**Precision@k / Recall@k / nDCG@k**")
                    st.dataframe([{ "Tool":"This workspace",**ours_metrics["metrics"][k]} for k in ("10","20","50")]+[{ "Tool":"Uploaded competitor",**competitor_metrics["metrics"][k]} for k in ("10","20","50")],use_container_width=True,hide_index=True)
                    st.caption("Recall is limited to the manually labelled pool. Unlabelled returned records are unjudged, not irrelevant. This is a Phase 1 comparison only; it is not an independent gold-standard certification.")
                except Exception as e: st.error(f"Could not evaluate benchmark files: {type(e).__name__}: {e}")


    st.divider()
    with st.expander("Paper extraction & evidence workspace", expanded=False):
        st.caption("Upload a paper you are authorised to use. Native text extraction runs first; OCR is only attempted for scanned pages when optional OCR dependencies are installed.")
        uploaded_pdf = file_uploader("Upload research paper PDF", type=["pdf"], key="paper_pdf_upload")
        if uploaded_pdf is not None:
            if st.button("Extract paper text", key="extract_uploaded_paper"):
                try:
                    import tempfile
                    from sycophancy_search.fast_pdf_extraction import extract_pdf, to_evidence_chunks
                    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                        tmp.write(uploaded_pdf.getvalue())
                        temp_path = tmp.name
                    try:
                        extracted = extract_pdf(temp_path, ocr_if_needed=True,
                                                cache_dir=STORE.root.parent/"extraction_cache")
                    finally:
                        # Do not leave a copy of the user's PDF in the system temp directory.
                        Path(temp_path).unlink(missing_ok=True)
                    if not extracted.get("page_count"):
                        # A damaged file can "extract" as zero pages; never present that as success.
                        raise ValueError("The file contains no readable PDF pages.")
                    st.session_state["paper_extraction"] = extracted
                    st.session_state["paper_evidence_chunks"] = to_evidence_chunks(extracted)
                    st.success(f"Extracted {extracted['characters_extracted']:,} characters from {extracted['page_count']} pages in {extracted['elapsed_seconds']:.2f}s.")
                except Exception as exc:
                    st.error(f"Extraction failed: {type(exc).__name__}: {exc}")
            extracted = st.session_state.get("paper_extraction")
            if extracted:
                m1,m2,m3 = st.columns(3)
                m1.metric("Pages", extracted["page_count"])
                m2.metric("Characters", f"{extracted['characters_extracted']:,}")
                m3.metric("OCR pages", len(extracted["ocr_pages"]))
                if extracted["ocr_errors"]:
                    st.warning("Some pages could not be OCR-processed. Install optional OCR dependencies and the Tesseract executable to enable scanned-page extraction.")
                    st.write(extracted["ocr_errors"])
                st.download_button("Download extracted text", extracted["full_text"],
                                   file_name="extracted-paper.txt", mime="text/plain")
                with st.expander("Preview extracted text"):
                    st.text(extracted["full_text"][:12000])
                extracted_tables = [(page.get("page"), table) for page in extracted.get("pages", []) for table in page.get("tables", [])]
                if extracted_tables:
                    with st.expander(f"Detected tables ({len(extracted_tables)})"):
                        for table_index, (page_number, table) in enumerate(extracted_tables):
                            st.caption(f"Page {page_number} · {table.get('row_count')} rows · {table.get('column_count')} columns")
                            st.dataframe(table.get("rows", []), use_container_width=True, hide_index=True)
                st.caption("Page-level evidence chunks are prepared for scientific evidence analysis.")
                uploaded_pdf_doi = st.text_input(
                    "Paper DOI (required for causal-review eligibility)",
                    key=f"causal_pdf_doi_{str(extracted.get('file_sha256') or 'upload')[:24]}",
                    help=("Enter the DOI identifying this uploaded paper. This is uploader-supplied metadata, "
                          "not external DOI verification; independent reviewers must confirm it matches the PDF."),
                )

                # Causal extraction is a separate, provenance-checked pass. It never
                # upgrades a paper to causal proof and persists only accepted, quoted claims.
                # Defined outside the button branch: Streamlit reruns the script on every
                # interaction, and the assurance section below needs the same paper ID that
                # extraction used to derive evidence IDs for ID-less pages.
                causal_paper_id = str(extracted.get("file_sha256") or extracted.get("file_name") or "uploaded-paper")
                if st.button("Extract causal propositions with AI", key="extract_causal_propositions"):
                    try:
                        causal_client = OpenAICompatibleClient()
                        causal_result = extract_causal_propositions(
                            causal_client, extracted.get("pages", []),
                            causal_paper_id,
                            model_name=getattr(causal_client, "model", None),
                        )
                        causal_result = adjudicate_causal_propositions(
                            causal_client, causal_result, extracted.get("pages", []), paper_id=causal_paper_id
                        )
                        # Bind every extracted claim to the DOI supplied for this PDF.
                        # The DOI remains uploader-supplied and must be independently checked by reviewers.
                        for causal_claim in causal_result.get("causal_propositions", []):
                            if isinstance(causal_claim, dict):
                                causal_claim["doi"] = uploaded_pdf_doi.strip()
                        st.session_state["causal_ingestion_result"] = causal_result
                        st.session_state["causal_ingestion_source_sha256"] = extracted.get("file_sha256")
                    except Exception as exc:
                        st.error(f"Causal proposition extraction unavailable: {type(exc).__name__}: {exc}")
                causal_result = st.session_state.get("causal_ingestion_result")
                if causal_result and st.session_state.get("causal_ingestion_source_sha256") == extracted.get("file_sha256"):
                    st.markdown("#### Causal proposition extraction")
                    st.caption("Exact-quote validation establishes provenance to the extracted page text; it does not establish that the causal interpretation is scientifically correct.")
                    a, b, d, e = st.columns(4)
                    a.metric("Quote-validated claims", len(causal_result.get("causal_propositions", [])))
                    b.metric("Rejected extraction claims", len(causal_result.get("rejected_claims", [])))
                    gatekeeper_summary = causal_result.get("gatekeeper_summary", {})
                    d.metric("Gatekeeper reviewed", gatekeeper_summary.get("processed", 0))
                    e.metric("Pending / failed", gatekeeper_summary.get("failed_or_pending", 0))
                    st.caption(f"Source pages supplied: {causal_result.get('source_page_count', 0)}")
                    # Same evidence-ID derivation as extraction/Gatekeeper, so every claim's
                    # evidence_id resolves to the exact page it was quote-validated against.
                    assurance_pages = [{
                        **page,
                        "source_sha256": hashlib.sha256(page["text"].encode("utf-8")).hexdigest(),
                        "section": page.get("section") or "unknown",
                        "doi": uploaded_pdf_doi.strip(),
                    } for page in assign_source_evidence_ids(extracted.get("pages", []), causal_paper_id)]
                    full_text_available = (
                        len(assurance_pages) == int(extracted.get("page_count") or 0)
                        and not extracted.get("ocr_errors")
                    )
                    causal_assurance = assess_causal_claims(
                        causal_result.get("causal_propositions", []), assurance_pages,
                        full_text_available=full_text_available,
                        analysis_scope="full_text" if full_text_available else "partial_text",
                    )
                    st.markdown("#### Deterministic scientific assurance policy")
                    st.caption("This checks provenance and eligibility only. A positive result means eligible for human scientific review, not scientifically validated. Full-text availability does not mean a human has reviewed the full paper.")
                    st.write(f"Eligible for human review: {causal_assurance['eligible_for_human_review']} · Abstained: {causal_assurance['abstained']}")
                    if causal_assurance.get("claims"):
                        st.dataframe([{
                            "Proposition": row["proposition_id"],
                            "Decision": row["policy"]["decision"],
                            "Policy status": row["policy"]["status"],
                            "Provenance": row["provenance"]["reason"],
                            "Reasons": "; ".join(row["policy"]["reasons"]),
                        } for row in causal_assurance["claims"]], use_container_width=True, hide_index=True)
                    st.session_state["causal_assurance_policy"] = causal_assurance
                    causal_graph = causal_result.get("causal_graph") or {}
                    if causal_graph:
                        graph_nodes = causal_graph.get("nodes", [])
                        graph_edges = causal_graph.get("edges", [])
                        causal_edges = [edge for edge in graph_edges if edge.get("edge_class") == "causal"]
                        non_causal_edges = [edge for edge in graph_edges if edge.get("edge_class") == "non_causal"]
                        st.markdown("#### Evidence-linked causal graph")
                        gm1, gm2, gm3, gm4 = st.columns(4)
                        gm1.metric("Entities", len(graph_nodes))
                        gm2.metric("Causal edges", len(causal_edges))
                        gm3.metric("Non-causal edges", len(non_causal_edges))
                        gm4.metric("Rejected claims", len(causal_graph.get("rejected_claims", [])))
                        st.caption("Graph is a provenance-preserving projection of reviewed propositions, not causal discovery. Association/null/hypothesis edges are kept separate and excluded from default causal traversal.")
                        if graph_edges:
                            st.dataframe([{
                                "Cause": next((n.get("label") for n in graph_nodes if n.get("id") == edge.get("source")), ""),
                                "Relationship": edge.get("relationship_type"),
                                "Effect": next((n.get("label") for n in graph_nodes if n.get("id") == edge.get("target")), ""),
                                "Paper": edge.get("paper_id"), "Evidence ID": edge.get("evidence_id"),
                                "Page": edge.get("page"), "Exact quote": edge.get("exact_quote"),
                            } for edge in graph_edges], use_container_width=True, hide_index=True)
                        from sycophancy_search.causal_graph import find_causal_paths
                        gp1, gp2, gp3 = st.columns([2, 2, 1])
                        graph_start = gp1.text_input("Graph path: starting entity", key="causal_graph_start")
                        graph_end = gp2.text_input("Target entity", key="causal_graph_end")
                        graph_hops = gp3.number_input("Max hops", min_value=1, max_value=8, value=3, step=1, key="causal_graph_hops")
                        if st.button("Find evidence paths", key="find_causal_graph_paths", disabled=not (graph_start.strip() and graph_end.strip())):
                            try:
                                paths = find_causal_paths(causal_graph, graph_start, graph_end, max_hops=int(graph_hops))
                                st.session_state["causal_graph_paths"] = paths
                            except Exception as graph_exc:
                                st.error(f"Causal graph query failed: {type(graph_exc).__name__}: {graph_exc}")
                        if st.session_state.get("causal_graph_paths") is not None:
                            st.write(f"Evidence paths found: {len(st.session_state['causal_graph_paths'])}")
                            for path_index, path in enumerate(st.session_state["causal_graph_paths"], 1):
                                with st.expander(f"Path {path_index} · {path['hop_count']} hops"):
                                    for edge in path["edges"]:
                                        st.write(f"{edge['paper_id']} · {edge['evidence_id']} · {edge['relationship_type']}")
                                        st.info(edge["exact_quote"])
                    if causal_result.get("causal_propositions"):
                        for proposition in causal_result["causal_propositions"]:
                            with st.expander(proposition.get("normalized_text") or "Validated proposition"):
                                st.write("Relationship:", proposition.get("relationship_type"))
                                st.write("Evidence tier (extractor/Gatekeeper label; not a quality score):", proposition.get("evidence_tier"))
                                st.write(f"Source: page {proposition.get('page')} · {proposition.get('section')}")
                                st.write("Gatekeeper status:", proposition.get("gatekeeper_status", "pending_or_not_run"))
                                gatekeeper_assessment = proposition.get("gatekeeper_assessment") or {}
                                if gatekeeper_assessment.get("reasoning"):
                                    st.write("Gatekeeper reasoning:", gatekeeper_assessment["reasoning"])
                                if proposition.get("gatekeeper_error"):
                                    st.warning("Gatekeeper review did not complete: " + str(proposition["gatekeeper_error"]))
                                st.info(proposition.get("exact_quote", ""))
                                if proposition.get("caveats"):
                                    st.write("Caveats:", proposition["caveats"])
                    if causal_result.get("rejected_claims"):
                        with st.expander("Rejected claims and reasons"):
                            st.json(causal_result["rejected_claims"])
                    st.caption("Unknown Global Anchor fields remain unknown. Gatekeeper review is model-assisted and is not independent expert validation.")
                    causal_pid = project_picker("Save causal propositions to project")
                    if st.button("Save causal extraction", key="save_causal_extraction", disabled=not causal_pid):
                        try:
                            project = STORE.get_project(causal_pid)
                            digest = extracted.get("file_sha256")
                            source_document = next((a for a in project.get("artifacts", [])
                                if a.get("type") == "source_document"
                                and (a.get("payload") or {}).get("sha256") == digest), None)
                            duplicate = next((a for a in project.get("artifacts", [])
                                if a.get("type") == "causal_evidence_extraction"
                                and (a.get("payload") or {}).get("source_sha256") == digest
                                and (a.get("payload") or {}).get("extraction_version") == "causal-proposition-v1"), None)
                            payload = {
                                **causal_result,
                                "source_sha256": digest,
                                "source_document_artifact_id": source_document.get("id") if source_document else None,
                                "extraction_version": "causal-proposition-v1",
                                "review_status": "not_reviewed",
                                "scientific_validation_status": "not_independently_validated",
                            }
                            if duplicate:
                                STORE.update_artifact(causal_pid, duplicate["id"], payload,
                                    event_type="causal_extraction_refreshed")
                                st.success("Existing causal extraction updated with a preserved prior revision.")
                            else:
                                STORE.add_artifact(causal_pid, "causal_evidence_extraction",
                                    uploaded_pdf.name, payload, source_refs=[digest] if digest else [])
                                st.success("Causal propositions and provenance saved to the project.")
                        except Exception as exc:
                            st.error(f"Could not save causal extraction: {type(exc).__name__}: {exc}")
                with st.expander("Save source PDF and extraction to a project"):
                    document_pid = project_picker("Save source document to project")
                    if st.button("Save PDF, extracted text and evidence chunks", key="persist_source_document", disabled=not document_pid):
                        try:
                            content_digest = __import__("hashlib").sha256(uploaded_pdf.getvalue()).hexdigest()
                            existing_doc = next((a for a in STORE.get_project(document_pid).get("artifacts", [])
                                if a.get("type") == "source_document" and (a.get("payload") or {}).get("sha256") == content_digest), None)
                            if existing_doc:
                                # A repeated click (or re-save of identical bytes) must not
                                # create a second source-document record for the project.
                                st.session_state["saved_document_artifact_id"] = existing_doc["id"]
                                st.session_state["saved_document_project_id"] = document_pid
                                st.info("This PDF is already saved to the selected project. No duplicate record was created.")
                            else:
                                doc_artifact = STORE.save_document(document_pid, uploaded_pdf.name, uploaded_pdf.getvalue(),
                                    extracted, st.session_state.get("paper_evidence_chunks", []))
                                st.session_state["saved_document_artifact_id"] = doc_artifact["id"]
                                st.session_state["saved_document_project_id"] = document_pid
                                st.success("PDF, page-level extraction and evidence chunks saved with a content hash.")
                        except Exception as exc:
                            st.error(f"Could not save source document: {type(exc).__name__}: {exc}")
                figure_pages_input = st.text_input("Figure analysis page numbers (comma separated; blank = all)", key="figure_pages")
                if st.button("Analyse figures and charts with a vision model", key="extract_pdf_figures"):
                    try:
                        import tempfile, os
                        client = OpenAICompatibleClient()
                        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                            tmp.write(uploaded_pdf.getvalue()); figure_pdf_path = tmp.name
                        try:
                            selected_pages = [int(x.strip()) for x in figure_pages_input.split(",") if x.strip()] if figure_pages_input.strip() else None
                            st.session_state["pdf_figure_analysis"] = extract_pdf_figures(client, figure_pdf_path, pages=selected_pages)
                        finally:
                            os.unlink(figure_pdf_path)
                    except Exception as exc:
                        st.error(f"Figure analysis unavailable: {type(exc).__name__}: {exc}. The configured model must support image input.")
                figure_analysis = st.session_state.get("pdf_figure_analysis")
                if figure_analysis:
                    st.caption(figure_analysis.get("warning", ""))
                    st.write("Figures extracted:", len(figure_analysis.get("figures", [])))
                    for figure in figure_analysis.get("figures", []):
                        with st.expander(f"Page {figure.get('page')} · {figure.get('figure_label')} · {figure.get('visual_type')}"):
                            st.json(figure)
                    st.download_button("Download figure analysis JSON", json.dumps(figure_analysis, ensure_ascii=False, indent=2),
                        file_name="pdf-figure-analysis.json", mime="application/json")
                    figure_pid = project_picker("Save figure analysis to project")
                    if st.button("Save figure analysis", key="save_pdf_figure_analysis", disabled=not figure_pid):
                        STORE.add_artifact(figure_pid, "pdf_figure_analysis", uploaded_pdf.name, figure_analysis,
                            source_refs=[st.session_state.get("paper_extraction", {}).get("file_sha256", "")])
                        st.success("Figure analysis saved with source PDF hash and page references.")
                if st.button("Extract claims, methods and study variables with AI", key="extract_scientific_claims"):
                    try:
                        client = OpenAICompatibleClient()
                        chunks = st.session_state.get("paper_evidence_chunks", [])
                        st.session_state["scientific_extraction"] = extract_scientific_evidence(client, chunks)
                        st.success("Extraction completed. Review every quoted passage before using it.")
                    except Exception as exc:
                        st.error(f"Scientific extraction unavailable: {type(exc).__name__}: {exc}")
                scientific = st.session_state.get("scientific_extraction")
                if scientific:
                    st.markdown("#### Extracted scientific evidence")
                    st.caption(scientific.get("warning", ""))
                    st.write("Study descriptors")
                    st.json(scientific.get("study", {}))
                    st.write(f"Claims with validated source quotes: {len(scientific.get('claims', []))}")
                    for claim in scientific.get("claims", []):
                        with st.expander(claim.get("statement", "Extracted claim")):
                            st.write("Type:", claim.get("claim_type"))
                            for ev in claim.get("evidence", []):
                                st.write(f"Page {ev.get('page')} · {ev.get('evidence_id')}")
                                st.info(ev.get("quote", ""))
                    st.download_button("Download evidence extraction JSON", json.dumps(scientific, ensure_ascii=False, indent=2), file_name="scientific-evidence-extraction.json", mime="application/json")
                    with st.expander("Save and review scientific extraction"):
                        extraction_pid = project_picker("Save scientific extraction to project")
                        if st.button("Save scientific extraction", key="save_scientific_extraction", disabled=not extraction_pid):
                            saved = STORE.add_artifact(extraction_pid, "scientific_extraction", uploaded_pdf.name,
                                scientific, source_refs=[extracted.get("file_sha256", "")])
                            st.session_state["scientific_artifact_id"] = saved["id"]
                            st.session_state["scientific_artifact_project_id"] = extraction_pid
                            st.success("Scientific extraction saved. You can now record reviewer corrections below.")
                        correction_field = st.text_input("Field or claim to correct", key="scientific_correction_field")
                        correction_original = st.text_area("Current extracted value", key="scientific_correction_original")
                        correction_value = st.text_area("Reviewer-corrected value", key="scientific_correction_value")
                        correction_note = st.text_input("Reviewer note (optional)", key="scientific_correction_note")
                        if st.button("Record reviewer correction", key="record_scientific_correction"):
                            aid = st.session_state.get("scientific_artifact_id")
                            apid = st.session_state.get("scientific_artifact_project_id")
                            if not (aid and apid and correction_field.strip() and correction_value.strip()):
                                st.error("Save the extraction first and provide a field and corrected value.")
                            else:
                                STORE.add_review_correction(apid, aid, {"field": correction_field.strip(),
                                    "original": correction_original, "corrected": correction_value,
                                    "reviewer_note": correction_note})
                                st.success("Reviewer correction recorded with an immutable prior revision.")

elif page=="Research Facets":
    page_heading("Research Facets")
    st.caption("Search datasets, articles, journals, patents and primary sources together. Every provider reports its own status; a blocked or failed provider is never shown as zero results.")
    from sycophancy_search.facets import search as facet_search
    from sycophancy_search.facets.saved_map import import_items_to_map, result_row
    facet_labels = {"articles": "Articles", "datasets": "Datasets", "journals": "Journals",
                    "patents_ip": "Patents / IP", "primary_sources": "Verifiable primary sources"}
    with st.expander("Guided example investigation", expanded=False):
        st.markdown("1. **Ask a question.** For example: *Does a 12-week fasting programme change fasting glucose in adults?*\n"
                    "2. **Search the facets.** Each provider reports its own status; a blocked provider is shown as blocked, never as zero results.\n"
                    "3. **Bring your own data.** Under *Dataset upload*, upload a CSV or Parquet file, or load the bundled synthetic example.\n"
                    "4. **Validate it.** Infer a schema or paste one; the report lists failing columns and row numbers, never cell values.\n"
                    "5. **Link and cite.** Enter the exact DOI of the publication the data supplements (a *confirmed* link), then create a research note that cites the dataset where it is used.")
        if st.button("Use the example question", key="facet_example_question"):
            st.session_state["facet_query"] = "fasting programme fasting glucose adults"
            st.rerun()
        st.caption("The example dataset is synthetic and for learning the workflow only; it is not evidence.")
    facet_query = st.text_input("Research question or keywords", key="facet_query")
    chosen_facets = st.multiselect("Facets", list(facet_labels), default=list(facet_labels),
                                   format_func=lambda f: facet_labels[f], key="facet_choice")
    from sycophancy_search.facets.query_intent import interpret_query, provider_contribution
    facet_intent = interpret_query(facet_query)
    if facet_intent["explicit"] and (set(facet_intent["facets"]) != set(chosen_facets) or facet_intent["search_text"] != facet_intent["query"]):
        st.caption("This looks like a request for " + ", ".join(facet_labels[f].lower() for f in facet_intent["facets"])
                   + " (" + "; ".join(dict.fromkeys(f"{x['cue']}: {x['reason']}" for x in facet_intent["signals"])) + ").")
        def apply_facet_suggestion(facets=facet_intent["facets"], text=facet_intent["search_text"]):
            st.session_state["facet_choice"] = facets; st.session_state["facet_query"] = text
        st.button("Search only these", key="facet_apply_suggestion", on_click=apply_facet_suggestion,
                  help="Selects these facets and searches for: " + facet_intent["search_text"])
    facet_per_provider = st.slider("Results per provider", 5, 50, 10, key="facet_per_provider")
    if st.button("Search facets", type="primary", key="facet_search_submit"):
        if not facet_query.strip():
            st.warning("Enter a research question before searching.")
        elif not chosen_facets:
            st.warning("Choose at least one facet.")
        elif action_allowed("facet_search"):
            with st.spinner("Searching each provider"):
                st.session_state["facet_result"] = facet_search.run_facet_search(
                    facet_query, chosen_facets, per_provider=facet_per_provider)
    from sycophancy_search.ui_panels.visual_panel import render_visual_patent_search
    render_visual_patent_search(uploader=file_uploader)
    facet_result = st.session_state.get("facet_result")
    from sycophancy_search.ui_panels.provider_status import render_provider_status
    facet_registry = {f: list(p) for f, p in facet_search.FACET_PROVIDERS.items()}
    if not facet_result:
        st.info("No search yet. Enter a research question and press Search facets; every provider will then report "
                "whether it was searched, found nothing, or could not be reached.")
    if facet_result:
        render_provider_status(st, facet_result["provider_diagnostics"], role=UI_ROLE, facet_labels=facet_labels,
                               registry=facet_registry, selected_facets=facet_result.get("facets"))
        for f, state in facet_result["facet_status"].items():
            if state == "unavailable":
                st.warning(f"{facet_labels.get(f, f)}: no provider could be searched. See the status table for why.")
            elif state == "partially_available":
                st.info(f"{facet_labels.get(f, f)}: some providers could not be searched, so results may be incomplete.")
        with st.expander("What each provider added"):
            st.caption("Records kept after removing duplicates. A dash means the provider could not be searched, which is not the same as zero results.")
            st.dataframe([{"facet": facet_labels.get(c["facet"], c["facet"]), "provider": c["provider"],
                           **{k: "–" if c[k] is None else str(c[k]) for k in ("returned", "kept", "duplicates_of_other_records")}}
                          for c in provider_contribution(facet_result)], use_container_width=True, hide_index=True)
        main_results = facet_result["results"]
        st.subheader(f"Results ({len(main_results)})")
        if facet_result["duplicates_merged"]:
            st.caption(f"{len(facet_result['duplicates_merged'])} duplicate record(s) merged on an exact identifier.")
        if not main_results:
            st.info("No results from the providers that could be searched.")
        selected_items, selected_ranked = [], []
        for ranked in main_results:
            row = result_row(ranked)
            with st.container(border=True):
                left, right = st.columns([5, 1])
                with left:
                    st.markdown(f"**{row['rank']}. {row['title']}**")
                    st.caption(f"{facet_labels.get(row['facet'], row['facet'])} · {row['provider']} · {row['record_type']} · "
                               f"access: {row['access']} · licence: {row['licence']} · verification: {row['verification']}")
                    st.caption(f"Identifiers: {row['identifiers']}")
                    st.caption(row["why"])
                with right:
                    if st.checkbox("Select", key="facet_pick_" + row["record_id"]):
                        selected_items.append(ranked["item"]); selected_ranked.append(ranked)
        if facet_result["restricted_results"]:
            with st.expander(f"Restricted or embargoed records ({len(facet_result['restricted_results'])})"):
                st.caption("These records are listed for completeness. Their full text is not openly available, and nothing here bypasses access controls.")
                for ranked in facet_result["restricted_results"]:
                    row = result_row(ranked)
                    st.write(f"• {row['title']} · {row['provider']} · {row['access']}")
        st.subheader("Add selected results to a Saved Map")
        pid = st.session_state.active_project
        if not pid:
            st.info("Create or choose a project in the sidebar to save results to a map.")
        else:
            facet_map_store = ResearchMapStore(STORE.root/"research_maps"/pid)
            facet_map_service = ResearchMapService(facet_map_store)
            facet_maps = facet_map_store.list_maps()
            facet_map_labels = {f"{x['title']} · {x['node_count']} nodes": x["id"] for x in facet_maps}
            facet_destination = st.selectbox("Destination", ["Create a new map"] + list(facet_map_labels),
                                             key="facet_map_destination")
            if st.button(f"Add {len(selected_items)} selected to map", key="facet_import_submit",
                         disabled=not selected_items):
                try:
                    report = import_items_to_map(facet_map_service, facet_map_store, selected_items,
                        map_id=None if facet_destination == "Create a new map" else facet_map_labels[facet_destination])
                    st.session_state["active_research_map_id"] = report["map_id"]
                    st.success(f"Added {report['added']} record(s) to the map"
                               + (f"; {report['skipped']} already on it were skipped." if report["skipped"] else "."))
                except Exception as exc:
                    st.error(f"Could not add results to the map: {type(exc).__name__}: {exc}")
        from sycophancy_search.ui_panels.collections_panel import render_save_results
        render_save_results(STORE.root, st.session_state.active_project, selected_ranked,
                            query=facet_result["query"], can_edit=can("project.write"))
    from sycophancy_search.ui_panels.dataset_panel import render_dataset_upload_panel
    render_dataset_upload_panel(STORE.root, st.session_state.active_project, uploader=file_uploader)

elif page=="Saved Papers":
    st.title("Saved Papers")
    st.caption("Your central research library. Browse, annotate, ask questions and write with your saved evidence.")
    pid = st.session_state.get("active_project")
    if not pid:
        pid = project_picker("Project")
    if not pid:
        st.info("Create or select a project to see its saved papers.")
    else:
        project = STORE.get_project(pid)
        saved_items = list(project.get("saved_items", []))
        st.caption(f"{project.get('name', 'Project')} · {len(saved_items)} saved paper(s)")
        # ── Top-level view tabs: library vs evidence assistant ──
        saved_papers_view = st.tabs(["Library", "Evidence assistant"])
        # ══════════════════════════════════════════════════════════
        # Tab 1: Library — browse, filter, annotate, analyse papers
        # ══════════════════════════════════════════════════════════
        with saved_papers_view[0]:
            _sp_filter_cols = st.columns([2, 1])
            deliverable_filter = _sp_filter_cols[0].selectbox(
                "Filter by deliverable",
                ["All papers"] + list(DELIVERABLES),
                key="saved_papers_deliverable_filter",
            )
            _sp_sort = _sp_filter_cols[1].selectbox("Sort by", ["Title", "Year (newest)", "Year (oldest)"], key="saved_papers_sort")
            visible_items = [
                item for item in saved_items
                if deliverable_filter == "All papers" or deliverable_filter in (item.get("deliverables") or [])
            ]
            if _sp_sort == "Year (newest)":
                visible_items = sorted(visible_items, key=lambda x: str(x.get("year") or "0"), reverse=True)
            elif _sp_sort == "Year (oldest)":
                visible_items = sorted(visible_items, key=lambda x: str(x.get("year") or "9999"))
            if not visible_items:
                st.info("No papers are saved in this view yet.")
            for item in visible_items:
                item_id = item.get("id")
                title = item.get("title") or "Untitled paper"
                selected = st.session_state.get("selected_saved_paper_id") == item_id
                with st.container(border=True):
                    st.markdown(f"**{title}**")
                    st.caption(f"{item.get('year') or 'Year unavailable'} · {item.get('venue') or 'Source unavailable'} · {item.get('doi') or 'DOI unavailable'}")
                    access = item.get("access_status") or item.get("access_level") or "access not recorded"
                    st.caption("Access: " + str(access) + " · Deliverables: " + (", ".join(item.get("deliverables") or []) or "Not assigned"))
                    with st.expander("Paper details and analysis", expanded=selected):
                        if item.get("abstract"):
                            st.write(item["abstract"])
                        if item.get("authors"):
                            st.caption("Authors: " + str(item.get("authors")))
                        if item.get("url"):
                            safe_url = safe_external_url(item.get("url"))
                            if safe_url:
                                st.link_button("Open source record", safe_url)
                        if item.get("doi"):
                            st.link_button("Open DOI", "https://doi.org/" + str(item["doi"]).removeprefix("https://doi.org/"))
                        analysis_refs = {str(item_id or ""), str(item.get("doi") or ""), str(item.get("url") or ""), str(item.get("title") or "")}
                        linked_artifacts = []
                        for artifact in project.get("artifacts", []):
                            payload = artifact.get("payload") or {}
                            refs = {str(x) for x in artifact.get("source_refs", [])}
                            payload_refs = {str(payload.get(key) or "") for key in ("paper_id", "saved_item_id", "doi", "source_doi", "url", "title")}
                            if (analysis_refs - {""}) & (refs | payload_refs):
                                linked_artifacts.append(artifact)
                        analysis_tabs = st.tabs(["Evidence & claims", "Causal analysis", "Quality & integrity", "Notes", "Review history"])
                        with analysis_tabs[0]:
                            if item.get("evidence_completeness_status"):
                                st.write("Evidence completeness: " + str(item["evidence_completeness_status"]))
                            evidence_rows = [a for a in linked_artifacts if a.get("type") in layout.EVIDENCE_TYPES]
                            if evidence_rows:
                                for artifact in evidence_rows:
                                    st.markdown("**" + str(artifact.get("title") or artifact.get("type")) + "**")
                                    st.json(artifact.get("payload") or {}, expanded=False)
                            else:
                                st.caption("No linked evidence-extraction artifact has been saved for this paper yet.")
                        with analysis_tabs[1]:
                            propositions = item.get("causal_propositions") or []
                            if propositions:
                                for proposition in propositions:
                                    with st.expander(str(proposition.get("cause") or "Causal proposition") + " → " + str(proposition.get("effect") or "")):
                                        st.write(proposition.get("normalized_text") or proposition.get("proposition") or "")
                                        st.write("Source quotation: " + str(proposition.get("exact_quote") or "Not supplied"))
                                        st.write("Gatekeeper: " + str(proposition.get("gatekeeper_status") or "not recorded"))
                            causal_rows = [a for a in linked_artifacts if a.get("type") == "causal_evidence_extraction"]
                            for artifact in causal_rows:
                                st.markdown("**" + str(artifact.get("title") or "Causal extraction") + "**")
                                st.json(artifact.get("payload") or {}, expanded=False)
                            if not propositions and not causal_rows:
                                st.caption("No linked causal analysis has been saved for this paper yet.")
                        with analysis_tabs[2]:
                            quality_rows = [a for a in linked_artifacts if a.get("type") in layout.QUALITY_TYPES or a.get("type") in {"dataset_provenance_manifest", "publication_currency_check"}]
                            if item.get("methodological_assessment_status"):
                                st.write("Methodological assessment: " + str(item["methodological_assessment_status"]))
                            if item.get("integrity_audit"):
                                st.markdown("**Publication identity and integrity**")
                                st.json(item["integrity_audit"], expanded=False)
                            for artifact in quality_rows:
                                st.markdown("**" + str(artifact.get("title") or artifact.get("type")) + "**")
                                st.json(artifact.get("payload") or {}, expanded=False)
                            if not quality_rows and not item.get("integrity_audit") and not item.get("methodological_assessment_status"):
                                st.caption("No linked quality or integrity assessment has been saved for this paper yet.")
                        # ── Notes tab (moved from manuscript left panel) ──
                        with analysis_tabs[3]:
                            _sp_note_key = f"saved_paper_note_{item_id}"
                            _sp_existing_note = st.session_state.get(_sp_note_key, "")
                            _sp_new_note = st.text_area(
                                "Your notes on this paper",
                                value=_sp_existing_note,
                                key=f"saved_paper_note_input_{item_id}",
                                height=150,
                                placeholder="Add observations, key findings, questions or ideas about this paper."
                            )
                            if _sp_new_note != _sp_existing_note:
                                st.session_state[_sp_note_key] = _sp_new_note
                            # Quick causal propositions in the notes context
                            _sp_props = item.get("causal_propositions") or []
                            if _sp_props:
                                st.divider()
                                st.caption(f"{len(_sp_props)} causal proposition(s) for quick reference")
                                for _sp_prop in _sp_props[:5]:
                                    st.write(f"• {_sp_prop.get('cause','')} → {_sp_prop.get('effect','')}")
                            if item.get("evidence_completeness_status"):
                                st.caption(f"Evidence status: {item['evidence_completeness_status']}")
                        with analysis_tabs[4]:
                            if linked_artifacts:
                                for artifact in sorted(linked_artifacts, key=lambda x: str(x.get("created_at", "")), reverse=True):
                                    st.caption(f"{artifact.get('created_at', 'Date unavailable')} · {artifact.get('type', 'analysis')} · {artifact.get('title', 'Untitled')}")
                            else:
                                st.caption("Analysis history will appear here as paper-linked records are saved.")
                        action_cols = st.columns(4)
                        if action_cols[0].button("Extract & examine", key="saved_extract_" + str(item_id)):
                            st.session_state["selected_saved_paper_id"] = item_id
                            st.session_state["page"] = "Evidence Lab"
                            st.rerun()
                        if action_cols[1].button("Research quality", key="saved_quality_" + str(item_id)):
                            st.session_state["selected_saved_paper_id"] = item_id
                            st.session_state["page"] = "Scientific Assurance"
                            st.rerun()
                        if action_cols[2].button("Write with this paper", key="saved_write_" + str(item_id)):
                            st.session_state["write_selected_paper"] = item_id
                            st.session_state["page"] = "Write"
                            st.rerun()
                        with action_cols[3].popover("Assign deliverable"):
                            deliverable = st.selectbox("Deliverable", DELIVERABLES, key="saved_assign_" + str(item_id))
                            if st.button("Assign", key="saved_assign_submit_" + str(item_id)):
                                STORE.assign_item_deliverable(pid, item_id, deliverable)
                                st.success("Paper assigned.")
                                st.rerun()
        # ══════════════════════════════════════════════════════════
        # Tab 2: Evidence assistant (moved from manuscript right panel)
        # ══════════════════════════════════════════════════════════
        with saved_papers_view[1]:
            st.caption("Ask questions about your saved papers and evidence. Responses are generated interpretations, not source text.")
            _sp_qa_history_key = f"saved_papers_qa_history_{pid}"
            if _sp_qa_history_key not in st.session_state:
                st.session_state[_sp_qa_history_key] = []
            _sp_qa_question = st.text_input("Ask about your evidence", key=f"saved_papers_qa_input_{pid}", placeholder="What does the evidence say about…")
            if _sp_qa_question and st.button("Ask", key=f"saved_papers_qa_submit_{pid}"):
                try:
                    client = OpenAICompatibleClient()
                    _sp_context_papers = "\n".join(
                        f"- {x.get('title','Untitled')} ({x.get('year','')}) DOI:{x.get('doi','none')}: {(x.get('abstract') or '')[:200]}"
                        for x in saved_items[:20]
                    )
                    _sp_qa_prompt = f"The user asks about their saved research evidence. Papers:\n{_sp_context_papers}\n\nQuestion: {_sp_qa_question}\n\nAnswer concisely based only on what the saved papers contain. If the papers do not address this, say so. Do not invent findings."
                    _sp_qa_resp = client.chat([{"role": "user", "content": _sp_qa_prompt}])
                    _sp_qa_answer = _sp_qa_resp.get("content") or str(_sp_qa_resp)
                    st.session_state[_sp_qa_history_key].append({"q": _sp_qa_question, "a": _sp_qa_answer})
                except Exception as exc:
                    st.session_state[_sp_qa_history_key].append({"q": _sp_qa_question, "a": f"Evidence assistant unavailable: {type(exc).__name__}"})
                st.rerun()
            for _sp_qa in reversed(st.session_state.get(_sp_qa_history_key, [])):
                with st.container(border=True):
                    st.markdown(f"**Q:** {_sp_qa['q']}")
                    st.write(_sp_qa["a"])
            # Cross-paper evidence summary
            st.divider()
            st.markdown("#### Evidence overview")
            inventory = layout.evidence_inventory(project)
            if inventory:
                reviewed = sum(1 for r in inventory if r["reviewed"])
                st.caption(f"{len(inventory)} evidence records; {reviewed} reviewed.")
                st.dataframe([{"Record": r["title"], "Kind": r["type"].replace("_", " "), "Status": r["review_status"]} for r in inventory], use_container_width=True, hide_index=True)
            else:
                st.caption("No evidence saved yet.")
        # ── Project-level sections (outside tabs) ──
        with st.expander("Project-level quality overview", expanded=False):
            quality_artifacts = [a for a in project.get("artifacts", []) if a.get("type") in layout.QUALITY_TYPES]
            st.write(f"{len(quality_artifacts)} saved quality / reproducibility record(s).")
            for artifact in quality_artifacts:
                st.markdown("**" + str(artifact.get("title") or artifact.get("type")) + "**")
                st.json(artifact.get("payload") or {}, expanded=False)
        with st.expander("Project-level systematic reviews", expanded=False):
            review_artifacts = [a for a in project.get("artifacts", []) if a.get("type") in layout.REVIEW_TYPES]
            st.write(f"{len(review_artifacts)} systematic-review record(s).")
            if st.button("Open Systematic Reviews", key="saved_open_systematic_reviews"):
                st.session_state["page"] = "Systematic Review"
                st.rerun()

elif page=="Access & Evidence":
    page_heading("Access & Evidence")
    st.caption("Resolve lawful full-text locations, distinguish metadata from full-text access, and analyse large PDF collections with page-level coverage.")
    access_tab, batch_tab = st.tabs(["Paper access resolver", "Multi-document evidence extraction"])
    with access_tab:
        st.markdown("#### Identify what we have actually accessed")
        access_title = st.text_input("Paper title", key="access_title")
        access_doi = st.text_input("DOI (optional if title supplied)", key="access_doi")
        access_abstract = st.text_area("Known abstract (optional)", key="access_abstract")
        access_email = st.text_input("Email for optional Unpaywall DOI lookup", key="access_email", help="Optional. Used only for the DOI-specific Unpaywall API. No credentials are stored.")
        if st.button("Resolve paper access", type="primary", disabled=not (access_title.strip() or access_doi.strip())):
            try:
                with st.spinner("Checking OpenAlex, Crossref and Europe PMC metadata..."):
                    st.session_state["access_resolution"] = resolve_paper_access({"title":access_title,"doi":access_doi,"abstract":access_abstract}, email=access_email.strip() or None)
            except Exception as exc: st.error(f"Access resolution failed: {type(exc).__name__}: {exc}")
        resolved = st.session_state.get("access_resolution")
        if resolved:
            st.subheader(resolved["access_status"].replace("_", " "))
            st.info(resolved["access_status_explanation"])
            with st.expander("Resolution details", expanded=False):
                st.json({"paper":resolved["paper"], "metadata_sources":resolved["metadata_sources"], "locations":resolved["locations"], "errors":resolved["errors"], "analysis_policy":resolved["analysis_policy"]})
            for idx, location in enumerate(resolved.get("locations", [])):
                target=safe_external_url(location.get("pdf_url") or location.get("landing_page_url"))
                if target: st.link_button(f"Open lawful access location {idx+1} · {location.get('host') or 'Repository'}", target)
            st.warning("A provider-listed location is not proof that the PDF was downloaded, read completely, or is licensed for redistribution. Publisher authentication is never bypassed.")
            st.download_button("Download access report", json.dumps(resolved,ensure_ascii=False,indent=2), file_name="paper-access-report.json", mime="application/json")
    with batch_tab:
        st.markdown("#### Map each PDF independently, then consolidate evidence")
        st.caption("This workflow extracts each file separately, records page-level coverage and returns exact candidate passages. It does not claim exhaustive semantic recall or infer scientific contradictions automatically.")
        batch_pdfs = file_uploader("Upload research PDFs", type=["pdf"], accept_multiple_files=True, key="hierarchical_pdfs")
        batch_query = st.text_area("What should be found across these documents?", key="hierarchical_query", placeholder="Example: every reported change in the CEO's position on Product Y")
        batch_ocr = st.checkbox("Attempt OCR on sparse scanned pages", value=True, key="hierarchical_ocr")
        batch_project = project_picker("Persist collection and evidence in project")
        if st.button("Analyse document collection", type="primary", disabled=not (batch_pdfs and batch_query.strip())):
            import tempfile, os
            paths=[]
            try:
                with st.spinner(f"Mapping {len(batch_pdfs)} documents independently..."):
                    uploaded_bytes = []
                    for upload in batch_pdfs:
                        content = upload.getvalue()
                        uploaded_bytes.append(content)
                        fd, path = tempfile.mkstemp(suffix=".pdf")
                        with os.fdopen(fd,"wb") as handle: handle.write(content)
                        paths.append(path)
                    mapped_result = map_reduce_documents(paths, batch_query.strip(), ocr_if_needed=batch_ocr, cache_dir=Path("data/pdf_cache"))
                    st.session_state["hierarchical_result"] = mapped_result
                    st.session_state["hierarchical_upload_bytes"] = uploaded_bytes
                    if batch_project:
                        document_artifacts = []
                        for upload, content, doc in zip(batch_pdfs, uploaded_bytes, mapped_result["documents"]):
                            extraction_record = {"page_count": doc["page_count"], "characters_extracted": doc["characters_extracted"],
                                "pages": doc["pages"], "full_text": "\n\n".join(page.get("text", "") for page in doc["pages"]),
                                "ocr_pages": [page["page"] for page in doc["pages"] if page.get("method") == "ocr"],
                                "ocr_errors": doc["extraction_warnings"]}
                            saved = STORE.save_document(batch_project, upload.name, content, extraction_record, doc["evidence_chunks"])
                            document_artifacts.append({"artifact_id": saved["id"], "file_name": upload.name, "sha256": doc["sha256"]})
                        report_payload = {**mapped_result, "persisted_documents": document_artifacts,
                            "review_status": "not_reviewed", "created_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()}
                        saved_report = STORE.add_artifact(batch_project, "multi_document_evidence_report", batch_query.strip(), report_payload,
                            source_refs=[x["sha256"] for x in document_artifacts])
                        st.session_state["hierarchical_saved_report_id"] = saved_report["id"]
                        st.success(f"Saved {len(document_artifacts)} source PDFs and the evidence report to the selected project.")
            except Exception as exc: st.error(f"Document analysis failed: {type(exc).__name__}: {exc}")
            finally:
                for path in paths:
                    try: os.unlink(path)
                    except OSError: pass
        mapped = st.session_state.get("hierarchical_result")
        if mapped:
            summary=mapped["summary"]; a,b,c=st.columns(3)
            a.metric("Documents",mapped["documents_processed"]); b.metric("Candidate passages",summary["candidate_passages"]); c.metric("Page extraction coverage",f"{summary['overall_page_coverage']:.1%}")
            st.dataframe([{"Document":d["document"],"Pages":d["page_count"],"Readable":d["readable_page_count"],"Coverage":d["page_coverage"],"Candidates":len(d["candidate_passages"]),"Unreadable pages":d["unreadable_pages"]} for d in mapped["documents"]],use_container_width=True,hide_index=True)
            for doc in mapped["documents"]:
                with st.expander(f"{doc['document']} · {len(doc['candidate_passages'])} candidate passages"):
                    for item in doc["candidate_passages"]:
                        st.markdown(f"**Page {item['page']} · {item['evidence_id']}**")
                        st.write(item["quote"])
                        st.caption("Matched terms: " + ", ".join(item["matched_terms"]))
            saved_report_id = st.session_state.get("hierarchical_saved_report_id")
            if saved_report_id:
                st.caption("Evidence report and source PDFs have been saved to the project workspace.")
            st.warning("Coverage measures readable page extraction, not complete semantic recall. Review the original PDF and every quotation before using it as evidence.")
            if st.button("Generate evidence-grounded synthesis with configured AI model", key="hierarchical_model_synthesis", disabled=not mapped.get("evidence_register")):
                try:
                    client=OpenAICompatibleClient()
                    st.session_state["hierarchical_synthesis"] = synthesize_evidence_with_model(client,mapped)
                except Exception as exc: st.error(f"Evidence synthesis unavailable: {type(exc).__name__}: {exc}")
            if st.session_state.get("hierarchical_synthesis"):
                st.write("Evidence-grounded observations")
                st.json(st.session_state["hierarchical_synthesis"])
            st.download_button("Download evidence register and coverage report", json.dumps(mapped,ensure_ascii=False,indent=2), file_name="hierarchical-evidence-report.json", mime="application/json")

elif page=="Evidence Lab":
    page_heading("Evidence Lab")
    st.caption("Extract source-linked study evidence, assess a research claim, and investigate differences between two studies.")
    st.warning("AI outputs are research aids. Verify every quoted passage and interpretation against the original PDF before citing or publishing.")
    # Shared project context: PDFs already saved to the active project (for example from
    # Find & Collect Sources or New Research) can be used here without uploading them again.
    lab_project=active_project_record()
    lab_saved_docs=layout.source_documents(lab_project) if lab_project else []
    chosen_saved_docs=[]
    if lab_saved_docs:
        saved_labels={f"{d['file_name']} · {d['page_count']} pages":d["artifact_id"] for d in lab_saved_docs}
        picked=st.multiselect(f"Use PDFs already saved in {lab_project['name']}",list(saved_labels),key="evidence_lab_saved_documents",
            help="These PDFs are read from the project, checked against the checksum recorded when they were saved, and extracted the same way as an upload.")
        chosen_saved_docs=[saved_labels[x] for x in picked]
    elif lab_project:
        st.caption(f"No PDFs saved in {lab_project['name']} yet. Save PDFs in Find & Collect Sources to reuse them here, or upload them below.")
    multi_files=file_uploader("Study PDFs (upload two or more)",type=["pdf"],accept_multiple_files=True,key="evidence_study_corpus")
    corpus_size=len(multi_files or [])+len(chosen_saved_docs)
    if st.button("Extract study corpus",type="primary",disabled=corpus_size<2):
        try:
            import tempfile
            from sycophancy_search.fast_pdf_extraction import extract_pdf,to_evidence_chunks
            client=OpenAICompatibleClient()
            extracted=[]
            corpus_sources=[(uploaded.name,uploaded.getvalue()) for uploaded in (multi_files or [])]
            for artifact_id in chosen_saved_docs:
                corpus_sources.append(STORE.read_document_bytes(lab_project["id"],artifact_id))
            for source_name,source_bytes in corpus_sources:
                with tempfile.NamedTemporaryFile(suffix=".pdf",delete=False) as tmp:
                    tmp.write(source_bytes); path=tmp.name
                try:
                    data=extract_pdf(path,ocr_if_needed=True,cache_dir=STORE.root.parent/"extraction_cache")
                finally:
                    Path(path).unlink(missing_ok=True)
                data["file_name"]=source_name
                chunks=to_evidence_chunks(data)
                science=extract_scientific_evidence(client,chunks)
                extracted.append({"file_name":data["file_name"],"file_sha256":data.get("file_sha256"),
                                  "chunks":chunks,"extraction":science})
            st.session_state["evidence_lab_studies"]=extracted
            st.session_state.pop("evidence_lab_study_synthesis",None)
            st.session_state.pop("evidence_lab_contradiction",None)
            st.success(f"Processed {len(extracted)} study documents. Review descriptors and claims before synthesis.")
        except Exception as exc:
            st.error(f"Study corpus extraction failed: {type(exc).__name__}: {exc}")
    studies=st.session_state.get("evidence_lab_studies",[])
    if len(studies)>=2:
        st.markdown(f"#### Extracted study corpus · {len(studies)} documents")
        for index,study in enumerate(studies):
            with st.expander(f"Study {index+1}: {study['file_name']}",expanded=False):
                st.json(study["extraction"].get("study",{}))
                for claim in study["extraction"].get("claims",[]):
                    st.markdown("**"+claim.get("statement","Extracted claim")+"**")
                    for ev in claim.get("evidence",[]):
                        st.info(f"Page {ev.get('page')}: {ev.get('quote')}")
        if len(studies)==2 and st.button("Investigate why these two study findings differ"):
            try:
                client=OpenAICompatibleClient()
                result=explain_study_disagreement(client,studies[0]["extraction"].get("study",{}),studies[1]["extraction"].get("study",{}),studies[0]["chunks"],studies[1]["chunks"])
                st.session_state["evidence_lab_contradiction"]=result
            except Exception as exc:
                st.error(f"Contradiction investigation failed: {type(exc).__name__}: {exc}")

        st.markdown("#### Study-level synthesis (reviewer-confirmed)")
        st.caption("Study descriptors are quote-validated, but result direction is not inferred. Confirm each direction and cohort identity. Unknown cohort identity is not treated as independent.")
        question_type=st.selectbox("Review question type",["intervention_effect","other / not an intervention-effect question"],key="study_appraisal_question_type")
        reviewer_rows=[]
        alignment_profiles=[]
        for index,study in enumerate(studies):
            label=f"Study {index+1}"
            extraction=study["extraction"]
            with st.expander(f"Reviewer assessment: {label} · {study['file_name']}",expanded=True):
                appraisal=recommend_risk_of_bias_framework(
                    (extraction.get("study") or {}).get("design"),
                    question_type="intervention_effect" if question_type=="intervention_effect" else "other")
                if appraisal.get("framework"):
                    st.info(f"Suggested appraisal framework: {appraisal['framework']} ({appraisal.get('variant','')}). {appraisal['reason']} [Guidance]({appraisal['guidance_url']})")
                else:
                    st.warning("No appraisal framework selected: "+appraisal["reason"])
                study_id=st.text_input(label+" study identity",value=study["file_name"].rsplit(".",1)[0][:60],key=f"study_synthesis_id_{index}",
                    help="A stable identifier for this study. Defaults to the file name. The internal content hash is preserved in the evidence record.")
                cohort_id=st.text_input(label+" cohort identifier",value="unknown",help="Use the same identifier only when the papers report overlapping/shared participants or the same cohort.",key=f"study_synthesis_cohort_{index}")
                study_meta=extraction.get("study") or {}
                estimand=st.text_input(label+" estimand",value=str(study_meta.get("estimand") or "unknown"),key=f"study_estimand_{index}")
                population=st.text_input(label+" population",value=str(study_meta.get("population") or "unknown"),key=f"study_population_{index}")
                exposure=st.text_input(label+" exposure / intervention",value=str(study_meta.get("intervention") or study_meta.get("exposure") or "unknown"),key=f"study_exposure_{index}")
                comparator=st.text_input(label+" comparator",value=str(study_meta.get("comparator") or "unknown"),key=f"study_comparator_{index}")
                outcome=st.text_input(label+" outcome",value=str(study_meta.get("outcomes") or study_meta.get("outcome") or "unknown"),key=f"study_outcome_{index}")
                outcome_measurement=st.text_input(label+" outcome measurement",value=str(study_meta.get("measurement") or "unknown"),key=f"study_outcome_measurement_{index}")
                timeframe=st.text_input(label+" timeframe",value=str(study_meta.get("timeframe") or "unknown"),key=f"study_timeframe_{index}")
                analysis_method=st.text_input(label+" analysis method",value=str(study_meta.get("analysis_method") or "unknown"),key=f"study_analysis_method_{index}")
                alignment_profiles.append({
                    "estimand": estimand, "population": population, "exposure": exposure,
                    "comparator": comparator, "outcome": outcome,
                    "outcome_measurement": outcome_measurement,
                    "timeframe": timeframe, "analysis_method": analysis_method, "cohort_id": cohort_id,
                })
                direction=st.selectbox(label+" finding direction",["unknown","positive","negative","null","mixed"],key=f"study_synthesis_direction_{index}")
                default_finding=" | ".join(x.get("statement","") for x in extraction.get("claims",[]) if x.get("statement"))
                finding_text=st.text_area(label+" finding statement",value=default_finding,key=f"study_synthesis_finding_{index}",height=100)
                try:
                    reviewer_rows.append(study_finding_from_extraction(
                        extraction,study_id=study_id,direction=direction,
                        finding=finding_text,cohort_id=cohort_id))
                except ValueError as exc:
                    st.warning(f"{label} is excluded until a validated finding is available: {exc}")
        if len(alignment_profiles) >= 2:
            st.markdown("#### Estimand-level study alignment")
            alignment_rows=[]
            for left_index in range(len(alignment_profiles)):
                for right_index in range(left_index+1,len(alignment_profiles)):
                    alignment=align_study_contexts(alignment_profiles[left_index],alignment_profiles[right_index])
                    alignment_rows.append({
                        "Study A": studies[left_index]["file_name"],
                        "Study B": studies[right_index]["file_name"],
                        "Alignment": alignment["status"],
                        "Shared cohort": alignment["independence_status"],
                        "Unknown fields": ", ".join(alignment["unknown_fields"]),
                        "Differences": "; ".join(x["field"] for x in alignment["differences"]),
                    })
            st.dataframe(alignment_rows,use_container_width=True,hide_index=True)
            st.caption("A direct comparison requires aligned estimands and adequate context. Distinct cohort IDs do not prove sample independence; missing fields prevent a confident comparability claim.")
        if st.button("Run conservative study-level synthesis",key="run_study_level_synthesis",disabled=len(reviewer_rows)<2):
            try:
                st.session_state["evidence_lab_study_synthesis"]=synthesize_study_findings(reviewer_rows)
            except Exception as exc:
                st.error(f"Study-level synthesis failed: {type(exc).__name__}: {exc}")
        synthesis=st.session_state.get("evidence_lab_study_synthesis")
        if synthesis:
            st.write("Study count:",synthesis.get("study_count")," · Input records:",synthesis.get("input_record_count"))
            st.dataframe(synthesis.get("pairwise_comparisons",[]),use_container_width=True,hide_index=True)
            if synthesis.get("within_study_assessments"):
                st.warning("Within-study disagreement or identity conflicts require source review.")
                st.json(synthesis["within_study_assessments"])
            st.warning("This is conservative deterministic triage, not a meta-analysis or scientific verdict. Distinct cohort identifiers do not prove zero participant overlap. Unknown cohort identity is not treated as confirmed independence.")
            st.download_button("Download study-level synthesis",json.dumps(synthesis,ensure_ascii=False,indent=2),file_name="study-level-synthesis.json",mime="application/json")
            synthesis_pid=project_picker("Save study-level synthesis to project")
            if st.button("Save study-level synthesis",key="save_study_level_synthesis",disabled=not synthesis_pid):
                STORE.add_artifact(synthesis_pid,"study_level_synthesis","Conservative study-level synthesis",synthesis,
                    source_refs=[x.get("file_name") for x in studies])
                st.success("Study-level synthesis saved with its explicit limitations.")
        investigation=st.session_state.get("evidence_lab_contradiction")
        if investigation and len(studies)==2:
            st.markdown("#### Evidence-linked investigation")
            st.write(investigation.get("overall_assessment"))
            st.caption(investigation.get("warning",""))
            for h in investigation.get("hypotheses",[]):
                with st.expander(h.get("factor","Potential explanation")):
                    st.write(h.get("explanation")); st.write("Study A evidence IDs:",", ".join(h.get("evidence_a_ids",[]))); st.write("Study B evidence IDs:",", ".join(h.get("evidence_b_ids",[])))
            st.write("Unresolved questions",investigation.get("unresolved_questions",[]))
            st.download_button("Download contradiction investigation",json.dumps(investigation,ensure_ascii=False,indent=2),file_name="contradiction-investigation.json",mime="application/json")
            save_pid=project_picker("Save contradiction investigation to project")
            if st.button("Save investigation",key="save_contradiction_artifact",disabled=not save_pid):
                STORE.add_artifact(save_pid,"contradiction_investigation","Study disagreement investigation",investigation,
                    source_refs=[x.get("file_name") for x in studies])
                st.success("Investigation and its evidence references saved to the project.")
    st.divider()
    with st.expander("Use an imported evidence bundle"):
        imported_bundles = []
        for bundle_project in STORE.list_projects():
            for bundle_artifact in bundle_project.get("artifacts", []):
                if bundle_artifact.get("type") == "imported_evidence_bundle":
                    imported_bundles.append((bundle_project, bundle_artifact))
        if imported_bundles:
            bundle_options = {
                f"{project['name']} · {artifact.get('title', 'Evidence bundle')} · {artifact.get('id', '')[-6:]}":
                    (project, artifact)
                for project, artifact in imported_bundles
            }
            selected_bundle_label = st.selectbox(
                "Imported evidence bundle",
                list(bundle_options),
                key="claim_imported_bundle_select",
            )
            if st.button("Load selected bundle passages", key="load_imported_evidence_bundle"):
                try:
                    from sycophancy_search.evidence_bundle import export_evidence_bundle
                    bundle_project, bundle_artifact = bundle_options[selected_bundle_label]
                    payload = bundle_artifact.get("payload") or {}
                    reconstructed = export_evidence_bundle(
                        payload.get("records", []),
                        context=payload.get("context") or {},
                    )
                    if reconstructed["content_sha256"] != payload.get("content_sha256"):
                        raise ValueError("Stored evidence bundle digest no longer matches its records.")
                    st.session_state["claim_evidence_json"] = json.dumps(
                        reconstructed["records"], ensure_ascii=False, indent=2, allow_nan=False
                    )
                    st.success(
                        f"Loaded {len(reconstructed['records'])} integrity-checked passages "
                        f"from {bundle_project['name']}."
                    )
                except Exception as exc:
                    st.error(f"Could not load imported evidence: {type(exc).__name__}: {exc}")
        else:
            st.info("Import a verified evidence bundle from Projects before loading passages here.")
    st.subheader("Assess a claim against supplied paper passages")
    claim=st.text_area("Research claim",placeholder="Enter a specific, falsifiable claim")
    evidence_json=st.text_area("Evidence passages as JSON",key="claim_evidence_json",placeholder='[{"evidence_id":"E1","paper_id":"P1","title":"Paper title","page":4,"text":"Verbatim passage from the paper."}]',height=130)
    if st.button("Assess claim",disabled=not (claim.strip() and evidence_json.strip())):
        try:
            rows=json.loads(evidence_json)
            if not isinstance(rows,list): raise ValueError("Evidence JSON must be a list of passage objects.")
            try:
                verifier=OpenAICompatibleVerifier()
            except ValueError:
                # FR-07: without a configured verifier, abstain with candidate
                # retrieval only rather than failing the assessment outright.
                verifier=None
            result=EvidenceIntelligence(verifier=verifier).assess_claim(claim,rows,top_k=max(1,min(8,len(rows))))
            st.session_state["claim_assessment"]=result
        except Exception as exc: st.error(f"Claim assessment failed: {type(exc).__name__}: {exc}")
    assessment=st.session_state.get("claim_assessment")
    if assessment:
        st.write("Verdict:",assessment.get("verdict")); st.write("Confidence:",assessment.get("confidence")); st.write("Evidence IDs:",assessment.get("evidence_ids",[])); st.caption(assessment.get("warning",""))
        st.json(assessment.get("relations",[]))
        st.download_button("Download claim assessment",json.dumps(assessment,ensure_ascii=False,indent=2),file_name="claim-assessment.json",mime="application/json")
        save_claim_pid=project_picker("Save claim assessment to project")
        if st.button("Save claim assessment",key="save_claim_assessment",disabled=not save_claim_pid):
            STORE.add_artifact(save_claim_pid,"claim_assessment",assessment.get("claim","Claim assessment"),assessment,
                source_refs=assessment.get("evidence_ids",[]))
            st.success("Claim assessment saved to the project.")
    with st.expander("Atomic claim check (deterministic checks, local verifier)"):
        local_verifier,local_status=local_verifier_status()
        verifier_note = (f"Local verifier: {'available' if local_status['status']=='configured' else 'not available'}." if UI_ROLE==TESTER else
                         f"Local verifier: {local_status['status']} (loopback only, set SYCO_LOCAL_VERIFIER_URL and SYCO_LOCAL_VERIFIER_MODEL).")
        st.caption("Splits the claim into parts and runs quote, number, population, comparator, causal-language and polarity checks first; their restrictions always win. "
                   f"{verifier_note} Without a verifier every part stays Unverified.")
        if st.button("Run atomic claim check",key="run_checked_claim",disabled=not (claim.strip() and evidence_json.strip())):
            try:
                rows=json.loads(evidence_json)
                if not isinstance(rows,list): raise ValueError("Evidence JSON must be a list of passage objects.")
                st.session_state["checked_claim"]=verify_claim_checked(claim,rows,verifier=local_verifier)
            except Exception as exc: st.error(f"Atomic claim check failed: {type(exc).__name__}: {exc}")
        checked=st.session_state.get("checked_claim")
        if checked:
            st.write("Outcome:",checked["outcome_label"]); st.caption(checked["explanation"])
            st.dataframe([{"part":p["text"],"outcome":p["outcome_label"],"reasons":", ".join(p["reasons"])} for p in checked["atomic_claims"]],use_container_width=True,hide_index=True)
            st.json(checked,expanded=False)
        st.markdown("#### Read a claim in its paper's context")
        st.caption("Paste the paper text and one sentence from it. The reading uses the stated design, comparator, uncertainty and analysis status, and abstains when they are missing. It is a rule-based aid, not expert review.")
        context_text=st.text_area("Paper text (abstract or full text)",key="context_paper_text",height=160)
        context_claim=st.text_input("Exact sentence from the paper",key="context_claim")
        if st.button("Read claim in context",key="context_read_submit"):
            if not context_text.strip() or not context_claim.strip(): st.warning("Enter the paper text and one sentence from it.")
            else: st.session_state["context_reading"]=interpret_record_claim({"title":"Pasted text","full_text":context_text},context_claim)
        reading=st.session_state.get("context_reading")
        if reading:
            st.write("Reading:",reading["classification"].replace("_"," ")+(" (abstained)" if reading["abstained"] else ""))
            for why in reading["abstention_reasons"]: st.warning(why)
            st.dataframe([{"side":side,"reason":r["detail"],"quote":" | ".join(x["quote"] for x in r["locators"])}
                for side,rows in (("for",reading["evidence_for"]),("against",reading["evidence_against"])) for r in rows],use_container_width=True,hide_index=True)
            if reading["missing_context"]: st.caption("Not found in the text: "+", ".join(x.replace("_"," ").replace(":",": ") for x in reading["missing_context"]))
            for step in reading["verification_requirements"]: st.write("• "+step)
            st.json(reading,expanded=False)

elif page=="Scientific Assurance":
    page_heading("Scientific Assurance")
    st.caption("Reproducibility, evidence integrity, independent reviewer adjudication and DOI-held-out scientific evaluation.")
    st.warning("Software checks and model Gatekeeper review are not independent scientific validation. Only real-paper cases adjudicated by qualified independent reviewers can support scientific accuracy claims.")

    with st.expander("1. Build a reproducibility manifest", expanded=True):
        last_result = st.session_state.get("last_result") or {}
        current_papers = last_result.get("papers", [])
        evidence_rows = []
        source_documents = []
        paper_extraction = st.session_state.get("paper_extraction") or {}
        if paper_extraction:
            source_documents.append({
                "file_name": paper_extraction.get("file_name"),
                "file_sha256": paper_extraction.get("file_sha256"),
                "access_scope": "uploaded_pdf_full_text_extraction",
            })
            for page in paper_extraction.get("pages", []):
                page_text = str(page.get("text") or "")
                if page_text:
                    evidence_rows.append({
                        "evidence_id": page.get("evidence_id") or f"page-{page.get('page')}",
                        "paper_id": paper_extraction.get("file_sha256") or paper_extraction.get("file_name"),
                        "text": page_text, "source_sha256": hashlib.sha256(page_text.encode("utf-8")).hexdigest(),
                        "page": page.get("page"), "section": page.get("section"),
                    })
        lab_studies = st.session_state.get("evidence_lab_studies", [])
        for study in lab_studies:
            source_documents.append({
                "file_name": study.get("file_name"), "file_sha256": study.get("file_sha256"),
                "access_scope": "uploaded_pdf_evidence_lab",
            })
            for chunk in study.get("chunks", []):
                evidence_rows.append({
                    "evidence_id": chunk.get("evidence_id") or chunk.get("chunk_id"),
                    "paper_id": study.get("file_sha256") or study.get("file_name"),
                    "text": chunk.get("text") or chunk.get("quote") or "",
                    "page": chunk.get("page"), "section": chunk.get("section"),
                })
        st.write(f"Current session inputs: {len(current_papers)} search records · {len(source_documents)} uploaded documents · {len(evidence_rows)} source passages.")
        if st.button("Create content-addressed manifest", key="create_scientific_manifest",
                     disabled=not (current_papers or source_documents)):
            try:
                manifest = build_reproducibility_manifest(
                    research_question=st.session_state.get("last_query") or "Uploaded-paper evidence review",
                    papers=current_papers, evidence_rows=evidence_rows,
                    source_documents=source_documents,
                    model={"provider": "configured OpenAI-compatible adapter",
                           "model": next((claim.get("extraction_model") for claim in
                               (st.session_state.get("causal_ingestion_result") or {}).get("causal_propositions", [])
                               if claim.get("extraction_model")), "not_recorded")},
                    prompts={"causal_extraction": CAUSAL_EXTRACTION_PROMPT,
                             "contextual_gatekeeper": GATEKEEPER_SYSTEM_PROMPT},
                    parameters={"source_passage_count": len(evidence_rows),
                                "paper_count": len(current_papers),
                                "analysis_mode": "uploaded_pdf_and_or_scholarly_search"},
                    software_versions={"python": sys.version.split()[0], "streamlit": st.__version__,
                                        "application": "Formidable Research Workspace"},
                    code_revision=os.environ.get("GITHUB_SHA"),
                )
                st.session_state["scientific_assurance_manifest"] = manifest
            except Exception as exc:
                st.error(f"Manifest generation failed: {type(exc).__name__}: {exc}")
        manifest = st.session_state.get("scientific_assurance_manifest")
        if manifest:
            check = verify_reproducibility_manifest(manifest)
            st.metric("Manifest SHA-256", manifest["manifest_sha256"])
            st.caption("Integrity verification: " + check["reason"])
            st.json({"schema_version": manifest["schema_version"],
                     "papers": len(manifest["papers"]), "source_documents": len(manifest["source_documents"]),
                     "evidence_passages": len(manifest["evidence"]),
                     "prompt_sha256": manifest["prompt_sha256"], "model": manifest["model"],
                     "code_revision": manifest["code_revision"]})
            st.download_button("Download reproducibility manifest",
                json.dumps(manifest, ensure_ascii=False, indent=2), file_name="formidable-reproducibility-manifest.json",
                mime="application/json")
            manifest_pid = project_picker("Save manifest to project")
            if st.button("Persist manifest in project", key="persist_scientific_manifest", disabled=not manifest_pid):
                STORE.add_artifact(manifest_pid, "scientific_reproducibility_manifest",
                                   "Scientific reproducibility manifest", manifest,
                                   source_refs=[x.get("identity") for x in manifest.get("source_documents", [])])
                st.success("Manifest saved as a project artifact.")

    with st.expander("2. Dataset source and transformation provenance", expanded=True):
        hierarchical_result = st.session_state.get("hierarchical_result") or {}
        hierarchical_bytes = st.session_state.get("hierarchical_upload_bytes") or []
        mapped_documents = hierarchical_result.get("documents", [])
        st.caption("Build a dataset-level lineage manifest from the multi-PDF collection already extracted in this session. Original source retrieval time and licensing remain unknown unless independently supplied; the app records upload/ingestion time separately.")
        if not mapped_documents or len(mapped_documents) != len(hierarchical_bytes):
            st.info("Analyse a multi-PDF collection in the document collection workflow first. Its uploaded bytes and page-level extraction results will appear here.")
        else:
            st.write(f"Current collection: {len(mapped_documents)} source PDFs.")
            if st.button("Build dataset provenance manifest", key="build_dataset_provenance"):
                try:
                    from datetime import datetime, timezone
                    ingested_at = datetime.now(timezone.utc).isoformat()
                    sources = []
                    records = []
                    total_pages = 0
                    for index, (doc, raw_bytes) in enumerate(zip(mapped_documents, hierarchical_bytes)):
                        source_hash = hashlib.sha256(raw_bytes).hexdigest()
                        source_id = "upload-" + source_hash
                        sources.append({
                            "source_id": source_id,
                            "origin_type": "user_upload",
                            "source_uri": None,
                            "retrieved_at": None,
                            "source_time_status": "unknown",
                            "ingested_at": ingested_at,
                            "retrieval_method": "streamlit_user_upload",
                            "provider": "user_supplied",
                            "file_name": str(doc.get("file_name") or f"uploaded-{index + 1}.pdf"),
                            "media_type": "application/pdf",
                            "sha256": source_hash,
                            "byte_size": len(raw_bytes),
                            "license_status": "not_assessed",
                            "access_scope": "user_uploaded_for_analysis",
                        })
                        pages = doc.get("pages", [])
                        total_pages += len(pages)
                        for page in pages:
                            page_text = str(page.get("text") or "")
                            if not page_text:
                                continue
                            page_hash = hashlib.sha256(page_text.encode("utf-8")).hexdigest()
                            page_number = page.get("page")
                            records.append({
                                "record_id": f"{source_hash}:page:{page_number}",
                                "source_id": source_id,
                                "source_locator": f"pdf_page:{page_number}",
                                "source_record_sha256": page_hash,
                                "record_sha256": page_hash,
                                "transformation_event_ids": ["pdf-extraction"],
                            })
                    dataset_payload = {
                        "sources": [{"source_id": row["source_id"], "sha256": row["sha256"]} for row in sources],
                        "records": records,
                    }
                    dataset_hash = hashlib.sha256(json.dumps(
                        dataset_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    ).encode("utf-8")).hexdigest()
                    parameters = {
                        "workflow": "hierarchical_multi_pdf_extraction",
                        "ocr_requested": bool(st.session_state.get("hierarchical_ocr", False)),
                        "page_record_policy": "nonempty_extracted_page_text",
                    }
                    parameters_hash = hashlib.sha256(json.dumps(
                        parameters, sort_keys=True, separators=(",", ":")
                    ).encode("utf-8")).hexdigest()
                    event = {
                        "event_id": "pdf-extraction",
                        "operation": "extract_pdf_pages_and_build_evidence_records",
                        "executed_at": ingested_at,
                        "code_revision": os.environ.get("GITHUB_SHA") or "not_recorded",
                        "input_sha256": [row["sha256"] for row in sources],
                        "output_sha256": dataset_hash,
                        "parameters_sha256": parameters_hash,
                        "records_in": total_pages,
                        "records_out": len(records),
                        "records_excluded": max(total_pages - len(records), 0),
                    }
                    dataset_manifest = build_dataset_provenance_manifest(
                        dataset_id="pdf-corpus-" + dataset_hash[:16],
                        dataset_name="Uploaded multi-PDF research corpus",
                        sources=sources,
                        transformations=[event],
                        records=records,
                        final_dataset_sha256=dataset_hash,
                        created_at=ingested_at,
                        metadata={"research_question": st.session_state.get("hierarchical_query") or "",
                                  "extraction_warnings": [
                                      warning for doc in mapped_documents
                                      for warning in (doc.get("extraction_warnings") or [])
                                  ]},
                    )
                    st.session_state["dataset_provenance_manifest"] = dataset_manifest
                except Exception as exc:
                    st.error(f"Dataset provenance manifest failed: {type(exc).__name__}: {exc}")
            dataset_manifest = st.session_state.get("dataset_provenance_manifest")
            if dataset_manifest:
                verification = verify_dataset_provenance_manifest(dataset_manifest)
                st.metric("Dataset manifest SHA-256", dataset_manifest["manifest_sha256"])
                st.caption("Manifest integrity: " + ("valid" if verification["valid"] else "invalid"))
                st.json({"sources": verification.get("source_count"),
                         "transformations": verification.get("transformation_count"),
                         "page_records": verification.get("record_count"),
                         "final_dataset_sha256": dataset_manifest["final_dataset_sha256"],
                         "limitations": dataset_manifest["limitations"]})
                st.download_button(
                    "Download dataset provenance manifest",
                    json.dumps(dataset_manifest, ensure_ascii=False, indent=2),
                    file_name="formidable-dataset-provenance.json",
                    mime="application/json",
                )
                dataset_pid = project_picker("Save dataset manifest to project")
                if st.button("Persist dataset manifest in project", key="persist_dataset_provenance",
                             disabled=not dataset_pid or not verification["valid"]):
                    STORE.add_artifact(
                        dataset_pid, "dataset_provenance_manifest",
                        "Dataset source and transformation provenance", dataset_manifest,
                        source_refs=[source["sha256"] for source in dataset_manifest["sources"]],
                    )
                    st.success("Dataset provenance manifest saved to the selected project.")

    with st.expander("3. DOI-held-out dataset split", expanded=False):
        st.caption("All records sharing a DOI are assigned to the same split. Records without DOI are excluded from this DOI-held-out evaluation.")
        split_json = st.text_area("Paper records as JSON", key="assurance_split_records",
            placeholder='[{"doi":"10.1000/example-a","title":"Paper A"},{"doi":"10.1000/example-b","title":"Paper B"}]', height=130)
        split_salt = st.text_input("Split salt / frozen protocol ID", value="formidable-doi-split-v1", key="assurance_split_salt")
        if st.button("Assign DOI-held-out splits", key="run_doi_split", disabled=not split_json.strip()):
            try:
                records = json.loads(split_json)
                if not isinstance(records, list):
                    raise ValueError("Input must be a JSON array of paper records.")
                st.session_state["assurance_doi_split"] = assign_doi_heldout_splits(records, salt=split_salt)
            except Exception as exc:
                st.error(f"DOI split failed: {type(exc).__name__}: {exc}")
        split = st.session_state.get("assurance_doi_split")
        if split:
            st.write("DOI leakage audit:", split["leakage_audit"])
            st.dataframe([{"DOI": doi, "Split": name} for doi, name in split["assignments"].items()],
                         use_container_width=True, hide_index=True)
            st.caption(f"Rejected records without DOI: {len(split['rejected_records'])}. Freeze the split salt and manifest before model tuning.")
            st.download_button("Download DOI split manifest", json.dumps(split, indent=2),
                               file_name="doi-heldout-split.json", mime="application/json")

    with st.expander("4. Independent reviewer adjudication", expanded=False):
        st.caption("Provide blinded labels from at least two distinct reviewers per case. Disagreements remain unresolved unless a third-reviewer adjudication is supplied.")
        review_json = st.text_area("Reviewer labels as JSON", key="assurance_reviewer_labels",
            placeholder='[{"case_id":"C1","reviewer_id":"R1","label":"association","qualified_expert":true,"independence_attested":true,"conflict_of_interest_declared":true},{"case_id":"C1","reviewer_id":"R2","label":"association","qualified_expert":true,"independence_attested":true,"conflict_of_interest_declared":true}]', height=130)
        adjudication_json = st.text_area("Third-reviewer adjudications (optional JSON object)", key="assurance_third_reviewer",
            placeholder='{"C2":{"label":"direct_causal","reviewer_id":"R3","qualified_expert":true,"independence_attested":true,"conflict_of_interest_declared":true}}', height=80)
        if st.button("Adjudicate reviewer labels", key="run_reviewer_adjudication", disabled=not review_json.strip()):
            try:
                reviews = json.loads(review_json)
                adjudications = json.loads(adjudication_json) if adjudication_json.strip() else {}
                if not isinstance(reviews, list) or not isinstance(adjudications, dict):
                    raise ValueError("Reviewer labels must be an array and third-reviewer decisions an object.")
                st.session_state["assurance_adjudication"] = adjudicate_reviewer_labels(reviews, adjudications=adjudications)
            except Exception as exc:
                st.error(f"Reviewer adjudication failed: {type(exc).__name__}: {exc}")
        adjudication = st.session_state.get("assurance_adjudication")
        if adjudication:
            st.metric("Adjudicated cases", len(adjudication["adjudicated"]))
            st.write("Reviewer agreement:", adjudication["reviewer_agreement"])
            if adjudication["unresolved"]:
                st.warning("Unresolved cases require adjudication.")
                st.json(adjudication["unresolved"])
            st.download_button("Download adjudication record", json.dumps(adjudication, indent=2),
                               file_name="independent-review-adjudication.json", mime="application/json")

    with st.expander("5. Evidence integrity profile", expanded=False):
        st.caption("Describe study design, sample-size context, effect precision, bibliometric context and post-publication status separately. No universal study-quality score is calculated.")
        profile_json = st.text_area("Study record as JSON", key="assurance_evidence_profile",
            placeholder='{"doi":"10.1000/example","study_design":"randomized_trial","sample_size_total":500,"sample_size_analysed":470,"effective_sample_size":470,"effect_estimate":0.72,"confidence_interval_lower":0.61,"confidence_interval_upper":0.85,"p_value":0.021,"h_index":42,"fwci":1.4,"retraction_status":"unknown"}', height=130)
        if st.button("Build evidence integrity profile", key="build_evidence_profile", disabled=not profile_json.strip()):
            try:
                profile_record = json.loads(profile_json)
                st.session_state["assurance_evidence_profile_result"] = build_evidence_integrity_profile(profile_record)
            except Exception as exc:
                st.error(f"Evidence profile failed: {type(exc).__name__}: {exc}")
        profile_result = st.session_state.get("assurance_evidence_profile_result")
        if profile_result:
            if not profile_result.get("valid"):
                st.error("Invalid study record; correct the reported fields before appraisal.")
            else:
                st.write("Profile status:", profile_result["status"])
                st.write("Recommended appraisal framework:", profile_result["recommended_appraisal_framework"] or "Manual selection required")
                st.json(profile_result)
                st.download_button("Download evidence integrity profile", json.dumps(profile_result, indent=2),
                    file_name="evidence-integrity-profile.json", mime="application/json")
        distribution_json = st.text_area("Corpus sample-size records as JSON (optional)", key="assurance_sample_distribution",
            placeholder='[{"sample_size_analysed":120},{"sample_size_analysed":850},{"sample_size_analysed":4300}]', height=80)
        if st.button("Summarize sample-size distribution", key="summarize_sample_distribution", disabled=not distribution_json.strip()):
            try:
                distribution_records = json.loads(distribution_json)
                if not isinstance(distribution_records, list):
                    raise ValueError("Input must be a JSON array.")
                st.session_state["assurance_sample_distribution_result"] = summarize_sample_size_distribution(distribution_records)
            except Exception as exc:
                st.error(f"Sample-size summary failed: {type(exc).__name__}: {exc}")
        distribution_result = st.session_state.get("assurance_sample_distribution_result")
        if distribution_result:
            st.json(distribution_result)

    with st.expander("6. Validate a domain-specific study appraisal", expanded=False):
        st.caption("Record design-specific, evidence-backed domain judgements. This validator deliberately does not calculate a universal study-quality score.")
        appraisal_json = st.text_area("Reviewer appraisal as JSON", key="assurance_study_appraisal",
            placeholder='{"reviewer_id":"R1","framework":"ROBINS-I","domains":{"confounding":{"risk":"serious","rationale":"Baseline imbalance remains","evidence_ids":["page-3"]}}}', height=130)
        if st.button("Validate study appraisal", key="validate_study_appraisal", disabled=not appraisal_json.strip()):
            try:
                appraisal = json.loads(appraisal_json)
                st.session_state["assurance_appraisal_result"] = validate_study_appraisal(appraisal)
            except Exception as exc:
                st.error(f"Appraisal validation failed: {type(exc).__name__}: {exc}")
        appraisal_result = st.session_state.get("assurance_appraisal_result")
        if appraisal_result:
            st.write("Valid:", appraisal_result["valid"])
            st.write("Errors:", appraisal_result["errors"])
            st.caption(appraisal_result.get("interpretation", ""))
            st.json(appraisal_result.get("domains", {}))
            st.download_button("Download validated appraisal", json.dumps(appraisal_result, indent=2),
                               file_name="study-appraisal-record.json", mime="application/json")

    with st.expander("7. Evaluate adjudicated scientific cases", expanded=False):
        st.caption("Metrics are computed only for cases explicitly marked adjudicated. Tag real adjudicated cases separately from synthetic software fixtures.")
        cases_json = st.text_area("Adjudicated benchmark cases as JSON", key="assurance_benchmark_cases",
            placeholder='[{"case_id":"C1","doi":"10.1000/example","gold_label":"association","predicted_label":"direct_causal","adjudication_status":"adjudicated","dataset_type":"real_adjudicated","evidence_id":"E1","exact_quote":"paste exact quote from this paper","source_sha256":"replace-with-64-hex-source-hash","page":4,"full_text_available":true,"confidence":0.85}]',
            height=150)
        split_manifest_json = st.text_area("Frozen DOI split manifest (required for held-out scientific test scope)", key="assurance_benchmark_split",
            placeholder='Paste the JSON downloaded from the DOI-held-out split step.', height=100)
        reviewer_record_json = st.text_area("Independent reviewer adjudication record (required for scientific acceptance)", key="assurance_benchmark_reviewers",
            placeholder='Paste the JSON downloaded from the independent reviewer adjudication step.', height=100)
        evidence_records_json = st.text_area("Source evidence records (required for citation/quote validation)", key="assurance_benchmark_evidence",
            placeholder='[{"evidence_id":"E1","doi":"10.1000/example","text":"paste the complete source passage containing the exact quote","source_sha256":"replace-with-64-hex-source-hash","page":4,"section":"results"}]', height=120)
        if st.button("Evaluate scientific benchmark", key="run_scientific_benchmark", disabled=not cases_json.strip()):
            try:
                cases = json.loads(cases_json)
                split_manifest = json.loads(split_manifest_json) if split_manifest_json.strip() else None
                reviewer_record = json.loads(reviewer_record_json) if reviewer_record_json.strip() else None
                evidence_records = json.loads(evidence_records_json) if evidence_records_json.strip() else None
                if not isinstance(cases, list):
                    raise ValueError("Benchmark input must be a JSON array.")
                if split_manifest is not None and not isinstance(split_manifest, dict):
                    raise ValueError("DOI split manifest must be a JSON object.")
                if reviewer_record is not None and not isinstance(reviewer_record, dict):
                    raise ValueError("Reviewer adjudication record must be a JSON object.")
                if evidence_records is not None and not isinstance(evidence_records, list):
                    raise ValueError("Source evidence records must be a JSON array.")
                st.session_state["assurance_benchmark_result"] = evaluate_adjudicated_cases(
                    cases, split_manifest=split_manifest, reviewer_adjudication=reviewer_record,
                    evidence_records=evidence_records)
            except Exception as exc:
                st.error(f"Benchmark evaluation failed: {type(exc).__name__}: {exc}")
        benchmark_result = st.session_state.get("assurance_benchmark_result")
        if benchmark_result:
            if benchmark_result.get("status") == "no_adjudicated_cases":
                st.warning(benchmark_result["warning"])
            else:
                b1, b2, b3 = st.columns(3)
                b1.metric("Adjudicated cases", benchmark_result["case_count"])
                b2.metric("Accuracy", f"{benchmark_result['accuracy']:.3f}")
                b3.metric("Macro F1", f"{benchmark_result['macro_f1']:.3f}")
                st.metric("False causal upgrade rate", f"{benchmark_result['false_causal_upgrade_rate']:.3f}" if benchmark_result.get("false_causal_upgrade_rate") is not None else "N/A")
                st.write("Evaluation scope:", benchmark_result.get("evaluation_scope"))
                st.write("Scientific acceptance eligible:", benchmark_result.get("scientific_acceptance_eligible", False))
                st.write("Held-out validation:", benchmark_result.get("heldout_test_validation"))
                st.write("Reviewer agreement reported:", benchmark_result.get("reviewer_agreement_reported", False))
                st.write("Evidence grounding complete:", benchmark_result.get("grounding_complete", False))
                st.write("Calibration complete:", benchmark_result.get("calibration_complete", False))
                st.write("Per-class metrics")
                st.dataframe([{"Class": label, **values} for label, values in benchmark_result["per_class"].items()],
                             use_container_width=True, hide_index=True)
                st.write("Grounding:", benchmark_result["grounding"])
                if benchmark_result.get("calibration"):
                    st.write("Calibration:", benchmark_result["calibration"])
                st.warning("These metrics describe only the supplied adjudicated cases. Do not combine synthetic fixture results with real-paper scientific accuracy.")
            st.download_button("Download scientific benchmark report", json.dumps(benchmark_result, indent=2),
                               file_name="scientific-assurance-benchmark.json", mime="application/json")

elif page=="Systematic Review":
    page_heading("Systematic Review")
    st.caption("Protocol, deduplication, dual-review screening, extraction provenance and PRISMA-style accounting. Eligibility decisions remain with human reviewers.")
    sr_pid = project_picker("Save systematic-review work to project")
    with st.expander("1. Review protocol", expanded=True):
        with st.form("systematic_review_protocol"):
            rq=st.text_area("Review question")
            dbs=st.text_input("Databases / sources (comma separated)")
            search_date=st.date_input("Search date")
            strategy=st.text_area("Search strategy")
            inclusion=st.text_area("Inclusion criteria")
            exclusion=st.text_area("Exclusion criteria")
            study_types=st.text_input("Eligible study types")
            outcomes=st.text_input("Primary outcomes")
            screening_plan=st.text_area("Screening plan")
            extraction_plan=st.text_area("Extraction plan")
            freeze=st.checkbox("Freeze this protocol version")
            save_protocol=st.form_submit_button("Validate and save protocol")
        if save_protocol:
            from datetime import datetime, timezone
            protocol={"review_question":rq,"databases":[x.strip() for x in dbs.split(",") if x.strip()],
                "search_date":str(search_date),"search_strategy":strategy,"inclusion_criteria":inclusion,
                "exclusion_criteria":exclusion,"eligible_study_types":study_types,"primary_outcomes":outcomes,
                "screening_plan":screening_plan,"extraction_plan":extraction,
                "frozen_at":datetime.now(timezone.utc).isoformat() if freeze else None}
            status=validate_protocol(protocol); st.session_state["systematic_review_protocol"] = status
            if sr_pid: STORE.add_artifact(sr_pid,"systematic_review_protocol","Review protocol",status)
            if status["valid"]: st.success("Protocol complete and saved.")
            else: st.warning("Protocol is incomplete: "+", ".join(status["missing_fields"]))
    with st.expander("2. Import records and deduplicate"):
        dedup_file=file_uploader("Records CSV (title, DOI and metadata columns)",type=["csv"],key="sr_dedup_csv")
        if dedup_file and st.button("Deduplicate records",key="sr_dedup_button"):
            try:
                rows=__import__("pandas").read_csv(dedup_file).fillna("").to_dict(orient="records")
                result=deduplicate_records(rows); st.session_state["sr_dedup_result"]=result
                if sr_pid: STORE.add_artifact(sr_pid,"systematic_review_deduplication","Deduplicated records",result)
            except Exception as exc: st.error(f"Deduplication failed: {type(exc).__name__}: {exc}")
        if st.session_state.get("sr_dedup_result"):
            d=st.session_state["sr_dedup_result"]
            st.write(f"Identified {d['identified']} · unique {d['unique_records']} · duplicates removed {d['duplicates_removed']}")
            st.caption(d["warning"]); st.dataframe(d["duplicates"],use_container_width=True,hide_index=True)
            st.download_button("Download deduplication audit CSV",__import__("pandas").DataFrame(d["duplicates"]).to_csv(index=False),file_name="deduplication-audit.csv",mime="text/csv")
    with st.expander("3. Dual-review screening"):
        screen_file=file_uploader("Screening decisions CSV (record_id, reviewer_a, reviewer_b; optional adjudicator_decision and adjudication_reason)",type=["csv"],key="sr_screen_csv")
        if screen_file and st.button("Adjudicate screening records",key="sr_screen_button"):
            try:
                rows=__import__("pandas").read_csv(screen_file).fillna("").to_dict(orient="records")
                result=adjudicate_screening(rows); st.session_state["sr_screen_result"]=result
                if sr_pid: STORE.add_artifact(sr_pid,"systematic_review_screening","Dual-review screening",result)
            except Exception as exc: st.error(f"Screening failed: {type(exc).__name__}: {exc}")
        if st.session_state.get("sr_screen_result"):
            _sr_counts = st.session_state["sr_screen_result"]["counts"]
            _count_cols = st.columns(len(_sr_counts))
            for _col, (_label, _val) in zip(_count_cols, _sr_counts.items()):
                _col.metric(_label.replace("_", " ").title(), _val)
            st.dataframe(st.session_state["sr_screen_result"]["records"],use_container_width=True,hide_index=True)
            st.caption(st.session_state["sr_screen_result"]["rule"])
    with st.expander("4. Structured extraction validation"):
        extraction_rows=st.text_area("Extraction rows as JSON; each row must include record_id and evidence [{page, quote}].",height=140,
            placeholder='[{"record_id":"R1","population":"Adults","evidence":[{"page":3,"quote":"Adult participants were recruited."}]}]')
        allowed_fields=st.text_input("Allowed extraction fields (comma separated)",value="population, intervention, comparator, outcomes, design, measurement, limitations")
        if st.button("Validate extraction rows",key="sr_extract_validate",disabled=not extraction_rows.strip()):
            try:
                result=validate_extraction_rows(json.loads(extraction_rows),[x.strip() for x in allowed_fields.split(",") if x.strip()])
                st.session_state["sr_extraction_validation"]=result
                if sr_pid: STORE.add_artifact(sr_pid,"systematic_review_extraction_validation","Extraction validation",result)
            except Exception as exc: st.error(f"Extraction validation failed: {type(exc).__name__}: {exc}")
        if st.session_state.get("sr_extraction_validation"):
            _exval = st.session_state["sr_extraction_validation"]
            if _exval.get("valid"):
                st.success(f"All {_exval.get('rows_checked', 0)} extraction row(s) passed validation.")
            else:
                st.error(f"{len(_exval.get('errors', []))} issue(s) found in extraction rows.")
                for _err in _exval.get("errors", []):
                    st.write(f"• {_err}")
            with st.expander("Full validation report", expanded=False):
                st.json(_exval)
    with st.expander("5. PRISMA-style flow reconciliation"):
        cols=st.columns(3)
        identified=cols[0].number_input("Records identified",min_value=0,step=1,key="prisma_identified")
        duplicates=cols[1].number_input("Duplicates removed",min_value=0,step=1,key="prisma_duplicates")
        screened=cols[2].number_input("Records screened",min_value=0,step=1,key="prisma_screened")
        cols=st.columns(3)
        excluded=cols[0].number_input("Records excluded",min_value=0,step=1,key="prisma_excluded")
        sought=cols[1].number_input("Reports sought",min_value=0,step=1,key="prisma_sought")
        not_retrieved=cols[2].number_input("Reports not retrieved",min_value=0,step=1,key="prisma_not_retrieved")
        cols=st.columns(3)
        assessed=cols[0].number_input("Reports assessed",min_value=0,step=1,key="prisma_assessed")
        full_excluded=cols[1].number_input("Full-text reports excluded",min_value=0,step=1,key="prisma_full_excluded")
        included=cols[2].number_input("Studies included",min_value=0,step=1,key="prisma_included")
        if st.button("Check PRISMA-style arithmetic",key="prisma_check"):
            result=prisma_flow(identified=int(identified),duplicates_removed=int(duplicates),records_screened=int(screened),
                records_excluded=int(excluded),reports_sought=int(sought),reports_not_retrieved=int(not_retrieved),
                reports_assessed=int(assessed),reports_excluded=int(full_excluded),studies_included=int(included))
            st.session_state["prisma_result"]=result
            if sr_pid: STORE.add_artifact(sr_pid,"prisma_flow_audit","PRISMA-style flow audit",result)
        if st.session_state.get("prisma_result"):
            result=st.session_state["prisma_result"]
            if result["valid"]: st.success("All arithmetic reconciles.")
            else: st.error("Flow does not reconcile: "+" ".join(result["errors"]))
            st.caption(result["assumption"])

elif page=="Projects":
    page_heading("Projects"); st.caption("A project is the persistent memory for a research effort: searches, IASR, PRI, saved papers and roadmap context.")
    with st.form("new_project"):
        name=st.text_input("Project name",placeholder="e.g. Sycophancy in AI")
        desc=st.text_area("Description",placeholder="Research objective and scope")
        create=st.form_submit_button("Create project",type="primary")
    if create:
        try:
            if name.strip() and any(x["name"].casefold()==name.strip().casefold() for x in STORE.list_projects()):
                raise ValueError("A project with this name already exists. Choose a different name.")
            p=STORE.create_project(name,desc); st.session_state.active_project=p["id"]; st.success("Project created."); st.rerun()
        except ValueError as e: st.error(str(e))
    _project_rows = STORE.list_projects()
    if _project_rows:
        _project_labels = {p["name"]: p["id"] for p in _project_rows}
        _active_index = next((i for i, value in enumerate(_project_labels.values()) if value == st.session_state.get("active_project")), 0)
        _active_name = st.selectbox("Active project", list(_project_labels), index=_active_index, key="projects_active_project")
        st.session_state.active_project = _project_labels[_active_name]
    st.divider()
    for p in STORE.list_projects():
        with st.container(border=True):
            left,right=st.columns([4,1]); left.subheader(p["name"]); left.caption(p.get("description") or "No description")
            left.caption(f"{len(p.get('searches',[]))} searches · {len(p.get('saved_items',[]))} saved items · {len(p.get('iasr_runs',[]))} IASR runs · {len(p.get('pri_runs',[]))} PRI runs")
            _proj_progress=layout.project_progress(p,research_map_count(p["id"]))
            left.caption(layout.progress_line(_proj_progress)+f" · Suggested next: {layout.label_for(_proj_progress['suggested_next'])}. {_proj_progress['suggestion']}")
            if right.button("Open",key="open_"+p["id"]): st.session_state.active_project=p["id"]; st.session_state.open_project=p["id"]; st.rerun()
            if st.session_state.get("open_project")==p["id"]:
                st.markdown("**Project activity**")
                for s in reversed(p.get("searches",[]) [-10:]): st.write("•",s.get("query"),"—",s.get("created_at",""))
                st.markdown("**Saved papers**")
                for item in p.get("saved_items",[]): st.write("•",item.get("title","Untitled"))
                st.markdown("**Project notes**")
                project_notes = [a for a in p.get("artifacts", []) if a.get("type") == "project_note"]
                if project_notes:
                    for note in project_notes:
                        with st.expander(note.get("title", "Project note")):
                            st.write((note.get("payload") or {}).get("content", ""))
                            st.caption(str((note.get("payload") or {}).get("created_at", note.get("created_at", ""))))
                else:
                    st.caption("No project notes yet. Add one from the project actions in the sidebar.")
                st.markdown("**Evidence and analysis artefacts**")
                for artifact in p.get("artifacts",[]): st.write("•",artifact.get("type"),"—",artifact.get("title"))
                st.download_button("Export project JSON",json.dumps(p,ensure_ascii=False,indent=2,default=str),file_name=f"{p['name'].replace(' ','_')}.json",key="export_"+p["id"])
                with st.expander("Evidence bundle — provenance-preserving export/import"):
                    st.caption("Export stored PDF evidence passages with stable IDs, document SHA-256, DOI/URL identity, page/character offsets, passage hashes and retrieval score availability. Imported bundles are integrity-checked and stored as project artefacts; this does not establish scientific validity.")
                    try:
                        from sycophancy_search.evidence_bundle import (
                            export_project_evidence, import_evidence_bundle, EvidenceBundleError, MAX_BUNDLE_BYTES,
                        )
                        evidence_bundle = export_project_evidence(p)
                        st.metric("Exportable evidence passages", evidence_bundle["record_count"])
                        if evidence_bundle["record_count"]:
                            st.download_button(
                                "Export evidence bundle JSON",
                                json.dumps(evidence_bundle, ensure_ascii=False, indent=2, allow_nan=False),
                                file_name=f"{p['id']}-evidence-bundle.json",
                                mime="application/json",
                                key="evidence_bundle_export_"+p["id"],
                            )
                        else:
                            st.info("This project has no saved source-document evidence passages to export.")
                    except Exception as exc:
                        st.error(f"Evidence bundle export failed: {type(exc).__name__}: {exc}")

                    uploaded_evidence_bundle = file_uploader(
                        "Import evidence bundle JSON",
                        type=["json"],
                        key="evidence_bundle_upload_"+p["id"],
                    )
                    if uploaded_evidence_bundle is not None and st.button(
                        "Validate and import evidence bundle",
                        key="evidence_bundle_import_"+p["id"],
                    ):
                        try:
                            raw_bundle = uploaded_evidence_bundle.getvalue()
                            if len(raw_bundle) > MAX_BUNDLE_BYTES:
                                raise EvidenceBundleError("Evidence bundle exceeds the 256 MB size limit.")
                            def reject_non_finite_json_constant(value):
                                raise EvidenceBundleError(f"Evidence bundle JSON contains non-finite number {value}")
                            parsed_bundle = json.loads(
                                raw_bundle.decode("utf-8"),
                                parse_constant=reject_non_finite_json_constant,
                            )
                            validated_bundle = import_evidence_bundle(parsed_bundle)
                            existing_import = next((
                                artifact for artifact in p.get("artifacts", [])
                                if artifact.get("type") == "imported_evidence_bundle"
                                and (artifact.get("payload") or {}).get("content_sha256") == validated_bundle["content_sha256"]
                            ), None)
                            if existing_import:
                                st.info("This exact evidence bundle is already stored in the project.")
                            else:
                                imported_payload = {
                                    "schema": "research-evidence-bundle",
                                    "schema_version": 1,
                                    "content_sha256": validated_bundle["content_sha256"],
                                    "context": validated_bundle["context"],
                                    "record_count": len(validated_bundle["records"]),
                                    "records": validated_bundle["records"],
                                    "validation_status": "integrity_verified",
                                    "integrity_scope": "provenance and content integrity only; not scientific validity",
                                }
                                STORE.add_artifact(
                                    p["id"],
                                    "imported_evidence_bundle",
                                    uploaded_evidence_bundle.name or "Imported evidence bundle",
                                    imported_payload,
                                    source_refs=[validated_bundle["content_sha256"]],
                                )
                                st.success(
                                    f"Imported and validated {len(validated_bundle['records'])} evidence records. "
                                    "The bundle is saved as a separate project artefact."
                                )
                                st.rerun()
                        except Exception as exc:
                            st.error(f"Evidence bundle import rejected: {type(exc).__name__}: {exc}")

elif page=="Chats":
    page_heading("Chats"); st.caption("Persistent research conversations, optionally linked to a project. Chat threads are stored locally.")
    projects=STORE.list_projects(); opts={p["name"]:p["id"] for p in projects}
    with st.form("new_chat"):
        title=st.text_input("New chat title",value="New research discussion")
        project_name=st.selectbox("Link to project",["No project"]+list(opts))
        new=st.form_submit_button("Create chat",type="primary")
    if new:
        c=STORE.create_chat(title,opts.get(project_name)); st.session_state.active_chat=c["id"]; st.rerun()
    chats=STORE.list_chats()
    if chats:
        labels={f"{c['title']} · {c['updated_at'][:10]}":c["id"] for c in chats}
        selected=st.selectbox("Open chat",list(labels),index=next((i for i,v in enumerate(labels.values()) if v==st.session_state.get("active_chat")),0))
        cid=labels[selected]; st.session_state.active_chat=cid; chat=STORE.get_chat(cid)
        if chat.get("project_id"):
            try: st.caption("Project: "+STORE.get_project(chat["project_id"])["name"])
            except FileNotFoundError: pass
        notes = chat.get("notes", [])
        with st.expander(f"Chat notes ({len(notes)})", expanded=bool(notes)):
            if not notes:
                st.caption("No saved notes for this chat yet. Use the note action beside the chat in the sidebar.")
            for note in notes:
                st.markdown("**" + str(note.get("title") or "Untitled note") + "**")
                st.write(note.get("content", ""))
                st.caption(str(note.get("created_at", "")))
        for msg in chat.get("messages",[]):
            role=msg.get("role","assistant")
            with st.chat_message("user" if role=="user" else "assistant"):
                if role=="system": st.warning(msg["content"])
                else: st.write(msg["content"])
        st.caption("AI replies use the configured model endpoint and the linked project's saved research. Without credentials, the chat remains a persistent notes thread.")
        text=st.chat_input("Ask about this project or add a research note")
        if text:
            STORE.add_message(cid,"user",text)
            if chat.get("project_id"):
                try:
                    client=OpenAICompatibleClient()
                    project=STORE.get_project(chat["project_id"])
                    history=STORE.get_chat(cid).get("messages",[])
                    reply=project_chat_reply(client,text,project,history)
                    STORE.add_message(cid,"assistant",reply)
                except Exception as exc:
                    STORE.add_message(cid,"system",f"AI reply was not generated: {type(exc).__name__}: {exc}")
            else:
                STORE.add_message(cid,"system","This chat is not linked to a project. Link it to a project to enable project-grounded AI replies.")
            st.rerun()
    else: st.info("No chats yet. Create one above.")

elif page=="Research Map":
    page_heading("Research Map"); st.caption("Directions, nested questions and linked papers for a project, plus its saved searches and collections.")
    pid=project_picker("Choose project")
    if pid:
        p=STORE.get_project(pid); tabs=st.tabs(["Research graph","Saved papers & searches","Saved collections"])
        # The output roadmap moved to the Manuscript Workspace (page "Write").
        with tabs[2]:
            from sycophancy_search.ui_panels.collections_panel import render_collections
            render_collections(STORE.root,p,can_edit=can("project.write"))
        with tabs[1]:
            st.subheader(p["name"])
            st.metric("Saved searches",len(p.get("searches",[])))
            st.markdown("#### Search history")
            for s in reversed(p.get("searches",[])):
                with st.expander(s.get("query","Untitled search")):
                    st.caption(s.get("created_at","")); st.write(f"{len(s.get('result',{}).get('papers',[]))} papers retained")
                    if s.get("pri"): st.write("PRI directions:",len(s["pri"].get("recommendations",[])))
                    if s.get("iasr"): st.write("IASR output retained")
            st.markdown("#### Saved evidence and analyses")
            for artifact in p.get("artifacts",[]):
                with st.expander(f"{artifact.get('title') or artifact.get('type','Analysis')}"):
                    st.caption(f"{artifact.get('created_at','')} · {artifact.get('type','')}")
                    st.json(artifact.get("payload",{}), expanded=False)
                    st.download_button("Download as JSON",json.dumps(artifact,ensure_ascii=False,indent=2,default=str),file_name=f"{artifact.get('type','artifact')}.json",key="artifact_export_"+artifact.get("id",""))
            st.markdown("#### Citation graph and literature monitoring")
            st.caption("Refresh uses the latest saved project queries against connected scholarly metadata providers, then compares a persisted snapshot. Provider coverage and retraction metadata are not exhaustive.")
            if st.button("Refresh literature snapshot and citation graph", key="refresh_project_citations_"+str(pid)):
                try:
                    refreshed = []
                    seen_queries = []
                    for saved_search in reversed(p.get("searches", [])):
                        q = str(saved_search.get("query", "")).strip()
                        if q and q not in seen_queries:
                            seen_queries.append(q)
                        if len(seen_queries) >= 5: break
                    for q in seen_queries:
                        fresh = run_search(q, iterations=1, per_provider=20, use_citations=False,
                            use_embeddings=False, use_reranker=False, use_llm_verifier=False,
                            verify_records=False, top_k=50)
                        refreshed.extend(fresh.get("papers", []))
                    combined = p.get("saved_items", []) + refreshed
                    # Stable DOI/OpenAlex identity deduplication before graph construction.
                    unique = {}
                    for record in combined:
                        key = str(record.get("doi") or record.get("openalex_id") or record.get("title") or "").casefold()
                        if key: unique.setdefault(key, record)
                    # Reconciled graph: per-edge provenance/corroboration; uncertain identities never merged.
                    graph = build_reconciled_citation_graph(list(unique.values()))
                    monitor = STORE.save_monitor_snapshot("project_"+pid, list(unique.values()))
                    graph_artifact = STORE.add_artifact(pid, "citation_graph_snapshot", "Citation graph refresh", graph,
                        source_refs=[str(x.get("doi") or x.get("openalex_id") or x.get("title")) for x in unique.values()])
                    monitor_artifact = STORE.add_artifact(pid, "literature_monitor_snapshot", "Literature changes", monitor)
                    st.success(f"Refreshed {len(refreshed)} provider records; {len(monitor['new_records'])} new, {len(monitor['changed_records'])} changed, {len(monitor['removed_record_ids'])} no longer returned.")
                    st.write("Graph nodes:", graph.get("diagnostics", {}).get("unique_nodes", len(graph.get("nodes", []))))
                    st.write("Graph edges:", graph.get("diagnostics", {}).get("citation_edges_in_corpus", len(graph.get("edges", []))))
                    st.write("Retraction/correction flags:", len(monitor.get("retraction_or_correction_flags", [])))
                    _recon = graph.get("coverage", {}).get("reconciliation", {})
                    if _recon:
                        with st.expander("Reconciliation coverage", expanded=False):
                            st.caption("Denominators shown; missing references are counted, never invented.")
                            st.json(_recon, expanded=False)
                    st.caption("A record disappearing from a search is not evidence of retraction. Flags are surfaced only when returned metadata explicitly contains a retraction/correction field.")
                    st.session_state["last_citation_graph_artifact"] = graph_artifact["id"]
                    st.session_state["last_literature_monitor_artifact"] = monitor_artifact["id"]
                except Exception as exc:
                    st.error(f"Citation graph refresh failed: {type(exc).__name__}: {exc}")
            # Keep publication checks independent of the refresh button so they remain
            # available on subsequent Streamlit reruns.
            st.markdown("#### Live publication-status checks")
            st.caption("Checks saved DOI records against Crossref and OpenAlex on demand. This is not a continuous publisher-notice feed.")
            currency_candidates = [x for x in p.get("saved_items", []) if x.get("doi")][:30]
            if currency_candidates and st.button("Check saved papers for publication updates", key="currency_check_"+str(pid)):
                currency_rows=[]
                with st.spinner(f"Checking {len(currency_candidates)} DOI records..."):
                    for item in currency_candidates:
                        try: currency_rows.append({"title":item.get("title"), **check_paper_currency(item)})
                        except Exception as exc: currency_rows.append({"title":item.get("title"),"doi":item.get("doi"),"status":"CHECK_FAILED","errors":[str(exc)]})
                currency_payload={"checks":currency_rows,"checked_count":len(currency_rows),"scope":"saved_project_DOIs"}
                STORE.add_artifact(pid,"publication_currency_check","Publication update checks",currency_payload,source_refs=[x.get("doi","") for x in currency_rows])
                st.session_state["currency_result_"+str(pid)]=currency_payload
            currency_result=st.session_state.get("currency_result_"+str(pid))
            if currency_result:
                st.dataframe([{"Title":x.get("title"),"DOI":x.get("doi"),"Status":x.get("status"),"Signals":len(x.get("signals",[])),"Errors":len(x.get("errors",[]))} for x in currency_result["checks"]],use_container_width=True,hide_index=True)
                st.download_button("Download publication update report",json.dumps(currency_result,ensure_ascii=False,indent=2),file_name="publication-currency-report.json",key="currency_download_"+str(pid))
            st.markdown("#### Saved papers")
            for item in p.get("saved_items",[]):
                st.write("• **"+item.get("title","Untitled")+"**")
                safe_url=safe_external_url(item.get("url"))
                if safe_url: st.link_button("Open paper",safe_url)
            st.info("Planning a paper, thesis or other output? The roadmap is now in the Manuscript Workspace.")
            if st.button("Open Manuscript Workspace", key="research_map_open_write_"+str(pid)):
                st.session_state.page="Write"; st.rerun()
            st.download_button("Export Research Map data",json.dumps({"project":p,"map_version":1},ensure_ascii=False,indent=2,default=str),file_name="research-map.json")
        with tabs[0]:
            st.subheader("Research graph")
            st.caption("Build a persistent, editable map from a saved paper. Add PRI directions, nested questions and supporting papers; every change is saved locally with an event history.")
            map_store = ResearchMapStore(STORE.root/"research_maps"/pid)
            map_service = ResearchMapService(map_store)
            saved_papers = p.get("saved_items", [])
            if saved_papers:
                paper_labels = [f"{x.get('title') or 'Untitled paper'} · {x.get('doi') or 'No DOI'}" for x in saved_papers]
                selected_paper_label = st.selectbox("Start a map from a saved paper", paper_labels, key="research_map_seed_"+str(pid))
                if st.button("Create research map", key="create_research_map_"+str(pid)):
                    try:
                        seed = saved_papers[paper_labels.index(selected_paper_label)]
                        created_map = map_service.create_from_saved_paper(seed)
                        st.session_state["active_research_map_id"] = created_map.id
                        st.success("Research map created and saved.")
                    except Exception as exc:
                        st.error(f"Could not create research map: {type(exc).__name__}: {exc}")
            else:
                st.info("Save at least one paper to this project before creating a research map.")
            maps = map_store.list_maps()
            with st.expander("Import a typed multi-facet research record", expanded=False):
                st.caption("Import a normalized record from Datasets, Articles, Journals, Patents / IP, or Verifiable Primary Sources. Unknown identifiers and licence states remain unknown; no verification is inferred.")
                import_facet = st.selectbox("Record facet", ["datasets", "articles", "journals", "patents_ip", "primary_sources"], key="research_map_import_facet")
                import_json = st.text_area("Record JSON", height=180, key="research_map_import_json",
                    placeholder='{"title":"Patent or archive record","patent_number":"US...","abstract":"...","source_url":"https://..."}')
                existing_map_labels = {x["title"]: x["id"] for x in maps}
                import_destination = st.selectbox("Save as", ["Create a new map"] + list(existing_map_labels),
                    key="research_map_import_destination")
                if st.button("Import record into Research Map", key="research_map_import_submit",
                             disabled=not import_json.strip()):
                    try:
                        from sycophancy_search.unified_research_item import UnifiedResearchItem
                        native_record = json.loads(import_json)
                        if not isinstance(native_record, dict):
                            raise ValueError("Record JSON must be an object.")
                        item = UnifiedResearchItem.from_native(native_record, facet=import_facet,
                            provider=str(native_record.get("provider") or native_record.get("source") or "user_import"))
                        if import_destination == "Create a new map":
                            created_map = map_service.create_from_research_item(item)
                            st.session_state["active_research_map_id"] = created_map.id
                        else:
                            target_map_id = existing_map_labels[import_destination]
                            target_map = map_store.get(target_map_id)
                            map_service.attach_research_item(target_map_id, target_map.root_node_id, item,
                                relation="references")
                            st.session_state["active_research_map_id"] = target_map_id
                        st.success("Typed research record saved with its facet, identifiers and provenance.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not import research record: {type(exc).__name__}: {exc}")
            maps = map_store.list_maps()
            active_map_id = st.session_state.get("active_research_map_id")
            if maps:
                map_options = {f"{x['title']} · {x['node_count']} nodes": x["id"] for x in maps}
                selected_map_label = st.selectbox("Open research map", list(map_options),
                    index=next((i for i,v in enumerate(map_options.values()) if v == active_map_id), 0),
                    key="research_map_open_"+str(pid))
                active_map_id = map_options[selected_map_label]
                st.session_state["active_research_map_id"] = active_map_id
                research_map = map_store.get(active_map_id)
                st.caption(f"Updated {research_map.updated_at} · {len(research_map.nodes)} nodes · {len(research_map.edges)} links")
                with st.expander("Add a research direction or nested exploration", expanded=True):
                    node_kind = st.radio("Node type", ["Research direction", "Nested exploration"], horizontal=True, key="research_map_node_kind")
                    parent_options = {f"{n.title} · {n.node_type}": n.id for n in research_map.nodes.values()}
                    parent_label = st.selectbox("Parent node", list(parent_options), key="research_map_parent")
                    node_title = st.text_input("Title", key="research_map_new_title")
                    node_description = st.text_area("Description / rationale", key="research_map_new_description")
                    if st.button("Add node to map", key="research_map_add_node", disabled=not node_title.strip()):
                        try:
                            parent_id = parent_options[parent_label]
                            if node_kind == "Research direction":
                                map_service.add_direction(active_map_id, parent_id, node_title.strip(), node_description)
                            else:
                                map_service.add_nested_exploration(active_map_id, parent_id, node_title.strip(), node_description)
                            st.success("Node saved to the research map."); st.rerun()
                        except Exception as exc:
                            st.error(f"Could not add map node: {type(exc).__name__}: {exc}")
                pri_searches = [x for x in p.get("searches", []) if x.get("pri")]
                if pri_searches:
                    with st.expander("Import saved PRI directions"):
                        pri_labels = [x.get("query") or "Saved search" for x in pri_searches]
                        chosen_pri = st.selectbox("Saved search", pri_labels, key="research_map_pri_search")
                        if st.button("Add PRI directions to map", key="research_map_import_pri"):
                            try:
                                pri_payload = pri_searches[pri_labels.index(chosen_pri)].get("pri", {})
                                made = map_service.add_pri_results(active_map_id, research_map.root_node_id, pri_payload)
                                st.success(f"Added {len(made)} PRI direction(s)."); st.rerun()
                            except Exception as exc:
                                st.error(f"Could not import PRI directions: {type(exc).__name__}: {exc}")
                if saved_papers:
                    with st.expander("Attach another saved paper"):
                        attach_label = st.selectbox("Paper to attach", paper_labels, key="research_map_attach_paper")
                        attach_parent_label = st.selectbox("Attach under", list(parent_options), key="research_map_attach_parent")
                        if st.button("Attach paper", key="research_map_attach_button"):
                            try:
                                paper = saved_papers[paper_labels.index(attach_label)]
                                map_service.attach_saved_paper(active_map_id, parent_options[attach_parent_label], paper)
                                st.success("Paper attached to the map."); st.rerun()
                            except Exception as exc:
                                st.error(f"Could not attach paper: {type(exc).__name__}: {exc}")
                st.markdown("#### Map structure")
                for node in research_map.nodes.values():
                    incoming = next((e for e in research_map.edges if e.target_id == node.id), None)
                    with st.container(border=True):
                        st.markdown(("**Root paper** · " if node.id == research_map.root_node_id else "**"+node.node_type.replace("_"," ").title()+"** · ")+node.title)
                        if node.description: st.write(node.description)
                        if node.paper.get("doi"): st.caption("DOI: "+str(node.paper["doi"]))
                        if node.id != research_map.root_node_id:
                            st.caption("Parent: "+(research_map.nodes[incoming.source_id].title if incoming else "Unknown"))
                            status = st.selectbox("Status", ["active","parked","completed","rejected"],
                                index=["active","parked","completed","rejected"].index(node.status),
                                key="research_map_status_"+node.id)
                            if status != node.status and st.button("Save status", key="research_map_status_save_"+node.id):
                                map_service.update_node(active_map_id,node.id,status=status)
                                st.success("Status updated."); st.rerun()
                st.download_button("Export research map JSON", json.dumps(map_service.export(active_map_id),ensure_ascii=False,indent=2),
                    file_name="research-map.json", mime="application/json", key="research_map_json_export")
                st.download_button("Export research map Mermaid", map_service.to_mermaid(active_map_id),
                    file_name="research-map.mmd", mime="text/plain", key="research_map_mermaid_export")
            else:
                st.caption("No research maps exist yet. Create one from a saved paper above.")

elif page=="Write":
    page_heading("Write")
    st.caption("Plan your output, then write with your saved evidence at hand.")
    pid=project_picker("Choose project for this output")
    if pid:
        p=STORE.get_project(pid)
        saved_items = list(p.get("saved_items", []))
        write_tabs = st.tabs(["Manuscript", "Plan & outline"])
        # ── Tab 1: Three-panel manuscript workspace ──
        with write_tabs[0]:
            st.caption("Write with your saved research at hand. Select a paper from the sidebar for citation insertion. Nothing here confirms that a claim is true.")
            left_col, centre_col, right_col = st.columns([1, 2, 1])
            # ── Left panel: paper selector for citation (compact — full library is in Saved Papers) ──
            with left_col:
                st.markdown("#### Papers")
                if not saved_items:
                    st.info("Save papers from New Research to populate the library.")
                if st.button("Open full library", key="write_open_saved_papers", use_container_width=True):
                    st.session_state["page"] = "Saved Papers"
                    st.rerun()
                for _si, _item in enumerate(saved_items):
                    _item_title = _item.get("title") or "Untitled paper"
                    _item_id = _item.get("id", _si)
                    _is_selected = st.session_state.get("write_selected_paper") == _item_id
                    with st.container(border=_is_selected):
                        if st.button(_item_title[:60], key=f"write_lib_{_item_id}", use_container_width=True):
                            st.session_state["write_selected_paper"] = _item_id
                            st.rerun()
                        _year = _item.get("year") or ""
                        _doi = _item.get("doi") or ""
                        st.caption(f"{_year} · {_doi}" if _year or _doi else "No metadata")
                # Selected paper summary (compact — notes are in Saved Papers)
                _sel_paper_id = st.session_state.get("write_selected_paper")
                _sel_paper = None
                if _sel_paper_id is not None:
                    _sel_paper = next((x for x in saved_items if x.get("id") == _sel_paper_id), None)
                if _sel_paper:
                    st.divider()
                    st.markdown(f"**{(_sel_paper.get('title') or 'Untitled')[:50]}**")
                    if _sel_paper.get("abstract"):
                        with st.expander("Abstract", expanded=False):
                            st.write(_sel_paper["abstract"])
                    if _sel_paper.get("authors"):
                        st.caption(f"Authors: {_sel_paper['authors']}")
                    # Show notes from Saved Papers (shared session key)
                    _sp_note = st.session_state.get(f"saved_paper_note_{_sel_paper_id}", "")
                    if _sp_note:
                        with st.expander("Your notes", expanded=False):
                            st.write(_sp_note)
            # ── Centre panel: manuscript editor ──
            with centre_col:
                st.markdown("#### Manuscript")
                # Build section list from roadmap or use saved sections
                _ms_sections_key = f"manuscript_sections_{pid}"
                if _ms_sections_key not in st.session_state:
                    # Initialise from the planning roadmap
                    _init_mode = list(MODES)[0]
                    _init_roadmap = build_roadmap(_init_mode, p)
                    st.session_state[_ms_sections_key] = [
                        {"title": step["title"], "content": ""} for step in _init_roadmap["steps"]
                    ]
                _ms_sections = st.session_state[_ms_sections_key]
                # Section navigation
                _section_titles = [s["title"] for s in _ms_sections]
                _active_section_idx = st.selectbox(
                    "Section", range(len(_section_titles)),
                    format_func=lambda i: f"{i+1}. {_section_titles[i]}",
                    key=f"write_active_section_{pid}"
                )
                if _active_section_idx is not None and _active_section_idx < len(_ms_sections):
                    _sec = _ms_sections[_active_section_idx]
                    _sec["content"] = st.text_area(
                        f"Draft: {_sec['title']}",
                        value=_sec["content"],
                        height=350,
                        key=f"write_editor_{pid}_{_active_section_idx}",
                        placeholder="Begin writing this section. Use your saved research from the left panel and evidence assistant on the right."
                    )
                    # Insert citation from selected paper
                    if _sel_paper:
                        _cite_doi = _sel_paper.get("doi") or _sel_paper.get("title") or ""
                        if st.button(f"Insert citation: {_cite_doi[:40]}", key=f"write_cite_{pid}_{_active_section_idx}"):
                            _cite_text = f" [{_sel_paper.get('authors','').split(',')[0] if _sel_paper.get('authors') else 'Author'} {_sel_paper.get('year','')}]"
                            _sec["content"] += _cite_text
                            st.rerun()
                # Export controls
                st.divider()
                _export_cols = st.columns(3)
                # Gather full manuscript text
                _full_ms = "\n\n".join(
                    f"## {s['title']}\n\n{s['content']}" for s in _ms_sections if s.get("content")
                )
                refs = layout.reference_list(p)
                if refs:
                    _full_ms += "\n\n## References\n\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(refs, 1))
                _export_cols[0].download_button("Export Markdown", _full_ms or "No content yet.", file_name="manuscript.md", mime="text/markdown", key=f"write_export_md_{pid}")
                _export_cols[1].download_button("Export JSON", json.dumps({"sections": _ms_sections, "references": refs or []}, ensure_ascii=False, indent=2), file_name="manuscript.json", key=f"write_export_json_{pid}")
                # Evidence inventory
                with st.expander("Evidence inventory", expanded=False):
                    inventory = layout.evidence_inventory(p)
                    if inventory:
                        reviewed = sum(1 for r in inventory if r["reviewed"])
                        st.caption(f"{len(inventory)} records; {reviewed} reviewed.")
                        st.dataframe([{"Record": r["title"], "Kind": r["type"].replace("_", " "), "Status": r["review_status"]} for r in inventory], use_container_width=True, hide_index=True)
                    else:
                        st.caption("No evidence saved yet.")
            # ── Right panel: paper Q&A and evidence assistant ──
            with right_col:
                st.markdown("#### Evidence assistant")
                st.caption("Ask questions about your saved papers and evidence. Responses are generated interpretations, not source text.")
                # Share Q&A history with the Saved Papers evidence assistant
                _qa_history_key = f"saved_papers_qa_history_{pid}"
                if _qa_history_key not in st.session_state:
                    st.session_state[_qa_history_key] = []
                _qa_question = st.text_input("Ask about your evidence", key=f"write_qa_input_{pid}", placeholder="What does the evidence say about…")
                if _qa_question and st.button("Ask", key=f"write_qa_submit_{pid}"):
                    try:
                        client = OpenAICompatibleClient()
                        _context_papers = "\n".join(
                            f"- {x.get('title','Untitled')} ({x.get('year','')}) DOI:{x.get('doi','none')}: {(x.get('abstract') or '')[:200]}"
                            for x in saved_items[:20]
                        )
                        _qa_prompt = f"The user asks about their saved research evidence. Papers:\n{_context_papers}\n\nQuestion: {_qa_question}\n\nAnswer concisely based only on what the saved papers contain. If the papers do not address this, say so. Do not invent findings."
                        _qa_resp = client.chat([{"role": "user", "content": _qa_prompt}])
                        _qa_answer = _qa_resp.get("content") or str(_qa_resp)
                        st.session_state[_qa_history_key].append({"q": _qa_question, "a": _qa_answer})
                    except Exception as exc:
                        st.session_state[_qa_history_key].append({"q": _qa_question, "a": f"Evidence assistant unavailable: {type(exc).__name__}"})
                    st.rerun()
                # Display shared Q&A history
                for _qa in reversed(st.session_state.get(_qa_history_key, [])):
                    with st.container(border=True):
                        st.markdown(f"**Q:** {_qa['q']}")
                        st.write(_qa["a"])
                # Quick evidence lookup
                st.divider()
                st.markdown("#### Quick lookup")
                if _sel_paper:
                    _paper_props = _sel_paper.get("causal_propositions") or []
                    if _paper_props:
                        st.caption(f"{len(_paper_props)} causal proposition(s)")
                        for _prop in _paper_props[:5]:
                            st.write(f"• {_prop.get('cause','')} → {_prop.get('effect','')}")
                    else:
                        st.caption("No causal propositions extracted for this paper.")
                    if _sel_paper.get("evidence_completeness_status"):
                        st.caption(f"Evidence: {_sel_paper['evidence_completeness_status']}")
                else:
                    st.caption("Select a paper from the left panel to see its evidence.")
        # ── Tab 2: Plan & outline (original planning workflow) ──
        with write_tabs[1]:
            st.caption("Choose an output format and plan the structure before writing. Saved searches and papers are placed into a format-specific sequence.")
            st.info("This tab plans and outlines. It does not write manuscript text, and nothing here confirms that a claim is true.")
            mode=st.selectbox("I want to create…",list(MODES), key="write_plan_mode")
            roadmap=build_roadmap(mode,p)
            if st.button("Improve source placement with AI", key="semantic_roadmap_"+str(pid)):
                try:
                    client=OpenAICompatibleClient()
                    assignments=semantic_roadmap_assignments(client,mode,roadmap["steps"],p.get("saved_items",[]))
                    st.session_state["semantic_roadmap_assignments"]=assignments
                except Exception as exc:
                    st.error(f"AI roadmap placement unavailable: {type(exc).__name__}: {exc}")
            ai_assignments=st.session_state.get("semantic_roadmap_assignments")
            if ai_assignments:
                st.caption(ai_assignments.get("warning", ""))
                st.write("AI-proposed source placements (review before accepting)")
                st.dataframe(ai_assignments.get("assignments",[]),use_container_width=True,hide_index=True)
                approved = st.checkbox("I reviewed these source placements and approve saving them", key="approve_roadmap_"+str(pid))
                if st.button("Save approved roadmap placements", key="save_roadmap_assignments_"+str(pid), disabled=not approved):
                    STORE.add_artifact(pid,"approved_roadmap_assignments",mode,ai_assignments,
                        source_refs=[x.get("source_id") for x in ai_assignments.get("assignments",[])])
                    st.success("Approved source placements saved to the project.")
            st.markdown(f"### {mode}")
            for step in roadmap["steps"]:
                with st.container(border=True):
                    st.markdown(f"**{step['order']}. {step['title']}**")
                    st.caption(step["purpose"])
                    if step["suggested_searches"]:
                        st.write("**Relevant saved searches**")
                        for q in step["suggested_searches"]: st.write("•",q["query"])
                    if step["suggested_sources"]:
                        st.write("**Saved sources**")
                        for src in step["suggested_sources"]: st.write("•",src.get("title"))
            with st.expander("Roadmap rules and limitations"):
                for note in roadmap["limitations"]: st.write("•",note)
            st.download_button("Export roadmap JSON",json.dumps(roadmap,ensure_ascii=False,indent=2),file_name="research-roadmap.json", key="write_plan_export_json")
            st.download_button("Export roadmap Markdown",roadmap_markdown(roadmap),file_name="research-roadmap.md",mime="text/markdown", key="write_plan_export_md")
            st.download_button("Export roadmap PDF",roadmap_pdf(roadmap),file_name="research-roadmap.pdf",mime="application/pdf", key="write_plan_export_pdf")
            st.subheader("Evidence you can draw on")
            inventory=layout.evidence_inventory(p)
            if inventory:
                reviewed=sum(1 for r in inventory if r["reviewed"])
                st.caption(f"{len(inventory)} evidence and quality records in this project; {reviewed} record a reviewed status. Records without one need your review before you cite them.")
                st.dataframe([{"Record":r["title"],"Kind":r["type"].replace("_"," "),"Review status":r["review_status"],"Saved":r["created_at"]} for r in inventory],use_container_width=True,hide_index=True)
            else:
                st.caption("No evidence saved yet. Extract & Examine Evidence and Research Quality Check save their results here.")
            st.subheader("References")
            refs=layout.reference_list(p)
            if refs:
                for i,ref in enumerate(refs,1): st.write(f"{i}. {ref}")
            else:
                st.caption("No saved papers yet. Save papers from New Research to build the reference list.")
            st.subheader("Export the outline")
            st.download_button("Download manuscript outline (Markdown)",layout.manuscript_outline_markdown(p,roadmap),
                file_name="manuscript-outline.md",mime="text/markdown",key="write_outline_download_"+str(pid))
            st.caption("The outline lists sections, the evidence records with their review status, and references. It contains no generated prose.")

elif page=="Settings":
    page_heading("Settings"); st.caption("Workspace configuration")
    st.markdown("#### Research providers")
    st.write("Scholarly metadata providers are configured through environment variables and the provider modules. API keys are not displayed in this interface.")
    st.markdown("#### AI model connection")
    import os
    model_ready=all(os.getenv(k) for k in ("RESEARCH_LLM_ENDPOINT","RESEARCH_LLM_API_KEY","RESEARCH_LLM_MODEL"))
    st.write(model_status_text(model_ready, role=UI_ROLE))
    if UI_ROLE!=TESTER:
        st.caption("Set RESEARCH_LLM_ENDPOINT, RESEARCH_LLM_API_KEY and RESEARCH_LLM_MODEL in your local .env or shell environment. Use an HTTPS OpenAI-compatible /chat/completions endpoint. Credentials are never written into project exports.")
    st.write("Configured model features: project-aware chat, scientific claim/method extraction with quote provenance, and AI-assisted roadmap source placement.")
    st.markdown("#### Local data and recovery")
    if not can("workspace.backup"):
        st.caption("Whole-store backup and restore are limited to administrators. Use 'Export this workspace' in the sidebar for your workspace's data.")
    else:
        if ACCESS is not None:
            st.warning("A whole-store backup contains every workspace. Store it as confidential data.")
        st.code("data/workspace/\n  projects/\n  chats/\n  documents/\n  monitors/")
        st.download_button("Download complete workspace backup", RAW_STORE.create_backup(),
            file_name="research-workspace-backup.zip", mime="application/zip")
        backup_upload = file_uploader("Restore from a workspace backup ZIP", type=["zip"], key="workspace_restore_upload")
        overwrite_backup = st.checkbox("Overwrite files with matching paths", value=False)
        if st.button("Restore workspace backup", disabled=not backup_upload):
            try:
                result = RAW_STORE.restore_backup(backup_upload.getvalue(), overwrite=overwrite_backup)
                if ACCESS is not None:
                    ACCESS.log("admin.change",PRINCIPAL,detail={"action":"workspace_restore","restored_files":result["restored_files"]})
                st.success(f"Restored {result['restored_files']} files; skipped {result['skipped_existing']} existing files.")
                st.caption("Refresh the app to reload restored project and chat lists.")
            except Exception as exc:
                st.error(f"Backup restore failed: {type(exc).__name__}: {exc}")
    st.markdown("#### Scheduled literature monitoring")
    st.write("A daily 7:00 AM local monitor can refresh each project's five most recent distinct saved queries, compare snapshots, and rebuild citation graphs. It requires the computer to be awake and connected to the internet.")
    st.code("macOS: bash scripts/install_daily_monitor_macos.sh\nWindows PowerShell: .\\scripts\\install_daily_monitor_windows.ps1\nUninstall with the matching uninstall script.")
    st.caption("The monitor reports provider-returned retraction/correction metadata when available. Provider absence or a missing record is not proof of retraction.")
    st.markdown("#### Research integrity")
    st.write("Relevance scores are retrieval-ranking signals, not calibrated probabilities or paper-quality scores. PRI undercoverage is not proof of a field-wide research gap. Licence status is not legal advice.")

elif page=="Plugins":
    page_heading("Plugins")
    st.caption("Research integrations and provider capabilities. Availability is determined by configured adapters and runtime credentials.")
    from sycophancy_search.facets.search import FACET_PROVIDERS
    for facet_id, providers in FACET_PROVIDERS.items():
        with st.container(border=True):
            st.markdown("**" + str(facet_id).replace("_", " ").title() + "**")
            for provider in providers:
                st.write("• " + str(provider))
            if not providers:
                st.caption("No provider adapters are registered for this facet.")
    st.caption("Provider registration does not establish current endpoint reachability, lawful full-text access, or source quality. Check provider diagnostics in search results.")

elif page=="Trash":
    page_heading("Trash")
    st.caption("Restore deleted projects and chats, or permanently delete selected items. Permanent deletion cannot be undone.")
    trash_items = STORE.list_trash()
    if not trash_items:
        st.info("Trash is empty.")
    for item in trash_items:
        with st.container(border=True):
            st.markdown("**" + str(item.get("title") or "Untitled") + "**")
            st.caption(str(item.get("kind", "item")).title() + " · Deleted " + str(item.get("deleted_at", "date unavailable")))
            col_restore, col_delete = st.columns(2)
            if col_restore.button("Restore", key="trash_restore_" + item["kind"] + "_" + item["id"]):
                try:
                    if item["kind"] == "project":
                        STORE.restore_project(item["id"])
                    else:
                        STORE.restore_chat(item["id"])
                    st.success("Restored.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Restore failed: {type(exc).__name__}: {exc}")
            confirmed = col_delete.checkbox("Confirm permanent deletion", key="trash_confirm_" + item["kind"] + "_" + item["id"])
            if col_delete.button("Delete permanently", key="trash_purge_" + item["kind"] + "_" + item["id"], disabled=not confirmed):
                try:
                    if item["kind"] == "project":
                        STORE.purge_project(item["id"])
                    else:
                        STORE.purge_chat(item["id"])
                    st.success("Permanently deleted.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Permanent deletion failed: {type(exc).__name__}: {exc}")

elif page=="Access Admin":
    page_heading("Access Admin")
    st.caption(f"Workspace: {PRINCIPAL.workspace_id}. Operators see this workspace; administrators see every workspace.")
    chain=ACCESS.audit.verify()
    (st.success if chain["ok"] else st.error)(f"Audit log: {chain['entries']} entries, chain {'intact' if chain['ok'] else 'BROKEN: '+str(chain['problem'])}.")
    scope=None if PRINCIPAL.role=="administrator" else PRINCIPAL.workspace_id
    st.markdown("#### Recent audit events")
    st.dataframe([{"seq":r["seq"],"at":r["at"],"event":r["event"],"outcome":r["outcome"],"actor":r["actor"],"role":r["role"],
                   "workspace":r["workspace_id"],"resource":(r.get("resource") or {}).get("id")} for r in ACCESS.audit.query(workspace_id=scope,limit=200)][::-1],
                 use_container_width=True,hide_index=True)
    st.markdown("#### Sessions")
    sessions=[x for x in ACCESS.accounts.list_sessions() if scope is None or x["workspace_id"]==scope]
    st.dataframe([{"session":x["id"],"user":x["user_id"],"workspace":x["workspace_id"],"expires":x["expires_at"],"revoked":x["revoked_at"]} for x in sessions],
                 use_container_width=True,hide_index=True)
    active_ids=[x["id"] for x in sessions if not x["revoked_at"]]
    revoke_id=st.selectbox("Session to revoke",[""]+active_ids,key="access_revoke_session")
    if st.button("Revoke session",disabled=not revoke_id,key="access_revoke_button"):
        ACCESS.accounts.revoke_session(revoke_id,reason=f"revoked_by:{PRINCIPAL.user_id}")
        ACCESS.log("auth.session_revoked",PRINCIPAL,detail={"sessions":[revoke_id],"surface":"app"}); st.success("Session revoked.")
    if can("admin.invite"):
        st.markdown("#### Invitations")
        workspaces={w["name"]:w["id"] for w in ACCESS.accounts.list_workspaces() if w["status"]=="active"}
        with st.form("access_invite_form"):
            invite_email=st.text_input("Invitee email")
            invite_role=st.selectbox("Role",list(ROLES),index=0)
            invite_ws=st.selectbox("Workspace",list(workspaces))
            make_invite=st.form_submit_button("Create invitation")
        if make_invite:
            try:
                token,invite=ACCESS.accounts.create_invite(invite_email,invite_role,workspaces[invite_ws],created_by=PRINCIPAL.user_id)
                ACCESS.log("auth.invite_created",PRINCIPAL,detail={"invite_id":invite["id"],"role":invite_role,"invite_workspace":workspaces[invite_ws],"surface":"app"})
                st.success(f"Invitation created; it expires {invite['expires_at']}. Copy the code now: it is shown once.")
                st.code(token)
            except (ValueError,AccessError) as exc:
                st.error(getattr(exc,"public_message",None) or str(exc))
        new_ws=st.text_input("New workspace name",key="access_new_workspace")
        if st.button("Create workspace",disabled=not new_ws.strip(),key="access_create_workspace"):
            try:
                row=ACCESS.accounts.create_workspace(new_ws,created_by=PRINCIPAL.user_id)
                ACCESS.log("admin.change",PRINCIPAL,detail={"action":"workspace_create","workspace":row["id"]}); st.success("Workspace created.")
            except ValueError as exc: st.error(str(exc))
    if can("admin.users"):
        st.markdown("#### Users")
        users=ACCESS.accounts.list_users()
        st.dataframe([{"user":u["id"],"email":u["email"],"role":u["role"],"status":u["status"],"workspaces":", ".join(u["workspaces"])} for u in users],
                     use_container_width=True,hide_index=True)
        target=st.selectbox("User",[""]+[u["id"] for u in users],key="access_target_user")
        a,b,c=st.columns(3)
        if a.button("Disable user",disabled=not target or target==PRINCIPAL.user_id,key="access_disable_user"):
            ACCESS.accounts.set_user_status(target,"disabled")
            ACCESS.log("admin.change",PRINCIPAL,detail={"action":"user_status","user_id":target,"status":"disabled"}); st.success("User disabled and signed out.")
        if b.button("Enable user",disabled=not target,key="access_enable_user"):
            ACCESS.accounts.set_user_status(target,"active")
            ACCESS.log("admin.change",PRINCIPAL,detail={"action":"user_status","user_id":target,"status":"active"}); st.success("User enabled.")
        new_role=c.selectbox("New role",list(ROLES),key="access_new_role")
        if st.button("Change role",disabled=not target or target==PRINCIPAL.user_id,key="access_change_role"):
            ACCESS.accounts.set_user_role(target,new_role)
            ACCESS.log("admin.change",PRINCIPAL,detail={"action":"user_role","user_id":target,"role":new_role}); st.success("Role changed; the user's sessions were ended.")
    if can("retention.apply"):
        st.markdown("#### Retention and deletion")
        if st.button("Apply retention policy now",key="access_apply_retention"):
            result=apply_retention(ACCESS.accounts,ACCESS.audit)
            ACCESS.log("retention.apply",PRINCIPAL,detail=result); st.success(f"Retention applied: {result}")
    if can("workspace.delete"):
        all_ws={w["name"]:w["id"] for w in ACCESS.accounts.list_workspaces() if w["status"]=="active"}
        delete_ws=st.selectbox("Workspace to delete permanently",[""]+list(all_ws),key="access_delete_workspace")
        confirm=st.text_input("Type the workspace name to confirm",key="access_delete_confirm")
        if st.button("Delete workspace data",type="primary",disabled=not delete_ws or confirm!=delete_ws,key="access_delete_button"):
            try:
                removed=delete_workspace_data(RAW_STORE,ACCESS.registry,all_ws[delete_ws],confirm_name=confirm)
                ACCESS.log("data.delete",PRINCIPAL,detail={"deleted_workspace":all_ws[delete_ws],**removed}); st.success(f"Deleted: {removed}")
            except ValueError as exc: st.error(str(exc))

# Guided flow: every step in the research flow offers the next one, so the order
# question -> sources -> evidence -> quality -> map -> writing is visible on every page.
_next_page=layout.next_step(page,NAV)
if _next_page:
    st.divider()
    _next_info=layout.page_info(_next_page)
    _c1,_c2=st.columns([3,1])
    _c1.caption(f"Next step: {_next_info.label}. {_next_info.purpose}")
    if _c2.button(f"Go to {_next_info.label}",key="next_step_"+page,use_container_width=True):
        st.session_state.page=_next_page; st.rerun()

st.sidebar.caption("Build: Research Workspace · Phase 1.4")
