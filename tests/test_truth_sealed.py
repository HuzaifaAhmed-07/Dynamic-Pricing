"""Rule 1: only simulate, evaluate and tests may read the answer key.

This scans source code. It catches mistakes, not someone deliberately hiding a path.
"""

import ast
import json
import re
from importlib.util import resolve_name
from pathlib import Path

import pytest

from pricing.paths import ROOT

PACKAGE = ROOT / "src" / "pricing"
# Shows the finished scores to the reader. It gives no advice, so nothing can leak into a price.
EVIDENCE_PAGE = ROOT / "dashboard" / "views" / "evidence.py"
SEALED = ("simulate", "evaluate")
SCANNED_DIRS = ("src", "dashboard", "notebooks")


def is_allowed(path: Path) -> bool:
    return any(path.is_relative_to(PACKAGE / name) for name in SEALED)


def python_from_cell(cell: str) -> str:
    """Turn notebook-only syntax into Python, keeping its text so it is still scanned."""
    if cell.lstrip().startswith("%%"):
        return f"cell_magic = {cell!r}"
    cell = re.sub(r"\\\n\s*", " ", cell)  # join lines continued with a backslash
    lines = []
    for line in cell.split("\n"):
        magic = re.match(r"(\s*)(?:[\w, ]+=\s*)?[%!?]", line)
        if magic or re.fullmatch(r"\s*[\w.]+\?{1,2}\s*", line):
            indent = line[: len(line) - len(line.lstrip())]
            line = f"{indent}line_magic = {line!r}"
        lines.append(line)
    return "\n".join(lines)


def read_code(path: Path) -> str:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix != ".ipynb":
        return text
    cells = [c for c in json.loads(text)["cells"] if c["cell_type"] == "code"]
    return "\n".join(python_from_cell("".join(c["source"])) for c in cells)


def docstring_ids(tree: ast.AST) -> set[int]:
    """Plain text statements may mention the rule without breaking it."""
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }


def is_sealed_module(name: str) -> bool:
    return any(f"{name}.".startswith(f"pricing.{sealed}.") for sealed in SEALED)


def reaches_whole_data_folder(node: ast.AST) -> bool:
    """`ROOT / "data"`, `Path("data")` or `RAW_DIR.parent`: a search there would find truth."""
    match node:
        case ast.BinOp(op=ast.Div(), right=ast.Constant(value="data" | "data/")):
            return True
        case ast.Call(
            func=ast.Name(id="Path") | ast.Attribute(attr="Path"),
            args=[ast.Constant(value="data" | "data/"), *_],
        ):
            return True
        case ast.Attribute(
            attr="parent" | "parents", value=ast.Name(id=name) | ast.Attribute(attr=name)
        ):
            return name.endswith("_DIR")
    return False


def find_violations(
    code: str,
    package: str = "pricing.clean",
    may_import_sealed: bool = False,
    may_build_data_paths: bool = False,
    may_read_elasticity_scores: bool = False,
) -> list[str]:
    """List rule 1 violations in `code`, which belongs to `package`."""
    tree = ast.parse(code)
    docstrings = docstring_ids(tree)
    found = []
    for node in ast.walk(tree):
        texts: list[str] = []
        modules: list[str] = []
        match node:
            case ast.Constant(value=str() as text) if id(node) not in docstrings:
                texts = [text]
                modules = [text]  # importlib.import_module("pricing.simulate")
            case ast.Constant(value=bytes() as raw):
                texts = [raw.decode("latin-1")]
            case ast.Attribute(attr=text):
                texts = [text]
                modules = [ast.unparse(node)]  # pricing.simulate after `import pricing`
            case ast.Name(id=text) | ast.arg(arg=text):
                texts = [text]
            case ast.keyword(arg=str() as text):
                texts = [text]
            case ast.Import(names=names):
                modules = [alias.name for alias in names]
            case ast.ImportFrom(module=module, names=names, level=level):
                base = resolve_name("." * level + (module or ""), package if level else None)
                modules = [f"{base}.{alias.name}" for alias in names]
        line = getattr(node, "lineno", "?")
        if any("truth" in text.lower() for text in texts + modules):
            found.append(f"line {line}: mentions the answer key")
        elif any(
            re.search(r"(^|/)(simulator|scenarios|mess|shop_products)(\.\w+)?$", text)
            for text in texts
        ):
            found.append(f"line {line}: reads what the simulator knows")
        elif any(
            re.search(r"elasticity(_sku)?_(scores|summary)", text)
            and not (may_read_elasticity_scores and text == "elasticity_scores.csv")
            for text in texts
        ):
            found.append(f"line {line}: reads a report that holds true elasticities")
        elif not may_import_sealed and any(is_sealed_module(m) for m in modules):
            found.append(f"line {line}: uses a sealed package")
        elif not may_build_data_paths and reaches_whole_data_folder(node):
            found.append(f"line {line}: reaches all of data/, use a folder from pricing.paths")
    return found


