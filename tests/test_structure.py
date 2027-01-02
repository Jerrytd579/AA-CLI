"""Check the organization of the application without importing Windows components."""

import ast
import tempfile
import unittest
from importlib.util import resolve_name
from pathlib import Path

import aa_cli
from aa_cli.launcher import setup_steps

SOURCE = Path(aa_cli.__file__).resolve().parent


def imported_modules(tree, package):
    """Read both absolute and relative imports, including those inside functions."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            # "from aa_cli import gui" and "import aa_cli.gui" have the same dependency.
            for alias in node.names:
                yield f"{base}.{alias.name}"


class StructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Parse once so the checks see function bodies even on a platform
        # where a live window or the optional OCR engine is unavailable.
        cls.sources = {
            path.relative_to(SOURCE): ast.parse(path.read_bytes(), filename=str(path))
            for path in SOURCE.rglob("*.py")
        }

    def test_launcher_compares_installed_version_even_with_old_build_metadata(self):
        """An old .egg-info folder must neither hide an update nor force a reinstall."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "aa_cli").mkdir()
            source = root / "aa_cli" / "__init__.py"

            env = root / ".venv"
            (env / "Scripts").mkdir(parents=True)
            for interpreter in ("python.exe", "pythonw.exe"):
                (env / "Scripts" / interpreter).touch()
            installed = env / "Lib" / "site-packages" / "aa_observer_cli-2.dist-info"
            installed.mkdir(parents=True)
            (installed / "METADATA").write_text("Name: aa-observer-cli\nVersion: 2\n")
            stale = root / "aa_observer_cli.egg-info"
            stale.mkdir()
            (stale / "PKG-INFO").write_text("Name: aa-observer-cli\nVersion: 1\n")
            for version, needs_setup in ((2, False), (1, True), (3, True)):
                source.write_text(f'__version__ = "{version}"\n')
                steps = setup_steps(root)
                self.assertEqual(len(steps), int(needs_setup))
                if steps:
                    self.assertEqual(steps[0][1][1:], ["-I", "-m", "pip", "install", "."])

    def test_readers_settings_and_storage_can_run_without_a_game_session(self):
        # These packages support offline review. Higher layers can call them,
        # but a reader must never start a worker or try to operate the desktop.
        foundation = {"config", "storage", "vision"}
        for path, tree in self.sources.items():
            if path.parts[0] not in foundation:
                continue
            package = ".".join(("aa_cli", *path.parent.parts))
            for name in imported_modules(tree, package):
                if name.startswith("aa_cli."):
                    self.assertIn(
                        name.split(".")[1], foundation | {"__version__"}, f"{path} imports {name}"
                    )

    def test_modules_and_public_definitions_explain_their_purpose(self):
        missing = []
        for path, tree in self.sources.items():
            if not ast.get_docstring(tree):
                missing.append(str(path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not node.name.startswith("_") and not ast.get_docstring(node):
                        missing.append(f"{path}:{node.lineno} {node.name}")
        self.assertEqual(missing, [], "Explain what the reader can use each definition for")
