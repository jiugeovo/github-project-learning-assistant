"""Deterministic, local keyword retrieval with source line preservation."""

from __future__ import annotations

import ast
import math
import re
from collections import Counter
from pathlib import PurePosixPath

from .python_graph import SnapshotImports, dotted, local_bindings, scope_nodes


_WORDS = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|[\u4e00-\u9fff]+")
_STOPWORDS = {"the", "a", "an", "is", "are", "to", "and", "or", "of", "in", "it", "this", "that", "how", "what", "does", "do", "explain", "please", "can", "you", "with", "from", "for", "return", "self", "def", "class"}
_CHINESE_HINTS = {
    "入口": "main init cli pyproject scripts entrypoint",
    "依赖": "requirements pyproject dependencies setup",
    "测试": "test tests assert",
    "用法": "readme example examples usage",
    "使用": "readme example examples usage",
    "调度": "scheduler schedule job run_pending",
    "周期": "every interval scheduler job",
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
                    # Do not let the last method absorb module-level bindings.
                    boundaries.add(node.end_lineno + 1)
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
            while len(text) > 4800 and end > line_number:
                end -= 1
                text = "\n".join(lines[line_number - 1:end])
            if len(text) > 4800:
                line_number += 1
                continue
            if text.strip():
                chunks.append({"id": "", "path": file["path"], "start_line": line_number, "end_line": end, "text": text})
            if end == stop - 1:
                break
            line_number = max(line_number + 1, end - 7)  # Up to eight overlapping lines.
    return chunks


def _explicit_symbols(question: str) -> set[str]:
    """Extract symbols that the user explicitly asks us to locate.

    A dotted name such as ``Scheduler.every`` must be treated as a source
    lookup rather than as two ordinary keywords. Bare ASCII identifiers also
    qualify, but only names actually present in the AST index get priority.
    """
    symbols: set[str] = set()
    for match in re.findall(r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*", question):
        if match.lower() in _STOPWORDS and match not in {"do", "run"}:
            continue
        symbols.add(match)
    return symbols


def _definition_index(file: dict, chunks: list[dict]) -> dict[str, list[dict]]:
    """Map qualified Python definitions to the chunk containing their line."""
    if not file["path"].endswith(".py"):
        return {}
    try:
        tree = ast.parse(file["content"])
    except (SyntaxError, ValueError, RecursionError):
        return {}
    definitions: dict[str, list[dict]] = {}
    instances = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if isinstance(node.value.func, ast.Name):
                for target in targets:
                    if isinstance(target, ast.Name):
                        instances[target.id] = node.value.func.id

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.parents: list[str] = []

        def _visit_definition(self, node, name: str):
            qualified = ".".join([*self.parents, name])
            target = next(
                (chunk for chunk in chunks
                 if chunk["start_line"] <= node.lineno <= chunk["end_line"]),
                None,
            )
            if target is not None:
                target.setdefault("symbols", []).append(qualified)
                calls = set()
                imported_calls = set()
                if not isinstance(node, ast.ClassDef):
                    shadows = local_bindings(node)
                    for call in scope_nodes(node):
                        if not isinstance(call, ast.Call):
                            continue
                        func = call.func
                        reference = dotted(func)
                        if reference and reference.split('.')[0] not in shadows:
                            imported_calls.add(reference)
                        if isinstance(func, ast.Name):
                            calls.add(func.id)
                        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                            receiver = func.value.id
                            owner = ".".join(self.parents) if receiver in {"self", "cls"} else instances.get(receiver)
                            if owner:
                                calls.add(f"{owner}.{func.attr}")
                fragments = [target]
                if not isinstance(node, ast.ClassDef):
                    fragments = [c for c in chunks if c['start_line'] <= node.end_lineno and c['end_line'] >= node.lineno]
                    for fragment in fragments:
                        if node.lineno <= fragment['start_line'] <= fragment['end_line'] <= node.end_lineno:
                            fragment.setdefault('enclosing_symbols', []).append(qualified)
                    # Under a tight budget retain the definition and final body,
                    # rather than spending all context on a long docstring.
                    if len(fragments) > 6:
                        fragments = [target, fragments[-1], *[c for c in fragments if c is not target and c is not fragments[-1]][:4]]
                definitions.setdefault(name.lower(), []).append({
                    "qualified": qualified, "chunk": target, "calls": calls,
                    "imported_calls": imported_calls, "fragments": fragments,
                })
            self.parents.append(name)
            self.generic_visit(node)
            self.parents.pop()

        def visit_ClassDef(self, node):
            self._visit_definition(node, node.name)

        def visit_FunctionDef(self, node):
            self._visit_definition(node, node.name)

        def visit_AsyncFunctionDef(self, node):
            self._visit_definition(node, node.name)

    Visitor().visit(tree)
    return definitions


def select_chunks(files: list[dict], question: str, history: list[dict] | None = None) -> list[dict]:
    """Return at most ten relevant fragments from these files, never global state.

    The caller may pass a model-rewritten query. Local recent-message weighting
    also makes simple pronoun follow-ups useful without another remote call.
    """
    chunks_by_path = {file["path"]: _file_chunks(file) for file in files}
    all_chunks = [chunk for chunks in chunks_by_path.values() for chunk in chunks]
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
    explicit_symbols = _explicit_symbols(question)
    forced: dict[tuple[str, int, int], int] = {}
    indexes = {}
    for file in files:
        chunks = chunks_by_path[file["path"]]
        index = _definition_index(file, chunks)
        indexes[file["path"]] = index
        for definitions in index.values():
            for definition in definitions:
                qualified = definition["qualified"]
                chunk = definition["chunk"]
                key = (chunk["path"], chunk["start_line"], chunk["end_line"])
                for requested in explicit_symbols:
                    if "." in requested and (qualified == requested or ("." in qualified and requested.endswith("." + qualified))):
                        forced[key] = max(forced.get(key, 0), 2)
                    elif "." not in requested and qualified.rsplit(".", 1)[-1] == requested:
                        forced[key] = max(forced.get(key, 0), 1)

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
        if (chunk["path"], chunk["start_line"], chunk["end_line"]) in forced:
            # A requested definition is evidence, not merely a ranking hint.
            # Keep it in the bounded result even when a large file contains
            # more frequent unrelated keywords.
            score += 1000
        score /= 1 + len(chunk["text"]) / 18000
        scores.append((score, chunk))
    ordered = sorted(scores, key=lambda item: (
        -forced.get((item[1]["path"], item[1]["start_line"], item[1]["end_line"]), 0),
        -item[0], item[1]["path"], item[1]["start_line"],
    ))
    if ordered[0][0] <= 0:
        return []
    ordered = [item for item in ordered if item[0] > 0]
    # Resolve one static call hop from the strongest results. Public wrappers
    # frequently delegate the requested behavior to a short class method whose
    # body contains fewer keywords than long docstrings/tests.
    graph = SnapshotImports(files, indexes)
    related = []
    continuations = []
    related_keys = set()
    seeds = [chunk for score, chunk in ordered[:4] if score > 0]
    for seed in seeds:
        index = indexes[seed["path"]]
        definitions = [definition for group in index.values() for definition in group]
        for caller in definitions:
            if caller["chunk"] is not seed:
                continue
            continuations.extend((1.0, fragment) for fragment in caller['fragments'] if fragment is not seed)
            callees = []
            for name in sorted(caller["calls"]):
                for callee in index.get(name.rsplit(".", 1)[-1].lower(), []):
                    if callee["qualified"] != name:
                        continue
                    callees.append(callee)
            for name in sorted(caller['imported_calls']):
                callees.extend(graph.resolve_call(seed['path'], name))
            for callee in callees:
                for target in callee['fragments']:
                    key = (target["path"], target["start_line"], target["end_line"])
                    if target not in seeds and key not in related_keys and len(related) < 4:
                        related_keys.add(key)
                        related.append((1.0, target))
    # Never evict an explicitly named definition for inferred call context.
    split = max(4, min(len(forced), 10))
    ordered = ordered[:split] + continuations + related + ordered[split:]
    chosen = []
    seen = set()
    length = 0
    # Enough room for source context without sending the full one-MiB snapshot.
    for score, chunk in ordered:
        if score <= 0 or len(chosen) >= 10:
            break
        if length + len(chunk["text"]) > 28000:
            continue
        key = (chunk["path"], chunk["start_line"], chunk["end_line"])
        if key in seen:
            continue
        seen.add(key)
        chosen.append(chunk)
        length += len(chunk["text"])
    return chosen
