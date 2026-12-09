"""Figures and comparisons of scGPT predictions, run with the scientific interpreter.

    python figures.py umap    --query Q.h5ad --predictions P.csv --out ARTIFACTS --report R.json
    python figures.py compare --query Q.h5ad --predictions P.csv --out ARTIFACTS --report R.json
                              [--umap U.csv] [--reference '["majorclass"]'] [--markers '{"Rod": ["RHO"]}']

`umap` draws the predicted labels and the per-cell confidence on the query's own `obsm["X_umap"]`
when it has one, else on a UMAP computed here (log-normalised counts, highly variable genes, PCA,
neighbours). `compare` sets the predicted labels against the query's clusters or labels and marker
genes: a contingency table per reference column, an agreement summary, figures.

Predictions are joined to the query by barcode, never by position. This file runs in the image's
scientific environment (Python 3.10, scanpy 1.11), not in the MCP runtime.
"""

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

UNLABELLED = "not labelled"
# Columns that hold a query's own clusters or cell-type labels, in the order they are preferred.
REFERENCE_COLUMNS = (
    "leiden",
    "louvain",
    "seurat_clusters",
    "clusters",
    "cluster",
    "majorclass",
    "cell_type",
    "celltype",
    "cell_type_annotation",
    "annotation",
    "subclass",
)
MAX_REFERENCES = 3
MAX_GROUPS = 500


def read_predictions(path):
    table = pd.read_csv(path)
    if not {"predictions", "prediction"} & set(table.columns):
        raise ValueError("predictions.csv has no prediction column")
    label = "predictions" if "predictions" in table.columns else "prediction"
    barcode = next((c for c in ("barcode", "cell", "index") if c in table.columns), table.columns[0])
    values = table[label].astype(object).where(table[label].notna(), "")
    labels = [str(v).strip() or "unknown" for v in values]
    out = pd.DataFrame({"label": labels}, index=pd.Index(table[barcode].astype(str).to_numpy(), dtype=object))
    confidence = next((c for c in ("confidence", "score", "prob") if c in table.columns), None)
    if confidence:
        out["confidence"] = pd.to_numeric(table[confidence], errors="coerce").to_numpy(dtype=float)
    if out.index.duplicated().any():
        raise ValueError("predictions.csv names a barcode more than once")
    return out


def read_query(path):
    import anndata as ad

    adata = ad.read_h5ad(path)
    adata.obs_names = pd.Index([str(name) for name in adata.obs_names], dtype=object)
    if adata.obs_names.duplicated().any():
        raise ValueError("the query repeats a cell barcode; predictions cannot be joined by barcode")
    return adata


def join(adata, predictions):
    """The query's cells that have a prediction, in the query's order, with the counts of each side."""
    inside = adata.obs_names.isin(predictions.index)
    if not inside.any():
        raise ValueError("no barcode of predictions.csv is a cell of the query")
    return inside, {
        "cells_in_query": int(adata.n_obs),
        "cells_with_prediction": int(inside.sum()),
        "cells_without_prediction": int((~inside).sum()),
        "predictions_not_in_query": int((~predictions.index.isin(adata.obs_names)).sum()),
    }


def log_normalised(adata):
    """A copy of X, log-normalised when it holds counts; the record says which."""
    import anndata as ad
    import scanpy as sc
    from scipy import sparse

    x = adata.X
    x = x.astype(np.float32) if sparse.issparse(x) else np.asarray(x, dtype=np.float32)
    values = x.data if sparse.issparse(x) else x.ravel()
    sample = values[:2_000_000]
    sample = sample[sample != 0]
    counts = bool(sample.size) and bool(np.all(sample >= 0)) and bool(np.all(np.mod(sample, 1) == 0))
    copy = ad.AnnData(
        X=x.copy(),
        obs=pd.DataFrame(index=adata.obs_names.copy()),
        var=pd.DataFrame(index=pd.Index([str(v) for v in adata.var_names], dtype=object)),
    )
    if counts:
        sc.pp.normalize_total(copy, target_sum=1e4)
        sc.pp.log1p(copy)
        return copy, "X holds counts: normalised to 10,000 per cell and log1p"
    return copy, "X is not integer counts: used as given (assumed log-normalised)"


