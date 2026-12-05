"""The bounds on an A of retigene-rag 0.0.7: a sentence must be about the gene, a recessive-only or discarded
RetiGene record makes the A a B, and the claim is read again in its paper beside the corpus' statements of
the gene's inheritance (``source_check``). The sentences are made up."""

import json

from aiscientist_mcp.retigene_rag import grading
from aiscientist_mcp.retigene_rag.corpus import SentenceHit
from aiscientist_mcp.retigene_rag.source_check import SourceReader, merge_readings, parse_source_check, pick_claims

CLAIM = "Haploinsufficiency of {gene} causes dominant retinitis pigmentosa."
UNNAMED = "Missense variants and haploinsufficiency have been reported with a retinal dystrophy."


def _item(n, quote):
    return {"sentence": n, "dosage_claim": "yes", "hedge": "none", "hedge_target": "none",
            "subject_is_gene_dosage": True, "mechanism_stated": "haploinsufficiency",
            "phenotype": "retinitis pigmentosa", "phenotype_kind": "retinal", "evidence_type": "primary_finding",
            "quote": quote}  # fmt: skip


def _check_reply(texts):
    return json.dumps({"items": [_item(k, t) for k, t in enumerate(texts, 1)]})


def _review(grade="A"):
    return json.dumps({"grade": grade, "phenotype_kind": "retinal", "reason": "r", "best_sentence": 1,
                       "confidence": "high"})  # fmt: skip


def _grade(gene, hits, titles=(), **kw):
    texts = [h.text for h in hits]
    return grading.grade_gene(gene, hits, lambda m: _check_reply(texts), lambda m: _review(), titles=titles,
                              check_passes=2, **kw)  # fmt: skip


def test_a_sentence_filed_by_its_neighbour_is_explicit_only_in_a_paper_on_the_gene():
    hit = SentenceHit(sid="7:0:1", pmid="7", chunk=0, sent=1, page=1, text=UNNAMED, prev="GENEX is studied.",
                      genes=[], near_genes=["GENEX"])  # fmt: skip
    other_paper = _grade("GENEX", [hit], titles={"7": "Eye findings of a ceroid lipofuscinosis"})
    (c,) = other_paper.checks
    assert c["gene_named"] is False and c["meets_a"] is False
    assert other_paper.grade == "B" and "no verified sentence meets the A conditions" in other_paper.code_adjusted
    own_paper = _grade("GENEX", [hit], titles={"7": "Sequence variations in the GENEX gene"})
    assert own_paper.checks[0]["gene_named"] is True and own_paper.grade == "A"
    named = SentenceHit(sid="8:0:0", pmid="8", chunk=0, sent=0, page=1, text=CLAIM.format(gene="GENEX"),
                        genes=["GENEX"])  # fmt: skip
    assert _grade("GENEX", [named]).grade == "A"
    # a sentence naming the gene by another HGNC name: its id is in `named`
    alias = SentenceHit(sid="9:0:0", pmid="9", chunk=0, sent=0, page=1, text=CLAIM.format(gene="OLDNAME"),
                        genes=["OLDNAME"])  # fmt: skip
    assert _grade("GENEX", [alias]).grade == "B"
    assert _grade("GENEX", [alias], named={"9:0:0"}).grade == "A"


def test_a_recessive_or_discarded_record_makes_the_a_a_b_without_a_source_check():
    hit = SentenceHit(sid="8:0:0", pmid="8", chunk=0, sent=0, page=1, text=CLAIM.format(gene="GENEX"),
                      genes=["GENEX"])  # fmt: skip
    calls = []

    def never(*a):
        calls.append(a)
        return {"verdict": "confirmed"}

    g = _grade("GENEX", [hit], record_conflict="RetiGene v1.15 lists GENEX as autosomal recessive only",
               source_check=never)  # fmt: skip
    assert g.grade == "B" and calls == [] and g.source_check is None
    assert g.code_adjusted == ("review said A, but RetiGene v1.15 lists GENEX as autosomal recessive only, "
                               "which a haploinsufficiency claim contradicts")  # fmt: skip


