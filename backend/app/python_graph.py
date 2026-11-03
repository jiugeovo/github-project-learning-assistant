"""Conservative import resolution over a selected snapshot; never import source."""
from __future__ import annotations

import ast
from collections import defaultdict


def dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = dotted(node.value)
        return f'{parent}.{node.attr}' if parent else ''
    return ''


def scope_nodes(node):
    """Walk this scope, excluding nested function/class bodies."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            yield from scope_nodes(child)


def local_bindings(node) -> set[str]:
    bound = {item.id for item in scope_nodes(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
    bound.update(item.arg for item in ast.walk(node.args) if isinstance(item, ast.arg))
    bound.update(item.name for item in scope_nodes(node) if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
    for item in scope_nodes(node):
        if isinstance(item, (ast.Import, ast.ImportFrom)):
            bound.update(alias.asname or alias.name.split('.')[0] for alias in item.names)
        elif isinstance(item, ast.ExceptHandler) and item.name:
            bound.add(item.name)
    return bound


class SnapshotImports:
    """Resolve one call hop, including bounded re-exports and standard src layout.

    Ambiguous module roots, wildcard/dynamic imports, local shadows and unread
    modules are intentionally unresolved. This is not a Python interpreter.
    """

    def __init__(self, files: list[dict], indexes: dict):
        self.indexes = indexes
        self.modules = defaultdict(list)
        self.names = {}
        self.imports = {}
        for file in files:
            path = file['path']
            if not path.endswith('.py'):
                continue
            parts = path[:-3].split('/')
            if parts[0] == 'src':
                parts = parts[1:]
            package = parts[-1] == '__init__'
            module = '.'.join(parts[:-1] if package else parts)
            self.names[path] = (module, module if package else module.rpartition('.')[0])
            self.modules[module].append(path)
        for file in files:
            path = file['path']
            if path not in self.names:
                continue
            try:
                tree = ast.parse(file['content'])
            except (SyntaxError, ValueError, RecursionError):
                continue
            bindings = {}
            for node in tree.body:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        bindings[alias.asname or alias.name.split('.')[0]] = (alias.name if alias.asname else alias.name.split('.')[0], '')
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ''
                    if node.level:
                        package = self.names[path][1].split('.') if self.names[path][1] else []
                        if node.level > len(package):
                            continue
                        module = '.'.join(package[:len(package) - node.level + 1] + ([module] if module else []))
                    for alias in node.names:
                        if alias.name != '*':
                            bindings[alias.asname or alias.name] = (module, alias.name)
                else:
                    # Rebindings at module scope invalidate an earlier import.
                    rebound = {item.id for item in scope_nodes(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        rebound = {node.name}
                    for name in rebound:
                        bindings.pop(name, None)
            self.imports[path] = bindings

    def resolve_call(self, path: str, call: str) -> list[dict]:
        head, _, rest = call.partition('.')
        binding = self.imports.get(path, {}).get(head)
        if not binding:
            return []
        module, name = binding
        return self._resolve(module, '.'.join(part for part in (name, rest) if part), set())

    def _resolve(self, module: str, name: str, visited: set) -> list[dict]:
        key = (module, name)
        if key in visited or len(visited) >= 8:
            return []
        visited = visited | {key}
        paths = self.modules.get(module, [])
        if len(paths) > 1:
            return []
        if len(paths) == 1:
            path = paths[0]
            matches = [item for group in self.indexes.get(path, {}).values() for item in group if item['qualified'] == name]
            if matches:
                return matches if len(matches) == 1 else []
            head, _, rest = name.partition('.')
            binding = self.imports.get(path, {}).get(head)
            if binding:
                target, symbol = binding
                return self._resolve(target, '.'.join(p for p in (symbol, rest) if p), visited)
        # from pkg import worker; import pkg.worker; namespace packages.
        head, sep, rest = name.partition('.')
        if head and (sep or f'{module}.{head}' in self.modules):
            return self._resolve(f'{module}.{head}', rest, visited)
        return []
