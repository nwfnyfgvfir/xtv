import base64
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import wave
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright


REPO = Path(__file__).resolve().parents[1]


def wait_for_task(api, job):
    deadline = time.monotonic() + 15
    while job["status"] in {"pending", "running", "cancelling"} and time.monotonic() < deadline:
        time.sleep(0.05)
        job = api.get(f"/api/tasks/{job['job_id']}").raise_for_status().json()
    assert job["status"] == "done" and job["failed"] == 0, job
    return job


def seed_libraries(api, media_root):
    for name, folder, display_name in [
        ("Library A", "local", "SMOKE-001"),
        ("Library B", "strm", "SMOKE-002"),
    ]:
        (media_root / folder / f"{display_name}.strm").write_text(
            "https://example.invalid/video.mp4\n", encoding="utf-8"
        )
        library = api.post("/api/libraries", json={
            "name": name, "path": folder, "type": "strm", "auto_scan_enabled": False,
        }).raise_for_status().json()
        job = api.post(f"/api/libraries/{library['id']}/scan").raise_for_status().json()
        assert wait_for_task(api, job)["created"] == 1


@contextmanager
def run_app(root, password="", *, scan_debounce=15):
    dist = REPO / "frontend" / "dist"
    assert (dist / "index.html").is_file(), "Run npm run build in frontend before these tests"
    shutil.copytree(REPO / "backend" / "app", root / "app", ignore=shutil.ignore_patterns(
        "static", "__pycache__",
    ))
    shutil.copytree(dist, root / "app" / "static")

    media_root = root / "media"
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{root.joinpath('app.db').as_posix()}",
               MEDIA_ROOT=str(media_root), ADMIN_PASSWORD=password, AUTH_REQUIRED="true",
               JWT_SECRET="", METATUBE_BASE_URL="", AUTO_SCRAPE="false", AUTO_TRANSLATE="false",
               SCAN_EVENT_DEBOUNCE_SECONDS=str(scan_debounce))
    log_path = root / "uvicorn.log"
    with log_path.open("w", encoding="utf-8") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "0"],
            cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 20
            base_url = None
            while server.poll() is None and time.monotonic() < deadline:
                output = log_path.read_text(encoding="utf-8")
                match = re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", output)
                if match:
                    base_url = match[1]
                    break
                time.sleep(0.05)
            assert base_url, log_path.read_text(encoding="utf-8")
            with httpx.Client(base_url=base_url, timeout=5, trust_env=False) as api:
                api.get("/api/health/live").raise_for_status()
                if password:
                    login = api.post("/api/auth/login", json={"password": password})
                    api.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["access_token"]
                seed_libraries(api, media_root)
            yield base_url
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    with run_app(tmp_path_factory.mktemp("xtv")) as url:
        yield url


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(executable_path=os.getenv("XTV_TEST_CHROMIUM"))
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    context = browser.new_context()
    yield context.new_page()
    context.close()


def expect_selected_library(page, name, title):
    tabs = page.get_by_role("navigation", name="选择媒体库")
    expect(tabs.get_by_role("button", name=name)).to_have_attribute("aria-pressed", "true")
    expect(page.locator("[data-media-id] h3")).to_have_text(title)


def test_first_open_uses_fresh_library_data(page, app_url):
    page.route("**/api/libraries", lambda route: route.fulfill(status=200, json=[]))
    page.goto(app_url, wait_until="domcontentloaded")
    expect_selected_library(page, "Library A", "SMOKE-001")


def test_switching_libraries_aborts_the_previous_request(page, app_url):
    delayed = []

    def delay_library_a(route):
        params = parse_qs(urlsplit(route.request.url).query)
        if params.get("library_id") == ["1"] and not delayed:
            delayed.append(route)
        else:
            route.continue_()

    page.route("**/api/media/query/**", delay_library_a)
    with page.expect_request("**/api/media/query/**") as first:
        page.goto(app_url, wait_until="domcontentloaded")
    with page.expect_event("requestfailed", lambda request: request.url == first.value.url):
        page.get_by_role("navigation", name="选择媒体库").get_by_role("button", name="Library B").click()
    expect_selected_library(page, "Library B", "SMOKE-002")


