"""Which names the scan takes as genes, and the terms every curation reads (RCHENLAB/AiScientist #152,
item 4). The two faulty rows of the held-out sheet are here: FH in PMID 30905644, a paper on complement factor
H, and GCNT2, matched by its previous symbol ``II``. The sentences are made up after the ones in the sheet."""

import csv
import json

import pytest

from .conftest import sentences_of

PASSAGES = [
    # the sheet's FH: the paper is about CFH, and FH is its protein
    (
        "30905644",
        0,
        9,
        "Rare variants in CFH were found in early-onset macular drusen. These variants result in "
        "haploinsufficiency of FH and FHL-1.",
    ),
    # FH as its own gene, fumarate hydratase: still a gene
    (
        "700",
        0,
        2,
        "Haploinsufficiency of FH causes hereditary leiomyomatosis in this family. Fumarate hydratase "
        "activity was half of the normal level.",
    ),
    # the sheet's GCNT2: the Roman numeral II, a previous symbol of GCNT2
    (
        "701",
        0,
        4,
        "The level of COX II mRNA in patient II-2 was one third of controls. This is consistent with "
        "haploinsufficiency of SURF1.",
    ),
    # CI is an alias of NDUFB6 and a confidence interval here
    ("702", 0, 5, "The odds ratio for carriers of a haploinsufficiency allele of PAX6 was 2.1 (95% CI 1.2-3.4)."),
    # an approved symbol that reads as a Roman numeral is a gene
    ("703", 0, 1, "Haploinsufficiency of DCC causes congenital mirror movements."),
    # found by a phrase of the reworded question only
    ("704", 0, 3, "Heterozygous loss of TSC2 causes retinal hamartomas in this family."),
    # a sentence that names its gene is not filed under the gene of the sentence before it
    (
        "705",
        0,
        2,
        "RAX is expressed in the optic vesicle. The function of RAX2 appears to be sensitive to gene dosage.",
    ),
    # a sentence that names no gene (Frizzled-4 is the protein) keeps its neighbour's gene
    ("706", 0, 3, "FZD4 variants were found in families with FEVR. Frizzled-4 haploinsufficiency causes the disease."),
    # HSF, the Human Splicing Finder, is an alias of IL6
    (
        "707",
        0,
        4,
        "TPP1 variants were screened in this cohort. Loss of one copy reduced the transcript by half. Splice "
        "effects were predicted with HSF.",
    ),
    # PAP is an alias of two genes: it names no single gene, so the neighbour's gene stays
    ("708", 0, 5, "LRP5 variants were found in two families. Haploinsufficiency was confirmed by PAP staining."),
]
HGNC = [("FH", "", ""), ("CFH", "HF|FHL1", ""), ("GCNT2", "IGNT", "II"), ("SURF1", "", ""), ("NDUFB6", "CI|B17", ""),
        ("PAX6", "AN2", ""), ("DCC", "", ""), ("TSC2", "", ""), ("COX8A", "VIII", ""), ("RAX", "", ""),
        ("RAX2", "", ""), ("FZD4", "", ""), ("TPP1", "CLN2", ""), ("IL6", "HSF|BSF2", ""), ("LRP5", "", ""),
        ("REG3A", "PAP", ""), ("PAPOLA", "PAP", "")]  # fmt: skip


