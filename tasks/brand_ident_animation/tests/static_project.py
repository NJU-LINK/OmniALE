"""Collect structural evidence only. Never import or run submitted modules."""
import ast
import json
import sys
from pathlib import Path


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError, RecursionError):
        return {}


def regular(path):
    try:
        return path.is_file() and not path.is_symlink()
    except (ValueError, OSError):
        return False


def project_sources(sub):
    """Follow local Python imports from render.py, including package-relative imports."""
    pending = [sub / 'render.py']
    seen, errors, imports = set(), [], set()
    trees = {}
    budget = 4 * 1024 * 1024
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        name = path.relative_to(sub).as_posix()
        if not regular(path):
            errors.append(name)
            continue
        budget -= path.stat().st_size
        if budget < 0:
            errors.append('Static analysis exceeds 4 MiB')
            break
        try:
            tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        except (SyntaxError, ValueError, RecursionError):
            errors.append(name)
            continue
        trees[name] = tree
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
                root = sub
            elif isinstance(node, ast.ImportFrom):
                root = sub
                if node.level:
                    if node.level >= len(path.relative_to(sub).parts):
                        errors.append(name + ': invalid relative import')
                        continue
                    root = path.parents[node.level - 1]
                modules = [node.module] if node.module else [a.name for a in node.names]
                if node.module:
                    for alias in node.names:
                        child = root.joinpath(*node.module.split('.'), alias.name)
                        if regular(child.with_suffix('.py')):
                            pending.append(child.with_suffix('.py'))
                        elif regular(child / '__init__.py'):
                            pending.append(child / '__init__.py')
            else:
                continue
            for module in modules:
                target = root.joinpath(*module.split('.'))
                package = target / '__init__.py'
                if regular(target.with_suffix('.py')):
                    pending.append(target.with_suffix('.py'))
                elif regular(package):
                    pending.append(package)
                else:
                    try:
                        if target.is_dir():
                            continue
                    except OSError:
                        errors.append('invalid module path')
                        continue
                    top = module.split('.')[0]
                    if root != sub or top == 'project':
                        errors.append('missing module ' + module)
                    elif top not in sys.stdlib_module_names:
                        imports.add(top)
    return trees, sorted(imports), errors


def inspect_project(sub, available, csv_ok):
    trees, imports, errors = project_sources(sub)
    mapping = read_json(sub / 'edit_map.json')
    cfg = read_json(sub / 'project/revision.json')
    flags, modes, controls = set(), set(), set()
    snippets = {}
    snippet_budget = 64000
    required = {'path_text','cursor_delay_s','pulse_amount','ui_gradient','antler_overflow_px','audio_path'}
    for name, tree in trees.items():
        lines = (sub/name).read_text(encoding='utf-8-sig').splitlines()
        focus = set()
        unused = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr):
                unused.add(node.value)
            if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'print':
                unused.update(node.args)
            if isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', '')) in ('add_argument', 'option', 'add_option'):
                flags.update(arg.value for arg in node.args if isinstance(arg, ast.Constant)
                             and arg.value in ('--mode','--output','--config'))
            if isinstance(node, (ast.Compare, ast.Match, ast.Dict)):
                if isinstance(node, ast.Dict):
                    candidates = node.keys
                elif isinstance(node, ast.Match):
                    candidates = (n for case in node.cases for n in ast.walk(case.pattern))
                else:
                    candidates = [node.left, *node.comparators]
                options = {n.value for n in candidates if isinstance(n, ast.Constant)
                           and n.value in ('reconstruction', 'revision')}
                if options:
                    modes.update(options)
                    focus.add(node.lineno)
            key = None
            if node in unused:
                continue
            if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                key = node.slice
            elif isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'get' and node.args:
                key = node.args[0]
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                controls.add(node.attr)
                if node.attr in required:
                    focus.add(node.lineno)
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                controls.add(key.value)
                if key.value in required:
                    focus.add(node.lineno)
        if focus and snippet_budget > 0:
            context = {i for n in focus for i in range(max(1,n-4),min(len(lines),n+8)+1)}
            priority = sorted(focus) + sorted(context - focus)
            excerpts = []
            for i in sorted(priority[:160]):
                line = f'{i}: {lines[i-1][:240]}'
                snippet_budget -= len(line.encode()) + 4
                if snippet_budget < 0:
                    break
                excerpts.append(line)
            if excerpts:
                snippets[name] = excerpts
    missing = sorted(required - controls)
    resources = mapping.get('resources')
    deps = mapping.get('dependencies')
    def strings(value):
        return isinstance(value,list) and all(isinstance(x,str) and x and '\x00' not in x for x in value)
    supplied = {'input/brand_B_10s.wav','input/red_deer_live_action.mp4'}
    def exists(rel):
        if rel in supplied:
            return True
        path = Path(rel)
        return (not path.is_absolute() and '..' not in path.parts and path.parts[:1] == ('project',)
                and regular(sub/path) and (sub/path).stat().st_size > 0)
    resources_ok = (strings(resources) and supplied.issubset(resources) and all(map(exists,resources))
                    and str(cfg.get('audio_path','')).removeprefix('/workspace/materials/') == 'input/brand_B_10s.wav')
    deps_ok = strings(deps) and set(imports).issubset(deps) and not errors
    checks = [
        ('render.py' in trees and {'--mode','--output','--config'} <= flags, dict(cli=sorted(flags))),
        (bool(modes) and available['project'], dict(branches=sorted(modes))),
        (bool(trees) and resources_ok and deps_ok, dict(resources_ok=resources_ok, imports=imports, errors=errors)),
        (available['project'] and not missing, dict(missing_reads=missing)),
        (available['mapping'] and available['diagnostics'] and csv_ok, dict(mapping=available['mapping'],
            csv=csv_ok, diagnostics=available['diagnostics']))]
    return {f'07-ENG-{i}-1':dict(value=bool(ok),evidence=json.dumps(detail,ensure_ascii=False))
            for i,(ok,detail) in enumerate(checks,1)}, snippets
