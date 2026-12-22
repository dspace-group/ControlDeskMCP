"""Verify that the error catalogue matches error codes produced by the package."""

from __future__ import annotations

import ast
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from controldesk_mcp.models.error_catalogue import ERROR_CODE_CATALOGUE

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "controldesk_mcp"
_CODE = re.compile(r"^[A-Z][A-Z0-9_]+$")
_CLASS_CATEGORIES = {
    "BridgeBusyError": "TIMEOUT",
    "BridgeConnectionError": "CONNECTION",
    "BridgeError": "UNKNOWN",
    "BridgeNotInstalledError": "UNKNOWN",
    "BridgeOperationError": "OPERATION",
    "BridgePreconditionError": "PRECONDITION",
    "BridgeTimeoutError": "TIMEOUT",
    "BridgeUiBlockedError": "UI_BLOCKING",
    "BridgeVersionError": "VERSION_MISMATCH",
}
_EXPECTED_DYNAMIC_EXPRESSION_COUNTS = {
    "'MEASUREMENT_ALREADY_RUNNING' if start else 'MEASUREMENT_NOT_RUNNING'": 1,
    "'VARIABLE_RESOLUTION_FAILED' if status == ResolutionStatus.not_found else 'VARIABLE_RESOLUTION_AMBIGUOUS'": 1,
    "active_code": 1,
    "codes[operation]": 1,
    "error_code": 10,
    "exc.error_code": 1,
    "f'BUS_LOGGER_{operation.upper()}_OUTCOME_UNKNOWN'": 2,
    "f'BUS_MONITOR_{operation.upper()}_OUTCOME_UNKNOWN'": 2,
    "f'BUS_REPLAY_{operation.upper()}_OUTCOME_UNKNOWN'": 1,
    "f'INSTRUMENT_{operation.upper()}_OUTCOME_UNKNOWN'": 2,
}


