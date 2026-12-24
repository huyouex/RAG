"""ingest.py 的测试。不需要真实 PDF，直接用假的"每页文字"来测。

运行：python -m pytest tests -q
"""

from src.ingest import (
    Sentence,
    build_chunks,
    chunk_sentences,
    clean_pages,
    split_sentences,
)

HEADER = "示例科技股份有限公司 2025 年年度报告"


def fake_pages():
    return [
        f"{HEADER}\n第一节 重要提示\n本公司董事会保证年度报告内容的真实、准确、完\n整。\n1",
        f"{HEADER}\n报告期内，公司实现营业收入 120.5 亿元，同比增长\n15.3%。净利润为 8.2 亿元。\n2",
        f"{HEADER}\n公司面临的主要风险包括原材料价格波动；汇率风险！\n3",
        f"{HEADER}\n未来公司将继续加大研发投入。\n- 4 -",
    ]


def test_clean_removes_header_and_page_numbers():
    cleaned = clean_pages(fake_pages())
    joined = "\n".join(cleaned)
    assert HEADER not in joined
    for n in ["\n1", "\n2", "- 4 -"]:
        assert not joined.endswith(n)


def test_clean_joins_broken_lines():
    cleaned = clean_pages(fake_pages())
    # "完\n整。" 被 PDF 换行打断，应该接回成 "完整。"
    assert "真实、准确、完整。" in cleaned[0]
    assert "同比增长15.3%。" in cleaned[1]


def test_split_sentences_keeps_page_numbers():
    sentences = split_sentences(clean_pages(fake_pages()))
    by_text = {s.text: s.page for s in sentences}
    assert by_text["净利润为 8.2 亿元。"] == 2
    assert by_text["汇率风险！"] == 3


def test_chunks_respect_size_and_never_cut_sentences():
    sentences = [Sentence("句" * 30 + "。", page=i // 5 + 1) for i in range(40)]
    chunks = chunk_sentences(sentences, chunk_size=100, overlap=40)
    for group in chunks:
        assert sum(len(s.text) for s in group) <= 100
        # 每个句子都是完整的（以句号结尾）
        assert all(s.text.endswith("。") for s in group)


def test_overlap_repeats_tail_of_previous_chunk():
    # 每句 6 个字，overlap=12 正好能带上上一个 chunk 的最后 2 句
    sentences = [Sentence(f"第{i:02d}句话。", page=1) for i in range(30)]
    chunks = chunk_sentences(sentences, chunk_size=30, overlap=12)
    assert len(chunks) > 1
    for prev, nxt in zip(chunks, chunks[1:]):
        assert [s.text for s in nxt[:2]] == [s.text for s in prev[-2:]]


def test_overlong_sentence_is_hard_split():
    chunks = chunk_sentences([Sentence("数" * 250, page=7)], chunk_size=100, overlap=20)
    assert [sum(len(s.text) for s in g) for g in chunks] == [100, 100, 50]


def test_build_chunks_records_page_range():
    chunks = build_chunks(fake_pages(), source="demo", chunk_size=60, overlap=0)
    assert chunks[0].id == "demo#0000"
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 4
    assert all(c.n_chars <= 60 for c in chunks)