def test_switching_filters_aborts_the_previous_request(page, app_url):
    page.goto(app_url, wait_until="domcontentloaded")
    expect_selected_library(page, "Library A", "SMOKE-001")

    def is_unscraped(request):
        url = urlsplit(request.url)
        return url.path.startswith("/api/media/query/") and parse_qs(url.query).get("scraped") == ["false"]

    def delay_unscraped(route):
        if not is_unscraped(route.request):
            route.continue_()

    page.route("**/api/media/query/**", delay_unscraped)
    with page.expect_request(is_unscraped):
        page.get_by_role("button", name="未刮削", exact=True).click()
    with page.expect_event("requestfailed", is_unscraped):
        page.get_by_role("button", name="已收藏", exact=True).click()
    expect(page.get_by_text("这里还没有影片", exact=True)).to_be_visible()
    expect(page.locator("[data-media-id]")).to_have_count(0)


def test_polling_fallback_pauses_and_resumes_with_the_view(page, app_url):
    page.clock.install()
    page.route("**/api/tasks/stream", lambda route: route.fulfill(status=503))
    requests = []

    def track(request):
        path = urlsplit(request.url).path
        if path.startswith("/api/libraries/query/") or path in {
            "/api/media/continue-watching", "/api/media/facets",
        }:
            requests.append(path)

    page.on("request", track)
    page.goto(app_url, wait_until="domcontentloaded")
    expect_selected_library(page, "Library A", "SMOKE-001")
    navigation = page.get_by_role("navigation", name="主导航")
    navigation.get_by_role("link", name="演员").click()
    expect(page).to_have_url(app_url + "/actors")
    expect(page.locator(".library-page")).to_have_count(0)

    requests.clear()
    with page.expect_request("**/api/tasks/stream"):
        page.clock.fast_forward(21_000)
    assert not requests

    with page.expect_response("**/api/media/facets?*"):
        navigation.get_by_role("link", name="媒体库").click()
    expect_selected_library(page, "Library A", "SMOKE-001")
    assert sum(path.startswith("/api/libraries/query/") for path in requests) == 1

    requests.clear()
    with page.expect_response("**/api/media/continue-watching?*"):
        page.clock.fast_forward(21_000)
    assert sum(path.startswith("/api/libraries/query/") for path in requests) == 1
    assert "/api/media/facets" not in requests


def test_library_revision_refreshes_facets_via_sse(page, app_url):
    with page.expect_response("**/api/tasks/stream"):
        page.goto(app_url, wait_until="domcontentloaded")
    expect_selected_library(page, "Library A", "SMOKE-001")
    with httpx.Client(base_url=app_url, trust_env=False, timeout=5) as api:
        media = api.get("/api/media", params={"library_id": 1}).raise_for_status().json()["items"][0]
        api.patch(f"/api/media/{media['id']}", json={"tags": ["new facet"]}).raise_for_status()
    expect(page.get_by_role("combobox", name="按标签筛选")).to_be_visible()


def test_login_returns_to_the_requested_library(page, tmp_path):
    password = secrets.token_urlsafe(24)
    with run_app(tmp_path, password) as url:
        page.goto(url + "/?library=2", wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="登录")).to_be_visible()
        page.get_by_placeholder("管理员密码").fill(password)
        page.get_by_role("button", name="进入").click()
        expect(page).to_have_url(url + "/?library=2")
        expect_selected_library(page, "Library B", "SMOKE-002")
        page.close()


def test_search_aborts_the_previous_query_without_waiting_for_libraries(page, app_url):
    def is_first_query(request):
        url = urlsplit(request.url)
        return url.path.startswith("/api/media/query/") and parse_qs(url.query).get("q") == ["SMOKE-001"]

    def delay_first(route):
        if not is_first_query(route.request):
            route.continue_()

    page.route("**/api/libraries/query/**", lambda route: None)
    page.route("**/api/media/query/**", delay_first)
    with page.expect_request(is_first_query):
        page.goto(app_url + "/search?q=SMOKE-001", wait_until="domcontentloaded")

    entry = page.get_by_placeholder("番号 / 标题 / 文件名")
    entry.fill("SMOKE-002")
    with page.expect_event("requestfailed", is_first_query):
        entry.press("Enter")
    expect(page).to_have_url(app_url + "/search?q=SMOKE-002")
    expect(page.locator("[data-media-id] h3")).to_have_text("SMOKE-002")


