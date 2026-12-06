import tomllib
from pathlib import Path

import sigdrift


def test_package_version_matches_pyproject():
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    assert sigdrift.__version__ == project["version"]
