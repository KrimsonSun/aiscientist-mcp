"""The agent's own reading of a curation's A genes (retigene-rag 0.0.8): verify_genes shows each gene's
claims inside their passages (the claim sentence whole since 0.0.9), its RetiGene record and the corpus' counter-evidence; record_verdicts keeps the
agent's verdicts, each checked verbatim; get_genes, evaluate and write_report give the grade after them."""

import asyncio
import json

import pytest
from aiscientist_mcp.retigene_rag import verify
from aiscientist_mcp.retigene_rag.source_check import SourceReader

QUESTION = "What are haploinsufficient genes in RetiGene papers?"


def _reader():
    rows = [("1", "Background."), ("1", "Haploinsufficiency of GENEX causes dominant retinitis pigmentosa."),
            ("1", "Carriers were followed for ten years."), ("2", "GENEX disease is autosomal recessive."),
            ("3", "The disease in this family is autosomal recessive.")]  # fmt: skip
    out, count = [], {}
    for pmid, text in rows:
        k = count[pmid] = count.get(pmid, -1) + 1
        out.append({"sid": f"{pmid}:0:{k}", "pmid": pmid, "text": text})
    return SourceReader(out, {"1": "GENEX in a dominant family", "3": "A GENEX family"})


def test_a_packet_shows_the_claim_in_its_passage_the_record_and_the_counter_evidence():
    r = _reader()
    row = {
        "gene": "GENEX",
        "grade": "A",
        "phenotype": "RP",
        "source_check": "confirmed: stated",
        "sentence_id": "1:0:1",
    }
    sents = [{"gene": "GENEX", "sentence_id": "1:0:1", "pmid": "1", "page": "2", "phenotype": "RP", "meets_a": "True"},
             {"gene": "GENEX", "sentence_id": "2:0:0", "pmid": "2", "page": "1", "meets_a": "False"}]  # fmt: skip
    p = verify.packet(r, row, sents, ["GENEX"], {"retigene": "RetiGene v1", "conflict": "x"})
    (claim,) = p["claims"]
    assert claim["title"] == "GENEX in a dominant family" and claim["page"] == "2"
    assert [s["id"] for s in claim["passage"]] == ["1:0:0", "1:0:1", "1:0:2"]
    assert [s.get("claim", False) for s in claim["passage"]] == [False, True, False]
    rec = p["counter_evidence"]["recessive"]
    assert set(p["counter_evidence"]) == {"recessive", "dominant"}
    assert rec["sentences_naming_gene"] == 1 and rec["in_papers_on_gene"] == 1
    assert rec["examples"] == [
        {"id": "2:0:0", "pmid": "2", "names_gene": True, "text": "GENEX disease is autosomal recessive."},
        {"id": "3:0:0", "pmid": "3", "names_gene": False, "text": "The disease in this family is autosomal recessive."},
    ]
    assert p["curation_reading"] == "confirmed: stated" and p["conflict"] == "x" and "code_adjusted" not in p
    assert p["claim_sentences"] == 1 and "other_claims" not in p


def test_the_claim_the_grade_quotes_is_shown_first_and_the_others_by_id():
    r = _reader()
    sents = [{"gene": "GENEX", "sentence_id": s, "pmid": s.split(":")[0], "meets_a": "True"}
             for s in ("1:0:1", "1:0:2", "2:0:0", "3:0:0")]  # fmt: skip
    p = verify.packet(r, {"gene": "GENEX", "grade": "A", "sentence_id": "2:0:0"}, sents, ["GENEX"], {})
    assert [s["id"] for s in p["claims"][0]["passage"] if s.get("claim")] == ["2:0:0"]
    # one per paper first, then the rest
    assert p["other_claims"] == [{"id": "1:0:1", "pmid": "1"}, {"id": "3:0:0", "pmid": "3"},
                                 {"id": "1:0:2", "pmid": "1"}] and p["claim_sentences"] == 4  # fmt: skip


def test_the_claim_sentence_is_shown_whole_and_only_its_neighbours_are_cut():
    # retigene-rag 0.0.9: on staging the PRPF4 and PRPH2 claims were cut at the words they rest on
    # ("...like mutations of PRPF31, are…"), and the agent took both to B from other sentences.
    long_claim = (
        "In conclusion, GENEX " + "is a gene of the retina, " * 12 + "and haploinsufficiency of GENEX causes RP."
    )
    long_next = "Patients and controls " + "were recruited, " * 30
    rows = [("1", "Background."), ("1", long_claim), ("1", long_next)]
    r = SourceReader([{"sid": f"1:0:{k}", "pmid": "1", "text": t} for k, (_, t) in enumerate(rows)], {})
    sents = [{"gene": "GENEX", "sentence_id": "1:0:1", "pmid": "1", "meets_a": "True"}]
    p = verify.packet(r, {"gene": "GENEX", "grade": "A", "sentence_id": "1:0:1"}, sents, ["GENEX"], {})
    claim, after = p["claims"][0]["passage"][1:]
    assert claim["claim"] and claim["text"] == " ".join(long_claim.split()) and len(claim["text"]) > verify.MAX_CHARS
    assert after["text"].endswith("…") and len(after["text"]) == verify.MAX_CHARS


