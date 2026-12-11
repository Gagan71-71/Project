"""Paper-level licence summary adapter. Missing evidence is always held, never treated as permission."""
from __future__ import annotations
from .trident_licence_core import triage

DISCLAIMER = ("Licence status is an automated evidence-based risk screen, not legal advice "
              "or permission to reuse. Confirm the licence, rights-holder authority, "
              "third-party content, and intended use before downloading, redistributing, "
              "training on, or otherwise reusing full text or supplementary material.")

def summarize_paper_licence(paper: dict) -> dict:
    # Accept only explicit declarations carried by provider metadata or a verified licence field.
    raw = []
    for key in ("license", "licence", "license_id", "licence_id", "rights", "license_name"):
        value = paper.get(key)
        if isinstance(value, str) and value.strip():
            raw.append({"where": "registry_field", "text": value.strip()})
        elif isinstance(value, list):
            raw.extend({"where": "registry_field", "text": str(v)} for v in value if str(v).strip())
    for key in ("license_text", "licence_text"):
        value = paper.get(key)
        if isinstance(value, str) and value.strip():
            raw.append({"where": "licence_file", "text": value.strip()})
    license_url = paper.get("license_url") or paper.get("licence_url") or ""
    terms_url = paper.get("access_terms_url") or paper.get("terms_url") or ""
    result = triage({"declarations": raw, "terms_url": terms_url, "notes": list(paper.get("licence_notes") or paper.get("license_notes") or paper.get("notes") or [])}, ("inspect", "clean", "train", "publish_results"))
    authors = paper.get("authors") or paper.get("author") or ""
    email = paper.get("corresponding_author_email") or paper.get("author_email") or paper.get("email") or ""
    landing = paper.get("url") or paper.get("publisher_url") or paper.get("doi_url") or ""
    contact = {
        "author_names": authors,
        "email": email,
        "contact_url": landing if not email else "mailto:" + str(email),
        "instruction": ("Contact the corresponding author at the listed email to request written permission."
                       if email else "No author email was present in the retrieved metadata. Contact the corresponding author through the paper's publisher or repository landing page and request written permission.")
    }
    unlicensed = result["state"] == "UNKNOWN_HOLD"
    summary = {
        "state": result["state"],
        "declared_licences": result["licences"],
        "flags": result["flags"],
        "conditions": result["conditions"],
        "message": result["message"],
        "author_contact": contact if unlicensed else None,
        "disclaimer": DISCLAIMER,
        "reuse_decision": "HOLD — no verified reuse permission found" if unlicensed else
                          ("HUMAN REVIEW REQUIRED" if result["state"] == "REVIEW" else
                           ("NOT PERMITTED for at least one requested use" if result["state"] == "NOT_PERMITTED" else
                            "No known blocker for the selected uses; verify scope and conditions")),
        "evidence_source": "paper metadata / supplied licence text only; no licence inferred from open-access status",
        "license_url": license_url or None,
        "access_terms_url": terms_url or None,
    }
    return summary
