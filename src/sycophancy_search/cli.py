import argparse, json
from .engine import run_search, load_csv
from .benchmark import compare, evaluate
from .runtime_config import load_local_env, proxy_configuration_status

def main():
    # Read the git-ignored repository .env (shell values win) so settings such as
    # SYCO_PUBLIC_EGRESS_PROXY reach this process the same way they reach app.py.
    load_local_env()
    p = argparse.ArgumentParser(prog="sycophancy-search", description="Iterative AI sycophancy literature search")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--query", default="Sycophancy in AI"); r.add_argument("--iterations", type=int, default=8); r.add_argument("--per-provider", type=int, default=50); r.add_argument("--citations", action="store_true"); r.add_argument("--output", default="outputs/run")
    b = sub.add_parser("benchmark"); b.add_argument("--gold", required=True); b.add_argument("--systems", required=True); b.add_argument("--output", default="outputs/benchmark.json"); b.add_argument("--k", default="10,20,50")
    s = sub.add_parser("screen-pdfs"); s.add_argument("paths", nargs="+"); s.add_argument("--query", default="Sycophancy in AI"); s.add_argument("--output", default="outputs/pdf_screening.csv")
    c = sub.add_parser("compare"); c.add_argument("--ours", required=True); c.add_argument("--baseline", required=True); c.add_argument("--gold", default=None); c.add_argument("--gold-manifest", default=None, help="Independent-review manifest required for metrics"); c.add_argument("--output", default="outputs/comparison.json"); c.add_argument("--k", default="10,20,50")
    v = sub.add_parser("verify-evidence-bundle", help="Validate an evidence bundle's integrity (exit 1 if invalid)"); v.add_argument("path")
    sub.add_parser("egress-check", help="Report whether SYCO_PUBLIC_EGRESS_PROXY is present and valid (never prints its value; exit 2 if not usable)")
    e = sub.add_parser("export-evidence", help="Export a workspace project's evidence as an integrity-checked bundle"); e.add_argument("--workspace", default="data/workspace"); e.add_argument("--project", required=True); e.add_argument("--output", required=True)
    h = sub.add_parser("provider-health", help="Provider health report from saved diagnostics, or a live probe with --query"); h.add_argument("--input", default=None, help="JSON with provider diagnostics (engine result, scenario report or list)"); h.add_argument("--query", default=None, help="Run a live search_all probe through the secure transport"); h.add_argument("--per-provider", type=int, default=5); h.add_argument("--output", default=None)
    a = p.parse_args(); ks = tuple(int(x) for x in getattr(a, "k", "10,20,50").split(","))
    if a.cmd == "egress-check":
        status = proxy_configuration_status()
        print(json.dumps(status, indent=2))
        raise SystemExit(0 if status["valid"] else 2)
    if a.cmd == "run":
        result = run_search(a.query, a.iterations, a.per_provider, a.citations, output_dir=a.output)
        print(json.dumps({"papers": len(result["papers"]), "direct": sum(x["relevance_band"] == "direct" for x in result["papers"]), "errors": result["errors"], "output": a.output}, indent=2))
    elif a.cmd == "benchmark":
        result = evaluate(load_csv(a.systems), load_csv(a.gold), ks)
        from pathlib import Path; Path(a.output).parent.mkdir(parents=True, exist_ok=True); Path(a.output).write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))
    elif a.cmd == "screen-pdfs":
        import csv
        from pathlib import Path
        from .fulltext import screen_pdf
        rows = [screen_pdf(path, a.query) for path in a.paths]
        Path(a.output).parent.mkdir(parents=True, exist_ok=True)
        with open(a.output, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        print(json.dumps(rows, indent=2))
    elif a.cmd == "verify-evidence-bundle":
        from .evidence_bundle import read_evidence_bundle, EvidenceBundleError
        try:
            imported = read_evidence_bundle(a.path)
        except (EvidenceBundleError, OSError) as exc:
            print(json.dumps({"valid": False, "error": str(exc)}, indent=2)); raise SystemExit(1)
        print(json.dumps({"valid": True, "content_sha256": imported["content_sha256"],
                          "record_count": len(imported["records"]), "context": imported["context"]}, indent=2))
    elif a.cmd == "export-evidence":
        from .evidence_bundle import export_project_evidence, write_evidence_bundle
        from .workspace_store import WorkspaceStore
        bundle = export_project_evidence(WorkspaceStore(a.workspace).get_project(a.project))
        digest = write_evidence_bundle(a.output, bundle)
        print(json.dumps({"output": a.output, "record_count": bundle["record_count"],
                          "duplicates_collapsed": bundle["duplicates_collapsed"], "content_sha256": digest}, indent=2))
    elif a.cmd == "provider-health":
        from .provider_health import provider_health_cli
        raise SystemExit(provider_health_cli(a.input, a.query, a.per_provider, a.output))
    else:
        result = compare(a.ours, a.baseline, a.gold, ks, gold_manifest_path=a.gold_manifest)
        from pathlib import Path; Path(a.output).parent.mkdir(parents=True, exist_ok=True); Path(a.output).write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))

if __name__ == "__main__": main()