@pytest.fixture
def loaded(tmp_path, monkeypatch):
    from aiscientist_mcp.retigene_rag import curate
    from aiscientist_mcp.retigene_rag.settings import Settings

    root = tmp_path / "names_index"
    (root / "mechanism_cache").mkdir(parents=True)
    with (root / "mechanism_cache" / "chunks.jsonl").open("w") as fh:
        for pmid, chunk, page, text in PASSAGES:
            fh.write(json.dumps({"pmid": pmid, "chunk": chunk, "page": page, "text": text}) + "\n")
    with (root / "mechanism_cache" / "sentences.jsonl").open("w") as fh:
        for pmid, chunk, page, text in PASSAGES:
            ss = sentences_of(text)
            for k, s in enumerate(ss):
                fh.write(json.dumps({"sid": f"{pmid}:{chunk}:{k}", "pmid": pmid, "chunk": chunk, "sent": k,
                                     "page": page, "text": s, "prev": ss[k - 1] if k else "",
                                     "next": ss[k + 1] if k + 1 < len(ss) else ""}) + "\n")  # fmt: skip
    with (root / "hgnc_complete_set.txt").open("w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["symbol", "alias_symbol", "prev_symbol", "status"])
        for sym, alias, prev in HGNC:
            w.writerow([sym, alias, prev, "Approved"])
    monkeypatch.setenv("RETIGENE_INDEX", str(root))
    monkeypatch.setenv("AISCI_DATA_DIR", str(tmp_path / "data"))
    return curate.Loaded(Settings.from_env().index.check())


def test_roman_numerals_are_not_gene_names(loaded):
    from aiscientist_mcp.retigene_rag import corpus as C

    assert all(C.is_roman(x) for x in ("II", "III", "IV", "VIII", "XII", "CI", "DCC"))
    assert not any(C.is_roman(x) for x in ("FH", "PAX6", "IIII", "ii", "RP2", ""))
    # a numeral is never an alias or a previous symbol, with a table or without one
    assert not C.is_gene("II", loaded.known) and not C.is_gene("CI", loaded.known) and not C.is_gene("II")
    assert loaded.hgnc.norm("II") == ("II", "unknown") and loaded.hgnc.norm("VIII") == ("VIII", "unknown")
    assert loaded.hgnc.norm("IGNT") == ("GCNT2", "alias") and loaded.hgnc.norm("B17") == ("NDUFB6", "alias")
    # an approved symbol that reads as a numeral is kept
    assert C.is_gene("DCC", loaded.known) and loaded.hgnc.norm("DCC") == ("DCC", "ok")


def test_scan_files_no_sentence_under_a_numeral_or_another_genes_protein(loaded):
    from aiscientist_mcp.retigene_rag import curate

    _, _, found = curate.find(loaded, [])
    merged = found["merged"]
    by_gene = {g: sorted(h.sid for h in hits) for g, hits in merged.items()}
    assert "GCNT2" not in by_gene and "NDUFB6" not in by_gene  # II and CI
    assert by_gene["SURF1"] == ["701:0:1"] and by_gene["PAX6"] == ["702:0:0"] and by_gene["DCC"] == ["703:0:0"]
    # FH: not in the paper on complement factor H, whose sentence stays under CFH; still a gene in its own paper
    assert by_gene["FH"] == ["700:0:0", "700:0:1"]
    assert by_gene["CFH"] == ["30905644:0:1"]
    # CFH, FZD4, TPP1 and LRP5 are named next to their sentence, not in it
    assert found["genes_named_nearby_only"] == 4 and found["genes"] == len(by_gene) == 10


def test_a_neighbours_gene_only_for_a_sentence_that_names_no_gene(loaded, monkeypatch):
    from aiscientist_mcp.retigene_rag import corpus as C
    from aiscientist_mcp.retigene_rag import curate

    _, _, found = curate.find(loaded, [])
    by_gene = {g: sorted(h.sid for h in hits) for g, hits in found["merged"].items()}
    assert by_gene["RAX2"] == ["705:0:1"] and "RAX" not in by_gene  # the sentence names RAX2, the gene it is about
    assert by_gene["FZD4"] == ["706:0:1"]  # "Frizzled-4" is no gene name: the neighbour's FZD4 stays
    assert by_gene["TPP1"] == ["707:0:1"]  # no gene in the sentence: the previous sentence's gene stays
    assert by_gene["LRP5"] == ["708:0:1"]  # PAP is two genes in HGNC, so it names none
    assert "REG3A" not in by_gene and "PAPOLA" not in by_gene
    assert C.names_one_gene("CLN2", loaded.hgnc) and not C.names_one_gene("PAP", loaded.hgnc)
    assert C.names_one_gene("anything", None)  # without a table every name counts
    # the scan revision is part of the rules digest, so a curation kept before this rule is made again
    before = curate.rules_digest()
    monkeypatch.setattr(C, "SCAN_REVISION", C.SCAN_REVISION + 1)
    assert curate.rules_digest() != before


def test_hsf_is_the_splicing_finder_not_il6(loaded):
    from aiscientist_mcp.retigene_rag import corpus as C
    from aiscientist_mcp.retigene_rag import curate

    assert not C.is_gene("HSF", loaded.known) and C.is_gene("IL6", loaded.known)
    assert "IL6" not in curate.find(loaded, [])[2]["merged"]


def test_the_reworded_phrases_are_read_by_every_curation(loaded):
    from aiscientist_mcp.retigene_rag import corpus as C
    from aiscientist_mcp.retigene_rag import curate

    terms, _, found = curate.find(loaded, [])
    floor = {t.text: t.n_sentences for t in terms if t.source == "floor"}
    assert list(floor) == ["dosage wording", *C.DOSAGE_PHRASES] and len(terms) == 5
    assert floor["heterozygous loss"] == 1 and floor["one copy is lost"] == 0
    assert [h.sid for h in found["merged"]["TSC2"]] == ["704:0:0"]  # no caller term, and no "haploinsufficiency"
    # a caller's term that is one of the phrases is not read twice, and its own terms follow
    terms, _, again = curate.find(loaded, ["Heterozygous loss", "hamartoma"])
    assert [(t.text, t.source) for t in terms[5:]] == [("hamartoma", "agent")]
    assert again["sentences"] == found["sentences"]
    assert "heterozygous loss" in "\x1f".join(C.DOSAGE_PHRASES) and curate.rules_digest() == curate.rules_digest()
