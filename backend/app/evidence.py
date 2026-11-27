"""Local citation/identifier coverage checks; not a semantic truth oracle."""
from __future__ import annotations

import re


_MARKDOWN_REFERENCE = re.compile(r"```[\s\S]*?```|`[^`\n]+`|\[(C\d+)\]")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
PATH = re.compile(r"(?:[A-Za-z_0-9.-]+/)*[A-Za-z_0-9.-]+\.(?:pyi?|md|rst|toml|txt|cfg|jsonl?|tsx?|jsx?|mjs|cjs|css|scss|html|vue|svelte|sh|bash|rs|go|cpp|hpp|c|h|java|kt|sql|xml|ya?ml|ini)(?![A-Za-z_0-9])")
GENERIC = {"python", "github", "api", "json", "markdown", "readme", "true", "false", "none", "self", "cls"}


def citation_markers(content: str) -> list[str]:
    return [match[1] for match in _MARKDOWN_REFERENCE.finditer(content) if match[1]]


def replace_citation_markers(content, replace):
    """Leave examples of a citation inside inline or fenced code as written."""
    return _MARKDOWN_REFERENCE.sub(lambda match: replace(match[1]) if match[1] else match[0], content)


def claim_units(content: str) -> list[str]:
    # Accept both 'claim [C1].' and 'claim. [C1]'. Never split Scheduler.every,
    # paths or inline code on dots. A code block is one claim, not many lines.
    content = re.sub(r"([。！？!?]|\.(?![A-Za-z_0-9]))[ \t]*((?:\[C\d+\][ \t]*)+)", r" \2\1", content)
    units = []
    for block in re.split(r"(```[\s\S]*?```)", content):
        if block.startswith("```"):
            # Attach to the surrounding explanation/citations.
            if units:
                units[-1] += "\n" + block
            else:
                units.append(block)
            continue
        for line in block.splitlines():
            # Strip Markdown list markers before splitting the claims.
            line = re.sub(r"^[ \t]*[0-9]{1,9}[.)][ \t]+", "", line)
            if not line.strip():
                continue
            if units and re.fullmatch(r"\s*(?:\[C\d+\]\s*)+[。.]?\s*", line):
                units[-1] += " " + line
                continue
            # Replace inline code with placeholders before sentence splitting.
            codes = []
            def keep(match):
                codes.append(match.group())
                return f"\x00{len(codes) - 1}\x00"
            protected = re.sub(r"`[^`]+`", keep, line)
            for unit in re.split(r"(?<=[。！？!?])|(?<=\.)\s+", protected):
                unit = re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m[1])], unit).strip()
                if unit:
                    units.append(unit)
    return units


def citations_cover_content(content: str, by_id: dict[str, dict], *, insufficient: bool, allow_prose=False) -> bool:
    """Reject missing sentence citations, wrong-source symbols and paths.

    Matching an identifier only proves that the source mentions it. Whether
    a claim correctly describes its behavior is evaluated separately against
    fixed questions and reviewed source expectations.
    """
    units = claim_units(content)
    if not units:
        return False
    known = set()
    established = set()
    history_names, history_paths = set(), set()
    for chunk in by_id.values():
        if 'location' in chunk:
            history_paths.update((chunk['path'], chunk['path'].rsplit('/', 1)[-1]))
            history_names.update(re.findall(r"`([A-Za-z_]\w*(?:\.\w+)*)`", chunk['text']))
        for name in [*chunk.get("symbols", []), *chunk.get('enclosing_symbols', [])]:
            known.update(IDENTIFIER.findall(name))
        known.update(re.findall(r"(?:def|class)\s+([A-Za-z_]\w*)", chunk["text"]))
    for unit in units:
        ids = citation_markers(unit)
        claim = replace_citation_markers(unit, lambda _: '').strip()
        if not ids:
            # Headings/questions/explicit information gaps make no code claim.
            if (not claim or re.fullmatch(r"#{1,6}\s+[^。！？!?]{1,60}", claim)
                    or claim.endswith(("：", ":", "？", "?"))
                    or (insufficient and re.search(r"无法(?:确认|判断|确定|回答)|不能确定|资料.{0,12}(?:不足|没有|缺少|未提供)|(?:没有|缺少|未提供|未找到).{0,40}(?:实现|源码|文件|资料|定义)|(?:请|需要)(?:提供|补充|读取).{0,80}(?:实现|源码|文件|资料|定义|代码)|请补充", claim))):
                continue
            if allow_prose:
                names = set(re.findall(r"`([A-Za-z_]\w*(?:\.\w+)*)`", claim))
                if not (names & history_names or set(PATH.findall(claim)) & history_paths):
                    continue
            return False
        if not claim or any(item not in by_id for item in ids):
            return False
        chunks = [by_id[item] for item in ids]
        owners = {(chunk['path'], name) for chunk in chunks
                  for name in [*chunk.get('symbols', []), *chunk.get('enclosing_symbols', [])]}
        source = "\n".join(chunk["text"] for chunk in chunks)
        paths = {chunk["path"] for chunk in chunks}
        source_words = set(IDENTIFIER.findall(source))
        for chunk in chunks:
            # A qualified public name such as schedule.every uses the module
            # namespace even though its def line contains only "every".
            # Only trust this chunk's own Python path, not arbitrary filenames.
            if chunk['path'].endswith('.py'):
                source_words.update(IDENTIFIER.findall(chunk['path'][:-3]))
            for name in [*chunk.get("symbols", []), *chunk.get('enclosing_symbols', [])]:
                source_words.update(IDENTIFIER.findall(name))
        mentioned_paths = set(PATH.findall(claim))
        if any(path not in paths and path not in source for path in mentioned_paths):
            return False
        # Code-formatted names, known repository symbols and distinct Python
        # identifier shapes must all occur in this claim's own sources.
        prose = claim
        for path in mentioned_paths:
            prose = prose.replace(path, "")
        required = set()
        for code in re.findall(r"`([^`\n]+)`", prose):
            required.update(IDENTIFIER.findall(code))
        words = set(IDENTIFIER.findall(prose))
        required.update(word for word in words if word in known or "_" in word or re.search(r"[a-z][A-Z]|^[A-Z][a-z]", word))
        required = {word for word in required if word.lower() not in GENERIC}
        if required - source_words:
            return False
        # A path is enough for a reading-location suggestion, not for arbitrary
        # prose. Chinese phrases are compared literally without pretending that
        # a translated sentence can be automatically proved by word overlap.
        overlap = (words - {w for w in words if w.lower() in GENERIC}) & source_words
        chinese = re.findall(r"[\u4e00-\u9fff]{2,}", prose)
        anchored = bool(required or mentioned_paths or overlap or any(text in source for text in chinese))
        # A paragraph can say "它" rather than repeat the same function in
        # every sentence. Accept that continuation only after an anchored
        # claim, with its own citation to the SAME AST owner and source file.
        continuation = bool(owners & established and re.search(
            r'它|该(?:函数|方法|实例|对象)|随后|之后|最后|接着', prose))
        if not (anchored or continuation or allow_prose):
            return False
        if anchored:
            established.update(owners)
    return True
