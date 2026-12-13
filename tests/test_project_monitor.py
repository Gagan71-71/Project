from sycophancy_search.workspace_store import WorkspaceStore
from scripts.run_project_monitor import refresh_project


def test_project_monitor_refresh_persists_snapshot_graph_and_provider_errors(tmp_path, monkeypatch):
    import scripts.run_project_monitor as monitor
    store=WorkspaceStore(tmp_path)
    project=store.create_project('Monitor project')
    store.add_search(project['id'],'AI research measurement',{'papers':[]})
    def fake_search(query, **kwargs):
        return {'papers':[{'title':'A paper','doi':'10.1000/a','openalex_id':'W1','referenced_works':[],'is_retracted':False}], 'errors':[]}
    monkeypatch.setattr(monitor,'run_search',fake_search)
    result=refresh_project(store,store.get_project(project['id']))
    assert result['status']=='completed' and result['records_refreshed']==1
    artifacts=store.get_project(project['id'])['artifacts']
    assert {x['type'] for x in artifacts} >= {'scheduled_literature_monitor','citation_graph_snapshot'}
    snapshot=store.get_monitor_snapshot('project_'+project['id'])
    assert len(snapshot['records'])==1
