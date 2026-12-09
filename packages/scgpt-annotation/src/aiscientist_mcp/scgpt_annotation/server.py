"""Typed scGPT annotation service; inference stays in the validated GPU environment."""

import json
import re
from functools import wraps
from typing import Annotated, Any

from aiscientist_mcp.common import jobs, tasks
from aiscientist_mcp.common.server import make_server, quiet, run_stdio, tool
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from . import SERVER_NAME
from .settings import COMPARE, CONFIG, admitted, inference_settings, query_path, scientific_python
from .worker import RECORD

server = make_server(
    SERVER_NAME,
    "Reference-based per-cell scGPT annotation. Submit scgpt_annotate, then poll "
    "scgpt_job_status until COMPLETED; the annotation draws the UMAP of its labels and confidence. "
    "scgpt_compare (no GPU, same analysis_id) then sets the labels against the query's clusters or labels "
    "and marker genes. Use the same approved model and inspect species_harmonization. "
    "Cross-species transfer assumes orthology by gene name; confirm glial and vascular labels with markers.",
    strict=True,
)
NAME = re.compile(r"[^\x00-\x1f\x7f]{1,128}")


def expected_errors(fn):
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, PermissionError) as exc:
            # Expected admission/task errors contain no credentials. MCP otherwise
            # masks ValueError and loses the task ID needed to poll failure evidence.
            raise ToolError(str(exc)) from None

    return checked


@tool(server)
@expected_errors
def scgpt_annotate(
    model_dir: Annotated[
        str, Field(strict=True, description="Approved reference model directory; empty uses SCGPT_MODEL_DIR.")
    ] = "",
    dataset: Annotated[
        str, Field(strict=True, description="Query .h5ad inside SCGPT_READ_ROOTS; empty uses SCGPT_DATASET.")
    ] = "",
    analysis_id: str = "default",
    rerun: bool = False,
) -> dict[str, Any]:
    """Transfer per-cell labels and confidence from an approved pretrained reference atlas using the
    validated scGPT harness on a GPU. This is a gene-expression transformer, not an LLM or marker
    naming. A mouse query may use case-folded human gene names: that assumption is reported.
    In the prior mouse-retina validation, neuronal labels agreed better than glia and vascular
    labels; check those classes against independent markers. No model is downloaded or invented.
    The result names two figures: the UMAP of the predicted labels and of the per-cell confidence,
    on the query's own X_umap when it has one, else computed. scgpt_compare then checks the labels.
    Slurm/local returns a task to poll; inline returns when the caller's GPU allocation finishes."""
    with quiet():
        source, model, inputs = admitted(dataset, model_dir)
        settings, harness_files = inference_settings()
        result = tasks.submit(
            CONFIG,
            analysis_id,
            "scgpt_annotate",
            {"dataset": str(source), "model_dir": str(model)},
            inputs=inputs + harness_files,
            settings=settings,
            rerun=rerun,
        )
    if result.get("state") == "FAILED":
        raise ValueError(
            f"scGPT task {result['task_id']} failed: {result.get('error', 'inference failed')}; poll scgpt_job_status for its evidence"
        )
    return result


def annotated(analysis_id):
    """The query and outputs of the analysis' completed annotation, admitted again for this call."""
    ws = tasks.workspace(CONFIG, analysis_id)
    record_file = jobs.managed_file(ws, RECORD)
    artifacts = tasks.confined_child(ws, "artifacts")
    data = tasks.confined_child(artifacts, "data")
    predictions = tasks.confined_child(data, "scgpt_predictions.csv")
    if not record_file.is_file() or not predictions.is_file():
        raise ValueError(
            f"analysis {analysis_id!r} has no completed scGPT annotation; run scgpt_annotate with this analysis_id first"
        )
    record = json.loads(record_file.read_text())
    source = query_path(record["dataset"])
    if tasks.input_stat([str(source)]) != record["dataset_identity"]:
        raise ValueError("the query changed after its annotation; run scgpt_annotate again")
    inputs = [str(source), str(predictions)]
    umap = tasks.confined_child(data, "scgpt_umap.csv")
    if umap.is_file():
        inputs.append(str(umap))
    return inputs


def checked_names(values, what, limit):
    values = list(values or [])
    if len(values) > limit or any(not isinstance(v, str) or not NAME.fullmatch(v.strip()) for v in values):
        raise ValueError(f"{what}: at most {limit} names of 1 to 128 printable characters")
    return [v.strip() for v in values]


@tool(server)
@expected_errors
def scgpt_compare(
    analysis_id: str = "default",
    reference: Annotated[
        list[str] | None,
        Field(
            description="obs columns of the query to compare with, clusters or labels (e.g. leiden, majorclass). "
            "Empty: the columns named leiden, louvain, seurat_clusters, cluster(s), majorclass, cell_type, "
            "celltype, annotation or subclass, else Leiden clusters computed here."
        ),
    ] = None,
    markers: Annotated[
        dict[str, list[str]] | None,
        Field(
            description="Marker genes by cell type, e.g. {'Rod': ['RHO', 'NRL'], 'Muller glia': ['RLBP1', 'GLUL']}. "
            "Empty: the top 3 genes of each group of the first reference column."
        ),
    ] = None,
    rerun: bool = False,
) -> dict[str, Any]:
    """Check scGPT labels against the query's own clusters or labels and marker genes, without a GPU.
    Run after scgpt_annotate COMPLETED, with the same analysis_id; cells are joined by barcode.
    Per reference column: a contingency table, the agreement (majority agreement, adjusted Rand index,
    normalised mutual information, the groups whose cells split across labels, exact name agreement,
    which is rough since taxonomies name classes differently) and a heatmap; for the first column the
    UMAP of the reference beside the predicted labels and the confidence by group; a dot plot and table
    of marker genes by predicted label. Agreement with clusters is not accuracy."""
    with quiet():
        columns = checked_names(reference, "reference", 10)
        genes = {}
        for group, names in (markers or {}).items():
            [group] = checked_names([group], "markers", 1)
            genes[group] = checked_names(names, f"markers[{group!r}]", 30)
        if len(genes) > 40:
            raise ValueError("markers: at most 40 cell types")
        inputs = annotated(analysis_id)
        python = scientific_python()
        result = tasks.submit(
            COMPARE,
            analysis_id,
            "scgpt_compare",
            {"reference": columns, "markers": genes},
            inputs=inputs,
            settings={"python": python, "python_identity": tasks.input_stat([python])},
            rerun=rerun,
        )
    if result.get("state") == "FAILED":
        raise ValueError(
            f"scGPT comparison task {result['task_id']} failed: {result.get('error', 'comparison failed')}; "
            "poll scgpt_job_status for its evidence"
        )
    return result


@tool(server)
@expected_errors
def scgpt_job_status(analysis_id: str, task_id: str) -> dict[str, Any]:
    """Poll an annotation or comparison task. COMPLETED includes predictions_csv, label counts and
    species provenance, or the comparison; FAILED includes the error. Do not describe a queued, failed
    or missing task as an annotation."""
    with quiet():
        config = COMPARE if task_id.startswith("scgpt_compare-") else CONFIG
        return tasks.status(config, analysis_id, task_id)


def main():
    run_stdio(server)


if __name__ == "__main__":
    main()
