import argparse, json
from .engine import run_search, load_csv
from .benchmark import compare, evaluate

def main():
    p = argparse.ArgumentParser(prog="sycophancy-search", description="Iterative AI sycophancy literature search")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--query", default="Sycophancy in AI"); r.add_argument("--iterations", type=int, default=8); r.add_argument("--per-provider", type=int, default=50); r.add_argument("--citations", action="store_true"); r.add_argument("--output", default="outputs/run")
    b = sub.add_parser("benchmark"); b.add_argument("--gold", required=True); b.add_argument("--systems", required=True); b.add_argument("--output", default="outputs/benchmark.json"); b.add_argument("--k", default="10,20,50")
    s = sub.add_parser("screen-pdfs"); s.add_argument("paths", nargs="+"); s.add_argument("--query", default="Sycophancy in AI"); s.add_argument("--output", default="outputs/pdf_screening.csv")
    c = sub.add_parser("compare"); c.add_argument("--ours", required=True); c.add_argument("--baseline", required=True); c.add_argument("--gold", required=True); c.add_argument("--output", default="outputs/comparison.json"); c.add_argument("--k", default="10,20,50")
    a = p.parse_args(); ks = tuple(int(x) for x in getattr(a, "k", "10,20,50").split(","))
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
    else:
        result = compare(a.ours, a.baseline, a.gold, ks)
        from pathlib import Path; Path(a.output).parent.mkdir(parents=True, exist_ok=True); Path(a.output).write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))

if __name__ == "__main__": main()
