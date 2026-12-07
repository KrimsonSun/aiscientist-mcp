"""The corpus' look-up (retigene-rag 0.0.10): verify_genes, record_verdicts and read_passage read the few
sentences they need through it instead of loading the corpus in every call, and see the same corpus."""

import asyncio
import json
import os

from aiscientist_mcp.retigene_rag import corpus as C
from aiscientist_mcp.retigene_rag import lookup, search
from aiscientist_mcp.retigene_rag.settings import Settings
from aiscientist_mcp.retigene_rag.source_check import SourceReader


def _both(index_root, tmp_path):
    idx = Settings.from_env().index
    sentences = C.read_sentences(idx.sentences)
    found = lookup.open_lookup(idx, tmp_path / "cache")
    titles = {"1": "x"}
    return sentences, SourceReader(sentences, titles), found, found.reader(titles, None)


def test_the_look_up_reader_sees_what_the_loaded_corpus_shows(env, index, tmp_path):
    sentences, full, found, quick = _both(index, tmp_path)
    assert len(found) == len(sentences) and quick.kinds == full.kinds
    for s in sentences:
        sid = s["sid"]
        assert quick.text_of(sid) == full.text_of(sid) == s["text"]
        assert quick.passage(sid, 2, 2) == full.passage(sid, 2, 2)
    assert quick.text_of("9:9:9") == full.text_of("9:9:9") == ""
    for names in (["PAX6"], ["PRPF31", "PRP31"], ["ABCA4"], ["NOPE"]):
        assert quick.inheritance(names) == full.inheritance(names)


def test_passages_are_read_as_the_loaded_corpus_keeps_them(env, index, tmp_path):
    idx = Settings.from_env().index
    c = search.Corpus.load(idx.sentences, idx.chunks)
    found = lookup.open_lookup(idx, tmp_path / "cache")
    assert found.meta["passages"] == len(c.passages)
    for p in c.passages:
        assert found.passage(p["pmid"], p["chunk"]) == p
    assert found.passage("1", 999) is None and found.passage("", 0) is None


def test_a_sentence_given_twice_is_found_where_the_loaded_corpus_finds_it(tmp_path):
    lines = [{"sid": "1:0:0", "pmid": "1", "text": "First."}, {"sid": "1:0:1", "pmid": "1", "text": " "},
             "not json", {"sid": "1:0:0", "pmid": "1", "text": "Again, homozygous."},
             {"sid": "2:0:0", "pmid": "2", "text": "Autosomal dominant ﬁndings."}]  # fmt: skip
    path = tmp_path / "sentences.jsonl"
    path.write_text("".join((json.dumps(x) if isinstance(x, dict) else x) + "\n" for x in lines), encoding="utf-8")
    (tmp_path / "chunks.jsonl").write_text("", encoding="utf-8")
    sentences = C.read_sentences(path)
    full = SourceReader(sentences)
    found = lookup.Lookup(lookup.build(path, tmp_path / "chunks.jsonl", tmp_path / "l", "f"), path,
                          tmp_path / "chunks.jsonl")  # fmt: skip
    quick = found.reader({}, None)
    assert len(found) == 3 and quick.kinds == full.kinds
    assert quick.text_of("1:0:0") == full.text_of("1:0:0") == "Again, homozygous."
    assert quick.text_of("2:0:0") == "Autosomal dominant ﬁndings." and quick.passage("2:0:0") == full.passage("2:0:0")


def test_it_is_built_once_and_reused(env, index, tmp_path):
    idx = Settings.from_env().index
    first = lookup.open_lookup(idx, tmp_path / "cache")
    stamp = os.stat(first.path / "meta.json").st_mtime_ns
    again = lookup.open_lookup(idx, tmp_path / "cache")
    assert again.path == first.path and os.stat(again.path / "meta.json").st_mtime_ns == stamp
    assert [p.name for p in (tmp_path / "cache" / "lookup").iterdir()] == [first.path.name]  # no half-built folder


def test_without_a_writable_cache_the_tools_load_the_corpus(env, index, tmp_path, monkeypatch):
    from aiscientist_mcp.retigene_rag import server as srv
    from mcp import Client

    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder", encoding="utf-8")
    monkeypatch.setenv("RETIGENE_CACHE", str(blocked))
    assert lookup.open_lookup(Settings.from_env().index, blocked) is None

    async def flow():
        async with Client(srv.server, raise_exceptions=True) as c:
            got = (await c.call_tool("read_passage", {"pmid": "101", "chunk": 0})).structured_content
            assert got["pmid"] == "101" and got["text"]

    asyncio.run(flow())


def test_read_passage_answers_the_same_through_the_look_up(env, index):
    from aiscientist_mcp.retigene_rag import server as srv
    from mcp import Client

    cfg = Settings.from_env()
    idx, c = srv._search_corpus(cfg)
    want = search.read_passage(c, "101", 0, srv._manifest(str(idx.manifest), idx.fingerprint()))

    async def flow():
        async with Client(srv.server, raise_exceptions=True) as cl:
            return (await cl.call_tool("read_passage", {"pmid": "101", "chunk": 0})).structured_content

    assert asyncio.run(flow()) == want and srv._lookup(cfg) is not None
