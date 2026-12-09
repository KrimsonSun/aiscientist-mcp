"""UMAP figures of an annotation and its comparison with the query's groups and markers.

The harness is synthetic (labels written from the query's own classes, one class mislabelled on
purpose); it checks the join, the counts and the files, not scGPT.
"""

import json
import os
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

STEP2 = """
import anndata as ad, numpy as np, pandas as pd
from pathlib import Path
a = ad.read_h5ad('../download/query.h5ad')
names = {'Rod': 'Rod', 'Cone': 'S_Cone', 'MG': 'Astrocyte'}
labels = [names[c] for c in a.obs['majorclass'].astype(str)]
confidence = np.where(a.obs['majorclass'].astype(str).to_numpy() == 'MG', 0.42, 0.97)
frame = pd.DataFrame({'barcode': a.obs_names, 'predictions': labels, 'confidence': confidence})
frame = frame.iloc[5:].sample(frac=1.0, random_state=1)  # shuffled, five cells never labelled
p = Path('outdir_step2'); p.mkdir()
frame.to_csv(p / 'predictions.csv', index=False)
"""


def make_query(path, *, umap=True, classes=True, cells_per_class=30):
    import anndata as ad
    import numpy as np
    import pandas as pd

    random = np.random.default_rng(0)
    genes = ["RHO", "NRL", "GNAT1", "OPN1SW", "ARR3", "GNAT2", "RLBP1", "GLUL", "VIM"] + [f"G{i}" for i in range(31)]
    blocks, kinds = [], []
    for k, kind in enumerate(("Rod", "Cone", "MG")):
        counts = random.poisson(1.0, size=(cells_per_class, len(genes))).astype(np.float32)
        counts[:, 3 * k : 3 * k + 3] += random.poisson(20.0, size=(cells_per_class, 3))
        blocks.append(counts)
        kinds += [kind] * cells_per_class
    x = np.vstack(blocks)
    obs = pd.DataFrame(index=[f"cell{i:03d}-1" for i in range(x.shape[0])])
    if classes:
        obs["majorclass"] = pd.Categorical(kinds)
    obs["nFeature_RNA"] = (x > 0).sum(axis=1).astype(int)
    a = ad.AnnData(x, obs=obs, var=pd.DataFrame(index=genes))
    if umap:
        centres = {"Rod": (0, 0), "Cone": (10, 0), "MG": (5, 8)}
        a.obsm["X_umap"] = np.array([centres[k] for k in kinds], dtype=float) + random.normal(0, 1, (x.shape[0], 2))
    a.write_h5ad(path)
    return a


@pytest.fixture
def harness(fixture_harness, tmp_path):
    query, model, harness = fixture_harness
    (harness / "step2_inference.py").write_text(STEP2)
    make_query(query)
    return query, model, harness


def files(root, folder):
    return sorted(p.name for p in (root / folder).iterdir()) if (root / folder).is_dir() else []


def test_annotation_draws_labels_and_confidence_on_the_query_umap(harness):
    from aiscientist_mcp.scgpt_annotation.server import scgpt_annotate

    result = scgpt_annotate(analysis_id="figures")
    assert result["state"] == "COMPLETED", result
    assert result["figures"] == ["figures/scgpt_umap_labels.png", "figures/scgpt_umap_confidence.png"]
    assert result["embedding"] == {"source": "input", "key": "X_umap"}
    assert result["cells_without_prediction"] == 5 and result["predictions_not_in_query"] == 0
    assert result["confidence"]["fraction_below_0.5"] == round(30 / 85, 3)
    root = Path(result["artifact_root"])
    assert files(root, "figures") == ["scgpt_umap_confidence.png", "scgpt_umap_labels.png"]
    assert all((root / f).stat().st_size > 10_000 for f in result["figures"])
    import pandas as pd

    umap = pd.read_csv(root / "data" / "scgpt_umap.csv")
    assert len(umap) == 90 and list(umap.columns) == ["barcode", "umap1", "umap2"]


def test_a_query_without_umap_gets_one_computed(harness):
    from aiscientist_mcp.scgpt_annotation.server import scgpt_annotate

    query, _, _ = harness
    make_query(query, umap=False)
    result = scgpt_annotate(analysis_id="computed")
    assert result["state"] == "COMPLETED", result
    assert result["embedding"]["source"] == "computed"
    assert "counts" in result["embedding"]["expression"]
    assert len(result["figures"]) == 2


