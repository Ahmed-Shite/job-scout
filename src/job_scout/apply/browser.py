"""The only module that imports Playwright (lazily, so the base install does not need it).

It opens a VISIBLE Chromium window with a persistent profile folder (so the person's own
manual logins stay), reads form fields, and types or selects values. It has no code that
presses a submit, send or final-apply control, never logs in, never touches a CAPTCHA, and
uses no proxy and no stealth tricks: the page can see that a robot is driving.
"""

from __future__ import annotations

import importlib.util
import select
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from job_scout.apply.driver import Mark, Obstacle
from job_scout.apply.models import FieldKind, FormField
from job_scout.interfaces import ApplyError, PdfRenderError

INSTALL_HINT = "uv sync --extra apply && uv run playwright install chromium"
_NAV_TIMEOUT_MS = 45_000
_SETTLE_MS = 8_000
_POLL_MS = 400
_COLORS = {Mark.FILLED: "#1a7f37", Mark.ATTENTION: "#d97706"}

# --- page scripts: they only read the page or add a highlight; none presses anything -----

_EXTRACT_JS = """
(frameIdx) => {
  const txt = (el) => (el ? (el.innerText || el.textContent || '') : '').replace(/\\s+/g, ' ').trim();
  const shown = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0;
  };
  const byIds = (value) => (value || '').split(/\\s+/).filter(Boolean)
    .map((i) => txt(document.getElementById(i))).join(' ').trim();
  const labelOf = (el) => {
    const named = byIds(el.getAttribute('aria-labelledby'));
    if (named) return named;
    if (el.labels && el.labels.length) {
      const t = Array.from(el.labels).map(txt).join(' ').trim();
      if (t) return t;
    }
    const aria = el.getAttribute('aria-label');
    if (aria) return aria.trim();
    const wrap = el.closest('label');
    if (wrap && txt(wrap)) return txt(wrap);
    return (el.getAttribute('placeholder') || '').trim();
  };
  const groupLabel = (el) => {
    const g = el.closest('fieldset, [role=radiogroup], [role=group]');
    if (!g) return '';
    const legend = g.querySelector('legend');
    if (legend) return txt(legend);
    return byIds(g.getAttribute('aria-labelledby')) || g.getAttribute('aria-label') || '';
  };
  const nearbyQuestion = (el, options) => {
    let box = el.parentElement;
    for (let i = 0; i < 3 && box; i += 1, box = box.parentElement) {
      if (box.querySelectorAll('input[type=radio]').length < options.length) continue;
      let t = txt(box);
      for (const o of options) t = t.replace(o, ' ');
      t = t.replace(/\\s+/g, ' ').trim();
      if (t) return t;
    }
    return '';
  };
  const skip = ['hidden', 'submit', 'button', 'reset', 'image', 'password', 'search'];
  const fields = [], groups = {}, firsts = {};
  let n = 0;
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const tag = el.tagName.toLowerCase();
    const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : tag;
    if (skip.includes(type) || el.disabled) continue;
    const box = type === 'checkbox' || type === 'radio';
    const labelShown = box && el.labels && el.labels.length > 0 && shown(el.labels[0]);
    if (type !== 'file' && !shown(el) && !labelShown) continue;
    n += 1;
    const id = frameIdx + '-' + n;
    el.setAttribute('data-jsf', id);
    const required = el.required || el.getAttribute('aria-required') === 'true';
    if (type === 'radio') {
      const name = el.getAttribute('name') || ('r' + n);
      if (!groups[name]) {
        groups[name] = {key: 'grp-' + id, label: groupLabel(el), kind: 'radio', name,
                        options: [], required, placeholder: '', choices: {}};
        fields.push(groups[name]);
        firsts[name] = el;
      }
      const option = labelOf(el) || el.value;
      groups[name].options.push(option);
      groups[name].choices[option] = id;
      continue;
    }
    const custom = tag !== 'select' && (el.getAttribute('role') === 'combobox'
      || el.getAttribute('aria-haspopup') === 'listbox'
      || el.getAttribute('aria-autocomplete') === 'list');
    const kinds = {select: 'select', textarea: 'textarea', checkbox: 'checkbox', file: 'file',
                   email: 'email', tel: 'tel', url: 'url', number: 'number'};
    const options = tag === 'select'
      ? Array.from(el.options).filter((o) => o.value !== '' && txt(o)).map(txt) : [];
    fields.push({key: id, label: labelOf(el) || groupLabel(el), name: el.name || el.id || '',
                 kind: custom ? 'combobox' : (kinds[type] || 'text'), options, required,
                 placeholder: el.getAttribute('placeholder') || '', choices: {}});
  }
  for (const name of Object.keys(groups)) {
    if (!groups[name].label) groups[name].label = nearbyQuestion(firsts[name], groups[name].options);
  }
  return fields;
}
"""

