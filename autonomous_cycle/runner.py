#!/usr/bin/env python3
"""Auditable research -> validate -> build -> test -> benchmark -> local publish cycle."""
from __future__ import annotations
import argparse, csv, datetime as dt, hashlib, json, os, re, shlex, shutil, subprocess, sys, time, urllib.parse
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/"src"))
from sycophancy_search.secure_egress import managed_get
CFG=json.loads((HERE/"config.json").read_text())
UA="IndependentResearchWorkspace/AutonomousCycle (+mailto:research-qa@example.org)"
_ACTIVE_RUN_OUTPUT=None

def stamp(): return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
def write_json(p,obj): p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps(obj,indent=2,ensure_ascii=False))
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def get_json(url, timeout=20):
    allowed={"api.openalex.org","api.crossref.org","api.semanticscholar.org"}
    response=managed_get(url,allowed_hosts=allowed,headers={"User-Agent":UA,"Accept":"application/json"},
                         timeout=timeout,max_response_bytes=8_000_000)
    try:
        response.raise_for_status()
        return json.loads(response.content.decode("utf-8","replace"))
    finally:
        response.close()
def safe_slug(s): return re.sub(r"[^a-z0-9]+","-",s.lower()).strip("-")[:60] or "research-cycle"

def workspace_copy_ignore(directory, names):
    """Exclude generated state and local credentials from an isolated copy."""
    ignored=set(shutil.ignore_patterns(
        ".git", ".venv", "venv", "env", "__pycache__", "*.py[cod]", "build", "dist", "*.egg-info",
        ".pytest_cache", ".mypy_cache", ".ruff_cache", ".coverage", "htmlcov", "*.log",
        ".env", ".env.*", ".aws", ".ssh", ".azure", ".kube", ".config", ".netrc", ".npmrc", ".pypirc",
        ".git-credentials", "secrets", "secrets.*", "*_secrets.*", "credentials*", "*credential*",
        "*.pem", "*.key", "*.p12", "*.pfx", "*.asc", "*.secret", "*.secrets", "*.tfstate*",
        "kubeconfig", "id_rsa*", "id_ed25519*",
    )(directory, names))
    # Keep the checked-in, credential-free template for fresh workspace setup.
    ignored.discard(".env.example")
    active=Path(_ACTIVE_RUN_OUTPUT).resolve() if _ACTIVE_RUN_OUTPUT else None
    current=Path(directory).resolve()
    if active and active.parent==current:
        ignored.add(active.name)
    if active and active==current:
        ignored.update(names)
    return ignored

def reject_symlinks(root):
    """Reject symlinks in a source tree before it is copied into an agent workspace.

    The copy operation also preserves symlinks (rather than dereferencing them) and
    validates the destination afterward to close the common check/copy race.
    A source tree containing symlinks is rejected; callers must replace them with
    regular files/directories before starting an autonomous cycle.
    """
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Symlink is not allowed as autonomous workspace source root.")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Autonomous workspace source must be an existing directory.")
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        for name in [*dirs, *files]:
            candidate = Path(current) / name
            if candidate.is_symlink():
                raise ValueError(f"Symlink is not allowed in autonomous workspace copy: {candidate.relative_to(root)}")

def copy_workspace_safely(source, destination):
    """Copy a quiescent source tree without following symlinks."""
    source = Path(source)
    # Inspect the caller-supplied root before resolve() can hide a root symlink.
    reject_symlinks(source)
    source = source.resolve(strict=True)
    destination = Path(destination)
    shutil.copytree(source, destination, ignore=workspace_copy_ignore, symlinks=True)
    try:
        reject_symlinks(destination)
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise

def safe_subprocess_env(workspace, source_env=None):
    """Build a minimal child environment without inherited credentials."""
    source = os.environ if source_env is None else source_env
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TMP", "TEMP", "TMPDIR",
               "LANG", "LC_ALL", "LC_CTYPE", "TERM")
    env = {key: source[key] for key in allowed if source.get(key)}
    env["HOME"] = str(workspace)
    if source.get("USERPROFILE"):
        env["USERPROFILE"] = str(workspace)
    env["PYTHONNOUSERSITE"] = "1"
    return env

def parse_agent_command(command):
    """Parse an executable and arguments; shell syntax is intentionally unsupported."""
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        raise ValueError(f"Invalid RESEARCH_AGENT_COMMAND: {exc}") from exc
    if not argv:
        raise ValueError("RESEARCH_AGENT_COMMAND must name an executable.")
    return argv

