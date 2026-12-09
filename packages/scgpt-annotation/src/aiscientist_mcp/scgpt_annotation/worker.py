"""Original harmonization and validated step1/step2 inference inside a GPU allocation, the UMAP
figures of its predictions, and their comparison with the query's clusters and markers (no GPU)."""

import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from aiscientist_mcp.common import jobs
from aiscientist_mcp.common.tasks import confined_child, input_stat, worker_main

from .settings import CONFIG, admitted, inference_settings, query_path, scientific_python

# The annotation's query, kept beside (not inside) the deliverables: a host path is not a result.
RECORD = "annotation.json"
# Files of scgpt_compare under artifacts/: an annotation made again leaves none of the earlier ones.
COMPARE_OUTPUTS = {
    "figures": ("scgpt_vs_", "scgpt_umap_vs_", "scgpt_confidence_by_", "scgpt_marker_"),
    "tables": ("scgpt_",),
}


def label_counts(csv_path):
    """The original gateway aggregation; accepts predictions or prediction columns."""
    n = 0
    counts = {}
    with Path(csv_path).open(newline="") as fh:
        reader = csv.DictReader(fh)
        if not {"predictions", "prediction"} & set(reader.fieldnames or []):
            raise ValueError("predictions.csv has no prediction column")
        col = "predictions" if "predictions" in (reader.fieldnames or []) else "prediction"
        for row in reader:
            n += 1
            label = (row.get(col) or "").strip() or "unknown"
            counts[label] = counts.get(label, 0) + 1
    if not n:
        raise ValueError("predictions.csv contains no cells")
    return n, dict(sorted(counts.items(), key=lambda kv: kv[1], reverse=True))


def scientific_env(work, extra=None):
    # Scanpy imports cached Numba functions. A read-only SIF and unmounted home provide no
    # writable default cache, even when CUDA is ready.
    cache = confined_child(work, "numba-cache")
    cache.mkdir(exist_ok=True)
    config = confined_child(work, "matplotlib")
    config.mkdir(exist_ok=True)
    env = os.environ | {"MPLBACKEND": "Agg", **(extra or {})}
    env.setdefault("NUMBA_CACHE_DIR", str(cache))
    env.setdefault("MPLCONFIGDIR", str(config))
    return env


def clear(artifacts, outputs):
    for folder, prefixes in outputs.items():
        directory = artifacts / folder
        if directory.is_dir() and not directory.is_symlink():
            for path in directory.iterdir():
                if path.name.startswith(prefixes) and (path.is_file() or path.is_symlink()):
                    path.unlink()


