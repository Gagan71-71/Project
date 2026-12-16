# Formidable in plain English

## What it does

Formidable helps you research a question across five kinds of sources and tells you how far to trust
what it finds.

- **Articles:** research papers.
- **Datasets:** published data you can download and reuse.
- **Journals:** where papers are published, and whether a journal is listed in trusted directories.
- **Patents:** US patents and patent applications.
- **Primary sources:** original records, such as government notices, clinical trial registrations and
  court opinions.

It also checks claims against evidence, compares a drawing with patent drawings, and saves what you
find into a Research Map.

## How to use the Research Facets page

1. Open the app and pick **Research Facets** in the menu.
2. Type your question and choose which kinds of sources to search.
3. Press search. You get results grouped by kind, plus a table that says what happened with each
   source.
4. Tick the results you want to keep, choose a map, and press **Add N selected to map** (N is how many you ticked).

## Reading the status table

| Status | What it means | What to do |
|---|---|---|
| success | The source answered with results. | Nothing. |
| zero_results | The source answered but found nothing. | Try other words. |
| blocked_egress_not_configured | The app is not allowed out to the internet yet. | The Squid proxy on the Mac needs to be running and set up. |
| blocked_egress_host_not_allowed | The proxy is running but this source's website isn't on its allowlist. | Approve the allowlist change in `docs/FACET_PROVIDER_EGRESS.md`. |
| blocked_missing_credential | This source needs a key that isn't set. | Add the key as a GitHub secret (the USPTO Open Data Portal needs one). |
| rate_limited | The source asked us to slow down. | Try again later. |
| blocked_provider_refused | The source refused the request. | Check the key or the source's terms. |
| error | Something else went wrong. Details are hidden so no secret can leak. | Check the logs. |

If a source cannot be reached, Formidable says so. It never fills the gap with made-up results.

## What the claim checker says

It breaks a claim into small parts and checks each one.

- **Supported:** good sources back it.
- **Partially supported:** only weaker sources back it, or part of it is unresolved.
- **Contradicted:** good sources say the opposite.
- **Misleading:** some parts are backed and others are contradicted.
- **Insufficient evidence:** the evidence disagrees or doesn't settle it.
- **Unverified:** there was nothing to check it with. This never means "false".

Search snippets and AI-written answers never count as evidence.

## What the drawing search says

It finds patent drawings that look similar to yours from a local collection. "Similar looking" is not
a legal finding: it does not tell you whether something infringes a patent or is new.

## Rules it follows

- It never shows a patent application as a granted patent.
- It never guesses a licence. Unknown stays unknown.
- It never links two records just because their titles look alike.
- It never gets around paywalls. Restricted records are kept in their own section.
- Keys live in GitHub secrets and are never shown, logged or put in web addresses.

## What still needs a person

1. Start the Squid proxy on the Mac.
2. Approve adding the new source websites, including `api.uspto.gov`, to the proxy's allowlist
   (written up in `docs/FACET_PROVIDER_EGRESS.md`).
3. Patents: USPTO paused PatentsView on 2026-03-20, so the app now uses the USPTO Open Data Portal
   (PR #182). Get a free key there (it needs a USPTO.gov account checked through ID.me) and save it as
   the GitHub secret `USPTO_ODP_API_KEY`.
4. To check claims with a model on your own computer, run Ollama on the Mac and set
   `SYCO_LOCAL_VERIFIER_URL` and `SYCO_LOCAL_VERIFIER_MODEL` (PR #185). Without it, claims stay
   "unverified" rather than guessed.
5. For drawing search, choose a set of patent drawings you're happy to use; only test drawings exist now.
6. Scoring results against human labels is postponed; nothing waits on it.
7. Decide when to merge the open pull requests. Nothing is merged or deployed without your say-so.

The full, current list of what's done and what's waiting lives in `docs/engineering_inventory.json`
and the tables generated from it in `docs/MASTER_ENGINEERING_BACKLOG.md`.
