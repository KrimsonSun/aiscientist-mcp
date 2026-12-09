"""MCP server retigene-rag (stdio): lookups in the RetiGene gene table, and search tools and a corpus-wide
curation over the RetiGene papers.

For what RetiGene itself curates (a gene's inheritance, phenotype or functional categories, the genes with a
given combination of them, how many): get_gene, find_genes.
For the mechanism the papers state for genes (HI, DN, GOF, LOF), from the built gene-mechanism table:
find_mechanisms, get_mechanism_evidence; build_mechanism_table builds it, only when the user asks.
Flow for "every gene with a property": search_sentences -> submit_curation (curation_status until
COMPLETED) -> verify_genes (every page) -> record_verdicts -> get_genes, get_evidence -> write_report;
evaluate scores it against the curator reference.
For a question about one topic: search_passages, read_passage, search_sentences.
"""

import contextlib
import functools
import json
import sys
from typing import Any

from aiscientist_mcp.common import jobs
from aiscientist_mcp.common.paths import child_dir
from aiscientist_mcp.common.server import make_server, quiet, run_stdio, tool

from . import SERVER_NAME
from .settings import Settings

server = make_server(
    SERVER_NAME,
    "Two sources on inherited retinal disease genes. (1) The RetiGene gene table, a curated database: for each "
    "gene its status, inheritance, phenotype categories, functional categories, named diseases, expression and "
    "key papers. (2) The RetiGene corpus: about 1,700 full-text papers, the key papers of those genes (39,563 "
    "passages, 426,706 sentences). Use only what the tools return, and cite the PMID and page they give.\n"
    "- For what RetiGene curates, use the table, never the papers: get_gene for one gene's facts, find_genes "
    "for every gene that meets conditions (phenotype, inheritance, function, expression, ...), with the count, "
    "or the counts per value with group_by. The table answers these exactly and completely; a gene it does "
    "not list is not in RetiGene. Say which release the answer is from. get_gene also takes a previous symbol "
    "or an alias (NPHP6 for CEP290). Before you state a gene's inheritance or phenotype category from the "
    "papers, pass it to get_gene (inheritance, phenotypes): check.differs lists what the table does not hold, "
    "and the answer must then give both.\n"
    "- For what the papers say (mechanisms, evidence, findings), use the corpus tools below. To ask it about a "
    "set of genes the table defines, call find_genes first, then search for those genes. A gene's key papers "
    "(get_gene) are where to start, not where to stop: statements about a gene are often in papers about "
    "other genes, so also search the whole corpus with search_sentences(gene=...). A search with gene=... "
    "returns gene_facts, the table's record of that gene, beside the text; search_passages(gene=...) ranks the "
    "gene's key papers and the passages that name it first.\n"
    "- For the mechanism the papers state for genes (HI haploinsufficiency, DN dominant negative, GOF gain of "
    "function, LOF loss of function): find_mechanisms, a table read once from every corpus sentence that names "
    "one, each edge with its support (stated, hedged, contested, ruled_out) and its best sentence; it takes "
    "RetiGene's filters too (the AD RP genes with a dominant-negative statement: one call). "
    "get_mechanism_evidence gives one gene's sentences. Its HI edges cover any disease and any stance; for "
    "the graded list of haploinsufficient eye-disease genes use the curation below. build_mechanism_table "
    "(re)builds the table with a model: only when the user asks for it.\n"
    "- For a question that asks for every gene with a property (for example haploinsufficient genes): "
    "search_sentences with the property's own words and their variants (e.g. 'haploinsufficien', 'one "
    "functional copy') to see what the corpus says, then submit_curation once with those terms. It reads "
    "EVERY sentence that holds them or states the property in words, grades each gene from its own sentences "
    "(A stated, B hedged or contested, N not supported) and returns when done (else poll curation_status). "
    "Then read the A genes in their papers yourself: verify_genes gives each one's claims inside their "
    "passages, its RetiGene record and the corpus' counter-evidence (its recessive and dominant "
    "statements), a page at a time; read every page, then call record_verdicts once with your verdict on "
    "every gene (confirmed, downgrade_B or downgrade_N), each with the sentence it rests on quoted verbatim. "
    "Answer from get_genes after that, by final_grade: the A genes, then the B genes apart, each with its "
    "quote, PMID and page. A gene marked unverified was not read: call it an A not checked in its paper. "
    "code_adjusted says why a gene the review graded A is B (its RetiGene record is recessive only or "
    "discarded, or its claim is contested or not stated in its paper): pass it on. "
    "get_evidence gives a gene's sentences; write_report writes both tables as Markdown. "
    "submit_curation(estimate_only=true) gives the calls, tokens and cost before anything runs.\n"
    "- For a question about one gene, disease or method: search_passages (by meaning; with terms, only "
    "passages that hold them are ranked), then read_passage for context; search_sentences for exact names.\n"
    "The answers to a list question are often side remarks in papers about other genes, which only exact "
    "words find: the sentences that say 'haploinsufficien' name all 15 genes of the curator reference, while "
    "search_passages finds 1-4 of them in its top 1,000. The curation's rules are those for "
    "haploinsufficiency; for another property, read the sentences with search_sentences and read_passage.",
)

COMPACT_GENE = ("gene", "final_grade", "grade", "verified", "verdict_reason", "phenotype_kind", "phenotype",
                "confidence", "pmid", "page", "quote", "sentence_id", "n_papers", "n_sentences", "code_adjusted",
                "source_check")  # fmt: skip
COMPACT_SENTENCE = ("gene", "sentence_id", "pmid", "page", "dosage_claim", "hedge", "mechanism_stated",
                    "phenotype_kind", "evidence_type", "meets_a", "contests", "quote", "title")  # fmt: skip


@contextlib.contextmanager
def _call():
    """A tool body: prints go to stderr, and a refusal (a bad argument, the cost limit, an unfinished
    curation) reaches the agent with its message instead of a generic error."""
    from mcp.server.mcpserver.exceptions import ToolError

    try:
        with quiet():
            yield
    except (ValueError, RuntimeError) as exc:
        raise ToolError(str(exc)) from exc


@functools.lru_cache(maxsize=1)
def _corpus(sentences: str, chunks: str, fingerprint: str):
    from .search import Corpus

    return Corpus.load(sentences, chunks)


@functools.lru_cache(maxsize=1)
def _loaded(root: str, fingerprint: str):
    from .curate import Loaded

    return Loaded(Settings.from_env().index)


@functools.lru_cache(maxsize=1)
def _embedder(model: str, dim: int):
    from .search import embedder

    return embedder(model, dim)


@functools.lru_cache(maxsize=1)
def _manifest(path: str, fingerprint: str):
    from .corpus import read_manifest

    return read_manifest(path)


def _index(cfg):
    return cfg.index.check()


def _search_corpus(cfg):
    index = _index(cfg)
    return index, _corpus(str(index.sentences), str(index.chunks), index.fingerprint())


_LOOKUPS: dict[tuple, Any] = {}


