"""Audit licence evidence in the frozen Engine/Consensus/Scopus comparison pools."""
import csv, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.licensing.paper_licensing import summarize_paper_licence
ROOT=Path(__file__).resolve().parent
INPUT=ROOT/"input"
SOURCES=[
 ("Engine v2.3", "engine_results_57.csv", {"title":"title","doi":"doi","authors":"authors","url":"url"}),
 ("Consensus", "consensus_50_enriched.csv", {"title":"Paper","doi":"DOI","authors":"Authors","url":"Consensus URL"}),
 ("Scopus", "scopus_133_screened.csv", {"title":"Title","doi":"DOI","authors":"Author full names","url":"Link"}),
]
rows=[]
for platform, filename, mapping in SOURCES:
 with (INPUT/filename).open(encoding="utf-8-sig",newline="") as f:
  for raw in csv.DictReader(f):
   p={k:raw.get(v,"") for k,v in mapping.items()}
   # Competitor CSVs do not contain an explicit licence field; do not infer from Open Access.
   p["license"] = raw.get("License") or raw.get("Licence") or raw.get("license") or ""
   p["license_url"] = raw.get("License URL") or raw.get("Licence URL") or ""
   x=summarize_paper_licence(p)
   rows.append({"platform":platform,"title":p["title"],"doi":p["doi"],"authors":p["authors"],
    "licence_state":x["state"],"declared_licences":"; ".join(x["declared_licences"]),
    "reuse_decision":x["reuse_decision"],"contact_url":(x.get("author_contact") or {}).get("contact_url",""),
    "contact_instruction":(x.get("author_contact") or {}).get("instruction",""),
    "disclaimer":x["disclaimer"]})
out=ROOT/"three_way_paper_licence_audit.csv"
with out.open("w",encoding="utf-8-sig",newline="") as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
summary={}
for platform,_,_ in SOURCES:
 rr=[r for r in rows if r["platform"]==platform]
 from collections import Counter
 summary[platform]={"records":len(rr),"licence_states":dict(Counter(r["licence_state"] for r in rr)),
                    "explicit_licence_records":sum(bool(r["declared_licences"]) for r in rr),
                    "author_contact_fallbacks":sum(bool(r["contact_url"]) for r in rr)}
(ROOT/"three_way_paper_licence_summary.json").write_text(json.dumps(summary,indent=2)+"\\n")
print(json.dumps(summary,indent=2))
