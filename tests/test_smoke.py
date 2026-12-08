"""Smoke test: the package imports and has a version."""

import job_scout


def test_version_is_a_string() -> None:
    assert isinstance(job_scout.__version__, str)
    assert job_scout.__version__ == "0.1.0"


def test_every_module_imports() -> None:
    import importlib
    import pkgutil

    for info in pkgutil.walk_packages(job_scout.__path__, prefix="job_scout."):
        importlib.import_module(info.name)
