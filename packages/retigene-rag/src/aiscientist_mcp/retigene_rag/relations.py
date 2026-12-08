"""The gene-mechanism relation table (RCHENLAB/AiScientist #124, #152 item 6): which disease mechanism the
RetiGene papers state for each gene, each edge with the sentences it rests on. Four mechanisms: HI
(haploinsufficiency), DN (dominant negative), GOF (gain of function) and LOF (loss of function).

The table is built once per corpus and kept beside the index (``relations/``), as the RetiGene gene table is;
``find_mechanisms`` and ``get_mechanism_evidence`` read it. The build:

1. *Scan* (no model). Every sentence that names a mechanism in words, filed under the genes it names by the
   curation's own rules (``corpus.scan``: HGNC names, a neighbour's gene only for a sentence that names none,
   no Roman numerals, FH in a paper on factor H; ``merge_spellings``: one group per approved symbol). The HI
   wording is the curation's own (``corpus.DOSAGE_WORDING`` and its phrases).
2. *Reading* (the check model). Each gene's sentences, at most 60 per call, are read twice. For each sentence
   the reader lists every mechanism it states for this gene, with its stance (asserted, hedged, negated), its
   scope (the gene, or one variant), the evidence type, the phenotype and its kind, and the organism. The two
   readings are merged per sentence and mechanism (``merge_readings``): a hedge seen by one reading is a
   hedge, asserted against negated is disputed, a claim one reading missed counts as one reading only.
3. *Edges* (code, no review model). Per gene and mechanism (``edge``): ``stated`` when a sentence that names
   the gene (or stands in a paper whose title names it) asserts it, in both readings, as the paper's finding
   or as background, not a reference entry or a cited title; ``hedged`` when it is only proposed, read once or
   said next to the gene; ``contested`` when sentences say both that it applies and that it does not;
   ``ruled_out`` when the sentences only say that it does not.

    python -m aiscientist_mcp.retigene_rag.relations build --out <index>/relations [--estimate-only]

writes ``gene_mechanism.tsv`` (one row per edge), ``gene_mechanism_evidence.tsv`` (one row per sentence and
mechanism) and ``gene_mechanism.json`` (what it was built from, by which model, at what cost). The table holds
verbatim sentences of the papers, so it is not part of this package: build it, or copy a build, beside the
index.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__, grading
from . import corpus as C
from . import model as M

MECHANISMS = {
    "HI": "haploinsufficiency",
    "DN": "dominant negative",
    "GOF": "gain of function",
    "LOF": "loss of function",
}
# Words a caller may use for a mechanism (letters only, lower case).
MECHANISM_WORDS = {
    "hi": "HI", "haploinsufficiency": "HI", "haploinsufficient": "HI", "dosage": "HI",
    "dn": "DN", "dominantnegative": "DN", "antimorph": "DN", "antimorphic": "DN",
    "gof": "GOF", "gainoffunction": "GOF", "toxicgainoffunction": "GOF", "neomorph": "GOF", "hypermorph": "GOF",
    "lof": "LOF", "lossoffunction": "LOF", "null": "LOF", "amorph": "LOF", "hypomorph": "LOF",
}  # fmt: skip
# The wording the scan reads for each mechanism besides HI's (the curation's own dosage wording and phrases).
WORDING = {
    "DN": r"dominant[\s-]*negative|antimorph\w*",
    "GOF": r"gain[\s-]+(?:of|in)[\s-]+(?:\w+[\s-]+)?function|toxic[\s-]+gain|neomorph\w*|hypermorph\w*|"
    r"constitutive(?:ly)?[\s-]+activ\w*",
    "LOF": r"loss[\s-]+of[\s-]+(?:\w+[\s-]+)?function|\bnull[\s-]+(?:allele|mutation|mutant|variant)s?\b|"
    r"\bamorph(?:ic|s)?\b|hypomorph\w*|\blof\b",
}
STANCES = ("asserted", "hedged", "negated")
SCOPES = ("gene", "variant")
ORGANISMS = ("human", "model", "none")
SUPPORT = ("stated", "hedged", "contested", "ruled_out")
EVIDENCE = frozenset({"primary_finding", "background_statement"})
RULES_REVISION = 1
MAX_SENTENCES_PER_CALL = grading.MAX_SENTENCES_PER_CALL
TABLE = "gene_mechanism.tsv"
EVIDENCE_TABLE = "gene_mechanism_evidence.tsv"
RECORD = "gene_mechanism.json"
EDGE_COLUMNS = ("gene", "mechanism", "support", "eye", "human", "papers", "sentences", "stated", "hedged",
                "against", "best_sentence_id", "best_pmid", "best_page", "best_quote")  # fmt: skip
EVIDENCE_COLUMNS = ("gene", "mechanism", "stance", "readings", "counts_as", "scope", "evidence_type", "phenotype",
                    "phenotype_kind", "organism", "gene_named", "sentence_id", "pmid", "page", "sentence",
                    "title")  # fmt: skip

READ_SYSTEM = """You are a careful curator of inherited eye disease genetics. You judge ONLY from the text given; never use prior knowledge about the gene.