def test_empty_scan_keeps_favorites_and_progress_until_confirmed(page, tmp_path):
    with run_app(tmp_path) as url, httpx.Client(base_url=url, trust_env=False, timeout=5) as api:
        media_id = api.get("/api/media", params={"library_id": 1}).raise_for_status().json()["items"][0]["id"]
        api.post(f"/api/media/{media_id}/favorite").raise_for_status()
        progress_url = f"/api/media/{media_id}/progress"
        api.put(progress_url, json={"position_sec": 35, "duration_sec": 120}).raise_for_status()

        folder = tmp_path / "media" / "local"
        holding = tmp_path / "offline-library"
        folder.rename(holding)
        folder.mkdir()
        page.goto(url, wait_until="domcontentloaded")
        expect_selected_library(page, "Library A", "SMOKE-001")
        page.get_by_role("button", name="扫描目录", exact=True).click()
        expect(page.get_by_text("扫描已保留 1 条待清理索引", exact=False)).to_be_visible()
        assert api.get("/api/favorites").raise_for_status().json()["total"] == 1
        assert api.get(progress_url).raise_for_status().json()["position_sec"] == 35

        page.get_by_role("button", name="确认清理索引").click()
        page.get_by_role("button", name="保留索引").click()
        expect(page.get_by_role("button", name="确认清理索引")).to_be_visible()
        expect(page.locator("[data-media-id] h3")).to_have_text("SMOKE-001")

        # A different directory with the same path requires a fresh confirmation.
        folder.rename(tmp_path / "replaced-empty-folder")
        folder.mkdir()
        for expected_removed in (0, 1):
            page.get_by_role("button", name="确认清理索引").click()
            with page.expect_response("**/api/tasks/*/confirm-prune") as response:
                page.get_by_role("button", name="确认清理", exact=True).click()
            assert response.value.ok
            job = wait_for_task(api, response.value.json())
            assert job["removed"] == expected_removed
            assert job["prune_confirmation_count"] == 1 - expected_removed
        expect(page.locator("[data-media-id]")).to_have_count(0)
        assert api.get("/api/favorites").raise_for_status().json()["total"] == 0
        assert api.get(progress_url).status_code == 404
        assert (holding / "SMOKE-001.strm").is_file()
        page.close()


def test_restored_directory_keeps_existing_media_after_rescan(tmp_path):
    with run_app(tmp_path) as url, httpx.Client(base_url=url, trust_env=False, timeout=5) as api:
        def scan():
            return wait_for_task(api, api.post("/api/libraries/1/scan").raise_for_status().json())

        media = api.get("/api/media", params={"library_id": 1}).raise_for_status().json()["items"][0]
        progress_url = f"/api/media/{media['id']}/progress"
        api.post(f"/api/media/{media['id']}/favorite").raise_for_status()
        api.put(progress_url, json={"position_sec": 35, "duration_sec": 120}).raise_for_status()

        folder = tmp_path / "media" / "local"
        holding = tmp_path / "offline-library"
        folder.rename(holding)
        folder.mkdir()
        assert scan()["prune_confirmation_count"] == 1
        folder.rmdir()
        holding.rename(folder)
        extra = folder / "SMOKE-003.strm"
        extra.write_text("https://example.invalid/video.mp4\n", encoding="utf-8")
        assert scan()["created"] == 1
        extra.rename(tmp_path / extra.name)
        assert scan()["removed"] == 1
        assert api.get("/api/favorites").raise_for_status().json()["items"][0]["id"] == media["id"]
        assert api.get(progress_url).raise_for_status().json()["position_sec"] == 35


