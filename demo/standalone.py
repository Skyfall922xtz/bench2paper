"""Package a production web build and prewarmed analyses into one offline HTML file."""

from argparse import ArgumentParser
from base64 import b64encode
from dataclasses import replace
from hashlib import sha256
import json
from mimetypes import guess_type
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import quote

from api.cache import artifact_names
from api.main import Settings
from demo.checks import client_for, demo_matrix, require, run
from demo.fixtures import DATA_DIR, DEMO_NAMES

_SCRIPT = re.compile(r'<script type="module"[^>]*\ssrc="([^"]+)"[^>]*></script>')
_STYLE = re.compile(r'<link rel="stylesheet"[^>]*\shref="([^"]+)"[^>]*>')


def collect_demo(settings: Settings) -> dict:
    fixtures = [settings.fixtures / name for name in DEMO_NAMES]
    assets: dict[str, dict[str, str]] = {}

    def include(name: str, content: bytes) -> str:
        mime_type = guess_type(name)[0] or "application/octet-stream"
        key = sha256(content + mime_type.encode("ascii")).hexdigest()
        if key not in assets:
            assets[key] = {"type": mime_type, "base64": b64encode(content).decode("ascii")}
        return key

    files = {}
    for path in fixtures:
        content = path.read_bytes()
        require(content == (DATA_DIR / path.name).read_bytes(), f"{path.name}: fixture differs from the canonical export.")
        files[path.name] = include(path.name, content)

    runs = {}
    with client_for(replace(settings, demo_mode=True)) as client:
        for template, inputs in demo_matrix(fixtures):
            snapshot, _ = run(client, inputs, template, "demo")
            prefix = f"/artifacts/{snapshot['job_id']}/"
            artifacts = {}
            for name in sorted(artifact_names(snapshot["result"])):
                response = client.get(prefix + quote(name, safe="/"))
                require(response.status_code == 200 and response.content, f"Missing demo artifact: {name}")
                artifacts[name] = include(name, response.content)
            key = json.dumps([template, sorted(path.name for path in inputs)], separators=(",", ":"))
            runs[key] = {"snapshot": snapshot, "files": artifacts}
    return {"fixtures": files, "runs": runs, "assets": assets}


def inline_web_build(build_dir: Path, payload: dict) -> str:
    html = (build_dir / "index.html").read_text(encoding="utf-8")
    scripts = list(_SCRIPT.finditer(html))
    styles = list(_STYLE.finditer(html))
    require(len(scripts) == 1 and len(styles) == 1, "Build the dashboard with one Vite script and stylesheet first.")

    def read_asset(url: str) -> str:
        path = (build_dir / url.lstrip("/")).resolve()
        require(path.is_relative_to(build_dir.resolve()), f"Invalid build asset path: {url}")
        return path.read_text(encoding="utf-8")

    script = read_asset(scripts[0][1])
    stylesheet = read_asset(styles[0][1])
    script = re.sub(r"</script", lambda match: "<\\/" + match[0][2:], script, flags=re.IGNORECASE)
    stylesheet = re.sub(r"</style", lambda match: "<\\/" + match[0][2:], stylesheet, flags=re.IGNORECASE)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    markup = (
        f'<script id="bench2paper-demo-data" type="application/json">{data}</script>\n'
        f'<script type="module">{script}</script>'
    )
    html = html.replace(scripts[0][0], markup, 1)
    return html.replace(styles[0][0], f"<style>{stylesheet}</style>", 1)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--build-dir", type=Path, default=Path("web/dist"))
    args = parser.parse_args()
    html = inline_web_build(args.build_dir, collect_demo(Settings.from_env()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=args.output.parent, encoding="utf-8", mode="w", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(html)
    try:
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Standalone demo: {args.output} ({args.output.stat().st_size / (1024 ** 2):.1f} MiB)")


if __name__ == "__main__":
    main()
