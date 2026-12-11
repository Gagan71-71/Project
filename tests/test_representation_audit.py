import pytest
from sycophancy_search.representation_audit import audit_representation

def test_representation_counts_categories():
    r=audit_representation([{"country":"US"},{"country":"UK"},{"country":"US"}], ["country"]); assert r["dimensions"]["country"]["groups"][0]["count"]==2
def test_missingness_calculated():
    r=audit_representation([{"x":"a"},{"x":None},{"x":""}], ["x"]); assert r["dimensions"]["x"]["missing"]==2 and r["dimensions"]["x"]["missing_rate"]==pytest.approx(2/3)
def test_empty_dataset_safe():
    r=audit_representation([], ["x"]); assert r["dimensions"]["x"]["missing_rate"]==0

def test_small_groups_flagged():
    r=audit_representation([{"x":"a"},{"x":"b"}], ["x"], min_group_n=2); assert all(x["small_group_suppressed"] for x in r["dimensions"]["x"]["groups"])
def test_common_group_not_flagged():
    r=audit_representation([{"x":"a"} for _ in range(5)], ["x"], min_group_n=5); assert not r["dimensions"]["x"]["groups"][0]["small_group_suppressed"]
def test_no_sensitive_attribute_inference():
    r=audit_representation([{"paper":"x"}], ["race"]); assert r["dimensions"]["race"]["missing"]==1
def test_no_automatic_reweighting():
    r=audit_representation([{"x":"a"},{"x":"a"},{"x":"b"}], ["x"]); assert any("No automatic reweighting" in x for x in r["limitations"])
def test_missing_dimension_is_reported():
    r=audit_representation([{}], ["unknown"]); assert r["dimensions"]["unknown"]["missing"]==1
def test_invalid_min_group_rejected():
    with pytest.raises(ValueError): audit_representation([], ["x"], min_group_n=0)
def test_duplicate_records_are_counted_as_supplied():
    rows=[{"id":"1","x":"a"},{"id":"1","x":"a"}]; assert audit_representation(rows,["x"])["record_count"]==2