def _lookup(cfg):
    """The index's look-up in the cache folder (``lookup.py``), built on first use: verify_genes,
    record_verdicts and read_passage read the few sentences they need through it instead of loading the
    corpus. None when it cannot be built; those tools then load the corpus."""
    from .lookup import open_lookup

    index = _index(cfg)
    key = (str(index.root), index.fingerprint(), str(cfg.cache_dir))
    if key not in _LOOKUPS:
        _LOOKUPS.clear()
        found = open_lookup(index, cfg.cache_dir)
        _LOOKUPS[key] = (found, None)
    return _LOOKUPS[key][0]


def _reader(cfg):
    """The corpus reader of verify_genes and record_verdicts: over the look-up when there is one, else over
    the loaded corpus. The same passages, counts and examples either way."""
    from . import grading

    index = _index(cfg)
    found = _lookup(cfg)
    if found is None:
        return _loaded(str(index.root), index.fingerprint()).reader()
    key = (str(index.root), index.fingerprint(), str(cfg.cache_dir))
    reader = _LOOKUPS[key][1]
    if reader is None:
        titles = {p: m["title"] for p, m in _in_corpus(cfg).items() if m.get("title")}
        reader = found.reader(titles, grading._is_reference_entry(titles))
        _LOOKUPS[key] = (found, reader)
    return reader


def _job_cfg():
    return jobs.JobSettings.from_env("--cpus-per-task=2 --mem=16G --time=02:00:00")


def _cdir(cfg, curation_id, must_exist="request.json"):
    return child_dir(cfg.data_dir, curation_id, "curation_id", must_exist=must_exist)


def _strings(xs, limit, max_len=80):
    out = [" ".join(str(x).split()) for x in (xs or []) if str(x).strip()]
    if len(out) > limit or any(len(x) > max_len for x in out):
        raise ValueError(f"at most {limit} items of at most {max_len} characters each")
    return out


def _clip(row: dict, keys, quote=300) -> dict:
    out = {k: row.get(k, "") for k in keys}
    for k in ("quote", "title", "phenotype"):
        if k in out and len(str(out[k])) > quote:
            out[k] = str(out[k])[: quote - 1] + "…"
    return out


RUN_AGAIN = ". Call submit_curation with the same terms: it runs the curation again from the cached replies"


def _outdated(d) -> str:
    from . import curate

    return curate.outdated(d)