def test_pages_fit_the_budget_and_hold_one_gene_at_least():
    packets = [{"gene": f"G{i}", "text": "x" * 400} for i in range(5)]
    got, nxt = verify.page(packets, 0, budget=900)
    assert [p["gene"] for p in got] == ["G0", "G1"] and nxt == 2
    got, nxt = verify.page(packets, 4, budget=900)
    assert [p["gene"] for p in got] == ["G4"] and nxt is None
    assert verify.page(packets, 0, budget=10)[0] == packets[:1]


def test_pages_are_measured_as_the_bridge_sends_them():
    # The bridge sends JSON with non-ASCII escaped ("ﬁ" -> "\\ufb01"): a page measured unescaped went over
    # its 12,000 characters and lost its last gene on staging.
    packets = [{"gene": f"G{i}", "text": "ﬁ" * 100} for i in range(3)]
    assert len(json.dumps(packets[0], ensure_ascii=False)) < 150 < len(json.dumps(packets[0]))
    got, nxt = verify.page(packets, 0, budget=1300)
    assert [p["gene"] for p in got] == ["G0", "G1"] and nxt == 2


def test_a_verdict_is_kept_only_when_it_holds():
    r = _reader()
    grades = {"GENEX": "A", "GENEY": "B", "GENEZ": "N"}
    good = {"gene": "genex", "verdict": "downgrade_B", "sentence_id": "3:0:0",
            "quote": "the disease in this  family is autosomal recessive", "reason": "The disease is recessive."}  # fmt: skip
    ok, refused = verify.check_verdicts([
        good,
        good | {"gene": "NOPE"},
        good | {"verdict": "maybe"},
        good | {"gene": "GENEY"},  # B -> B is no downgrade
        good | {"gene": "GENEZ", "verdict": "downgrade_N"},
        good | {"sentence_id": "9:9:9"},
        good | {"quote": "the disease is dominant"},
        good | {"reason": " "},
    ], grades, r, shown={"GENEX", "GENEY", "GENEZ"})  # fmt: skip
    assert list(ok) == ["GENEX"] and ok["GENEX"]["final_grade"] == "B" and ok["GENEX"]["pmid"] == "3"
    assert [x["why"] for x in refused] == [
        "not a gene of this curation",
        "verdict must be one of confirmed, downgrade_B, downgrade_N",
        "GENEY is graded B: downgrade_B would not lower it",
        "GENEZ is graded N: downgrade_N would not lower it",
        "sentence_id 9:9:9 is not a sentence of the corpus",
        "the quote is not in sentence 3:0:0 verbatim",
        "give the reason in one sentence",
    ]
    ok, refused = verify.check_verdicts([good | {"gene": "GENEY", "verdict": "confirmed"}], grades, r)
    assert ok["GENEY"]["final_grade"] == "B" and not refused
    ok, refused = verify.check_verdicts([good], grades, r, shown={"GENEY"})
    assert not ok and refused[0]["why"] == "GENEX was not read: call verify_genes (genes=GENEX) and read it first"
    with pytest.raises(ValueError):
        verify.check_verdicts([], grades, r)


def test_final_rows_put_confirmed_a_first_and_mark_the_unread():
    rows = [{"gene": g, "grade": gr} for g, gr in (("B1", "B"), ("A1", "A"), ("A2", "A"), ("A3", "A"), ("N1", "N"))]
    verdicts = {
        "A2": {"verdict": "confirmed", "reason": "stated"},
        "A3": {"verdict": "downgrade_N", "reason": "a title"},
    }
    final = verify.final_rows(rows, verdicts)
    assert [(r["gene"], r["final_grade"], r["verified"]) for r in final] == [
        ("A2", "A", "confirmed"),
        ("A1", "A", "unverified"),
        ("B1", "B", ""),
        ("A3", "N", "downgrade_N"),
        ("N1", "N", ""),
    ]
    assert verify.summary(final) == {"confirmed_A": ["A2"], "unverified_A": ["A1"], "downgraded": {"A3": "A -> N"}}


