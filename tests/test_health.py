"""Health check: project folders, package imports and dependencies."""

import importlib
import os
from pathlib import Path

import pytest

# Hide the pygame welcome banner during tests.
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PACKAGES = ["simulator", "controller", "scenarios", "faults",
            "validation", "analysis", "comparison", "release", "utils"]
MODULES = ["utils.config", "utils.data_models", "utils.logger"]
DEPENDENCIES = ["numpy", "pandas", "matplotlib", "pygame", "streamlit", "pytest"]
REQUIRED_PATHS = ["app.py", "requirements.txt", "README.md", "PROJECT_STATUS.md",
                  "pytest.ini", "data/scenarios", "data/results", "data/comparisons",
                  "data/releases", "tests"]


@pytest.mark.parametrize("package", PACKAGES)
def test_package_imports(package):
    assert importlib.import_module(package) is not None


@pytest.mark.parametrize("module", MODULES)
def test_module_imports(module):
    assert importlib.import_module(module) is not None


@pytest.mark.parametrize("dependency", DEPENDENCIES)
def test_dependency_imports(dependency):
    assert importlib.import_module(dependency) is not None


@pytest.mark.parametrize("relative_path", REQUIRED_PATHS)
def test_required_paths_exist(relative_path):
    assert (PROJECT_ROOT / relative_path).exists()


def test_requirements_lists_all_dependencies():
    text = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for dependency in DEPENDENCIES:
        assert dependency in text
