"""Plan & Write for one deliverable: saved research, and one outline with its drafts."""
from __future__ import annotations

import json
from typing import Any, Callable

import streamlit as st

from .. import deliverables as dv
from .. import draft_autosave
from .. import llm_markdown
from .. import manuscript_assistant as ma
from .. import source_check as sc
from .. import workspace_layout as layout
from .saved_paper_panel import latest_analysis
from ..local_chat_client import DEFAULT_MODEL
from ..local_claim_verifier import local_verifier_status
from ..research_sessions import load_draft, save_draft
from ..roadmap import build_roadmap
from ..roadmap_export import roadmap_markdown, roadmap_pdf

SLOT = "manuscript"


def deliverable_picker(store, project: dict[str, Any]) -> str:
    """The dropdown that decides what the page is writing; remembered per project."""
    pid = project["id"]
    key = f"write_deliverable_{pid}"
    current = (project.get("writing") or {}).get("current")
    if key not in st.session_state:
        st.session_state[key] = current if current in dv.DELIVERABLES else dv.DELIVERABLES[0]

    def remember() -> None:
        fresh = store.get_project(pid)
        fresh.setdefault("writing", {})["current"] = st.session_state[key]
        store.update_project(fresh)

    return st.selectbox("Deliverable", dv.DELIVERABLES, key=key, format_func=dv.label_for, on_change=remember)


