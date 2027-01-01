# A 股年报智能问答（RAG）

> 一句话介绍：（第 8 周补）

## 演示

（第 7 周补：在线 demo 链接 + 演示 GIF）

## 架构

（第 8 周补：架构图）

```
PDF 年报 → ingest（清洗 + 分块）→ embedding → Chroma
                                              ↓
用户提问 → 检索（向量 + BM25）→ rerank → LLM 生成带页码引用的回答
```

## 评估结果

（第 3、4 周补：评测集说明 + Recall@5 / MRR 对比表）

| 方案 | Recall@5 | MRR |
|---|---|---|
| baseline | | |

## 本地运行

建议用 Python 3.11 或 3.12（后面装 torch 和 chromadb 最省事）。

**macOS / Linux**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 把年报 PDF 放进 data/raw/，然后分块
python -m src.ingest data/raw

# 随机抽 20 个 chunk 肉眼检查
python -m src.sample_chunks data/chunks/<文件名>.jsonl -n 20

# 跑测试
python -m pytest tests -q
```

**Windows（PowerShell）**

不激活虚拟环境，直接用 `.venv\Scripts\python`，省得碰到脚本执行策略的报错。

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install pypdf pytest   # 第 1 周只要这两个
.venv\Scripts\python -m pytest tests -q
.venv\Scripts\python -m src.ingest data\raw
.venv\Scripts\python -m src.sample_chunks data\chunks\<文件名>.jsonl -n 20
```

## 遇到的问题和取舍

（边做边记）