def test_compare_with_the_query_classes_and_markers(harness):
    from aiscientist_mcp.scgpt_annotation.server import scgpt_annotate, scgpt_compare

    with pytest.raises(ToolError, match="no completed scGPT annotation"):
        scgpt_compare(analysis_id="compare")
    scgpt_annotate(analysis_id="compare")
    result = scgpt_compare(analysis_id="compare")
    assert result["state"] == "COMPLETED", result
    assert result["cells_compared"] == 85 and result["cells_without_prediction"] == 5
    [reference] = result["references"]
    assert reference["column"] == "majorclass" and not reference["computed"]
    # Every class maps to one label: perfect agreement by structure, none by name but Rod.
    assert reference["majority_agreement"] == 1.0 and reference["adjusted_rand_index"] == 1.0
    assert reference["low_agreement_groups"] == []
    groups = {g["group"]: g for g in reference["groups_by_size"]}
    assert groups["MG"]["top_label"] == "Astrocyte" and groups["MG"]["median_confidence"] == 0.42
    assert result["markers"]["source"].startswith("the top 3 genes of each majorclass group")
    assert set(result["markers"]["markers"]) == {"Rod", "Cone", "MG"}
    root = Path(result["artifact_root"])
    assert files(root, "figures") == [
        "scgpt_confidence_by_majorclass.png",
        "scgpt_marker_dotplot.png",
        "scgpt_umap_confidence.png",
        "scgpt_umap_labels.png",
        "scgpt_umap_vs_majorclass.png",
        "scgpt_vs_majorclass_heatmap.png",
    ]
    import pandas as pd

    confusion = pd.read_csv(root / "tables" / "scgpt_vs_majorclass_confusion.csv", index_col=0)
    assert confusion.loc["MG", "Astrocyte"] == 30 and int(confusion.to_numpy().sum()) == 85
    full = json.loads((root / "tables" / "scgpt_comparison.json").read_text())
    assert full["details"]["majorclass"]["labels"][0]["top_group"] in {"Rod", "Cone", "MG"}

    asked = scgpt_compare(
        analysis_id="compare", markers={"Rod": ["Rho", "NRL"], "Muller glia": ["RLBP1", "GLUL", "NOTAGENE"]}
    )
    assert asked["markers"]["source"] == "as asked" and asked["markers"]["missing_genes"] == ["NOTAGENE"]
    assert asked["markers"]["markers"] == {"Rod": ["RHO", "NRL"], "Muller glia": ["RLBP1", "GLUL"]}
    table = pd.read_csv(root / "tables" / "scgpt_marker_expression.csv")
    rlbp1 = table[(table["gene"] == "RLBP1")].set_index("label")["fraction_expressing"]
    assert rlbp1["Astrocyte"] > 0.9 and table[table["label"] == "Astrocyte"]["n_cells"].iloc[0] == 30

    with pytest.raises(ToolError, match="no obs column"):
        scgpt_compare(analysis_id="compare", reference=["leiden"])
    with pytest.raises(ToolError, match="reference"):
        scgpt_compare(analysis_id="compare", reference=["bad\nname"])


def test_compare_computes_clusters_when_the_query_has_none(harness):
    from aiscientist_mcp.scgpt_annotation.server import scgpt_annotate, scgpt_compare

    query, _, harness_dir = harness
    make_query(query, classes=False)
    step2 = (harness_dir / "step2_inference.py").read_text()
    (harness_dir / "step2_inference.py").write_text(
        step2.replace("a.obs['majorclass'].astype(str)", "pd.Series(['Rod'] * 30 + ['Cone'] * 30 + ['MG'] * 30)")
    )
    scgpt_annotate(analysis_id="no-classes")
    result = scgpt_compare(analysis_id="no-classes")
    assert result["state"] == "COMPLETED", result
    [reference] = result["references"]
    assert reference["column"] == "leiden_computed" and reference["computed"]
    assert "Leiden clusters computed" in result["reference_choice"]["chosen"]
    assert reference["adjusted_rand_index"] > 0.8


def test_annotating_again_removes_the_earlier_comparison(harness):
    from aiscientist_mcp.scgpt_annotation.server import scgpt_annotate, scgpt_compare

    scgpt_annotate(analysis_id="again")
    root = Path(scgpt_compare(analysis_id="again")["artifact_root"])
    assert (root / "tables" / "scgpt_vs_majorclass_confusion.csv").is_file()
    scgpt_annotate(analysis_id="again", rerun=True)
    assert files(root, "tables") == []
    assert files(root, "figures") == ["scgpt_umap_confidence.png", "scgpt_umap_labels.png"]


def test_compare_runs_without_the_gpu_request(harness, monkeypatch):
    from aiscientist_mcp.scgpt_annotation.settings import COMPARE, CONFIG

    monkeypatch.setenv("AISCI_EXECUTOR", "slurm")
    assert "--gres=gpu:1" in CONFIG.settings().slurm
    assert "gpu" not in COMPARE.settings().slurm
    monkeypatch.setenv("AISCI_SLURM", "--partition=gpu --gres=gpu:1")
    assert "gpu" not in COMPARE.settings().slurm
    monkeypatch.setenv("SCGPT_COMPARE_SLURM", "--partition=standard --mem=8G")
    assert COMPARE.settings().slurm == COMPARE.settings().slurm_fallback == "--partition=standard --mem=8G"


def test_figures_script_runs_without_the_mcp_package(harness, tmp_path):
    """figures.py runs in the scientific interpreter, where the MCP package is not installed."""
    import subprocess

    from aiscientist_mcp.scgpt_annotation import worker

    query, _, _ = harness
    predictions = tmp_path / "p.csv"
    predictions.write_text("barcode,predictions,confidence\ncell000-1,Rod,0.9\ncell031-1,,0.2\n")
    script = Path(worker.__file__).with_name("figures.py")
    report = tmp_path / "r.json"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    command = [sys.executable, "-I", str(script), "umap", "--query", str(query), "--predictions", str(predictions)]
    subprocess.run(
        [*command, "--out", str(tmp_path / "out"), "--report", str(report)],
        check=True,
        env=env,
        cwd=tmp_path,
    )
    record = json.loads(report.read_text())
    assert record["cells_with_prediction"] == 2 and record["cells_without_prediction"] == 88