def neighbours(adata, record):
    """PCA (the query's own X_pca when present) and a neighbour graph on a log-normalised copy."""
    import scanpy as sc

    if adata.n_obs < 10:
        raise ValueError(f"{adata.n_obs} cells are too few to compute a neighbour graph")
    copy, how = log_normalised(adata)
    record["expression"] = how
    if "X_pca" in adata.obsm and np.isfinite(np.asarray(adata.obsm["X_pca"], dtype=float)).all():
        copy.obsm["X_pca"] = np.asarray(adata.obsm["X_pca"], dtype=float)
        record["pca"] = "the query's obsm['X_pca']"
    else:
        sc.pp.filter_genes(copy, min_cells=1)
        top = min(2000, copy.n_vars)
        sc.pp.highly_variable_genes(copy, n_top_genes=top, flavor="seurat")
        reduced = copy[:, copy.var["highly_variable"].to_numpy()].copy()
        sc.pp.scale(reduced, max_value=10)
        components = max(2, min(50, reduced.n_obs - 1, reduced.n_vars - 1))
        sc.pp.pca(reduced, n_comps=components, random_state=0)
        copy.obsm["X_pca"] = reduced.obsm["X_pca"]
        record["pca"] = f"{components} components of {reduced.n_vars} highly variable genes (seurat flavour, scaled)"
    n_neighbors = min(15, adata.n_obs - 1)
    sc.pp.neighbors(copy, n_neighbors=n_neighbors, use_rep="X_pca", random_state=0)
    record["neighbours"] = f"{n_neighbors} neighbours"
    return copy


def embedding(adata):
    """The query's own UMAP when it has a finite one, else a UMAP computed with a fixed seed."""
    import scanpy as sc

    if "X_umap" in adata.obsm:
        xy = np.asarray(adata.obsm["X_umap"], dtype=float)
        if xy.ndim == 2 and xy.shape[1] >= 2 and np.isfinite(xy[:, :2]).all():
            return xy[:, :2], {"source": "input", "key": "X_umap"}
    record = {"source": "computed"}
    copy = neighbours(adata, record)
    sc.tl.umap(copy, random_state=0)
    record["umap"] = "scanpy umap, random_state 0"
    return np.asarray(copy.obsm["X_umap"], dtype=float)[:, :2], record


def colours(n):
    import matplotlib

    if n <= 10:
        base = list(matplotlib.colormaps["tab10"].colors)
    elif n <= 20:
        base = list(matplotlib.colormaps["tab20"].colors)
    else:
        try:
            from scanpy.plotting.palettes import default_102 as base
        except ImportError:
            base = [matplotlib.colormaps["gist_ncar"](i / n) for i in range(n)]
    return [base[i % len(base)] for i in range(n)]


def point_size(n):
    return float(min(40.0, max(1.0, 120000.0 / max(n, 1))))


def categorical(ax, xy, values, title, order=None):
    """Scatter coloured by category, most frequent first in the legend; unlabelled cells grey."""
    values = pd.Series(np.asarray(values, dtype=object), dtype=object)
    counts = values[values != UNLABELLED].value_counts()
    order = [c for c in (order or list(counts.index)) if c in counts.index]
    size = point_size(len(values))
    missing = (values == UNLABELLED).to_numpy()
    if missing.any():
        ax.scatter(xy[missing, 0], xy[missing, 1], s=size, c="#cccccc", linewidths=0, rasterized=True)
    for category, colour in zip(order, colours(len(order)), strict=True):
        mask = (values == category).to_numpy()
        ax.scatter(
            xy[mask, 0],
            xy[mask, 1],
            s=size,
            color=colour,
            linewidths=0,
            rasterized=True,
            label=f"{category} ({mask.sum()})",
        )
    if missing.any():
        ax.scatter([], [], s=size, c="#cccccc", label=f"{UNLABELLED} ({int(missing.sum())})")
    columns = max(1, int(np.ceil((len(order) + int(missing.any())) / 28)))
    ax.legend(
        loc="center left",
        bbox_to_anchor=(1.01, 0.5),
        frameon=False,
        fontsize=7 if len(order) > 20 else 8,
        markerscale=max(1.0, 6.0 / np.sqrt(size)),
        ncol=columns,
        handletextpad=0.2,
        columnspacing=0.8,
    )
    tidy(ax, title)
    return columns


