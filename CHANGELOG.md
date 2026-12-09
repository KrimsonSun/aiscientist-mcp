# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Each package is
versioned on its own ([Semantic Versioning](https://semver.org/)) and released with the tag
`<package>-vX.Y.Z`.

## [Unreleased]

### Fixed

- retigene-rag 0.0.2: the two readings of a gene are paired by sentence number. When one batch of one
  reading had no readable reply, that reading used to be shorter than the other, and the merge by position
  compared the wrong sentences or stopped with an index error. A sentence only one reading has is kept
  unagreed, so it cannot meet A.
- retigene-rag 0.0.2: a gene with a sentence that no reading could read is `unresolved`, with no review call.
  It used to be graded N by rule when its unread sentences were its only ones with a claim.
- retigene-rag 0.0.2: `subject_is_gene_dosage` written as the string `"false"` is read as false; `bool("false")`
  is true. Grades of a curation in which every reply was read are unchanged (rules revision 17).
- variant-annotation 0.0.3: a VCF whose header has no `##contig` lines is annotated. With a
  reference FASTA configured, `bcftools norm` used to stop with "Invalid BCF, CONTIG id=0 not
  present in the header"; the contigs now come from the reference's `.fai` first.
- variant-annotation 0.0.3: SpliceAI starts when its environment is mounted at a path other than
  the one it was created at. Its launcher is run with the interpreter next to it, where it used to
  fail with "No such file or directory" and the scores were left out.
- scrna-analysis 0.0.6: an `input` given as a bare file name finds a checkpoint that another
  analysis of the run handed off, as `work/<name>` already did. `run_de` with
  `input: adata_annotated.h5ad` used to answer "matches no .h5ad file in this run".

### Added

- `retigene-rag` 0.0.1: questions about the RetiGene papers (RCHENLAB/AiScientist #95). Search tools for an
  agent: keyword search over every sentence (`search_sentences`), chunk co-embedding search with an optional
  keyword filter (`search_passages`) and `read_passage`. The corpus-wide curation of haploinsufficient genes
  (`submit_curation` / `curation_status`, through `common.jobs`) reads every sentence that states a dosage
  mechanism or holds the agent's terms, and grades each gene from its own sentences with the sentence rules
  of #99 (Ziyao Ma): the check model reads each gene twice, the review model grades A / B / N by the
  curator's definitions, and the code checks every quote and bounds the grade. `get_genes` and
  `get_evidence` give the gene and sentence tables (verbatim quote, PMID, page, sentence id),
  `write_report` a Markdown report, `evaluate` the score against the bundled curator reference of
  2026-11-04 (`reference_genes_reviewed.csv`, grades only). Claude Haiku (by default), any OpenAI-compatible
  endpoint, or the caller's own platform through a relay folder reads, set by environment variables; replies are cached, and a curation with the same
  terms, rules, models and corpus is reused. The index is mounted read-only (laid out as the AiScientist shared
  dataset `retigene`); the image holds the query embedding model. Lookups in the RetiGene gene table
  (RCHENLAB/AiScientist #124): `get_gene` gives what RetiGene curates about one gene (status, inheritance,
  phenotype and functional categories, diseases, expression, key papers), `find_genes` every gene that meets
  the conditions given, with the count, or the counts per value of a field. The table is a release file
  mounted with the index or named by `RETIGENE_GENE_TABLE`.

- Community and maintenance files following the AiScientist skills registry: code of conduct,
  security policy, citation, editor and pre-commit configuration, CODEOWNERS, Dependabot, issue
  and pull request templates, `docs/governance.md`, `docs/architecture.md`, `CLAUDE.md`.
- A uv workspace with `uv.lock`. CI runs index, lint (with dependency audit), test (Python 3.12
  and 3.13), pip install and container build gates. The release workflow checks the version,
  pushes the image and publishes a GitHub release.
- A README catalog grouped by category, generated with `servers.json` by `index_servers.py`
  (`--check` in CI).

## retigene-rag 0.0.11 - Unreleased

### Added

- retigene-rag 0.0.11: a gene-mechanism relation table (RCHENLAB/AiScientist #124, #152 item 6): one row per
  gene and mechanism (HI haploinsufficiency, DN dominant negative, GOF gain of function, LOF loss of function)
  with its support (`stated`, `hedged`, `contested`, `ruled_out`), and one row per sentence behind it.
  `relations.py` scans every corpus sentence that states one of the four in words, the check model reads each
  gene's sentences twice (stance, scope, evidence type, phenotype, organism; no quote copied back), and the
  code merges the readings and sets each edge by rule. `find_mechanisms` filters the edges (mechanism, gene,
  support, eye disease, human finding) and takes RetiGene's own filters, naming the RetiGene genes without
  such an edge; `get_mechanism_evidence` pages one gene's sentences. `build_mechanism_table` builds the
  table, estimate only by default, with a cost cap; a build that hits the cap or loses the model writes no
  table and keeps its replies for the next attempt. The lookups read the index's `relations/` (or
  `RETIGENE_RELATIONS`), else the newest build in the data folder.

## scgpt-annotation 0.0.4 - Unreleased

### Added

- scgpt-annotation 0.0.4: `scgpt_annotate` draws the UMAP of the predicted labels
  (`figures/scgpt_umap_labels.png`) and of the per-cell confidence (`figures/scgpt_umap_confidence.png`), on
  the query's own `X_umap` when it has one, else on a UMAP computed with a fixed seed; `embedding` says which,
  and `data/scgpt_umap.csv` keeps the coordinates. The annotation used to return the prediction table only, so
  an AiScientist chat had no figure of it (RCHENLAB/AiScientist issue 179, production run P7). A figure that
  cannot be drawn leaves the labels as they are, with `figures_error`.
- scgpt-annotation 0.0.4: `scgpt_compare` sets the labels of an analysis' annotation against the query's own
  clusters or labels and marker genes, in a CPU job (`SCGPT_COMPARE_SLURM`): per reference column a
  contingency table, the agreement (majority agreement, adjusted Rand index, normalised mutual information,
  the groups below 50% purity, exact name agreement) and a heatmap; the reference beside the predicted labels
  on the same UMAP; the confidence by group; a dot plot and table of marker genes by predicted label (the
  markers asked for, or the top genes of each reference group). Without a cluster or label column it computes
  Leiden clusters. The skill promised this check, and AiScientist had no tool for it. Cells are joined by
  barcode. A new annotation removes the earlier comparison's files.

## atlas-expression-exploration 0.0.5 - Unreleased

### Fixed

- An atlas without a class column or a region column is summarized by the groupings it has. `ATLAS_OBS_COLS` may
  leave the class (1st) and region (3rd) positions empty (`,cell_type,,donorid`); the cell-type and donor columns
  stay required. Without a class column there is no `majorclass` or `region_class` table and no dot plot by
  class, `get_summary` at `majorclass` gives the cell-type rows with a `note`, and `plot_violin` groups by cell
  type. HECA's lens files have no class column: a client that had to name four columns filled the class with
  `dataset`, which has one value in Lens_scRNA, so the class-level dot plot showed one column.
- `plot_dotplot` leaves out a plot the atlas has no column for, or whose column has a single value, and names
  it in `skipped`. `write_report` reports by cell type when there is no class level (or one class), says which
  groupings the atlas did not allow, and no longer stops with an index error when a gene has a single group.
- `get_summary` at a level the atlas has no table for answers why, in a message the caller sees.

## retigene-rag 0.0.10 - Unreleased

### Fixed

- retigene-rag 0.0.10: `verify_genes`, `record_verdicts` and `read_passage` no longer load the whole corpus
  in every call. In AiScientist each call is its own Slurm job, and loading the 426,706 sentences and building
  the reader took most of it: in a production run of 2026-12-06 the verify step made 26 calls in 24 minutes.
  The first of them to run on an index writes a look-up into `RETIGENE_CACHE` (`lookup.py`: each sentence's
  and passage's place in the index files, and the 27,419 sentences with recessive or dominant wording; 34 MB,
  16 s on the lab's index), and later calls read only the lines they need. On the lab's index a call in a
  fresh process: `verify_genes` 24.8 s to 5.1 s, `record_verdicts` 22.4 s to 2.2 s, `read_passage` 9.5 s
  to 1.9 s on the Eye Server; in a Slurm job on HPC3, the container's start included, `verify_genes` 36 to
  41 s to 7 s, `record_verdicts` 33 s to 3.3 s, `read_passage` 14 s to 3.0 s (the first `verify_genes`,
  which builds the look-up on the lab's file system, 31 s). Their answers are unchanged: every passage, 20,000 sentences, the
  passages around 5,000 of them and the counter-evidence of 20 genes compared with the loaded corpus.
  `submit_curation` builds the look-up, so the verify step reads through it from its first call.
- retigene-rag 0.0.10: a step done again reads only the genes it has not judged. `verify_genes` lists a gene
  that already has a verdict as a line (its verdict and sentence), not its packet, unless `genes` names it.
  In the production run the agent recorded its verdicts after every page, ran out of turns after four of six
  pages, and the second attempt started from the first page again, reading and recording ten genes twice.
- retigene-rag 0.0.10: `how` asks for one `record_verdicts` after the last page. It used to say "you may also
  record each page's genes as you go", and the agent above did: 11 calls where one would do.

## retigene-rag 0.0.9 - Unreleased

### Fixed

- retigene-rag 0.0.9: `verify_genes` shows the claim sentence whole (up to 1,200 characters); only the
  sentences around it are cut at 240. On the lab's index the claims of PRPF4 ("…like mutations of PRPF31,
  are…") and PRPH2 ("…inherited in an autosomal dominant pattern, as …") were cut at the words they rest on,
  and an agent took both, A genes of the curator reference, to B from other sentences.
- retigene-rag 0.0.9: a `verify_genes` page is measured as the AiScientist bridge sends it (JSON with non-ASCII
  characters escaped). Measured unescaped, a page of 10,700 characters went over the bridge's 12,000, its last
  gene was left out and shown again on the next page: the 15 A genes took seven pages of the agent's eight
  turns on staging.

## retigene-rag 0.0.8 - Unreleased

### Added

- retigene-rag 0.0.8: the agent reads the curation's A genes in their papers itself (`verify_genes`,
  `record_verdicts`). Until now the agent restated `get_genes`: no step after the curation read a paper.
  `verify_genes` gives, a page at a time, each A gene's claim inside its passage (two sentences either side,
  the sentence the grade quotes first) with the ids of its other claim sentences, RetiGene's record of the
  gene, the corpus' counter-evidence (sentences stating the gene's inheritance as recessive or dominant,
  naming it or in papers whose title names it, counted, two of each shown) and the curation's own reading.
  `record_verdicts` keeps one verdict per gene (`confirmed`, `downgrade_B`, `downgrade_N`) beside the
  curation (`verdicts.json`), each resting on a sentence the agent quotes; a quote that is not in that
  sentence verbatim, a verdict that would raise a grade, or a verdict on a gene `verify_genes` has not shown,
  is refused with the reason.
- `get_genes`, `evaluate` and `write_report` give each gene's grade after the agent's reading:
  `final_grade`, `verified` (the verdict, or `unverified` for an A gene the agent has not read) and
  `verdict_reason`; `get_genes` says how many A genes are unread, `evaluate` adds `after_verdicts` (the score
  on the final grades), and the report keeps the A genes not read again apart and lists each downgrade with
  its reason.
- The source check (0.0.7) also sees the recessive and dominant statements in papers whose title names the
  gene, marked apart from the sentences that name it. Rules revision 19.

### Changed

- The source check's rule that undoes a claim when carriers of one allele are unaffected now holds only
  when no carrier has the disease (at most a subclinical or debated finding). Carriers without the disease
  in a family where other carriers have it are incomplete penetrance, common in haploinsufficiency, and do
  not undo the claim. Counting the corpus' statements of unaffected carriers as counter-evidence was tried
  for this release and dropped: it took OPA1, PRPF31 and PRPF4, A genes of the curator reference, to B.

## retigene-rag 0.0.7 - Unreleased

### Fixed

- retigene-rag 0.0.7: a gene whose RetiGene record is autosomal recessive only, or discarded, is no longer
  graded A. `get_genes` used to show "AR only; check phenotype" on such an A row and leave the grade; in the
  curations of 0.0.6, ABCA4 and CLN8 (recessive only) and FSCN2 (discarded) were A. The curation now grades
  them B, and `code_adjusted` names the record. The gene table release is part of the curation id.
- retigene-rag 0.0.7: a sentence meets the A conditions only when it names the gene (by any of its HGNC
  names) or stands in a paper whose title names it. CLN8's A rested on one sentence that names no gene, filed
  under CLN8 because the sentence before it names it, in a paper whose title names the disease.

### Added

- retigene-rag 0.0.7: an A is read again in its paper before it stands (`source_check`). The review model
  reads each sentence that meets A inside its passage (four sentences before and after it in its paper),
  beside the corpus' statements of the gene's inheritance (the sentences naming it with recessive and with
  dominant wording, counted, five of each shown), which the sentence scan never reads. When two readings both
  find the claim contested or not stated for the gene, the A becomes B, with the reason in `code_adjusted`;
  the verdict is in the gene table's new `source_check` column. Rules revision 18.

## retigene-rag 0.0.6 - 2026-11-29

### Fixed

- retigene-rag 0.0.6: `HSF` is not taken as a gene. It is the Human Splicing Finder in these papers, and HGNC
  lists it as an alias of IL6, which had one sentence from it (PMID 23418007).

### Changed

- retigene-rag 0.0.6: a sentence is filed under a neighbour's gene only when it names no gene itself
  (RCHENLAB/AiScientist #152, item 4). Every sentence used to take the genes of the sentence before and
  after it, so a sentence about RAX2 was also filed under RAX. In 8 runs of 0.0.2 on RetiGene, 160 to 162 of
  331 genes were never named in their own quotes. A sentence that names no gene keeps its neighbours' genes
  ("This results in haploinsufficiency.", or "Frizzled-4" for FZD4). A name that is no single gene in HGNC
  does not count as naming one. The rules digest holds a scan revision, so a kept curation is made again.
  The grading rules are unchanged (revision 17).

## cellqc 0.0.7 - 2026-12-01

### Changed

- cellqc 0.0.7: each library's diagnostic plots are handed on under `figures/`, as
  `<sample>_<n>_<plot>.png` in the order of CellQC's report: barcode rank, ambient RNA, the count and
  feature violins before and after filtering, nuclear fraction, DoubletFinder's pANN and UMAP, and the
  scDblFinder score. They used to stay in CellQC's working folders and inside `report.html`, so a chat
  showed the QC violin alone (AiScientist production run 37bb1e961d3b, 2026-11-30). `figures` lists them
  after the QC violin; a step that did not run (nuclear fraction without a BAM) has no plot.

## cellqc 0.0.6 - 2026-11-29

### Fixed

- cellqc 0.0.6: a library whose ambient method failed is described as holding the uncorrected Cell Ranger
  counts. CellQC falls back to them when SoupX fails (`qc_status.csv`: `ambient`, `fallback`), but
  `counts_layer` in the result and the checkpoint still said "ambient-corrected integer UMI counts from CellQC
  (soupx)", and `ambient.applied` still said `soupx`. Both now follow what each library got:
  `ambient.applied` is `none` when every library fell back, and `ambient.fallback` names each library that did,
  with the reason (also in the checkpoint's `uns["cellqc"]["ambient_fallback"]`).

## retigene-rag 0.0.5 - 2026-11-29

### Fixed

- retigene-rag 0.0.5: a Roman numeral is never taken as a previous symbol or an alias of a gene
  (RCHENLAB/AiScientist #152, item 4). HGNC lists 21 such names (`II`: GCNT2, `CI`: NDUFB6, `VIII`: COX8A).
  The scan used to file "patient II-2" and "COX II" under GCNT2, which had 19 sentences in the held-out sheet
  and none that names it. An approved symbol that reads as a numeral is kept (DCC, DCX). `get_gene` does not
  resolve a numeral.
- retigene-rag 0.0.5: `FH` is not taken as the gene in a paper that names CFH, factor H or FHL-1, where it is
  the protein of CFH (PMID 30905644 in the held-out sheet). In any other paper FH, fumarate hydratase, is a
  gene as before.

### Changed

- retigene-rag 0.0.5: every curation reads the four phrases of the reworded question ("one copy is lost",
  "loss of one copy", "single functional copy", "heterozygous loss") with the dosage wording, whatever
  terms the caller gives. With "haploinsufficien" alone, 7 of the 100 held-out genes were never read. On
  RetiGene the phrases add 35 sentences and 30 genes (474 to 509 sentences, 301 to 331 genes in 0.0.2).
  `requests.csv` lists each phrase with what it found. The phrases are part of the rules digest, so a kept
  curation gets a new id and is made again, from the cached replies for the genes whose sentences did not
  change. The grading rules are unchanged (revision 17).

### Added

- retigene-rag 0.0.5: `found.genes_named_nearby_only` in the answer of `submit_curation` (with
  `estimate_only` too): the genes that no sentence of their own names, only a neighbouring one.

## retigene-rag 0.0.4 - 2026-11-21

### Added

- retigene-rag 0.0.4: the gene table beside the corpus (RCHENLAB/AiScientist #124, phase 1).
  `get_gene` finds a gene by an HGNC previous symbol or alias, and with `inheritance` or `phenotypes` it
  says which of them the established record holds (`check.differs`). `search_sentences(gene=...)` and
  `search_passages(gene=...)` return the table's record of the gene (`gene_facts`).
  `search_passages(gene=...)` ranks the gene's own passages first: those of its key papers and those that
  name it. `search_sentences(aliases=true)` also counts the gene's other HGNC names. `get_genes` gives each
  curated gene its RetiGene status and inheritance, and a `table_note` on an A or B gene that is recessive
  only or discarded there. No grade changes. Calls without the new arguments return what they did.
  This release keeps the same curation IDs as 0.0.3. Curations made by 0.0.2 or 0.0.3 can be reused.
- retigene-rag 0.0.4: an OMIM disease keeps `digenic` (`recessive` or `dominant`) beside its inheritance
  modes; the word used to be dropped.

## retigene-rag 0.0.3 - 2026-11-21

### Fixed

- retigene-rag 0.0.3: a curation kept by 0.0.1 is not reused. The curation id holds the minor version
  only, so 0.0.2 returned a curation that 0.0.1 had completed as it was, including one with a batch that
  could not be read. `submit_curation` now runs such a curation again, from the cached model replies, and
  says what it replaces. Until then `curation_status` and `list_curations` give it the state `OUTDATED`,
  and `get_genes`, `get_evidence`, `evaluate` and `write_report` refuse it. Curations made by 0.0.2 are
  reused as before.

## cellqc, literature and phenotype-diagnosis 0.0.2 - 2026-11-12

### Fixed

- CellQC publishes management JSON atomically, refuses metadata links and reports
  failed or missing results correctly during concurrent status polling.
- Literature uses the image's interpreter when a job prefix is configured, and
  shares the common atomic metadata writer and regular-file checks.
- The phenotype image includes literature 0.0.2 for its fixed MCP peer command.

## Analysis servers 0.0.1 - 2026-11-12

### Added

- First independent releases of `scrna-analysis`, `cellqc`, `literature`,
  `variant-annotation`, `phenotype-diagnosis`, `scgpt-annotation` and `data-utilities`.
  Their 23 original calculations have typed MCP schemas, domain documentation,
  bounded responses with full disk evidence, job-status tools and separate containers.
- Install and container CI covers every entry point. Workspace tests use importlib
  collection so packages retain their original regression test names.
- Phenotype diagnosis calls the bundled literature peer through MCP; PaperQA uses a
  private copy of the prebuilt index so a read-only shared corpus can be searched.
- Real-data acceptance records numerical agreement and its limits in server READMEs.
  CellQC's applied matrices match; comparison-only DecontX diagnostics are not claimed
  to reproduce exactly. These releases do not remove the application's original tools.

## common 0.0.3 - 2026-11-12

### Added

- Confined task workspaces, immutable attempt history, input/configuration identity,
  shared Cell Ranger readers, explicit model transport and opt-in strict MCP validation.
- Bounded wire responses retain complete result files and mark omitted previews.

### Fixed

- Job JSON is published atomically, concurrent status polls cannot duplicate Slurm
  retries, and managed metadata cannot follow symlinks outside its workspace.
- Local processes are identified on macOS as well as Linux. Interrupted inline callers
  and cancelled allocations no longer remain RUNNING when their owner can be checked.

## atlas-expression-exploration 0.0.4 - 2026-11-12

### Fixed

- `get_summary.level` exposes and validates the three supported values in its MCP schema.
- Stream full-transcriptome library totals from dense, CSR or CSC storage, retaining only
  query genes and needed metadata. Unrelated layers/raw data are not loaded. Missing
  observation columns identify the required setting before reading the expression matrix.

## visionkb-kg 0.0.1 - Unreleased

### Added

- New server `visionkb-kg` (category `knowledge-graph`): read-only tools over the VisionKB knowledge graph API
  (visionkb-api `/v1`): `search_entities`, `get_entity`, `get_relationships`, `get_evidence`, `get_gene_set`,
  `query_atlas_expression`, `find_datasets`, `get_release`. Each result is the API envelope with `kg_release` and
  `warnings`; failures are `status: "error"` with the API's code, never a fallback. Settings `VISIONKB_API_URL`,
  `VISIONKB_API_TOKEN_FILE` (bearer token read from a file, never logged), `VISIONKB_TIMEOUT_S`. Standard-library
  HTTP; redirects are refused so the token only reaches the configured host. Container
  `containers/visionkb-kg/Dockerfile`; CI install and container gates.
- List results carry `paging` (`returned`, `offset`, `limit`, `total`, `trimmed`, `next_offset`, `trimmed_lists`,
  `summary`). The API may return fewer rows than `limit` to stay within its character cap, so the next page starts
  at `next_offset` (offset + rows returned), not offset + limit. A trimmed page is also flagged in `warnings`.
  Results stay within 24,000 characters (compact JSON); rows are dropped from the end if this client's fields would exceed it.

## common 0.0.2 - 2026-11-04

### Added

- `AISCI_EXECUTOR=inline` runs a job in the foreground, so `submit` returns when it ends. Use it
  when each tool call is a fresh process or container.

### Fixed

- A local job whose process is gone without `done.json` was reported RUNNING if its pid was reused,
  for example in a new container PID namespace. Jobs are now identified by host, pid and start
  time, and a lost job is reported FAILED with a note.
- An unknown `AISCI_EXECUTOR` value is rejected.

## atlas-expression-exploration 0.0.3 - 2026-11-04

### Fixed

- The image had no Helvetica-metric font, so PNG text and figure layout used DejaVu Sans while
  the PDF text was Helvetica. The image now installs Nimbus Sans (`fonts-urw-base35`), and the build
  fails if the figure font does not resolve to it. The Python code is unchanged from 0.0.2.

## atlas-expression-exploration 0.0.2 - 2026-11-04

### Changed

- Requires `aiscientist-mcp-common>=0.0.2`. `submit_query` refreshes a stale state before it reuses
  a query, so a lost local job is resubmitted.

## common 0.0.1 - 2026-11-04

### Added

- Server factory, path checks, a Slurm/local job runner with preemption fallback and a container
  prefix, and the `aiscientist-mcp` CLI client.

## atlas-expression-exploration 0.0.1 - 2026-11-04

### Added

- The first server, with 9 tools. They resolve gene names, run the full-atlas scanpy step, and
  return summaries, scanpy dot, violin and UMAP plots, and a report. It was tested on the HRCA
  snRNA-seq atlas (3.18M nuclei). The category is `single-cell`.
