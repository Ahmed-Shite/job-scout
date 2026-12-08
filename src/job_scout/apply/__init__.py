"""Apply assistant: fills an application form in a visible browser; the human submits.

Guardrail (see ARCHITECTURE.md): this package may fill application forms, but it never
submits them, never logs in, never solves or bypasses CAPTCHAs and never hides that a
robot is driving. Only ``browser.py`` imports Playwright.
"""