def test_player_ignores_a_delayed_save_and_resumes_at_the_last_position(page, app_url):
    progress_url = "/api/media/1/progress"
    audio = BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(b"\x80" * (8000 * 120))
    samples = audio.getvalue()

    def serve_audio(route):
        byte_range = re.fullmatch(r"bytes=(\d+)-(\d*)", route.request.headers.get("range", ""))
        headers = {"Accept-Ranges": "bytes"}
        if byte_range:
            start = int(byte_range[1])
            end = min(int(byte_range[2] or len(samples) - 1), len(samples) - 1)
            headers["Content-Range"] = f"bytes {start}-{end}/{len(samples)}"
            route.fulfill(status=206, content_type="audio/wav", headers=headers, body=samples[start:end + 1])
        else:
            route.fulfill(content_type="audio/wav", headers=headers, body=samples)

    page.route("**/sample.wav", serve_audio)
    page.route("**/api/media/1/play", lambda route: route.fulfill(json={"play_url": "/sample.wav", "kind": "direct"}))
    delayed = []

    def saves_at(request, seconds):
        return request.method == "PUT" and request.url.endswith(progress_url) and abs(
            request.post_data_json["position_sec"] - seconds
        ) < 1

    def delay_first(route):
        if saves_at(route.request, 15) and not delayed:
            delayed.append(route)
        else:
            route.continue_()

    page.route("**" + progress_url, delay_first)
    page.goto(app_url + "/media/1", wait_until="domcontentloaded")
    with page.expect_response("**" + progress_url + "/session"):
        page.get_by_role("button", name="立即播放").click()
    video = page.locator("video")

    def pause_at(seconds):
        video.evaluate("""async (video, seconds) => {
            video.muted = true;
            const seek = new Promise(resolve => video.addEventListener('seeked', resolve, { once: true }));
            video.currentTime = seconds;
            const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error('Video did not seek')), 5000));
            await Promise.race([seek.then(() => video.play()), timeout]);
            video.pause();
        }""", seconds)

    with page.expect_request(lambda request: saves_at(request, 15)):
        pause_at(15)
    with page.expect_response(lambda response: saves_at(response.request, 50)) as latest:
        pause_at(50)
    with page.expect_response(lambda response: saves_at(response.request, 15)) as late:
        delayed[0].continue_()
    assert late.value.json()["position_sec"] == latest.value.json()["position_sec"]

    with page.expect_response(lambda response: saves_at(response.request, 10)) as rewound:
        pause_at(10)
    assert rewound.value.json()["position_sec"] == pytest.approx(10, abs=1)

    video.evaluate("video => { video.currentTime = 28 }")
    library_link = page.get_by_role("navigation", name="主导航").get_by_role("link", name="媒体库")
    with page.expect_response(lambda response: saves_at(response.request, 28)):
        library_link.click()
    with httpx.Client(base_url=app_url, trust_env=False, timeout=5) as api:
        assert api.get(progress_url).raise_for_status().json()["position_sec"] == pytest.approx(28, abs=1)
    page.goto(app_url + "/media/1", wait_until="domcontentloaded")
    page.get_by_role("button", name="立即播放").click()
    page.wait_for_function("document.querySelector('video')?.currentTime >= 27", timeout=5000)


def test_completed_or_dismissed_progress_cannot_be_restored_by_old_writes(app_url):
    with httpx.Client(base_url=app_url, trust_env=False, timeout=5) as api:
        path = "/api/media/2/progress"
        session = api.post(path + "/session").raise_for_status().json()

        def save(sequence, position, *, completed=False, session_id=session["session_id"]):
            return api.put(path, json={
                "position_sec": position, "duration_sec": 120, "completed": completed,
                "session_id": session_id, "sequence": sequence,
            }).raise_for_status().json()["position_sec"]

        assert save(1, 45) == 45
        assert save(3, 0, completed=True) == 0
        assert save(2, 80) == 0
        latest = api.post(path + "/session").raise_for_status().json()["session_id"]
        assert save(4, 90) == 0
        assert save(1, 25, session_id=latest) == 25
        api.delete(path).raise_for_status()
        assert save(2, 65, session_id=latest) == 0


