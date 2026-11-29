import tempfile, unittest
from sycophancy_search.research_map.models import ResearchMap
from sycophancy_search.research_map.store import ResearchMapStore
from sycophancy_search.research_map.service import ResearchMapService

class TestResearchMap(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=ResearchMapStore(self.tmp.name); self.svc=ResearchMapService(self.store)
        self.m=self.svc.create_from_saved_paper({"title":"Seed paper","doi":"10.1/seed"})
    def tearDown(self): self.tmp.cleanup()
    def test_branch_nested_and_persistence(self):
        root=self.m.root_node_id
        direction=self.svc.add_direction(self.m.id,root,"PRI direction",source="PRI")
        nested=self.svc.add_nested_exploration(self.m.id,direction.id,"Sub-question")
        loaded=self.store.get(self.m.id)
        self.assertEqual(len(loaded.nodes),3); self.assertTrue(loaded.validate())
        self.assertEqual(loaded.nodes[nested.id].node_type,"exploration")
    def test_pri_import(self):
        made=self.svc.add_pri_results(self.m.id,self.m.root_node_id,{"directions":[{"title":"A"},{"title":"B"}]})
        self.assertEqual(len(made),2)
        self.assertTrue(self.store.get(self.m.id).validate())
    def test_cycle_rejected(self):
        a=self.svc.add_direction(self.m.id,self.m.root_node_id,"A")
        b=self.svc.add_nested_exploration(self.m.id,a.id,"B")
        with self.assertRaises(ValueError): self.svc.move_node(self.m.id,a.id,b.id)
    def test_node_edit_history(self):
        a=self.svc.add_direction(self.m.id,self.m.root_node_id,"A")
        self.svc.update_node(self.m.id,a.id,title="A revised",status="parked")
        m=self.store.get(self.m.id)
        self.assertEqual(m.nodes[a.id].title,"A revised")
        self.assertTrue(any(e["action"]=="node_updated" for e in m.events))
    def test_mermaid_export(self):
        a=self.svc.add_direction(self.m.id,self.m.root_node_id,"A")
        self.assertIn(a.id,self.svc.to_mermaid(self.m.id))

if __name__=="__main__": unittest.main()