@dataclass(frozen=True)
class AuditReport:
    errors: tuple[str, ...]
    source_codes: frozenset[str]
    source_categories: dict[str, frozenset[str]]
    dynamic_sites: tuple[str, ...]
    passthrough_sites: tuple[str, ...]
    retryable_codes: frozenset[str]


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _enclosing_function(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return parent
        parent = parents.get(parent)
    return None


def _literal_codes(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _CODE.fullmatch(node.value):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _literal_codes(node.body) | _literal_codes(node.orelse)
    return set()


def _module_code_constants(tree: ast.Module) -> dict[str, str]:
    """Map module-level names bound once to an error-code literal (``PREVIEW_STALE = "PREVIEW_STALE"``)."""
    constants: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name):
            codes = _literal_codes(value)
            if len(codes) == 1 and isinstance(value, ast.Constant):
                constants[target.id] = codes.pop()
    return constants


def _argument_value(call: ast.Call, parameters: list[str], name: str) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    try:
        index = parameters.index(name)
    except ValueError:
        return None
    if index < len(call.args):
        return call.args[index]
    return None


def _format_expression(expression: ast.AST, arguments: dict[str, str]) -> str | None:
    if isinstance(expression, ast.Name):
        return arguments.get(expression.id)
    if isinstance(expression, ast.Call) and isinstance(expression.func, ast.Attribute):
        if isinstance(expression.func.value, ast.Name):
            value = arguments.get(expression.func.value.id)
            if value is None:
                return None
            if expression.func.attr == "upper":
                return value.upper()
            if expression.func.attr == "lower":
                return value.lower()
    return None


def _generated_fstring_codes(
    expression: ast.JoinedStr,
    helper: ast.FunctionDef | ast.AsyncFunctionDef,
    module: ast.Module,
) -> set[str]:
    parameters = [arg.arg for arg in (*helper.args.posonlyargs, *helper.args.args, *helper.args.kwonlyargs)]
    helper_name = helper.name
    generated: set[str] = set()
    for call in ast.walk(module):
        if not isinstance(call, ast.Call) or _call_name(call) != helper_name:
            continue
        arguments: dict[str, str] = {}
        for value in expression.values:
            if isinstance(value, ast.FormattedValue):
                formatted = value.value
                name = formatted.id if isinstance(formatted, ast.Name) else None
                if isinstance(formatted, ast.Call) and isinstance(formatted.func, ast.Attribute):
                    if isinstance(formatted.func.value, ast.Name):
                        name = formatted.func.value.id
                if name is None:
                    continue
                argument = _argument_value(call, parameters, name)
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    arguments[name] = argument.value
        parts: list[str] = []
        for value in expression.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                result = _format_expression(value.value, arguments)
                if result is None:
                    parts = []
                    break
                parts.append(result)
        if parts:
            code = "".join(parts)
            if _CODE.fullmatch(code):
                generated.add(code)
    return generated


def _bound_codes(scope: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> set[str]:
    values: set[str] = set()
    for node in ast.walk(scope):
        if isinstance(node, ast.For) and isinstance(node.iter, (ast.Tuple, ast.List)):
            names: list[str] = []
            if isinstance(node.target, (ast.Tuple, ast.List)):
                names = [item.id for item in node.target.elts if isinstance(item, ast.Name)]
            if name not in names:
                continue
            index = names.index(name)
            for row in node.iter.elts:
                if isinstance(row, (ast.Tuple, ast.List)) and index < len(row.elts):
                    values.update(_literal_codes(row.elts[index]))
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if any(isinstance(target, ast.Name) and target.id == name for target in targets):
                if isinstance(value, ast.Dict):
                    for item in value.values:
                        values.update(_literal_codes(item))
    return values


def _expression_codes(
    expression: ast.AST,
    scope: ast.FunctionDef | ast.AsyncFunctionDef | None,
    module: ast.Module,
) -> set[str]:
    values = _literal_codes(expression)
    if values:
        return values
    if isinstance(expression, ast.JoinedStr) and scope is not None:
        return _generated_fstring_codes(expression, scope, module)
    if isinstance(expression, ast.Subscript) and isinstance(expression.value, ast.Name) and scope is not None:
        return _bound_codes(scope, expression.value.id)
    if isinstance(expression, ast.Name) and expression.id == "active_code" and scope is not None:
        return _bound_codes(scope, expression.id)
    if isinstance(expression, ast.Name) and expression.id in {"error_code", "cls"}:
        return set()
    if (
        isinstance(expression, ast.Attribute)
        and expression.attr == "error_code"
        and isinstance(expression.value, ast.Name)
        and expression.value.id == "exc"
    ):
        return set()
    return set()


def _helper_categories(tree: ast.Module) -> dict[str, str]:
    result: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            names = {child.id for child in ast.walk(node.returns) if isinstance(child, ast.Name)}
            categories = {_CLASS_CATEGORIES[name] for name in names if name in _CLASS_CATEGORIES}
            if len(categories) == 1:
                result[node.name] = categories.pop()
    return result


def _category_for_call(
    call: ast.Call,
    helper_categories: dict[str, str],
) -> str | None:
    name = _call_name(call)
    if name in _CLASS_CATEGORIES:
        return _CLASS_CATEGORIES[name]
    if name == "ErrorEnvelope":
        category = next((kw.value for kw in call.keywords if kw.arg == "category"), None)
        if isinstance(category, ast.Constant) and isinstance(category.value, str):
            return category.value
        return None
    if name in helper_categories:
        return helper_categories[name]
    return None


def _code_category_overrides(tree: ast.Module) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for node in tree.body:
        value: ast.AST | None = None
        target: ast.AST | None = None
        if isinstance(node, ast.Assign):
            value = node.value
            target = node.targets[0] if node.targets else None
        elif isinstance(node, ast.AnnAssign):
            value, target = node.value, node.target
        if not isinstance(target, ast.Name) or target.id != "_CODE_CATEGORY_MAP" or not isinstance(value, ast.Dict):
            continue
        for code, category in zip(value.keys, value.values, strict=False):
            if (
                isinstance(code, ast.Constant)
                and isinstance(code.value, str)
                and isinstance(category, ast.Constant)
                and isinstance(category.value, str)
            ):
                overrides[code.value] = category.value
    return overrides


def audit_error_codes() -> AuditReport:
    source_codes: set[str] = set()
    source_categories: defaultdict[str, set[str]] = defaultdict(set)
    dynamic_counts: Counter[str] = Counter()
    dynamic_sites: list[str] = []
    passthrough_sites: list[str] = []
    retryable_codes: set[str] = set()
    errors: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = _parent_map(tree)
        helper_categories = _helper_categories(tree)
        code_constants = _module_code_constants(tree)

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                category = _CLASS_CATEGORIES.get(node.name)
                if category:
                    for method in node.body:
                        if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            continue
                        defaults = {
                            argument.arg: default
                            for argument, default in zip(method.args.kwonlyargs, method.args.kw_defaults, strict=False)
                        }
                        default_code = defaults.get("error_code")
                        if default_code is None:
                            continue
                        codes = _literal_codes(default_code)
                        source_codes.update(codes)
                        for code in codes:
                            source_categories[code].add(category)
                        default_retryable = defaults.get("retryable")
                        if isinstance(default_retryable, ast.Constant) and default_retryable.value is True:
                            retryable_codes.update(codes)

            if isinstance(node, ast.Call):
                error_code = next((keyword.value for keyword in node.keywords if keyword.arg == "error_code"), None)
                if error_code is None:
                    continue
                if isinstance(error_code, ast.Name) and error_code.id in code_constants:
                    error_code = ast.Constant(code_constants[error_code.id])
                scope = _enclosing_function(node, parents)
                if not isinstance(error_code, ast.Constant):
                    expression = ast.unparse(error_code)
                    dynamic_counts[expression] += 1
                    location = f"{path.relative_to(ROOT)}:{node.lineno}: {expression}"
                    dynamic_sites.append(location)
                    if (
                        isinstance(error_code, ast.Name)
                        and error_code.id in {"error_code", "cls"}
                        or isinstance(error_code, ast.Attribute)
                        and error_code.attr == "error_code"
                        and isinstance(error_code.value, ast.Name)
                        and error_code.value.id == "exc"
                    ):
                        passthrough_sites.append(location)
                codes = _expression_codes(error_code, scope, tree)
                if (
                    not codes
                    and not (isinstance(error_code, ast.Name) and error_code.id in {"error_code", "cls"})
                    and not (
                        isinstance(error_code, ast.Attribute)
                        and error_code.attr == "error_code"
                        and isinstance(error_code.value, ast.Name)
                        and error_code.value.id == "exc"
                    )
                ):
                    errors.append(f"Could not resolve {location}")
                category = _category_for_call(node, helper_categories)
                for code in codes:
                    source_codes.add(code)
                    if category:
                        source_categories[code].add(category)

            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "_HRESULT_MAP"
                and isinstance(node.value, ast.Dict)
            ):
                for entry in node.value.values:
                    if not isinstance(entry, ast.Tuple) or len(entry.elts) < 3:
                        continue
                    code_node, class_node, retry_node = entry.elts[:3]
                    codes = _literal_codes(code_node)
                    class_name = class_node.id if isinstance(class_node, ast.Name) else None
                    category = _CLASS_CATEGORIES.get(class_name or "")
                    source_codes.update(codes)
                    if isinstance(retry_node, ast.Constant) and retry_node.value is True:
                        retryable_codes.update(codes)
                    for code in codes:
                        if category:
                            source_categories[code].add(category)

            if isinstance(node, ast.Call):
                retryable = next((keyword.value for keyword in node.keywords if keyword.arg == "retryable"), None)
                if isinstance(retryable, ast.Constant) and retryable.value is True:
                    error_code = next((keyword.value for keyword in node.keywords if keyword.arg == "error_code"), None)
                    retryable_codes.update(_expression_codes(error_code, None, tree) if error_code else set())

        if path == PACKAGE / "models" / "envelope_builder.py":
            for code, category in _code_category_overrides(tree).items():
                source_codes.add(code)
                source_categories[code] = {category}

    actual_dynamic_counts = dict(dynamic_counts)
    expected_dynamic_counts = _EXPECTED_DYNAMIC_EXPRESSION_COUNTS
    if actual_dynamic_counts != expected_dynamic_counts:
        errors.append(
            "Dynamic error_code expressions changed; review and update the audited expression list. "
            f"Expected {expected_dynamic_counts}, found {actual_dynamic_counts}"
        )

    catalogue_codes = set(ERROR_CODE_CATALOGUE)
    if source_codes != catalogue_codes:
        missing = sorted(source_codes - catalogue_codes)
        stale = sorted(catalogue_codes - source_codes)
        errors.append(f"Catalogue coverage mismatch: missing={missing}, stale={stale}")

    catalogue_categories = {code: set(definition.categories) for code, definition in ERROR_CODE_CATALOGUE.items()}
    for code in sorted(source_codes | catalogue_codes):
        expected = source_categories.get(code, set())
        actual = catalogue_categories.get(code, set())
        if expected != actual:
            errors.append(f"{code}: catalogue categories {sorted(actual)} differ from producers {sorted(expected)}")

    catalogue_retryable = {code for code, definition in ERROR_CODE_CATALOGUE.items() if definition.retryable}
    if catalogue_retryable != retryable_codes:
        errors.append(
            f"Catalogue retryable codes {sorted(catalogue_retryable)} differ from producers {sorted(retryable_codes)}"
        )

    for code, definition in ERROR_CODE_CATALOGUE.items():
        if not definition.summary.strip():
            errors.append(f"{code}: summary is empty")
        if not definition.categories:
            errors.append(f"{code}: no category is declared")

    return AuditReport(
        errors=tuple(errors),
        source_codes=frozenset(source_codes),
        source_categories={code: frozenset(categories) for code, categories in source_categories.items()},
        dynamic_sites=tuple(sorted(dynamic_sites)),
        passthrough_sites=tuple(sorted(passthrough_sites)),
        retryable_codes=frozenset(retryable_codes),
    )


def main() -> int:
    report = audit_error_codes()
    if report.errors:
        sys.stderr.write("Error-code audit failed:\n")
        for error in report.errors:
            sys.stderr.write(f"- {error}\n")
        return 1
    sys.stdout.write(
        f"Error-code audit passed: {len(report.source_codes)} codes; {len(report.dynamic_sites)} dynamic sites.\n"
    )
    sys.stdout.write(f"Pass-through sites: {len(report.passthrough_sites)}\n")
    for site in report.passthrough_sites:
        sys.stdout.write(f"- {site}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
