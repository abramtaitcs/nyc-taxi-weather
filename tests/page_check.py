"""Run the analytics page headlessly against the committed extract in app/data/ and fail on any error.

This is what the hosted page reads, so it catches a missing or broken extract before a reviewer does.

    uv run python tests/page_check.py
"""

from pathlib import Path

from streamlit.testing.v1 import AppTest

page = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app" / "dashboard.py"), default_timeout=60).run()
problems = [element.value for element in [*page.exception, *page.error]]
if problems or not page.metric:
    raise SystemExit(f"PAGE CHECK FAILED: {problems or 'no headline numbers rendered'}")
print(f"PAGE CHECK PASSED: {len(page.metric)} headline numbers rendered from the committed extract.")
