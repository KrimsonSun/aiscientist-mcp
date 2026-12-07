"""The agent's own reading of a curation's A genes in their papers (``verify_genes``, ``record_verdicts``).

The curation reads each A once more inside its passage (``source_check``), with the model that graded it.
The agent that asked for the curation read no passage at all: it restated ``get_genes``. Here the agent
gets, per gene, what it needs to judge the grade itself:

- the sentence the grade rests on, whole, inside its passage (the sentences around it in its paper, cut at
  240 characters), and the ids of its other claim sentences, which ``read_passage`` opens;
- RetiGene's record of the gene (status, inheritance per phenotype, named diseases);
- the corpus' counter-evidence: recessive and dominant statements of the gene's inheritance, in sentences
  naming it and in papers whose title names it, counted and sampled (``SourceReader.inheritance``).

Its verdicts are kept beside the curation (``verdicts.json``), each with the sentence it rests on, checked
verbatim against the corpus, and only for a gene ``verify_genes`` has shown it: in a test run Claude Haiku read
three of six pages and confirmed the seven genes it had not read from ``get_genes``' quotes. ``get_genes``, ``evaluate`` and ``write_report`` then give each gene's grade
after the agent's reading (``final_grade``); an A gene with no verdict is ``unverified``. A verdict never
raises a grade.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .corpus import nz
from .source_check import KINDS, SourceReader, pick_claims

FILE = "verdicts.json"
VERDICTS = {"confirmed": "", "downgrade_B": "B", "downgrade_N": "N"}  # verdict -> the grade it sets
ORDER = {"A": 0, "B": 1, "N": 2, "unresolved": 3}
# A page (its genes, and `how` on the first) stays under the AiScientist bridge's 12,000-character transport,
# measured as the bridge measures it (JSON with non-ASCII characters escaped: "ﬁ" is six characters there), so
# 15 A genes take about six pages. Measured unescaped, a page of 10,700 characters went over the transport,
# its last gene was left out and shown again on the next page: seven pages on staging.
PAGE_CHARS = 11_000
CLAIMS = 1  # claim sentences shown inside their passage per gene (the one the grade quotes first)
OTHER_CLAIMS = 3  # further claim sentences named by id, one per paper first
BEFORE = AFTER = 2  # sentences of the same paper shown around a claim (read_passage shows more)
EXAMPLES = 2  # counter-evidence sentences shown per kind
MAX_CHARS = 240  # of one shown sentence around a claim, and of a counter-evidence example
MAX_CLAIM = 1_200  # of the claim sentence itself: shown whole, so the words the grade rests on are never cut
MAX_READING = 300  # of the curation's own reading
MAX_REASON = 600
MAX_VERDICTS = 200

HOW = (
    "Read every page (call again with offset=next_offset until it is null). For each gene read its claim "
    "inside its passage (other_claims: more claim sentences, read_passage opens them), its RetiGene record and "
    "the counter-evidence (sentences with recessive wording: autosomal recessive, biallelic, homozygous, "
    "compound heterozygous; with dominant wording: autosomal dominant, dominant, de novo; naming the gene, or "
    "in papers whose title names it), then decide: 'confirmed' when at "
    "least one claim, read in its passage, is the authors' plain statement that loss of ONE copy of THIS gene "
    "causes a human eye disease, or a syndrome with an eye disease (an eye finding among the syndrome's "
    "features counts), and nothing shown undoes it: one plain claim is enough, and a hedge in another sentence "
    "does not undo it; 'downgrade_B' when every claim is hedged ('is believed', 'may', 'suggests'), or a claim "
    "is undone by its passage (both alleles needed, carriers with at most a subclinical or debated finding, no "
    "dominant case expected), by a recessive statement of the SAME disease, or by a RetiGene record that lists "
    "the gene as recessive only or discarded; "
    "'downgrade_N' when no claim is the authors' statement about this gene (a cited title or reference entry, "
    "another gene, a deletion of a region, a cell or animal model, a non-eye disease). Not undoing a claim: a "
    "recessive form of the same gene with another disease name; carriers without the disease in a family where "
    "other carriers have it (incomplete or variable penetrance is common in haploinsufficiency). You may search "
    "further (search_sentences, read_passage) before deciding. Read every page first, then call "
    "record_verdicts ONCE with every gene: gene, verdict, the sentence_id the verdict rests on, that "
    "sentence's words copied verbatim as quote, and a one-sentence reason. It keeps earlier verdicts: a gene "
    "that already has one is listed on these pages as a line (recorded), not read again; genes=<symbol> "
    "reads it again. Answer from get_genes after that."
)
STUB_NOTE = ("A gene with a recorded verdict is listed as a line, not read again: call verify_genes with "
             "genes=<symbol> to read it again.")  # fmt: skip


def _clip(text: str, limit: int = MAX_CHARS) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[: limit - 1] + "…"


def _kept(d: Path) -> dict[str, Any]:
    try:
        data = json.loads((Path(d) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _keep(d: Path, data: dict[str, Any]) -> None:
    tmp = Path(d) / f"{FILE}.{os.getpid()}.{time.time_ns()}.tmp"
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(Path(d) / FILE)


def read_verdicts(d: Path) -> dict[str, dict[str, Any]]:
    """The verdicts kept for the curation in ``d``, by gene ({} when none)."""
    return _kept(d).get("verdicts", {})


def shown_genes(d: Path) -> set[str]:
    """The genes ``verify_genes`` has shown for the curation in ``d``."""
    return set(_kept(d).get("shown", []))


def mark_shown(d: Path, genes: list[str]) -> None:
    """Note that ``verify_genes`` has shown ``genes``: only those take a verdict."""
    data = _kept(d)
    if set(genes) - set(data.get("shown", [])):
        _keep(d, data | {"shown": sorted(set(data.get("shown", [])) | set(genes))})


def final_rows(rows: list[dict[str, Any]], verdicts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The gene rows with ``verified`` (the agent's verdict, ``unverified`` for an A gene without one, else
    '') and ``final_grade`` (the grade after it), the final A genes first."""
    out = []
    for r in rows:
        v = verdicts.get(r["gene"])
        final = (VERDICTS.get(v["verdict"]) or r["grade"]) if v else r["grade"]
        verified = v["verdict"] if v else ("unverified" if r["grade"] == "A" else "")
        out.append(r | {"verified": verified, "final_grade": final} | ({"verdict_reason": v["reason"]} if v else {}))
    return sorted(out, key=lambda r: (ORDER.get(r["final_grade"], 4), r["verified"] == "unverified"))


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """What the agent's reading changed: the final A genes it confirmed, those it did not read, and the
    genes it took down, with their new grade."""
    return {
        "confirmed_A": [r["gene"] for r in rows if r["final_grade"] == "A" and r["verified"] == "confirmed"],
        "unverified_A": [r["gene"] for r in rows if r["verified"] == "unverified"],
        "downgraded": {
            r["gene"]: f"{r['grade']} -> {r['final_grade']}" for r in rows if r["final_grade"] != r["grade"]
        },
    }