def container_agent_command(runtime, image, command, workspace):
    """Build a no-network container invocation; never execute the agent on host."""
    if Path(runtime).name not in {"docker", "podman"}:
        raise ValueError("Agent container runtime must be Docker or Podman.")
    # A mutable tag can silently change the code executed by an autonomous agent.
    # Require a content-addressed image so the runtime cannot pull a different build
    # under the same tag between review, test and execution.
    if not image or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:+-]*@sha256:[a-f0-9]{64}", image):
        raise ValueError("RESEARCH_AGENT_CONTAINER_IMAGE must be pinned by a lowercase sha256 digest.")
    workspace_path=Path(workspace).resolve(strict=True)
    if not workspace_path.is_dir():
        raise ValueError("Agent workspace must be an existing directory.")
    # Docker/Podman --mount uses comma-separated options; reject paths that could
    # inject additional mount options into the generated argument.
    if any(ch in str(workspace_path) for ch in (",", "\n", "\r")):
        raise ValueError("Agent workspace path contains unsupported mount syntax.")
    workspace=str(workspace_path)
    # On POSIX hosts, map the container process to the invoking non-root user.
    # This prevents a compromised agent from writing root-owned files through
    # the only writable bind mount. Refuse root execution rather than silently
    # running the agent with container UID 0.
    uid_getter = getattr(os, "getuid", None)
    gid_getter = getattr(os, "getgid", None)
    user_args = []
    if uid_getter is not None and gid_getter is not None:
        uid, gid = uid_getter(), gid_getter()
        if uid == 0:
            raise ValueError("Agent container must run under a non-root host identity.")
        user_args = ["--user", f"{uid}:{gid}"]
    return [runtime,"run","--rm","-i",*user_args,"--network=none","--read-only","--cap-drop=ALL",
            "--security-opt=no-new-privileges","--pids-limit=256","--memory=4g","--cpus=2",
            "--tmpfs","/tmp:rw,nosuid,nodev,size=1g","--mount",f"type=bind,src={workspace},dst=/workspace,rw",
            "--workdir","/workspace",image,*command]
def source_entry(provider, record):
    return {
      "provider":provider,
      "title":record.get("title") or record.get("display_name") or "",
      "doi":record.get("doi") or "",
      "year":record.get("publication_year") or record.get("year"),
      "url":record.get("id") or record.get("URL") or record.get("url") or "",
      "abstract":record.get("abstract") or record.get("abstract_inverted_index") or "",
      "authors":record.get("authorships") or record.get("author") or [],
      "retrieved_at":dt.datetime.now(dt.timezone.utc).isoformat()
    }
def search_openalex(query, limit):
    url="https://api.openalex.org/works?"+urllib.parse.urlencode({"search":query,"per-page":min(limit,100),"mailto":"research-qa@example.org"})
    d=get_json(url,CFG["request_timeout_seconds"])
    return [source_entry("OpenAlex",x) for x in d.get("results",[])]
def search_crossref(query, limit):
    url="https://api.crossref.org/works?"+urllib.parse.urlencode({"query":query,"rows":min(limit,100),"mailto":"research-qa@example.org"})
    d=get_json(url,CFG["request_timeout_seconds"])
    return [source_entry("Crossref",x) for x in d.get("message",{}).get("items",[])]
def search_semantic(query,limit):
    url="https://api.semanticscholar.org/graph/v1/paper/search?"+urllib.parse.urlencode({"query":query,"limit":min(limit,100),"fields":"title,year,abstract,externalIds,url,authors"})
    d=get_json(url,CFG["request_timeout_seconds"])
    out=[]
    for x in d.get("data",[]):
        out.append({"provider":"Semantic Scholar","title":x.get("title",""),"doi":(x.get("externalIds") or {}).get("DOI",""),
          "year":x.get("year"),"url":x.get("url",""),"abstract":x.get("abstract") or "",
          "authors":x.get("authors") or [],"retrieved_at":dt.datetime.now(dt.timezone.utc).isoformat()})
    return out
def dedupe(records):
    seen=set(); out=[]
    for r in records:
        key=(str(r.get("doi") or "").lower().replace("https://doi.org/","").strip() or re.sub(r"\W+"," ",r.get("title","").lower()).strip())
        if key and key not in seen: seen.add(key); out.append(r)
    return out
def run_tests(workspace, out, runtime, image):
    env=safe_subprocess_env(workspace)
    env["PYTHONPATH"]="/workspace/src"
    env["DISABLE_EMBEDDINGS"]="1"
    cmd=container_agent_command(runtime,image,["python","-m","pytest","-q","tests"],workspace)
    if not (workspace/"tests").exists(): return {"status":"not_run","reason":"No tests directory in isolated workspace"}
    p=subprocess.run(cmd,cwd=workspace,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=7200)
    (out/"test.log").write_text(p.stdout)
    return {"status":"passed" if p.returncode==0 else "failed","return_code":p.returncode,"log":"test.log","command":"pytest -q tests"}
