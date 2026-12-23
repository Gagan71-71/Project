from __future__ import annotations

from sycophancy_search import causal_adjudicator as ca
from sycophancy_search.causal_term_ranking import describe, match_paper, order_by_causal_terms

AI = ca.FIELDS["AI / machine learning"]
MED = ca.FIELDS["Medicine"]


def read(abstract, limits=AI, title="A study"):
    return match_paper({"title": title, "abstract": abstract}, ["ablation"], limits)


def test_direction_size_and_strength_come_from_the_tested_sentence():
    m = read("We perform ablation of the heads, which reduces sycophancy by 40%.")
    assert (m["level"], m["direction"], m["strength"]) == ("tested", "negative", "strong")
    assert m["effect_size"] == {"size": "large", "value": "40%"}
    up = read("We perform ablation of the heads, which increases sycophancy by 3%.")
    assert (up["direction"], up["effect_size"]["size"], up["strength"]) == ("positive", "small", "mild")


def test_the_field_decides_what_counts_as_large():
    text = "We perform ablation of the heads, which reduces sycophancy by 22%."
    assert read(text, AI)["effect_size"]["size"] == "large"
    assert read(text, MED)["effect_size"]["size"] == "moderate"


def test_from_to_is_read_as_points_and_gives_the_direction():
    m = read("Our ablation experiments moved agreement from 62% to 38%.")
    assert (m["direction"], m["effect_size"]["value"]) == ("negative", "24 points")


def test_the_following_sentence_supplies_the_size():
    m = read("We perform ablation of the attention heads. This reduces sycophancy by 30%.")
    assert m["effect_size"]["value"] == "30%" and m["direction"] == "negative"
    assert m["context"] == "This reduces sycophancy by 30%."
    other = read("We perform ablation of the attention heads. Accuracy on another task rose by 30%.")
    assert other["effect_size"] is None and other["context"] == "" and other["strength"] == "mild"


def test_an_untested_claim_is_at_most_mild_and_a_mention_has_no_strength():
    claimed = read("Sycophancy is driven by training, and ablation reduces it by 60%.")
    assert (claimed["level"], claimed["strength"]) == ("claimed", "mild")
    background = read("BACKGROUND: Prior work used ablation to reduce sycophancy by 60%.")
    assert (background["level"], background["strength"], background["effect_size"]) == ("mentioned", "none", None)
    nothing = read("We perform ablation of the heads and find no significant change in sycophancy.")
    assert (nothing["direction"], nothing["strength"]) == ("no clear effect", "none")


def test_ratio_uses_the_engine_limits_and_direction():
    assert ca.effect_size("The hazard ratio was 0.95.", *MED)["size"] == "small"
    assert ca.effect_size("The hazard ratio was 0.61.", *MED)["size"] == "large"
    assert ca.direction_of("The hazard ratio was 1.40.") == "positive"


def test_stronger_effect_orders_first_within_the_same_level():
    weak = {"title": "w", "abstract": "We perform ablation, which reduces sycophancy by 2%.", "relevance_score": 1.0}
    strong = {"title": "s", "abstract": "We perform ablation, which reduces sycophancy by 50%.", "relevance_score": 1.0}
    out = order_by_causal_terms({"top_results": [weak, strong], "papers": [weak, strong]}, ["ablation"], top_k=2)
    assert [p["title"] for p in out["top_results"]] == ["s", "w"]
    assert describe(out["top_results"][0]["causal_match"]).endswith("negative · large (50%) · strong causal")
