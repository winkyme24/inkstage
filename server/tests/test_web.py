import mimetypes
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient, Response
from starlette.staticfiles import StaticFiles

from app.core.config import Settings
from app.core.web import WebStaticFiles
from app.main import create_app


def assert_static_headers(response: Response, cache_control: str) -> None:
    assert response.headers["cache-control"] == cache_control
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    directives = {
        item.strip() for item in response.headers["content-security-policy"].split(";")
    }
    assert {
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "connect-src 'self'",
        "frame-ancestors 'none'",
    } <= directives


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "dist"
    (directory / "assets").mkdir(parents=True)
    (directory / "index.html").write_text("<main>Sample app</main>", encoding="utf-8")
    (directory / "assets/app-aB9c_D7e.js").write_text("sample();", encoding="utf-8")
    (directory / "assets/ordinary.css").write_text("main {}", encoding="utf-8")
    (directory / "assets/logo-original.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside marker", encoding="utf-8")
    # Make sure the API prefix is excluded even when a matching file exists.
    (directory / "api").mkdir()
    (directory / "api/missing").write_text("static marker", encoding="utf-8")
    return directory


@pytest.fixture
async def web_client(settings: Settings, web_dir: Path) -> AsyncIterator[AsyncClient]:
    settings.web_dir = web_dir
    app = create_app(settings, extensions=())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        yield client


@pytest.mark.parametrize("path", ["/", "/index.html", "/p/sample?node=example"])
async def test_app_shell(web_client: AsyncClient, path: str) -> None:
    response = await web_client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == "<main>Sample app</main>"
    assert_static_headers(response, "no-store")
    head = await web_client.head(path)
    assert head.status_code == 200
    assert head.content == b""
    assert_static_headers(head, "no-store")


async def test_assets(web_client: AsyncClient) -> None:
    path = "/assets/app-aB9c_D7e.js"
    response = await web_client.get(path)
    cache_control = "public, max-age=31536000, immutable"
    assert response.status_code == 200
    assert response.text == "sample();"
    assert_static_headers(response, cache_control)
    cached = await web_client.get(
        path, headers={"If-None-Match": response.headers["etag"]}
    )
    assert cached.status_code == 304
    assert_static_headers(cached, cache_control)
    ordinary = await web_client.get("/assets/ordinary.css")
    assert ordinary.status_code == 200
    assert ordinary.text == "main {}"
    assert_static_headers(ordinary, "no-cache")
    logo = await web_client.get("/assets/logo-original.svg")
    assert logo.status_code == 200
    assert_static_headers(logo, "no-cache")


async def test_build_media_types_are_independent_of_system_mappings(
    web_client: AsyncClient, web_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mimetypes, "guess_type", lambda *args: ("text/plain", None))
    expected_types = {
        "html": "text/html",
        "js": "text/javascript",
        "mjs": "text/javascript",
        "css": "text/css",
        "json": "application/json",
        "svg": "image/svg+xml",
        "png": "image/png",
        "jpg": "image/jpeg",
        "webp": "image/webp",
        "ico": "image/vnd.microsoft.icon",
        "woff2": "font/woff2",
        "map": "application/json",
        "txt": "text/plain",
        "webmanifest": "application/manifest+json",
        "unknown": "application/octet-stream",
    }
    for extension, expected in expected_types.items():
        name = f"sample.{extension}"
        (web_dir / name).write_bytes(b"sample")
        response = await web_client.get(f"/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"].split(";")[0] == expected


