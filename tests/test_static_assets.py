"""The installable-app files must exist and agree with each other."""

from __future__ import annotations

import json
import struct
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "tgbridge" / "static"


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def test_shell_files_exist():
    for name in ("index.html", "app.js", "styles.css", "sw.js", "manifest.webmanifest"):
        assert (STATIC / name).is_file(), name


def test_manifest_is_valid_and_installable():
    manifest = json.loads((STATIC / "manifest.webmanifest").read_text())
    for key in ("name", "short_name", "start_url", "display", "icons", "theme_color", "background_color"):
        assert key in manifest, key
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    sizes = {icon["sizes"] for icon in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes
    assert any(icon.get("purpose") == "maskable" for icon in manifest["icons"])


def test_manifest_icons_exist_at_the_declared_size():
    manifest = json.loads((STATIC / "manifest.webmanifest").read_text())
    for icon in manifest["icons"]:
        path = STATIC / icon["src"].lstrip("/")
        assert path.is_file(), icon["src"]
        width, height = png_size(path)
        assert f"{width}x{height}" == icon["sizes"]


def test_service_worker_caches_the_shell_and_skips_the_api():
    source = (STATIC / "sw.js").read_text()
    assert "caches.open" in source
    assert "/api/" in source and "/v1/" in source
    assert "skipWaiting" in source


def test_page_wires_up_the_pwa():
    html = (STATIC / "index.html").read_text()
    assert 'rel="manifest"' in html
    assert 'name="viewport"' in html
    assert "viewport-fit=cover" in html
    assert 'src="/app.js"' in html


def test_client_never_hardcodes_a_token():
    source = (STATIC / "app.js").read_text()
    assert "localStorage" in source
    assert "Bearer" in source
    assert "sk-" not in source