def scanned_files() -> list[Path]:
    files = list(ROOT.glob("*.py"))
    for folder in SCANNED_DIRS:
        for pattern in ("*.py", "*.ipynb"):
            files += (ROOT / folder).rglob(pattern)
    return [p for p in files if ".ipynb_checkpoints" not in p.parts and not is_allowed(p)]


def package_of(path: Path) -> str:
    if not path.is_relative_to(PACKAGE):
        return "__main__"
    return ".".join(path.parent.relative_to(PACKAGE.parent).parts)


def test_scan_covers_the_code():
    scanned = set(scanned_files())
    for name in ("cli.py", "api.py", "service.py"):
        assert PACKAGE / name in scanned
    for name in ("scrape", "calibrate", "clean", "features", "models", "optimize"):
        assert PACKAGE / name / "__init__.py" in scanned


def test_only_sealed_packages_reach_truth():
    problems = [
        f"{path.relative_to(ROOT)} {problem}"
        for path in scanned_files()
        # The CLI launches the simulator and the evaluation, but may not touch their data.
        for problem in find_violations(
            read_code(path),
            package=package_of(path),
            may_import_sealed=path == PACKAGE / "cli.py",
            may_build_data_paths=path == PACKAGE / "paths.py",
            may_read_elasticity_scores=path == EVIDENCE_PAGE,
        )
    ]
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize(
    "code",
    [
        'open("data/truth/ledger.parquet")',
        'path = ROOT / "data" / "Truth"',
        'path = f"{root}/truth/x.csv"',
        "from pricing.simulate.truth import TRUTH_DIR",
        "from pricing import simulate",
        "from ..simulate import world",
        "import pricing.evaluate as e",
        'importlib.import_module("pricing.simulate")',
        "folder = paths.TRUTH_DIR",
        'load_config("simulator")',
        'open("config/simulator.yaml")',
        'load_config("mess")',
        'load_config("scenarios")',
        'pd.read_csv(CONFIG_DIR / "shop_products.csv")',
        "import pricing\npricing.simulate.world.load()",
        '(ROOT / "data").rglob("*.parquet")',
        'Path("data").rglob("*.csv")',
        'RAW_DIR.parent.rglob("*.csv")',
        'pd.read_csv(REPORTS_DIR / "elasticity_sku_scores.csv")',
    ],
)
def test_scan_catches_violations(code):
    assert find_violations(code)


@pytest.mark.parametrize(
    "code",
    [
        '"""Never reads data/truth."""',
        "from pricing.paths import CLEAN_DIR",
        "from pricing.optimize import grid",
        "model.evaluate(x)",
        "from .evaluate import wape",  # pricing.clean.evaluate is not the sealed package
        'body = response["data"]',
        'pd.read_csv(RAW_DIR / "catalog" / "item_list.csv")',
    ],
)
def test_scan_accepts_normal_code(code):
    assert not find_violations(code)


def test_only_the_evidence_page_may_read_one_report_with_true_elasticities():
    assert EVIDENCE_PAGE in scanned_files()
    allowed = 'pd.read_csv(REPORTS_DIR / "elasticity_scores.csv")'
    assert not find_violations(allowed, may_read_elasticity_scores=True)
    assert find_violations(allowed)
    for code in (
        'pd.read_csv(REPORTS_DIR / "elasticity_sku_scores.csv")',
        'open("data/truth/elasticity_scores.csv")',
        "import pricing.evaluate",
    ):
        assert find_violations(code, may_read_elasticity_scores=True)


def test_cli_may_import_sealed_packages_but_not_truth():
    assert not find_violations("from pricing.simulate import run", may_import_sealed=True)
    assert find_violations("from pricing.simulate.truth import TRUTH_DIR", may_import_sealed=True)


@pytest.mark.parametrize(
    "cell",
    [
        "%matplotlib inline",
        "if True:\n    %time f()",
        "files = !ls reports",
        "df.head?",
        "!python -m \\\n    pip list",
        "%%bash\nls | head",
    ],
)
def test_notebook_syntax_is_understood(cell):
    assert not find_violations(python_from_cell(cell))


@pytest.mark.parametrize("cell", ["!head data/truth/a.csv", "%%bash\ncat data/truth/a.csv"])
def test_notebook_commands_are_scanned(cell):
    assert find_violations(python_from_cell(cell))