def test_the_source_check_takes_an_a_to_b_never_up():
    hit = SentenceHit(sid="8:0:0", pmid="8", chunk=0, sent=0, page=1, text=CLAIM.format(gene="GENEX"),
                      genes=["GENEX"])  # fmt: skip

    def verdict(v):
        return lambda gene, hits, checks: {"verdict": v, "reason": "the passage says carriers are unaffected"}

    assert _grade("GENEX", [hit], source_check=verdict("confirmed")).grade == "A"
    contested = _grade("GENEX", [hit], source_check=verdict("contested"))
    assert contested.grade == "B" and contested.code_adjusted == (
        "review said A, but read in its paper the claim is contested: the passage says carriers are unaffected"
    )
    assert _grade("GENEX", [hit], source_check=verdict("not_stated")).grade == "B"
    assert _grade("GENEX", [hit], source_check=verdict("not_read")).grade == "A"  # an unread reply: A stands
    b_gene = grading.grade_gene("GENEX", [hit], lambda m: _check_reply([hit.text]), lambda m: _review("B"),
                                source_check=verdict("confirmed"))  # fmt: skip
    assert b_gene.grade == "B" and b_gene.source_check is None  # only an A is read again


def _sentences():
    rows = [
        ("1", "Background on the retina."),
        ("1", "No dominant case of GENEX disease is expected."),
        ("1", CLAIM.format(gene="GENEX")),
        ("1", "Whether carriers develop late disease is still debated."),
        ("2", "GENEX disease is autosomal recessive."),
        ("2", "Patients were compound heterozygous for GENEX variants."),
        ("3", "Biallelic GENEX variants were found in two families."),
        ("4", "A dominant-negative GENEX allele was described."),
        ("5", "An autosomal dominant GENEX family was reported."),
        ("6", "GENEXL is recessive."),
        ("7", "The disease in this family is autosomal recessive."),
        ("7", "Asymptomatic heterozygous carriers were found in the family."),
        ("8", "Heterozygous carriers of GENEX variants were asymptomatic."),
    ]
    out, count = [], {}
    for pmid, text in rows:
        k = count[pmid] = count.get(pmid, -1) + 1
        out.append({"sid": f"{pmid}:0:{k}", "pmid": pmid, "text": text})
    return out


def test_the_reader_shows_the_passage_and_counts_the_inheritance_statements():
    r = SourceReader(_sentences(), {"1": "A review of GENEX"})
    assert [sid for sid, _ in r.passage("1:0:2", before=4, after=4)] == ["1:0:0", "1:0:1", "1:0:2", "1:0:3"]
    assert [sid for sid, _ in r.passage("1:0:2", before=1, after=0)] == ["1:0:1", "1:0:2"]
    assert r.passage("nope") == []
    inh = r.inheritance(["GENEX"], prefer={"2"})
    # GENEXL is another gene; "dominant-negative" is a mechanism, not a mode of inheritance
    assert (inh["recessive"]["sentences"], inh["recessive"]["papers"]) == (3, 2)
    assert [e[0] for e in inh["recessive"]["examples"]] == ["2:0:0", "2:0:1", "3:0:0"]  # the preferred paper first
    assert (inh["dominant"]["sentences"], inh["dominant"]["papers"]) == (3, 2)  # 1:0:1, the claim, 5:0:0
    assert inh["recessive"]["in_papers_on_gene"] == 0 and all(e[3] == "names" for e in inh["recessive"]["examples"])


def test_statements_in_a_paper_on_the_gene_count_apart_and_unaffected_carriers_not_at_all():
    r = SourceReader(_sentences(), {"1": "A review of GENEX", "7": "GENEX variants in one family"})
    inh = r.inheritance(["GENEX"])
    rec = inh["recessive"]
    # 7:0:0 names no gene, in a paper whose title names GENEX: shown after the sentences that name it
    assert (rec["sentences"], rec["papers"], rec["in_papers_on_gene"]) == (3, 2, 1)
    assert [(e[0], e[3]) for e in rec["examples"]] == [("2:0:0", "names"), ("3:0:0", "names"), ("7:0:0", "paper")]
    # carriers without the disease (7:0:1, 8:0:0) are incomplete penetrance in a dominant family: no kind counts them
    assert set(inh) == {"recessive", "dominant"} and inh["dominant"]["in_papers_on_gene"] == 0
    no_title = SourceReader(_sentences(), {}).inheritance(["GENEX"])["recessive"]
    assert no_title["in_papers_on_gene"] == 0 and all(e[3] == "names" for e in no_title["examples"])


