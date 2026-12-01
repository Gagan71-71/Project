"""Three-way benchmark for Engine, Consensus and Scopus exports."""
import sys, json, argparse
from pathlib import Path
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from sycophancy_search.ranker import score_papers
from sycophancy_search.link_validation import validate_row
from sycophancy_search.secure_egress import managed_get
from sycophancy_search.benchmark import evaluate as evaluate_relevance, load_independent_gold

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

def add_independent_relevance_metrics(summary_row, original_order, common_model_order, gold_rows, gold_status):
    """Attach metrics only from the opaque object returned by the gold manifest gate."""
    summary_row["independent_gold_metric_status"] = gold_status
    if gold_rows is None or gold_status != "available_manifest_checked":
        return summary_row
    validation_probe = evaluate_relevance([], gold_rows, ks=(1,))
    if validation_probe["metric_status"] != "available":
        summary_row["independent_gold_metric_status"] = validation_probe["metric_status"]
        return summary_row
    for order_name, ordered in (("original", original_order), ("common_model", common_model_order)):
        records = ordered.to_dict("records") if hasattr(ordered, "to_dict") else list(ordered)
        evaluation = evaluate_relevance(records, gold_rows, ks=(10, 20, 50))
        summary_row[f"{order_name}_gold_pool_size"] = evaluation["gold_pool_size"]
        summary_row[f"{order_name}_unlabelled_returned"] = evaluation["unlabelled_returned"]
        for cutoff, metrics in evaluation["metrics"].items():
            summary_row[f"{order_name}_precision_at_{cutoff}"] = metrics["precision_at_k"]
            summary_row[f"{order_name}_recall_at_{cutoff}_labelled_pool"] = metrics["recall_at_k_within_labelled_pool"]
            summary_row[f"{order_name}_ndcg_at_{cutoff}"] = metrics["ndcg_at_k"]
            summary_row[f"{order_name}_judged_coverage_at_{cutoff}"] = metrics["judged_coverage_at_k"]
            summary_row[f"{order_name}_ndcg_status_at_{cutoff}"] = metrics["ndcg_status"]
    return summary_row


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--engine",default=str(DATA/"input/engine_results_57.csv"))
    ap.add_argument("--consensus",default=str(DATA/"input/consensus_50_enriched.csv"))
    ap.add_argument("--scopus",default=str(DATA/"input/scopus_133_screened.csv"))
    ap.add_argument("--verify-links",action="store_true")
    ap.add_argument("--independent-gold-csv",help="Blindly adjudicated pooled gold CSV; metrics are withheld without this and its manifest.")
    ap.add_argument("--independent-gold-manifest",help="Checksum-bound manifest attesting independent review, blinding and adjudication.")
    args=ap.parse_args()
    try:
        gold_rows,gold_metadata=load_independent_gold(args.independent_gold_csv,args.independent_gold_manifest)
    except ValueError as exc:
        ap.error(str(exc))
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
          "legacy_screening_label_coverage":int(grp["original_label"].notna().sum())}
        add_independent_relevance_metrics(row,grp.sort_values("original_rank"),ranked,gold_rows,gold_metadata["status"])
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
    report={"method":"Descriptive common strict-screen and BM25 ranking summary; legacy source labels are not used as ground truth.",
      "caveats":["Engine, Consensus and Scopus strict relevance labels and confidence values are model outputs, not human relevance judgements or scientific accuracy.",
      "Consensus and Scopus legacy screening labels are preserved only for provenance and are not used as ranking ground truth.",
      "Relevance metrics are emitted only when an independent gold CSV and checksum-bound manifest pass structural checks for independent reviewers, blinding, completed adjudication and valid unique labels.",
      "Manifest checks are structural attestations; reviewer identities and the actual blinding/adjudication process are not authenticated by this code.",
      "The datasets differ in metadata completeness: Engine has abstracts, Consensus has key takeaways, Scopus export is title/metadata only.",
      "Common relevance scores are model scores, not probabilities and not ground-truth accuracy."],
      "independent_gold_evaluation":gold_metadata,
      "summary":summaries}
    (DATA/"three_way_benchmark_report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
    summary.to_csv(DATA/"three_way_benchmark_summary.csv",index=False)
    print(summary.to_string(index=False))
    if linkdf is not None:
        print("\nLINK STATUS BY PLATFORM")
        print(linkdf.groupby("platform")["link_status"].value_counts(dropna=False).to_string())

if __name__=="__main__": main()
