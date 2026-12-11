from __future__ import annotations
import json
import streamlit as st
from .store import ResearchMapStore
from .service import ResearchMapService

def render_research_map_tab(saved_papers: list[dict], pri_result: dict | None = None, storage_dir="data/research_maps"):
    store=ResearchMapStore(storage_dir); svc=ResearchMapService(store)
    st.subheader("Research Map")
    st.caption("A saved paper is the root. Directions, PRI branches, nested explorations and linked papers preserve their parent-child path.")
    papers=[p for p in saved_papers if p.get("title")]
    if papers:
        labels={f"{i+1}. {p['title']}":p for i,p in enumerate(papers)}
        selected=st.selectbox("Create a map from a saved paper",list(labels),key="map_root_select")
        if st.button("Create Research Map",key="create_map"):
            m=svc.create_from_saved_paper(labels[selected]); st.success(f"Created {m.title}"); st.rerun()
    maps=store.list_maps()
    if not maps:
        st.info("Save a paper and create your first Research Map."); return
    map_labels={f"{m['title']} · {m['node_count']} nodes":m['id'] for m in maps}
    chosen=st.selectbox("Open map",list(map_labels),key="open_map_select")
    mid=map_labels[chosen]; m=store.get(mid)
    nodes=list(m.nodes.values()); node_labels={f"{n.title} [{n.node_type}] · {n.id[-6:]}":n.id for n in nodes}
    st.graphviz_chart("digraph G { rankdir=TB; node [shape=box]; "+" ".join(f'\"{e.source_id}\" -> \"{e.target_id}\" [label=\"{e.relation}\"];' for e in m.edges)+" "+" ".join(f'\"{n.id}\" [label=\"{n.title.replace(chr(34), chr(39))[:65]}\\n{n.status}\"];' for n in nodes)+"}")
    with st.expander("Add a direction or nested exploration",expanded=True):
        parent=st.selectbox("Parent node",list(node_labels),key="map_parent"); title=st.text_input("Title",key="map_new_title"); desc=st.text_area("Description",key="map_new_desc")
        kind=st.radio("Node type",["Research direction","Nested exploration","Saved paper"],horizontal=True,key="map_node_kind")
        if st.button("Add to map",key="map_add") and title.strip():
            if kind=="Research direction": svc.add_direction(mid,node_labels[parent],title,desc)
            elif kind=="Nested exploration": svc.add_nested_exploration(mid,node_labels[parent],title,desc)
            else: svc.add_direction(mid,node_labels[parent],title,desc,relation="references")
            st.rerun()
    if pri_result:
        if st.button("Import current PRI recommendations under selected parent",key="map_import_pri"):
            parent=st.session_state.get("map_parent")
            if parent in node_labels: svc.add_pri_results(mid,node_labels[parent],pri_result); st.success("PRI branches added"); st.rerun()
    with st.expander("Edit or organize a node"):
        node_label=st.selectbox("Node",list(node_labels),key="map_edit_node"); node=m.nodes[node_labels[node_label]]
        new_title=st.text_input("Rename",value=node.title,key="map_edit_title")
        new_desc=st.text_area("Update description",value=node.description,key="map_edit_desc")
        status=st.selectbox("Status",["active","parked","completed","rejected"],index=["active","parked","completed","rejected"].index(node.status),key="map_edit_status")
        if st.button("Save node changes",key="map_save_node"):
            svc.update_node(mid,node.id,title=new_title,description=new_desc,status=status); st.rerun()
    st.download_button("Export map JSON",json.dumps(svc.export(mid),indent=2),f"{mid}.json","application/json")
    st.download_button("Export map diagram (Mermaid)",svc.to_mermaid(mid),f"{mid}.mmd","text/plain")
    with st.expander("Map history"): st.json(m.events)