You are given ONE GENE and every sentence from a corpus of papers that names it (or names it next door) together with words for a disease mechanism. Each sentence is numbered, with its paper (PMID, page, title) and the sentence before and after it as CONTEXT. For each numbered sentence, list every disease mechanism the sentence states for THIS GENE.

MECHANISMS:
- "HI" haploinsufficiency: one working copy is not enough; heterozygous loss of function, loss of one copy or reduced dosage of the gene causes the disease.
- "DN" dominant negative: the mutant product interferes with the normal product (antimorph).
- "GOF" gain of function: the mutant product has a new, increased or toxic activity (toxic gain of function, constitutive activation, neomorph, hypermorph).
- "LOF" loss of function: the disease arises because the gene's product is lost or reduced (null, amorphic or hypomorphic alleles, biallelic loss, absent or non-functional protein), where the sentence does not say that one copy is not enough (that is HI).

A claim is a statement that the mechanism is how THIS GENE (its mutations, alleles, variants or product) causes a disease or phenotype, in patients or in a model organism, or that it is not. Record nothing when the words only name a class of variants or a filter ("loss-of-function variants were excluded", "LoF variants in 40 genes", "predicted null alleles"), when the mechanism belongs to another gene, a chromosomal region or a protein complex, or when the sentence only lists possible mechanisms without applying one to this gene. Use the CONTEXT only to see which gene and disease the sentence is about, never to add a claim the sentence itself does not make.

