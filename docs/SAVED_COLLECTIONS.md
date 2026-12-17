# Saved research collections (issue #213)

A collection keeps records from any facet together, inside one project.

## Use it

1. In **Research Facets**, search, tick results and choose **Save to collection**.
2. In **Research Map**, open the **Saved collections** tab to create, open, rename, tag, archive or delete
   collections, add papers already saved to the project, remove records, and download the collection as JSON.

## Storage

Collections are JSON files in `<workspace>/research_maps/<project>/collections/`. Workspace backup, restore,
export, deletion and access isolation already cover that folder, so they cover collections too.

| Behaviour | What happens |
|---|---|
| Failed write | The existing file is unchanged |
| Concurrent writes | A per-collection file lock serialises them across threads and processes |
| Repeated create form | The same request id returns the same collection |
| Same record id added twice | Skipped and reported |
| Same DOI or PMID from another source | Kept once; the other source's provenance, access and licence go in `alternate_sources` |
| Preprint and article, or dataset and article | Kept as separate records |
| Damaged file | Reported, never overwritten; the last readable version can be restored and the damaged file is kept |
| Source record later disappears | The saved copy stays as it was saved |
| Symlinked file, lock or folder; invalid id | Rejected |

Limits: 5,000 records and 100 MB per collection. Missing source fields are named as unavailable, never filled in.

## Not included

REST endpoints need new entries in the access-control permission table. That file is protected, so the change is
proposed separately for the owner's approval.