def tidy(ax, title):
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("UMAP 1")
    ax.set_ylabel("UMAP 2")
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def save(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    import matplotlib.pyplot as plt

    plt.close(fig)


def umap(args):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out = Path(args.out)
    predictions = read_predictions(args.predictions)
    adata = read_query(args.query)
    inside, cells = join(adata, predictions)
    xy, record = embedding(adata)
    labels = np.full(adata.n_obs, UNLABELLED, dtype=object)
    labels[inside] = predictions.loc[adata.obs_names[inside], "label"].to_numpy(dtype=object)
    figures = []

    k = len(set(labels[inside]))
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    columns = categorical(ax, xy, labels, f"scGPT predicted labels ({int(inside.sum())} cells, {k} labels)")
    fig.set_size_inches(6.5 + 2.2 * columns, 5.5)
    save(fig, out / "figures" / "scgpt_umap_labels.png")
    figures.append("figures/scgpt_umap_labels.png")

    confidence = None
    if "confidence" in predictions.columns:
        confidence = np.full(adata.n_obs, np.nan)
        confidence[inside] = predictions.loc[adata.obs_names[inside], "confidence"].to_numpy(dtype=float)
        known = np.isfinite(confidence)
        fig, ax = plt.subplots(figsize=(6.8, 5.5))
        size = point_size(adata.n_obs)
        if (~known).any():
            ax.scatter(xy[~known, 0], xy[~known, 1], s=size, c="#cccccc", linewidths=0, rasterized=True)
        # Low confidence drawn last, on top, where it can be seen.
        order = np.where(known)[0][np.argsort(-confidence[known], kind="stable")]
        points = ax.scatter(
            xy[order, 0],
            xy[order, 1],
            s=size,
            c=confidence[order],
            cmap="viridis",
            vmin=0,
            vmax=1,
            linewidths=0,
            rasterized=True,
        )
        fig.colorbar(points, ax=ax, fraction=0.04, pad=0.02, label="confidence")
        values = confidence[known]
        tidy(
            ax,
            f"scGPT confidence (median {np.median(values):.2f}; {np.mean(values < 0.5):.0%} of cells below 0.5)",
        )
        save(fig, out / "figures" / "scgpt_umap_confidence.png")
        figures.append("figures/scgpt_umap_confidence.png")

    (out / "data").mkdir(parents=True, exist_ok=True)
    coordinates = pd.DataFrame({"barcode": adata.obs_names, "umap1": xy[:, 0], "umap2": xy[:, 1]})
    coordinates.to_csv(out / "data" / "scgpt_umap.csv", index=False)
    report = {"figures": figures, "embedding": record, "umap_csv": "data/scgpt_umap.csv", **cells}
    if confidence is not None and np.isfinite(confidence).any():
        values = confidence[np.isfinite(confidence)]
        report["confidence"] = summary(values)
    return report


def summary(values):
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if not values.size:
        return {}
    return {
        "median": round(float(np.median(values)), 3),
        "mean": round(float(np.mean(values)), 3),
        "fraction_below_0.5": round(float(np.mean(values < 0.5)), 3),
    }


def safe(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name)).strip("._") or "reference"


