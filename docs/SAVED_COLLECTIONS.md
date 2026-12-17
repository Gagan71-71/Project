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

## Analyse and export

In the **Saved collections** tab, under **Analyse and export**:

1. Enter an exposure and an outcome to test a proposition, or leave both blank to describe the papers only.
2. Choose **Analyse collection**. The screen shows evidence for and against, how the papers relate and differ,
   stated limitations, gaps and what to check next.
3. Choose an export and download it.

| Export | Format | Notes |
|---|---|---|
| Study guide | Markdown | Papers, concepts, findings, limitations, open questions, references |
| Executive brief | Markdown | Question, findings, confidence, disagreement, next steps |
| Visual evidence report | One HTML file | Every bar is a count of saved records, with its references beside it |
| Slides | Editable `.pptx` | Real text boxes and tables; shortened text is given in full in the notes |
| Narration | Markdown script | **A script, not audio** |
| Audio | WAV | Only if the computer already has `say` (macOS), `espeak-ng` or `espeak` |

Rules that apply to every export:

- Every evidence statement cites the records behind it. An export with an uncited statement is refused.
- Text from paywalled, embargoed or login-restricted records is withheld. Their citation and access status stay.
- Datasets, journals and patents are listed but never counted as evidence for a finding.
- Changing the collection marks the analysis out of date and blocks export until it is run again.

Code: `collection_analysis.py`, `collection_exports.py` and `pptx_writer.py`. The last one writes PowerPoint files with
the standard library, so no dependency was added.

## Checked

Slides were opened, edited and saved with `python-pptx` 1.0.2, and rendered with LibreOffice. Opening them in Microsoft
PowerPoint and Keynote: NOT RUN. Audio with a real speech program: NOT RUN; tests use a stand-in program.

## Not included

REST endpoints need new entries in the access-control permission table. That file is protected, so the change is
proposed separately for the owner's approval.
