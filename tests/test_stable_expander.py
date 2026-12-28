"""Panels people type into get a key, so a rerun does not close them."""
from sycophancy_search import back_navigation


def test_key_is_passed_where_streamlit_supports_it():
    class Streamlit:
        def expander(self, label, expanded=False, key=None):
            return label, expanded, key

    assert back_navigation.expander(Streamlit(), "Panel", "k", expanded=True) == ("Panel", True, "k")


def test_older_streamlit_without_expander_keys_still_draws_the_panel():
    class Streamlit:
        def expander(self, label, expanded=False):
            return label, expanded

    assert back_navigation.expander(Streamlit(), "Panel", "k") == ("Panel", False)
