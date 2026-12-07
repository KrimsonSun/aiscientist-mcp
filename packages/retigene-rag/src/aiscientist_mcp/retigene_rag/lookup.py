"""Single sentences and passages of the corpus, read without loading all of it.

In AiScientist every tool call of this server is a new process in its own Slurm job, and the corpus is
426,706 sentences (228 MB) and 39,563 passages (69 MB) of JSON lines. Loading it was most of a
``verify_genes``, ``record_verdicts`` or ``read_passage`` call: 20 to 49 seconds of a job on HPC3, for a
page of three genes, a check of a few quotes or one passage (a production run of 2026-12-06 made 26 such
calls). These tools need a handful of sentences each.

So the first of them to run on an index writes a look-up into the server's cache folder: each sentence's
id and place in ``sentences.jsonl`` (in the order ``corpus.read_sentences`` keeps them, so a sentence's
row is its place in the loaded corpus), each passage's place in ``chunks.jsonl`` (the first line per
``pmid:chunk``, as ``search.Corpus`` keeps it), and the sentences with recessive or dominant wording whole,
which ``verify_genes`` counts as counter-evidence. Later calls read only the lines they need from the
index itself. The look-up is plain files (no database: the cache may be on a cluster file system), built
in a folder of its own and renamed into place, so two jobs building at once never see half of one. When
it cannot be built (no cache folder, a read-only one), the tools load the corpus as before.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

FORMAT = 1
STEP = 2_000  # rows read before the next row's place is noted


def folder(cache_dir: Path, fingerprint: str) -> Path:
    """Where the look-up of the index with ``fingerprint`` is kept."""
    key = hashlib.sha256(f"{FORMAT}|{fingerprint}".encode()).hexdigest()[:16]
    return Path(cache_dir) / "lookup" / key


def build(sentences: Path, chunks: Path, dest: Path, fingerprint: str) -> Path:
    """Write the look-up of ``sentences`` and ``chunks`` to ``dest`` (a folder) and return it. A folder
    already there is kept: another job built it first."""
    import numpy as np

    from .corpus import fold
    from .source_check import KINDS

    if (dest / "meta.json").is_file():
        return dest
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{time.time_ns()}")
    tmp.mkdir(parents=True)
    try:
        sids, offs, lens, kinds = [], [], [], []
        with Path(sentences).open("rb") as fh, (tmp / "inheritance.jsonl").open("w", encoding="utf-8") as out:
            off = 0
            for line in fh:
                n = len(line)
                try:
                    d = json.loads(line)
                except ValueError:
                    d = None
                if isinstance(d, dict) and str(d.get("text") or "").strip():
                    row = len(sids)
                    sids.append(str(d.get("sid") or ""))
                    offs.append(off)
                    lens.append(n)
                    t = fold(str(d.get("text") or ""))
                    hit = [kind for kind, rx, _ in KINDS if rx.search(t)]
                    if hit:
                        keep = {k: str(d.get(k) or "") for k in ("sid", "pmid", "text", "prev", "next")}
                        out.write(json.dumps({"row": row, "kinds": hit} | keep, ensure_ascii=False) + "\n")
                        kinds.append(row)
                off += n
        # sid -> row by binary search: the ids sorted, each with its row; for an id given twice, the last
        # row (as a dict built over the rows keeps it).
        rows = np.arange(len(sids), dtype=np.int64)
        keys = np.array([s.encode("utf-8") for s in sids] or [b""], dtype=bytes)[: len(sids)]
        order = np.lexsort((rows, keys))
        np.save(tmp / "sid_keys.npy", keys[order])
        np.save(tmp / "sid_rows.npy", rows[order])
        np.save(tmp / "offsets.npy", np.array(offs, dtype=np.int64))
        np.save(tmp / "lengths.npy", np.array(lens, dtype=np.int32))
        pkeys, poffs, plens, seen = [], [], [], set()
        with Path(chunks).open("rb") as fh:
            off = 0
            for line in fh:
                n = len(line)
                try:
                    d = json.loads(line)
                except ValueError:
                    d = None
                if isinstance(d, dict):
                    pmid, text = str(d.get("pmid") or "").strip(), str(d.get("text") or "")
                    key = f"{pmid}:{d.get('chunk')}"
                    if pmid and text.strip() and key not in seen:
                        seen.add(key)
                        pkeys.append(key.encode("utf-8"))
                        poffs.append(off)
                        plens.append(n)
                off += n
        porder = np.argsort(np.array(pkeys or [b""], dtype=bytes)[: len(pkeys)], kind="stable")
        np.save(tmp / "passage_keys.npy", np.array(pkeys or [b""], dtype=bytes)[: len(pkeys)][porder])
        np.save(tmp / "passage_offsets.npy", np.array(poffs, dtype=np.int64)[porder])
        np.save(tmp / "passage_lengths.npy", np.array(plens, dtype=np.int32)[porder])
        meta = {"format": FORMAT, "fingerprint": fingerprint, "sentences": len(sids), "passages": len(pkeys),
                "inheritance": len(kinds), "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}  # fmt: skip
        (tmp / "meta.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
        try:
            tmp.rename(dest)
        except OSError:
            if not (dest / "meta.json").is_file():
                raise
        return dest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Lookup:
    """The look-up in ``path``, over the index files it was built from."""

    def __init__(self, path: Path, sentences: Path, chunks: Path):
        import numpy as np

        self.path = Path(path)
        self.meta = json.loads((self.path / "meta.json").read_text(encoding="utf-8"))
        self.sentences_file, self.chunks_file = Path(sentences), Path(chunks)
        load = lambda name: np.load(self.path / name, mmap_mode="r")  # noqa: E731
        self.sid_keys, self.sid_rows = load("sid_keys.npy"), load("sid_rows.npy")
        self.offsets, self.lengths = load("offsets.npy"), load("lengths.npy")
        self.passage_keys = load("passage_keys.npy")
        self.passage_offsets, self.passage_lengths = load("passage_offsets.npy"), load("passage_lengths.npy")
        self._inheritance: dict[int, dict[str, Any]] | None = None
        self._kinds: dict[str, list[int]] | None = None

    def __len__(self) -> int:
        return int(self.meta["sentences"])

    def row_of(self, sid: str) -> int | None:
        """The row of the corpus sentence ``sid`` (None when the corpus has none)."""
        key = str(sid or "").encode("utf-8")
        if not key or len(self.sid_keys) == 0 or len(key) > self.sid_keys.dtype.itemsize:
            return None
        import numpy as np

        i = int(np.searchsorted(self.sid_keys, key, side="right")) - 1
        return int(self.sid_rows[i]) if i >= 0 and self.sid_keys[i] == key else None

    def sentence(self, row: int) -> dict[str, Any]:
        """The record of the sentence in ``row``, read from ``sentences.jsonl``."""
        if row in self.inheritance():
            return self.inheritance()[row]
        with self.sentences_file.open("rb") as fh:
            fh.seek(int(self.offsets[row]))
            return json.loads(fh.read(int(self.lengths[row])))

    def inheritance(self) -> dict[int, dict[str, Any]]:
        """The sentences with recessive or dominant wording, by row."""
        if self._inheritance is None:
            self._inheritance, self._kinds = {}, {}
            with (self.path / "inheritance.jsonl").open(encoding="utf-8") as fh:
                for line in fh:
                    d = json.loads(line)
                    row = int(d.pop("row"))
                    for kind in d.pop("kinds"):
                        self._kinds.setdefault(kind, []).append(row)
                    self._inheritance[row] = d
        return self._inheritance

    def kinds(self) -> dict[str, list[int]]:
        """The rows of each kind of inheritance statement, in corpus order (``SourceReader.kinds``)."""
        from .source_check import KINDS

        self.inheritance()
        return {kind: list(self._kinds.get(kind, [])) for kind, _, _ in KINDS}

    def passage(self, pmid: str, chunk: int) -> dict[str, Any] | None:
        """The passage ``pmid:chunk`` as ``search.Corpus`` keeps it (None when there is none)."""
        key = f"{str(pmid).strip()}:{int(chunk)}".encode()
        if len(self.passage_keys) == 0 or len(key) > self.passage_keys.dtype.itemsize:
            return None
        import numpy as np

        i = int(np.searchsorted(self.passage_keys, key))
        if i >= len(self.passage_keys) or self.passage_keys[i] != key:
            return None
        with self.chunks_file.open("rb") as fh:
            fh.seek(int(self.passage_offsets[i]))
            row = json.loads(fh.read(int(self.passage_lengths[i])))
        return {"pmid": str(row.get("pmid") or "").strip(), "chunk": row.get("chunk"), "page": row.get("page"),
                "text": str(row.get("text") or "")}  # fmt: skip

    def reader(self, titles: dict[str, str], is_reference):
        """A ``SourceReader`` over this look-up: the same passages, counts and examples as one over the
        loaded corpus."""
        from .source_check import SourceReader

        return SourceReader(_Rows(self), titles, is_reference, pos=_Pos(self), kinds=self.kinds())


class _Rows(Sequence):
    """The corpus' sentences by row, each read when it is asked for."""

    def __init__(self, lookup: Lookup):
        self.lookup = lookup
        self._seen: dict[int, dict[str, Any]] = {}

    def __len__(self) -> int:
        return len(self.lookup)

    def __getitem__(self, row):
        if isinstance(row, slice):
            return [self[i] for i in range(*row.indices(len(self)))]
        row = int(row)
        if row < 0:
            row += len(self)
        if not 0 <= row < len(self):
            raise IndexError(row)
        if row not in self._seen:
            self._seen[row] = self.lookup.sentence(row)
        return self._seen[row]


class _Pos:
    """``sid -> row`` (``SourceReader.pos``), looked up."""

    def __init__(self, lookup: Lookup):
        self.lookup = lookup

    def get(self, sid, default=None):
        row = self.lookup.row_of(sid)
        return default if row is None else row


def open_lookup(index, cache_dir: Path | None) -> Lookup | None:
    """The index's look-up in ``cache_dir``, built on first use; None when there is no cache folder or it
    cannot be written (the caller then loads the corpus)."""
    if cache_dir is None:
        return None
    try:
        dest = folder(cache_dir, index.fingerprint())
        if not (dest / "meta.json").is_file():
            build(index.sentences, index.chunks, dest, index.fingerprint())
        return Lookup(dest, index.sentences, index.chunks)
    except (OSError, ValueError, KeyError):
        return None
