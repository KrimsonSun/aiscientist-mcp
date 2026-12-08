# retigene-rag

Questions about inherited retinal disease genes, from two sources. The RetiGene gene table
(https://retigene.erdc.info/) answers what RetiGene curates: a gene's inheritance, phenotype and functional
categories, and every gene with a given combination of them. The RetiGene corpus, about 1,700 full-text
papers (39,563 passages, 426,706 sentences), answers what the papers say: an agent such as Claude writes its
own searches, and for "every gene with a property" a curation reads every sentence that states it and grades
each gene from its own sentences. The curation's answer is two tables, one row per gene and one row per
sentence, each with a verbatim quote, PMID and page. A third table, built once from the corpus, holds the
mechanism the papers state for each gene (haploinsufficiency, dominant negative, gain or loss of function),
each edge with its sentences.

| Tool | Arguments | Returns |
| --- | --- | --- |
| `get_gene` | `gene`, `inheritance`, `phenotypes` | the gene's records in the gene table: status, inheritance, phenotype categories each with its inheritance, functional categories, OMIM and Orphanet diseases, expression, key papers and whether the corpus holds them; `found: false` when RetiGene does not list it. `gene` may be an HGNC previous symbol or alias. With `inheritance` or `phenotypes`, `check` says which of them the established record holds |
| `find_genes` | `phenotypes`, `inheritance`, `functions`, `status`, `gene_class`, `cell_type`, `cell_group`, `tissue_expression`, `variant_spectrum`, `disease`, `group_by`, `limit` | every gene that meets all the conditions, with the count; with `group_by`, the count per value of one field |
| `search_sentences` | `terms`, `gene`, `limit`, `offset`, `aliases` | every sentence that holds a term, as `PMID p c: sentence` lines, paged; case, spaces, hyphens and PDF ligatures ignored. With `gene`, only sentences that name it (`aliases`: also by its other HGNC names), and `gene_facts` |
| `search_passages` | `query`, `terms`, `top_k`, `gene` | the passages nearest the query by chunk co-embedding (PubMedBERT); with `terms`, only passages that hold one are ranked. With `gene`, the gene's own passages first, each with its `scope`, and `gene_facts` |
| `read_passage` | `pmid`, `chunk` | the whole passage with its citation, title and DOI |
| `submit_curation` | `question`, `terms`, `estimate_only`, `max_cost_usd`, `rerun` | `curation_id`, `state`; when COMPLETED the A and B genes and the run's time, calls, tokens and cost. `estimate_only`: genes, calls, tokens and cost, no model call |
| `curation_status` | `curation_id` | `state`, model calls so far; when COMPLETED as above |
| `get_genes` | `curation_id`, `grades`, `top`, `full` | the gene table: the grade after the agent's reading (`final_grade`, `verified`, `verdict_reason`) and the curation's, phenotype, quote with PMID, page and sentence id, what the rules changed, the reading of an A's claim in its paper (`source_check`), and what RetiGene has on the gene (`retigene`, `table_note`); `verification` names the A genes the agent confirmed, did not read and took down |
| `verify_genes` | `curation_id`, `grades`, `genes`, `offset` | for the agent to read the A genes itself, a page at a time: each gene's claim inside its passage, the ids of its other claim sentences, RetiGene's record, the corpus' counter-evidence and the curation's own reading; `how` (first page) says what to decide. A gene that already has a verdict is a line (`recorded`), read again only when named in `genes` |
| `record_verdicts` | `curation_id`, `verdicts` | once, after the last page: keeps the agent's verdict on each gene (`confirmed`, `downgrade_B`, `downgrade_N`, with the sentence it rests on quoted verbatim and a reason); `accepted`, `refused` with why, and the final counts |
| `get_evidence` | `curation_id`, `gene`, `pmid`, `grades`, `offset`, `limit` | the sentence table: every sentence read for a gene, with the checks behind its grade |
| `evaluate` | `curation_id`, `reference` | A recall (all, ocular, syndromic), B listed apart, N listed, pass flags, against the curator reference; `after_verdicts`, the same on the final grades |
| `write_report` | `curation_id` | `report.md`: the A genes (those the agent confirmed, and apart those it did not read), the B genes apart, the agent's downgrades with their reasons, the run |
| `list_curations` | none | `curations` |
| `find_mechanisms` | `mechanisms`, `genes`, `support`, `eye`, `human`, `phenotypes`, `inheritance`, `status`, `group_by`, `limit` | the edges of the gene-mechanism table that meet every filter (`support` `stated` by default), each with its support, paper and sentence counts, best sentence (PMID, page, quote) and RetiGene's status; with RetiGene's filters, `retigene_group` names the RetiGene genes without such an edge; with `group_by`, counts |
| `get_mechanism_evidence` | `gene`, `mechanism`, `offset`, `limit` | one gene's edges and the sentences behind them, paged: each sentence's reading (stance, scope, evidence type, phenotype, organism), what it counts as (`stated`, `hedged`, `against`, `none`), PMID, page and title |
| `build_mechanism_table` | `estimate_only`, `max_cost_usd`, `genes` | builds the gene-mechanism table, only when the user asks; `estimate_only` (the default): genes, sentences, calls, tokens and cost, no model call. `build_id`, and the edges per mechanism and support |

**The gene table** (`get_gene`, `find_genes`) is a RetiGene release file, `Full_gene_table_v<version>.tsv`,
read as released (RCHENLAB/AiScientist #124). The server takes the file named by `RETIGENE_GENE_TABLE`, else the
highest release in the index folder or its `gene_table/` folder, and every answer names the release. The file
is not part of this package: get it from RetiGene. Inheritance is given as AR, AD, XL and MT; a value the
table does not hold is refused with the values it does hold. A symbol can have two records (established for
one phenotype, a candidate for another), and a few records are loci. A gene's key papers are where a search
starts, not a filter: in the corpus, the statements about a gene are often in papers about other genes.

**The table beside the corpus** (RCHENLAB/AiScientist #124, phase 1). The two sources meet at the gene.

- *Names.* `get_gene` finds a gene by RetiGene's own name, then by HGNC: an approved symbol, a previous
  symbol or an alias (`NPHP6` is CEP290; `matched_by` is then `hgnc`, and each record gives its
  `hgnc_symbol`). An alias of several HGNC genes is the one RetiGene lists (`RP11`: PRPF31), and an alias of
  several RetiGene genes is refused with them (`CRD`: CRX, RPGR). The HGNC table is the index's
  `hgnc_complete_set.txt`; without one a gene is known by RetiGene's name only.
- *Facts with the text.* A search with `gene` returns `gene_facts` beside its sentences or passages: the
  release, and each record's status, inheritance, phenotype categories with their inheritance, and functional
  categories. `found: false` says RetiGene does not list the gene.
- *The gene's passages first.* `search_passages(gene=...)` ranks the gene's own passages before the rest of
  the corpus, each part by cosine: the passages of its key papers (`scope` `key paper`) and the passages with
  a sentence that names it by symbol or by another HGNC name (`names the gene`). The rest of the corpus fills
  what is left of `top_k` (`rest of the corpus`). `search_sentences(gene=..., aliases=true)` counts those
  other names too; they are previous symbols and aliases of four characters or more that belong to this gene
  alone and are not an abbreviation of the field.
- *What the table does not hold.* `get_gene(gene, inheritance=[...], phenotypes=[...])` checks statements
  against the established record: `check.differs` names each stated mode or phenotype category that the
  table does not have for the gene. In a curation, `get_genes` gives every row the gene's status and
  inheritance in RetiGene (`retigene`), and an A or B row a `table_note` when that record does not fit a
  haploinsufficiency claim: the gene is recessive only, or RetiGene discarded it. The note is read from the
  table when the row is read and is not stored with the curation. The curation itself bounds its A grades
  with the same record (step 5 below).

On RetiGene v1.12 with the HGNC table of 2026-10-14: 759 of the 762 gene names are approved symbols, 2 are
previous symbols (CLUAP1, TRAF3IP1) and 1 is unknown to HGNC (OR2W7). 2,104 other HGNC names resolve to a
RetiGene gene, and 16 are aliases of two of them. None of the 15 A genes of the curator reference is
recessive only or discarded in the table. ABCA4, CLN8 (recessive only) and FSCN2 (discarded) were A genes
outside the reference in every curation of 0.0.6 and get a note; since 0.0.7 the curation grades ABCA4 and
FSCN2 B by their record, and CLN8 N (see the test below). RCBTB1, which the curator graded B, gets a note too.

**The curation** (`submit_curation`) is the corpus-wide scan of RCHENLAB/AiScientist #95, with the
sentence grading of #99 (Ziyao Ma, rules revision 17):

1. Every sentence that states a dosage mechanism in words (haploinsufficiency, gene dosage, one functional
   copy, loss of one allele, ...), holds one of the four phrases of the reworded question ("one copy is
   lost", "loss of one copy", "single functional copy", "heterozygous loss") or holds one of the agent's
   terms, every hit taken, grouped by the gene named in the sentence, or next to it when the sentence
   names none (HGNC symbols and aliases). On RetiGene, 0.0.2 read 474 sentences from 301 genes without the phrases and 509 from 331 with
   them.
2. The check model reads each gene's sentences twice against closed questions (is it a dosage claim, is the
   claim hedged, is it about this gene's own dosage, which mechanism, which phenotype, is it the paper's own
   finding or a reference entry), and the readings are merged field by field.
3. The review model grades the genes with a claim by the curator's definitions: **A**, the authors state
   without a hedge that heterozygous loss of function causes a retinal or ocular disease, or a syndrome with
   one, through haploinsufficiency; **B**, hedged, contradicted by another corpus paper, or one of several
   mechanisms; **N**, not supported.
4. The code bounds the grade: every quote is checked verbatim against the corpus, an A needs a sentence that
   meets the A conditions, and a contradiction, a hedged primary conclusion, a milder-phenotype statement or
   a non-ocular phenotype lowers it. A sentence meets the A conditions only when it names the gene (by any
   of its HGNC names) or stands in a paper whose title names it: a sentence filed under the gene because
   its neighbour names it says nothing explicit about the gene, and the review sees it marked
   `GENE_NOT_NAMED`.
5. An A then stands only after two more checks. The gene's RetiGene record must fit a dominant mechanism: a
   gene the gene table lists as autosomal recessive only, or discarded, is graded B, and `code_adjusted`
   names the record. Then the review model reads the claim again in its paper (`source_check`): each
   sentence that meets A inside its passage (four sentences before and after it in its paper), beside the
   corpus' statements of the gene's inheritance (the sentences with recessive and with dominant wording
   that name it, and those in papers whose title names it, marked apart; counted, five of each shown). The
   scan of step 1 never reads those statements: in RetiGene 541 sentences name ABCA4 with recessive wording
   and 3 with "haploinsufficiency". The claim is read twice. When both readings find it contested (its
   passage says the disease needs both alleles, carriers have at most a subclinical or debated finding or HI
   is debated, or a corpus sentence states the same disease as recessive) or
   not stated for the gene (a cited title or reference entry, another gene's or a region's dosage, a list
   of the variant kinds reported), the A becomes B and `code_adjusted` gives the reason; one confirming
   reading keeps the A. `source_check` in the gene table holds the verdict and its reason. Without a gene
   table only the source check bounds the A. Carriers without the disease in a family where other carriers
   have it do not undo a claim: that is incomplete penetrance, common in haploinsufficiency (PRPF31, OPA1).

**The agent reads the A genes itself** (`verify_genes`, `record_verdicts`). The curation is one fixed
pipeline; after it the agent goes back to the papers. `verify_genes` gives each A gene, a page at a time:
the sentence the grade quotes, whole, inside its passage (two sentences either side in its paper, each cut at
240 characters), the ids of the
gene's other claim sentences, which `read_passage` opens, RetiGene's record of the gene (status, inheritance
per phenotype, named diseases, and the conflict when it lists the gene as recessive only or discarded), the
corpus' counter-evidence (sentences stating the gene's inheritance as recessive or dominant, naming it or in
papers whose title names it, counted, two of each shown) and the curation's own reading. A page stays under
11,000 characters, so the 15 A genes of the test take six pages. The agent may search further, then calls
`record_verdicts` once, after the last page, with a verdict per gene: `confirmed` (one plain claim of the authors that loss of one copy
of this gene causes an eye disease, or a syndrome with one, and nothing shown undoes it), `downgrade_B`
(every claim hedged, or one undone by its passage, by a recessive statement of the same disease or by a
RetiGene record that is recessive only or discarded) or `downgrade_N` (no claim is the authors' statement
about this gene). Each verdict rests on a sentence the agent quotes; the server checks the quote verbatim
against that sentence, refuses a verdict that would raise a grade, and takes a verdict only on a gene
`verify_genes` has shown (in a test run an agent read three of six pages and confirmed the other seven genes
from the quotes of `get_genes`). The verdicts are kept beside the
curation (`verdicts.json`), and `get_genes`, `evaluate` and `write_report` give each gene's grade after them
(`final_grade`); an A gene with no verdict is `unverified`, and the server's instructions tell the agent to
call it an A not checked in its paper. A gene that already has a verdict is listed on later pages as a line
(its verdict and sentence), not read again, unless `genes` names it: a step done again from the first page
reads only the genes it has not judged.

**Reading the corpus in each call.** `verify_genes`, `record_verdicts` and `read_passage` need a few
sentences each, and in AiScientist every call is a new process. So the first of them to run on an index
writes a look-up into `RETIGENE_CACHE` (`lookup/<key>/`, 34 MB for the lab's index, 16 s): each sentence's
place in `sentences.jsonl`, each passage's in `chunks.jsonl`, and the 27,419 sentences with recessive or
dominant wording whole. Later calls read only the lines they need; on the lab's index they return what the
loaded corpus gives (every passage, 20,000 sentences and the counter-evidence of 20 genes compared). A
`submit_curation` builds it, so the verify step reads through it from its first call. Without a writable
cache folder the tools load the corpus as before.

**Which names are genes.** A name in a sentence is a gene when HGNC lists it as an approved symbol, a
previous symbol or an alias of one gene, and it is not an abbreviation of this field (ERG, RPE, OCT, ...;
HSF, the Human Splicing Finder, which is also an alias of IL6).
Two more rules keep a sentence from a gene it is not about (RCHENLAB/AiScientist #152, item 4):

- *A Roman numeral is never a previous symbol or an alias.* HGNC lists 21 such names: `II` is GCNT2, `CI`
  NDUFB6, `VIII` COX8A, `DI` SLC4A1, `MI` MITF. In the papers they are a patient (II-2), a type (type II) or
  a confidence interval. An approved symbol that reads as a numeral stays a gene (DCC, DCX, MCC, MLX, MMD).
  `get_gene` does not resolve a numeral either.
- *FH is not taken as a gene in a paper on complement factor H.* FH is fumarate hydratase. In a paper that
  names CFH, factor H or FHL-1, "FH" is the protein of CFH, and its sentences stay under the genes they
  name otherwise. In any other paper FH is a gene.

**A neighbour's gene, only for a sentence that names none.** A sentence that names no gene is filed under
the genes that the sentence before or after it names, which is how "This results in haploinsufficiency."
reaches the gene of its paragraph, and how a sentence on "Frizzled-4", the protein, reaches FZD4. A sentence
that names a gene is filed under the genes it names and no other: a sentence about RAX2 is not filed under
the RAX of the sentence before it. A name that is no single gene in HGNC (unknown, or an alias of several)
does not count as naming one. Until 0.0.5 every sentence took its neighbours' genes: in 8 runs of 0.0.2, 160
to 162 of 331 genes were never named in their own quotes, 42% of the calls in the runs of #99.
`found.genes_named_nearby_only` in the answer of
`submit_curation` counts the genes that only a neighbour names; `estimate_only` gives it with no model call.
The rule of 0.0.6 was not run on the RetiGene index.

A curation is kept under an id made of its terms, the rules, the models, the index fingerprint and the gene
table release, and asking again reuses it. Every model reply is cached (`RETIGENE_CACHE`), so a rerun, a reworded question with
the same sentences, or a corpus update reads only what changed.

The id also holds the server's minor version (`0.0`), so a patch release reuses the curations of the
releases before it when the rules are the same. The phrases every curation reads are part of the rules:
0.0.5 added them, and 0.0.6 changed which sentences are filed under a gene, so each makes a curation of the
releases before it again under a new id. Only the genes whose sentences changed are read again; the others
come from the cached replies.
Within one minor version, a curation made before a change to the readings is rerun. Version 0.0.2 changed
how a gene's two readings are merged, so 0.0.1 curations need to be rerun because
the kept tables do not show every case that the change affects. `submit_curation` runs such a curation
again from the cached replies and names what it replaces in `replaces`. Until it is run again, `curation_status` and `list_curations` give it the state `OUTDATED`, and
the tools that read a curation refuse it.

**The gene-mechanism table** (`find_mechanisms`, `get_mechanism_evidence`; RCHENLAB/AiScientist #124 and
#152, item 6) is a relation table, not a graph store: one row per gene and mechanism (an edge), one row per
sentence behind it.

1. *The scan.* Every corpus sentence that states one of four mechanisms in words: **HI** (the curation's own
   dosage wording and phrases, step 1 above), **DN** (dominant negative, antimorphic), **GOF** (gain of
   function, toxic gain, neomorphic, hypermorphic, constitutively active) and **LOF** (loss of function, null
   allele, amorphic, hypomorphic, LoF), grouped by gene as the curation groups them.
2. *Two readings.* The check model reads each gene's sentences twice and lists, per sentence, every mechanism
   the sentence states for that gene: its stance (asserted, hedged, negated), scope (the gene, or one variant),
   evidence type (the paper's own finding, or background), phenotype and whether it is an eye disease, and
   organism. It copies no quote back; the sentence is taken from the index. Two readings are merged
   cautiously: asserted and hedged give hedged, a negation against either gives a dispute, a claim one
   reading alone made counts once.
3. *Edges by rule, in code.* A sentence counts as `stated` when both readings assert the mechanism, as the
   paper's own finding, in a sentence that names the gene; `hedged` when it is hedged, read once or only
   names the gene next door; `against` when both readings negate it; `none` when it is background, a cited
   title or a reference entry. An edge is `stated` with one stated sentence, `hedged` with only hedged ones,
   `contested` when a sentence counts against it beside one for it, and `ruled_out` when it has only
   sentences against it. `eye` and `human` say whether a sentence for the edge names an eye disease or a
   human finding.

Its HI edges are not the curation's A list: an edge covers any disease and any stance, and the curation
grades haploinsufficient eye-disease genes by the curator's rules. `find_mechanisms` takes RetiGene's own
filters too, so "the AD retinitis pigmentosa genes with a dominant-negative statement" is one call.

`build_mechanism_table` builds it (about 2,400 calls, $1-1.6 and 10-20 minutes with Claude Haiku on the lab's
index: 4,312 sentences from 1,087 papers, 1,196 genes), or `python -m aiscientist_mcp.retigene_rag.relations
build --out <folder>`. It refuses when the estimate's upper end exceeds `max_cost_usd` and stops when the calls
made pass it, writing no table; the replies are cached, so building again goes on from there. A build is kept
under an id of its rules, model, corpus and genes in `$AISCI_DATA_DIR/retigene-rag/relations/<build_id>/`. The
lookups read the index's `relations/` folder (or `RETIGENE_RELATIONS`); without one, the newest build in the
data folder. To share a build, copy its three files into the index's `relations/`.

**The model comes from the caller**: `RETIGENE_PROVIDER`, `RETIGENE_CHECK_MODEL` / `RETIGENE_REVIEW_MODEL` and the
key or endpoint settings below. The curation records which model read it. It is validated on Claude Haiku
5.5 (the defaults, both readers; the 15-gene test below); for another model, run the test again.

With `RETIGENE_PROVIDER=relay` the server holds no key and no model address: each prompt is written to
`RETIGENE_RELAY_DIR/req/<id>.json` (`{"id", "messages", "max_tokens"}`) and the caller's platform answers in
`resp/<id>.json` with `{"text", "usage", "cost_usd"}` or `{"error", "kind"}` (the protocol of AiScientist's
`gateway/llm_relay.py`). `kind` `stop` ends the curation, keeping the replies read so far; `transport` is
tried again; `model` fails that one prompt, so its gene is read again and otherwise listed `unresolved`. The
cost is the platform's own figure.

| Variable | Meaning | Default |
| --- | --- | --- |
| `RETIGENE_INDEX` | the index, read-only, laid out as the AiScientist shared dataset `retigene` (`mechanism_cache/sentences.jsonl`, `chunks.jsonl`, `chunk_vecs.npy`, `manifest.csv`, `hgnc_complete_set.txt`) | required |
| `RETIGENE_GENE_TABLE` | a RetiGene gene table release (`Full_gene_table_v<version>.tsv`) for `get_gene` and `find_genes` | the highest release in the index folder or its `gene_table/` |
| `RETIGENE_PROVIDER` | `anthropic` (Claude), `openai` (any OpenAI-compatible endpoint) or `relay` (the caller's platform answers each prompt, see below) | `anthropic` |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` | the Claude key (and a proxy) | for `anthropic` |
| `RETIGENE_BASE_URL`, `RETIGENE_API_KEY` | the endpoint (`http://host:port/v1`) and its key; `RETIGENE_OPENAI_BODY` is JSON merged into each request (the temperature is the endpoint's default, as for Claude) | for `openai` |
| `RETIGENE_RELAY_DIR`, `RETIGENE_RELAY_TIMEOUT` | for `relay`: the folder the platform answers in (`req/`, `resp/`), and how long to wait for one reply | `900` s |
| `RETIGENE_CHECK_MODEL`, `RETIGENE_REVIEW_MODEL` | the two readers | `claude-haiku-5-5`, `claude-haiku-5-5` |
| `RETIGENE_EFFORT`, `RETIGENE_CHECK_PASSES`, `RETIGENE_WORKERS` | Claude reasoning effort; readings per gene; genes graded at a time | `low`, `2`, `16` |
| `RETIGENE_PRICE_IN`, `RETIGENE_PRICE_OUT` | USD per million tokens for a model outside the Claude price table | `0` |
| `RETIGENE_RELATIONS` | a built gene-mechanism table for `find_mechanisms` and `get_mechanism_evidence` (`gene_mechanism.tsv`, `gene_mechanism_evidence.tsv`, `gene_mechanism.json`) | the index's `relations/`, else the newest build in `$AISCI_DATA_DIR/retigene-rag/relations/` |
| `RETIGENE_CACHE` | model replies, kept across curations, and the corpus look-up | `$AISCI_DATA_DIR/retigene-rag/cache` |
| `AISCI_DATA_DIR` | curations: `<root>/retigene-rag/<curation_id>/` (`genes.csv`, `sentences.csv`, `curation.json`, `report.md`) | `./aiscientist-mcp-data` |
| `AISCI_EXECUTOR`, `AISCI_SLURM` | how `submit_curation` runs: `slurm`, `local` or `inline` (see `aiscientist_mcp.common.jobs`) | `slurm` |

Install the `embed` extra (`sentence-transformers`, with torch) for `search_passages`. The image holds the
query model at the revision that made the chunk vectors.

## The 15-gene test

`eval/agent_eval.py` starts the server over stdio, as an MCP client does, gives Claude only the server's
tools and instructions, and scores the curation Claude made with `evaluate`. `eval/curation_eval.py` runs
one curation with no agent, for the model paths. The reference is the curator review of 2026-11-04
confirmed by Dr. Chen, bundled as `reference/reference_genes_reviewed.csv` (24 genes: 15 A, of them 10
ocular and 5 syndromic, 7 B, 2 N; grades without the quotes and review notes).

```bash
python eval/agent_eval.py --out run.json --model claude-haiku-5-5
python eval/agent_eval.py --out rw.json --question "Which genes cause eye disease when one copy is lost, according to the RetiGene papers?"
python eval/curation_eval.py --out cur.json
```

Tested on the lab's copy of the index (1,736 papers, 426,706 sentences) with anthropic 1.13.0, mcp 2.3.0 and
Python 3.13.3, ten runs each with an empty reply cache. The check model was Claude Haiku 5.5 at low effort,
reading each gene twice. Time and cost are for the whole question: agent turns, server start, the corpus
load and the curation. Input tokens include the cached system prompts (about three quarters).

| Question | Agent | Review model | Runs | Sentences, genes | Time | Model calls | Tokens in / out | Cost | A genes (ocular, syndromic) | B listed apart | N listed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| "What are haploinsufficient genes in RetiGene papers?" | Claude Haiku, 4 turns | Haiku | 3 | 474, 301 | 194-204 s | 714-717 | 2.24 M / 0.46 M | $0.31 | 15/15 (10/10, 5/5) | 7/7 | none |
| the same | Claude Sonnet, 4 turns | Haiku | 3 | 474, 301 | 190-197 s | 719-720 | 2.25 M / 0.46-0.47 M | $0.36-0.37 | 15/15 (10/10, 5/5) | 7/7 | none |
| "Which genes cause eye disease when one copy is lost, according to the RetiGene papers?" | Claude Haiku | Haiku | 1 | 517, 328 | 206 s | 770 | 2.38 M / 0.48 M | $0.32 | 15/15 (10/10, 5/5) | 7/7 | none |
| the same | Claude Sonnet | Haiku | 1 | 517, 328 | 195 s | 769 | 2.38 M / 0.49 M | $0.39 | 15/15 (10/10, 5/5) | 7/7 | none |
| the first question, no agent | none | Haiku | 1 | 474, 301 | 156 s | 712 | 2.24 M / 0.47 M | $0.31 | 15/15 (10/10, 5/5) | 7/7 | none |
| the same | none | Claude Sonnet 5.5 | 1 | 474, 301 | 157 s | 711 | 2.24 M / 0.45 M | $0.78 | 15/15 (10/10, 5/5) | 7/7 | none |
| v3 (the RetiGene scan of 2026-10-20), for comparison | | | | 1,537 passages | 10 min | 1,537 | | $1.08 | 18 of the 24-gene reference | | |

- **What the agents did.** Every agent searched "haploinsufficien" with variants of its own ("one functional
  copy", "reduced dosage", "dosage sensitiv", "one copy") and called `submit_curation` once with them. The
  rules' own dosage wording already covers most of these: the first question reads the same 474 sentences
  with or without them, and "one copy" adds 43 for the reworded one.
- **B genes.** All 7 were kept apart in every run, graded B, except RP1 graded N once.
- **A genes outside the reference.** ABCA4 and FSCN2 in every run; CLN8 and FH (the CFH protein, factor H,
  read as a gene) in some. They are not in the curator's 24 and have not been checked by a curator. Since
  0.0.5 the scan no longer takes FH as a gene in those papers, and since 0.0.7 none of the others is A (below).
- **Since 0.0.5** every curation reads the four phrases, so the first question reads what the reworded one
  did. Of the four, only "heterozygous loss" adds sentences on RetiGene (35; "one copy is lost" matches
  none, and the dosage wording already holds the other two). In 8 runs of 0.0.2 with the phrases as terms,
  a curation took 155-165 s, 780-788 calls and $0.32-0.33. The two name rules of 0.0.5 were not run on the
  RetiGene index: this table is from before them.
- **Reuse.** The same curation asked again answers at once from the kept result. With `rerun=true` and the
  reply cache it takes 17 s and no model call, with an identical gene table.
- **Estimate.** `estimate_only` gave $0.25-0.40, 678-753 calls and 2.1-3.8 min for the first question.
- **The image.** Built from `containers/retigene-rag/Dockerfile` (2.68 GB) and run one container per call
  with the index mounted read-only, as AiScientist runs a pinned server: `search_sentences` 10 s and
  `search_passages` 15 s per call (most of it the corpus and model load), and its query vectors equal the
  stored chunk vectors (cosine 1.000000 on 8 passages).

**0.0.7, the A bounds** (`eval/curation_eval.py`, no agent, Haiku for both readers at low effort, the lab's
index and RetiGene v1.15; 2026-12-02). Three runs with an empty reply cache, then the same three again from
their reply caches with the source check as released (two readings, the same-disease rule), so the check and
review readings are those of the first three and only the source check is read again; one more run without
the gene table, from run 1's replies; and one run of the question as an AiScientist user asked it, "What is
the complete of haploinsufficient genes in RetiGene papers", with no terms and an empty cache.

| Runs | Sentences, genes | Time | Model calls | Cost | A genes | B listed apart | A outside the reference |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3, released source check | 505, 257 | 125-127 s | 647-651, of them 30-32 source check | $0.26-0.27 | 15/15, 14/15, 15/15 | 7/7 | none |
| 1, no gene table | the same | | 36 source check | $0.03 | 15/15 | 7/7 | FSCN2 |
| 1, the user's question, no terms | 505, 257 | 134 s | 664 | $0.28 | 15/15 | 7/7 | none |

- ABCA4 and FSCN2 are B by their RetiGene record in every run with the table, CLN8 is N (its one sentence
  names no gene: the review grades it N), and YAP1 is B by the source check: its two claim sentences are the
  title of a cited paper in two reference lists. Without the table the source check alone takes ABCA4 to B
  (both readings: its passage calls carrier disease an open question, and the corpus states its disease as
  recessive); FSCN2 stays A, since its paper states haploinsufficiency for its variant and only the table
  knows that RetiGene discarded the gene.
- The run at 14/15 lost JAG1 in the check pass, before any of the new bounds: both readings called Alagille
  syndrome a syndrome with minor eye findings, so no sentence met A. The check prompt and its input are those
  of 0.0.6.
- Why two readings: a first source check prompt, read once, took CFH to B in one run (a recessive drusen
  phenotype with another name, read as the same disease). With two readings and the same-disease rule, CFH,
  PAX2 and SHH each had one reading against them in some run, and the other kept them A.


**0.0.8, the agent's own reading** (the lab's index, RetiGene v1.15, Claude Haiku 5.5 for the curation's readers
and as the agent, `eval/agent_eval.py` with the user's question "What is the complete of haploinsufficient genes
in RetiGene papers"; 2026-12-04). Each curation reuses run 1's reply cache of 0.0.7, so only the source check
is read again; each agent works on a copy of one curation and reuses it when it asks the same terms.

| Run | A genes, curation | A genes after the agent's verdicts | A outside the reference | Pages read | Agent turns | Cost |
| --- | --- | --- | --- | --- | --- | --- |
| curation, gene table | 15/15 | | none | | | $0.02 |
| curation, no gene table | 15/15 | | FSCN2 | | | $0.03 |
| 3 agents, gene table | 15/15 | 15/15 in all three | none | 6 of 6 | 10-13 | $0.017-0.020 |
| 1 agent, no gene table | 15/15 | 14/15 (PRPH2 to B) | FSCN2 | 6 of 6 | 10 | $0.018 |

- The 7 B genes stay apart in every run and no agent raised one; ABCA4 and FSCN2 are B by their RetiGene
  record with the table, CLN8 N, YAP1 B.
- PRPH2: the agent without the table read a hedged neighbour of the quoted claim ("is believed to be the
  underlying mechanism") and a paper that names a dominant-negative mechanism beside haploinsufficiency, and
  took it to B; the curator grades it A. In three earlier runs with the same rules it stayed A.
- FSCN2 without the gene table: its paper states haploinsufficiency for its variant, and only RetiGene's
  record says the gene was discarded, so the agent confirms it too.
- Counting the corpus' statements of unaffected carriers as counter-evidence was tried and dropped: the
  curation took OPA1, PRPF31 and PRPF4 to B (12/15), and agents took SHH and OTX2 to B, all on carriers without
  the disease in dominant families.
- Before `record_verdicts` required the reading, one agent read three of six pages and confirmed the seven
  genes it had not read from `get_genes`' quotes.

The offline tests use a stand-in model and embedder (`offline-test`): 51 tests, about 10 s.
