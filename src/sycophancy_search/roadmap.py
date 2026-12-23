"""Format-aware roadmap sequencing from saved project research; no content is fabricated."""
from __future__ import annotations

MODES={
 "Research paper / journal article":[("Research question and scope","Define the question, scope, population and key constructs."),("Introduction and rationale","Arrange background, significance and problem framing."),("Literature synthesis","Group saved studies by theme, method and finding."),("Research gap and contribution","Use PRI directions as candidate gaps; validate against the wider literature."),("Methods","Collect methods, datasets, measures and reproducibility details."),("Results / evidence","Organise verified findings and evidence passages."),("Discussion","Compare convergent, mixed and conflicting findings; preserve uncertainty."),("Limitations and future work","Collect limitations and unresolved directions."),("References","Deduplicate and verify bibliographic records.")],
 "Review article / literature review":[("Review scope and questions","Set boundaries and review questions."),("Search strategy","Order saved searches and record databases, dates and filters."),("Screening and eligibility","Review inclusion decisions and exclusion reasons."),("Thematic evidence map","Group papers by theme and research dimension."),("Synthesis","Compare study designs, populations, measures and findings."),("Research gaps","Use evidence-backed undercoverage and limitations."),("Conclusion","Summarise what is established and unresolved."),("References","Validate and export references.")],
 "Systematic review":[("Protocol","Define question, eligibility, outcomes and analysis plan."),("Search strategy","Order saved searches by database and query variant."),("Deduplication","Resolve duplicate records and retain an audit trail."),("Title and abstract screening","Record independent reviewer decisions."),("Full-text screening","Record decisions with reasons and source locations."),("Data extraction","Extract prespecified fields with page/quote provenance."),("Risk of bias and quality","Apply an appropriate domain-specific tool."),("Synthesis","Synthesize only comparable evidence; document heterogeneity."),("PRISMA reporting","Reconcile counts and export reproducible flow data.")],
 "Thesis / dissertation":[("Research foundation","Research question, context and objectives."),("Literature review","Organise foundational, current and conflicting studies."),("Conceptual framework","Arrange constructs, mechanisms and relationships."),("Methodology","Methods, sampling, instruments and analysis plan."),("Findings","Evidence and results organised by research question."),("Discussion","Interpret findings against the literature."),("Conclusion","Contributions, limitations and future research."),("References and appendices","Sources, instruments and supporting material.")],
 "Audio book":[("Opening and promise","Introduce the topic, audience and listening journey."),("Chapter 1 — Foundations","Start with essential concepts and context."),("Chapter 2 — Key discoveries","Sequence accessible, foundational research first."),("Chapter 3 — Competing explanations","Present disagreements and competing interpretations."),("Chapter 4 — What the evidence says","Move from strongest evidence to qualified findings."),("Chapter 5 — Implications","Translate findings into practical implications."),("Closing synthesis","Recap established findings and open questions."),("Source notes","Provide citations and further listening/reading.")],
 "Video / presentation":[("Hook and context","State the question and why it matters."),("Core concepts","Introduce essential terminology visually."),("Evidence highlights","Select high-relevance papers and concise findings."),("Comparison / disagreement","Show where findings align or differ and why."),("Implications","Explain what the evidence changes."),("Limitations","State uncertainty and missing evidence."),("Conclusion and sources","End with takeaways and readable references.")],
 "Podcast / lecture":[("Episode objective","Set learning outcomes and audience."),("Context","Explain the problem and terminology."),("Evidence segments","Group studies into a clear narrative."),("Debate segment","Compare competing findings and interpretations."),("Expert questions","Turn PRI directions into discussion prompts."),("Takeaways","Summarise evidence and open questions."),("Show notes","Attach citations and source links.")],
 "Book / chapter":[("Chapter purpose","Define the reader promise and scope."),("Foundations","Establish concepts and historical context."),("Thematic sections","Arrange evidence by theme and chronology."),("Case studies","Use selected papers as evidence-led examples."),("Synthesis","Connect findings and disagreements."),("Implications","Explain applications and consequences."),("Further reading","Provide curated references.")],
 "Research proposal / grant":[("Problem statement","Define the problem and its significance."),("State of the art","Summarise current evidence and limitations."),("Knowledge gap","Specify the gap supported by literature."),("Aims and hypotheses","Translate gap into testable aims."),("Methods and work packages","Sequence methods, data and milestones."),("Impact","Explain expected scientific and societal value."),("Risks and mitigation","Identify feasibility and evidence risks."),("References","Attach verified supporting literature.")],
 "Custom format":[("Purpose and audience","Define the intended output and reader."),("Background","Arrange foundational context."),("Evidence and themes","Group saved research by topic."),("Synthesis","Compare findings and limitations."),("Final structure","Adapt the sequence to the chosen format.")]
}

