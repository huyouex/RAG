"""把年报 PDF 读出来、清洗、切成 chunk，存成 jsonl。

整体流程（每一步都是一个函数，方便单独测试和替换）：

    load_pdf        PDF -> 每页一段文字（保留页码，后面回答要引用"第几页"）
    clean_pages     去掉每页都重复的页眉页脚、单独的页码行，把被 PDF 硬换行打断的句子接回去
    split_sentences 按中文句末标点切成句子，每句记住自己来自哪一页
    chunk_sentences 把句子攒成 chunk（不切断句子），相邻 chunk 之间留 overlap
    ingest_file     把上面串起来，写到 data/chunks/<文件名>.jsonl

用法（在仓库根目录运行）：

    python -m src.ingest data/raw
    python -m src.ingest data/raw --chunk-size 400 --overlap 80

已知不足（留给第 1 周自己观察、第 4 周做实验）：
    - pypdf 读表格会把格子拼成一串数字，表格内容检索效果会差。
    - 扫描版 PDF（图片）读不出文字，需要 OCR，这里直接跳过并提示。
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List

from pypdf import PdfReader

# 句末标点：遇到这些就认为一句话结束了。
# 中文 PDF 里分号也经常用来分隔并列的长句，所以一并算上。
SENTENCE_END = "。！？；!?;"

# 一行如果以这些字符结尾，说明这一行本身是完整的，不用和下一行拼接。
LINE_END_OK = SENTENCE_END + "：:"

# 只有页码的行，比如 "12"、"- 12 -"、"12 / 230"、"第 12 页"
PAGE_NUMBER_LINE = re.compile(r"^\s*(第\s*)?[-—]?\s*\d+\s*[-—]?\s*(页)?\s*(/\s*\d+)?\s*$")


def normalize_line(raw: str) -> str:
    """把一行里连续的空白压成一个空格，去掉首尾空白。"""
    return re.sub(r"\s+", " ", raw).strip()


@dataclass
class Sentence:
    text: str
    page: int  # 从 1 开始数，和 PDF 阅读器里看到的页码一致


@dataclass
class Chunk:
    id: str
    source: str
    page_start: int
    page_end: int
    text: str
    n_chars: int


# ---------------------------------------------------------------------------
# 1. 读取
# ---------------------------------------------------------------------------

def load_pdf(path: Path) -> List[str]:
    """返回每一页的原始文字，列表下标 i 对应第 i+1 页。"""
    reader = PdfReader(str(path))
    return [page.extract_text() or "" for page in reader.pages]


# ---------------------------------------------------------------------------
# 2. 清洗
# ---------------------------------------------------------------------------

def find_repeated_lines(pages: List[str], min_ratio: float = 0.5, edge: int = 2) -> set:
    """找出在一半以上页面都出现的行，通常就是页眉页脚（比如"XX 股份有限公司 2025 年年度报告"）。

    为什么用"出现比例"而不是写死公司名：这样换一家公司的年报也能直接用。
    只看每页开头和结尾各 edge 行：页眉页脚只会出现在那里，
    这样正文里碰巧重复的句子（比如"单位：元"）不会被误删。
    """
    if len(pages) < 4:  # 页数太少时比例没有意义，干脆不删
        return set()
    counter: Counter = Counter()
    for page in pages:
        lines = [normalize_line(line) for line in page.splitlines() if line.strip()]
        counter.update(set(lines[:edge] + lines[-edge:]))
    threshold = len(pages) * min_ratio
    return {line for line, n in counter.items() if n >= threshold}


def join_broken_lines(lines: List[str]) -> str:
    """PDF 会在排版换行的地方插入换行符，把一句话切成两行。

    规则：上一行如果不是以句末标点结尾，就直接和下一行拼起来（中文不需要加空格）。
    """
    out = ""
    for line in lines:
        if not out:
            out = line
        elif out[-1] in LINE_END_OK:
            out += "\n" + line
        else:
            out += line
    return out


def clean_pages(pages: List[str]) -> List[str]:
    repeated = find_repeated_lines(pages)
    cleaned = []
    for page in pages:
        lines = []
        for raw in page.splitlines():
            line = normalize_line(raw)
            if not line or line in repeated or PAGE_NUMBER_LINE.match(line):
                continue
            lines.append(line)
        cleaned.append(join_broken_lines(lines))
    return cleaned


# ---------------------------------------------------------------------------
# 3. 切句
# ---------------------------------------------------------------------------

_SENTENCE_RE = re.compile(rf"[^{SENTENCE_END}\n]+[{SENTENCE_END}]*|[{SENTENCE_END}]+")


def split_sentences(pages: List[str]) -> List[Sentence]:
    """按句末标点和换行切句，标点留在句子末尾。"""
    sentences = []
    for i, page in enumerate(pages, start=1):
        for match in _SENTENCE_RE.finditer(page):
            text = match.group().strip()
            if text:
                sentences.append(Sentence(text=text, page=i))
    return sentences


# ---------------------------------------------------------------------------
# 4. 分块
# ---------------------------------------------------------------------------

def _hard_split(s: Sentence, size: int) -> List[Sentence]:
    """极少数情况一句话本身就比 chunk_size 还长（比如表格被读成一长串），只能硬切。"""
    return [Sentence(s.text[i:i + size], s.page) for i in range(0, len(s.text), size)]


def chunk_sentences(
    sentences: Iterable[Sentence],
    chunk_size: int = 800,
    overlap: int = 150,
) -> List[List[Sentence]]:
    """把句子攒成 chunk，每个 chunk 不超过 chunk_size 个字符。

    和按固定字符数切的区别：这里永远不会把一句话切成两半，
    所以每个 chunk 读起来都是完整的句子，embedding 质量更好。

    overlap：新 chunk 开头会带上上一个 chunk 末尾约 overlap 个字符的句子，
    这样答案正好落在两个 chunk 交界处时，至少有一个 chunk 是完整的。
    """
    if overlap >= chunk_size:
        raise ValueError("overlap 必须小于 chunk_size")

    pieces: List[Sentence] = []
    for s in sentences:
        pieces.extend(_hard_split(s, chunk_size) if len(s.text) > chunk_size else [s])

    chunks: List[List[Sentence]] = []
    current: List[Sentence] = []
    current_len = 0

    for s in pieces:
        if current and current_len + len(s.text) > chunk_size:
            chunks.append(current)
            # 从当前 chunk 末尾往回取句子，凑够 overlap 个字符作为下一个 chunk 的开头
            tail: List[Sentence] = []
            tail_len = 0
            for prev in reversed(current):
                if tail_len + len(prev.text) > overlap:
                    break
                tail.insert(0, prev)
                tail_len += len(prev.text)
            # 保证带上 overlap 后还放得下新句子，否则不带
            if tail_len + len(s.text) > chunk_size:
                tail, tail_len = [], 0
            current, current_len = tail, tail_len
        current.append(s)
        current_len += len(s.text)

    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------------------
# 5. 串起来
# ---------------------------------------------------------------------------

def build_chunks(pages: List[str], source: str, chunk_size: int = 800, overlap: int = 150) -> List[Chunk]:
    sentences = split_sentences(clean_pages(pages))
    result = []
    for i, group in enumerate(chunk_sentences(sentences, chunk_size, overlap)):
        # 中文句子之间不加空格直接拼
        text = "".join(s.text for s in group)
        result.append(Chunk(
            id=f"{source}#{i:04d}",
            source=source,
            page_start=group[0].page,
            page_end=group[-1].page,
            text=text,
            n_chars=len(text),
        ))
    return result


def ingest_file(pdf_path: Path, out_dir: Path, chunk_size: int, overlap: int) -> List[Chunk]:
    pages = load_pdf(pdf_path)
    if sum(len(p.strip()) for p in pages) == 0:
        print(f"[跳过] {pdf_path.name}：读不出文字，可能是扫描版")
        return []
    chunks = build_chunks(pages, pdf_path.stem, chunk_size, overlap)
    if not chunks:
        print(f"[跳过] {pdf_path.name}：清洗后没有剩下文字，检查一下 clean_pages 是不是删多了")
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{pdf_path.stem}.jsonl"
    with out_path.open("w", encoding="utf-8") as f:
        for c in chunks:
            # ensure_ascii=False：让 jsonl 里直接显示中文，方便肉眼检查
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")
    return chunks


def summarize(chunks: List[Chunk]) -> Dict[str, float]:
    lengths = [c.n_chars for c in chunks]
    return {
        "chunks": len(lengths),
        "avg_chars": round(sum(lengths) / len(lengths), 1) if lengths else 0,
        "min_chars": min(lengths, default=0),
        "max_chars": max(lengths, default=0),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="把 PDF 切成 chunk 存成 jsonl")
    parser.add_argument("input", type=Path, help="一个 PDF 文件，或放 PDF 的文件夹")
    parser.add_argument("--out", type=Path, default=Path("data/chunks"))
    parser.add_argument("--chunk-size", type=int, default=800)
    parser.add_argument("--overlap", type=int, default=150)
    args = parser.parse_args()

    # 巨潮资讯网下载的文件扩展名是大写 .PDF，所以不区分大小写
    if args.input.is_dir():
        pdfs = sorted(p for p in args.input.iterdir() if p.suffix.lower() == ".pdf")
    else:
        pdfs = [args.input]
    if not pdfs:
        raise SystemExit(f"{args.input} 里没有 PDF")

    for pdf in pdfs:
        chunks = ingest_file(pdf, args.out, args.chunk_size, args.overlap)
        if chunks:
            print(f"{pdf.name}: {summarize(chunks)}")


if __name__ == "__main__":
    main()
