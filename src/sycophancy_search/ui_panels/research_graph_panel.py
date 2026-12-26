"""The Research graph: a clickable flowchart with guided add, edit, move and delete."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import streamlit as st
import streamlit.components.v1 as components

from .. import deliverables as dv
from .. import local_chat_client
from ..research_map import planner, source_search, versions
from ..research_map.service import ResearchMapService
from ..research_map.store import ResearchMapStore
from ..safe_links import safe_external_url
from ..unified_research_item import UnifiedResearchItem

_flowchart = components.declare_component(
    "research_map_flowchart", path=str(Path(__file__).parent.parent / "research_map_frontend"))

TOPIC, SOURCE = "A topic or question", "A paper or source"
ONLINE, SAVED, MANUAL = "Search online", "My saved papers", "Add it myself"
STATUSES = ["active", "parked", "completed", "rejected"]


def _when(stamp: str) -> str:
    return str(stamp or "")[:16].replace("T", " ") + " UTC"


def _flash(text: str) -> None:
    st.session_state["rg_notice"] = text


def _choose_map(store: ResearchMapStore, pid: str) -> str:
    rows = {row["id"]: row for row in store.list_maps()}
    key = "research_map_open_" + pid
    wanted = st.session_state.pop("rg_open_next", None)
    if wanted in rows:
        st.session_state[key] = wanted
    elif st.session_state.get(key) not in rows:
        active = st.session_state.get("active_research_map_id")
        st.session_state[key] = active if active in rows else next(iter(rows))

    def name(map_id: str) -> str:
        row = rows[map_id]
        created = store.get(map_id).created_at
        return f"{row['title']} · created {_when(created)} · {row['node_count']} boxes · {map_id[-4:]}"

    chosen = st.selectbox("Choose a map", list(rows), format_func=name, key=key)
    st.session_state["active_research_map_id"] = chosen
    return chosen


def _create(service: ResearchMapService, store: ResearchMapStore, pid: str, papers: list[dict]) -> None:
    if not papers:
        st.info("Save at least one paper to this project before creating a research map.")
        return
    labels = [f"{x.get('title') or 'Untitled paper'} · {x.get('doi') or 'No DOI'}" for x in papers]
    index = st.selectbox("Start a map from a saved paper", range(len(papers)), format_func=lambda i: labels[i],
                         key="research_map_seed_" + pid)
    paper = papers[index]
    existing = None
    for row in store.list_maps():
        saved = store.get(row["id"])
        root = saved.nodes[saved.root_node_id].paper
        if (paper.get("doi") and root.get("doi") == paper.get("doi")) or root.get("title") == paper.get("title"):
            existing = saved.id
            break

    def make() -> None:
        created = service.create_from_saved_paper(paper)
        st.session_state["rg_open_next"] = created.id
        st.session_state.pop("rg_ask_duplicate", None)
        _flash("Research map created and saved.")

    if st.button("Create research map", key="create_research_map_" + pid):
        if existing:
            st.session_state["rg_ask_duplicate"] = existing
        else:
            make()
    if existing and st.session_state.get("rg_ask_duplicate") == existing:
        st.warning("You already have a map for this paper.")
        left, right = st.columns(2)
        if left.button("Open it", key="rg_open_existing"):
            st.session_state["rg_open_next"] = existing
            st.session_state.pop("rg_ask_duplicate")
        right.button("Create another", key="rg_create_another", on_click=make)


def _history(service: ResearchMapService, map_id: str, can_edit: bool) -> None:
    rows = versions.list_versions(service, map_id)
    with st.expander(f"Version history ({len(rows)})"):
        if not rows:
            st.caption("A version is kept each time you change the map here.")
            return
        names = {r["number"]: f"Version {r['number']} · {r['label']} · {_when(r['at'])}" for r in rows}
        number = st.selectbox("Version", list(names), format_func=names.get, key="rg_version_" + map_id)
        if st.button("Restore this version", key="rg_restore_" + map_id, disabled=not can_edit):
            versions.restore_version(service, map_id, number)
            _flash(f"Version {number} restored.")
            st.rerun()


def _flow(research_map: Any, map_id: str) -> str:
    """Draw the chart and return the selected box."""
    key, flow_key = "rg_selected_" + map_id, "rg_flow_" + map_id
    wanted = st.session_state.pop("rg_select_next", None)
    click = st.session_state.get(flow_key)
    if wanted in research_map.nodes:
        st.session_state[key] = wanted
    elif isinstance(click, dict) and click.get("nonce") != st.session_state.get("rg_click_seen"):
        st.session_state["rg_click_seen"] = click.get("nonce")
        if click.get("id") in research_map.nodes:
            st.session_state[key] = click["id"]
    if st.session_state.get(key) not in research_map.nodes:
        st.session_state[key] = research_map.root_node_id
    linked = {e.target_id for e in research_map.edges}
    _flowchart(nodes=[{"id": n.id, "title": n.title, "source": planner.is_source(n),
                       "parent": None if n.id not in linked else ""} for n in research_map.nodes.values()
                      if n.id in linked or n.id == research_map.root_node_id],
               links=[[e.source_id, e.target_id] for e in research_map.edges],
               selected=st.session_state[key], key=flow_key, default=None)
    return st.selectbox("Selected box (or click it in the chart)", list(research_map.nodes),
                        format_func=lambda i: research_map.nodes[i].title, key=key)


class _Add:
    """The Add tab: what, then details, then where. Each step appears after the one before."""

    def __init__(self, service, research_map, selected: str, can_edit: bool):
        self.service, self.map, self.selected, self.can_edit = service, research_map, selected, can_edit
        self.turn = st.session_state.setdefault("rg_turn", 0)  # a new turn empties the boxes

    def key(self, name: str) -> str:
        return f"rg_{name}_{self.turn}"

    def where(self, topic: bool) -> str:
        title = self.map.nodes[self.selected].title
        options = {"under": f"Under “{title}”"}
        if self.selected != self.map.root_node_id:
            options["new"] = "As a new main branch"
            if topic:
                options["above"] = "Above the selected box, as its parent"
        return st.radio("Where should it go?", list(options), format_func=options.get, key=self.key("where"))

    def done(self, label: str, action, *args, **kwargs) -> None:
        node = versions.change(self.service, self.map.id, label, action, *args, **kwargs)
        st.session_state["rg_select_next"] = node.id
        st.session_state["rg_turn"] += 1
        st.session_state.pop("rg_found", None)
        _flash("Added to your map.")
        st.rerun()

    def parent(self, where: str) -> str:
        return self.map.root_node_id if where == "new" else self.selected

    def render(self, papers: list[dict], allowed: Callable[[], bool]) -> None:
        what = st.radio("What are you adding?", [TOPIC, SOURCE], index=None, horizontal=True, key=self.key("what"))
        if what == TOPIC:
            name = st.text_input("Name", key=self.key("topic_name"))
            why = st.text_area("Why it matters (optional)", key=self.key("topic_why"), height=80)
            where = self.where(True)
            if st.button("Add to map", key="rg_add_topic", disabled=not self.can_edit):
                if not name.strip():
                    st.warning("Type a name first.")
                elif where == "above":
                    self.done("Added a parent box", self.service.insert_above, self.map.id, self.selected,
                              name.strip(), why)
                else:
                    self.done("Added a topic", self.service.add_direction, self.map.id, self.parent(where),
                              name.strip(), why)
        elif what == SOURCE:
            how = st.radio("Where is it?", [ONLINE, SAVED, MANUAL], horizontal=True, key=self.key("how"))
            {ONLINE: self.online, SAVED: self.saved, MANUAL: self.manual}[how](*(
                [allowed] if how == ONLINE else [papers] if how == SAVED else []))

    def attach(self, payload: dict[str, Any]) -> None:
        for node in self.map.nodes.values():
            paper = node.paper
            if (payload.get("record_id") and paper.get("record_id") == payload["record_id"]) or (
                    payload.get("doi") and str(paper.get("doi", "")).casefold() == payload["doi"].casefold()):
                st.warning(f"Already on the map: {node.title}")
                return
        where = st.session_state[self.key("where")]
        self.done("Added a source", self.service.attach_research_item, self.map.id, self.parent(where), payload)

    def online(self, allowed: Callable[[], bool]) -> None:
        kind_col, query_col = st.columns([1, 3])
        kind = kind_col.selectbox("Type", list(source_search.TYPES), key=self.key("type"))
        query = query_col.text_input("Search by name, DOI or link", key=self.key("query"))
        only_doi = st.checkbox("Only confirmed DOI", key=self.key("only_doi"))
        only_open = st.checkbox("Only open licence", key=self.key("only_open"))
        if st.button("Search", key="rg_search"):
            if not query.strip():
                st.warning("Type a name, DOI or link first.")
            elif allowed():
                with st.spinner("Searching and checking DOIs and licences"):
                    try:
                        st.session_state["rg_found"] = source_search.search(query, kind)
                    except Exception as exc:
                        st.error(f"Search failed: {type(exc).__name__}: {exc}")
        found = st.session_state.get("rg_found")
        if not found:
            return
        for note in found["notes"]:
            st.caption(note)
        shown = [(i, r) for i, r in enumerate(found["results"])
                 if (not only_doi or r["doi_check"] == "DOI confirmed") and (not only_open or r["open_licence"])]
        if not shown:
            st.caption("No matches. Try a different search, or turn a switch off.")
            return
        picked = st.radio("Results", [i for i, _ in shown], index=None, key=self.key("result"),
                          format_func=lambda i: found["results"][i]["title"],
                          captions=[f"{next((k for k, v in source_search.TYPES.items() if v == r['facet']), r['facet'])}"
                                    f" · {r['doi_check']} · {r['licence_label']}" for _, r in shown])
        st.caption("A confirmed DOI does not mean the work is good. Licence labels are not legal advice.")
        if picked is None:
            return
        link = safe_external_url(found["results"][picked].get("url"))
        if link:
            st.link_button("Open source", link)
        self.where(False)
        if st.button("Add to map", key="rg_add_found", disabled=not self.can_edit):
            self.attach(found["results"][picked])

    def saved(self, papers: list[dict]) -> None:
        if not papers:
            st.caption("This project has no saved papers yet.")
            return
        index = st.selectbox("Saved paper", range(len(papers)), key=self.key("saved"),
                             format_func=lambda i: papers[i].get("title") or "Untitled paper")
        where = self.where(False)
        if st.button("Add to map", key="rg_add_saved", disabled=not self.can_edit):
            self.done("Added a saved paper", self.service.attach_saved_paper, self.map.id, self.parent(where),
                      papers[index])

    def manual(self) -> None:
        kind = st.selectbox("Type", [k for k in source_search.TYPES if k != "All"], key=self.key("manual_type"))
        name = st.text_input("Name", key=self.key("manual_name"))
        link = st.text_input("Web link (optional)", key=self.key("manual_link"))
        why = st.text_input("Why is it useful? (optional)", key=self.key("manual_why"))
        self.where(False)
        if st.button("Add to map", key="rg_add_manual", disabled=not self.can_edit):
            if not name.strip():
                st.warning("Type a name first.")
            elif link.strip() and not safe_external_url(link.strip()):
                st.warning("Enter a web link starting with https://, or leave it empty.")
            else:
                item = UnifiedResearchItem.from_native(
                    {"title": name.strip(), "description": why, "source_url": link.strip()},
                    facet=source_search.TYPES[kind], provider="added by you")
                payload = item.to_map_payload()
                payload.update({"url": link.strip(), "abstract": why, "doi": ""})
                self.attach(payload)


def _details(node: Any, bookmark: Callable) -> None:
    if node.description:
        st.write(node.description)
    elif node.paper.get("summary"):
        st.write(str(node.paper["summary"])[:600])
    facts = [f"Status: {node.status}"]
    if node.paper.get("doi"):
        facts.append("DOI: " + str(node.paper["doi"]))
    facts += [node.paper[k] for k in ("doi_check", "licence_label") if node.paper.get(k)]
    st.caption(" · ".join(facts))
    if node.paper.get("title"):
        bookmark(node.paper, "map_" + node.id)


def _edit_tabs(service, research_map, selected: str, papers, can_edit: bool, allowed) -> None:
    node, root = research_map.nodes[selected], research_map.root_node_id
    add, edit, move, delete = st.tabs(["Add", "Edit", "Move", "Delete"])
    with add:
        _Add(service, research_map, selected, can_edit).render(papers, allowed)
    with edit:
        name = st.text_input("Name", node.title, key="rg_edit_name_" + selected)
        why = st.text_area("Why it matters", node.description, key="rg_edit_why_" + selected, height=80)
        status = st.selectbox("Status", STATUSES, index=STATUSES.index(node.status), key="rg_edit_status_" + selected)
        if st.button("Save changes", key="rg_save", disabled=not can_edit):
            if not name.strip():
                st.warning("Type a name first.")
            else:
                versions.change(service, research_map.id, "Edited a box", service.update_node, research_map.id,
                                selected, title=name.strip(), description=why, status=status)
                _flash("Saved.")
                st.rerun()
    with move:
        if selected == root:
            st.caption("The main paper stays at the start.")
        else:
            below = {n.id for n in planner.branch(research_map, selected)}
            target = st.selectbox("Put it under", [i for i in research_map.nodes if i not in below],
                                  format_func=lambda i: research_map.nodes[i].title, key="rg_move_to_" + selected)
            if st.button("Move", key="rg_move", disabled=not can_edit):
                relation = next((e.relation for e in research_map.edges if e.target_id == selected), "explores")
                versions.change(service, research_map.id, "Moved a box", service.move_node, research_map.id,
                                selected, target, relation)
                _flash("Moved.")
                st.rerun()
    with delete:
        if selected == root:
            st.caption("The main paper can’t be deleted.")
        else:
            count = len(planner.branch(research_map, selected))
            st.caption(f"Removes {count} box(es): this one and everything under it. Version history can restore them.")
            sure = st.checkbox("Yes, delete", key="rg_sure_" + selected)
            if st.button("Delete", key="rg_delete", disabled=not (sure and can_edit)):
                versions.change(service, research_map.id, "Deleted a box", service.delete_branch,
                                research_map.id, selected)
                _flash("Deleted.")
                st.rerun()


def _suggestions(service, research_map, project: dict, can_edit: bool) -> None:
    st.markdown("#### Suggested search directions")
    found = planner.suggested_directions(project.get("searches", []), research_map)
    if not found:
        st.caption("No new suggestions. They come from the searches saved in this project.")
    for index, row in enumerate(found[:6]):
        text, button = st.columns([4, 1])
        text.write(row["title"])
        if button.button("Add to map", key=f"rg_suggest_{index}", disabled=not can_edit):
            versions.change(service, research_map.id, "Added a suggestion", service.add_direction, research_map.id,
                            research_map.root_node_id, row["title"], row["description"], source="PRI",
                            pri_payload=row["payload"], relation="PRI_suggested")
            _flash("Added as a new main branch.")
            st.rerun()


def _coverage(research_map) -> None:
    st.markdown("#### Coverage")
    st.caption("A checklist of what is on your map, 25% each: a source, a second source, a follow-up question, "
               "marked completed. It does not measure how much research exists.")
    stamp = (research_map.id, research_map.updated_at)
    if st.button("Check coverage", key="rg_coverage"):
        result: dict[str, Any] = {"stamp": stamp, "rows": planner.coverage(research_map), "comments": [], "note": ""}
        client = local_chat_client.from_env()
        if not result["rows"]:
            pass
        elif not client.available():
            result["note"] = f"For AI comments, install Ollama and run `ollama pull {client.model}`."
        else:
            with st.spinner("The local model is reading your topics"):
                try:
                    result["comments"] = planner.ai_comments(client, research_map)
                except Exception as exc:
                    result["note"] = f"AI comments unavailable: {type(exc).__name__}."
        st.session_state["rg_coverage_result"] = result
    result = st.session_state.get("rg_coverage_result")
    if not result or result["stamp"] != stamp:
        return
    if not result["rows"]:
        st.caption("Add a topic under the main paper first.")
    for row in result["rows"]:
        st.progress(row["percent"], text=f"{row['topic']}: {row['percent']}%")
        st.caption("Missing: " + ", ".join(row["missing"]) if row["missing"] else "Checklist complete")
    if result["comments"]:
        st.markdown("**Comments from your local AI model (check them yourself)**")
        for row in result["comments"]:
            st.text(f"{row['topic']}: {row['comment']}")
    if result["note"]:
        st.caption(result["note"])


def _arrange(service, research_map, project: dict, can_edit: bool) -> None:
    st.markdown("#### Arrange for a deliverable")
    name = st.selectbox("Deliverable", dv.DELIVERABLES, format_func=dv.label_for, key="rg_deliverable")
    parts = dv.plan_for(project, name)["parts"]
    order = [p["title"] for p in parts]
    preview, keep = st.columns(2)
    marker = (research_map.id, name)
    if preview.button("Preview arrangement", key="rg_preview"):
        st.session_state["rg_arranging"] = marker
    if keep.button("Save as is", key="rg_keep", disabled=not can_edit):
        versions.save_version(service, research_map.id, "Saved as is")
        _flash("Saved as a version.")
        st.rerun()
    if st.session_state.get("rg_arranging") != marker:
        return
    proposal = planner.propose_arrangement(research_map, parts)
    if not proposal:
        st.caption("Add a topic under the main paper first.")
        return
    st.caption("A first guess from matching words. Correct any section; nothing moves until you accept.")
    choices = {}
    for topic_id, guess in proposal.items():
        options = [planner.LEAVE] + order
        choices[topic_id] = st.selectbox(research_map.nodes[topic_id].title, options, index=options.index(guess),
                                         key=f"rg_section_{name}_{topic_id}")
    if st.button("Accept arrangement", key="rg_accept", disabled=not can_edit):
        versions.change(service, research_map.id, "Arranged for " + name, planner.apply_arrangement, service,
                        research_map.id, name, order, choices)
        st.session_state.pop("rg_arranging")
        _flash("Arranged and saved as a new version.")
        st.rerun()


def render(workspace_root: Path, project: dict, *, can_edit: bool, allowed: Callable[[], bool],
           bookmark: Callable) -> None:
    pid = project["id"]
    st.subheader("Research graph")
    st.caption("Plan your research as a flowchart. Changes are saved on this computer and can be undone.")
    store = ResearchMapStore(Path(workspace_root) / "research_maps" / pid)
    service = ResearchMapService(store)
    papers = project.get("saved_items", [])
    notice = st.empty()
    if can_edit:
        _create(service, store, pid, papers)
    if st.session_state.get("rg_notice"):
        notice.success(st.session_state.pop("rg_notice"))
    if not store.list_maps():
        st.caption("No research maps exist yet. Create one from a saved paper above.")
        return
    map_id = _choose_map(store, pid)
    research_map = store.get(map_id)
    st.caption(f"Updated {_when(research_map.updated_at)} · {len(research_map.nodes)} boxes")
    _history(service, map_id, can_edit)
    selected = _flow(research_map, map_id)
    _details(research_map.nodes[selected], bookmark)
    _edit_tabs(service, research_map, selected, papers, can_edit, allowed)
    _suggestions(service, research_map, project, can_edit)
    _coverage(research_map)
    _arrange(service, research_map, project, can_edit)
    st.download_button("Export research map JSON", json.dumps(service.export(map_id), ensure_ascii=False, indent=2),
                       file_name="research-map.json", mime="application/json", key="research_map_json_export")
    st.download_button("Export research map Mermaid", service.to_mermaid(map_id),
                       file_name="research-map.mmd", mime="text/plain", key="research_map_mermaid_export")
