"""Three-way benchmark for Engine, Consensus and Scopus exports."""
import sys, json, argparse, re, math
from pathlib import Path
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from sycophancy_search.ranker import score_papers
from sycophancy_search.link_validation import validate_row
from sycophancy_search.secure_egress import managed_get

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"benchmark"
DATA.mkdir(exist_ok=True)

def _value(value):
    return "" if pd.isna(value) else value

def load_datasets(engine_csv, consensus_csv, scopus_csv):
    e=pd.read_csv(engine_csv)
    c=pd.read_csv(consensus_csv)
    s=pd.read_csv(scopus_csv)
    engine=[{"platform":"Engine v2.2","title":_value(r.get("title")),"abstract":_value(r.get("abstract")),
      "doi":_value(r.get("doi")),"url":_value(r.get("url")),"year":_value(r.get("year")),"venue":_value(r.get("venue")),
      "cited_by_count":_value(r.get("cited_by_count")),"original_rank":i+1,
      "original_label":None,"label_basis":"no independent human labels"} for i,r in e.iterrows()]
    consensus=[]
    for i,r in c.iterrows():
        title=str(r.get("Paper") or "")
        # Existing screening protocol: 49 direct, one adjacent (title/takeaway did not
        # establish AI/LLM as research object). Preserve that prior judgement as supplied.
        old_label=1 if "Gotta Catch them all: the modes of Sycophancy".lower() in title.lower() else 2
        takeaway=_value(r.get("Key takeaway"))
        consensus.append({"platform":"Consensus","title":title,"abstract":takeaway,
          "key_takeaway":takeaway,"doi":_value(r.get("DOI")),"url":_value(r.get("Consensus URL")),
          "year":_value(r.get("Year")),"venue":_value(r.get("Journal")),
          "authors":_value(r.get("Authors")),"ris_type":_value(r.get("RIS Type")),
          "ris_date":_value(r.get("RIS Date")),"ris_volume":_value(r.get("RIS Volume")),
          "cited_by_count":"","original_rank":i+1,"original_label":old_label,
          "label_basis":"prior title/key-takeaway screening; not full-text adjudication"})
    scopus=[]
    for i,r in s.iterrows():
        scopus.append({"platform":"Scopus","title":_value(r.get("Title")),"abstract":"",
          "doi":_value(r.get("DOI")),"url":_value(r.get("Link")),"year":_value(r.get("Year")),
          "venue":_value(r.get("Source title")),"cited_by_count":_value(r.get("Cited by")),
          "original_rank":int(r.get("Scopus_export_rank") or i+1),
          "original_label":int(r.get("screen_label") or 0),
          "label_basis":"prior manual title screening; direct=2 adjacent=1 irrelevant=0"})
    return engine,consensus,scopus

