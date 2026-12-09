"""The synthetic harness shared by the scgpt-annotation tests."""

import json
import sys

import pytest


@pytest.fixture
def fixture_harness(tmp_path, monkeypatch):
    import anndata as ad
    import numpy as np
    import pandas as pd

    query = tmp_path / "query.h5ad"
    ad.AnnData(
        np.ones((3, 2)), obs=pd.DataFrame(index=["AAA", "BBB", "CCC"]), var=pd.DataFrame(index=["RHO", "ARR3"])
    ).write_h5ad(query)
    model = tmp_path / "model"
    model.mkdir()
    (model / "best_model.pt").write_text("unit-test placeholder, not a model")
    (model / "vocab.json").write_text(json.dumps({"RHO": 1, "ARR3": 2}))
    (model / "id2type.json").write_text('{"0":"Rod","1":"Cone"}')
    (model / "dev_train_args.yml").write_text("fixture: true\n")
    harness = tmp_path / "fixture_harness"
    harness.mkdir()
    (harness / "step1_preprocess.py").write_text(
        "from pathlib import Path\nassert Path('../download/query.h5ad').is_file()\n"
        "assert Path('../download/reference_model/vocab.json').is_file()\n"
    )
    (harness / "step2_inference.py").write_text(
        "from pathlib import Path\np=Path('outdir_step2');p.mkdir()\n"
        "(p/'predictions.csv').write_text('barcode,predictions,confidence\\nAAA,Rod,0.98\\nBBB,Rod,0.95\\nCCC,Cone,0.81\\n')\n"
    )
    for key, value in {
        "AISCI_DATA_DIR": str(tmp_path / "data"),
        "AISCI_EXECUTOR": "inline",
        "SCGPT_DATASET": str(query),
        "SCGPT_MODEL_DIR": str(model),
        "SCGPT_REFACTOR": str(harness),
        "SCGPT_INFERENCE_PYTHON": sys.executable,
        "SCGPT_REQUIRE_CUDA": "0",
    }.items():
        monkeypatch.setenv(key, value)
    return query, model, harness
