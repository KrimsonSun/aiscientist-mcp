"""The gene-mechanism relation table: the scan, two readings merged, edges by rule, the build and its two
lookup tools."""

import asyncio
import json

import pytest
from aiscientist_mcp.retigene_rag import relations as R
from aiscientist_mcp.retigene_rag.corpus import SentenceHit


def _hit(n, text, gene="CRX"):
    return SentenceHit(sid=f"9:0:{n}", pmid="9", chunk=0, sent=n, page=1, text=text, genes=[gene])


def _claim(stance="asserted", kind="retinal", evidence="primary_finding", organism="human", scope="gene"):
    return {"stance": stance, "scope": scope, "evidence_type": evidence, "phenotype": "RP", "phenotype_kind": kind,
            "organism": organism}  # fmt: skip


def test_mechanism_names():
    assert [R.mechanism(x) for x in ("HI", "haploinsufficiency", "Dominant-negative", "GoF", "loss-of-function",
                                     "toxic gain of function")] == ["HI", "HI", "DN", "GOF", "LOF", "GOF"]  # fmt: skip
    with pytest.raises(ValueError, match=r"HI .*DN .*GOF .*LOF"):
        R.mechanism("digenic")


def test_the_scan_reads_each_mechanism_wording():
    import re

    def holds(k, text):
        return bool(re.search(R.WORDING[k], text.lower()))

    assert holds("DN", "a dominant-negative effect") and holds("DN", "dominant negative") and holds("DN", "antimorphic")
    assert holds("GOF", "a gain-of-function mechanism") and holds("GOF", "toxic gain of function")
    assert holds("GOF", "gain-of-toxic-function") and holds("GOF", "constitutively active")
    assert holds("LOF", "loss of function") and holds("LOF", "loss of CRX function") and holds("LOF", "null alleles")
    assert holds("LOF", "LoF variants") and holds("LOF", "hypomorphic allele")
    assert not holds("LOF", "amorphous deposits") and not holds("GOF", "weight gain")
    assert [t.source for t in R.terms()][-3:] == ["DN", "GOF", "LOF"]
    assert {t.source for t in R.terms()[:-3]} == {"HI"}  # the curation's own dosage wording and phrases


def test_a_reading_is_parsed_into_closed_values():
    text = json.dumps({"items": [
        {"sentence": 1, "claims": [{"mechanism": "dominant negative", "stance": "Asserted", "scope": "gene",
                                    "evidence_type": "primary_finding", "phenotype": "RP",
                                    "phenotype_kind": "retinal", "organism": "human"},
                                   {"mechanism": "DN", "stance": "hedged"}]},
        {"sentence": 2, "claims": [{"mechanism": "digenic", "stance": "asserted"},
                                   {"mechanism": "LOF", "stance": "maybe", "evidence_type": "?"}]},
        {"sentence": 3, "claims": []},
        {"sentence": 9, "claims": [{"mechanism": "HI"}]},
    ]})  # fmt: skip
    got = R.parse_reading(text, 3)
    assert set(got) == {1, 2, 3} and got[3] == {}
    assert got[1]["DN"]["stance"] == "asserted"  # two DN claims of one sentence: one, asserted
    assert list(got[2]) == ["LOF"]  # an unknown mechanism is dropped
    assert got[2]["LOF"] | {} == {"stance": "hedged", "scope": "variant", "evidence_type": "reference_entry",
                                  "phenotype": None, "phenotype_kind": "unclear", "organism": "none"}  # fmt: skip
    assert R.parse_reading("not json", 3) is None


def test_two_readings_merge_cautiously():
    hits = [_hit(i, f"Sentence {i} on CRX and the retina.") for i in range(1, 6)]
    a = {1: {"DN": _claim()}, 2: {"DN": _claim()}, 3: {"DN": _claim()}, 4: {"DN": _claim()}, 5: {}}
    b = {1: {"DN": _claim()}, 2: {"DN": _claim("hedged")}, 3: {"DN": _claim("negated")}, 4: {}, 5: {}}
    m = R.merge_readings([(a, set()), (b, set())], hits)
    assert (m[1]["DN"]["stance"], m[1]["DN"]["readings"]) == ("asserted", 2)
    assert m[2]["DN"]["stance"] == "hedged"  # a hedge seen by one reading is a hedge
    assert m[3]["DN"]["stance"] == "disputed"  # asserted against negated
    assert (m[4]["DN"]["stance"], m[4]["DN"]["readings"]) == ("asserted", 1)  # one reading missed it
    assert m[5] == {}
    # a batch one reading could not read: the other stands, read once
    m2 = R.merge_readings([(a, {1}), (b, set())], hits)
    assert m2[1]["DN"]["readings"] == 1
    # the eye: one reading says retinal, the other not, and the sentence names no eye disease
    c = R._merge_one(_claim(kind="retinal"), _claim(kind="non_ocular"), _hit(1, "CRX acts as a DN."))
    assert c["phenotype_kind"] == "unclear"
    c = R._merge_one(_claim(organism="none"), _claim(organism="model"), _hit(1, "x"))
    assert c["organism"] == "model"