def ndcg(labels,k):
    gains=[2**int(x)-1 for x in labels[:k]]
    ideal=sorted([2**int(x)-1 for x in labels],reverse=True)[:k]
    dcg=sum(g/math.log2(i+2) for i,g in enumerate(gains))
    idcg=sum(g/math.log2(i+2) for i,g in enumerate(ideal))
    return round(dcg/idcg,4) if idcg else 0

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--engine",default=str(DATA/"input/engine_results_57.csv"))
    ap.add_argument("--consensus",default=str(DATA/"input/consensus_50_enriched.csv"))
    ap.add_argument("--scopus",default=str(DATA/"input/scopus_133_screened.csv"))
    ap.add_argument("--verify-links",action="store_true")
    args=ap.parse_args()
    datasets=load_datasets(args.engine,args.consensus,args.scopus)
    combined=[]
    for rows in datasets:
        docs=[{"title":str(_value(r.get("title"))),"abstract":str(_value(r.get("abstract")) or _value(r.get("key_takeaway"))),
               "year":_value(r.get("year")),"venue":str(_value(r.get("venue"))),"cited_by_count":_value(r.get("cited_by_count")),
               "doi":r.get("doi"),"keywords":[]} for r in rows]
        scored=score_papers(docs,"sycophancy in artificial intelligence large language models")
        for original,score in zip(rows,scored):
            combined.append({**original,**score})
    all_df=pd.DataFrame(combined)
    # Keep each platform's export order and also publish a common-model reranking.
    all_df.to_csv(DATA/"three_way_all_records_scored.csv",index=False)
    summaries=[]
    for platform,grp in all_df.groupby("platform",sort=False):
        ranked=grp.sort_values(["relevance_score","cited_by_count"],ascending=[False,False],na_position="last")
        labels=grp["original_label"].dropna().astype(int).tolist()
        model_labels=grp["strict_relevance_label"].tolist()
        row={"platform":platform,"records":len(grp),
          "mean_common_relevance_score":round(grp["relevance_score"].mean(),2),
          "median_common_relevance_score":round(grp["relevance_score"].median(),2),
          "mean_screen_confidence":round(grp["screen_confidence"].mean(),3),
          "direct_count":model_labels.count("direct"),"adjacent_count":model_labels.count("adjacent"),
          "irrelevant_count":model_labels.count("irrelevant"),
          "direct_pct":round(100*model_labels.count("direct")/len(grp),1),
          "abstract_or_takeaway_present":int(grp["has_abstract"].sum()),
          "doi_present":int(grp["doi"].fillna("").astype(str).str.strip().ne("").sum()),
          "url_present":int(grp["url"].fillna("").astype(str).str.strip().ne("").sum()),
          "title_only_or_no_abstract":int((~grp["has_abstract"]).sum()),
          "exact_title_duplicate_excess":int(grp["title"].fillna("").astype(str).str.lower().str.replace(r"[^a-z0-9]+","",regex=True).duplicated().sum()),
          "duplicate_doi_excess":int(grp.loc[grp["doi"].fillna("").astype(str).str.strip().ne(""),"doi"].astype(str).str.lower().str.strip().duplicated().sum()),
          "original_label_coverage":len(labels)}
        if labels:
            # Evaluate both vendor order and common-model reranking against prior labels.
            prior={0:"irrelevant",1:"adjacent",2:"direct"}
            gold_relevant=sum(int(x)==2 for x in labels)
            for order_name,ordered in (("original",grp.sort_values("original_rank")),
                                        ("common_model",ranked)):
                ordered=ordered.dropna(subset=["original_label"])
                ordered_labels=ordered["original_label"].astype(int).tolist()
                for k in (10,20,50):
                    top=ordered_labels[:k]
                    row[f"{order_name}_P@{k}"]=round(sum(x==2 for x in top)/min(k,len(top)),4) if top else 0
                    row[f"{order_name}_Recall@{k}_labelled_pool"]=round(sum(x==2 for x in top)/gold_relevant,4) if gold_relevant else 0
                    row[f"{order_name}_nDCG@{k}"]=ndcg(ordered_labels,k)
            # Agreement is not accuracy; strict screen vs prior labels.
            comparable=grp.dropna(subset=["original_label"])
            row["strict_screen_agreement_with_prior_labels"]=round(sum(
                r.strict_relevance_label==prior[int(r.original_label)] for r in comparable.itertuples())/len(comparable),3) if len(comparable) else None
        else:
            row["original_order_nDCG@10"]=None; row["original_order_nDCG@20"]=None; row["original_order_nDCG@50"]=None
            row["strict_screen_agreement_with_prior_labels"]=None
        summaries.append(row)
        ranked.to_csv(DATA/(platform.lower().replace(" ","_").replace(".","")+"_common_reranked.csv"),index=False)
    summary=pd.DataFrame(summaries)
    if args.verify_links:
        try:
            response=managed_get("https://api.crossref.org/works?rows=1",allowed_hosts={"api.crossref.org"},
                                 timeout=5,max_response_bytes=1_000_000)
            response.raise_for_status(); response.close()
            network_ok=True
        except Exception:
            network_ok=False
        checks=[]
        for platform,grp in all_df.groupby("platform",sort=False):
            for r in grp.to_dict("records"):
                if network_ok:
                    checked=validate_row(r)
                    checked["link_status"]=checked.get("provided_link_check",{}).get("status","unknown")
                    checks.append({"platform":platform,**checked})
                else:
                    checks.append({"platform":platform,"title":r.get("title"),"input_doi":r.get("doi"),
                      "input_url":r.get("url"),"doi_status":"unknown_network_blocked",
                      "link_status":"not_tested_network_blocked",
                      "doi_link_check":{"status":"not_tested_network_blocked"},
                      "provided_link_check":{"status":"not_tested_network_blocked"}})
        linkdf=pd.DataFrame(checks)
        linkdf.to_csv(DATA/"three_way_link_validation.csv",index=False)
    else:
        linkdf=None
    report={"method":"Common strict lexical screen and BM25 ranking applied to all three exports; the same model and query are used for each.",
      "caveats":["Engine has no independent human labels; no precision/recall or nDCG is claimed for it.",
      "Consensus labels preserve prior title/key-takeaway screening; Scopus labels preserve the prior manual title-screening export.",
      "The datasets differ in metadata completeness: Engine has abstracts, Consensus has key takeaways, Scopus export is title/metadata only.",
      "Common relevance scores are model scores, not probabilities and not ground-truth accuracy."],
      "summary":summaries}
    (DATA/"three_way_benchmark_report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
    summary.to_csv(DATA/"three_way_benchmark_summary.csv",index=False)
    print(summary.to_string(index=False))
    if linkdf is not None:
        print("\nLINK STATUS BY PLATFORM")
        print(linkdf.groupby("platform")["link_status"].value_counts(dropna=False).to_string())

if __name__=="__main__": main()
