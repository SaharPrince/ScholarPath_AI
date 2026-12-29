"""Regression tests for the inline JavaScript syntax checker."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CHECKER_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_frontend_js.py"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for frontend syntax checks")
class FrontendJavaScriptCheckerTests(unittest.TestCase):

    def _run_checker(self, html: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as workspace:
            page = Path(workspace) / "app" / "static" / "index.html"
            page.parent.mkdir(parents=True)
            page.write_text(html, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(CHECKER_SCRIPT)],
                cwd=workspace,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_accepts_multiple_inline_script_blocks(self):
        result = self._run_checker(
            """
            <html><head>
              <script>(() => { document.documentElement.dataset.theme = "light"; })();</script>
            </head><body>
              <script>window.scholarPathReady = true;</script>
            </body></html>
            """
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)

    def test_fails_when_any_inline_script_contains_invalid_javascript(self):
        result = self._run_checker(
            """
            <html><head>
              <script>window.themeBootstrapReady = true;</script>
            </head><body>
              <script>const broken = ;</script>
            </body></html>
            """
        )
        self.assertNotEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("Inline script 2/2", result.stderr)


if __name__ == "__main__":
    unittest.main()
