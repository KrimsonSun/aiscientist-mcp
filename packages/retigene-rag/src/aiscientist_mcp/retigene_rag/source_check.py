"""An A gene's claim read again in its paper, beside what the corpus says of the gene's inheritance.

The sentence curation (``grading.py``) reads only the sentences that hold dosage wording, each with the
sentence before and after it. Two things it does not see:

- the passage around a claim. ABCA4's one A sentence calls the whole ABCA4 retinopathy spectrum a
  loss-of-function disease, "as in carriers"; the sentences around it say that no dominant case is
  expected and that whether carriers get a late-onset disease is still debated;
- how the corpus says the gene's disease is inherited. In RetiGene 541 sentences name ABCA4 with
  recessive wording (autosomal recessive, biallelic, homozygous, compound heterozygous) and 3 name it
  with "haploinsufficiency": the 541 hold no dosage wording, so the curation never reads them.

So every gene the review grades A is read once more, by the review model: each sentence that meets A,
inside its passage (the sentences around it in its paper), and the corpus' statements of the gene's
inheritance, counted and sampled: recessive and dominant wording, in sentences that name the gene and in
papers whose title names it (``SourceReader.inheritance``). Carriers without the disease are not counted
against a claim: in a dominant family they are incomplete penetrance, common in haploinsufficiency (0.0.8
first counted them, and three of the 15 reference A genes became B). Two readings: the A becomes B (``grading.grade_gene``) only when both
find the claim contested or not stated for this gene; it stands when one confirms it, or when no reading
can be read. It never raises a grade.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from .corpus import SentenceHit, fold, nz
from .corpus import json_object as _json_object

Complete = Callable[[list[dict[str, str]]], str]

VERDICTS = ("confirmed", "contested", "not_stated")
PASSAGE_BEFORE = 4  # sentences of the same paper shown before a claim
PASSAGE_AFTER = 4  # and after it
MAX_CLAIMS = 3  # claim sentences read per gene (one per paper first)
EXAMPLES = 5  # inheritance statements shown per kind
MAX_CHARS = 450  # of one shown sentence
READINGS = 2  # a downgrade needs every reading to agree
DOWNGRADE = ("contested", "not_stated")

# How the corpus states a gene's inheritance, on the folded text. "Dominant-negative" is a mechanism, not
# a mode of inheritance; "AR" is left out (the androgen receptor gene).
RECESSIVE = re.compile(
    r"autosomal[- ]recessive|\brecessive(?:ly)?\b|\bbi-?allelic\b|\bhomozyg\w*|compound[- ]heterozyg\w*|"
    r"\barRP\b|\btwo (?:mutant|pathogenic|null|loss[- ]of[- ]function) alleles\b",
    re.I,
)
DOMINANT = re.compile(
    r"autosomal[- ]dominant|\bdominant(?:ly)?\b(?![- ]?negative)|\bde novo\b|\badRP\b",
    re.I,
)
# Each kind of inheritance statement, and the words the request shows for it.
KINDS = (("recessive", RECESSIVE, "autosomal recessive, biallelic, homozygous, compound heterozygous"),
         ("dominant", DOMINANT, "autosomal dominant, dominant, de novo"))  # fmt: skip

SOURCE_CHECK_SYSTEM = """You are a careful curator of inherited eye disease genetics doing a SOURCE CHECK. You judge ONLY from the text given; never use prior knowledge about the gene.

A first curation graded ONE GENE "A": the corpus states that a heterozygous loss-of-function allele of this gene (one lost copy, haploinsufficiency, reduced dosage) causes a human retinal or ocular disease, or a syndrome with an eye disease. You see the sentences that grade rests on, each inside its passage (the sentences around it in its paper; the claim is marked >>), and how the rest of the corpus states the gene's inheritance: how many sentences state it with recessive wording and with dominant wording, with examples. An example marked [names GENE] names the gene; one marked [paper on GENE] comes from a paper whose title names the gene but does not name it itself, so it may be about another gene or the disease in general: it counts only when it plainly speaks of this gene's disease.

