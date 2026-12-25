"""Streamlit side of draft autosave.

Streamlit only sends a text box to Python when it loses focus, so a refresh loses what
was just typed. A small component watches the boxes in the browser and sends changes
while the user types. The status line it shows reflects a verified write on disk.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from .research_sessions import load_draft, read_draft, save_draft, save_location

_component = components.declare_component(
    "research_draft_autosave", path=str(Path(__file__).parent / "draft_autosave_frontend"))
_STATE = "_drafts"


def _state() -> dict[str, Any]:
    return st.session_state.setdefault(_STATE, {
        "bindings": {}, "owner": {}, "observed": {}, "known": {}, "applied": {}, "ack": {}})


def _component_key(binding: str) -> str:
    return "_autosave_" + binding


def _binding_id(project_id: str | None, slot: str, name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", f"{name}-{project_id or 'unassigned'}-{slot}")


def _save(store, scope, item, values: dict[str, Any], binding: str) -> str | None:
    state = _state()
    known = {f: state["known"][(binding, f)] for f in values if (binding, f) in state["known"]}
    saved_at = save_draft(store, scope, item["project"], values, slot=item["slot"], known=known)
    for field, value in values.items():
        state["known"][(binding, field)] = value
    # Written only alongside a draft, so just opening the app leaves no files behind.
    if saved_at and any(isinstance(v, str) and v.strip() for v in values.values()):
        save_location(store, scope, {name: st.session_state.get(name)
                                     for name in ("active_project", "active_chat", "research_slot")})
    return saved_at


def _flush_binding(store, scope, binding: str) -> None:
    state = _state()
    item = state["bindings"].get(binding)
    if not item:
        return
    # 1. Text sent by the browser while typing.
    payload = st.session_state.get(_component_key(binding))
    if isinstance(payload, dict) and payload.get("binding") == binding:
        stamp = (payload.get("nonce"), payload.get("seq"))
        if state["applied"].get(binding) != stamp:
            sent = payload.get("values") or {}
            values = {item["fields"][k]: v for k, v in sent.items()
                      if k in item["fields"] and isinstance(v, str)}
            ack = {"nonce": payload.get("nonce"), "seq": payload.get("seq")}
            try:
                ack.update(ok=True, saved_at=_save(store, scope, item, values, binding))
                state["applied"][binding] = stamp
            except Exception as exc:  # reported to the user; the browser retries
                ack.update(ok=False, error=type(exc).__name__)
            state["ack"][binding] = ack
    # 2. Values Streamlit itself committed (blur, sliders, buttons that fill a box).
    if not item["committed"]:
        return
    changed = {}
    for widget, field in item["fields"].items():
        if state["owner"].get(widget) != binding or widget not in st.session_state:
            continue
        value = st.session_state[widget]
        before = state["observed"].get((binding, field))
        if value is None or value == before or (value == "" and not before):
            continue
        changed[field] = value
    if changed:
        try:
            _save(store, scope, item, changed, binding)
        except Exception as exc:
            st.warning(f"Unable to save draft ({type(exc).__name__}). Keep this page open.")
            return
        for field, value in changed.items():
            state["observed"][(binding, field)] = value


def flush(store, scope) -> None:
    """Call before any widget renders: saves what arrived with this rerun."""
    for binding in list(_state()["bindings"]):
        _flush_binding(store, scope, binding)


def restore(store, scope, project_id, slot: str, fields: dict[str, str], *,
            name: str, committed: bool = True, blank: tuple[str, ...] = ()) -> str:
    """Fill ``{widget_key: field}`` from storage before those widgets render."""
    state = _state()
    binding = _binding_id(project_id, slot, name)
    state["bindings"][binding] = {"project": project_id, "slot": slot, "fields": dict(fields),
                                  "committed": committed}
    try:
        values = load_draft(store, scope, project_id, slot)
    except Exception as exc:
        st.warning(f"Unable to restore draft ({type(exc).__name__}).")
        values = {}
    for widget, field in fields.items():
        previous = state["owner"].get(widget)
        if previous not in (None, binding):
            # Same widget, different project or session: never carry text across.
            st.session_state.pop(widget, None)
            # Popping alone leaves the old text on screen; the box must be told it is empty.
            if field in blank and field not in values:
                st.session_state[widget] = ""
                state["observed"].pop((binding, field), None)
        state["owner"][widget] = binding
        if widget not in st.session_state and field in values:
            st.session_state[widget] = values[field]
            state["observed"][(binding, field)] = values[field]
            state["known"][(binding, field)] = values[field]
    return binding


@st.fragment
def _indicator(store, scope, binding: str, text_widgets: list[str]) -> None:
    _flush_binding(store, scope, binding)
    item = _state()["bindings"][binding]
    try:
        stored_at = read_draft(store, scope, item["project"], item["slot"]).get("updated_at")
    except Exception:
        stored_at = None
    _component(binding=binding, fields=text_widgets, ack=_state()["ack"].get(binding),
               stored_at=stored_at, key=_component_key(binding), default=None)


def forget(project_id: str | None, slot: str) -> None:
    """Empty the boxes bound to a deleted draft, so their old text is not saved again.

    Call before those widgets render in this run.
    """
    state = _state()
    for binding, item in list(state["bindings"].items()):
        chat_slot = slot.startswith("chat:")
        if item["slot"] != slot or (not chat_slot and (item["project"] or "unassigned") != (project_id or "unassigned")):
            continue
        for widget, field in item["fields"].items():
            if state["owner"].get(widget) == binding:
                if isinstance(st.session_state.get(widget), str):
                    st.session_state[widget] = ""
                state["owner"].pop(widget, None)
            state["observed"].pop((binding, field), None)
            state["known"].pop((binding, field), None)
        state["bindings"].pop(binding, None)
        state["ack"].pop(binding, None)


def indicator(store, scope, binding: str, text_widgets: list[str]) -> None:
    """Call right after the text widgets: saves as the user types and shows the status."""
    _indicator(store, scope, binding, text_widgets)


def clear(store, scope, binding: str, field: str) -> None:
    """Drop a composer draft after its message has been stored."""
    item = _state()["bindings"].get(binding)
    if item:
        try:
            _save(store, scope, item, {field: ""}, binding)
        except Exception as exc:
            st.warning(f"Message sent, but its draft could not be cleared ({type(exc).__name__}).")