def candidates(adata):
    """obs columns that could serve as clusters or labels: 2 to MAX_GROUPS distinct values."""
    found = []
    for column in adata.obs.columns:
        series = adata.obs[column]
        if isinstance(series.dtype, pd.CategoricalDtype) or not pd.api.types.is_numeric_dtype(series):
            limit = MAX_GROUPS
        elif pd.api.types.is_integer_dtype(series) and not pd.api.types.is_bool_dtype(series):
            limit = 100  # integer cluster numbers, not counts
        else:
            continue
        if 2 <= series.nunique(dropna=True) <= limit:
            found.append(str(column))
    return found


def references(adata, requested, record):
    if requested:
        unknown = [c for c in requested if c not in adata.obs.columns]
        if unknown:
            raise ValueError(f"the query has no obs column {unknown}; columns that hold groups: {candidates(adata)}")
        record["chosen"] = "as asked"
        return list(dict.fromkeys(requested))
    usable = set(candidates(adata))
    found = [c for c in REFERENCE_COLUMNS if c in usable][:MAX_REFERENCES]
    if found:
        record["chosen"] = "found in the query by name"
        return found
    return []


def leiden(adata, record):
    import scanpy as sc

    graph = neighbours(adata, record)
    sc.tl.leiden(graph, resolution=1.0, random_state=0, flavor="igraph", n_iterations=2, directed=False)
    record["chosen"] = "the query has no clusters or labels: Leiden clusters computed (resolution 1.0, igraph)"
    return graph.obs["leiden"].astype(str).to_numpy(dtype=object)


def agreement(reference, labels, confidence):
    from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

    table = pd.crosstab(pd.Series(reference, name="reference"), pd.Series(labels, name="scgpt_label"))
    table = table.loc[table.sum(axis=1).sort_values(ascending=False, kind="stable").index]
    groups = []
    for group, row in table.iterrows():
        mask = reference == group
        groups.append(
            {
                "group": str(group),
                "n_cells": int(row.sum()),
                "top_label": str(row.idxmax()),
                "purity": round(float(row.max() / row.sum()), 3),
                "median_confidence": (
                    round(float(np.nanmedian(confidence[mask])), 3)
                    if confidence is not None and np.isfinite(confidence[mask]).any()
                    else None
                ),
            }
        )
    per_label = []
    for label in table.columns:
        column = table[label]
        per_label.append(
            {
                "label": str(label),
                "n_cells": int(column.sum()),
                "top_group": str(column.idxmax()),
                "share": round(float(column.max() / column.sum()), 3),
            }
        )
    per_label.sort(key=lambda row: -row["n_cells"])
    lower_ref = pd.Series(reference).astype(str).str.lower().to_numpy()
    lower_lab = pd.Series(labels).astype(str).str.lower().to_numpy()
    summary_row = {
        "cells": len(reference),
        "groups": int(table.shape[0]),
        "labels": int(table.shape[1]),
        "majority_agreement": round(float(table.max(axis=1).sum() / table.to_numpy().sum()), 3),
        "adjusted_rand_index": round(float(adjusted_rand_score(reference, labels)), 3),
        "normalized_mutual_information": round(float(normalized_mutual_info_score(reference, labels)), 3),
        "exact_name_agreement": round(float(np.mean(lower_ref == lower_lab)), 3),
        "low_agreement_groups": [g["group"] for g in groups if g["purity"] < 0.5],
    }
    return table, groups, per_label, summary_row


def label_order(table):
    """Predicted labels ordered by the reference group most of their cells fall in, then by size."""
    rank = {group: i for i, group in enumerate(table.index)}
    keyed = [(rank[table[label].idxmax()], -int(table[label].sum()), str(label)) for label in table.columns]
    return [label for _, _, label in sorted(keyed)]


