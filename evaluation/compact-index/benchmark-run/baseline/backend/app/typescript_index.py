"""Static TS/TSX definitions and conservative relative-import references.

Tree-sitter parses syntax only. No compiler, module resolution, imports or code
execution. Ambiguous modules and non-relative package imports stay unresolved.
"""
from __future__ import annotations

from pathlib import PurePosixPath
import posixpath

from tree_sitter import Language, Parser
import tree_sitter_typescript

EXTENSIONS = {'.ts', '.tsx', '.mts', '.cts'}
_DEFINITIONS = {'function_declaration', 'generator_function_declaration', 'class_declaration',
                'abstract_class_declaration', 'method_definition', 'interface_declaration',
                'type_alias_declaration', 'enum_declaration'}
_CONTAINERS = {'class_declaration', 'abstract_class_declaration', 'interface_declaration'}


def _text(node):
    return node.text.decode('utf-8') if node else ''


def _walk(node):
    yield node
    for child in node.named_children:
        yield from _walk(child)


def _scoped(node):
    """Do not infer calls inside nested functions as calls of the outer scope."""
    for child in node.named_children:
        yield child
        if child.type not in {'function_declaration', 'function_expression', 'arrow_function', 'method_definition', 'class_declaration'}:
            yield from _scoped(child)


def parse_file(file):
    language = tree_sitter_typescript.language_tsx() if file['path'].endswith('.tsx') else tree_sitter_typescript.language_typescript()
    tree = Parser(Language(language)).parse(file['content'].encode('utf-8'))
    definitions, imports = [], {}
    def visit(node, parents=(), inside_function=False):
        named = node.type in _DEFINITIONS or (node.type == 'variable_declarator' and not parents and not inside_function)
        name_node = node.child_by_field_name('name') if named else None
        if name_node and name_node.type in {'identifier', 'type_identifier', 'property_identifier'} and not node.has_error:
            qualified = '.'.join((*parents, _text(name_node)))
            definitions.append((qualified, node))
            if node.type in _CONTAINERS:
                for child in node.named_children:
                    visit(child, (*parents, _text(name_node)), inside_function)
            # Function-local bindings are not top-level symbols. Indexing nested
            # functions is intentionally deferred rather than inventing names.
            return
        for child in node.named_children:
            visit(child, parents, inside_function or node.type in {'function_declaration', 'method_definition', 'arrow_function'})
    visit(tree.root_node)
    for statement in tree.root_node.named_children:
        if statement.type != 'import_statement':
            continue
        source = statement.child_by_field_name('source')
        module = _text(source)[1:-1]
        if not module.startswith('.'):
            continue
        for item in _walk(statement):
            if item.type == 'import_specifier':
                name = _text(item.child_by_field_name('name'))
                alias = _text(item.child_by_field_name('alias')) or name
                imports[alias] = (module, name)
            elif item.type == 'namespace_import':
                names = [n for n in item.named_children if n.type == 'identifier']
                if names:
                    imports[_text(names[0])] = (module, '')
    return definitions, imports


def _leading_start(node, lines):
    """Include contiguous standalone comments attached to a declaration.

    Export/variable wrappers own the preceding comment in the syntax tree.
    Blank lines and trailing comments on another statement break association.
    This preserves source evidence, not an assertion that a comment is true.
    """
    anchor = node
    while anchor.parent and anchor.parent.type in {'lexical_declaration', 'variable_declaration', 'export_statement'}:
        anchor = anchor.parent
    start = anchor.start_point.row + 1
    previous = anchor.prev_named_sibling
    while previous is not None and previous.type == 'comment':
        if previous.end_point.row + 2 < start:
            break
        prefix = lines[previous.start_point.row].encode('utf-8')[:previous.start_point.column]
        if prefix.strip():
            break
        start = previous.start_point.row + 1
        previous = previous.prev_named_sibling
    return start


