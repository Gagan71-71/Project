import tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from sycophancy_search.research_map.models import ResearchMap
from sycophancy_search.research_map.store import ResearchMapStore
from sycophancy_search.research_map.service import ResearchMapService
from sycophancy_search.unified_research_item import UnifiedResearchItem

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


    def test_research_item_map_persists_facet_and_provenance(self):
        item = UnifiedResearchItem.from_native(
            {"title":"Patent on a dosing mechanism","patent_number":"US1234567",
             "assignee":"Example Corp","source_url":"https://example.org/patent",
             "provenance":{"provider":"fixture","record":"fixture-1"}},
            facet="patents_ip", provider="fixture")
        mapped = self.svc.create_from_research_item(item)
        loaded = self.store.get(mapped.id)
        root = loaded.nodes[loaded.root_node_id]
        self.assertEqual(root.node_type, "research_item")
        self.assertEqual(root.metadata["facet"], "patents_ip")
        self.assertEqual(root.paper["identifiers"]["patent_number"], "US1234567")
        self.assertEqual(root.paper["provenance"]["record"], "fixture-1")

    def test_attach_cross_facet_item_preserves_relationship(self):
        item = UnifiedResearchItem.from_native(
            {"title":"Court docket","docket_id":"1:24-cv-1"}, facet="primary_sources")
        node = self.svc.attach_research_item(self.m.id, self.m.root_node_id, item,
                                             relation="corroborates")
        loaded = self.store.get(self.m.id)
        self.assertEqual(loaded.nodes[node.id].metadata["facet"], "primary_sources")
        self.assertEqual(loaded.edges[-1].relation, "corroborates")

    def test_concurrent_mutations_do_not_lose_research_map_nodes(self):
        root=self.m.root_node_id
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i:self.svc.add_direction(self.m.id,root,f"Direction {i}"),range(24)))
        loaded=self.store.get(self.m.id)
        self.assertEqual(len(loaded.nodes),25)
        self.assertEqual(len(loaded.edges),24)
        self.assertTrue(loaded.validate())

    def test_store_rejects_non_generated_ids_and_symlink_reads(self):
        with self.assertRaises(ValueError):
            self.store.get("../outside")
        import os
        outside=self.tmp.name+"/outside.json"
        with open(outside,"w",encoding="utf-8") as handle:
            handle.write("{}")
        link=self.store.directory/"map_aaaaaaaaaaaa.json"
        try:
            os.symlink(outside,link)
        except (OSError,NotImplementedError):
            self.skipTest("Symlinks are unavailable on this platform")
        with self.assertRaises(ValueError):
            self.store.get("map_aaaaaaaaaaaa")
        self.assertNotIn("map_aaaaaaaaaaaa", [row["id"] for row in self.store.list_maps()])

if __name__=="__main__": unittest.main()