FIELDS, per claim:
- "mechanism": "HI" | "DN" | "GOF" | "LOF".
- "stance": "asserted" (stated as fact, as the authors' conclusion or as known: "is caused by", "acts through", "has been shown", "we show") | "hedged" (may, might, could, likely, probably, suggests, proposed, hypothesised, consistent with, cannot be excluded, remains to be shown, one of several possibilities, a hypothesis being tested) | "negated" (the sentence says the mechanism does NOT apply to this gene's disease, or rules it out).
- "scope": "gene" (the gene's disease or its mutations in general) | "variant" (one named variant or allele of this gene, or one kind of its variants).
- "evidence_type": "primary_finding" (this paper's own result or conclusion) | "background_statement" (the authors restate known work, with or without a citation) | "cited_title" (the sentence is or contains the title of a cited paper) | "reference_entry" (a reference-list entry: author list, journal, volume).
- "phenotype": the disease or phenotype the claim is about, as written, or null. When the sentence says only "the disease", take it from the CONTEXT or the paper's title.
- "phenotype_kind": "retinal" (retina, macula, RPE, photoreceptors, retinal vessels: RP, LCA, macular or cone-rod dystrophy, FEVR) | "other_ocular" (another eye disease: aniridia, microphthalmia, coloboma, optic atrophy, glaucoma, cataract) | "syndromic_with_eye" (a syndrome in which an eye disease named in the sentence or CONTEXT is a feature) | "syndromic_eye_minor" (a syndrome whose only eye findings are minor or dysmorphic) | "non_ocular" (no eye finding) | "animal_or_cell_only" (only in a model organism or cells) | "unclear".
- "organism": "human" (patients, families, human genetics) | "model" (an animal, cells or an assay only) | "none" (neither is said).

Return ONLY JSON: {"items":[{"sentence": <number>, "claims": [{"mechanism": ..., "stance": ..., "scope": ..., "evidence_type": ..., "phenotype": ..., "phenotype_kind": ..., "organism": ...}, ...]}, ...]}
One item for EVERY numbered sentence, in order; "claims": [] when the sentence states no mechanism for THIS GENE."""


def mechanism(value: Any) -> str:
    """A mechanism as a caller may write it ('dominant-negative', 'GoF', 'haploinsufficiency') -> HI | DN | GOF | LOF."""
    key = re.sub(r"[^a-z]", "", str(value or "").lower())
    got = key.upper() if key.upper() in MECHANISMS else MECHANISM_WORDS.get(key)
    if not got:
        raise ValueError(f"mechanism {value!r} is not one of HI (haploinsufficiency), DN (dominant negative), "
                         "GOF (gain of function), LOF (loss of function)")  # fmt: skip
    return got


def terms() -> list[C.Term]:
    """What the scan reads, each term named by its mechanism: HI's floor (the curation's dosage wording and
    phrases), then the wording of DN, GOF and LOF."""
    out = [C.Term(f"HI: {t.text}", t.kind, t.pattern, source="HI") for t in C.floor_terms()]
    out += [C.Term(f"{k}: wording", "pattern", rx, source=k) for k, rx in WORDING.items()]
    return out


def rules_digest() -> str:
    parts = [str(RULES_REVISION), READ_SYSTEM, C.DOSAGE_WORDING.pattern, *C.DOSAGE_PHRASES, *WORDING.values(),
             f"scan {C.SCAN_REVISION}", ",".join(EDGE_COLUMNS), ",".join(EVIDENCE_COLUMNS)]  # fmt: skip
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]


# ---- the scan ---------------------------------------------------------------------------------------


def find(loaded, only: list[str] | None = None) -> tuple[dict[str, list[C.SentenceHit]], dict]:
    """``(approved symbol -> its sentences, what the scan found)``. ``only``: these genes alone (a trial)."""
    ts = terms()
    hits = C.scan(loaded.sentences, ts, loaded.text_index, loaded.known, loaded.hgnc)
    groups = C.group_by_gene(hits)
    merged, status = C.merge_spellings(groups, loaded.hgnc)
    if only:
        want = {loaded.hgnc.norm(g)[0] or g for g in only}
        merged = {g: h for g, h in merged.items() if g in want}
    by_mech: dict[str, set[str]] = {k: set() for k in MECHANISMS}
    for h in hits:
        for t in h.terms:
            by_mech[t.split(":", 1)[0]].add(h.sid)
    found = {"sentences": len(hits), "papers": len({h.pmid for h in hits}),
             "sentences_by_wording": {k: len(v) for k, v in by_mech.items()},
             "genes": len(merged), "gene_sentences": sum(len(v) for v in merged.values()),
             "sentences_without_gene": len(groups.get("", [])),
             "skipped_names": sum(1 for s in status.values() if s in ("unknown", "missing") or
                                  s.startswith("ambiguous"))}  # fmt: skip
    return merged, found


# ---- the reading ------------------------------------------------------------------------------------


def _pick(value: Any, allowed, default: str) -> str:
    v = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return v if v in allowed else default


def parse_reading(text: str, n_sentences: int) -> dict[int, dict[str, dict]] | None:
    """``sentence number -> mechanism -> claim`` of one reading, every field in its closed vocabulary (an
    unknown value becomes the cautious one: hedged, variant, reference entry, unclear, none). None when the
    reply is not the JSON asked for. Two claims of one mechanism in one sentence are one: asserted when
    either asserts it, else hedged when either hedges it."""
    data = C.json_object(text)
    if not data or not isinstance(data.get("items"), list):
        return None
    out: dict[int, dict[str, dict]] = {}
    for it in data["items"]:
        if not isinstance(it, dict):
            continue
        try:
            n = int(it.get("sentence"))
        except (TypeError, ValueError):
            continue
        if not 1 <= n <= n_sentences or n in out:
            continue
        got: dict[str, dict] = {}
        for c in it.get("claims") or []:
            if not isinstance(c, dict):
                continue
            try:
                mech = mechanism(c.get("mechanism"))
            except ValueError:
                continue
            claim = {
                "stance": _pick(c.get("stance"), STANCES, "hedged"),
                "scope": _pick(c.get("scope"), SCOPES, "variant"),
                "evidence_type": _pick(c.get("evidence_type"), grading.EVIDENCE_TYPES, "reference_entry"),
                "phenotype": (str(c.get("phenotype")).strip() or None) if c.get("phenotype") else None,
                "phenotype_kind": _pick(c.get("phenotype_kind"), grading.PHENOTYPE_KINDS, "unclear"),
                "organism": _pick(c.get("organism"), ORGANISMS, "none"),
            }
            if mech in got:
                stances = {got[mech]["stance"], claim["stance"]}
                got[mech]["stance"] = next(s for s in STANCES if s in stances)
            else:
                got[mech] = claim
        out[n] = got
    return out


def read_messages(gene: str, hits: list[C.SentenceHit], titles: Any = ()) -> list[dict[str, str]]:
    return grading.gene_check_messages(gene, hits, system=READ_SYSTEM, titles=titles)


def read_once(gene: str, hits: list[C.SentenceHit], call: M.Complete, titles: Any = (),
              retries: int = 1) -> tuple[dict[int, dict[str, dict]], set[int], str]:  # fmt: skip
    """One reading of a gene's sentences: ``(number -> mechanism -> claim, numbers not read, error)``."""
    out: dict[int, dict[str, dict]] = {}
    unread: set[int] = set()
    errors = []
    for rng in grading._batches(len(hits), MAX_SENTENCES_PER_CALL):
        part = hits[rng.start : rng.stop]
        if not part:
            continue
        got = None
        for _ in range(1 + retries):
            got = parse_reading(call(read_messages(gene, part, titles)), len(part))
            if got is not None:
                break
        if got is None:
            unread |= {rng.start + k for k in range(1, len(part) + 1)}
            errors.append(f"sentences {rng.start + 1}-{rng.stop}: reply was not the JSON asked for")
            continue
        for k in range(1, len(part) + 1):
            if k in got:
                out[rng.start + k] = got[k]
            else:
                unread.add(rng.start + k)
    return out, unread, "; ".join(errors)


def _merge_one(a: dict | None, b: dict | None, h: C.SentenceHit) -> dict:
    """One sentence's claim of one mechanism from two readings (either may be None: not seen)."""
    if a is None or b is None:
        c = dict(a or b)
        c["readings"] = 1
        return c
    s = {a["stance"], b["stance"]}
    stance = a["stance"] if len(s) == 1 else ("disputed" if "negated" in s else "hedged")
    c = dict(a)
    c.update(stance=stance, readings=2)
    if a["evidence_type"] not in EVIDENCE and b["evidence_type"] in EVIDENCE:
        c["evidence_type"] = b["evidence_type"]
    if a["scope"] != b["scope"]:
        c["scope"] = "variant"
    if a["organism"] != b["organism"]:
        c["organism"] = (
            b["organism"] if a["organism"] == "none" else a["organism"] if b["organism"] == "none" else "mixed"
        )
    eye_a, eye_b = a["phenotype_kind"] in grading.EYE_KINDS, b["phenotype_kind"] in grading.EYE_KINDS
    if eye_a != eye_b:
        named = grading.syndrome_eye_named(h.text, h.prev + " " + h.next)
        c["phenotype_kind"] = (a["phenotype_kind"] if eye_a else b["phenotype_kind"]) if named else "unclear"
    c["phenotype"] = a.get("phenotype") or b.get("phenotype")
    return c


def merge_readings(readings: list[tuple[dict[int, dict[str, dict]], set[int]]], hits: list[C.SentenceHit]
                   ) -> dict[int, dict[str, dict]]:  # fmt: skip
    """The readings of one gene merged per sentence and mechanism. A sentence one reading could not read
    takes the other reading's claims as read once."""
    first, unread1 = readings[0]
    if len(readings) == 1:
        return {n: {m: c | {"readings": 1} for m, c in ms.items()} for n, ms in first.items()}
    second, unread2 = readings[1]
    out: dict[int, dict[str, dict]] = {}
    for n in range(1, len(hits) + 1):
        a = None if n in unread1 else first.get(n, {})
        b = None if n in unread2 else second.get(n, {})
        if a is None and b is None:
            continue
        mechs = set(a or {}) | set(b or {})
        if a is None or b is None:
            out[n] = {m: dict((a or b)[m]) | {"readings": 1} for m in mechs}
            continue
        out[n] = {m: _merge_one(a.get(m), b.get(m), hits[n - 1]) for m in mechs}
    return out


def counts_as(c: dict, gene_named: bool, cite_like: bool) -> str:
    """What one sentence's claim does for its edge: ``stated``, ``hedged``, ``against``, or ``none`` (a
    reference entry or a cited title, or a negation read once)."""
    if cite_like or c["evidence_type"] not in EVIDENCE:
        return "none"
    if c["stance"] == "negated":
        return "against" if c["readings"] == 2 else "none"
    if c["stance"] == "asserted" and c["readings"] == 2 and gene_named:
        return "stated"
    return "hedged"


def evidence_rows(gene: str, hits: list[C.SentenceHit], merged: dict[int, dict[str, dict]], *, named: set[str],
                  titles: dict[str, str], is_ref) -> list[dict]:  # fmt: skip
    rows = []
    for n, mechs in sorted(merged.items()):
        h = hits[n - 1]
        g_named = grading.names_gene(gene, h, named, titles.get(h.pmid, ""))
        cite = is_ref(h.text, h.prev, h.next)
        for m in sorted(mechs, key=list(MECHANISMS).index):
            c = mechs[m]
            rows.append({"gene": gene, "mechanism": m, "stance": c["stance"], "readings": c["readings"],
                         "counts_as": counts_as(c, g_named, cite), "scope": c["scope"],
                         "evidence_type": "reference_entry" if cite else c["evidence_type"],
                         "phenotype": c.get("phenotype") or "", "phenotype_kind": c["phenotype_kind"],
                         "organism": c["organism"], "gene_named": g_named, "sentence_id": h.sid, "pmid": h.pmid,
                         "page": h.page, "sentence": h.text, "title": titles.get(h.pmid, "")})  # fmt: skip
    return rows


def _best(rows: list[dict]) -> dict | None:
    pos = [r for r in rows if r["counts_as"] in ("stated", "hedged")]
    order = {"stated": 0, "hedged": 1}
    return min(pos, key=lambda r: (order[r["counts_as"]], r["evidence_type"] != "primary_finding",
                                   r["organism"] != "human", r["phenotype_kind"] not in grading.EYE_KINDS,
                                   r["scope"] != "gene", -len(r["sentence"])), default=None)  # fmt: skip


def edge(gene: str, mech: str, rows: list[dict]) -> dict | None:
    """One gene's edge for one mechanism from its evidence rows, or None when no sentence counts."""
    n = {k: sum(1 for r in rows if r["counts_as"] == k) for k in ("stated", "hedged", "against")}
    if not any(n.values()):
        return None
    if n["against"] and (n["stated"] or n["hedged"]):
        support = "contested"
    elif n["against"]:
        support = "ruled_out"
    else:
        support = "stated" if n["stated"] else "hedged"
    pos = [r for r in rows if r["counts_as"] in ("stated", "hedged")]
    best = _best(rows) or next(r for r in rows if r["counts_as"] == "against")
    return {"gene": gene, "mechanism": mech, "support": support,
            "eye": any(r["phenotype_kind"] in grading.EYE_KINDS for r in pos),
            "human": any(r["organism"] == "human" for r in pos),
            "papers": len({r["pmid"] for r in rows if r["counts_as"] != "none"}),
            "sentences": sum(n.values()), **n,
            "best_sentence_id": best["sentence_id"], "best_pmid": best["pmid"], "best_page": best["page"],
            "best_quote": best["sentence"]}  # fmt: skip


def read_gene(gene: str, hits: list[C.SentenceHit], call: M.Complete, *, passes: int, named: set[str],
              titles: dict[str, str], is_ref) -> tuple[list[dict], list[dict], str]:  # fmt: skip
    """``(edges, evidence rows, error)`` for one gene."""
    readings, errors = [], []
    for _ in range(max(1, passes)):
        got, unread, err = read_once(gene, hits, call, titles)
        readings.append((got, unread))
        if err:
            errors.append(err)
    merged = merge_readings(readings[:2], hits)
    rows = evidence_rows(gene, hits, merged, named=named, titles=titles, is_ref=is_ref)
    edges = [e for m in MECHANISMS if (e := edge(gene, m, [r for r in rows if r["mechanism"] == m]))]
    return edges, rows, "; ".join(dict.fromkeys(errors))


# ---- the build --------------------------------------------------------------------------------------


OUT_PER_SENTENCE = (120, 260)  # output tokens per sentence and reading, low-high (no quote is copied back)


def estimate(groups: dict[str, list[C.SentenceHit]], titles: dict, models: dict, workers: int) -> dict:
    """Calls, tokens, cost and minutes of reading ``groups``, before any call, as a low-high range."""
    passes = int(models["check_passes"])
    calls = user = sentences = 0
    for gene, hits in groups.items():
        for b in range(0, len(hits), MAX_SENTENCES_PER_CALL):
            user += len(read_messages(gene, hits[b : b + MAX_SENTENCES_PER_CALL], titles)[1]["content"])
            calls += 1
        sentences += len(hits)
    sys_tokens = len(READ_SYSTEM) / 2.3
    p_in, p_out = M.price(models["check_model"])
    n = calls * passes
    rows = []
    for out, secs in zip(OUT_PER_SENTENCE, (3.0, 6.0), strict=True):
        tin, cached, tout = user * passes / 2.3, n * sys_tokens, sentences * passes * out
        rows.append({"calls": n, "input_tokens": round(tin + cached), "output_tokens": round(tout),
                     "cost_usd": round((tin * p_in + cached * p_in * 0.1 + tout * p_out) / 1e6, 3),
                     "minutes": round((n * secs / max(1, workers) + 60) / 60, 1)})  # fmt: skip
    return {"genes": len(groups), "gene_sentences": sentences} | {k: [rows[0][k], rows[1][k]] for k in rows[0]}


def build_id(models: dict, fingerprint: str, only: list[str] | None = None) -> str:
    """The name of a build: the same rules, models, corpus and genes give the same name."""
    key = json.dumps([rules_digest(), RULES_REVISION, models, fingerprint, sorted(only or [])], sort_keys=True)
    return "mech-" + hashlib.sha256(key.encode()).hexdigest()[:12]


class CostCap(RuntimeError):
    pass


def build(out_dir: Path, index, *, models: dict, cache_dir: Path | None, workers: int = 16,
          estimate_only: bool = False, max_cost_usd: float = 10.0, only: list[str] | None = None,
          loaded=None, log=lambda s: print(s, file=sys.stderr, flush=True)) -> dict:  # fmt: skip
    """Build the table into ``out_dir`` (or, with ``estimate_only``, say what it would cost). Refuses when the
    estimate's high end is above ``max_cost_usd``, and stops when the calls made pass it."""
    from .curate import Loaded

    t0 = time.time()
    loaded = loaded or Loaded(index)
    groups, found = find(loaded, only)
    est = estimate(groups, loaded.titles, models, workers)
    head = {"server_version": __version__, "rules": rules_digest(), "rules_revision": RULES_REVISION,
            "index": index.version(), "models": models, "found": found, "estimate": est}  # fmt: skip
    if estimate_only:
        return head
    if est["cost_usd"][1] > max_cost_usd:
        raise CostCap(f"the estimate is up to ${est['cost_usd'][1]:.2f}, above the cap of ${max_cost_usd:.2f}")
    meter, cache = M.Meter(), M.ReplyCache(cache_dir)
    model_call = M.complete(models["provider"], models["check_model"], effort=models["effort"], meter=meter,
                            cache=cache)  # fmt: skip
    lock = threading.Lock()

    fatal: list[Exception] = []  # the first error that ends the build: no later call is made

    def call(messages):
        if fatal:
            raise fatal[0]
        with lock:
            spent = meter.report()["total"]["cost_usd"]
        if spent > max_cost_usd:
            raise CostCap(f"stopped at ${spent:.2f}, above the cap of ${max_cost_usd:.2f}")
        return model_call(messages)

    is_ref = grading._is_reference_entry(loaded.titles)
    edges: list[dict] = []
    evidence: list[dict] = []
    errors: dict[str, str] = {}
    todo = sorted(groups)
    done = 0

    def one(gene: str):
        hits = groups[gene]
        named = {h.sid for h in hits if any(loaded.hgnc.norm(g)[0] == gene for g in h.genes)}
        return read_gene(gene, hits, call, passes=int(models["check_passes"]), named=named,
                         titles=loaded.titles, is_ref=is_ref)  # fmt: skip

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(todo) or 1))) as pool:
        futures = {pool.submit(one, g): g for g in todo}
        for f in as_completed(futures):
            g = futures[f]
            try:
                e, rows, err = f.result()
            except Exception as exc:  # the cap, the platform stopped answering, or a model error
                if not fatal:
                    fatal.append(exc)
                    for other in futures:
                        other.cancel()
                continue
            edges += e
            evidence += rows
            if err:
                errors[g] = err
            done += 1
            if done % 50 == 0:
                log(f"[relations] {done}/{len(todo)} genes, ${meter.report()['total']['cost_usd']:.2f}")
    if fatal:
        spent = meter.report()["total"]["cost_usd"]
        exc = fatal[0]
        kind = type(exc) if isinstance(exc, (CostCap, M.RelayStopped)) else RuntimeError
        raise kind(f"{exc} (after {done} of {len(todo)} genes and ${spent:.2f}; no table was written: the "
                        "replies read so far are kept, so building again goes on from there)") from exc  # fmt: skip
    order = list(MECHANISMS)
    edges.sort(key=lambda e: (order.index(e["mechanism"]), SUPPORT.index(e["support"]), e["gene"]))
    evidence.sort(key=lambda r: (r["gene"], order.index(r["mechanism"]), r["sentence_id"]))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write(out_dir / TABLE, edges, EDGE_COLUMNS)
    _write(out_dir / EVIDENCE_TABLE, evidence, EVIDENCE_COLUMNS)
    usage = meter.report()
    summary = {m: {s: sum(1 for e in edges if e["mechanism"] == m and e["support"] == s) for s in SUPPORT}
               for m in MECHANISMS}  # fmt: skip
    record = head | {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "edges": len(edges),
        "genes_with_edges": len({e["gene"] for e in edges}),
        "edges_by_mechanism": summary,
        "unread": errors,
        "usage": usage["by_model"],
        "total": usage["total"] | {"seconds": round(time.time() - t0, 1)},
    }
    (out_dir / RECORD).write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return record


