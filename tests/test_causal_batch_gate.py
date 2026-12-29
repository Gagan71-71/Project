import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "causal_batch_gate", Path(__file__).resolve().parents[1] / "scripts" / "causal_batch_gate.py")
gate = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gate)


def run(n, right, critical=()):
    return {str(i): {"case_id": str(i), "family": "f", "correct": i < right,
                     "critical": ["false_direct"] if i in critical else []} for i in range(n)}


def test_five_point_gain_on_small_set_is_only_promising():
    out = gate.compare(run(100, 50), run(100, 55))
    assert out["gain_points"] == 5.0 and out["verdict"] == "PROMISING"


def test_large_clear_gain_is_kept():
    assert gate.compare(run(100, 50), run(100, 70))["verdict"] == "KEEP"


def test_new_critical_error_rejects_even_with_gain():
    out = gate.compare(run(100, 50), run(100, 80, critical={99}))
    assert out["verdict"] == "REJECT" and out["new_critical_errors"] == ["99:false_direct"]


def test_loss_rejects_and_equal_is_no_change():
    assert gate.compare(run(10, 6), run(10, 5))["verdict"] == "REJECT"
    assert gate.compare(run(10, 6), run(10, 6))["verdict"] == "NO_CHANGE"


def test_different_case_sets_are_refused():
    with pytest.raises(ValueError):
        gate.compare(run(10, 5), run(11, 5))
