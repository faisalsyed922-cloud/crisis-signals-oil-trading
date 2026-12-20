import tomllib
from pathlib import Path

PYPROJECT = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text())


def test_the_package_is_installable_so_the_replay_command_needs_no_pythonpath():
    assert "build-system" in PYPROJECT
    assert PYPROJECT["build-system"]["build-backend"]


def test_the_sdk_is_a_declared_dependency():
    assert any(dep.split(">")[0].split("=")[0].strip() == "anthropic"
               for dep in PYPROJECT["project"]["dependencies"])