def _write(path: Path, rows: list[dict], columns) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(columns), delimiter="\t", extrasaction="ignore",
                           lineterminator="\n")  # fmt: skip
        w.writeheader()
        for r in rows:
            w.writerow({k: (" ".join(str(v).split()) if isinstance(v, str) else v) for k, v in r.items()})
    tmp.replace(path)


# ---- reading a built table ----------------------------------------------------------------------------


def _bool(v: Any) -> bool:
    return str(v).strip().lower() == "true"


@dataclass(frozen=True)
class MechanismTable:
    """A built table: its edges, its evidence rows (by gene) and its build record."""

    folder: str
    record: dict
    edges: tuple[dict, ...]
    evidence: dict[str, tuple[dict, ...]]

    @classmethod
    def load(cls, folder: Path) -> MechanismTable:
        folder = Path(folder)
        missing = [n for n in (TABLE, EVIDENCE_TABLE) if not (folder / n).is_file()]
        if missing:
            raise ValueError(f"no gene-mechanism table in {folder} (missing {', '.join(missing)})")
        try:
            record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = {}
        edges = []
        for r in _read(folder / TABLE):
            for k in ("eye", "human"):
                r[k] = _bool(r[k])
            for k in ("papers", "sentences", "stated", "hedged", "against"):
                r[k] = int(r[k] or 0)
            edges.append(r)
        evidence: dict[str, list[dict]] = {}
        for r in _read(folder / EVIDENCE_TABLE):
            r["gene_named"] = _bool(r["gene_named"])
            evidence.setdefault(r["gene"], []).append(r)
        return cls(str(folder), record, tuple(edges), {g: tuple(v) for g, v in evidence.items()})

    def about(self) -> dict:
        """What the answer says about the table: its build, corpus, model and size."""
        r = self.record
        models = r.get("models") or {}
        return {"table": "gene-mechanism (RetiGene corpus)", "built_at": r.get("built_at", ""),
                "server_version": r.get("server_version", ""), "rules_revision": r.get("rules_revision", ""),
                "corpus": (r.get("index") or {}).get("version") or (r.get("index") or {}).get("fingerprint", ""),
                "model": models.get("check_model", ""), "readings": models.get("check_passes", ""),
                "edges": len(self.edges), "genes": len({e["gene"] for e in self.edges})}  # fmt: skip

    def genes(self) -> set[str]:
        return {e["gene"] for e in self.edges}