def record_line(table, records) -> dict[str, Any]:
    """RetiGene's record of a gene, short: status, inheritance per phenotype, named diseases, and the
    misfit with a dosage claim ('conflict')."""
    if table is None:
        return {"retigene": "no gene table on this server"}
    if not records:
        return {"retigene": f"not listed in RetiGene v{table.version}"}
    rows = []
    for r in records:
        line = r.line()
        dis = [f"{d['disease']} ({d['inheritance']})" if d.get("inheritance") else d["disease"]
               for d in r.diseases if d.get("source") == "OMIM"][:4]  # fmt: skip
        rows.append({k: v for k, v in {"gene": line["gene"], "status": line["status"],
                                       "inheritance": line["inheritance"], "phenotypes": line["phenotypes"],
                                       "diseases": "; ".join(dis)}.items() if v})  # fmt: skip
    out = {"retigene": f"RetiGene v{table.version}", "records": rows}
    conflict = table.dosage_conflict(records)
    return out | ({"conflict": conflict} if conflict else {})


def packet(reader: SourceReader, row: dict[str, Any], sentences: list[dict[str, Any]], names: list[str],
           record: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """What the agent reads for one curated gene: its claim inside its passage (the one the grade quotes
    first), the ids of its other claims, its RetiGene record and the corpus' counter-evidence."""
    gene = row["gene"]
    lead = str(row.get("sentence_id") or "")
    meeting = sorted((s | {"meets_a": True} for s in sentences if str(s.get("meets_a")) == "True"),
                     key=lambda s: str(s.get("sentence_id")) != lead)  # fmt: skip
    ordered = pick_claims(meeting, len(meeting))
    claims = ordered[:CLAIMS]
    others = [{"id": str(c.get("sentence_id") or ""), "pmid": str(c.get("pmid") or "")}
              for c in ordered[CLAIMS : CLAIMS + OTHER_CLAIMS]]  # fmt: skip
    if not claims and lead:  # a B gene, or an A from before meets_a was kept
        claims = [{"sentence_id": row["sentence_id"], "pmid": row.get("pmid"), "page": row.get("page"),
                   "phenotype": row.get("phenotype"), "quote": row.get("quote")}]  # fmt: skip
    shown = []
    for c in claims:
        sid = str(c.get("sentence_id") or "")
        passage = reader.passage(sid, BEFORE, AFTER) or [(sid, str(c.get("quote") or ""))]
        title = reader.titles.get(str(c.get("pmid")), "")
        shown.append({"pmid": str(c.get("pmid") or ""), "page": str(c.get("page") or ""), "title": _clip(title, 160),
                      "phenotype_as_read": c.get("phenotype") or "",
                      "passage": [{"id": s, "text": _clip(t, MAX_CLAIM if s == sid else MAX_CHARS)}
                                  | ({"claim": True} if s == sid else {}) for s, t in passage]})  # fmt: skip
    inh = reader.inheritance(names, prefer={c["pmid"] for c in shown}, limit=EXAMPLES)
    counter = {}
    for kind, _, _ in KINDS:
        got = inh.get(kind) or {"sentences": 0, "papers": 0, "in_papers_on_gene": 0, "examples": []}
        counter[kind] = {"sentences_naming_gene": got["sentences"], "papers": got["papers"],
                         "in_papers_on_gene": got["in_papers_on_gene"],
                         "examples": [{"id": sid, "pmid": pmid, "names_gene": how == "names", "text": _clip(text)}
                                      for sid, pmid, text, how in got["examples"]]}  # fmt: skip
    out = {"gene": gene, "grade": row["grade"], "phenotype": row.get("phenotype", ""),
           "curation_reading": _clip(row.get("source_check", ""), MAX_READING),
           "code_adjusted": _clip(row.get("code_adjusted", ""), MAX_READING), "claims": shown,
           "claim_sentences": len(ordered), "other_claims": others, "counter_evidence": counter} | record  # fmt: skip
    return {k: v for k, v in out.items() if v not in ("", None, [], 0)}


def stub(row: dict[str, Any], verdict: dict[str, Any]) -> dict[str, Any]:
    """A gene that already has a verdict, in a line: its grade, the verdict and the sentence it rests on. A
    step sent back to be done again starts from the first page; it then reads only the genes it has not
    judged (in a production run of 2026-12-06, the second attempt read and recorded ten genes again)."""
    return {"gene": row["gene"], "grade": row["grade"], "recorded": verdict.get("verdict", ""),
            "sentence_id": verdict.get("sentence_id", "")}  # fmt: skip


def page(
    packets: list[dict[str, Any]], offset: int, budget: int = PAGE_CHARS
) -> tuple[list[dict[str, Any]], int | None]:
    """The packets from ``offset`` that fit ``budget`` characters of JSON as the bridge sends it (non-ASCII
    escaped; at least one packet), and the next offset (None after the last)."""
    out, size, i = [], 0, offset
    while i < len(packets):
        n = len(json.dumps(packets[i]))
        if out and size + n > budget:
            break
        out.append(packets[i])
        size += n
        i += 1
    return out, (i if i < len(packets) else None)


def check_verdicts(items: list[dict[str, Any]], grades: dict[str, str], reader: SourceReader,
                   shown: set[str] | None = None) -> tuple[dict, list]:  # fmt: skip
    """The verdicts that hold, by gene, and the refused ones with why. A verdict holds when the gene is in the
    curation and was shown by verify_genes (``shown``; None: not checked), the verdict is known and does not
    raise its grade, its sentence is in the corpus and its quote is in that sentence verbatim, and it gives a
    reason."""
    if not isinstance(items, list) or not items:
        raise ValueError("verdicts must be a non-empty list of {gene, verdict, sentence_id, quote, reason}")
    if len(items) > MAX_VERDICTS:
        raise ValueError(f"at most {MAX_VERDICTS} verdicts in one call")
    by_upper = {g.upper(): g for g in grades}
    ok: dict[str, dict[str, Any]] = {}
    refused = []
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for item in items:
        item = item if isinstance(item, dict) else {}
        gene = by_upper.get(str(item.get("gene") or "").strip().upper())
        verdict = str(item.get("verdict") or "").strip()
        sid = str(item.get("sentence_id") or "").strip()
        quote = " ".join(str(item.get("quote") or "").split())
        reason = " ".join(str(item.get("reason") or "").split())
        text = reader.text_of(sid)
        why = ""
        if not gene:
            why = "not a gene of this curation"
        elif shown is not None and gene not in shown:
            why = f"{gene} was not read: call verify_genes (genes={gene}) and read it first"
        elif verdict not in VERDICTS:
            why = f"verdict must be one of {', '.join(VERDICTS)}"
        elif VERDICTS[verdict] and ORDER[VERDICTS[verdict]] <= ORDER.get(grades[gene], 4):
            why = f"{gene} is graded {grades[gene]}: {verdict} would not lower it"
        elif not text:
            why = f"sentence_id {sid or '(empty)'} is not a sentence of the corpus"
        elif not quote or nz(quote) not in nz(text):
            why = f"the quote is not in sentence {sid} verbatim"
        elif not reason:
            why = "give the reason in one sentence"
        if why:
            refused.append({"gene": item.get("gene"), "why": why})
            continue
        ok[gene] = {"verdict": verdict, "curation_grade": grades[gene], "final_grade": VERDICTS[verdict] or grades[gene],
                    "sentence_id": sid, "pmid": sid.split(":", 1)[0], "quote": quote,
                    "reason": reason[:MAX_REASON], "recorded": now}  # fmt: skip
    return ok, refused


def write_verdicts(d: Path, verdicts: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Keep ``verdicts`` beside the curation, over any earlier verdict of the same gene; the merged set."""
    data = _kept(d)
    merged = data.get("verdicts", {}) | verdicts
    _keep(d, data | {"verdicts": merged})
    return merged