def test_the_request_and_the_reply():
    r = SourceReader(_sentences(), {"1": "A review of GENEX"})
    checks = [{"meets_a": True, "pmid": "1", "page": 3, "sentence_id": "1:0:2", "phenotype": "RP",
               "sentence_text": CLAIM.format(gene="GENEX")},
              {"meets_a": False, "pmid": "2", "sentence_id": "2:0:0"}]  # fmt: skip
    assert pick_claims(checks) == checks[:1]
    msgs, shown = r.messages("GENEX", pick_claims(checks), ["GENEX"])
    user = msgs[1]["content"]
    assert "SOURCE CHECK" in msgs[0]["content"] and "incomplete or variable penetrance" in msgs[0]["content"]
    assert '[1] PMID 1, page 3, "A review of GENEX"; phenotype as read: RP' in user
    assert "  >> 1:0:2  " + CLAIM.format(gene="GENEX") in user and "     1:0:3  Whether carriers" in user
    assert ("- recessive wording (autosomal recessive, biallelic, homozygous, compound heterozygous): 3 sentences "
            "naming GENEX in 2 papers; 0 more in papers whose title names it.") in user  # fmt: skip
    assert "INHERITANCE STATEMENTS IN THE CORPUS for GENEX:" in user and "carriers wording" not in user
    assert "    2:0:0 (PMID 2) [names GENEX]  GENEX disease is autosomal recessive." in user
    reply = {"verdict": "Contested", "reason": "Carriers  are debated.", "sentence_id": "1:0:3",
             "quote": "Whether carriers develop late disease is still debated."}  # fmt: skip
    v = parse_source_check(json.dumps(reply), shown)
    assert v == {"verdict": "contested", "reason": "Carriers are debated.", "sentence_id": "1:0:3",
                 "quote": reply["quote"], "quote_verified": True}  # fmt: skip
    assert parse_source_check(json.dumps(reply | {"quote": "made up"}), shown)["quote_verified"] is False
    assert parse_source_check(json.dumps(reply | {"verdict": "maybe"}), shown) is None
    assert parse_source_check("no json", shown) is None

    replies = iter(["no json", json.dumps(reply)])
    hit = SentenceHit(sid="1:0:2", pmid="1", chunk=0, sent=2, page=3, text=CLAIM.format(gene="GENEX"),
                      genes=["GENEX"])  # fmt: skip
    got = r.checker(lambda m: next(replies), readings=1)("GENEX", [hit], checks)
    assert got["verdict"] == "contested" and got["quote_verified"] and got["readings"] == ["contested"]
    unread = r.checker(lambda m: "no json", retries=1)("GENEX", [hit], checks)
    assert unread["verdict"] == "not_read" and unread["readings"] == ["not_read", "not_read"]
    two = iter([json.dumps(reply), json.dumps(reply | {"verdict": "confirmed", "reason": "Stated."})])
    split = r.checker(lambda m: next(two))("GENEX", [hit], checks)  # two readings by default
    assert split["verdict"] == "confirmed" and split["readings"] == ["contested", "confirmed"]
    assert split["reason"] == "Stated. (the other reading: contested: Carriers are debated.)"


def test_a_downgrade_needs_every_reading():
    c, n, ok, unread = ({"verdict": v, "reason": v} for v in ("contested", "not_stated", "confirmed", "not_read"))
    assert merge_readings([c, n]) == c | {"readings": ["contested", "not_stated"]}
    assert merge_readings([c, ok])["verdict"] == "confirmed"
    assert merge_readings([c, unread])["verdict"] == "not_read"  # an unread reading does not agree
    assert merge_readings([ok, unread])["verdict"] == "confirmed"
    assert merge_readings([])["verdict"] == "not_read"
