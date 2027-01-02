"""Validate every inline JavaScript block in static browser pages with Node.js."""
from pathlib import Path
import re
import subprocess
import tempfile


html_paths = sorted(Path("app/static").glob("*.html"))
if not html_paths:
    raise SystemExit("Expected at least one static HTML page, found 0")

checked = 0
for html_path in html_paths:
    html = html_path.read_text(encoding="utf-8")
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", html, flags=re.IGNORECASE | re.DOTALL)
    for index, script in enumerate(scripts, start=1):
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as handle:
            handle.write(script)
            script_path = Path(handle.name)
        try:
            subprocess.run(["node", "--check", str(script_path)], check=True)
        except subprocess.CalledProcessError as exc:
            raise SystemExit(
                f"Inline script {index}/{len(scripts)} in {html_path} failed Node.js syntax check."
            ) from exc
        finally:
            script_path.unlink(missing_ok=True)
        checked += 1

if checked == 0:
    raise SystemExit("Expected at least one inline browser JavaScript block.")
print(f"Checked {checked} inline JavaScript block(s) across {len(html_paths)} static page(s).")