_OBSTACLE_JS = """
() => {
  const text = (document.body.innerText || '').toLowerCase();
  const tall = (el) => el.getBoundingClientRect().height > 65;
  const frame = Array.from(document.querySelectorAll('iframe')).some(
    (f) => /recaptcha|hcaptcha|turnstile|captcha|challenges\\.cloudflare/i.test(f.src || '') && tall(f));
  const widget = Array.from(document.querySelectorAll('.g-recaptcha, .h-captcha, .cf-turnstile'))
    .some(tall);
  const said = /verify you are human|are you a robot|not a robot|je ne suis pas un robot/.test(text);
  const login = Array.from(document.querySelectorAll('input[type=password]'))
    .some((e) => e.offsetParent !== null);
  return {captcha: frame || widget || said, login};
}
"""

_APPLY_LINK_JS = """
() => {
  const wanted = /^(apply|apply now|apply here|apply for this (job|position|role)|postuler|je postule|postuler maintenant)\\b/i;
  const hrefs = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const label = (a.innerText || a.getAttribute('aria-label') || '').trim();
    if (!wanted.test(label)) continue;
    let url;
    try { url = new URL(a.href, location.href); } catch (e) { continue; }
    if (/^https?:$/.test(url.protocol) && url.hostname !== location.hostname) hrefs.add(url.href);
  }
  return hrefs.size === 1 ? Array.from(hrefs)[0] : null;
}
"""

_MARK_JS = """
(el, color) => {
  const target = el.getBoundingClientRect().width > 0 ? el
    : (el.closest('label, div') || el.parentElement);
  if (target) { target.style.outline = '3px solid ' + color; target.style.outlineOffset = '2px'; }
}
"""

_BANNER_JS = """
(text) => {
  const bar = document.createElement('div');
  bar.textContent = text;
  bar.style.cssText = 'position:fixed;left:12px;right:12px;bottom:12px;z-index:2147483647;'
    + 'background:#111;color:#fff;padding:10px 14px;border-radius:6px;opacity:.93;'
    + 'font:14px/1.4 system-ui,sans-serif;pointer-events:none;';
  document.body.appendChild(bar);
}
"""


def playwright_available() -> bool:
    """True when the ``apply`` extra (Playwright) is installed."""
    return importlib.util.find_spec("playwright") is not None


def _import_playwright() -> ModuleType:
    try:
        import playwright.sync_api as sync_api
    except ImportError as exc:
        raise ApplyError(
            "The apply assistant needs the optional 'apply' extra.", hint=INSTALL_HINT
        ) from exc
    module: ModuleType = sync_api
    return module


def chromium_installed() -> bool:
    """True when Playwright's Chromium is downloaded (False if Playwright is missing)."""
    if not playwright_available():
        return False
    sync_api = _import_playwright()
    try:
        with sync_api.sync_playwright() as pw:
            return bool(Path(pw.chromium.executable_path).exists())
    except sync_api.Error:
        return False


def render_pdf_chromium(html: str, path: Path) -> None:
    """Print ``html`` to an A4 PDF with headless Chromium (the page's own CSS sets margins)."""
    try:
        sync_api = _import_playwright()
    except ApplyError as exc:
        raise PdfRenderError(exc.message, hint=exc.hint) from exc
    try:
        with sync_api.sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(html, wait_until="load")
                page.pdf(
                    path=str(path), format="A4", print_background=True, prefer_css_page_size=True
                )
            finally:
                browser.close()
    except sync_api.Error as exc:
        raise PdfRenderError(
            "Chromium could not write the PDF.", hint=f"Run: {INSTALL_HINT}"
        ) from exc


def _enter_pressed() -> bool:
    """True once Enter was pressed in the terminal (or the terminal is closed). Never blocks."""
    if sys.platform == "win32":
        import msvcrt

        if not msvcrt.kbhit():
            return False
        return msvcrt.getwch() in ("\r", "\n")
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0)
    except (OSError, ValueError):
        return True  # no usable terminal: do not wait forever
    if not ready:
        return False
    sys.stdin.readline()
    return True


