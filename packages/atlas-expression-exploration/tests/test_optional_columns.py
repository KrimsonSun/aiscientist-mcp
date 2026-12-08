"""An atlas without a class or region column (HECA's lens files): the groupings it allows are computed,
the others are left out and named, never filled with an unrelated column."""

import asyncio

import pandas as pd
import pytest
from aiscientist_mcp.atlas_expression_exploration import core


def _extract(atlas, tmp_path, obs_cols, name="q"):
    src, _ = atlas
    out = tmp_path / "atlas-expression-exploration" / name
    core.extract(src / "atlas.h5ad", ["LRAT", "RLBP1", "RHO"], out, obs_cols, "Rod,MG,RPE", 1e4, 5)
    pd.DataFrame({"query": ["LRAT"], "atlas_gene": ["LRAT"], "method": ["exact"], "candidates": [""]}).to_csv(
        out / "gene_resolution.tsv", sep="\t", index=False
    )
    return out


@pytest.mark.parametrize(
    "obs_cols,message",
    [
        (",,tissue,donor", "cell-type column"),
        ("majorclass,celltype,tissue", "donor column"),
        ("majorclass,celltype,tissue,", "donor column"),
    ],
)
def test_cell_type_and_donor_columns_are_required(obs_cols, message):
    with pytest.raises(ValueError, match=message):
        core.obs_roles(obs_cols)


def test_empty_positions_are_absent_roles():
    assert core.obs_roles(",cell_type,,donorid") == ("", "cell_type", "", "donorid", [])
    assert core.obs_roles("majorclass,celltype,tissue,donor,sampleid")[4] == ["sampleid"]
    assert set(core.level_keys("", "cell_type", "")) == {"celltype"}
    assert set(core.level_keys("majorclass", "celltype", "")) == {"majorclass", "celltype"}
    assert set(core.level_keys("", "celltype", "tissue")) == {"celltype"}


def test_atlas_without_class_or_region_is_summarized_by_cell_type(atlas, tmp_path):
    q = _extract(atlas, tmp_path, ",celltype,,donor")
    assert sorted(p.name for p in q.glob("summary_*.tsv")) == ["summary_celltype.tsv"]
    ct = pd.read_csv(q / "summary_celltype.tsv", sep="\t")
    assert list(ct.columns[:2]) == ["celltype", "gene"]  # no class column inserted
    top = ct.sort_values("rank_pseudobulk").groupby("gene").head(1).set_index("gene")["celltype"]
    assert top.to_dict() == {"LRAT": "RPE", "RLBP1": "MG", "RHO": "Rod"}

    files, skipped = core.dotplot(q)
    assert [f.rsplit("/", 1)[1] for f in files] == ["dotplot_celltype.pdf", "dotplot_celltype.png"]
    assert skipped == ["No dot plot by class: the atlas has no class column."]
    assert [f.rsplit("/", 1)[1] for f in core.violin(q)] == ["violin_celltype.pdf", "violin_celltype.png"]

    _, text = core.report(q)
    assert "The atlas has no class column, so the results are by cell type (celltype)" in text
    assert "Highest in RPE" in text and "Top cell types" not in text
    assert "dotplot_celltype.png" in text and "dotplot_majorclass" not in text


def test_class_column_with_one_value_draws_no_class_plot(atlas, tmp_path):
    # Lens_scRNA's only class-like column was `dataset`, with one value: a plot by it groups nothing.
    q = _extract(atlas, tmp_path, "sampleid,celltype,tissue,donor")
    files, skipped = core.dotplot(q)
    assert [f.rsplit("/", 1)[1] for f in files] == ["dotplot_celltype.pdf", "dotplot_celltype.png"]
    assert skipped == ["No dot plot by class: its column sampleid has one value (S1) in every cell, "
                       "so it groups nothing."]  # fmt: skip
    _, text = core.report(q)  # a single group has no runner-up to compare with
    assert "The class column (sampleid) has one value, S1, so the results are by cell type" in text
    assert "Highest in RPE" in text


def test_atlas_without_region_keeps_the_class_level(atlas, tmp_path):
    q = _extract(atlas, tmp_path, "majorclass,celltype,,donor")
    assert sorted(p.name for p in q.glob("summary_*.tsv")) == ["summary_celltype.tsv", "summary_majorclass.tsv"]
    files, skipped = core.dotplot(q)
    assert len(files) == 4 and skipped == []
    _, text = core.report(q)
    assert "no region-by-class table" in text and "Top cell types" in text


def test_server_summary_and_plot_say_what_was_left_out(atlas, tmp_path, monkeypatch):
    from aiscientist_mcp.atlas_expression_exploration.server import server
    from aiscientist_mcp.common import jobs
    from mcp import Client

    monkeypatch.setenv("AISCI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AISCI_EXECUTOR", "inline")
    q = _extract(atlas, tmp_path, ",celltype,,donor", name="lens_like")
    jobs.write_state(q, {"state": "COMPLETED", "executor": "inline"})

    async def check():
        async with Client(server, raise_exceptions=True) as client:
            args = {"query_id": q.name, "gene": "LRAT", "top": 1}
            got = (await client.call_tool("get_summary", args)).structured_content
            assert got["level"] == "celltype" and "no class column" in got["note"]
            assert got["rows"][0]["celltype"] == "RPE"
            missing = await client.call_tool("get_summary", args | {"level": "region_class"})
            assert missing.is_error and "no class and region column" in str(missing.content)
            dots = (await client.call_tool("plot_dotplot", {"query_id": q.name})).structured_content
            assert len(dots["files"]) == 2 and dots["skipped"] == [
                "No dot plot by class: the atlas has no class column."
            ]

    asyncio.run(check())
