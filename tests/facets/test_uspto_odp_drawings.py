"""USPTO ODP drawings capability: locate the drawings document (code DRW); never download here."""
from unittest.mock import patch

import pytest

from sycophancy_search import providers
from sycophancy_search.facets import uspto_odp

DOCS = {"documentBag": [
    {"documentIdentifier": "AAA1", "documentCode": "CLM", "officialDate": "2021-01-05T00:00:00",
     "downloadOptionBag": [{"mimeTypeIdentifier": "PDF", "downloadUrl": "https://api.uspto.gov/api/v1/download/a.pdf"}]},
    {"documentIdentifier": "DRW1", "documentCode": "DRW", "documentCodeDescriptionText": "Drawings-only black and white line drawings",
     "officialDate": "2021-01-05T00:00:00",
     "downloadOptionBag": [{"mimeTypeIdentifier": "PDF", "downloadUrl": "https://api.uspto.gov/api/v1/download/d.pdf"},
                           {"mimeTypeIdentifier": "XML", "downloadUrl": "http://api.uspto.gov/plain.xml"},
                           {"mimeTypeIdentifier": "PDF", "downloadUrl": "https://evil.example.com/d.pdf"}]},
]}


def test_drawings_are_located_on_the_api_host_only():
    out = uspto_odp.parse_drawing_documents(DOCS)
    assert out == [{"document_identifier": "DRW1", "official_date": "2021-01-05",
                    "description": "Drawings-only black and white line drawings", "formats": ["PDF"],
                    "download_hosts": ["api.uspto.gov"]}]


def test_no_drawing_document_is_an_empty_list_and_a_bad_body_raises():
    assert uspto_odp.parse_drawing_documents({"documentBag": []}) == []
    with pytest.raises(uspto_odp.MalformedProviderResponse):
        uspto_odp.parse_drawing_documents({"count": 3})


def test_documents_endpoint_is_built_from_the_application_number_only():
    assert uspto_odp.documents_endpoint("16/123,456") == \
        "https://api.uspto.gov/api/v1/patent/applications/16123456/documents"
    with pytest.raises(ValueError):
        uspto_odp.documents_endpoint("../")


def test_listing_requires_the_odp_key_profile():
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append((url, kw))
        return DOCS
    with patch.object(providers, "_get", fake_get):
        out = uspto_odp.list_drawing_documents("16123456")
    assert out[0]["document_identifier"] == "DRW1"
    assert calls[0][1] == {"credential": "uspto_odp", "credential_required": True}