class PlaywrightDriver:
    """``FormDriver`` on top of a persistent Chromium window."""

    def __init__(self, user_data_dir: Path, *, headless: bool = False) -> None:
        """Start Chromium with ``user_data_dir`` as its profile (logins persist there)."""
        self._api = _import_playwright()
        user_data_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._pw = self._api.sync_playwright().start()
            self._context = self._pw.chromium.launch_persistent_context(
                str(user_data_dir),
                headless=headless,
                no_viewport=not headless,
                viewport={"width": 1280, "height": 1700} if headless else None,
            )
        except self._api.Error as exc:
            raise ApplyError(
                "Could not start the Chromium window.", hint=f"Run: {INSTALL_HINT}"
            ) from exc
        self._headless = headless
        self._page: Any = self._context.pages[0] if self._context.pages else None
        if self._page is None:
            self._page = self._context.new_page()
        self._targets: dict[str, tuple[Any, str]] = {}
        self._choices: dict[str, dict[str, tuple[Any, str]]] = {}

    # ---------------------------------------------------------------- navigation

    def _settle(self) -> None:
        try:
            self._page.wait_for_load_state("networkidle", timeout=_SETTLE_MS)
            self._page.wait_for_selector("input, textarea, select", timeout=_SETTLE_MS)
        except self._api.Error:
            pass  # a page without fields (a listing) is fine; the caller decides

    def open(self, url: str) -> None:
        """Go to ``url`` and wait for the page to settle."""
        try:
            self._page.goto(url, wait_until="domcontentloaded", timeout=_NAV_TIMEOUT_MS)
        except self._api.Error as exc:
            raise ApplyError(f"Could not open the page: {type(exc).__name__}.") from exc
        self._settle()

    def current_url(self) -> str:
        """Address of the page now shown."""
        return str(self._page.url)

    def follow_external_apply_link(self) -> bool:
        """Go to the listing's single external 'Apply' address (a plain navigation)."""
        try:
            href = self._page.evaluate(_APPLY_LINK_JS)
        except self._api.Error:
            return False
        if not isinstance(href, str):
            return False
        self.open(href)
        return True

    def obstacle(self) -> Obstacle | None:
        """A visible CAPTCHA or password box on the page, if any."""
        try:
            found = self._page.evaluate(_OBSTACLE_JS)
        except self._api.Error:
            return None
        if found.get("captcha"):
            return Obstacle.CAPTCHA
        return Obstacle.LOGIN if found.get("login") else None

    # ---------------------------------------------------------------- reading

    def extract_fields(self) -> list[FormField]:
        """Describe every fillable field in every frame of the page."""
        self._targets.clear()
        self._choices.clear()
        fields: list[FormField] = []
        for index, frame in enumerate(self._page.frames):
            try:
                raw = frame.evaluate(_EXTRACT_JS, index)
            except self._api.Error:
                continue
            fields.extend(self._register(frame, item) for item in raw)
        return fields

    def _register(self, frame: Any, item: dict[str, Any]) -> FormField:
        key = str(item["key"])
        if item["choices"]:
            self._choices[key] = {
                option: (frame, f'[data-jsf="{jsf}"]') for option, jsf in item["choices"].items()
            }
        else:
            self._targets[key] = (frame, f'[data-jsf="{key}"]')
        return FormField(
            key=key,
            label=str(item["label"]),
            kind=FieldKind(item["kind"]),
            name=str(item["name"]),
            options=tuple(str(o) for o in item["options"]),
            required=bool(item["required"]),
            placeholder=str(item["placeholder"]),
        )

    # ---------------------------------------------------------------- writing

    def _locator(self, field: FormField) -> Any:
        target = self._targets.get(field.key)
        if target is None:
            raise ApplyError("The field is no longer on the page.")
        frame, selector = target
        return frame.locator(selector)

    def _run(self, action: str, call: Any) -> None:
        try:
            call()
        except self._api.Error as exc:
            raise ApplyError(f"{action} failed ({type(exc).__name__}).") from exc

    def fill_text(self, field: FormField, value: str) -> None:
        """Type ``value`` into a text field."""
        self._run("Typing", lambda: self._locator(field).fill(value, timeout=5000))

    def choose(self, field: FormField, option: str) -> None:
        """Pick an option of a dropdown or radio group."""
        if field.kind is FieldKind.RADIO:
            frame, selector = self._choices[field.key][option]
            self._run("Choosing", lambda: frame.locator(selector).check(timeout=5000))
            return
        self._run(
            "Choosing", lambda: self._locator(field).select_option(label=option, timeout=5000)
        )

    def tick(self, field: FormField) -> None:
        """Tick a checkbox."""
        self._run("Ticking", lambda: self._locator(field).check(timeout=5000))

    def upload(self, field: FormField, path: Path) -> None:
        """Attach a file to a file field."""
        self._run("Uploading", lambda: self._locator(field).set_input_files(str(path)))

    # ---------------------------------------------------------------- feedback

    def mark(self, field: FormField, mark: Mark) -> None:
        """Outline a field in green (filled) or orange (needs you)."""
        try:
            if field.key in self._choices:
                frame, selector = next(iter(self._choices[field.key].values()))
                frame.locator(selector).evaluate(_MARK_JS, _COLORS[mark])
            else:
                self._locator(field).evaluate(_MARK_JS, _COLORS[mark])
        except (self._api.Error, ApplyError):
            return  # highlighting is a courtesy; never stop for it

    def banner(self, text: str) -> None:
        """Show a note at the bottom of the page."""
        try:
            self._page.evaluate(_BANNER_JS, text)
        except self._api.Error:
            return

    def screenshot(self, path: Path) -> None:
        """Save a picture of the whole page."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._page.screenshot(path=str(path), full_page=True)

    # ---------------------------------------------------------------- finishing

    def wait_until_closed(self) -> None:
        """Wait until the window is closed or the person presses Enter in the terminal."""
        if self._headless:
            return
        while not _enter_pressed():
            try:
                self._page.wait_for_timeout(_POLL_MS)
            except self._api.Error:
                return  # the window was closed

    def close(self) -> None:
        """Close the browser (the window may already be gone)."""
        try:
            self._context.close()
            self._pw.stop()
        except self._api.Error:
            return