def test_what_a_sentence_counts_as():
    two = {**_claim(), "readings": 2}
    assert R.counts_as(two, gene_named=True, cite_like=False) == "stated"
    assert R.counts_as(two, gene_named=False, cite_like=False) == "hedged"  # filed by its neighbour only
    assert R.counts_as({**two, "readings": 1}, True, False) == "hedged"
    assert R.counts_as({**two, "stance": "hedged"}, True, False) == "hedged"
    assert R.counts_as({**two, "stance": "disputed"}, True, False) == "hedged"
    assert R.counts_as({**two, "stance": "negated"}, True, False) == "against"
    assert R.counts_as({**two, "stance": "negated", "readings": 1}, True, False) == "none"
    assert R.counts_as({**two, "evidence_type": "cited_title"}, True, False) == "none"
    assert R.counts_as(two, True, cite_like=True) == "none"


def _row(counts, pmid="1", kind="retinal", organism="human", text="s"):
    return {"counts_as": counts, "pmid": pmid, "phenotype_kind": kind, "organism": organism,
            "evidence_type": "primary_finding", "scope": "gene", "sentence": text, "sentence_id": f"{pmid}:0:0",
            "page": 1}  # fmt: skip


def test_edges_by_rule():
    assert R.edge("G", "HI", [_row("stated"), _row("hedged", "2")])["support"] == "stated"
    assert R.edge("G", "HI", [_row("hedged")])["support"] == "hedged"
    e = R.edge("G", "HI", [_row("stated"), _row("against", "2", kind="non_ocular")])
    assert (e["support"], e["papers"], e["stated"], e["against"], e["eye"]) == ("contested", 2, 1, 1, True)
    assert R.edge("G", "HI", [_row("against")])["support"] == "ruled_out"
    assert R.edge("G", "HI", [_row("none")]) is None
    e = R.edge("G", "DN", [_row("hedged", text="long hedged sentence"), _row("stated", "2", organism="model")])
    assert e["best_pmid"] == "2" and e["human"]  # the stated sentence first; the hedged one is on patients


def _build(env, tmp_path, **kw):
    from aiscientist_mcp.retigene_rag.settings import Settings

    cfg = Settings.from_env()
    return R.build(tmp_path / "rel", cfg.index.check(), models=cfg.models(), cache_dir=cfg.cache_dir, workers=2, **kw)


def test_the_build_on_the_test_index(env, tmp_path):
    est = _build(env, tmp_path, estimate_only=True)
    assert est["found"]["sentences_by_wording"]["DN"] == 1 and est["estimate"]["calls"][0] >= 1
    assert not (tmp_path / "rel").exists()
    rec = _build(env, tmp_path)
    edges = {(e["gene"], e["mechanism"]): e for e in R.MechanismTable.load(tmp_path / "rel").edges}
    assert edges[("PAX6", "HI")]["support"] == "stated" and edges[("PAX6", "HI")]["eye"]
    assert edges[("PRPF31", "HI")]["support"] == "stated"
    assert edges[("SOX2", "HI")]["support"] == "hedged"  # "may cause"
    assert edges[("CRX", "HI")]["support"] == "contested"  # causes a foveal change; does not cause LCA
    assert edges[("RHO", "DN")]["support"] == "stated"
    assert edges[("OTX2", "HI")]["support"] == "hedged"  # "This results in haploinsufficiency.": named next door
    assert edges[("DYRK1A", "HI")]["eye"] is False
    assert rec["edges"] == len(edges) and rec["models"]["check_passes"] == 2
    assert rec["total"]["calls"] == est["estimate"]["calls"][0]  # two readings of one batch
    again = _build(env, tmp_path)  # from the reply cache: no new call
    assert again["total"]["calls"] == 0 and again["edges"] == rec["edges"]
    with pytest.raises(R.CostCap, match="above the cap"):
        _build(env, tmp_path, max_cost_usd=-1)


