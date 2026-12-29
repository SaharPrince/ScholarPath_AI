"""Validate every inline browser JavaScript block in the scholarship page with Node.js."""
from pathlib import Path
import re
import subprocess
import tempfile


html = Path("app/static/index.html").read_text(encoding="utf-8")
scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", html, flags=re.IGNORECASE | re.DOTALL)
if not scripts:
    raise SystemExit("Expected at least one inline script, found 0")

for index, script in enumerate(scripts, start=1):
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as handle:
        handle.write(script)
        script_path = Path(handle.name)

    try:
        subprocess.run(["node", "--check", str(script_path)], check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            f"Inline script {index}/{len(scripts)} failed Node.js syntax check."
        ) from exc
    finally:
        script_path.unlink(missing_ok=True)