def chunks_and_definitions(file):
    nodes, imports = parse_file(file)
    lines = file['content'].splitlines()
    boundaries = {1, len(lines) + 1}
    for _, node in nodes:
        boundaries.add(_leading_start(node, lines))
        boundaries.add(node.end_point.row + 2)
    chunks = []
    ordered = sorted(boundaries)
    for start, stop in zip(ordered, ordered[1:]):
        line = start
        while line < stop:
            end = min(line + 79, stop - 1)
            text = '\n'.join(lines[line - 1:end])
            while len(text) > 4800 and end > line:
                end -= 1
                text = '\n'.join(lines[line - 1:end])
            if len(text) <= 4800 and text.strip():
                chunks.append({'id': '', 'path': file['path'], 'start_line': line, 'end_line': end, 'text': text})
            if end == stop - 1:
                break
            line = max(line + 1, end - 7)
    index = {}
    for qualified, node in nodes:
        start, end = node.start_point.row + 1, node.end_point.row + 1
        target = next((c for c in chunks if c['start_line'] <= start <= c['end_line']), None)
        if target is None:
            continue
        target.setdefault('symbols', []).append(qualified)
        associated_start = _leading_start(node, lines)
        fragments = [c for c in chunks if associated_start <= c['start_line'] <= c['end_line'] <= end]
        if node.type in _CONTAINERS:
            fragments = [target]
        else:
            for chunk in fragments:
                chunk.setdefault('enclosing_symbols', []).append(qualified)
            if len(fragments) > 6:
                fragments = [target, fragments[-1], *[c for c in fragments if c is not target and c is not fragments[-1]][:4]]
        calls, references = set(), set()
        if node.type not in _CONTAINERS:
            body = node.child_by_field_name('body') or node.child_by_field_name('value') or node
            scoped = list(_scoped(body))
            shadows = set()
            parameters = node.child_by_field_name('parameters') or body.child_by_field_name('parameters') or body.child_by_field_name('parameter')
            for item in _walk(parameters or node.child_by_field_name('name')):
                if item.type in {'identifier', 'shorthand_property_identifier_pattern'}:
                    shadows.add(_text(item))
            for item in scoped:
                if item.type in {'variable_declarator', 'function_declaration', 'class_declaration'}:
                    binding = item.child_by_field_name('name')
                    if binding:
                        shadows.update(_text(part) for part in _walk(binding)
                                       if part.type in {'identifier', 'shorthand_property_identifier_pattern'})
            for item in scoped:
                if item.type == 'identifier' and _text(item) not in shadows:
                    name = _text(item)
                    calls.add(name)
                    if name in imports:
                        references.add(name)
                elif item.type == 'member_expression':
                    owner = _text(item.child_by_field_name('object'))
                    member = _text(item.child_by_field_name('property'))
                    if owner == 'this' and '.' in qualified:
                        calls.add(qualified.rsplit('.', 1)[0] + '.' + member)
                    elif owner in imports and owner not in shadows:
                        references.add(owner + '.' + member)
        index.setdefault(qualified.rsplit('.', 1)[-1].lower(), []).append({
            'qualified': qualified, 'chunk': target, 'fragments': fragments or [target],
            'calls': calls, 'imported_calls': references,
        })
    return chunks, index, imports


class TypeScriptImports:
    def __init__(self, indexes, bindings):
        self.indexes, self.bindings = indexes, bindings

    def resolve_call(self, path, reference):
        head, _, rest = reference.partition('.')
        binding = self.bindings.get(path, {}).get(head)
        if not binding:
            return []
        module, name = binding
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), module))
        if target.startswith('../') or target.startswith('/'):
            return []
        candidates = [target]
        if not PurePosixPath(target).suffix:
            candidates += [target + ext for ext in sorted(EXTENSIONS)]
            candidates += [target + '/index' + ext for ext in sorted(EXTENSIONS)]
        matches = [candidate for candidate in candidates if candidate in self.indexes]
        if len(matches) != 1:
            return []
        symbol = '.'.join(part for part in (name, rest) if part)
        definitions = [d for group in self.indexes[matches[0]].values() for d in group if d['qualified'] == symbol]
        return definitions if len(definitions) == 1 else []