class _Page:
    """One render of the workspace for a project and deliverable."""

    def __init__(self, store, pid: str, name: str, scope: str, can_edit: bool):
        self.store, self.pid, self.name, self.scope, self.can_edit = store, pid, name, scope, can_edit
        self.open_key = f"write_open_{pid}_{name}"
        self.queue_key = f"write_queue_{pid}_{name}"
        self.notice_key = f"write_notice_{pid}_{name}"

    # -------------------------------------------------------------- storage
    def project(self) -> dict[str, Any]:
        return self.store.get_project(self.pid)

    def plan(self) -> dict[str, Any]:
        return dv.plan_for(self.project(), self.name)

    def save_plan(self, plan: dict[str, Any]) -> None:
        project = self.project()
        writing = project.setdefault("writing", {})
        writing["current"] = self.name
        writing.setdefault("plans", {})[self.name] = plan
        self.store.update_project(project)

    def values(self) -> dict[str, Any]:
        return load_draft(self.store, self.scope, self.pid, SLOT)

    def widget(self, part: dict[str, Any], what: str) -> str:
        return f"write_editor_{self.pid}_{self.name}_{part['id']}_{what}"

    def write(self, part: dict[str, Any], what: str, text: str) -> None:
        """Save a box's text and drop the widget's old value so it reloads."""
        save_draft(self.store, self.scope, self.pid, {dv.field(self.name, part, what): text}, slot=SLOT)
        st.session_state.pop(self.widget(part, what), None)

    # -------------------------------------------------------------- actions
    def open_part(self, plan: dict[str, Any]) -> dict[str, Any] | None:
        first = plan["parts"][0]["id"] if plan["parts"] else None
        wanted = st.session_state.get(self.open_key, first)
        return next((x for x in plan["parts"] if x["id"] == wanted), None)

    def toggle(self, part_id: str, is_open: bool) -> None:
        st.session_state[self.open_key] = None if is_open else part_id

    def move_up(self, part_id: str) -> None:
        plan = self.plan()
        parts = plan["parts"]
        index = next((i for i, x in enumerate(parts) if x["id"] == part_id), 0)
        if index:
            parts[index - 1], parts[index] = parts[index], parts[index - 1]
            self.save_plan(plan)

    def remove_part(self, part_id: str) -> None:
        plan = self.plan()
        plan["removed"] += [x for x in plan["parts"] if x["id"] == part_id]
        plan["parts"] = [x for x in plan["parts"] if x["id"] != part_id]
        self.save_plan(plan)

    def restore_part(self, part_id: str) -> None:
        plan = self.plan()
        plan["parts"] += [x for x in plan["removed"] if x["id"] == part_id]
        plan["removed"] = [x for x in plan["removed"] if x["id"] != part_id]
        self.save_plan(plan)

    def add_part(self) -> None:
        plan = self.plan()
        used = [int(x["id"][1:]) for x in plan["parts"] + plan["removed"]]
        part_id = f"p{max(used, default=-1) + 1}"
        plan["parts"].append({"id": part_id, "title": f"New {dv.unit(self.name).lower()}", "purpose": "", "papers": []})
        self.save_plan(plan)
        st.session_state[self.open_key] = part_id

    def rename(self, part_id: str, key: str) -> None:
        title = " ".join(st.session_state.get(key, "").split())
        plan = self.plan()
        for part in plan["parts"]:
            if part["id"] == part_id and title:
                part["title"] = title
        self.save_plan(plan)

    def set_papers(self, part_id: str, chosen: list[str]) -> None:
        plan = self.plan()
        for part in plan["parts"]:
            if part["id"] == part_id:
                part["papers"] = list(chosen)
        self.save_plan(plan)
        for item_id in chosen:
            self.store.assign_item_deliverable(self.pid, item_id, self.name)

    def add_paper(self, item_id: str) -> None:
        plan = self.plan()
        part = self.open_part(plan)
        self.store.assign_item_deliverable(self.pid, item_id, self.name)
        if part:
            self.set_papers(part["id"], list(dict.fromkeys(part["papers"] + [item_id])))
            st.session_state.pop(f"write_papers_{self.pid}_{self.name}_{part['id']}", None)

    def remove_paper(self, item_id: str) -> None:
        plan = self.plan()
        for part in plan["parts"] + plan["removed"]:
            part["papers"] = [x for x in part["papers"] if x != item_id]
            st.session_state.pop(f"write_papers_{self.pid}_{self.name}_{part['id']}", None)
        self.save_plan(plan)
        self.store.remove_item_from_deliverable(self.pid, item_id, self.name)

    def queue(self, part_ids: list[str]) -> None:
        st.session_state[self.queue_key] = part_ids

    # -------------------------------------------------------------- drafting
    def run_queue(self, client: Any, allowed: Callable[[], bool]) -> None:
        """Draft the queued parts. Runs before any box is drawn, so boxes can be refilled."""
        wanted = st.session_state.pop(self.queue_key, None)
        if not wanted or client is None or not allowed():
            return
        plan = self.plan()
        values = self.values()
        items = [{**x, "researcher_note": values.get(f"note:{x.get('id')}", "")}
                 for x in self.project().get("saved_items", [])]
        brief = {x: values.get(f"brief:{self.name}:{x}", "") for x in ("who", "size", "msg")}
        draftable = [x for x in plan["parts"] if dv.can_draft(x)]
        words = dv.target_words(self.name, brief["size"], len(draftable))
        notices: list[str] = []
        todo = [x for x in draftable if x["id"] in wanted]
        for number, part in enumerate(todo, 1):
            try:
                with st.spinner(f"Drafting {part['title']} ({number} of {len(todo)}) with the local model…"):
                    result = dv.draft_part(client, self.name, part, dv.sources_for(part, items, self.name),
                                           brief=brief, words=words,
                                           key_points=values.get(dv.field(self.name, part, "points"), ""))
            except ValueError as exc:
                notices.append(f"{part['title']}: {exc}")
                continue
            except Exception as exc:  # the model being down or slow must not lose the page
                notices.append(f"{part['title']}: the local model call failed ({type(exc).__name__}).")
                break
            current = self.values()
            boxes = [x for x in ("title", "draft", "notes") if result.get(x)]
            if any(str(current.get(dv.field(self.name, part, x)) or "").strip() for x in boxes):
                st.session_state[f"write_suggestion_{self.pid}_{self.name}_{part['id']}"] = result
            else:
                for what in boxes:
                    self.write(part, what, result[what])
                self.mark_drafted(part)
            notices += [f"{part['title']}: {x}" for x in result["warnings"]]
        st.session_state[self.notice_key] = notices

    def mark_drafted(self, part: dict[str, Any]) -> None:
        project = self.project()
        writing = project.setdefault("writing", {})
        writing["model_drafted"] = sorted(set(writing.get("model_drafted", [])) | {dv.field(self.name, part, "draft")})
        self.store.update_project(project)

    def use_suggestion(self, part: dict[str, Any], key: str, replace: bool) -> None:
        result = st.session_state.pop(key, None)
        if not result:
            return
        current = self.values()
        for what in ("title", "draft", "notes"):
            new = result.get(what)
            if not new:
                continue
            old = str(current.get(dv.field(self.name, part, what)) or "").strip()
            if old and not replace:
                new = old if what == "title" else old + "\n\n" + new
            self.write(part, what, new)
        self.mark_drafted(part)