def run_figures(python, env, command, report, *arguments):
    """figures.py in the scientific environment; its JSON report, or (None, the error's last line)."""
    script = Path(__file__).resolve().with_name("figures.py")
    report.unlink(missing_ok=True)
    done = subprocess.run(
        [python, str(script), command, *arguments, "--report", str(report)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.stderr:
        print(done.stderr[-20000:], file=sys.stderr, flush=True)
    if done.returncode == 0 and report.is_file():
        return json.loads(report.read_text()), ""
    lines = [line.strip() for line in (done.stderr or "").splitlines() if line.strip()]
    return None, (lines[-1] if lines else f"figures.py {command} exited with {done.returncode}")[:600]


def execute(request, ws):
    if request["operation"] == "scgpt_compare":
        return compare(request, ws)
    args, settings = request["arguments"], request["settings"]
    source, model, _ = admitted(args["dataset"], args["model_dir"])
    current, _ = inference_settings()
    if settings != current:
        raise ValueError("inference settings changed after submission; submit a new task")
    work = confined_child(ws, "work")
    work.mkdir(exist_ok=True)
    out = confined_child(work, "scgpt")
    out.mkdir(exist_ok=True)
    artifacts = confined_child(ws, "artifacts")
    artifacts.mkdir(exist_ok=True)
    data = confined_child(artifacts, "data")
    data.mkdir(exist_ok=True)
    # A new annotation replaces the earlier one's figures and comparison, also when it fails.
    jobs.managed_file(ws, RECORD).unlink(missing_ok=True)
    clear(artifacts, {**COMPARE_OUTPUTS, "figures": ("scgpt_",), "data": ("scgpt_umap",)})
    python = settings["python"]
    env = scientific_env(
        work,
        {
            "SCGPT_REFACTOR": settings["harness"],
            "WANDB_MODE": "offline",
            "WANDB_SILENT": "true",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        },
    )
    if settings["require_cuda"]:
        subprocess.run(
            [python, "-c", "import torch; assert torch.cuda.is_available(), 'scGPT requires a CUDA GPU allocation'"],
            env=env,
            check=True,
        )
    package = Path(__file__).resolve().parent
    harmonized = confined_child(out, "query_harmonized.h5ad")
    report = confined_child(out, "species_harmonization.json")
    harmonized.unlink(missing_ok=True)
    subprocess.run(
        [python, str(package / "harmonize.py"), str(source), str(model / "vocab.json"), str(harmonized), str(report)],
        env=env,
        check=True,
    )
    actual = harmonized if harmonized.exists() else source
    predictions = confined_child(out, "predictions.csv")
    predictions.unlink(missing_ok=True)
    subprocess.run(
        [python, str(package / "infer.py"), "--input", str(actual), "--model", str(model), "--out", str(out)],
        env=env,
        check=True,
    )
    if not predictions.is_file() or predictions.is_symlink():
        raise ValueError("scGPT inference produced no regular predictions.csv")
    n_cells, counts = label_counts(predictions)
    destination = confined_child(data, "scgpt_predictions.csv")
    shutil.copyfile(predictions, destination)
    harmonization = json.loads(report.read_text())
    shutil.copyfile(report, confined_child(data, "species_harmonization.json"))
    compatibility = confined_child(out, "input_compatibility.json")
    input_compatibility = json.loads(compatibility.read_text())
    shutil.copyfile(compatibility, confined_child(data, "input_compatibility.json"))
    jobs.write_json(ws, RECORD, {"dataset": str(source), "dataset_identity": input_stat([str(source)])})
    result = {
        "status": "ok",
        "tool": "scgpt_annotate",
        "n_cells": n_cells,
        "n_cell_types": len(counts),
        "label_counts": counts,
        "predictions_csv": str(destination),
        "model_dir": str(model),
        "species_harmonization": harmonization,
        "input_compatibility": input_compatibility,
    }
    # The figures belong to the annotation; a figure that cannot be drawn does not undo the labels.
    report, error = run_figures(
        python,
        env,
        "umap",
        confined_child(out, "figures.json"),
        "--query",
        str(source),
        "--predictions",
        str(destination),
        "--out",
        str(artifacts),
    )
    if report is None:
        result.update(figures=[], figures_error=error)
    else:
        result.update(
            figures=report["figures"],
            embedding=report["embedding"],
            umap_csv=str(artifacts / report["umap_csv"]),
            confidence=report.get("confidence", {}),
            cells_without_prediction=report["cells_without_prediction"],
            predictions_not_in_query=report["predictions_not_in_query"],
        )
    return {**result, "artifact_root": str(artifacts)}


def compare(request, ws):
    """The scgpt_compare task: the annotation's labels against the query's groups and markers."""
    args, settings = request["arguments"], request["settings"]
    record_file = jobs.managed_file(ws, RECORD)
    if not record_file.is_file():
        raise ValueError("this analysis has no completed scGPT annotation; run scgpt_annotate first")
    record = json.loads(record_file.read_text())
    source = query_path(record["dataset"])
    if settings.get("python") != scientific_python():
        raise ValueError("the scientific interpreter changed after submission; submit a new task")
    artifacts = confined_child(ws, "artifacts")
    predictions = confined_child(confined_child(artifacts, "data"), "scgpt_predictions.csv")
    umap = confined_child(confined_child(artifacts, "data"), "scgpt_umap.csv")
    work = confined_child(ws, "work")
    work.mkdir(exist_ok=True)
    clear(artifacts, COMPARE_OUTPUTS)
    report, error = run_figures(
        settings["python"],
        scientific_env(work),
        "compare",
        confined_child(work, "compare.json"),
        "--query",
        str(source),
        "--predictions",
        str(predictions),
        "--out",
        str(artifacts),
        "--umap",
        str(umap) if umap.is_file() else "",
        "--reference",
        json.dumps(args.get("reference") or []),
        "--markers",
        json.dumps(args.get("markers") or {}),
    )
    if report is None:
        raise ValueError(f"comparison failed: {error}")
    return {"status": "ok", "tool": "scgpt_compare", **report, "artifact_root": str(artifacts)}


def main():
    worker_main(CONFIG, execute)


if __name__ == "__main__":
    main()