def _read(path: Path) -> list[dict]:
    csv.field_size_limit(10**7)
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


# ---- the command --------------------------------------------------------------------------------------


def main(argv=None):
    from .settings import Settings

    ap = argparse.ArgumentParser(description="Build the gene-mechanism relation table from the RetiGene corpus.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", type=Path, help="the folder to write (default: the index's relations/)")
    b.add_argument("--estimate-only", action="store_true")
    b.add_argument("--max-cost-usd", type=float, default=10.0)
    b.add_argument("--genes", default="", help="comma-separated symbols: build for these genes only (a trial)")
    a = ap.parse_args(argv)
    cfg = Settings.from_env()
    index = cfg.index.check()
    only = [g.strip() for g in a.genes.split(",") if g.strip()]
    out = a.out or index.relations
    got = build(out, index, models=cfg.models(), cache_dir=cfg.cache_dir, workers=cfg.workers,
                estimate_only=a.estimate_only, max_cost_usd=a.max_cost_usd, only=only)  # fmt: skip
    if a.estimate_only:
        print(json.dumps(got, indent=1))
    else:
        keep = ("edges", "genes_with_edges", "edges_by_mechanism", "total", "unread")
        print(json.dumps({k: got[k] for k in keep} | {"out": str(out)}, indent=1))


if __name__ == "__main__":
    main()