def heatmap(table, column, path):
    import matplotlib.pyplot as plt

    order = label_order(table)
    table = table[order]
    fractions = table.div(table.sum(axis=1), axis=0).to_numpy(dtype=float)
    rows, cols = fractions.shape
    fig, ax = plt.subplots(figsize=(max(6.0, 0.32 * cols + 3.0), max(3.0, 0.32 * rows + 2.2)))
    image = ax.imshow(fractions, cmap="Blues", vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(cols))
    ax.set_xticklabels(order, rotation=90, fontsize=7 if cols > 30 else 8)
    ax.set_yticks(range(rows))
    ax.set_yticklabels([str(g) for g in table.index], fontsize=8)
    ax.set_xlabel("scGPT predicted label")
    ax.set_ylabel(column)
    if rows * cols <= 600:
        counts = table.to_numpy()
        for i in range(rows):
            for j in range(cols):
                if counts[i, j]:
                    ax.text(
                        j,
                        i,
                        str(int(counts[i, j])),
                        ha="center",
                        va="center",
                        fontsize=6,
                        color="white" if fractions[i, j] > 0.6 else "black",
                    )
    fig.colorbar(image, ax=ax, fraction=0.03, pad=0.02, label=f"fraction of the {column} group")
    ax.set_title(f"scGPT labels within each {column} group (cell counts)", fontsize=10)
    save(fig, path)


def side_by_side(xy, reference, labels, column, path):
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(13, 5.5), layout="constrained")
    left = categorical(axes[0], xy, reference, f"{column}")
    right = categorical(axes[1], xy, labels, "scGPT predicted label")
    fig.set_size_inches(10 + 2.2 * (left + right), 5.5)
    save(fig, path)


def confidence_boxes(reference, confidence, column, path):
    import matplotlib.pyplot as plt

    frame = pd.DataFrame({"group": reference, "confidence": confidence}).dropna()
    if frame.empty:
        return False
    order = frame.groupby("group")["confidence"].median().sort_values().index.tolist()
    data = [frame.loc[frame["group"] == g, "confidence"].to_numpy() for g in order]
    fig, ax = plt.subplots(figsize=(max(5.0, 0.35 * len(order) + 2.5), 4.2))
    ax.boxplot(data, showfliers=True, flierprops={"markersize": 2})
    ax.set_xticks(range(1, len(order) + 1))
    ax.set_xticklabels([f"{g} ({len(d)})" for g, d in zip(order, data, strict=True)], rotation=90, fontsize=8)
    ax.axhline(0.5, color="#999999", linewidth=0.8, linestyle="--")
    ax.set_ylim(0, 1.02)
    ax.set_ylabel("scGPT confidence")
    ax.set_xlabel(column)
    ax.set_title(f"scGPT confidence by {column} group", fontsize=10)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    save(fig, path)
    return True


def resolve_markers(requested, var_names):
    exact = set(var_names)
    upper = {}
    for name in var_names:
        upper.setdefault(name.upper(), []).append(name)
    resolved, missing, seen = {}, [], set()
    for group, genes in requested.items():
        found = []
        for gene in genes:
            gene = str(gene).strip()
            name = gene if gene in exact else (upper.get(gene.upper()) or [None])[0]
            if name is None:
                missing.append(gene)
            elif name not in seen:
                seen.add(name)
                found.append(name)
        if found:
            resolved[str(group)] = found
    return resolved, missing


MARKER_RULE = (
    "the top {n} genes of each {column} group against the rest (scanpy Wilcoxon on at most 1,000 cells per "
    "group; log2 fold change at least 1 and expressed in at least 25% of the group's cells; ribosomal and "
    "mitochondrial genes left out)"
)


