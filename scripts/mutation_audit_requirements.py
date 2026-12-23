"""Move Requirements metadata off definitions before Mutmut instruments them."""

import ast
import symtable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeGuard

from mutation_audit_io import ENCODING, AuditError

DECORATORS = 'reqstool_python_decorators.decorators.decorators'
REQUIREMENTS = 'Requirements'
DECORATOR_PREFIX = f'@{REQUIREMENTS}('
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)

type Metadata = dict[str, tuple[str, ...]]
type Function = ast.FunctionDef | ast.AsyncFunctionDef
type Definition = Function | ast.ClassDef
type Annotation = tuple[Definition, ast.Call]
type ImportBinding = tuple[ast.Import | ast.ImportFrom, ast.alias]


def _shadows_requirements(table: symtable.SymbolTable) -> bool:
    """Reject another local binding of the pinned decorator name."""
    for child in table.get_children():
        if (
            REQUIREMENTS in child.get_identifiers()
            and child.lookup(REQUIREMENTS).is_local()
        ):
            return True
        if _shadows_requirements(child):
            return True
    return False


def _decorator_call(expr: ast.expr) -> ast.Call | None:
    """Check the supported Requirements spelling; fail on a qualified spelling."""
    target = expr.func if isinstance(expr, ast.Call) else expr
    if isinstance(target, ast.Name) and target.id == REQUIREMENTS:
        if isinstance(expr, ast.Call):
            return expr
    elif not (isinstance(target, ast.Attribute) and target.attr == REQUIREMENTS):
        return None
    msg = f'line {expr.lineno}: expected a direct Requirements(...) decorator'
    raise AuditError(msg)


def _is_pinned_import(node: ast.AST) -> TypeGuard[ast.ImportFrom]:
    return isinstance(node, ast.ImportFrom) and node.module == DECORATORS


def _requirement_ids(call: ast.Call) -> tuple[str, ...] | None:
    if call.keywords or not call.args:
        return None
    ids = []
    for arg in call.args:
        if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str):
            return None
        ids.append(arg.value)
    return tuple(ids)


@dataclass
class _RewritePlan:
    """Apply verified text edits in reverse source order to preserve AST offsets."""

    lines: list[str]
    metadata: Metadata = field(default_factory=dict)
    edits: list[tuple[int, int, str]] = field(default_factory=list)

    def record(
        self, node: Definition, call: ast.Call, scope: str, ids: tuple[str, ...]
    ) -> None:
        """Remove a standalone decorator and rebind its original definition."""
        call_end = call.end_lineno
        definition_end = node.end_lineno
        if call_end is None or definition_end is None:
            msg = f'line {call.lineno}: missing Requirements source location'
            raise AuditError(msg)
        indent = self.lines[node.lineno - 1][: node.col_offset]
        name = node.name
        self.edits.append((call.lineno - 1, call_end, ''))
        self.edits.append(
            (
                definition_end,
                definition_end,
                f'{indent}{name} = {REQUIREMENTS}{ids!r}({name})\n',
            )
        )
        self.metadata[scope] = ids

    def apply(self) -> str:
        """Apply the approved edits without reformatting the original program."""
        for first, last, replacement in sorted(self.edits, reverse=True):
            self.lines[first:last] = (replacement,) if replacement else ()  # noqa: WPS362
        return ''.join(self.lines)


@dataclass(frozen=True)
class _RequirementSource:
    """Validate binding and ownership before planning any Requirements edit."""

    path: Path
    source: str
    tree: ast.Module

    def rewrite(self) -> tuple[str, Metadata]:
        """Return the rewritten source and expected metadata without writing files."""
        annotated = self._annotations()
        if not annotated and not self._uses_pinned_import():
            return self.source, {}
        self._verify_binding()
        scopes = self._scopes()
        plan = _RewritePlan(self.source.splitlines(keepends=True))
        for node, call in annotated:
            self._plan_rebind(
                plan,
                node,
                call,
                scopes.get(node) if isinstance(node, FUNCTIONS) else None,
            )
        return plan.apply(), plan.metadata

    def _scopes(self) -> dict[Function, str]:
        """Map standalone functions and direct methods to their qualified names."""
        scopes = {
            node: node.name for node in self.tree.body if isinstance(node, FUNCTIONS)
        }
        for owner in self.tree.body:
            if isinstance(owner, ast.ClassDef):
                scopes.update(
                    {
                        node: f'{owner.name}.{node.name}'
                        for node in owner.body
                        if isinstance(node, FUNCTIONS)
                    }
                )
        return scopes

    def _annotations(self) -> list[Annotation]:
        annotated = []
        for node in ast.walk(self.tree):
            if not isinstance(node, DEFINITIONS):
                continue
            for decorator in node.decorator_list:
                call = _decorator_call(decorator)
                if call is not None:
                    annotated.append((node, call))
        return annotated

    def _uses_pinned_import(self) -> bool:
        return any(
            _is_pinned_import(node)
            and any(name.name == REQUIREMENTS for name in node.names)
            for node in ast.walk(self.tree)
        )

    def _verify_binding(self) -> None:
        bindings = [
            (node, name)
            for node in ast.walk(self.tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for name in node.names
            if (name.asname or name.name) == REQUIREMENTS
            or (_is_pinned_import(node) and name.name == REQUIREMENTS)
        ]
        table = symtable.symtable(self.source, str(self.path), 'exec')
        if (
            not self._canonical_binding(bindings)
            or table.lookup(REQUIREMENTS).is_assigned()
            or _shadows_requirements(table)
        ):
            filename = self.path.name
            msg = f'{filename}: Requirements binding is not the canonical import'
            raise AuditError(msg)

    def _canonical_binding(self, bindings: list[ImportBinding]) -> bool:
        if len(bindings) != 1:
            return False
        node, name = bindings[0]
        top_level = (
            node in self.tree.body and _is_pinned_import(node) and node.level == 0
        )
        return (
            top_level
            and name.name == REQUIREMENTS
            and name.asname in (None, REQUIREMENTS)
        )

    def _plan_rebind(
        self, plan: _RewritePlan, node: Definition, call: ast.Call, scope: str | None
    ) -> None:
        valid_scope = scope is not None and len(node.decorator_list) == 1
        ids = _requirement_ids(call)
        at_decorator = plan.lines[call.lineno - 1].lstrip().startswith(DECORATOR_PREFIX)
        if not (valid_scope and ids is not None and at_decorator):
            filename = self.path.name
            msg = f'{filename}:{call.lineno}: cannot move Requirements safely'
            raise AuditError(msg)
        plan.record(node, call, scope, ids)


def rewrite_requirements(path: Path) -> tuple[str, Metadata]:
    """Plan a syntax-preserving move from a decorator to its owning namespace."""
    source = path.read_text(encoding=ENCODING)
    tree = ast.parse(source, filename=str(path))
    return _RequirementSource(path, source, tree).rewrite()