def benchmark(workspace,out,runtime,image):
    # Execute existing benchmark tests; do not invent quality scores from absent gold labels.
    candidates=[workspace/"tests/test_large_scale_benchmark.py",workspace/"tests/test_multi_topic_suite.py"]
    existing=[str(p.relative_to(workspace)) for p in candidates if p.exists()]
    if not existing: return {"status":"not_run","reason":"No benchmark test modules found"}
    p=subprocess.run(container_agent_command(runtime,image,["python","-m","pytest","-q",*existing],workspace),cwd=workspace,env=safe_subprocess_env(workspace),text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=7200)
    (out/"benchmark.log").write_text(p.stdout)
    return {"status":"passed" if p.returncode==0 else "failed","return_code":p.returncode,"modules":existing,"log":"benchmark.log",
            "quality_note":"Passing benchmark code tests is not a retrieval-quality score. Gold-labelled topic runs are reported separately."}
def main():
    ap=argparse.ArgumentParser()
    g=ap.add_mutually_exclusive_group(required=True); g.add_argument("--prompt"); g.add_argument("--prompt-file")
    ap.add_argument("--workspace",default=str(ROOT)); ap.add_argument("--agent-command",default=os.getenv("RESEARCH_AGENT_COMMAND",""))
    args=ap.parse_args()
    prompt=args.prompt if args.prompt is not None else Path(args.prompt_file).read_text()
    if not prompt.strip(): raise SystemExit("Research prompt is empty.")
    runid=stamp()+"_"+safe_slug(prompt[:70]); out=HERE/"reports"/runid; out.mkdir(parents=True)
    global _ACTIVE_RUN_OUTPUT
    _ACTIVE_RUN_OUTPUT=out
    stages=[]
    def stage(name,status,detail): stages.append({"stage":name,"status":status,"detail":detail})
    # 1. Research
    records=[]; provider_results={}
    for name,fn in [("OpenAlex",search_openalex),("Crossref",search_crossref)]:
        try:
            got=fn(prompt,CFG["max_records_per_provider"]); records+=got
            provider_results[name]={"status":"passed","records":len(got)}
        except Exception as e:
            provider_results[name]={"status":"failed","error":str(e)}
    if os.getenv("SEMANTIC_SCHOLAR_API_KEY") or CFG.get("try_semantic_scholar",False):
        try:
            got=search_semantic(prompt,CFG["max_records_per_provider"]); records+=got
            provider_results["Semantic Scholar"]={"status":"passed","records":len(got)}
        except Exception as e: provider_results["Semantic Scholar"]={"status":"failed","error":str(e)}
    records=dedupe(records)
    write_json(out/"literature_evidence.json",records)
    stage("literature_research","passed" if records else "attention_required",{"providers":provider_results,"unique_records":len(records)})
    # 2. Integrity / evidence limits
    integrity=[]
    for r in records:
        doi=str(r.get("doi") or "")
        integrity.append({"title_present":bool(r.get("title")),"year_valid":isinstance(r.get("year"),int) and 1600<=r["year"]<=dt.datetime.now().year+1,
          "doi_present":bool(doi),"url_present":bool(r.get("url")),"provider":r["provider"]})
    stage("metadata_validation","passed" if records and all(x["title_present"] for x in integrity) else "attention_required",
          {"records_checked":len(integrity),"missing_titles":sum(not x["title_present"] for x in integrity)})
    # 3. Research synthesis & implementation spec; no unsupported claim of LLM synthesis.
    report={
      "prompt":prompt,"generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
      "research_summary":"Raw provider records are collected for this prompt. This runner does not generate a literature synthesis unless a configured research-agent backend is invoked.",
      "corpus_size":len(records),"providers":provider_results,
      "candidate_gaps":["Assess relevance against human-labelled judgements","Measure recall against a defined topic corpus","Test evidence alignment and contradiction handling","Measure full-text access and lawful coverage"],
      "implementation_plan":["Define acceptance criteria from the research prompt","Implement only in isolated workspace","Run unit/regression tests","Run benchmark tests and compare to a frozen baseline","Package only if all required gates pass"],
      "limitations":["Provider search is metadata-oriented","No full-text interpretation is claimed by this runner","No claim of novelty or superiority without external review"]
    }
    write_json(out/"research_and_gap_report.json",report)
    stage("research_synthesis_and_gap_analysis","drafted",{"file":"research_and_gap_report.json"})
    # 4. Isolated workspace
    # Preserve the caller-supplied path so the copy guard can reject a symlink root.
    src=Path(args.workspace)
    work=out/"isolated_workspace"
    copy_workspace_safely(src,work)
    stage("isolated_build_workspace","ready",{"path":"isolated_workspace","source_read_only":True})
    # 5. Build: optional coding agent adapter. Explicitly no agent = spec-only.
    build={"status":"build_not_executed","reason":"No RESEARCH_AGENT_COMMAND configured; no coding agent was invoked."}
    if args.agent_command:
        try:
            agent_argv=parse_agent_command(args.agent_command)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        runtime=shutil.which(os.getenv("RESEARCH_AGENT_CONTAINER_RUNTIME","docker"))
        image=os.getenv("RESEARCH_AGENT_CONTAINER_IMAGE","").strip()
        if not runtime or not image:
            build={"status":"blocked_container_unavailable","reason":"Host execution is disabled. Configure Docker/Podman and a prebuilt RESEARCH_AGENT_CONTAINER_IMAGE; no credentials or host filesystem are passed to agents."}
        else:
            report_dir=work/".codex-research"; report_dir.mkdir()
            shutil.copy2(out/"research_and_gap_report.json",report_dir/"gap_report.json")
            task=("Implement only in /workspace. Read .codex-research/gap_report.json. Preserve APIs; add tests. "
                  "Do not access external network, credentials, host files, or deploy. Prompt:\n"+prompt)
            container_cmd=container_agent_command(runtime,image,agent_argv,work)
            p=subprocess.run(container_cmd,shell=False,input=task,text=True,cwd=work,env=safe_subprocess_env(work),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=7200)
            (out/"build_agent.log").write_text(p.stdout)
            build={"status":"completed" if p.returncode==0 else "failed","return_code":p.returncode,"log":"build_agent.log",
                   "isolation":{"runtime":Path(runtime).name,"network":"disabled","root_filesystem":"read_only","writable_mount":"isolated_workspace_only","credentials":"not_inherited"}}
    write_json(out/"build_result.json",build); stage("implementation",build["status"],build)
    # 6. Test and benchmark isolated workspace
    runtime=shutil.which(os.getenv("RESEARCH_AGENT_CONTAINER_RUNTIME","docker"))
    image=os.getenv("RESEARCH_AGENT_CONTAINER_IMAGE","").strip()
    if build["status"]!="completed":
        tests={"status":"not_run","reason":"No code patch generated in this run."}
        bench={"status":"not_run","reason":"No code patch generated in this run."}
    elif not runtime or not image:
        tests={"status":"blocked_container_unavailable","reason":"Tests of isolated agent output are never executed on the host; Docker/Podman and an agent image are required."}
        bench={"status":"blocked_container_unavailable","reason":"Benchmark tests require the same isolated no-network container boundary."}
    else:
        tests=run_tests(work,out,runtime,image)
        bench=benchmark(work,out,runtime,image)
    stage("regression_tests",tests["status"],tests); stage("benchmark_validation",bench["status"],bench)
    # 7. Release gate
    passed=(build["status"]=="completed" and tests["status"]=="passed" and bench["status"]=="passed")
    release={"status":"local_release_candidate" if passed else "blocked","publish_target":"local_artifact_only",
      "public_deployment":False,"reason":"All build/test/benchmark gates passed" if passed else "Build, tests or benchmark gates incomplete/failed"}
    if passed:
        manifest=[]
        for p in work.rglob("*"):
            if p.is_file() and "autonomous_cycle/reports" not in str(p):
                manifest.append({"path":str(p.relative_to(work)),"sha256":sha(p),"bytes":p.stat().st_size})
        write_json(out/"release_manifest.json",manifest)
        shutil.make_archive(str(out/"release_candidate"),"zip",work)
    write_json(out/"release_gate.json",release); stage("local_publication",release["status"],release)
    final={"run_id":runid,"status":"passed" if passed else "incomplete_or_blocked","stages":stages,
           "artifacts":["literature_evidence.json","research_and_gap_report.json","build_result.json","test.log","benchmark.log","release_gate.json"],
           "autonomy_boundary":"Research collection and orchestration run automatically. AI code generation requires a configured local coding-agent command. Public deployment and production merge are disabled; local release candidate only.",
           "prompt":prompt}
    write_json(out/"cycle_summary.json",final)
    print(json.dumps(final,indent=2))
    return 0 if passed else 2
if __name__=="__main__": raise SystemExit(main())