Decide whether the A holds:
- "confirmed": at least one claim, read in its passage, states that loss of ONE copy of THIS gene causes the human eye disease it names, as the authors' finding or as established knowledge, and nothing below undoes it.
- "contested": the claim is stated, but one of these undoes it: (a) its own passage says the disease needs both alleles, that carriers of one allele have at most a subclinical or debated finding (no carrier has the disease itself), that HI is under debate, or that no dominant case is expected; or (b) a corpus sentence shown states THE SAME disease the claim names (the same disease name, or the claim's whole disease spectrum) as recessive (biallelic, homozygous, compound heterozygous) for this gene, and no sentence shown ties that disease to carriers of one allele. Carriers without the disease in families where other carriers of one allele have it (incomplete or variable penetrance, asymptomatic carriers in a dominant family) do NOT undo the claim: penetrance is often incomplete in haploinsufficiency. A recessive disease of the same gene that has a different name is a DIFFERENT disease, even when it is related, similar or overlapping (dominant optic atrophy from haploinsufficiency beside a recessive syndrome with optic atrophy; a dominant macular dystrophy beside a recessive macular phenotype with another name): recessive and dominant forms side by side are common and do not undo the claim.
- "not_stated": read in its passage, no claim sentence is the authors' statement that loss of one copy of THIS gene causes a human eye disease: the sentence is the title of a cited paper or an entry of the reference list (author names, journal, volume or year around it), the dosage wording is about another gene, a deletion of a region, an isoform, a cell or animal model, it only lists the kinds of variants reported ("missense variants and haploinsufficiency have been reported"), or the disease named is not an eye disease.

Return ONLY JSON: {"verdict": "confirmed" | "contested" | "not_stated", "reason": one or two sentences citing the PMIDs and what in the text decides it, "sentence_id": the id of the one sentence the verdict rests on most, "quote": that sentence copied VERBATIM}"""


class SourceReader:
    """The corpus' sentences in order, to show a claim's passage and to count a gene's inheritance
    statements. Built once per loaded corpus (a pass over every sentence with two patterns), or over the
    corpus' look-up (``lookup.Lookup.reader``), which gives ``pos`` and ``kinds`` ready-made and reads a
    sentence only when it is asked for."""

    def __init__(self, sentences: Sequence[dict[str, Any]], titles: dict[str, str] | None = None,
                 is_reference: Callable[[str, str, str], bool] | None = None, *, pos: Any = None,
                 kinds: dict[str, list[int]] | None = None):  # fmt: skip
        self.sentences = sentences
        self.titles = titles or {}
        self.is_reference = is_reference or (lambda q, prev="", nxt="": False)
        self.pos = pos if pos is not None else {str(s.get("sid") or ""): i for i, s in enumerate(sentences)}
        if kinds is not None:
            self.kinds = {kind: list(kinds.get(kind, [])) for kind, _, _ in KINDS}
            return
        self.kinds = {kind: [] for kind, _, _ in KINDS}
        for i, s in enumerate(sentences):
            t = fold(str(s.get("text") or ""))
            for kind, rx, _ in KINDS:
                if rx.search(t):
                    self.kinds[kind].append(i)

    def text_of(self, sid: str) -> str:
        """The text of the corpus sentence ``sid`` ('' when the corpus has none)."""
        i = self.pos.get(sid)
        return self._text(i) if i is not None else ""

    def _text(self, i: int) -> str:
        return str(self.sentences[i].get("text") or "")

    def _pmid(self, i: int) -> str:
        return str(self.sentences[i].get("pmid") or "")

    def passage(self, sid: str, before: int = PASSAGE_BEFORE, after: int = PASSAGE_AFTER) -> list[tuple[str, str]]:
        """``(sid, text)`` of the sentence and its neighbours in the same paper, in order ([] when unknown)."""
        i = self.pos.get(sid)
        if i is None:
            return []
        pmid = self._pmid(i)
        lo = i
        while lo > 0 and i - lo < before and self._pmid(lo - 1) == pmid:
            lo -= 1
        hi = i
        while hi + 1 < len(self.sentences) and hi - i < after and self._pmid(hi + 1) == pmid:
            hi += 1
        return [(str(self.sentences[j].get("sid") or ""), self._text(j)) for j in range(lo, hi + 1)]

    def inheritance(self, names: Iterable[str], prefer: Iterable[str] = (), limit: int = EXAMPLES) -> dict:
        """How the corpus states the inheritance of the gene written as ``names``, per kind (recessive,
        dominant): ``sentences`` and ``papers``, the sentences of that kind naming the gene and their papers;
        ``in_papers_on_gene``, the further sentences of that kind in papers whose title names the gene; and
        up to ``limit`` examples ``(sid, pmid, text, how)``, ``how`` "names" or "paper". Examples name the
        gene first (the papers in ``prefer`` first, then one per paper in corpus order), then come from the
        papers on the gene, one per paper; never a reference-list entry."""
        names = sorted({n for n in names if n}, key=len, reverse=True)
        if not names:
            return {}
        rx = re.compile(r"(?<![A-Za-z0-9-])(?:" + "|".join(map(re.escape, names)) + r")(?![A-Za-z0-9])")
        on_gene = {p for p, title in self.titles.items() if rx.search(str(title or ""))}
        prefer = set(prefer)
        out = {}
        for kind, rows in self.kinds.items():
            hits = [i for i in rows if rx.search(self._text(i))]
            named = set(hits)
            near = [i for i in rows if i not in named and self._pmid(i) in on_gene]
            usable = [i for i in hits if not self._is_ref(i)]
            first = [i for i in usable if self._pmid(i) in prefer]
            picked = first[: max(1, limit // 2)] + self._one_per_paper(usable, skip=set(first))
            picked = [(i, "names") for i in picked[:limit]]
            if len(picked) < limit:
                more = self._one_per_paper([i for i in near if not self._is_ref(i)], prefer=prefer)
                picked += [(i, "paper") for i in more[: limit - len(picked)]]
            out[kind] = {
                "sentences": len(hits),
                "papers": len({self._pmid(i) for i in hits}),
                "in_papers_on_gene": len(near),
                "examples": [
                    (str(self.sentences[i].get("sid") or ""), self._pmid(i), self._text(i), how) for i, how in picked
                ],
            }
        return out

    def _one_per_paper(
        self, rows: list[int], skip: set[int] = frozenset(), prefer: set[str] = frozenset()
    ) -> list[int]:
        """One row per paper, the papers in ``prefer`` first, then corpus order."""
        seen: set[str] = set()
        out = []
        for i in sorted(rows, key=lambda i: (self._pmid(i) not in prefer, i)):
            if i not in skip and self._pmid(i) not in seen:
                seen.add(self._pmid(i))
                out.append(i)
        return out

    def _is_ref(self, i: int) -> bool:
        s = self.sentences[i]
        return self.is_reference(self._text(i), str(s.get("prev") or ""), str(s.get("next") or ""))

    def checker(self, complete: Complete, retries: int = 2, readings: int = READINGS) -> Callable[..., dict[str, Any]]:
        """The ``source_check`` for ``grading.grade_gene``: ``readings`` calls to ``complete`` per A gene."""

        def check(gene: str, hits: list[SentenceHit], checks: list[dict[str, Any]]) -> dict[str, Any]:
            claims = pick_claims(checks)
            if not claims:
                return {"verdict": "not_read", "reason": "no sentence meets the A conditions", "readings": []}
            names = {gene, *(g for h in hits for g in h.genes if fold(g).upper() == gene.upper())}
            msgs, shown = self.messages(gene, claims, names)
            got = []
            for _ in range(max(1, readings)):
                v = None
                for _ in range(1 + retries):
                    v = parse_source_check(complete(msgs), shown)
                    if v is not None:
                        break
                got.append(v or {"verdict": "not_read", "reason": "the reply was not the JSON asked for"})
            return merge_readings(got)

        return check

    def messages(self, gene: str, claims: list[dict[str, Any]], names: Iterable[str]) -> tuple[list[dict], str]:
        """The request for one gene, and every text it shows (for the quote check)."""
        lines = [f"GENE: {gene}", "", "CLAIM SENTENCES, each inside its passage (>> marks the claim):"]
        shown: list[str] = []
        for k, c in enumerate(claims, 1):
            title = self.titles.get(str(c.get("pmid")), "")
            head = f"PMID {c.get('pmid')}, page {c.get('page')}" + (f', "{title[:150]}"' if title else "")
            lines.append(f"[{k}] {head}; phenotype as read: {c.get('phenotype') or 'unclear'}")
            passage = self.passage(str(c.get("sentence_id") or "")) or [
                (str(c.get("sentence_id") or ""), str(c.get("sentence_text") or c.get("quote") or ""))
            ]
            for sid, text in passage:
                mark = ">>" if sid == c.get("sentence_id") else "  "
                lines.append(f"  {mark} {sid}  {text[:MAX_CHARS]}")
                shown.append(text)
        inh = self.inheritance(names, prefer={str(c.get("pmid")) for c in claims})
        lines += ["", f"INHERITANCE STATEMENTS IN THE CORPUS for {gene}:"]
        for kind, _, words in KINDS:
            got = inh.get(kind) or {"sentences": 0, "papers": 0, "in_papers_on_gene": 0, "examples": []}
            lines.append(f"- {kind} wording ({words}): {got['sentences']} sentences naming {gene} in "
                         f"{got['papers']} papers; {got['in_papers_on_gene']} more in papers whose title names it.")  # fmt: skip
            for sid, pmid, text, how in got["examples"]:
                lines.append(
                    f"    {sid} (PMID {pmid}) [{'names' if how == 'names' else 'paper on'} {gene}]  {text[:MAX_CHARS]}"
                )
                shown.append(text)
        return [{"role": "system", "content": SOURCE_CHECK_SYSTEM}, {"role": "user", "content": "\n".join(lines)}], (
            "\n".join(shown)
        )


def pick_claims(checks: list[dict[str, Any]], limit: int = MAX_CLAIMS) -> list[dict[str, Any]]:
    """The sentences an A rests on: those that meet A, one per paper first, then the rest, at most ``limit``."""
    meeting = [c for c in checks if c.get("meets_a")]
    seen: set[str] = set()
    first, rest = [], []
    for c in meeting:
        (rest if c.get("pmid") in seen else first).append(c)
        seen.add(c.get("pmid"))
    return (first + rest)[:limit]


def merge_readings(got: list[dict[str, Any]]) -> dict[str, Any]:
    """One verdict from the readings: a downgrade (contested or not stated) when every reading says one (the
    first one's reasons); else confirmed when a reading confirms (with the other reading's objection in its
    reason); else not read. ``readings`` lists each reading's verdict."""
    verdicts = [v["verdict"] for v in got]
    down = [v for v in got if v["verdict"] in DOWNGRADE]
    if got and len(down) == len(got):
        out = dict(down[0])
    elif "confirmed" in verdicts:
        out = dict(got[verdicts.index("confirmed")])
        if down:
            out["reason"] = f"{out['reason']} (the other reading: {down[0]['verdict']}: {down[0]['reason']})"
    else:
        out = {"verdict": "not_read", "reason": "no reading agreed on a verdict: the A stands"}
    return out | {"readings": verdicts}


def parse_source_check(text: str, shown: str = "") -> dict[str, Any] | None:
    """The verdict, its reason, the sentence it rests on and whether its quote is verbatim in what was
    shown. None when the reply is not the JSON asked for, or names no known verdict."""
    data = _json_object(text)
    if not data:
        return None
    verdict = str(data.get("verdict") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if verdict not in VERDICTS:
        return None
    quote = str(data.get("quote") or "").strip()
    return {
        "verdict": verdict,
        "reason": " ".join(str(data.get("reason") or "").split()),
        "sentence_id": str(data.get("sentence_id") or ""),
        "quote": quote,
        "quote_verified": bool(quote) and nz(quote) in nz(shown),
    }


def fingerprint_parts() -> list[str]:
    """What a stored result of this check depends on, for the curation's rules digest."""
    return [SOURCE_CHECK_SYSTEM, *(rx.pattern for _, rx, _ in KINDS),
            f"{PASSAGE_BEFORE},{PASSAGE_AFTER},{MAX_CLAIMS},{EXAMPLES},{MAX_CHARS},{READINGS}"]  # fmt: skip
