"""The assistant must not be able to submit, log in, solve CAPTCHAs or hide itself.

Three layers: the driver interface has no such method, a fake driver run only ever calls
fill-type methods, and a scan of the source of ``job_scout.apply`` finds no code that
clicks, presses keys, sends events or hides the robot.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import get_type_hints

import job_scout.apply as apply_package
from job_scout.apply import driver as driver_module
from job_scout.apply.driver import FormDriver
from tests.apply.fakes import FakeDriver

APPLY_DIR = Path(apply_package.__file__).parent
FORBIDDEN_WORDS = ("submit", "send", "click", "press", "login", "log_in", "captcha", "solve")
FORBIDDEN_ATTRS = {
    "click", "dblclick", "tap", "press", "press_sequentially", "dispatch_event", "submit",
    "requestSubmit", "get_by_role", "get_by_text", "query_selector", "keyboard", "mouse",
    "touchscreen", "add_init_script", "set_extra_http_headers", "route",
}  # fmt: skip
FORBIDDEN_KWARGS = {"proxy", "user_agent", "extra_http_headers", "ignore_default_args"}
FORBIDDEN_TEXT = re.compile(
    r"\.click\(|\.dblclick\(|\.submit\(|requestSubmit|dispatchEvent|\.press\(|\.tap\("
    r"|navigator\.webdriver|navigator\.plugins"
)


def _sources() -> list[Path]:
    return sorted(APPLY_DIR.glob("*.py"))


def test_driver_interface_has_no_submit_like_method() -> None:
    members = {name for name in vars(FormDriver) if not name.startswith("_")}
    assert members, "the protocol should list its methods"
    for name in members:
        assert not any(word in name for word in FORBIDDEN_WORDS), name
    assert "FormDriver" in vars(driver_module) and get_type_hints(FormDriver.open) is not None


def test_the_fake_driver_run_only_uses_fill_methods(
    tmp_path: Path,
) -> None:
    from tests.apply.test_session import make_fields, run_fake_session

    driver = run_fake_session(FakeDriver([make_fields()]), tmp_path)
    allowed = {
        "open", "extract_fields", "follow_external_apply_link", "fill_text", "choose", "tick",
        "upload", "mark", "banner", "screenshot",
    }  # fmt: skip
    assert driver.methods() <= allowed
    assert {"fill_text", "upload", "mark", "banner"} <= driver.methods()


def test_no_apply_code_clicks_presses_or_hides_the_robot() -> None:
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        assert not FORBIDDEN_TEXT.search(text), f"{path.name}: {FORBIDDEN_TEXT.search(text)}"
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Attribute):
                assert node.attr not in FORBIDDEN_ATTRS, f"{path.name}:{node.lineno} {node.attr}"
            if isinstance(node, ast.keyword):
                assert node.arg not in FORBIDDEN_KWARGS, f"{path.name}:{node.lineno} {node.arg}"
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                assert not any("stealth" in n for n in names), path.name


def test_only_browser_py_imports_playwright() -> None:
    for path in _sources():
        imports_it = re.search(r"^\s*(?:import|from)\s+playwright", path.read_text(), re.MULTILINE)
        assert bool(imports_it) == (path.name == "browser.py"), path.name


def test_playwright_is_imported_lazily_in_browser_py() -> None:
    tree = ast.parse((APPLY_DIR / "browser.py").read_text(encoding="utf-8"))
    for node in tree.body:  # module level: no playwright import
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
            assert not any(n.startswith("playwright") for n in names)


def test_passwords_are_only_looked_for_never_typed() -> None:
    for path in _sources():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "password" in line.lower():
                assert ".fill(" not in line and "fill_text" not in line, line
