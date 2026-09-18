"""Deterministic, local keyword retrieval with source line preservation."""

from __future__ import annotations

import ast
import math
import re
from collections import Counter
from pathlib import PurePosixPath


_WORDS = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|[\u4e00-\u9fff]+")
_STOPWORDS = {"the", "a", "an", "is", "are", "to", "and", "or", "of", "in", "it", "this", "that", "how", "what", "does", "do", "explain", "please", "can", "you", "with", "from", "for", "return", "self", "def", "class"}
_CHINESE_HINTS = {
    "入口": "main init cli pyproject scripts entrypoint",
    "依赖": "requirements pyproject dependencies setup",
    "测试": "test tests assert",
    "用法": "readme example examples usage",
    "使用": "readme example examples usage",
    "调度": "scheduler schedule job run_pending",
    "任务": "job scheduler run do",
    "注册": "register do append jobs",
    "执行": "run main run_pending call",
    "安装": "install pyproject requirements readme",
    "公共": "init public api",
    "参数": "args kwargs init parameters",
    "返回": "return result",
}


def _tokens(text: str) -> list[str]:
    expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    tokens = []
    for word in _WORDS.findall(expanded.lower()):
        if word not in _STOPWORDS:
            tokens.append(word)
        if "_" in word:
            tokens.extend(part for part in word.split("_") if len(part) > 1 and part not in _STOPWORDS)
    for chinese, english in _CHINESE_HINTS.items():
        if chinese in text:
            tokens.extend(english.split())
    return tokens


def _file_chunks(file: dict) -> list[dict]:
    lines = file["content"].splitlines()
    if not lines:
        return []
    boundaries = {1, len(lines) + 1}
    if file["path"].endswith(".py"):
        try:
            parsed = ast.parse(file["content"])
            for node in ast.walk(parsed):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    decorators = getattr(node, "decorator_list", [])
                    boundaries.add(min([node.lineno, *(dec.lineno for dec in decorators)]))
        except (SyntaxError, ValueError, RecursionError):
            # Newer Python syntax and incomplete examples still remain searchable.
            pass
    elif PurePosixPath(file["path"]).suffix.lower() in {".md", ".rst"}:
        boundaries.update(index for index, line in enumerate(lines, 1) if re.match(r"^#{1,6}\s", line))
    ordered = sorted(boundaries)
    chunks = []
    for start, stop in zip(ordered, ordered[1:]):
        line_number = start
        while line_number < stop:
            end = min(line_number + 79, stop - 1)
            text = "\n".join(lines[line_number - 1:end])
            # Bound source size on complete lines so cited line ranges stay exact.
            while len(text) > 12000 and end > line_number:
                end -= 1
                text = "\n".join(lines[line_number - 1:end])
            if len(text) > 12000:
                line_number += 1
                continue
            if text.strip():
                chunks.append({"id": "", "path": file["path"], "start_line": line_number, "end_line": end, "text": text})
            if end == stop - 1:
                break
            line_number = max(line_number + 1, end - 7)  # Up to eight overlapping lines.
    return chunks


def select_chunks(files: list[dict], question: str, history: list[dict] | None = None) -> list[dict]:
    """Return at most ten relevant fragments from these files, never global state.

    The caller may pass a model-rewritten query. Local recent-message weighting
    also makes simple pronoun follow-ups useful without another remote call.
    """
    all_chunks = [chunk for file in files for chunk in _file_chunks(file)]
    if not all_chunks:
        return []
    for index, chunk in enumerate(all_chunks, 1):
        chunk["id"] = f"C{index}"
    query = Counter(_tokens(question))
    history_tokens = Counter()
    for message in (history or [])[-6:]:
        history_tokens.update(_tokens(str(message.get("content", ""))[-5000:]))
    document_counts = Counter()
    contents = []
    for chunk in all_chunks:
        counts = Counter(_tokens(chunk["text"]))
        contents.append(counts)
        document_counts.update(counts.keys())
    scores = []
    for chunk, counts in zip(all_chunks, contents):
        path_tokens = set(_tokens(chunk["path"]))
        score = 0.0
        for token, frequency in query.items():
            idf = 1 + math.log((len(all_chunks) + 1) / (document_counts[token] + 1))
            score += idf * min(frequency, 2) * (min(counts[token], 5) + (5 if token in path_tokens else 0))
        for token, frequency in history_tokens.items():
            if token not in query:
                score += 0.18 * min(frequency, 2) * (min(counts[token], 3) + (2 if token in path_tokens else 0))
        # The current explicit symbol outweighs older conversation context.
        symbols = re.findall(r"\b(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z_0-9]*)", chunk["text"])
        for symbol in symbols:
            if symbol.lower() in question.lower():
                score += 18
        score /= 1 + len(chunk["text"]) / 18000
        scores.append((score, chunk))
    ordered = sorted(scores, key=lambda item: (-item[0], item[1]["path"], item[1]["start_line"]))
    if ordered[0][0] <= 0:
        return []
    chosen = []
    length = 0
    # Enough room for source context without sending the full one-MiB snapshot.
    for score, chunk in ordered:
        if score <= 0 or len(chosen) >= 10:
            break
        if length + len(chunk["text"]) > 30000:
            continue
        chosen.append(chunk)
        length += len(chunk["text"])
    return chosen