def test_the_agent_reads_records_and_the_answer_follows(env, index):
    from aiscientist_mcp.retigene_rag.server import server
    from mcp import Client

    async def flow():
        async with Client(server, raise_exceptions=True) as c:
            cur = (await c.call_tool("submit_curation", {"question": QUESTION,
                                                          "terms": ["haploinsufficien"]})).structured_content  # fmt: skip
            cid = cur["curation_id"]
            before = (await c.call_tool("get_genes", {"curation_id": cid})).structured_content
            a_genes = [r["gene"] for r in before["rows"] if r["grade"] == "A"]
            assert a_genes and before["verification"]["unverified_A"] == a_genes
            assert all(
                r["verified"] == "unverified" and r["final_grade"] == "A" for r in before["rows"] if r["grade"] == "A"
            )
            assert "were not read in their papers" in before["note"]
            early = {"gene": "PAX6", "verdict": "confirmed", "sentence_id": "x", "quote": "x", "reason": "x"}
            rec = (await c.call_tool("record_verdicts", {"curation_id": cid, "verdicts": [early]})).structured_content
            assert rec["accepted"] == [] and rec["refused"][0]["why"].startswith("PAX6 was not read")

            pages, off = [], 0
            while off is not None:
                got = (await c.call_tool("verify_genes", {"curation_id": cid, "offset": off})).structured_content
                pages.append(got)
                off = got["next_offset"]
            packets = [g for p in pages for g in p["genes"]]
            how = pages[0]["how"]
            assert [g["gene"] for g in packets] == a_genes and "call record_verdicts ONCE with every gene" in how
            assert "incomplete or variable penetrance" in how and "a syndrome with an eye disease" in how
            assert all("how" not in p for p in pages[1:])
            pax6 = next(g for g in packets if g["gene"] == "PAX6")
            claim = next(s for s in pax6["claims"][0]["passage"] if s.get("claim"))
            assert "Haploinsufficiency of PAX6" in claim["text"]
            assert set(pax6["counter_evidence"]) == {"recessive", "dominant"}
            assert pax6["retigene"].startswith("RetiGene v")

            other = next(g for g in a_genes if g != "PAX6")
            verdicts = [{"gene": "PAX6", "verdict": "confirmed", "sentence_id": claim["id"], "quote": claim["text"],
                         "reason": "The paper states it."},
                        {"gene": other, "verdict": "downgrade_B", "sentence_id": claim["id"], "quote": "made up",
                         "reason": "x"}]  # fmt: skip
            rec = (await c.call_tool("record_verdicts", {"curation_id": cid, "verdicts": verdicts})).structured_content
            assert rec["accepted"] == ["PAX6"] and rec["refused"][0]["why"].startswith("the quote is not in sentence")
            assert rec["confirmed_A"] == ["PAX6"] and other in rec["unverified_A"]
            fixed = verdicts[1] | {"quote": claim["text"], "reason": "Shown to undo it."}
            rec = (await c.call_tool("record_verdicts", {"curation_id": cid, "verdicts": [fixed]})).structured_content
            assert rec["downgraded"] == {other: "A -> B"}

            after = (await c.call_tool("get_genes", {"curation_id": cid})).structured_content
            rows = {r["gene"]: r for r in after["rows"]}
            assert rows["PAX6"]["verified"] == "confirmed" and rows[other]["final_grade"] == "B"
            assert after["rows"][0]["gene"] == "PAX6" and after["final_counts"]["A"] == len(a_genes) - 1
            # retigene-rag 0.0.10: a step done again from the first page reads only the genes it has not judged
            redo = (await c.call_tool("verify_genes", {"curation_id": cid})).structured_content
            lines = {g["gene"]: g for g in redo["genes"]}
            assert lines["PAX6"] == {"gene": "PAX6", "grade": "A", "recorded": "confirmed", "sentence_id": claim["id"]}
            assert lines[other]["recorded"] == "downgrade_B" and "claims" not in lines[other]
            assert redo["recorded_earlier"] == verify.STUB_NOTE and redo["next_offset"] is None
            again = (await c.call_tool("verify_genes", {"curation_id": cid, "genes": "PAX6"})).structured_content
            assert again["recorded"] == {"PAX6": "confirmed"} and again["genes"][0]["claims"]
            assert "recorded_earlier" not in again
            ev = (await c.call_tool("evaluate", {"curation_id": cid})).structured_content
            assert ev["after_verdicts"]["verdicts"] == 2
            report = (await c.call_tool("write_report", {"curation_id": cid})).structured_content["markdown"]
            assert f"- {other}: A to B: Shown to undo it." in report

    asyncio.run(flow())