def top_markers(expression, reference, per_group=3, limit=45):
    """The top genes of each reference group against the rest, at most `limit` genes in all."""
    import scanpy as sc

    reference = np.asarray(reference, dtype=object)
    sizes = pd.Series(reference).value_counts()
    groups = [str(g) for g in sizes.index if sizes[g] >= 3]
    if len(groups) < 2:
        return {}
    # The ranking only chooses which genes to show; a sample keeps it quick on a large query.
    random = np.random.default_rng(0)
    keep = []
    for group in sizes.index:
        cells = np.where(reference == group)[0]
        keep.extend(cells if len(cells) <= 1000 else random.choice(cells, 1000, replace=False))
    keep = np.sort(np.asarray(keep, dtype=int))
    frame = expression[keep].copy()
    frame.obs["reference"] = pd.Categorical([str(v) for v in reference[keep]])
    names = pd.Series([str(v) for v in frame.var_names])
    frame = frame[:, ~names.str.match(r"^(MT-|RPL|RPS|MRPL|MRPS)", case=False).to_numpy()].copy()
    sc.pp.filter_genes(frame, min_cells=3)
    sc.tl.rank_genes_groups(frame, "reference", groups=groups, reference="rest", method="wilcoxon", pts=True)
    markers, seen, total = {}, set(), 0
    for group in groups:
        table = sc.get.rank_genes_groups_df(frame, group)
        good = table[(table["logfoldchanges"] >= 1) & (table["pct_nz_group"] >= 0.25)]
        genes = [str(g) for g in good["names"] if str(g) not in seen][:per_group]
        if not genes:
            continue
        if total + len(genes) > limit:
            break
        seen.update(genes)
        markers[group] = genes
        total += len(genes)
    return markers


def marker_table(expression, labels, markers):
    from scipy import sparse

    rows = []
    genes = [g for gs in markers.values() for g in gs]
    index = {name: i for i, name in enumerate(expression.var_names)}
    x = expression.X[:, [index[g] for g in genes]]
    x = x.toarray() if sparse.issparse(x) else np.asarray(x)
    group_of = {g: group for group, gs in markers.items() for g in gs}
    for label in pd.unique(labels):
        mask = labels == label
        block = x[mask]
        for j, gene in enumerate(genes):
            rows.append(
                {
                    "label": str(label),
                    "n_cells": int(mask.sum()),
                    "marker_group": group_of[gene],
                    "gene": gene,
                    "mean_expression": round(float(block[:, j].mean()), 4),
                    "fraction_expressing": round(float((block[:, j] > 0).mean()), 4),
                }
            )
    return pd.DataFrame(rows)