async def test_unusable_paths_only_look_up_the_index(
    web_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = WebStaticFiles.lookup_path
    seen = []

    def track_lookup(
        static: WebStaticFiles, path: str
    ) -> tuple[str, os.stat_result | None]:
        seen.append(path)
        return lookup(static, path)

    monkeypatch.setattr(WebStaticFiles, "lookup_path", track_lookup)
    requests = [
        "/a%3Fb",
        "/a%2Ab",
        "/a%22b",
        "/a%3Cb",
        "/a%3Eb",
        "/a%7Cb",
        "/a%01b",
        "/con.txt",
        "/" + "a" * 300,
        "/" + "字" * 100,
        "/a" * 40,
        ("/" + "a" * 100) * 21,
        "/a" * 8000,
    ]
    for path in requests:
        response = await web_client.get(path)
        assert response.status_code == 200
        assert response.text == "<main>Sample app</main>"
        assert_static_headers(response, "no-store")
    assert seen == ["index.html"] * len(requests)

    invalid_asset = await web_client.get("/assets/sample%3F.js")
    assert invalid_asset.status_code == 404
    assert_static_headers(invalid_asset, "no-store")
    assert seen == ["index.html"] * len(requests)


async def test_lookup_os_error_is_treated_as_a_missing_file(
    web_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = StaticFiles.lookup_path

    def fail_lookup(
        static: StaticFiles, path: str
    ) -> tuple[str, os.stat_result | None]:
        if path != "index.html":
            raise OSError("Simulated filesystem lookup error")
        return lookup(static, path)

    monkeypatch.setattr(StaticFiles, "lookup_path", fail_lookup)
    response = await web_client.get("/sample-route")
    assert response.status_code == 200
    assert response.text == "<main>Sample app</main>"
    assert_static_headers(response, "no-store")
    missing = await web_client.get("/assets/sample.js")
    assert missing.status_code == 404
    assert_static_headers(missing, "no-store")


@pytest.mark.parametrize("path", ["/assets", "/assets/", "/assets/old-aB9c_D7e.js"])
async def test_missing_assets_return_json_404(
    web_client: AsyncClient, path: str
) -> None:
    for method in ("GET", "HEAD"):
        response = await web_client.request(method, path)
        assert response.status_code == 404
        assert_static_headers(response, "no-store")
        assert response.headers["content-type"] == "application/json"
        if method == "GET":
            assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "path",
    [
        "/%2e%2e/outside.txt",
        "/assets/%2E%2E/%2e%2e/outside.txt",
        "/assets%5c..%5c..%5coutside.txt",
        "/%00outside.txt",
        "/index.html%3a%3a%24DATA",
    ],
)
async def test_traversal_is_rejected(web_client: AsyncClient, path: str) -> None:
    response = await web_client.get(path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert_static_headers(response, "no-store")


async def test_symlink_cannot_serve_a_file_outside_the_build(
    web_client: AsyncClient, web_dir: Path
) -> None:
    try:
        (web_dir / "link.txt").symlink_to(web_dir.parent / "outside.txt")
    except OSError:
        pytest.skip("Creating symlinks is unavailable")
    response = await web_client.get("/link.txt")
    assert response.text == "<main>Sample app</main>"
    assert_static_headers(response, "no-store")


async def test_api_and_docs_keep_their_routes(web_client: AsyncClient) -> None:
    for method in ("GET", "POST"):
        for path in ("/api", "/api/missing"):
            response = await web_client.request(method, path)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"
    wrong_method = await web_client.post("/api/health")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "method_not_allowed"
    docs = await web_client.get("/docs")
    assert docs.status_code == 200 and "SwaggerUIBundle" in docs.text
    assert "content-security-policy" not in docs.headers
    schema = await web_client.get("/openapi.json")
    assert "/api/meta" in schema.json()["paths"]


@pytest.mark.parametrize("build_directory_exists", [False, True])
async def test_server_starts_without_a_build(
    settings: Settings,
    tmp_path: Path,
    build_directory_exists: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings.web_dir = tmp_path / "unbuilt"
    if build_directory_exists:
        settings.web_dir.mkdir()
        (settings.web_dir / "sample.txt").write_text("unbuilt marker", encoding="utf-8")
    app = create_app(settings, extensions=())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        assert (await client.get("/api/health")).status_code == 200
        response = await client.get("/")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
        assert (await client.get("/sample.txt")).status_code == 404
    assert "INKSTAGE_WEB_DIR has no built web app" in caplog.text
