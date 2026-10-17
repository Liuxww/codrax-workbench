"""Check lazy Python references without executing analysis or opening Trace files."""
import ast
import builtins
import importlib
import symtable
import types


def undefined_globals(source, filename):
    table = symtable.symtable(source, filename, 'exec')
    # get_identifiers() also includes unresolved references; it is not a list
    # of definitions and would conceal an undefined name at module scope.
    defined = {symbol.get_name() for symbol in table.get_symbols()
               if symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace()}
    defined.update(dir(builtins))
    defined.update(('__file__', '__name__', '__package__', '__spec__',
                    '__builtins__', '__path__', '__doc__', '__annotations__'))
    issues = []

    def visit(scope):
        for symbol in scope.get_symbols():
            if symbol.is_global() and symbol.is_referenced() and symbol.get_name() not in defined:
                issues.append((scope.get_lineno(), scope.get_name(), symbol.get_name()))
        for child in scope.get_children():
            visit(child)
    visit(table)
    return issues


def imported_references(source, package, modules, load=importlib.import_module):
    """Inspect imports in all branches, including functions never called by a smoke test.

    Only package references are checked. External optional dependencies are
    validated by their own integrations, rather than mocked as installed here.
    Rebound aliases are excluded from attribute checks to avoid treating a
    local value as a module. Actual imports are still checked in those scopes.
    """
    tree = ast.parse(source)
    aliases = {}
    rebound = {node.id for node in ast.walk(tree)
               if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    rebound.update(node.arg for node in ast.walk(tree) if isinstance(node, ast.arg))
    issues = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not alias.name.startswith('perfsage.'):
                    continue
                if alias.name not in modules:
                    issues.append((node.lineno, 'missing module', alias.name))
                else:
                    name = alias.asname or alias.name.split('.')[0]
                    aliases[name] = load(alias.name if alias.asname else 'perfsage')
        elif isinstance(node, ast.ImportFrom):
            target = (importlib.util.resolve_name('.' * node.level + (node.module or ''), package)
                      if node.level else node.module or '')
            if target != 'perfsage' and not target.startswith('perfsage.'):
                continue
            if target not in modules:
                issues.append((node.lineno, 'missing module', target))
                continue
            module = load(target)
            for alias in node.names:
                if alias.name == '*':
                    issues.append((node.lineno, 'unbounded import', target))
                    continue
                child = target + '.' + alias.name
                if not hasattr(module, alias.name) and child in modules:
                    load(child)
                if not hasattr(module, alias.name):
                    issues.append((node.lineno, 'missing symbol', child))
                    continue
                value = getattr(module, alias.name)
                if isinstance(value, types.ModuleType):
                    aliases[alias.asname or alias.name] = value

    def resolve(node):
        if isinstance(node, ast.Name) and node.id not in rebound:
            return aliases.get(node.id)
        if isinstance(node, ast.Attribute):
            parent = resolve(node.value)
            if isinstance(parent, types.ModuleType):
                return getattr(parent, node.attr, None)
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            parent = resolve(node.value)
            if isinstance(parent, types.ModuleType) and not hasattr(parent, node.attr):
                issues.append((node.lineno, 'missing module attribute', parent.__name__ + '.' + node.attr))
    return issues