def _summary(d, state: dict) -> dict:
    out = {"curation_id": d.name, "state": state.get("state")}
    for k in ("job_id", "note", "error", "elapsed_s"):
        if state.get(k):
            out[k] = state[k]
    if out["state"] == "COMPLETED" and (old := _outdated(d)):
        return out | {"state": "OUTDATED", "note": old + RUN_AGAIN}
    cur = d / "curation.json"
    if out["state"] == "COMPLETED" and cur.is_file():
        c = json.loads(cur.read_text(encoding="utf-8"))
        out |= {k: c[k] for k in ("question", "grades", "genes_A", "genes_B", "unresolved", "index", "models", "total")}
        keys = ("sentences", "papers", "genes", "genes_named_nearby_only")  # the last since 0.0.5
        out["found"] = {k: c["found"][k] for k in keys if k in c["found"]}
        out["terms"] = c["terms"]
        out["files"] = {"genes": str(d / "genes.csv"), "sentences": str(d / "sentences.csv")}
    elif out["state"] in ("PENDING", "RUNNING"):
        req = json.loads((d / "request.json").read_text(encoding="utf-8"))
        try:
            prog = json.loads((d / "progress.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prog = {"model_calls": {"check": 0, "review": 0}}
        calls = prog["model_calls"]
        lo, hi = req["estimate"]["calls"]
        out["progress"] = f"{calls['check'] + calls['review']} model calls of about {lo}-{hi}"
    return out


def _completed(cfg, curation_id):
    d = _cdir(cfg, curation_id)
    st = jobs.status(_job_cfg(), d)
    if st.get("state") != "COMPLETED" or not (d / "genes.csv").is_file():
        raise ValueError(f"curation {curation_id} is {st.get('state')}, not COMPLETED: poll curation_status")
    if old := _outdated(d):
        raise ValueError(f"curation {curation_id} was {old}{RUN_AGAIN}")
    return d


# ---- gene table ------------------------------------------------------------------------------------


@functools.lru_cache(maxsize=2)
def _gene_table_at(path: str, stamp: tuple):
    from .gene_table import GeneTable

    return GeneTable.load(path)


def _gene_table(cfg):
    path = cfg.index.gene_table
    if not path or not path.is_file():
        raise ValueError("no RetiGene gene table: set RETIGENE_GENE_TABLE to a release file "
                         "(Full_gene_table_v<version>.tsv), or put it in the index folder")  # fmt: skip
    st = path.stat()
    return _gene_table_at(str(path), (st.st_size, st.st_mtime_ns))


def _in_corpus(cfg) -> dict:
    """PMID -> paper, for the papers whose full text the corpus holds ({} when the index has no manifest)."""
    index = cfg.index
    return _manifest(str(index.manifest), index.fingerprint()) if index.manifest.is_file() else {}


@functools.lru_cache(maxsize=1)
def _hgnc_at(path: str, stamp: tuple):
    from .corpus import Hgnc

    return Hgnc(path)


def _hgnc(cfg):
    """HGNC symbols for the lookups: the index's table, else one fetched earlier. Never a download here;
    None when there is none, and a gene is then known by RetiGene's own name only."""
    for p in (cfg.index.root / "hgnc_complete_set.txt", cfg.index.hgnc_fallback):
        if p.is_file() and p.stat().st_size:
            st = p.stat()
            return _hgnc_at(str(p), (st.st_size, st.st_mtime_ns))
    return None


def _symbol(gene) -> str:
    symbol = " ".join(str(gene or "").split())
    if not symbol or len(symbol) > 40:
        raise ValueError("gene must be one symbol of 1-40 characters")
    return symbol


def _gene_scope(cfg, gene: str) -> dict:
    """For a search about one gene: how papers may name it, its key papers and RetiGene's record of it
    (``facts`` is None when the server has no gene table)."""
    symbol, hgnc = _symbol(gene), _hgnc(cfg)
    names, pmids, facts = [symbol, *(hgnc.names(symbol) if hgnc else [])], set(), None
    try:
        table = _gene_table(cfg)
    except ValueError:
        table = None
    if table:
        got = table.resolve(symbol, hgnc)
        facts = {"source": f"RetiGene v{table.version}", "gene": symbol, "found": False}
        if got["records"]:
            facts = table.facts(got["records"]) | {"found": True}
            pmids = {p for r in got["records"] for p in r.pmids}
            names.insert(1, got["records"][0].gene)
        elif got.get("ambiguous"):
            facts["ambiguous"] = got["ambiguous"]
    return {"names": list(dict.fromkeys(names)), "pmids": pmids, "facts": facts}


@tool(server)
def get_gene(gene: str, inheritance: list[str] | None = None, phenotypes: list[str] | None = None) -> dict[str, Any]:
    """Everything the RetiGene gene table curates about one gene: status (established, candidate with the
    reason, or discarded), class, inheritance, each phenotype category with its own inheritance, functional
    categories, named diseases (OMIM with inheritance and MIM number, Orphanet), variant spectrum, bulk and
    single-cell expression, year of first publication, and its key papers with whether the corpus holds
    their full text. A symbol can have two records. found=false means RetiGene does not list the gene (with
    the similar symbols it does list); that is an answer, not an error. gene: RetiGene's symbol, or an HGNC
    previous symbol or alias of it (matched_by says which). inheritance, phenotypes: what you are about to
    state about the gene (AR, AD, XL, MT; RetiGene's phenotype categories); `check` then says for each
    whether the established record holds it, and `check.differs` lists the ones it does not."""
    cfg = Settings.from_env()
    with _call():
        table, hgnc, symbol = _gene_table(cfg), _hgnc(cfg), _symbol(gene)
        got = table.resolve(symbol, hgnc)
        records = got["records"]
        if not records:
            out = {"release": table.release(), "gene": symbol, "found": False, "similar": table.similar(symbol),
                   "note": f"RetiGene v{table.version} has no record for {symbol}"}  # fmt: skip
            if got.get("ambiguous"):
                out |= {
                    "ambiguous": got["ambiguous"],
                    "note": f"{symbol} is an HGNC alias of several RetiGene genes: {', '.join(got['ambiguous'])}",
                }
            return out
        papers = _in_corpus(cfg)
        out = []
        for r in records:
            out.append({
                "gene": r.gene, "status": r.status, "class": r.gene_class, "is_locus": r.is_locus,
                **({"hgnc_symbol": table.hgnc_symbol(r.gene, hgnc)} if hgnc and not r.is_locus else {}),
                "candidate_reason": r.candidate_reason,
                "inheritance": list(r.inheritance),
                "phenotypes": [{"phenotype": p, "inheritance": list(ms)} for p, ms in r.phenotypes],
                "functions": list(r.functions),
                "diseases": list(r.diseases),
                "year_first_publication": r.year_first_publication,
                "variant_spectrum": r.variant_spectrum,
                "tissue_expression": r.tissue_expression,
                "cell_group": r.cell_group, "cell_type": r.cell_type,
                "key_papers": [{"pmid": p, "in_corpus": p in papers, "year": papers.get(p, {}).get("year", ""),
                                "title": papers.get(p, {}).get("title", "")[:160]} for p in r.pmids],
            })  # fmt: skip
        res = {"release": table.release(), "gene": symbol, "found": True, "matched_by": got["matched_by"],
               "records": out}  # fmt: skip
        if got["matched_by"] == "hgnc":
            res["note"] = f"{symbol} and RetiGene's {records[0].gene} are one gene in HGNC"
        stated = (_strings(inheritance, 4), _strings(phenotypes, 5))
        return res | ({"check": table.check(records, *stated)} if any(stated) else {})


@tool(server)
def find_genes(phenotypes: list[str] | None = None, inheritance: list[str] | None = None,
               functions: list[str] | None = None, status: str = "established", gene_class: str = "",
               cell_type: str = "", cell_group: str = "", tissue_expression: str = "", variant_spectrum: str = "",
               disease: str = "", group_by: str = "", limit: int = 40) -> dict[str, Any]:  # fmt: skip
    """Every gene in the RetiGene gene table that meets ALL the conditions given, with the exact count; the
    list is complete, not a sample. phenotypes: RetiGene's categories (RP, LCA, CD/CRD, MD, CSNB, CVD, EVR,
    Optic atrophy, OCA / foveal hypoplasia, BBS, Joubert syndrome, USH/USH-like, SLS/NPHP, OA syndromic, Other
    syndromic, Other non-syndromic); a gene must have every one listed. inheritance: AR, AD, XL (X-linked),
    MT (mitochondrial); given with phenotypes, each listed phenotype must have each listed mode (RP with AD
    and AR = RP in both forms). functions: functional categories (Cilium, RNA splicing, ...), all required.
    status: established (default), candidate, discarded, or any. gene_class, cell_type (single-cell
    specificity, e.g. 'Rod + Cone'), cell_group, tissue_expression, variant_spectrum: the table's own values;
    a value the table does not hold is refused with the values it does hold. disease: words of an OMIM or
    Orphanet disease name, or a MIM / ORPHA number. group_by: instead of reading the list, count the matching
    genes per value of one field (status, gene_class, inheritance, phenotype, function, variant_spectrum,
    tissue_expression, cell_group, cell_type). `genes` always holds every matching symbol; `rows` gives the
    first `limit` of them (at most 200) with inheritance, phenotypes and functions. No condition at all lists
    every established gene."""
    from .gene_table import FIELDS

    cfg = Settings.from_env()
    with _call():
        table = _gene_table(cfg)
        got = table.find(
            status=" ".join(str(status or "").split()).lower(),
            phenotypes=_strings(phenotypes, 5),
            inheritance=_strings(inheritance, 4),
            functions=_strings(functions, 6),
            disease=" ".join(str(disease or "").split())[:120],
            gene_class=gene_class, cell_type=cell_type, cell_group=cell_group,
            tissue_expression=tissue_expression, variant_spectrum=variant_spectrum,
        )  # fmt: skip
        rows = got["records"]
        genes = list(dict.fromkeys(r.gene for r in rows))
        out = {"release": table.release(), "filters": got["filters"], "total_genes": len(genes),
               "loci": [g for g in genes if g.lower().endswith(" locus")]}  # fmt: skip
        if group_by:
            name = " ".join(str(group_by).split()).lower()
            return out | {"group_by": name, "holds": FIELDS.get(name, ""), "counts": table.counts(rows, name)}
        lim = max(1, min(int(limit), 200))
        return out | {"genes": genes, "rows": [r.line() for r in rows[:lim]], "rows_clipped": len(rows) > lim}


# ---- the gene-mechanism table --------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _mechanisms_at(folder: str, stamp: tuple):
    from .relations import MechanismTable

    return MechanismTable.load(folder)


def _mechanism_table(cfg):
    """The table the index holds (``relations/`` or RETIGENE_RELATIONS); without one, the newest table
    build_mechanism_table wrote in this server's data folder."""
    from .relations import RECORD, TABLE

    folder = cfg.index.relations
    if not (folder / TABLE).is_file():
        own = [
            d for d in (cfg.data_dir / "relations").glob("mech-*") if (d / TABLE).is_file() and (d / RECORD).is_file()
        ]
        if not own:
            raise ValueError("no gene-mechanism table in this index. Building one reads the whole corpus with a "
                             "model (build_mechanism_table, about $1-2): ask the user first.")  # fmt: skip
        folder = max(own, key=lambda d: (d / RECORD).stat().st_mtime_ns)
    st = (folder / TABLE).stat()
    return _mechanisms_at(str(folder), (st.st_size, st.st_mtime_ns))


def _approved(cfg, gene) -> str:
    """The approved HGNC symbol of a name as an agent may write it (the table's genes are approved symbols);
    the name itself, upper case, when HGNC does not know it as one gene."""
    symbol, hgnc = _symbol(gene), _hgnc(cfg)
    if hgnc is not None:
        sym, how = hgnc.norm(symbol)
        if sym and how in ("ok", "alias"):
            return sym
    return symbol.upper()


def _retigene_line(table, hgnc, gene: str) -> str:
    """RetiGene's record of a gene in a few words ('established AD/AR', 'not in RetiGene v1.15')."""
    got = table.resolve(gene, hgnc)["records"]
    if not got:
        return f"not in RetiGene v{table.version}"
    return "; ".join(f"{r.status} {'/'.join(r.values('inheritance')) or '-'}".strip() for r in got)


def _quote(text: str, n: int = 300) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


@tool(server)
def find_mechanisms(mechanisms: list[str] | None = None, genes: list[str] | None = None,
                    support: list[str] | None = None, eye: bool = False, human: bool = False,
                    phenotypes: list[str] | None = None, inheritance: list[str] | None = None, status: str = "",
                    group_by: str = "", limit: int = 40) -> dict[str, Any]:  # fmt: skip
    """The genes the RetiGene papers state a mechanism for (HI, DN, GOF, LOF), from a table read once from the
    whole corpus: every edge meeting ALL conditions, complete. support: stated (default), hedged, contested,
    ruled_out or any; eye, human; RetiGene's phenotypes, inheritance, status as in find_genes.

    # find_mechanisms

    The gene-mechanism table: which disease mechanism the RetiGene papers state for each gene, read from
    every sentence of the corpus that names one (built once; `table` says when and by which model). Every
    edge that meets ALL the conditions, with the counts; the list is complete for the table. mechanisms: HI
    (haploinsufficiency), DN (dominant negative), GOF (gain of function), LOF (loss of function). support
    (default stated): stated (a sentence naming the gene asserts it), hedged (only proposed or read once),
    contested (sentences for and against), ruled_out, or any. eye: only edges with an eye-disease sentence;
    human: only edges with patient evidence. phenotypes, inheritance, status: RetiGene's, as in find_genes:
    only the genes RetiGene lists with them (`retigene_group` counts that group). group_by: mechanism or
    support. Each row has the best sentence with PMID and page; get_mechanism_evidence gives all of them."""
    from .relations import SUPPORT, mechanism

    cfg = Settings.from_env()
    with _call():
        mt = _mechanism_table(cfg)
        filters: dict[str, Any] = {}
        rows = list(mt.edges)
        mechs = [mechanism(m) for m in _strings(mechanisms, 4, 40)]
        if mechs:
            filters["mechanisms"] = mechs
            rows = [e for e in rows if e["mechanism"] in mechs]
        want = [" ".join(str(s).split()).lower().replace(" ", "_") for s in _strings(support, 4, 20)] or ["stated"]
        if "any" not in want:
            bad = [s for s in want if s not in SUPPORT]
            if bad:
                raise ValueError(f"support {bad[0]!r} is not one of {', '.join(SUPPORT)}, any")
            rows = [e for e in rows if e["support"] in want]
        filters["support"] = "any" if "any" in want else want
        if eye:
            filters["eye"] = True
            rows = [e for e in rows if e["eye"]]
        if human:
            filters["human"] = True
            rows = [e for e in rows if e["human"]]
        named = [_approved(cfg, g) for g in _strings(genes, 200, 40)]
        if named:
            filters["genes"] = named
            rows = [e for e in rows if e["gene"] in set(named)]
        out: dict[str, Any] = {"table": mt.about()}
        hgnc, table = _hgnc(cfg), None
        with contextlib.suppress(ValueError):
            table = _gene_table(cfg)
        phen, inh = _strings(phenotypes, 5), _strings(inheritance, 4)
        if phen or inh or status:
            if table is None:
                raise ValueError("phenotypes, inheritance and status need the RetiGene gene table")
            got = table.find(status=" ".join(str(status or "established").split()).lower(), phenotypes=phen,
                             inheritance=inh)  # fmt: skip
            group = {table.hgnc_symbol(r.gene, hgnc) or r.gene.upper() if hgnc else r.gene.upper()
                     for r in got["records"] if not r.is_locus}  # fmt: skip
            filters["retigene"] = got["filters"]
            rows = [e for e in rows if e["gene"] in group]
            with_edge = {e["gene"] for e in rows}
            out["retigene_group"] = {"release": f"RetiGene v{table.version}", "genes": len(group),
                                     "with_an_edge": len(with_edge),
                                     "without": sorted(group - with_edge)[:200]}  # fmt: skip
        genes_hit = list(dict.fromkeys(e["gene"] for e in rows))
        out |= {"filters": filters, "total_edges": len(rows), "total_genes": len(genes_hit)}
        if group_by:
            name = " ".join(str(group_by).split()).lower()
            if name not in ("mechanism", "support"):
                raise ValueError("group_by is mechanism or support")
            seen: dict[str, set] = {}
            for e in rows:
                seen.setdefault(e[name], set()).add(e["gene"])
            return out | {"group_by": name, "counts": [{"value": v, "genes": len(g)} for v, g in
                                                       sorted(seen.items(), key=lambda kv: -len(kv[1]))]}  # fmt: skip
        lim = max(1, min(int(limit), 200))
        shown = []
        for e in rows[:lim]:
            row = {"gene": e["gene"], "mechanism": e["mechanism"], "support": e["support"], "eye": e["eye"],
                   "human": e["human"], "papers": e["papers"],
                   "sentences": {k: e[k] for k in ("stated", "hedged", "against") if e[k]},
                   "best": {"sentence_id": e["best_sentence_id"], "pmid": e["best_pmid"], "page": e["best_page"],
                            "quote": _quote(e["best_quote"])}}  # fmt: skip
            if table is not None:
                row["retigene"] = _retigene_line(table, hgnc, e["gene"])
            shown.append(row)
        return out | {"genes": genes_hit, "rows": shown, "rows_clipped": len(rows) > lim}


@tool(server)
def get_mechanism_evidence(gene: str, mechanism: str = "", offset: int = 0, limit: int = 20) -> dict[str, Any]:
    """One gene's sentences in the gene-mechanism table, paged: what each counts as (stated, hedged, against,
    none), verbatim with PMID and page. gene: a symbol or an HGNC alias; mechanism: HI, DN, GOF, LOF or empty.

    # get_mechanism_evidence

    Every sentence behind one gene's edges in the gene-mechanism table, paged: for each sentence and
    mechanism what it counts as (stated, hedged, against, or none: a reference entry, a cited title or a
    negation read once), the stance of the two readings, scope (the gene or one variant), evidence type,
    phenotype and its kind, organism, and the sentence verbatim with PMID and page. gene: a symbol, previous
    symbol or alias. mechanism: HI, DN, GOF or LOF, or empty for all. `edges` is the gene's row per
    mechanism. found=false: no sentence of the corpus that names a mechanism in words states one for it."""
    from .relations import MECHANISMS
    from .relations import mechanism as as_mechanism

    cfg = Settings.from_env()
    with _call():
        mt = _mechanism_table(cfg)
        symbol = _approved(cfg, gene)
        mech = as_mechanism(mechanism) if str(mechanism or "").strip() else ""
        edges = [e for e in mt.edges if e["gene"] == symbol and (not mech or e["mechanism"] == mech)]
        rows = [r for r in mt.evidence.get(symbol, ()) if not mech or r["mechanism"] == mech]
        out = {"table": mt.about(), "gene": symbol, "found": bool(rows)}
        if _symbol(gene).upper() != symbol:
            out["note"] = f"{_symbol(gene)} is {symbol} in HGNC"
        if not rows:
            return out
        order = {"stated": 0, "hedged": 1, "against": 2, "none": 3}
        rows.sort(key=lambda r: (order.get(r["counts_as"], 4), list(MECHANISMS).index(r["mechanism"]), r["pmid"]))
        start, lim = max(0, int(offset)), max(1, min(int(limit), 50))
        page = [{k: r[k] for k in ("mechanism", "counts_as", "stance", "readings", "scope", "evidence_type",
                                   "phenotype", "phenotype_kind", "organism", "sentence_id", "pmid", "page")}
                | {"sentence": _quote(r["sentence"], 500), "title": _quote(r["title"], 160)}
                for r in rows[start : start + lim]]  # fmt: skip
        keep = ("mechanism", "support", "eye", "human", "papers", "stated", "hedged", "against")
        return out | {
            "edges": [{k: e[k] for k in keep} for e in edges],
            "total": len(rows),
            "offset": start,
            "rows": page,
            "next_offset": start + lim if start + lim < len(rows) else None,
        }


@tool(server)
def build_mechanism_table(estimate_only: bool = True, max_cost_usd: float = 3.0,
                          genes: list[str] | None = None) -> dict[str, Any]:  # fmt: skip
    """Build the gene-mechanism table, ONLY when the user asks: about 2,400 model calls, $1-1.6 with Claude
    Haiku. estimate_only (default true): its size and cost, no model call; max_cost_usd caps it.

    # build_mechanism_table

    Build the gene-mechanism table that find_mechanisms and get_mechanism_evidence read. ONLY when the user
    asks to build or rebuild it: it reads every corpus sentence that states haploinsufficiency, a dominant-negative
    effect, a gain or a loss of function, twice, with the check model (about 2,400 calls, $1-1.6 and 10-20 minutes
    with Claude Haiku), and the code merges the readings into edges with their evidence. estimate_only=true (the
    default): the genes, sentences, calls, tokens and cost, with no model call. Refuses when the estimate's upper
    end exceeds max_cost_usd (0 = no limit), and stops when the calls made pass it; the replies read so far are
    kept, so building again goes on from there. genes: these genes only (a trial). A build with the same rules,
    model, corpus and genes is reused. Returns the build_id and the table's size; the lookups of this run read it
    when the index holds no table (to share it, copy relations/<build_id>/ into the index's relations/)."""
    from . import relations as R

    cfg = Settings.from_env()
    with _call():
        only = [_approved(cfg, g) for g in _strings(genes, 2000)] or None
        index = _index(cfg)
        loaded = _loaded(str(index.root), index.fingerprint())
        bid = R.build_id(cfg.models(), index.fingerprint(), only)
        d = child_dir(cfg.data_dir / "relations", bid, "build_id")
        if (d / R.RECORD).is_file() and (d / R.TABLE).is_file() and (d / R.EVIDENCE_TABLE).is_file():
            rec = json.loads((d / R.RECORD).read_text(encoding="utf-8"))
            return {"build_id": bid, "state": "COMPLETED", "reused": True} | _build_summary(rec)
        cap = float(max_cost_usd) if max_cost_usd and max_cost_usd > 0 else float("inf")
        try:
            rec = R.build(d, index, models=cfg.models(), cache_dir=cfg.cache_dir, workers=cfg.workers,
                          estimate_only=estimate_only, max_cost_usd=cap, only=only, loaded=loaded)  # fmt: skip
        except R.CostCap as exc:
            raise ValueError(f"{exc}: call again with a higher max_cost_usd") from None
        if estimate_only:
            return {"build_id": bid, "state": "ESTIMATE", "estimate": rec["estimate"], "found": rec["found"],
                    "models": rec["models"]}  # fmt: skip
        return {"build_id": bid, "state": "COMPLETED", "reused": False} | _build_summary(rec)


def _build_summary(rec: dict) -> dict:
    keep = ("built_at", "server_version", "rules_revision", "models", "edges", "genes_with_edges",
            "edges_by_mechanism", "estimate", "total")  # fmt: skip
    unread = rec.get("unread") or {}
    return {k: rec[k] for k in keep if k in rec} | {
        "genes_unread": len(unread),
        "unread": dict(list(unread.items())[:10]),
    }


# ---- search ----------------------------------------------------------------------------------------


@tool(server)
def search_sentences(terms: list[str], gene: str = "", limit: int = 40, offset: int = 0,
                     aliases: bool = False) -> dict[str, Any]:  # fmt: skip
    """Keyword search over every sentence of the corpus. Returns ALL sentences that hold any of the terms, one
    per line as 'PMID <pmid> p<page> c<chunk>: <sentence>', in pages of `limit` (at most 200; page with
    offset until next_offset is null), with the total count. Case, spaces, hyphens and PDF ligatures are
    ignored and a term matches inside words, so 'haploinsufficien' finds haploinsufficient and
    haplo-insufficiency, and 'loss of function' finds loss-of-function. Terms need at least 4 letters.
    gene: only sentences that name that symbol as a word; aliases=true also counts the gene's HGNC previous
    symbols and aliases (gene_names lists them). With gene, `gene_facts` is RetiGene's record of it."""
    from .search import keyword_search

    cfg = Settings.from_env()
    with _call():
        _, c = _search_corpus(cfg)
        if not str(gene or "").strip():
            return keyword_search(c, _strings(terms, 20), "", limit, offset)
        scope = _gene_scope(cfg, gene)
        names = [n for n in scope["names"] if n != _symbol(gene)] if aliases else None
        out = keyword_search(c, _strings(terms, 20), gene, limit, offset, names)
        return out | ({"gene_facts": scope["facts"]} if scope["facts"] else {})


@tool(server)
def search_passages(query: str, terms: list[str] | None = None, top_k: int = 5, gene: str = "") -> dict[str, Any]:
    """Search by meaning (chunk co-embedding, PubMedBERT): the passages (about 300 words each) nearest the query,
    as written, with PMID, page, title and cosine. With `terms`, only passages holding one of them are ranked
    (keywords and embedding together). It ranks passages by their main topic, so it suits a question about one
    gene, disease or method, and misses claims made in passing: for every gene with a property, use
    search_sentences and submit_curation. At most 10. gene: for a question about one gene; its passages are
    ranked first (those of its RetiGene key papers, and those that name it by symbol or HGNC alias) and the rest
    of the corpus fills what is left. Each passage's `scope` says which it is, and `gene_facts` is RetiGene's
    record of the gene."""
    from .search import embedding_search, gene_passages, load_vectors

    cfg = Settings.from_env()
    with _call():
        index, c = _search_corpus(cfg)
        vectors = load_vectors(index.vectors, len(c.passages))
        embed = _embedder(cfg.embedding_model, int(vectors.shape[1]))
        manifest = _manifest(str(index.manifest), index.fingerprint())
        q = " ".join(str(query).split())[:2000]
        if not str(gene or "").strip():
            return embedding_search(c, vectors, embed, q, _strings(terms, 20), top_k, manifest)
        scope = _gene_scope(cfg, gene)
        own = gene_passages(c, scope["pmids"], scope["names"])
        out = embedding_search(c, vectors, embed, q, _strings(terms, 20), top_k, manifest, own)
        return (
            out
            | {"gene": _symbol(gene), "gene_names": scope["names"]}
            | ({"gene_facts": scope["facts"]} if scope["facts"] else {})
        )


@tool(server)
def read_passage(pmid: str, chunk: int) -> dict[str, Any]:
    """The whole passage around a sentence (pmid and chunk as search_sentences gives them), with its paper's
    citation, title and DOI."""
    from .search import passage_view
    from .search import read_passage as read

    cfg = Settings.from_env()
    with _call():
        index = _index(cfg)
        manifest = _manifest(str(index.manifest), index.fingerprint())
        found = _lookup(cfg)
        if found is not None:
            p = found.passage(pmid, chunk)
            if p is None:
                raise ValueError(f"no passage {pmid}:{chunk}")
            return passage_view(p, manifest)
        index, c = _search_corpus(cfg)
        return read(c, pmid, chunk, manifest)


# ---- curation --------------------------------------------------------------------------------------


@tool(server)
def submit_curation(question: str, terms: list[str] | None = None, estimate_only: bool = False,
                    max_cost_usd: float = 5.0, rerun: bool = False) -> dict[str, Any]:  # fmt: skip
    """The corpus-wide curation of haploinsufficient genes. Reads EVERY sentence of the corpus that states a
    dosage mechanism in words (haploinsufficiency, one functional copy, reduced dosage, ...) or holds one of
    `terms` (the words you searched with search_sentences), groups them by the gene named in each sentence
    (or next to it, when it names none), and grades each gene from its own sentences by the curator's rules: A, the authors state
    without a hedge that loss of one copy causes a retinal or ocular disease, or a syndrome with one; B,
    hedged, contested by another paper, or one of several mechanisms; N, not supported. A cheap model reads
    each gene's sentences twice, a review model grades the genes with a claim, and the code checks every
    quote verbatim. About 300 genes, 4-5 minutes and $0.30 with Claude Haiku. estimate_only=true: the
    genes, calls, tokens and cost, with no model call. Refuses when the estimate's upper end exceeds
    max_cost_usd (0 = no limit). A curation with the same terms, rules, models and corpus is reused (rerun=true
    runs it again; model replies are still reused from the cache). Returns the curation_id and its state;
    with the inline executor it returns when the curation is COMPLETED, else poll curation_status."""
    from . import curate

    cfg, jc = Settings.from_env(), _job_cfg()
    with _call():
        q = " ".join(str(question or "").split())
        if not q or len(q) > 2000:
            raise ValueError("question must be 1-2000 characters")
        ts = _strings(terms, curate.MAX_TERMS)
        index = _index(cfg)
        loaded = _loaded(str(index.root), index.fingerprint())
        found_terms, _groups, found = curate.find(loaded, ts)
        merged = found.pop("merged")
        if not merged:
            raise ValueError("no HGNC gene is named in or next to the sentences these terms find")
        est = curate.estimate(merged, loaded.titles, cfg.models(), cfg.workers)
        cid = curate.curation_id(ts, cfg.models(), index.fingerprint(), curate.table_stamp(index))
        d = child_dir(cfg.data_dir, cid, "curation_id")
        info = {"curation_id": cid, "estimate": est, "found": found,
                "terms": [{"term": t.text, "source": t.source, "n_sentences": t.n_sentences} for t in found_terms],
                "models": cfg.models()}  # fmt: skip
        state = jobs.status(jc, d) if (d / "state.json").exists() else {}
        old = curate.outdated(d) if state.get("state") == "COMPLETED" else ""  # kept, but not to be reused
        if not rerun and not old and state.get("state") in ("COMPLETED", "PENDING", "RUNNING"):
            _lookup(cfg)  # built here once, so the verify step that follows reads through it from its first call
            return {**_summary(d, state), "reused": True, "estimate": est}
        if estimate_only:
            return {**info, "state": "ESTIMATE"}
        if max_cost_usd > 0 and est["cost_usd"][1] > max_cost_usd:
            raise ValueError(f"the curation could cost up to ${est['cost_usd'][1]:.2f} (estimate "
                             f"${est['cost_usd'][0]:.2f}-{est['cost_usd'][1]:.2f}, {est['genes']} genes), above "
                             f"max_cost_usd={max_cost_usd}: call again with a higher max_cost_usd or narrower terms")  # fmt: skip
        d.mkdir(parents=True, exist_ok=True)
        for f in ("curation.json", "genes.csv", "sentences.csv", "evaluation.json", "report.md"):
            (d / f).unlink(missing_ok=True)
        req = {"question": q, "terms": ts, "models": cfg.models(), "workers": cfg.workers, "estimate": est,
               "index": index.version()}  # fmt: skip
        (d / "request.json").write_text(json.dumps(req, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        jobs.write_state(d, {"curation_id": cid, "question": q})
        if jc.executor == "inline":  # this process has the corpus loaded already: run here, as the job would
            _run_inline(d, lambda: curate.run(d, index, cfg.cache_dir, loaded))
            _lookup(cfg)
        else:
            cmd = [sys.executable, "-m", "aiscientist_mcp.retigene_rag.curate", "--dir", str(d)]
            jobs.submit(jc, cmd, d, f"{SERVER_NAME}_{cid}")
        return {**_summary(d, jobs.status(jc, d)), "estimate": est} | ({"replaces": old} if old else {})


def _run_inline(d, fn) -> None:
    """``fn`` in this process, recorded as an inline job is (``state.json``, ``done.json``)."""
    import time
    import traceback

    jobs.write_state(d, jobs.read_state(d) | {"executor": "inline", "state": "RUNNING", "submitted": time.time()})
    (d / "done.json").unlink(missing_ok=True)
    t0 = time.time()
    try:
        fn()
        done = {"state": "COMPLETED"}
    except Exception as exc:  # recorded, like a failed job, and reported by curation_status
        done = {"state": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
        traceback.print_exc(file=sys.stderr)
    done["elapsed_s"] = round(time.time() - t0, 1)
    (d / "done.json").write_text(json.dumps(done))
    jobs.write_state(d, jobs.read_state(d) | done)


@tool(server)
def curation_status(curation_id: str) -> dict[str, Any]:
    """State of a curation (PENDING, RUNNING, COMPLETED, FAILED, ...), with the genes graded so far; when
    COMPLETED, the grades, the A and B genes, and its time, model calls, tokens and cost."""
    cfg = Settings.from_env()
    with _call():
        d = _cdir(cfg, curation_id)
        return _summary(d, jobs.status(_job_cfg(), d))


def _table_side(cfg, row: dict) -> dict:
    """What RetiGene has on a curated gene, for its row: read when the row is, never stored with the curation."""
    try:
        table = _gene_table(cfg)
    except ValueError:
        return {}
    records = table.resolve(row["gene"], _hgnc(cfg))["records"]
    if not records:
        return {"retigene": "not listed"}
    side = {"retigene": "; ".join(" ".join(filter(None, [r.status, "/".join(r.inheritance)])) for r in records)}
    note = table.dosage_note(records) if row.get("grade") in ("A", "B") else ""
    return side | ({"table_note": note} if note else {})


@tool(server)
def get_genes(curation_id: str, grades: str = "A,B", top: int = 100, full: bool = False) -> dict[str, Any]:
    """The gene table of a curation, its final A genes first, then B, then N and unresolved: gene, final_grade
    (the grade after your record_verdicts: answer by it), grade (the curation's), verified (your verdict:
    confirmed, downgrade_B or downgrade_N; 'unverified' for an A gene you have not read with verify_genes),
    phenotype kind and phenotype, confidence, the quoted sentence with its PMID, page and sentence id, papers
    and sentences read, what the rules changed (code_adjusted) and, for a gene the review graded A, the
    curation's own reading of its claim in its paper (source_check). full=true adds the reason, the counts of
    claims and the paper's citation. `grades`: comma-separated curation grades to return (default A,B). With a
    gene table, each row has `retigene` (the gene's status and inheritance there, or 'not listed'), and an A or
    B row has `table_note` when that record does not fit a haploinsufficiency claim (AR only, or discarded):
    the curation grades such a gene B, never A."""
    from . import verify
    from .curate import GENE_COLUMNS, read_csv

    cfg = Settings.from_env()
    with _call():
        d = _completed(cfg, curation_id)
        want = {g.strip().upper() for g in grades.split(",") if g.strip()} or {"A", "B", "N", "UNRESOLVED"}
        everyone = verify.final_rows(read_csv(d / "genes.csv"), verify.read_verdicts(d))
        rows = [r for r in everyone if r["grade"].upper() in want]
        counts = {
            g: sum(1 for r in rows if r["grade"] == g) for g in ("A", "B", "N", "unresolved") if g.upper() in want
        }
        final = {g: sum(1 for r in rows if r["final_grade"] == g) for g in ("A", "B", "N", "unresolved")}
        keys = (*GENE_COLUMNS, "verified", "final_grade", "verdict_reason") if full else COMPACT_GENE
        out = [{k: v for k, v in (_clip(r, keys, 2000 if full else 300) | _table_side(cfg, r)).items()
                if v != "" or k not in ("verified", "verdict_reason")} for r in rows[: max(1, min(int(top), 2000))]]  # fmt: skip
        noted = [r["gene"] for r in out if r.get("table_note")]
        check = verify.summary(everyone)
        note = ({"note": f"{len(check['unverified_A'])} A genes were not read in their papers: call verify_genes "
                         "and record_verdicts, or call them A genes not checked in their papers"}
                if check["unverified_A"] else {})  # fmt: skip
        return {"curation_id": curation_id, "file": str(d / "genes.csv"), "counts": counts, "final_counts": final,
                "verification": check, "rows": out} | ({"table_notes": noted} if noted else {}) | note  # fmt: skip


@tool(server)
def get_evidence(curation_id: str, gene: str = "", pmid: str = "", grades: str = "A,B", offset: int = 0,
                 limit: int = 30) -> dict[str, Any]:  # fmt: skip
    """The sentence table of a curation: one row per sentence read for a gene, with the checks behind its grade
    (dosage claim, hedge, mechanism, phenotype kind, evidence type, meets_a, contests), the verbatim quote,
    PMID, page, sentence id and paper title. Filter by gene or pmid, or by the genes' grades (default A,B);
    page with offset/limit (limit at most 200)."""
    from .curate import read_csv

    cfg = Settings.from_env()
    with _call():
        d = _completed(cfg, curation_id)
        want = {g.strip().upper() for g in grades.split(",") if g.strip()}
        graded = {r["gene"]: r["grade"].upper() for r in read_csv(d / "genes.csv")}
        rows = [r for r in read_csv(d / "sentences.csv")
                if (not gene or r["gene"].upper() == gene.strip().upper()) and (not pmid or r["pmid"] == pmid.strip())
                and (gene or not want or graded.get(r["gene"]) in want)]  # fmt: skip
        lim, off = max(1, min(int(limit), 200)), max(0, int(offset))
        return {"file": str(d / "sentences.csv"), "total": len(rows), "offset": off,
                "next_offset": off + lim if off + lim < len(rows) else None,
                "rows": [_clip(r, COMPACT_SENTENCE) for r in rows[off : off + lim]]}  # fmt: skip


def _verify_context(cfg, d):
    """The corpus reader, RetiGene's gene table and HGNC (read through the look-up when there is one, so the
    corpus is not loaded), and the curation's genes and sentences."""
    from .curate import load_gene_table, read_csv

    index = _index(cfg)
    if _lookup(cfg) is None:
        loaded = _loaded(str(index.root), index.fingerprint())
        reader, table, hgnc = loaded.reader(), loaded.gene_table, loaded.hgnc
    else:
        path = index.hgnc()
        st = path.stat()
        reader, (table, _), hgnc = (
            _reader(cfg),
            load_gene_table(index),
            _hgnc_at(str(path), (st.st_size, st.st_mtime_ns)),
        )
    return reader, table, hgnc, read_csv(d / "genes.csv"), read_csv(d / "sentences.csv")


@tool(server)
def verify_genes(curation_id: str, grades: str = "A", genes: str = "", offset: int = 0) -> dict[str, Any]:
    """Read a completed curation's A genes in their papers yourself, a page at a time (call again with
    offset=next_offset until it is null). Per gene: the sentence its grade rests on, whole, inside its passage
    (the sentences around it in its paper; the claim is marked), the ids of its other claim sentences (other_claims:
    read_passage opens them), RetiGene's record of the gene (status,
    inheritance per phenotype, named diseases, and the conflict when it lists the gene as recessive only or
    discarded), the corpus' counter-evidence (how many sentences state the gene's inheritance as recessive or
    dominant, naming the gene or in papers whose title names it, with examples), and the curation's own reading
    (curation_reading). `how` (on the first page) says what to decide; after the last page, call
    record_verdicts once with every gene. A gene that already has a verdict is listed as a line (recorded), not
    read again. `grades`: the curation grades to read (default A; A,B also reads the B genes); `genes`:
    comma-separated symbols, to read only those, again if they have a verdict."""
    from . import verify

    cfg = Settings.from_env()
    with _call():
        d = _completed(cfg, curation_id)
        reader, table, hgnc, rows, sentences = _verify_context(cfg, d)
        want = {g.strip().upper() for g in grades.split(",") if g.strip()} or {"A"}
        only = {g.strip().upper() for g in genes.split(",") if g.strip()}
        rows = [r for r in rows if r["grade"].upper() in want and (not only or r["gene"].upper() in only)]
        if not rows:
            raise ValueError(f"curation {curation_id} has no gene graded {', '.join(sorted(want))}"
                             + (f" among {genes}" if only else ""))  # fmt: skip
        kept = verify.read_verdicts(d)
        by_gene: dict[str, list[dict]] = {}
        for s in sentences:
            by_gene.setdefault(s["gene"], []).append(s)
        packets = []
        for r in rows:
            if r["gene"] in kept and r["gene"].upper() not in only:  # read already: a line, not its packet
                packets.append(verify.stub(r, kept[r["gene"]]))
                continue
            records = table.resolve(r["gene"], hgnc)["records"] if table is not None else []
            names = list(dict.fromkeys([r["gene"], *hgnc.names(r["gene"])]))
            packets.append(verify.packet(reader, r, by_gene.get(r["gene"], []), names,
                                         verify.record_line(table, records)))  # fmt: skip
        off = max(0, int(offset))
        if off >= len(packets):
            raise ValueError(f"offset {off} is past the last of {len(packets)} genes")
        how = {"how": verify.HOW} if off == 0 else {}  # read once, on the first page
        got, nxt = verify.page(packets, off, verify.PAGE_CHARS - len(json.dumps(how)))
        verify.mark_shown(d, [g["gene"] for g in got])
        stubs = {"recorded_earlier": verify.STUB_NOTE} if any("recorded" in g for g in got) else {}
        return {"curation_id": curation_id, "total": len(packets), "offset": off, "next_offset": nxt,
                "genes": got, "recorded": {g["gene"]: kept[g["gene"]]["verdict"] for g in got if g["gene"] in kept},
                } | how | stubs  # fmt: skip


@tool(server)
def record_verdicts(curation_id: str, verdicts: list[dict[str, str]]) -> dict[str, Any]:
    """Keep your verdicts on a curation's genes after reading every page of verify_genes: one call, one item
    per gene, {gene, verdict, sentence_id, quote, reason}. verdict: 'confirmed' (the grade stands), 'downgrade_B' or
    'downgrade_N' (never a raise). sentence_id: the corpus sentence your verdict rests on (an id verify_genes,
    search_sentences or read_passage gave); quote: that sentence's words, copied verbatim (checked); reason:
    one sentence. Only a gene verify_genes has shown you takes a verdict. A refused item comes back with why;
    send it again corrected. A later verdict on a gene replaces the earlier one. Returns the final grades: confirmed_A, unverified_A and the genes taken down."""
    from . import verify
    from .curate import read_csv

    cfg = Settings.from_env()
    with _call():
        d = _completed(cfg, curation_id)
        rows = read_csv(d / "genes.csv")
        reader = _reader(cfg)
        ok, refused = verify.check_verdicts(verdicts, {r["gene"]: r["grade"] for r in rows}, reader,
                                            verify.shown_genes(d))  # fmt: skip
        merged = verify.write_verdicts(d, ok) if ok else verify.read_verdicts(d)
        final = verify.final_rows(rows, merged)
        return {"curation_id": curation_id, "accepted": sorted(ok), "refused": refused,
                "final_counts": {g: sum(1 for r in final if r["final_grade"] == g) for g in ("A", "B", "N")},
                **verify.summary(final)}  # fmt: skip


@tool(server)
def evaluate(curation_id: str, reference: str = "") -> dict[str, Any]:
    """Score a curation against a graded reference (default: the curator review of 2026-11-04, confirmed by Dr.
    Chen: 15 A, of them 10 ocular and 5 syndromic, 7 B, 2 N). Returns A recall (all, ocular, syndromic), the B
    genes listed apart (B or not listed, never A), the N genes listed, the A genes outside the reference, the
    pass flags, and the curation's time, calls, tokens and cost; after record_verdicts, the same score of the
    final grades (after_verdicts)."""
    from . import evaluate as ev
    from .curate import read_csv

    cfg = Settings.from_env()
    with _call():
        from . import verify

        d = _completed(cfg, curation_id)
        ref = ev.load_reference(reference)
        rows = read_csv(d / "genes.csv")
        out = ev.score(rows, ref)
        if verdicts := verify.read_verdicts(d):
            final = [r | {"grade": r["final_grade"]} for r in verify.final_rows(rows, verdicts)]
            out["after_verdicts"] = ev.score(final, ref) | {"verdicts": len(verdicts)}
        (d / "evaluation.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
        cur = json.loads((d / "curation.json").read_text(encoding="utf-8"))
        return {"curation_id": curation_id, **out, "curation_total": cur["total"], "models": cur["models"]}


@tool(server)
def write_report(curation_id: str) -> dict[str, Any]:
    """A Markdown report of a curation: the A genes, then the B genes apart, each with its quote, PMID, page and
    paper; the genes the rules regraded; the score when evaluate was called; the run's models, time, calls,
    tokens and cost. Written to report.md in the curation folder."""
    from . import report

    cfg = Settings.from_env()
    with _call():
        path, text = report.write(_completed(cfg, curation_id))
        clipped = len(text) > 12000
        return {"file": str(path), "markdown": text[:12000] + ("\n…(cut; the whole report is in the file)" if clipped else ""),
                "clipped": clipped}  # fmt: skip


@tool(server)
def list_curations() -> dict[str, Any]:
    """Curations in this server's data directory, with their question, state, grades and cost."""
    cfg = Settings.from_env()
    out = []
    for p in sorted(cfg.data_dir.glob("*/request.json")):
        d = p.parent
        st = jobs.read_state(d)
        row = {"curation_id": d.name, "question": json.loads(p.read_text(encoding="utf-8"))["question"],
               "state": st.get("state")}  # fmt: skip
        cur = d / "curation.json"
        if cur.is_file() and (old := _outdated(d)):
            row |= {"state": "OUTDATED", "note": old + RUN_AGAIN}
        elif cur.is_file():
            c = json.loads(cur.read_text(encoding="utf-8"))
            row |= {"grades": c["grades"], "cost_usd": c["total"]["cost_usd"], "seconds": c["total"]["seconds"]}
        out.append(row)
    return {"data_dir": str(cfg.data_dir), "curations": out}


def main():
    run_stdio(server)


if __name__ == "__main__":
    main()
