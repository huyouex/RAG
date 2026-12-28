"""随机抽几个 chunk 打印出来，用来肉眼检查分块质量。

用法：
    python -m src.sample_chunks data/chunks/600519_贵州茅台_2025.jsonl
    python -m src.sample_chunks data/chunks/600519_贵州茅台_2025.jsonl -n 20 --seed 1
"""

import argparse
import json
import random
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("jsonl", type=Path)
    parser.add_argument("-n", type=int, default=20, help="抽几个")
    parser.add_argument("--seed", type=int, default=0, help="固定随机种子，方便改完代码后对比同一批 chunk")
    args = parser.parse_args()

    chunks = [json.loads(line) for line in args.jsonl.open(encoding="utf-8")]
    random.seed(args.seed)
    picked = random.sample(chunks, min(args.n, len(chunks)))
    for c in sorted(picked, key=lambda c: c["id"]):
        print(f"=== {c['id']}  第 {c['page_start']}-{c['page_end']} 页  {c['n_chars']} 字")
        print(c["text"])
        print()


if __name__ == "__main__":
    main()
