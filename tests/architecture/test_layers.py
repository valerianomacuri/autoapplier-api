import ast
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "autoapplier"
STDLIB = set(sys.stdlib_module_names)

APPLICATION_FORBIDDEN = {
    "fastapi",
    "starlette",
    "sqlalchemy",
    "langchain",
    "langgraph",
    "openai",
    "pydantic",
}


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # import relativo: se resuelve dentro de la misma capa
                continue
            names.append(node.module or "")
    return names


def _files(layer: str) -> list[Path]:
    return sorted((SRC / layer).rglob("*.py"))


@pytest.mark.parametrize("path", _files("domain"), ids=lambda p: str(p.relative_to(SRC)))
def test_domain_only_imports_stdlib(path: Path):
    for name in _imports(path):
        root = name.split(".")[0]
        if root in STDLIB:
            continue
        pytest.fail(f"{path.relative_to(SRC)} importa '{name}' (domain solo permite stdlib)")


@pytest.mark.parametrize("path", _files("application"), ids=lambda p: str(p.relative_to(SRC)))
def test_application_does_not_import_outer_layers(path: Path):
    for name in _imports(path):
        root = name.split(".")[0]
        if name.startswith("autoapplier.infrastructure"):
            pytest.fail(f"{path.relative_to(SRC)} importa '{name}'")
        if root in APPLICATION_FORBIDDEN or root.startswith(("langchain", "langgraph")):
            pytest.fail(f"{path.relative_to(SRC)} importa '{name}' (prohibido en application)")


def test_layers_are_discovered():
    assert (SRC / "domain" / "errors.py").exists()
