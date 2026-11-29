"""Integrity benchmark across Engine, Consensus and Scopus exports."""
import argparse,sys,json
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from sycophancy_search.integrity import audit_record,classify_identifiers

def records():
    d=ROOT/"benchmark/input"
    e=pd.read_csv(d/"engine_results_57.csv",dtype="string").fillna("")
    c=pd.read_csv(d/"consensus_50_enriched.csv",dtype="string").fillna("")
    s=pd.read_csv(d/"scopus_133_screened.csv",dtype="string").fillna("")
    out=[]
    for _,r in e.iterrows():
        out.append(("Engine",{"title":r.get("title"),"doi":r.get("doi"),"url":r.get("url"),
          "arxiv_id":r.get("arxiv_id"),"pmid":r.get("pmid"),"pmcid":r.get("pmcid"),
          "openalex_id":r.get("openalex_id"),"semantic_scholar_id":r.get("semantic_scholar_id")}))
    for _,r in c.iterrows():
        out.append(("Consensus",{"title":r.get("Paper") or r.get("title"),"doi":r.get("DOI") or r.get("doi"),
          "url":r.get("Consensus URL") or r.get("URL") or r.get("url") or ("https://doi.org/"+str(r.get("DOI") or r.get("doi")) if (r.get("DOI") or r.get("doi")) else ""),"arxiv_id":r.get("arxiv_id"),"pmid":r.get("PMID"),
          "pmcid":r.get("PMCID"),"openalex_id":r.get("OpenAlex ID")}))
    for _,r in s.iterrows():
        out.append(("Scopus",{"title":r.get("Title"),"doi":r.get("DOI"),"url":r.get("Link")}))
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--live",action="store_true",help="Query authoritative registries and test URLs")
    ap.add_argument("--timeout",type=int,default=10)
    args=ap.parse_args()
    rows=[]
    for platform,rec in records():
        ids=classify_identifiers(rec)
        if args.live:
            result=audit_record(rec,timeout=args.timeout,require_reachable=True)
        else:
            result={"publication_decision":"not_tested","integrity_status":"not_tested",
                    "identifiers":ids,"identifier_checks":{},"link_check":{"status":"not_tested"}}
        rows.append({"platform":platform,"title":rec.get("title"),"doi":rec.get("doi"),
          "url":rec.get("url"),"publication_decision":result["publication_decision"],
          "decision_reason":result.get("decision_reason","not_tested"),
          "integrity_status":result["integrity_status"],
          "verified_identifier_types":";".join(result.get("verified_identifier_types",[])),
          "mismatched_identifier_types":";".join(result.get("mismatched_identifier_types",[])),
          "link_status":result.get("link_check",{}).get("status","not_tested"),
          "identifier_checks_json":json.dumps(result.get("identifier_checks",{}),ensure_ascii=False),
          "link_checks_json":json.dumps(result.get("link_checks",[]),ensure_ascii=False),
          "verified_identifier_count":len(result.get("verified_identifier_types",[]))})
    df=pd.DataFrame(rows)
    df.to_csv(ROOT/"benchmark/three_way_integrity_audit.csv",index=False)
    summ=df.groupby("platform").agg(records=("title","size"),doi_supplied=("doi",lambda x:(x.astype(str).str.strip()!="").sum()),
      urls_supplied=("url",lambda x:(x.astype(str).str.strip()!="").sum()),
      publish=("publication_decision",lambda x:(x=="publish").sum()),
      reject=("publication_decision",lambda x:(x=="reject").sum()),
      quarantine=("publication_decision",lambda x:(x=="quarantine").sum()),
      manual_review=("publication_decision",lambda x:(x=="manual_review").sum()),
      not_tested=("publication_decision",lambda x:(x=="not_tested").sum())).reset_index()
    summ.to_csv(ROOT/"benchmark/three_way_integrity_summary.csv",index=False)
    print(summ.to_string(index=False))
    print("Live registry and HTTP checks:",args.live)
if __name__=="__main__": main()