def test_sidecar_ownership_applies_to_playback_rename_and_delete(tmp_path):
    with run_app(tmp_path) as url, httpx.Client(base_url=url, trust_env=False, timeout=5) as api:
        folder = tmp_path / "media" / "local"
        for name in ("DEMO.mp4", "DEMO-CD2.mp4", "SOLO.mp4", "TIE.mp4", "TIE.mkv"):
            (folder / name).write_bytes(b"video fixture")
        for name in ("DEMO.srt", "DEMO-CD2.zh.srt", "SOLO.zh.srt", "TIE.srt"):
            (folder / name).write_text("1\n00:00:00,000 --> 00:00:01,000\nSubtitle\n")
        wait_for_task(api, api.post("/api/libraries/1/scan").raise_for_status().json())
        items = api.get("/api/media", params={"library_id": 1}).raise_for_status().json()["items"]
        ids = {item["filename"]: item["id"] for item in items}

        def tracks(name):
            data = api.get(f"/api/media/{ids[name]}/play").raise_for_status().json()
            return [track["filename"] for track in data["subtitles"]]

        assert tracks("DEMO.mp4") == ["DEMO.srt"]
        assert tracks("DEMO-CD2.mp4") == ["DEMO-CD2.zh.srt"]
        wrong_track = api.get(f"/api/stream/{ids['DEMO.mp4']}/subtitle", params={"file": "DEMO-CD2.zh.srt"})
        assert wrong_track.status_code == 400
        assert tracks("TIE.mp4") == tracks("TIE.mkv") == []

        deleted = api.post("/api/media/batch-delete", json={"ids": [ids["DEMO.mp4"], ids["TIE.mp4"]]})
        assert deleted.raise_for_status().json()["deleted"] == [ids["DEMO.mp4"], ids["TIE.mp4"]]
        assert not (folder / "DEMO.srt").exists()
        assert tracks("DEMO-CD2.mp4") == ["DEMO-CD2.zh.srt"]
        assert tracks("TIE.mkv") == ["TIE.srt"]

        rename = f"/api/media/{ids['SOLO.mp4']}/rename"
        collision = folder / "NEW-SOLO.zh.srt"
        collision.write_text("existing subtitle")
        assert api.put(rename, json={"new_filename": "NEW-SOLO"}).status_code == 400
        assert (folder / "SOLO.mp4").is_file()
        assert tracks("SOLO.mp4") == ["SOLO.zh.srt"]
        assert collision.read_text() == "existing subtitle"
        collision.rename(tmp_path / collision.name)
        renamed = api.put(rename, json={"new_filename": "NEW-SOLO"}).raise_for_status().json()
        assert renamed["filename"] == "NEW-SOLO.mp4"
        assert tracks("SOLO.mp4") == ["NEW-SOLO.zh.srt"]
        assert not (folder / "SOLO.zh.srt").exists()


@pytest.mark.parametrize("automatic", [False, True], ids=["manual", "native-move-of-upgraded-record"])
def test_external_rename_keeps_media_identity_and_metadata(tmp_path, automatic):
    with run_app(tmp_path, scan_debounce=0) as url, httpx.Client(base_url=url, trust_env=False, timeout=5) as api:
        source = tmp_path / "media" / "local" / "SMOKE-001.strm"
        before = api.get("/api/media/1").raise_for_status().json()
        api.patch("/api/media/1", json={"title": "Curated title", "tags": ["Curated tag"]}).raise_for_status()
        api.post("/api/media/1/favorite").raise_for_status()
        api.put("/api/media/1/progress", json={"position_sec": 45, "duration_sec": 120}).raise_for_status()
        if automatic:
            # Legacy rows already had size and mtime but no recorded device/inode.
            with sqlite3.connect(tmp_path / "app.db") as db:
                db.execute("UPDATE media_items SET file_identity = NULL WHERE id = 1")
            api.patch("/api/libraries/1", json={"auto_scan_enabled": True}).raise_for_status()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                library = api.get("/api/libraries").raise_for_status().json()[0]
                if library["watch_mode"] == "native":
                    break
                time.sleep(0.05)
            else:
                pytest.fail("Native watch did not start")

        destination = source.with_name("RENAMED-001.strm")
        source.rename(destination)
        if automatic:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                after = api.get("/api/media/1").raise_for_status().json()
                if after["filename"] == destination.name:
                    break
                time.sleep(0.05)
            else:
                pytest.fail("Native move did not update the existing row")
        else:
            job = wait_for_task(api, api.post("/api/libraries/1/scan").raise_for_status().json())
            assert (job["created"], job["removed"]) == (0, 0)
            after = api.get("/api/media/1").raise_for_status().json()

        assert after["id"] == before["id"]
        assert after["filename"] == destination.name
        assert after["title"] == "Curated title" and json.loads(after["tags_json"]) == ["Curated tag"]
        assert after["favorited"]
        assert api.get("/api/media/1/progress").raise_for_status().json()["position_sec"] == 45
        if not automatic:
            # Equal size and timestamps alone must not merge distinct files.
            replacement = destination.with_name("COPIED-001.strm")
            shutil.copy2(destination, replacement)
            destination.rename(tmp_path / destination.name)
            job = wait_for_task(api, api.post("/api/libraries/1/scan").raise_for_status().json())
            assert (job["created"], job["removed"]) == (1, 1)
            copied = api.get("/api/media", params={"library_id": 1}).raise_for_status().json()["items"][0]
            assert copied["id"] != before["id"] and not copied["favorited"]