def build_roadmap(mode:str, project:dict)->dict:
    if mode not in MODES: raise ValueError(f"Unsupported roadmap mode: {mode}")
    items=project.get("saved_items",[]); searches=project.get("searches",[])
    ordered=[]
    for i,(title,goal) in enumerate(MODES[mode],1):
        ordered.append({"order":i,"title":title,"purpose":goal,"suggested_searches":[],"suggested_sources":[]})
    # Deterministic, transparent routing. Preserve all saved records in a catch-all when no rule matches.
    for s in searches:
        q=s.get("query",""); low=q.lower()
        idx=0
        if any(k in low for k in ("method","design","measure","dataset")): idx=next((i for i,x in enumerate(ordered) if "method" in x["title"].lower() or "search strategy" in x["title"].lower()),0)
        elif any(k in low for k in ("gap","limitation","future")): idx=next((i for i,x in enumerate(ordered) if "gap" in x["title"].lower() or "limitation" in x["title"].lower()),len(ordered)-1)
        elif any(k in low for k in ("contradict","conflict","disagree","compare")): idx=next((i for i,x in enumerate(ordered) if "discussion" in x["title"].lower() or "disagreement" in x["title"].lower() or "debate" in x["title"].lower()),len(ordered)-1)
        elif any(k in low for k in ("effect","outcome","result","finding")): idx=next((i for i,x in enumerate(ordered) if "result" in x["title"].lower() or "evidence" in x["title"].lower()),min(2,len(ordered)-1))
        ordered[idx]["suggested_searches"].append({"id":s.get("id"),"query":q})
    for p in items:
        # Store items are source records; place by explicit tags first, else evidence section.
        raw=p.get("tags") or []
        if isinstance(raw,str): raw=[raw]
        tags=" ".join(str(t) for t in raw if t is not None).lower(); title=(p.get("title") or "").lower()
        idx=0
        if any(k in tags+title for k in ("method","dataset","measure")): idx=next((i for i,x in enumerate(ordered) if "method" in x["title"].lower()),0)
        elif any(k in tags+title for k in ("contradict","conflict","disagree")): idx=next((i for i,x in enumerate(ordered) if "discussion" in x["title"].lower() or "disagreement" in x["title"].lower()),len(ordered)-1)
        elif any(k in tags+title for k in ("gap","limitation")): idx=next((i for i,x in enumerate(ordered) if "gap" in x["title"].lower() or "limitation" in x["title"].lower()),len(ordered)-1)
        else: idx=next((i for i,x in enumerate(ordered) if "literature" in x["title"].lower() or "evidence" in x["title"].lower() or "foundations" in x["title"].lower()),min(2,len(ordered)-1))
        ordered[idx]["suggested_sources"].append({"id":p.get("id"),"title":p.get("title"),"doi":p.get("doi"),"url":p.get("url")})
    # PRI is retained as project research memory and explicitly feeds the gap/direction steps.
    pri_context=[]
    for run in project.get("pri_runs",[]):
        payload=run.get("result") or {}
        for rec in payload.get("recommendations",[]):
            item={"search_id":run.get("search_id"),"label":rec.get("label"),"description":rec.get("description"),"suggested_queries":rec.get("suggested_queries",[]),"coverage_status":rec.get("coverage_status")}
            pri_context.append(item)
            idx=next((i for i,x in enumerate(ordered) if "gap" in x["title"].lower() or "future" in x["title"].lower() or "direction" in x["title"].lower()),len(ordered)-1)
            ordered[idx].setdefault("pri_directions",[]).append(item)
    # IASR is carried into the synthesis/interpretation steps with original per-paper scores.
    iasr_context=[]
    for run in project.get("iasr_runs",[]):
        payload=run.get("result") or {}
        for row in payload.get("results",[]):
            item={"search_id":run.get("search_id"),"title":row.get("title"),"alignment_score":row.get("advanced_alignment_score"),"interpretation_report":row.get("advanced_alignment_report")}
            iasr_context.append(item)
            idx=next((i for i,x in enumerate(ordered) if "literature" in x["title"].lower() or "evidence" in x["title"].lower() or "synthesis" in x["title"].lower()),min(2,len(ordered)-1))
            ordered[idx].setdefault("iasr_interpretations",[]).append(item)
    return {"mode":mode,"project_id":project.get("id"),"project_name":project.get("name"),"generated_from":{"search_count":len(searches),"saved_item_count":len(items),"pri_run_count":len(project.get("pri_runs",[])),"iasr_run_count":len(project.get("iasr_runs",[]))},"pri_context_count":len(pri_context),"iasr_context_count":len(iasr_context),"steps":ordered,"limitations":["Ordering is a transparent heuristic based on query wording, saved-item tags/title and retained PRI/IASR outputs, not a semantic editorial judgement.","No audio, video, manuscript or journal submission file is generated by this roadmap. It is a structured planning sequence.","Review all source placement and complete missing evidence before publication."]}
