"""Guard test: print() and logging output must stay encodable with cp932.

On a Japanese Windows host, redirecting stdout (a pipe, a file, a task
runner, CI logs, subprocess capture) makes Python fall back to the ANSI
code page cp932 unless the encoding is overridden. A status symbol such as
a check mark, cross, or emoji cannot be encoded there and raises
UnicodeEncodeError mid-script - sometimes after destructive work has
already happened (see fast_domain.tasks.repom.reset_migration, which drops
the alembic version table and deletes migration files before printing its
success line; repom#152 hit the same issue). Use the ASCII markers instead
([OK]/[NG]/[WARN]/[INFO]); Japanese message text is fine, since cp932
encodes it without trouble.

This walks every module under src/fast_domain with an AST parse (rather
than importing modules or grepping text), so a lazily constructed message
is caught just as reliably as a top-level one.
"""

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "fast_domain"

_LOG_METHOD_NAMES = {
    "debug", "info", "warning", "warn", "error", "exception", "critical", "log",
}


def _iter_source_files():
    return sorted(SRC_ROOT.rglob("*.py"))


def _is_cp932_unsafe(text: str) -> bool:
    try:
        text.encode("cp932")
    except UnicodeEncodeError:
        return True
    return False


def _string_literal_parts(node: ast.expr):
    """Yield every string literal inside a print()/logging call argument.

    Walks the whole argument expression, so literals combined with "+",
    conditional expressions and f-string literal segments are all checked.
    Runtime values (names, calls) can't be checked statically.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            yield child.value


def _is_print_or_log_call(node: ast.Call) -> bool:
    if isinstance(node.func, ast.Name) and node.func.id == "print":
        return True
    return isinstance(node.func, ast.Attribute) and node.func.attr in _LOG_METHOD_NAMES


def _cp932_unsafe_lines(source_path: Path) -> list[int]:
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))
    offending_lines = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_print_or_log_call(node):
            continue

        arguments = list(node.args) + [kw.value for kw in node.keywords]
        for argument in arguments:
            if any(_is_cp932_unsafe(part) for part in _string_literal_parts(argument)):
                offending_lines.append(node.lineno)
                break

    return offending_lines


def test_print_and_logging_output_is_cp932_safe():
    source_files = _iter_source_files()
    assert source_files, f"no modules found under {SRC_ROOT}"
    violations = {}

    for source_path in source_files:
        offending_lines = _cp932_unsafe_lines(source_path)
        if offending_lines:
            violations[str(source_path.relative_to(SRC_ROOT))] = offending_lines

    assert not violations, (
        "print()/logging calls must not contain characters unencodable in "
        "cp932 (the default stdout encoding on a Japanese Windows host) - "
        "replace status symbols with the ASCII [OK]/[NG]/[WARN]/[INFO] "
        f"markers: {violations}"
    )