def test_cover_and_metadata_are_saved_together_on_edit(tmp_path):
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1ioAAAAASUVORK5CYII=")
    with run_app(tmp_path) as url, httpx.Client(base_url=url, trust_env=False, timeout=5) as api:
        before = api.get("/api/media/1").raise_for_status().json()
        api.patch("/api/media/1", json={"title": "New title from another page"}).raise_for_status()

        def upload(expected_title):
            return api.post("/api/media/1/cover", files={"file": ("cover.png", png, "image/png")}, data={
                "metadata": json.dumps({"title": "Title with new cover", "expected": {"title": expected_title}}),
                "expected_cover_version": before["cover_version"],
            })

        assert upload(before["title"]).status_code == 409
        current = api.get("/api/media/1").raise_for_status().json()
        assert not current["cover_url"]
        assert current["title"] == "New title from another page"
        edited = upload(current["title"]).raise_for_status().json()
        assert edited["cover_version"] != before["cover_version"]
        assert edited["cover_url"] and edited["title"] == "Title with new cover"


def test_edits_to_different_fields_are_kept_and_same_field_conflicts(page, app_url):
    route = "/api/media/2"
    with httpx.Client(base_url=app_url, trust_env=False, timeout=5) as api:
        api.patch(route, json={"title": "Original title", "studio": "Original studio"}).raise_for_status()
    other = page.context.new_page()

    def open_edit(tab):
        tab.get_by_role("button", name="编辑信息").click()

    def save(tab):
        with tab.expect_response(lambda res: res.url.endswith(route) and res.request.method == "PATCH") as result:
            tab.get_by_role("button", name="保存修改").click()
        return result.value

    for tab in (page, other):
        tab.goto(app_url + "/media/2", wait_until="domcontentloaded")
        open_edit(tab)

    page.get_by_placeholder("影片显示标题").fill("Edited title")
    other.get_by_placeholder("如 S1 NO.1 STYLE").fill("Edited studio")
    assert save(page).ok
    saved = save(other)
    assert saved.request.post_data_json == {"studio": "Edited studio", "expected": {"studio": "Original studio"}}
    assert (saved.json()["title"], saved.json()["studio"]) == ("Edited title", "Edited studio")

    for tab in (page, other):
        expect(tab.get_by_role("dialog", name="编辑影片信息")).to_be_hidden()
        open_edit(tab)
    page.get_by_placeholder("影片显示标题").fill("First title edit")
    other_title = other.get_by_placeholder("影片显示标题")
    other_title.fill("Second title draft")
    assert save(page).ok
    assert save(other).status == 409
    dialog = other.get_by_role("dialog", name="编辑影片信息")
    expect(dialog.get_by_role("alert")).to_contain_text("标题已在另一处更新")
    expect(other_title).to_have_value("Second title draft")
    other.get_by_role("button", name="用最新信息替换草稿").click()
    expect(other_title).to_have_value("First title edit")


def test_returning_to_favorites_immediately_removes_unfavorited_card(page, app_url):
    path = "/favorites"
    with httpx.Client(base_url=app_url, trust_env=False, timeout=5) as api:
        for media_id in (1, 2):
            api.post(f"/api/media/{media_id}/favorite").raise_for_status()

    page.goto(app_url + path, wait_until="domcontentloaded")
    card = page.locator('[data-media-id="1"]')
    card.locator("a").click()
    with page.expect_response(lambda res: res.url.endswith("/api/media/1/favorite") and res.request.method == "DELETE"):
        page.get_by_role("button", name="已收藏", exact=True).click()
    expect(page.get_by_role("button", name="收藏影片")).to_be_visible()

    delayed = []
    page.route("**/api/favorites?*", lambda route: delayed.append(route))
    with page.expect_request("**/api/favorites?*"):
        page.get_by_role("button", name="返回上一页").click()
    expect(page).to_have_url(app_url + path)
    expect(card).to_have_count(0)
    expect(page.locator('[data-media-id="2"]')).to_be_visible()
    delayed[0].continue_()