def render_library(page: _Page, plan: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Saved papers grouped by where this deliverable uses them; returns the selected one."""
    st.markdown("#### Saved research")
    if not items:
        st.info("Save papers from New Research to populate the library.")
    by_id = {x.get("id"): x for x in items}
    unit = dv.unit(page.name)
    seen: set[str] = set()

    def row(item: dict[str, Any], group: str, *, used: bool) -> None:
        item_id = item.get("id")
        key = f"write_lib_{item_id}" + (f"_{group}" if item_id in seen else "")
        seen.add(item_id)
        with st.container(border=st.session_state.get("write_selected_paper") == item_id):
            if st.button((item.get("title") or "Untitled paper")[:60], key=key, use_container_width=True):
                st.session_state["write_selected_paper"] = item_id
                st.rerun()
            st.caption(f"{item.get('year') or ''} · {item.get('doi') or ''}".strip(" ·") or "No metadata")
            if page.can_edit:
                if used:
                    st.button("Remove", key=f"write_drop_{item_id}_{group}", type="tertiary",
                              on_click=page.remove_paper, args=(item_id,),
                              help="Take this paper out of this deliverable")
                else:
                    st.button("Add", key=f"write_add_{item_id}", on_click=page.add_paper, args=(item_id,),
                              help=f"Add to this deliverable and the open {unit.lower()}")

    placed: set[str] = set()
    for number, part in enumerate(plan["parts"], 1):
        mine = [by_id[x] for x in part["papers"] if x in by_id]
        if mine:
            st.caption(f"**{unit} {number}: {part['title']}**")
            for item in mine:
                row(item, part["id"], used=True)
                placed.add(item.get("id"))
    loose = [x for x in items if x.get("id") not in placed and page.name in (x.get("deliverables") or [])]
    if loose:
        st.caption(f"**In this deliverable, no {unit.lower()} yet**")
        for item in loose:
            row(item, "loose", used=True)
    others = [x for x in items if x.get("id") not in placed and x not in loose]
    if others:
        st.caption("**Not used in this deliverable yet**")
        for item in others:
            row(item, "other", used=False)

    selected = by_id.get(st.session_state.get("write_selected_paper"))
    if selected:
        st.divider()
        st.markdown(f"**{(selected.get('title') or 'Untitled')[:50]}**")
        if page.can_edit and selected.get("id") not in placed and selected in loose:
            st.button("Add to the open " + unit.lower(), key="write_add_selected",
                      on_click=page.add_paper, args=(selected.get("id"),))
        if selected.get("abstract"):
            with st.expander("Abstract", expanded=False):
                st.write(selected["abstract"])
        if selected.get("authors"):
            st.caption(f"Authors: {selected['authors']}")
        note_key = f"write_note_input_{selected.get('id')}"
        binding = draft_autosave.restore(page.store, page.scope, page.pid, SLOT,
                                         {note_key: f"note:{selected.get('id')}"}, name="note")
        st.text_area("Notes on this paper", key=note_key, height=100)
        draft_autosave.indicator(page.store, page.scope, binding, [note_key])
    return selected


def render_brief(page: _Page, values: dict[str, Any]) -> None:
    shape = dv.kind(page.name)
    keys = {x: f"write_brief_{page.pid}_{page.name}_{x}" for x in ("who", "size", "msg")}
    size_label = {"write": "Target length (words)", "audio": "Running time (minutes)",
                  "slides": "Talk length (minutes)", "llm": ""}[shape]
    summary = [str(values.get(f"brief:{page.name}:{x}") or "").strip() for x in ("who", "size", "msg")]
    if summary[1]:
        summary[1] += " words" if shape == "write" else " minutes"
    if shape == "llm":
        summary[1] = ""
    binding = draft_autosave.restore(page.store, page.scope, page.pid, SLOT,
                                     {keys[x]: f"brief:{page.name}:{x}" for x in keys}, name="brief")
    with st.expander("Brief", expanded=False):
        left, right = st.columns(2)
        left.text_input("Listener" if shape == "audio" else "Audience", key=keys["who"])
        if shape == "llm":
            right.caption("Length: always under 250 words.")
        else:
            right.text_input(size_label, key=keys["size"])
        st.text_input("Main question or message", key=keys["msg"])
        draft_autosave.indicator(page.store, page.scope, binding, list(keys.values()))
    st.caption(" · ".join(x for x in summary if x) or "Audience, length and main message are not set.")


def render_part(page: _Page, part: dict[str, Any], items: list[dict[str, Any]],
                selected: dict[str, Any] | None, can_generate: bool,
                allowed: Callable[[], bool]) -> None:
    shape, unit = dv.kind(page.name), dv.unit(page.name)
    titles = {x.get("id"): x.get("title") or "Untitled paper" for x in items}
    if part.get("purpose"):
        st.caption(part["purpose"])
    if page.can_edit and shape != "llm":
        name_key = f"write_name_{page.pid}_{page.name}_{part['id']}"
        st.text_input(f"{unit} name", value=part["title"], key=name_key,
                      on_change=page.rename, args=(part["id"], name_key))
    papers_key = f"write_papers_{page.pid}_{page.name}_{part['id']}"
    if papers_key not in st.session_state:
        st.session_state[papers_key] = [x for x in part["papers"] if x in titles]
    st.multiselect("Papers for this " + unit.lower(), list(titles), format_func=titles.get, key=papers_key,
                   disabled=not page.can_edit,
                   on_change=lambda: page.set_papers(part["id"], st.session_state[papers_key]))
    boxes = ["points"] + (["title"] if shape == "slides" else []) + ["draft"] + (["notes"] if shape == "slides" else [])
    keys = {x: page.widget(part, x) for x in boxes}
    binding = draft_autosave.restore(page.store, page.scope, page.pid, SLOT,
                                     {keys[x]: dv.field(page.name, part, x) for x in boxes}, name="part")
    if shape == "llm":
        st.text_input("What should the other model do with it?", key=keys["points"],
                      placeholder="Example: check my discussion section against these findings")
    else:
        st.text_input("Key points", key=keys["points"], placeholder="What this part should cover")
    if shape == "slides":
        st.text_input("Slide title", key=keys["title"])
    heading = {"write": "Draft", "audio": "Narration script", "slides": "Slide bullets", "llm": "Markdown"}[shape]
    st.text_area(f"{heading}: {part['title']}", key=keys["draft"], height=300 if shape != "slides" else 140,
                 placeholder="Write here, or press Generate.")
    if shape == "slides":
        st.text_area(f"Speaker notes: {part['title']}", key=keys["notes"], height=140)
    draft_autosave.indicator(page.store, page.scope, binding, list(keys.values()))
    if shape == "llm":
        text = str(st.session_state.get(keys["draft"]) or "")
        count = llm_markdown.word_count(text)
        if count > llm_markdown.MAX_WORDS:
            st.warning(f"{count} words. Cut at least {count - llm_markdown.MAX_WORDS} to stay under 250.")
        elif count:
            st.caption(f"{count} words (limit: under 250).")
        if text.strip():
            st.download_button("Download .md file", text.strip() + "\n", file_name="context.md",
                               mime="text/markdown", key=f"write_llm_download_{page.pid}")
            with st.expander("Preview"):
                st.markdown(text)
    if st.session_state.get(f"write_source_check_{page.pid}") and dv.can_draft(part):
        render_source_check(page, st.session_state.get(keys["draft"], ""), part["id"], allowed)

    if dv.can_draft(part):
        st.button(f"Generate this {unit.lower()}", key=f"write_generate_{page.pid}_{part['id']}", type="primary",
                  disabled=not can_generate, on_click=page.queue, args=([part["id"]],))
    else:
        st.caption("References are built from your saved papers, so they are never generated.")
    suggestion_key = f"write_suggestion_{page.pid}_{page.name}_{part['id']}"
    suggestion = st.session_state.get(suggestion_key)
    if suggestion:
        with st.container(border=True):
            st.caption("New AI draft. Your text is unchanged until you choose.")
            st.text("\n\n".join(str(suggestion[x]) for x in ("title", "draft", "notes") if suggestion.get(x)))
            a, b, c = st.columns(3)
            a.button("Replace my text", key=suggestion_key + "_replace", on_click=page.use_suggestion,
                     args=(part, suggestion_key, True))
            if shape != "llm":  # two files in one box would not be a clean file
                b.button("Add below", key=suggestion_key + "_append", on_click=page.use_suggestion,
                         args=(part, suggestion_key, False))
            c.button("Discard", key=suggestion_key + "_discard",
                     on_click=lambda: st.session_state.pop(suggestion_key, None))
    if selected and shape != "llm":
        def insert(key=keys["draft"], text=" " + dv.paper_tag(selected)) -> None:
            st.session_state[key] = st.session_state.get(key, "") + text
        st.button(f"Insert citation: {(selected.get('doi') or selected.get('title') or '')[:40]}",
                  key=f"write_cite_{page.pid}_{part['id']}", on_click=insert)


_ICONS = {sc.MISMATCH: ":red[:material/error:]", sc.REVIEW: ":orange[:material/warning:]",
          sc.UNCHECKED: ":gray[:material/help:]", sc.NO_SOURCE: ":gray[:material/link_off:]",
          sc.MATCH: ":green[:material/check_circle:]", sc.CLEAR: ":green[:material/check:]"}


def _source_check(page: _Page, draft: str) -> list[dict[str, Any]]:
    project = page.project()
    return sc.check_draft(draft, list(project.get("saved_items", [])), project,
                          verifier=local_verifier_status()[0], spoken=dv.kind(page.name) == "audio",
                          cache=st.session_state.setdefault("write_source_check_cache", {}),
                          readings=st.session_state.setdefault("write_source_check_readings", {}))


def _ask_claude(page: _Page, draft: str) -> None:
    project = page.project()
    try:
        with st.spinner("Claude is reading the cited passages…"):
            sc.ask_model(draft, list(project.get("saved_items", [])), project, sc.model_client(),
                         st.session_state.setdefault("write_source_check_readings", {}),
                         spoken=dv.kind(page.name) == "audio")
    except Exception as exc:  # no login, usage limit or a bad reply must not lose the page
        st.error(f"Claude could not check: {type(exc).__name__}: {exc}")


def _partly_read(page: _Page, titles: set[str]) -> list[str]:
    """Cited papers whose full-paper analysis did not read every page."""
    out = []
    for item in page.project().get("saved_items", []):
        title = item.get("title") or "Untitled paper"
        info = (latest_analysis(item) or {}).get("provenance") or {}
        read, total = info.get("pages_read"), info.get("pages_total")
        if title in titles and isinstance(read, int) and isinstance(total, int) and read < total:
            out.append(f"Only {read} of {total} pages were read in the analysis of: {title[:80]}")
    return out


def render_source_check(page: _Page, draft: str, part_id: str, allowed: Callable[[], bool]) -> None:
    """One row per sentence: the finding, why, and the passage it was compared with."""
    if st.button("Check meaning with Claude", key=f"write_source_claude_{page.pid}_{part_id}",
                 help="Sends your cited sentences and the cited paper's text to a strong Claude model "
                      "through your Claude login. Uses more of your plan than other checks.") \
            and allowed():
        _ask_claude(page, draft)
    results = _source_check(page, draft)
    if not results:
        st.caption("Source check: nothing to check yet.")
        return
    count = sum(x["status"] in sc.NEEDS_ATTENTION for x in results)
    st.markdown(f"**Source check: {count} of {len(results)} sentences to look at**")
    for message in _partly_read(page, {x["paper"] for x in results if x["paper"]}):
        st.warning(message)
    for result in results:
        with st.container(border=True):
            text, chip = st.columns([0.8, 0.2])
            text.markdown(f"{_ICONS[result['status']]} {sc.LABELS[result['status']]}")
            text.text(result["sentence"])
            for reason in result["reasons"]:
                text.caption(reason)
            if result.get("suggestion"):
                text.caption("Suggested wording (check it yourself):")
                text.text(result["suggestion"])
            if result["passage"]:
                label = f"p. {result['page']}" if result["page"] else (
                    "Abstract" if result["basis"] == "ABSTRACT_ONLY" else "Source")
                with chip.popover(label):
                    st.text(result["paper"])
                    if result["document"]:
                        st.text(result["document"])
                    st.text(result["passage"])


def render_export_check(page: _Page, sections: list[dict[str, Any]]) -> None:
    found = [(x["heading"], r) for x in sections for r in _source_check(page, x.get("draft", ""))
             if r["status"] in sc.NEEDS_ATTENTION]
    if not found:
        st.caption("Source check found nothing to look at in the drafts.")
        return
    st.warning(f"Before you export: {len(found)} sentences to check.")
    with st.expander("Show them"):
        for heading, result in found:
            st.text(f"{heading}: {sc.LABELS[result['status']]}\n{result['sentence']}")


def _export_menu(page: _Page, project: dict[str, Any], name: str, text: str, sections: list[dict[str, Any]]) -> None:
    """Every Plan & Write download behind one button: what you wrote, and the research plan."""
    roadmap = build_roadmap(dv.mode_for(name), project)
    inventory, references = layout.evidence_inventory(project), layout.reference_list(project)
    with st.popover("Export", use_container_width=True):
        if st.session_state.get(f"write_source_check_{page.pid}"):
            render_export_check(page, sections)
        st.markdown("**My manuscript**")
        st.caption("What you have written")
        st.download_button("Markdown", text or "No content yet.", file_name="manuscript.md",
                           mime="text/markdown", key=f"write_export_md_{page.pid}")
        st.divider()
        st.markdown("**Research plan**")
        st.caption("Steps, sources, evidence and references. It contains no generated prose.")
        st.download_button("PDF", roadmap_pdf(roadmap, inventory, references), file_name="research-plan.pdf",
                           mime="application/pdf", key="write_plan_export_pdf")
        st.download_button("Markdown", roadmap_markdown(roadmap, inventory, references),
                           file_name="research-plan.md", mime="text/markdown", key="write_plan_export_md")
        with st.expander("Advanced (JSON files)"):
            st.download_button("Manuscript JSON", json.dumps({"deliverable": name, "sections": sections,
                               "references": references}, ensure_ascii=False, indent=2),
                               file_name="manuscript.json", key=f"write_export_json_{page.pid}")
            st.download_button("Research plan JSON", json.dumps({**roadmap, "evidence": inventory,
                               "references": references}, ensure_ascii=False, indent=2, default=str),
                               file_name="research-plan.json", key="write_plan_export_json")


def render(store, project: dict[str, Any], name: str, *, draft_scope: str = "local", can_edit: bool = True,
           allowed: Callable[[], bool] = lambda: True) -> None:
    page = _Page(store, project["id"], name, draft_scope, can_edit)
    client = ma.default_client(getattr(store, "root", None))
    page.run_queue(client, allowed)
    project = page.project()
    items = list(project.get("saved_items", []))
    plan = page.plan()
    unit = dv.unit(name)

    left, centre = st.columns([1, 2.4])
    with left:
        selected = render_library(page, plan, items)
    with centre:
        st.markdown(f"#### {dv.label_for(name).split(' · ', 1)[1]}")
        head = st.columns(2, vertical_alignment="center")
        export_slot = head[1].container()  # filled below, once this run's text has been read
        values = page.values()
        empty = [x["id"] for x in plan["parts"]
                 if dv.can_draft(x) and not str(values.get(dv.field(name, x, "draft")) or "").strip()]
        head[0].button("Generate all", key=f"write_generate_all_{page.pid}", disabled=client is None or not empty,
                       use_container_width=True,
                       on_click=page.queue, args=(empty,), help="Drafts every empty part. Your text is never overwritten.")
        if client is None:
            st.caption(f"Generate needs the local model. Install Ollama, then run `ollama pull {DEFAULT_MODEL}`.")
        else:
            st.caption("Drafts come from your local model, using paper abstracts and your focus notes. "
                       "Check every claim.")
        for notice in st.session_state.get(page.notice_key, []):
            st.warning(notice)
        st.toggle("Source check", key=f"write_source_check_{page.pid}",
                  help="Flags sentences that may not say what their cited source says. Read the source yourself.")
        if st.session_state.get(f"write_source_check_{page.pid}") and local_verifier_status()[0] is None:
            st.caption("Rules run as you write and miss reworded errors. Use Check meaning with Claude as well.")
        render_brief(page, values)
        opened = page.open_part(plan)
        for number, part in enumerate(plan["parts"], 1):
            is_open = bool(opened) and part["id"] == opened["id"]
            with st.container(border=True):
                row = st.columns([0.72, 0.14, 0.14], vertical_alignment="center")
                status = "" if not str(values.get(dv.field(name, part, "draft")) or "").strip() else " · drafted"
                row[0].button(f"{'▾' if is_open else '▸'} {unit} {number}: {part['title']}{status}",
                              key=f"write_part_{page.pid}_{part['id']}", type="tertiary",
                              on_click=page.toggle, args=(part["id"], is_open))
                if can_edit and dv.kind(name) != "llm":
                    row[1].button("", icon=":material/arrow_upward:", type="tertiary", key=f"write_up_{page.pid}_{part['id']}", disabled=number == 1,
                                  help="Move up", on_click=page.move_up, args=(part["id"],))
                    row[2].button("", icon=":material/close:", type="tertiary", key=f"write_remove_{page.pid}_{part['id']}",
                                  help="Remove from the outline. Its text is kept and it can be restored.",
                                  on_click=page.remove_part, args=(part["id"],))
                if is_open:
                    render_part(page, part, items, selected, client is not None, allowed)
        if can_edit and dv.kind(name) != "llm":
            st.button(f"+ Add {unit.lower()}", key=f"write_add_part_{page.pid}", on_click=page.add_part,
                      use_container_width=True)
            if plan["removed"]:
                with st.popover(f"Removed ({len(plan['removed'])})"):
                    for part in plan["removed"]:
                        st.button(f"Restore {part['title']}", key=f"write_restore_{page.pid}_{part['id']}",
                                  on_click=page.restore_part, args=(part["id"],))
        st.divider()
        values = page.values()
        drafted = set((project.get("writing") or {}).get("model_drafted", []))
        text = dv.export_markdown(name, plan, values, layout.reference_list(project),
                                  model_drafted=any(dv.field(name, x, "draft") in drafted for x in plan["parts"]))
        sections = [{"heading": x["title"], **{w: values.get(dv.field(name, x, w), "")
                    for w in ("title", "draft", "notes")}} for x in plan["parts"]]
        with export_slot:
            _export_menu(page, project, name, text, sections)