def test_the_lookup_tools(env, tmp_path, monkeypatch):
    from aiscientist_mcp.retigene_rag.server import server
    from mcp import Client

    _build(env, tmp_path)
    monkeypatch.setenv("RETIGENE_RELATIONS", str(tmp_path / "rel"))

    async def flow():
        async with Client(server, raise_exceptions=True) as c:
            assert "find_mechanisms" in c.instructions
            f = (await c.call_tool("find_mechanisms", {"mechanisms": ["haploinsufficiency"]})).structured_content
            assert f["filters"]["support"] == ["stated"] and set(f["genes"]) == {"PAX6", "PRPF31", "DYRK1A"}
            assert f["table"]["model"] == "offline-test"
            row = next(r for r in f["rows"] if r["gene"] == "PRPF31")
            assert row["best"]["pmid"] == "102" and row["retigene"] == "established AD"
            eye = (await c.call_tool("find_mechanisms", {"mechanisms": ["HI"], "eye": True})).structured_content
            assert set(eye["genes"]) == {"PAX6", "PRPF31"}
            anyh = (await c.call_tool("find_mechanisms", {"mechanisms": ["HI"], "support": ["any"]})).structured_content
            assert {"SOX2", "CRX", "OTX2"} <= set(anyh["genes"])
            # RetiGene's filters: the AD RP genes, and which of them has a DN edge
            j = (await c.call_tool("find_mechanisms", {"mechanisms": ["DN"], "phenotypes": ["RP"],
                                                       "inheritance": ["AD"]})).structured_content  # fmt: skip
            assert j["genes"] == ["RHO"] and j["retigene_group"]["genes"] == 2
            assert j["retigene_group"]["without"] == ["PRPF31"]
            g = (await c.call_tool("find_mechanisms", {"support": ["any"], "group_by": "mechanism"})).structured_content
            assert {x["value"] for x in g["counts"]} == {"HI", "DN"}
            by_alias = await c.call_tool("find_mechanisms", {"genes": ["CORD2"], "support": ["contested"]})
            assert by_alias.structured_content["genes"] == ["CRX"]
            ev = (await c.call_tool("get_mechanism_evidence", {"gene": "CORD2"})).structured_content
            assert ev["found"] and ev["gene"] == "CRX" and "CRX in HGNC" in ev["note"]
            assert [r["counts_as"] for r in ev["rows"]] == ["stated", "against"]
            assert ev["edges"][0]["support"] == "contested"
            none = (await c.call_tool("get_mechanism_evidence", {"gene": "TP53"})).structured_content
            assert none["found"] is False
            bad = await c.call_tool("find_mechanisms", {"mechanisms": ["digenic"]})
            assert bad.is_error

    asyncio.run(flow())


def test_lookups_say_when_there_is_no_table(env):
    from aiscientist_mcp.retigene_rag.server import server
    from mcp import Client

    async def flow():
        async with Client(server, raise_exceptions=True) as c:
            r = await c.call_tool("find_mechanisms", {"mechanisms": ["DN"]})
            assert r.is_error and "no gene-mechanism table" in r.content[0].text

    asyncio.run(flow())


def test_a_build_that_cannot_go_on_writes_no_table(env, tmp_path, monkeypatch):
    from aiscientist_mcp.retigene_rag import model as M

    def complete(*a, **kw):
        def call(messages):
            raise M.RelayStopped("the user's budget is reached")

        return call

    monkeypatch.setattr(M, "complete", complete)
    with pytest.raises(M.RelayStopped, match=r"budget is reached .*no table was written"):
        _build(env, tmp_path)
    assert not (tmp_path / "rel" / R.TABLE).exists()


def test_the_build_tool(env, tmp_path, monkeypatch):
    from aiscientist_mcp.retigene_rag.server import server
    from mcp import Client

    async def flow():
        async with Client(server, raise_exceptions=True) as c:
            assert "build_mechanism_table" in c.instructions
            est = (await c.call_tool("build_mechanism_table", {})).structured_content  # estimate_only by default
            assert est["state"] == "ESTIMATE" and est["build_id"].startswith("mech-") and est["estimate"]["calls"][0]
            assert not (tmp_path / "data" / "retigene-rag" / "relations").exists()
            r = await c.call_tool("find_mechanisms", {"mechanisms": ["DN"]})
            assert r.is_error and "ask the user first" in r.content[0].text
            b = (await c.call_tool("build_mechanism_table", {"estimate_only": False})).structured_content
            assert b["state"] == "COMPLETED" and not b["reused"] and b["build_id"] == est["build_id"]
            assert b["edges"] > 0 and b["edges_by_mechanism"]["DN"]["stated"] == 1 and b["genes_unread"] == 0
            # the lookups of this run read the run's own build when the index holds no table
            f = (await c.call_tool("find_mechanisms", {"mechanisms": ["DN"]})).structured_content
            assert f["genes"] == ["RHO"] and f["table"]["edges"] == b["edges"]
            again = (await c.call_tool("build_mechanism_table", {"estimate_only": False})).structured_content
            assert again["reused"] and again["build_id"] == b["build_id"]
            trial = await c.call_tool("build_mechanism_table", {"estimate_only": False, "genes": ["pax6"]})
            assert trial.structured_content["build_id"] != b["build_id"]
            assert trial.structured_content["genes_with_edges"] == 1
            from aiscientist_mcp.retigene_rag import model as M

            monkeypatch.setitem(M.PRICES, M.OFFLINE, (1e6, 1e6))  # a model priced so the estimate passes the cap
            capped = await c.call_tool("build_mechanism_table", {"estimate_only": False, "genes": ["RHO"]})
            assert capped.is_error and "above the cap" in capped.content[0].text

    asyncio.run(flow())
