from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from autonomous_control.cloud_supervisor import claim_next,finish_task,has_queued,initial_state,load,save

def seed():
 return {"schema_version":1,"queue_id":"test","tasks":[
  {"id":"A","kind":"contract_ci","status":"queued","max_attempts":2},
  {"id":"B","kind":"readiness_audit","status":"blocked"}]}

def test_claim_and_complete_require_owning_run():
 s=initial_state(seed()); t=claim_next(s,"100",now=10); assert t["id"]=="A"
 try: finish_task(s,"A","101",success=True,now=11)
 except ValueError as e: assert "lease" in str(e)
 else: raise AssertionError("foreign run completed task")
 finish_task(s,"A","100",success=True,now=12); assert s["tasks"][0]["status"]=="succeeded"
 assert not has_queued(s)

def test_failure_retries_only_to_bounded_limit():
 s=initial_state(seed()); claim_next(s,"100",now=10)
 finish_task(s,"A","100",success=False,error="transient",now=11); assert s["tasks"][0]["status"]=="queued"
 claim_next(s,"101",now=12); finish_task(s,"A","101",success=False,error="still broken",now=13)
 assert s["tasks"][0]["status"]=="failed" and not has_queued(s)

def test_expired_lease_recovers_but_charges_attempt():
 s=initial_state(seed()); claim_next(s,"100",now=10,lease_seconds=5)
 t=claim_next(s,"101",now=16); assert t["id"]=="A"
 assert s["tasks"][0]["attempts"]==2 and s["tasks"][0]["lease"]["run_id"]=="101"

def test_blocked_tasks_are_never_claimed():
 s=initial_state(seed()); assert claim_next(s,"100",now=10)["id"]=="A"
 assert claim_next(s,"101",now=10) is None

def test_state_round_trips_atomically(tmp_path):
 p=tmp_path/"runtime"/"queue.json"; s=initial_state(seed()); save(p,s); assert load(p)==s

def test_unknown_task_kind_and_bad_run_id_fail_closed():
 bad=seed(); bad["tasks"][0]["kind"]="arbitrary_shell"
 try: initial_state(bad)
 except ValueError: pass
 else: raise AssertionError("unsupported kind accepted")
 s=initial_state(seed())
 try: claim_next(s,"notnumeric")
 except ValueError: pass
 else: raise AssertionError("invalid run ID accepted")