def dotplot(expression, labels, markers, order, path, title):
    import scanpy as sc

    frame = expression.copy()
    frame.obs["scGPT label"] = pd.Categorical(labels, categories=order)
    plot = sc.pl.dotplot(
        frame,
        var_names=markers,
        groupby="scGPT label",
        categories_order=order,
        standard_scale="var",
        title=title,
        show=False,
        return_fig=True,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    plot.savefig(str(path), dpi=150, bbox_inches="tight")
    import matplotlib.pyplot as plt

    plt.close("all")


def compare(args):
    import matplotlib

    matplotlib.use("Agg")

    out = Path(args.out)
    requested = json.loads(args.reference or "[]")
    asked_markers = json.loads(args.markers or "{}")
    predictions = read_predictions(args.predictions)
    query = read_query(args.query)
    inside, cells = join(query, predictions)
    adata = query[inside].copy()
    barcodes = adata.obs_names
    labels = predictions.loc[barcodes, "label"].to_numpy(dtype=object)
    confidence = predictions.loc[barcodes, "confidence"].to_numpy(dtype=float) if "confidence" in predictions else None

    record = {}
    columns = references(adata, requested, record)
    values = {c: adata.obs[c] for c in columns}
    computed = None
    if not columns:
        computed = "leiden_computed"
        values = {computed: pd.Series(leiden(adata, record), index=barcodes)}
        columns = [computed]

    (out / "tables").mkdir(parents=True, exist_ok=True)
    figures, tables, results, details = [], [], [], {}
    for column in columns:
        series = values[column]
        known = series.notna().to_numpy()
        reference = series.astype(object).to_numpy()[known]
        reference = np.array([str(v) for v in reference], dtype=object)
        table, groups, per_label, row = agreement(
            reference, labels[known], confidence[known] if confidence is not None else None
        )
        name = safe(column)
        table.to_csv(out / "tables" / f"scgpt_vs_{name}_confusion.csv")
        tables.append(f"tables/scgpt_vs_{name}_confusion.csv")
        heatmap(table, column, out / "figures" / f"scgpt_vs_{name}_heatmap.png")
        figures.append(f"figures/scgpt_vs_{name}_heatmap.png")
        results.append(
            {
                "column": column,
                "computed": column == computed,
                "cells_without_value": int((~known).sum()),
                **row,
                "groups_by_size": groups[:20],
            }
        )
        details[column] = {"groups": groups, "labels": per_label, "summary": row}

    primary = columns[0]
    primary_values = values[primary]
    known = primary_values.notna().to_numpy()
    primary_reference = np.array([str(v) for v in primary_values.astype(object).to_numpy()], dtype=object)

    xy = None
    if args.umap and Path(args.umap).is_file():
        coordinates = pd.read_csv(args.umap, dtype={"barcode": str}).set_index("barcode")
        if coordinates.index.isin(barcodes).sum() == len(barcodes):
            xy = coordinates.loc[barcodes, ["umap1", "umap2"]].to_numpy(dtype=float)
    if xy is None and "X_umap" in adata.obsm:
        xy = np.asarray(adata.obsm["X_umap"], dtype=float)[:, :2]
    if xy is not None and np.isfinite(xy).all():
        shown = np.where(known, primary_reference, UNLABELLED)
        side_by_side(xy, shown, labels, primary, out / "figures" / f"scgpt_umap_vs_{safe(primary)}.png")
        figures.append(f"figures/scgpt_umap_vs_{safe(primary)}.png")

    if confidence is not None and confidence_boxes(
        primary_reference[known],
        confidence[known],
        primary,
        out / "figures" / f"scgpt_confidence_by_{safe(primary)}.png",
    ):
        figures.append(f"figures/scgpt_confidence_by_{safe(primary)}.png")

    expression, how = log_normalised(adata)
    marker_record = {"expression": how}
    if asked_markers:
        markers, missing = resolve_markers(asked_markers, list(expression.var_names))
        marker_record.update(source="as asked", missing_genes=missing)
    else:
        markers = top_markers(expression[known].copy(), primary_reference[known])
        marker_record["source"] = MARKER_RULE.format(n=3, column=primary)
    marker_record["genes"] = sum(len(g) for g in markers.values())
    if markers:
        table = marker_table(expression, labels, markers)
        table.to_csv(out / "tables" / "scgpt_marker_expression.csv", index=False)
        tables.append("tables/scgpt_marker_expression.csv")
        crossed = pd.crosstab(primary_reference[known], labels[known])
        order = label_order(crossed.loc[crossed.sum(axis=1).sort_values(ascending=False, kind="stable").index])
        order += [label for label in pd.unique(labels) if label not in order]
        dotplot(
            expression,
            labels,
            markers,
            order,
            out / "figures" / "scgpt_marker_dotplot.png",
            "Marker genes by scGPT predicted label",
        )
        figures.append("figures/scgpt_marker_dotplot.png")
    else:
        marker_record["note"] = "no marker gene could be used; no dot plot"
    marker_record["markers"] = markers

    report = {
        **cells,
        "cells_compared": len(barcodes),
        "references": results,
        "reference_choice": record,
        "markers": marker_record,
        "figures": figures,
        "tables": [*tables, "tables/scgpt_comparison.json"],
    }
    if confidence is not None:
        report["confidence"] = summary(confidence)
    full = {**report, "details": details}
    (out / "tables" / "scgpt_comparison.json").write_text(json.dumps(full, indent=2, allow_nan=False))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("umap", "compare"))
    parser.add_argument("--query", required=True)
    parser.add_argument("--predictions", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--umap", default="")
    parser.add_argument("--reference", default="[]")
    parser.add_argument("--markers", default="{}")
    args = parser.parse_args(argv)
    report = umap(args) if args.command == "umap" else compare(args)
    Path(args.report).write_text(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
