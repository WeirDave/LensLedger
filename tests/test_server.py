from __future__ import annotations

import isolated_data  # noqa: F401
import array
import html
import io
import http.client
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image


class ServerWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.library = self.root / "photos"
        self.library.mkdir()
        self.photo = self.library / "2026-08-09 sample.jpg"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, quality=92)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.data)})
        self.environment.start()

        import library_config
        import photo_search
        from photo_index import scan_library

        self.photo_search = photo_search
        self._patched_state = patch.object(library_config, "library_state_file", return_value=self.data / "library-state.json")
        self._patched_db_root = patch.object(library_config, "library_database_root", return_value=self.data / "Libraries")
        self._patched_state.start()
        self._patched_db_root.start()
        self.database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(self.library, self.database), 0)
        self._patched_backup_root = patch.object(
            photo_search, "metadata_backup_root",
            return_value=self.data / "Metadata Backups",
        )
        self._patched_backup_root.start()
        photo_search.SearchHandler.current_library = (self.library.resolve(), self.database)
        photo_search.SearchHandler.csrf_token = "test-csrf"
        photo_search.SearchHandler.library_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.library_cancel.clear()
        photo_search.SearchHandler.ocr_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.ocr_cancel.clear()
        photo_search.SearchHandler.semantic_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.semantic_cancel.clear()
        photo_search.SearchHandler.semantic_install_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.face_scan_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.face_scan_cancel.clear()
        photo_search.SearchHandler.face_install_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.scan_all_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.scan_all_cancel.clear()
        photo_search.SearchHandler.people_merge_lock = threading.Lock()
        photo_search.SearchHandler.update_job = {"state": "idle", "message": ""}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), photo_search.SearchHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        con = sqlite3.connect(self.database)
        self.asset_id = int(con.execute("SELECT id FROM assets").fetchone()[0])
        con.close()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        import console_log
        console_log.shutdown()
        self._patched_backup_root.stop()
        self._patched_db_root.stop()
        self._patched_state.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def test_photos_without_tags_are_counted_and_listed(self):
        from photo_index import connect, set_source_tags

        page = self.get("/").read().decode("utf-8")
        self.assertIn('href="/?scope=untagged">1 needs tags</a>', page)
        listed = self.json_response(self.get("/api/library/items?scope=untagged"))
        self.assertEqual([item["id"] for item in listed["items"]], [self.asset_id])
        self.assertEqual(self.json_response(self.get("/api/library/items?scope=untagged&q=nomatch"))["items"], [])

        con = connect(self.database)
        set_source_tags(con, self.asset_id, "folder_rule", ["photos"])
        con.commit()
        self.assertIn("1 needs tags", self.get("/").read().decode("utf-8"))

        set_source_tags(con, self.asset_id, "asset_rule", ["beach"])
        con.commit()
        con.close()
        page = self.get("/").read().decode("utf-8")
        self.assertNotIn("needs-tags", page.split("</header>")[0])
        self.assertEqual(self.json_response(self.get("/api/library/items?scope=untagged"))["items"], [])

    def queued_photos(self):
        con = sqlite3.connect(self.database)
        try:
            return [row[0] for row in con.execute("SELECT asset_id FROM tag_write_queue ORDER BY asset_id")]
        finally:
            con.close()

    def get(self, path: str):
        return urllib.request.urlopen(self.base_url + path, timeout=10)

    def post(self, path: str, body: dict, *, csrf: str = "test-csrf"):
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps({**body, "csrf": csrf}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return urllib.request.urlopen(request, timeout=30)

    def json_response(self, response):
        with response:
            return json.loads(response.read())

    def raw_request(self, method: str, path: str, *, headers=None, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            response.read()
            return response
        finally:
            connection.close()

    def test_requests_naming_another_host_are_refused(self):
        port = self.server.server_port
        rebound = {"Host": f"rebound.example:{port}", "Content-Type": "application/json"}
        self.assertEqual(self.raw_request("GET", "/", headers=rebound).status, 403)
        self.assertEqual(self.raw_request("GET", f"/media?id={self.asset_id}", headers=rebound).status, 403)
        body = json.dumps({"csrf": "test-csrf", "path": "../data/outside.jpg"}).encode("utf-8")
        self.assertEqual(self.raw_request("POST", "/api/reveal-path", headers=rebound, body=body).status, 403)
        for host in (f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}", "LOCALHOST"):
            self.assertEqual(self.raw_request("GET", "/", headers={"Host": host}).status, 200, host)

    def raw_json(self, method, path, *, headers=None, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_posts_from_another_site_are_refused_before_the_token_is_read(self):
        port = self.server.server_port
        body = json.dumps({"csrf": "wrong", "path": "../data/outside.jpg"}).encode("utf-8")
        host = f"127.0.0.1:{port}"
        base = {"Host": host, "Content-Type": "application/json"}
        for origin in ("http://evil.example", f"http://evil.example:{port}", "null", f"https://127.0.0.1:{port}",
                       f"http://127.0.0.1:{port + 1}", f"http://localhost:{port}"):
            status, payload = self.raw_json("POST", "/api/reveal-path", headers={**base, "Origin": origin}, body=body)
            self.assertEqual(status, 403, origin)
            self.assertEqual(json.loads(payload)["error"], "request came from another site", origin)
        for site in ("cross-site", "same-site"):
            status, payload = self.raw_json("POST", "/api/reveal-path", headers={**base, "Sec-Fetch-Site": site}, body=body)
            self.assertEqual(json.loads(payload)["error"], "request came from another site", site)
        for extra in ({}, {"Origin": f"http://127.0.0.1:{port}"}, {"Sec-Fetch-Site": "same-origin"}):
            status, payload = self.raw_json("POST", "/api/reveal-path", headers={**base, **extra}, body=body)
            self.assertEqual(json.loads(payload)["error"], "invalid request token", extra)

    def test_refusals_arrive_when_the_body_is_still_on_its_way(self):
        # http.client sends the headers and the body separately. The pause
        # lets the refusal go out in between, as it can on a busy machine.
        class SlowBody(http.client.HTTPConnection):
            def send(self, data):
                if not data.startswith(b"POST "):
                    time.sleep(0.1)
                super().send(data)

        port = self.server.server_port
        host = f"127.0.0.1:{port}"
        small = json.dumps({"csrf": "test-csrf"}).encode("utf-8")
        large = json.dumps({"csrf": "test-csrf", "pad": "x" * 2_000_000}).encode("utf-8")
        cases = (
            ({"Host": f"rebound.example:{port}"}, small, 403),
            ({"Host": host, "Origin": "http://evil.example"}, small, 403),
            ({"Host": host}, large, 400),
        )
        for headers, body, expected in cases:
            connection = SlowBody("127.0.0.1", port, timeout=10)
            try:
                connection.request("POST", "/api/reveal-path", body=body, headers=headers)
                response = connection.getresponse()
                response.read()
                self.assertEqual(response.status, expected, headers)
            finally:
                connection.close()

    def test_a_refusal_does_not_wait_for_a_body_that_never_comes(self):
        headers = {"Host": f"127.0.0.1:{self.server.server_port}", "Origin": "http://evil.example",
                   "Content-Length": "100"}
        with patch.object(self.photo_search, "REFUSED_BODY_SECONDS", 30.0):
            status, payload = self.raw_json("POST", "/api/reveal-path", headers=headers)
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(payload)["error"], "request came from another site")

    def test_same_origin_check_rules(self):
        from photo_search import is_same_origin_request as same
        self.assertTrue(same(None, "127.0.0.1:8765"))
        self.assertTrue(same("http://127.0.0.1:8765", "127.0.0.1:8765"))
        self.assertTrue(same("http://LOCALHOST:8765", "localhost:8765"))
        self.assertTrue(same("http://[::1]:8765", "[::1]:8765"))
        self.assertTrue(same("http://localhost", "localhost"))
        self.assertTrue(same("http://localhost:1", "localhost:1", "none"))
        for origin in ("null", "", "http://evil.example:8765", "http://127.0.0.1:8766", "https://127.0.0.1:8765",
                       "http://127.0.0.1:8765/path", "http://127.0.0.1:8765@evil.example", "file://"):
            self.assertFalse(same(origin, "127.0.0.1:8765"), origin)
        self.assertFalse(same("http://127.0.0.1:8765", "127.0.0.1:8765", "cross-site"))
        self.assertFalse(same(None, "127.0.0.1:8765", "same-site"))

    def test_files_sent_from_disk_carry_security_headers(self):
        port = self.server.server_port
        host = {"Host": f"127.0.0.1:{port}"}
        face = self.raw_request("GET", "/media-face?face_id=999999", headers=host)
        self.assertEqual(face.status, 404)
        for path in (f"/media?id={self.asset_id}", f"/thumb?id={self.asset_id}", f"/thumb?id={self.asset_id}&size=9999"):
            response = self.raw_request("GET", path, headers=host)
            self.assertEqual(response.status, 200, path)
            self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff", path)
            self.assertEqual(response.getheader("X-Frame-Options"), "DENY", path)
            self.assertEqual(response.getheader("Cross-Origin-Resource-Policy"), "same-origin", path)
            self.assertIn("default-src 'none'", response.getheader("Content-Security-Policy") or "", path)
            self.assertIn("sandbox", response.getheader("Content-Security-Policy") or "", path)

    def test_old_people_review_address_forwards_only_the_person(self):
        response = self.raw_request("GET", "/people-review?person=12&next=%0d%0aSet-Cookie:x")
        self.assertEqual(response.status, 301)
        self.assertEqual(response.getheader("Location"), "/people/review?person=12")
        response = self.raw_request("GET", "/people-review?person=abc")
        self.assertEqual(response.getheader("Location"), "/people/review")

    def test_year_picker_lists_years_and_narrows_the_grid(self):
        from photo_index import connect, scan_library

        Image.new("RGB", (32, 24), (140, 80, 24)).save(self.library / "2019-03-01 old.jpg", quality=92)
        scan_library(self.library, self.database)
        con = connect(self.database)
        try:
            con.execute("UPDATE assets SET capture_date='2026-08-09' WHERE id=?", (self.asset_id,))
            con.execute("UPDATE assets SET capture_date='2019-03-01' WHERE filename='2019-03-01 old.jpg'")
            con.commit()
        finally:
            con.close()

        page = self.get("/").read().decode("utf-8")
        self.assertIn('id="yearPicker"', page)
        self.assertLess(page.index('value="2026"'), page.index('value="2019"'), "newest year first")
        self.assertIn(">2019 (1)</option>", page)
        self.assertNotIn('<option value="2019" selected>', page)

        page = self.get("/?from=2019-01-01&to=2019-12-31").read().decode("utf-8")
        self.assertIn('<option value="2019" selected>', page)
        self.assertIn("Year 2019", page)
        self.assertNotIn("From 2019-01-01", page)
        listed = self.json_response(self.get("/api/library/items?from=2019-01-01&to=2019-12-31"))
        self.assertEqual([item["filename"] for item in listed["items"]], ["2019-03-01 old.jpg"])

        page = self.get("/?from=2019-02-01&to=2019-12-31").read().decode("utf-8")
        self.assertNotIn('<option value="2019" selected>', page)
        self.assertIn("From 2019-02-01", page)

    def test_paths_from_requests_must_stay_inside_the_library(self):
        from photo_search import resolve_inside
        self.assertEqual(resolve_inside(self.library, self.photo.name), Path(os.path.realpath(self.photo)))
        for relative in ("../data/outside.jpg", str(self.data / "outside.jpg"), "", "."):
            with self.assertRaises(ValueError, msg=relative):
                resolve_inside(self.library, relative)
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/reveal-path", {"path": "../data/outside.jpg"})

    def test_viewer_map_and_asset_endpoints(self):
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn('aria-label="Search in"', page)
        self.assertIn('href="/map"', page)

        detail = self.json_response(self.get(f"/api/asset?id={self.asset_id}"))
        self.assertEqual(detail["filename"], self.photo.name)
        with self.get(f"/media?id={self.asset_id}") as response:
            self.assertEqual(response.headers.get_content_type(), "image/jpeg")
            self.assertGreater(len(response.read()), 100)
        points = self.json_response(self.get("/api/map/points"))
        self.assertEqual(points["located"], 0)
        with self.get("/map") as response:
            self.assertIn("Photo map", response.read().decode("utf-8"))
        with self.get("/?scope=people") as response:
            people_page = response.read().decode("utf-8")
        self.assertIn("Merge people", people_page)
        self.assertIn("alpha-bar", people_page)
        self.assertIn("/web/js/viewer.js", people_page)
        with self.get("/web/js/viewer.js") as response:
            viewer_script = response.read().decode("utf-8")
        self.assertIn("separate each name with a comma", viewer_script)

    def test_a_map_marker_lists_every_photo_at_its_places(self):
        from photo_index import connect, scan_library

        for index, name in enumerate(("second.jpg", "third.jpg", "elsewhere.jpg", "binned.jpg")):
            Image.new("RGB", (32, 24), (40 * index, 80, 24)).save(self.library / name, quality=92)
        scan_library(self.library, self.database)
        placed = {
            self.photo.name: (10.12341, 20.12341, "2020-01-03", 0),
            "second.jpg": (10.12302, 20.12302, "2020-01-01", 0),
            "third.jpg": (10.12319, 20.12319, None, 0),
            "elsewhere.jpg": (-30.5, 40.5, "2020-01-02", 0),
            "binned.jpg": (10.12311, 20.12311, "2020-01-02", 1),
        }
        con = connect(self.database)
        try:
            for name, values in placed.items():
                con.execute("""UPDATE assets SET gps_latitude=?, gps_longitude=?, capture_date=?, in_review_bin=?
                               WHERE filename=?""", (*values, name))
            con.commit()
        finally:
            con.close()

        places = self.json_response(self.get("/api/map/points"))["clusters"]
        cells = [f"{place['cell_latitude']},{place['cell_longitude']}" for place in places]
        shared = cells[[place["photo_count"] for place in places].index(3)]

        listed = self.json_response(self.get(f"/api/map/photos?spot={shared}"))["photos"]
        self.assertEqual([photo["filename"] for photo in listed], ["second.jpg", self.photo.name, "third.jpg"])
        self.assertEqual((listed[0]["latitude"], listed[0]["media_type"]), (10.12302, "image"))

        both = self.json_response(self.get("/api/map/photos?spot=" + ";".join(cells)))["photos"]
        self.assertEqual([photo["filename"] for photo in both],
                         ["second.jpg", "elsewhere.jpg", self.photo.name, "third.jpg"])

        for query in ("", "spot=10.123", "spot=north,east", "spot=1,2,3", "spot=1,2;", "spot=" + ";".join(["1,2"] * 11)):
            with self.assertRaises(urllib.error.HTTPError, msg=query) as refused:
                self.get(f"/api/map/photos?{query}")
            self.assertEqual(refused.exception.code, 400, query)

        # "View all photos here" lists exactly what the marker's photo window does.
        for spot, expected in ((shared, listed), (";".join(cells), both)):
            items = self.json_response(self.get(f"/api/library/items?spot={spot}&scope=all"))["items"]
            self.assertEqual(sorted(item["filename"] for item in items),
                             sorted(photo["filename"] for photo in expected), spot)

        page = self.get(f"/?spot={shared}&scope=all").read().decode("utf-8")
        self.assertIn("Photos at this place", page)
        self.assertIn(">Place on the map <", page)
        self.assertIn(f'name="spot" value="{shared}"', page)
        self.assertNotIn("elsewhere.jpg", page)

        narrowed = self.json_response(self.get(f"/api/library/items?spot={shared}&scope=all&kind=video"))
        self.assertEqual(narrowed["items"], [])

        self.post("/api/collections/save", {"name": "A place", "query": f"spot={shared}&scope=all"}).close()
        saved = self.json_response(self.get("/api/collections"))["collections"][0]
        self.assertEqual(saved["query"]["spot"], [shared])

    def test_exact_duplicates_scope_lists_each_set_of_copies_together(self):
        from photo_index import scan_library

        (self.library / "Backup").mkdir()
        (self.library / "Backup" / "copy of sample.jpg").write_bytes(self.photo.read_bytes())
        Image.new("RGB", (32, 24), (200, 10, 10)).save(self.library / "unique.jpg", quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)

        listed = self.json_response(self.get("/api/library/items?scope=duplicates"))
        page = self.get("/?scope=duplicates").read().decode("utf-8")

        self.assertEqual([item["filename"] for item in listed["items"]],
                         ["2026-08-09 sample.jpg", "copy of sample.jpg"])
        self.assertEqual([(item["set"], item["set_pos"], item["set_size"]) for item in listed["items"]],
                         [(1, 1, 2), (1, 2, 2)])
        self.assertEqual(listed["total"], 2)
        self.assertIn('<option value="duplicates" selected>Exact duplicates</option>', page)
        self.assertIn("Exact duplicates • 1–2 of 2", page)

    def test_similar_scope_groups_a_resized_copy_and_leaves_exact_copies_to_the_other_view(self):
        import random
        from photo_index import scan_library

        def blocks(seed):
            rng = random.Random(seed)
            image = Image.new("L", (16, 12))
            image.putdata([rng.randrange(256) for _ in range(16 * 12)])
            return image.resize((640, 480), Image.BICUBIC).convert("RGB")

        blocks(5).save(self.library / "view.jpg", quality=92)
        blocks(5).resize((320, 240)).save(self.library / "view-small.jpg", quality=60)
        blocks(6).save(self.library / "other.jpg", quality=92)
        (self.library / "copy of other.jpg").write_bytes((self.library / "other.jpg").read_bytes())
        self.assertEqual(scan_library(self.library, self.database), 0)

        listed = self.json_response(self.get("/api/library/items?scope=similar"))
        page = self.get("/?scope=similar").read().decode("utf-8")

        self.assertEqual([(item["filename"], item["set"], item["set_pos"], item["set_size"]) for item in listed["items"]],
                         [("view.jpg", 1, 1, 2), ("view-small.jpg", 1, 2, 2)])
        self.assertIn('<option value="similar" selected>Similar photos</option>', page)
        self.assertIn("Similar photos • 1–2 of 2", page)

    def add_filter_photos(self):
        from photo_index import scan_library

        Image.new("RGB", (30, 60), (200, 100, 10)).save(self.library / "2026-03-01 tall.jpg", quality=92)
        (self.library / "2026-04-02 clip.mp4").write_bytes(b"\x00" * 64)
        self.assertEqual(scan_library(self.library, self.database), 0)

    def listed(self, query: str):
        return [item["filename"] for item in self.json_response(self.get("/api/library/items?" + query))["items"]]

    def test_filters_combine_and_apply_to_the_photo_list(self):
        self.add_filter_photos()
        self.assertEqual(self.listed("scope=all&shape=portrait"), ["2026-03-01 tall.jpg"])
        self.assertEqual(self.listed("scope=all&kind=video"), ["2026-04-02 clip.mp4"])
        self.assertEqual(self.listed("scope=all&from=2026-03-15"), ["2026-08-09 sample.jpg", "2026-04-02 clip.mp4"])
        self.assertEqual(self.listed("scope=all&from=2026-03-15&kind=image"), ["2026-08-09 sample.jpg"])
        self.assertEqual(self.listed("scope=all&shape=portrait&kind=video"), [])
        self.assertEqual(self.listed("scope=all&to=not-a-date&kind=video"), ["2026-04-02 clip.mp4"],
                         "an invalid date is ignored, not an error")

    def test_a_search_opens_as_a_results_grid_until_a_photo_is_chosen(self):
        self.add_filter_photos()
        grid = self.get("/?scope=all&q=sample").read().decode("utf-8")
        self.assertRegex(grid, r'<body class="results-mode"')
        self.assertIn('id="backToResults"', grid)
        chosen = self.get(f"/?scope=all&q=sample&selected={self.asset_id}").read().decode("utf-8")
        self.assertNotIn("results-mode", chosen.split("<body", 1)[1].split(">", 1)[0],
                         "a link that names a photo opens it in the viewer")
        people = self.get("/?scope=people").read().decode("utf-8")
        self.assertNotIn("results-mode", people.split("<body", 1)[1].split(">", 1)[0])

    def test_the_toolbar_offers_plain_search_scopes_and_special_views(self):
        page = self.get("/?scope=duplicates").read().decode("utf-8")
        for label in ("Everything", "Photo contents", "Folder &amp; event", "Meaning (AI)"):
            self.assertIn(f">{label}</button>", page)
        self.assertIn('<option value="duplicates" selected>Exact duplicates</option>', page)
        self.assertIn('name="scope" id="scopePicker" value="duplicates"', page)
        self.assertNotIn('class="scope-pill active"', page, "a special view leaves every search scope unselected")

    def test_date_and_rating_appear_as_removable_filter_chips(self):
        self.add_filter_photos()
        page = self.get("/?scope=all&date=2026-04-02&rating=3").read().decode("utf-8")
        self.assertIn("On 2026-04-02", page)
        self.assertIn("Rated ★★★+", page)
        self.assertIn("Filters (2)", page)

    def test_the_page_shows_active_filters_as_chips_that_remove_themselves(self):
        self.add_filter_photos()
        page = self.get("/?scope=all&kind=video&folder=Trip&rating=0").read().decode("utf-8")
        self.assertIn('id="moreFilters"', page)
        self.assertIn('id="filterPanel">', page, "the panel starts open when a filter is active")
        self.assertIn('class="filter-chip" href="/?scope=all&amp;folder=Trip&amp;rating=0"', page)
        self.assertIn('class="filter-chip" href="/?scope=all&amp;kind=video&amp;rating=0"', page)
        self.assertIn('id="saveCollection"', page)
        self.assertIn('class="filter-apply">Apply filters</button>', page)
        self.assertIn('href="/?scope=all">Clear filters</a>', page)
        plain = self.get("/").read().decode("utf-8")
        self.assertIn('id="filterPanel" hidden>', plain)
        self.assertIn('class="filter-apply">Apply filters</button>', plain)
        self.assertNotIn(">Clear filters</a>", plain, "nothing to clear when no filter is active")
        self.assertNotIn('class="filter-chips"', plain)

    def test_meaning_search_respects_the_other_filters(self):
        self.add_filter_photos()
        con = sqlite3.connect(self.database)
        ids = {row[0]: int(row[1]) for row in con.execute("SELECT filename, id FROM assets")}
        con.close()
        ranked = [(ids["2026-08-09 sample.jpg"], 0.9), (ids["2026-03-01 tall.jpg"], 0.8)]
        status = {"indexed": 2, "pending": 0, "model": "m", "available": True, "errors": 0}
        with patch.object(self.photo_search, "semantic_search", return_value=ranked), \
             patch.object(self.photo_search, "semantic_status", return_value=status), \
             patch.object(self.photo_search, "semantic_strong", return_value=set(ids.values())):
            everything = self.listed("scope=semantic&q=anything")
            portraits = self.listed("scope=semantic&q=anything&shape=portrait")
            recent = self.json_response(self.get("/api/library/items?scope=semantic&q=anything&from=2026-06-01"))
        self.assertEqual(everything, ["2026-08-09 sample.jpg", "2026-03-01 tall.jpg"])
        self.assertEqual(portraits, ["2026-03-01 tall.jpg"])
        self.assertEqual((recent["total"], [item["filename"] for item in recent["items"]]),
                         (1, ["2026-08-09 sample.jpg"]))

    def test_meaning_search_with_a_person_ranks_by_that_persons_face(self):
        self.add_filter_photos()
        con = sqlite3.connect(self.database)
        ids = {row[0]: int(row[1]) for row in con.execute("SELECT filename, id FROM assets")}
        person = con.execute("INSERT INTO people(name) VALUES ('Sample Person')").lastrowid
        for name in ("2026-08-09 sample.jpg", "2026-03-01 tall.jpg"):
            con.execute("INSERT INTO asset_people(asset_id,person_id,state,source,updated_at) "
                        "VALUES (?,?,'confirmed','manual','2024-01-01')", (ids[name], person))
        con.commit()
        con.close()
        ranked = [(ids["2026-08-09 sample.jpg"], 0.9), (ids["2026-03-01 tall.jpg"], 0.8)]
        status = {"indexed": 2, "pending": 0, "model": "m", "available": True, "errors": 0}
        blended = MagicMock(return_value=[(ids["2026-03-01 tall.jpg"], 1.0), (ids["2026-08-09 sample.jpg"], 0.9)])
        with patch.object(self.photo_search, "semantic_search", return_value=ranked), \
             patch.object(self.photo_search, "semantic_status", return_value=status), \
             patch.object(self.photo_search, "semantic_search_encoder", return_value="encoder"), \
             patch.object(self.photo_search, "semantic_strong", return_value=set(ids.values())), \
             patch.object(self.photo_search, "semantic_blend_person_faces", blended):
            with_person = self.listed(f"scope=semantic&q=beard&people={person}")
            without_person = self.listed("scope=semantic&q=beard")
        self.assertEqual(with_person, ["2026-03-01 tall.jpg", "2026-08-09 sample.jpg"])
        self.assertEqual(without_person, ["2026-08-09 sample.jpg", "2026-03-01 tall.jpg"])
        blended.assert_called_once()
        self.assertEqual(blended.call_args.args[1], "beard")
        self.assertEqual(blended.call_args.args[3], [person])

    def test_meaning_search_lists_strong_matches_until_asked_for_the_rest(self):
        self.add_filter_photos()
        con = sqlite3.connect(self.database)
        ids = {row[0]: int(row[1]) for row in con.execute("SELECT filename, id FROM assets")}
        con.close()
        best, weak = "2026-03-01 tall.jpg", "2026-08-09 sample.jpg"
        ranked = [(ids[weak], 0.9), (ids[best], 0.8)]
        status = {"indexed": 2, "pending": 0, "model": "m", "available": True, "errors": 0}
        with patch.object(self.photo_search, "semantic_search", return_value=ranked), \
             patch.object(self.photo_search, "semantic_status", return_value=status), \
             patch.object(self.photo_search, "semantic_strong", return_value={ids[best]}):
            strong = self.json_response(self.get("/api/library/items?scope=semantic&q=dog"))
            everything = self.json_response(self.get("/api/library/items?scope=semantic&q=dog&rest=1"))
            page = self.get("/?scope=semantic&q=dog").read().decode("utf-8")
        self.assertEqual((strong["total"], [item["filename"] for item in strong["items"]]), (1, [best]))
        self.assertEqual([item["filename"] for item in everything["items"]], [best, weak],
                         "strong matches come first, and nothing is lost")
        self.assertIn("1–1 of 1 strong match", page)
        self.assertIn("&quot;hidden&quot;: 1", page)

        with patch.object(self.photo_search, "semantic_search", return_value=ranked), \
             patch.object(self.photo_search, "semantic_status", return_value=status), \
             patch.object(self.photo_search, "semantic_strong", return_value=set()):
            page = self.get("/?scope=semantic&q=unicorn").read().decode("utf-8")
        self.assertIn("No strong matches for this search", page)
        self.assertIn("&quot;hidden&quot;: 2", page)

    def test_a_search_matching_more_than_thirty_two_thousand_photos_still_works(self):
        con = sqlite3.connect(self.database)
        rows = [(f"bulk/{number}.jpg", f"bulk/{number}.jpg", "bulk", f"{number}.jpg", ".jpg", "image", 1, 1, 1, 1,
                 "2020-01-01", "now") for number in range(33_000)]
        con.executemany(
            """INSERT INTO assets(path, relative_path, folder, filename, extension, media_type, size_bytes, mtime_ns,
                                  metadata_scanned, location_scanned, capture_date, indexed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        con.execute(
            "INSERT INTO search_fts(rowid, asset_id, path, folder, tags, ocr_text, caption) "
            "SELECT id, id, relative_path, folder, 'zebra', '', '' FROM assets WHERE folder='bulk'")
        con.commit()
        con.close()

        for sort in ("newest", "relevance"):
            result = self.json_response(self.get(f"/api/library/items?scope=all&q=zebra&sort={sort}"))
            self.assertEqual(result["total"], 33_000, sort)
            self.assertEqual(len(result["items"]), self.photo_search.PAGE_SIZE, sort)

    def test_collections_are_saved_listed_opened_and_deleted(self):
        saved = self.json_response(self.post("/api/collections/save", {
            "name": "Tall ones", "query": "scope=all&shape=portrait&page=2&selected=5"}))
        self.assertEqual(saved["replaced"], False)
        listed = self.json_response(self.get("/api/collections"))["collections"]
        self.assertEqual([(entry["name"], entry["url"]) for entry in listed],
                         [("Tall ones", "/?scope=all&shape=portrait")])

        page = self.get("/").read().decode("utf-8")
        self.assertIn(">Collections (1)</button>", page)

        removed = self.json_response(self.post("/api/collections/delete", {"id": saved["id"]}))
        self.assertTrue(removed["ok"])
        self.assertEqual(self.json_response(self.get("/api/collections"))["collections"], [])

    def test_saving_an_empty_search_is_refused_with_a_reason(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/collections/save", {"name": "Empty", "query": "page=3"})
        self.assertEqual(caught.exception.code, 400)
        self.assertIn("nothing to save", json.loads(caught.exception.read())["error"])
        caught.exception.close()

    def test_keep_best_honours_the_filters_in_view(self):
        copy, _copy_id = self.make_duplicate_set()
        none_match = self.json_response(self.post("/api/duplicates/keep-best/preview", {"kind": "video"}))
        self.assertEqual(none_match["sets"], 0)
        matching = self.json_response(self.post("/api/duplicates/keep-best/preview", {"kind": "image"}))
        self.assertEqual(matching["sets"], 1)

    def test_keep_best_stays_at_the_map_place_in_view(self):
        self.make_duplicate_set()
        con = sqlite3.connect(self.database)
        con.execute("UPDATE assets SET gps_latitude=10.123, gps_longitude=20.123")
        con.commit()
        con.close()

        elsewhere = self.json_response(self.post("/api/duplicates/keep-best/preview", {"spot": "-30.5,40.5"}))
        self.assertEqual(elsewhere["sets"], 0)
        here = self.json_response(self.post("/api/duplicates/keep-best/preview", {"spot": "10.123,20.123"}))
        self.assertEqual(here["sets"], 1)

    def make_duplicate_set(self):
        from photo_index import scan_library

        copy = self.library / "2026-08-09 sample (copy).jpg"
        copy.write_bytes(self.photo.read_bytes())
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        copy_id = int(con.execute("SELECT id FROM assets WHERE filename=?", (copy.name,)).fetchone()[0])
        con.execute("INSERT INTO asset_ratings(relative_path, rating, updated_at) VALUES (?,5,'now')", (copy.name,))
        con.commit()
        con.close()
        return copy, copy_id

    def test_keep_best_previews_then_keeps_the_original_and_bins_the_copy(self):
        copy, copy_id = self.make_duplicate_set()

        preview = self.json_response(self.post("/api/duplicates/keep-best/preview", {}))
        self.assertEqual((preview["sets"], preview["extras"]), (1, 1))
        self.assertEqual(preview["bytes"], copy.stat().st_size)
        self.assertEqual(preview["examples"][0]["keeper"]["id"], self.asset_id)
        self.assertEqual(preview["move_ids"], [copy_id], "the page grays exactly these")

        done = self.json_response(self.post("/api/duplicates/keep-best", {"token": preview["token"]}))

        self.assertEqual((done["sets"], done["binned"], done["remaining"]), (1, 1, 0))
        self.assertTrue(self.photo.is_file())
        self.assertFalse(copy.exists())
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT in_review_bin FROM assets WHERE id=?", (copy_id,)).fetchone()[0], 1)
        self.assertEqual(con.execute(
            "SELECT rating FROM asset_ratings WHERE relative_path=?", (self.photo.name,)).fetchone()[0], 5,
            "the copy's rating moved onto the photo that was kept")
        con.close()
        self.assertEqual(
            self.json_response(self.post("/api/duplicates/keep-best/preview", {}))["sets"], 0)

        restored = self.json_response(self.post("/api/review-bin/restore-batch", {"review_ids": done["review_ids"]}))
        self.assertEqual(restored["restored"], 1)
        self.assertTrue(copy.is_file())

    def test_keep_best_moves_exactly_the_copies_the_preview_named(self):
        from photo_index import scan_library

        self.make_duplicate_set()
        other = self.library / "other.jpg"
        Image.new("RGB", (32, 24), (200, 10, 10)).save(other, quality=92)
        (self.library / "other (copy).jpg").write_bytes(other.read_bytes())
        self.assertEqual(scan_library(self.library, self.database), 0)

        with patch.object(self.photo_search, "KEEP_BEST_LIMIT", 1):
            preview = self.json_response(self.post("/api/duplicates/keep-best/preview", {}))
            self.assertEqual((preview["sets"], preview["extras"], len(preview["move_ids"])), (2, 2, 1))
            done = self.json_response(self.post("/api/duplicates/keep-best", {"token": preview["token"]}))

        self.assertEqual((done["binned"], done["remaining"]), (1, 1))
        con = sqlite3.connect(self.database)
        binned = [int(row[0]) for row in con.execute("SELECT id FROM assets WHERE in_review_bin=1")]
        con.close()
        self.assertEqual(binned, preview["move_ids"])

    def test_keep_best_refuses_when_the_sets_changed_since_the_preview(self):
        copy, _copy_id = self.make_duplicate_set()
        preview = self.json_response(self.post("/api/duplicates/keep-best/preview", {}))

        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/duplicates/keep-best", {"token": preview["token"] + "x"})
        caught.exception.close()

        self.assertTrue(copy.is_file() and self.photo.is_file(), "nothing is moved on a stale preview")

    def test_keep_best_does_not_touch_photos_that_are_not_duplicates(self):
        preview = self.json_response(self.post("/api/duplicates/keep-best/preview", {}))
        self.assertEqual((preview["sets"], preview["extras"]), (0, 0))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/duplicates/keep-best", {})
        caught.exception.close()
        self.assertTrue(self.photo.is_file())

    def test_each_photo_in_a_duplicate_set_comes_with_its_folder_and_size(self):
        copy, _copy_id = self.make_duplicate_set()

        for scope in ("duplicates", "similar"):
            items = self.json_response(self.get(f"/api/library/items?scope={scope}"))["items"]
            for item in items:
                self.assertIn("folder", item)
                self.assertGreater(item["size_bytes"], 0, scope)
        self.assertTrue(self.json_response(self.get("/api/library/items?scope=duplicates"))["items"])

    def test_the_duplicates_view_offers_to_keep_the_best_copy_of_each_set(self):
        self.make_duplicate_set()
        page = self.get("/?scope=duplicates").read().decode("utf-8")
        self.assertIn('id="keepBest"', page)
        self.assertNotIn('id="keepBest"', self.get("/").read().decode("utf-8"))

    def bin_two_photos(self):
        from photo_index import scan_library

        second = self.library / "second.jpg"
        Image.new("RGB", (32, 24), (200, 10, 10)).save(second, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        ids = [int(row[0]) for row in con.execute("SELECT id FROM assets ORDER BY filename")]
        con.close()
        moved = self.json_response(self.post("/api/review-bin/batch", {"ids": ids}))
        self.assertEqual(moved["moved"], 2)
        self.assertFalse(self.photo.exists() or second.exists())
        return second, moved["review_ids"]

    def test_a_bulk_trash_can_be_undone_in_one_step(self):
        second, review_ids = self.bin_two_photos()

        undone = self.json_response(self.post("/api/review-bin/restore-batch", {"review_ids": review_ids}))

        self.assertEqual((undone["ok"], undone["restored"], undone["failed"]), (True, 2, []))
        self.assertTrue(self.photo.is_file() and second.is_file())
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=1").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM review_bin WHERE restored_at IS NULL").fetchone()[0], 0)
        con.close()

    def test_a_restored_photo_can_be_trashed_and_restored_again(self):
        names = []
        for _round in range(3):
            moved = self.json_response(self.post("/api/review-bin", {"id": self.asset_id}))
            con = sqlite3.connect(self.database)
            names.append(con.execute(
                "SELECT review_path FROM review_bin WHERE id=?", (moved["review_id"],)).fetchone()[0])
            con.close()
            self.assertFalse(self.photo.exists())
            self.assertTrue(Path(names[-1]).is_file())

            self.json_response(self.post("/api/review-bin/restore", {"review_id": moved["review_id"]}))
            self.assertTrue(self.photo.is_file())

        self.assertEqual(len(set(names)), 3, "each trip keeps its own recorded name")

    def test_a_bulk_trash_after_an_undo_moves_every_photo(self):
        second, review_ids = self.bin_two_photos()
        self.json_response(self.post("/api/review-bin/restore-batch", {"review_ids": review_ids}))
        con = sqlite3.connect(self.database)
        ids = [int(row[0]) for row in con.execute("SELECT id FROM assets ORDER BY filename")]
        con.close()

        moved = self.json_response(self.post("/api/review-bin/batch", {"ids": ids}))

        self.assertEqual(moved["moved"], 2)
        self.assertFalse(self.photo.exists() or second.exists())

    def test_a_bulk_trash_that_fails_part_way_leaves_every_photo_where_it_was(self):
        from photo_index import scan_library

        second = self.library / "second.jpg"
        Image.new("RGB", (32, 24), (200, 10, 10)).save(second, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        ids = [int(row[0]) for row in con.execute("SELECT id FROM assets ORDER BY filename")]
        con.close()

        # The same photo twice makes the batch fail after the first moves.
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/review-bin/batch", {"ids": [ids[0], ids[1], ids[1]]})
        caught.exception.close()

        self.assertTrue(self.photo.is_file() and second.is_file(), "both photos must be back in the library")
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=1").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM review_bin").fetchone()[0], 0)
        stored = {row[0] for row in con.execute("SELECT path FROM assets")}
        con.close()
        self.assertEqual(stored, {str(self.photo.resolve()), str(second.resolve())})
        bin_files = [path for path in self.photo_search.review_bin_root().rglob("*") if path.is_file()]
        self.assertEqual(bin_files, [], "nothing may be left stranded in the Review Bin")

    def test_one_photo_that_cannot_be_put_back_does_not_strand_the_others(self):
        second, review_ids = self.bin_two_photos()
        Image.new("RGB", (8, 8)).save(second)  # something now sits where it was

        undone = self.json_response(self.post("/api/review-bin/restore-batch", {"review_ids": review_ids}))

        self.assertEqual((undone["ok"], undone["restored"]), (False, 1))
        self.assertEqual([item["path"] for item in undone["failed"]], ["second.jpg"])
        self.assertTrue(self.photo.is_file())
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=1").fetchone()[0], 1)
        con.close()

    def point_a_bin_entry_outside_the_bin(self):
        """Make the second binned photo's recorded file a bystander elsewhere,
        as a database imported from somewhere else could."""
        second, review_ids = self.bin_two_photos()
        bystander = self.root / "bystander.txt"
        bystander.write_text("not a photo in the bin")
        con = sqlite3.connect(self.database)
        con.execute("UPDATE review_bin SET review_path=? WHERE id=?", (str(bystander), review_ids[1]))
        con.commit()
        con.close()
        return bystander, review_ids

    def test_emptying_the_bin_never_deletes_a_file_outside_it(self):
        bystander, review_ids = self.point_a_bin_entry_outside_the_bin()

        emptied = self.json_response(self.post("/api/review-bin/empty", {}))

        self.assertEqual((emptied["ok"], emptied["deleted"], emptied["refused"]), (False, 1, 1))
        self.assertTrue(bystander.is_file())
        con = sqlite3.connect(self.database)
        self.assertEqual([row[0] for row in con.execute("SELECT id FROM review_bin")], [review_ids[1]])
        con.close()

    def test_deleting_one_entry_never_deletes_a_file_outside_the_bin(self):
        bystander, review_ids = self.point_a_bin_entry_outside_the_bin()

        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/review-bin/delete", {"review_id": review_ids[1]})
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()

        self.assertTrue(bystander.is_file())

    def test_restoring_never_moves_a_file_from_outside_the_bin_into_the_library(self):
        bystander, review_ids = self.point_a_bin_entry_outside_the_bin()

        undone = self.json_response(self.post("/api/review-bin/restore-batch", {"review_ids": review_ids}))

        self.assertEqual((undone["ok"], undone["restored"]), (False, 1))
        self.assertEqual([item["review_id"] for item in undone["failed"]], [review_ids[1]])
        self.assertTrue(bystander.is_file())
        self.assertFalse((self.library / "second.jpg").exists())

    def add_large_photo(self, name: str = "large.jpg", size=(1200, 800), colour=(10, 120, 60)) -> int:
        from photo_index import scan_library

        big = self.library / name
        Image.new("RGB", size, colour).save(big, quality=90)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        try:
            return int(con.execute("SELECT id FROM assets WHERE filename=?", (name,)).fetchone()[0])
        finally:
            con.close()

    def test_thumbnails_are_small_and_made_once(self):
        asset_id = self.add_large_photo()
        original_size = (self.library / "large.jpg").stat().st_size

        first = self.get(f"/thumb?id={asset_id}&size=160")
        data = first.read()
        self.assertEqual(first.getheader("Content-Type"), "image/jpeg")
        self.assertEqual(first.getheader("X-Content-Type-Options"), "nosniff")
        with Image.open(io.BytesIO(data)) as thumbnail:
            self.assertEqual(thumbnail.size, (160, 107))
        self.assertLess(len(data), original_size)
        stored = [path for path in (self.data / "Thumbnails").rglob("*.jpg")]
        self.assertEqual(len(stored), 1)

        with patch.object(self.photo_search, "render_thumbnail", side_effect=AssertionError("made again")):
            self.assertEqual(self.get(f"/thumb?id={asset_id}&size=160").read(), data)

    def test_a_requested_size_uses_the_next_stored_size_up(self):
        asset_id = self.add_large_photo()
        for requested, width in ((1, 160), (161, 320), (500, 640), (None, 320)):
            query = f"&size={requested}" if requested else ""
            with Image.open(io.BytesIO(self.get(f"/thumb?id={asset_id}{query}").read())) as thumbnail:
                self.assertEqual(thumbnail.width, width, requested)

    def test_a_larger_request_or_a_photo_that_cannot_be_shrunk_gets_the_original(self):
        asset_id = self.add_large_photo()
        original = (self.library / "large.jpg").read_bytes()
        self.assertEqual(self.get(f"/thumb?id={asset_id}&size=2000").read(), original)

        with patch.object(self.photo_search, "render_thumbnail", side_effect=OSError("cannot decode")):
            self.assertEqual(self.get(f"/thumb?id={asset_id}&size=160").read(), original)

    def add_video(self, name: str = "clip.mp4") -> int:
        from photo_index import scan_library

        (self.library / name).write_bytes(b"not a real movie")
        scan_library(self.library, self.database)
        con = sqlite3.connect(self.database)
        try:
            return int(con.execute("SELECT id FROM assets WHERE filename=?", (name,)).fetchone()[0])
        finally:
            con.close()

    def test_a_video_thumbnail_is_a_small_picture_made_once(self):
        asset_id = self.add_video()
        frame = Image.new("RGB", (1280, 720), (200, 30, 30))

        with patch.object(self.photo_search, "video_frame", return_value=frame):
            first = self.get(f"/thumb?id={asset_id}&size=160")
            data = first.read()
        self.assertEqual(first.getheader("Content-Type"), "image/jpeg")
        with Image.open(io.BytesIO(data)) as thumbnail:
            self.assertEqual(thumbnail.size, (160, 90))
        with patch.object(self.photo_search, "video_frame", side_effect=AssertionError("made again")):
            self.assertEqual(self.get(f"/thumb?id={asset_id}&size=160").read(), data)

    def test_a_video_with_no_readable_frame_has_no_thumbnail(self):
        asset_id = self.add_video()

        with patch.object(self.photo_search, "video_frame", return_value=None):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.get(f"/thumb?id={asset_id}&size=160")
        self.assertEqual(caught.exception.code, 404)
        caught.exception.close()

    def test_a_real_video_file_yields_a_frame(self):
        try:
            import cv2
            import numpy
        except ImportError:
            self.skipTest("OpenCV is not installed")
        from video_frames import video_frame

        path = self.library / "real.mp4"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
        for index in range(30):
            picture = numpy.zeros((240, 320, 3), numpy.uint8)
            picture[:, :, 2] = 200
            picture[:, :, 1] = index * 4
            writer.write(picture)
        writer.release()
        if not path.is_file() or path.stat().st_size == 0:
            self.skipTest("This OpenCV build cannot write MP4")

        frame = video_frame(path, 160)

        self.assertIsNotNone(frame)
        red, _green, blue = frame.getpixel((frame.width // 2, frame.height // 2))
        self.assertGreater(red, 150)
        self.assertLess(blue, 80)

    def test_an_edited_photo_gets_a_new_thumbnail(self):
        asset_id = self.add_large_photo()
        first = self.get(f"/thumb?id={asset_id}&size=160").read()
        Image.new("RGB", (1200, 800), (200, 30, 30)).save(self.library / "large.jpg", quality=90)

        second = self.get(f"/thumb?id={asset_id}&size=160").read()

        self.assertNotEqual(first, second)
        self.assertEqual(len(list((self.data / "Thumbnails").rglob("*.jpg"))), 2)

    def test_thumbnails_refuse_what_media_refuses(self):
        for path in ("/thumb?id=99999", "/thumb?id=abc"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.get(path)
            self.assertIn(caught.exception.code, (400, 404))
            caught.exception.close()
        port = self.server.server_port
        rebound = {"Host": f"rebound.example:{port}"}
        self.assertEqual(self.raw_request("GET", f"/thumb?id={self.asset_id}", headers=rebound).status, 403)
        con = sqlite3.connect(self.database)
        con.execute("UPDATE assets SET path=? WHERE id=?", (str(self.root / "outside.jpg"), self.asset_id))
        con.commit()
        con.close()
        Image.new("RGB", (8, 8)).save(self.root / "outside.jpg")
        self.assertEqual(self.raw_request("GET", f"/thumb?id={self.asset_id}").status, 403)

    def test_the_thumbnail_folder_is_trimmed_oldest_first(self):
        root = self.data / "Thumbnails" / "320" / "ab"
        root.mkdir(parents=True)
        for index in range(10):
            path = root / f"{index}.jpg"
            path.write_bytes(b"x" * 1000)
            os.utime(path, (1_000_000 + index, 1_000_000 + index))

        removed = self.photo_search.prune_thumbnail_cache(limit=5000)

        self.assertEqual(removed, 6)
        self.assertEqual(sorted(path.name for path in root.glob("*.jpg")), ["6.jpg", "7.jpg", "8.jpg", "9.jpg"])
        self.assertEqual(self.photo_search.prune_thumbnail_cache(limit=5000), 0)

    def test_people_cards_and_the_filmstrip_ask_for_thumbnails_not_originals(self):
        from pathlib import Path as _Path

        scripts = _Path(self.photo_search.__file__).resolve().parent.parent / "web" / "js"
        viewer = (scripts / "viewer.js").read_text(encoding="utf-8")
        self.assertIn("img.src='/thumb?id='+item.id;b.append(img)", viewer)
        self.assertIn("img.src='/thumb?id='+item.id;img.onerror=", viewer)
        self.assertIn("picture.src='/thumb?id='+Number(person.representative_id)", viewer)
        self.assertIn("/thumb?id=", (scripts / "group-manager.js").read_text(encoding="utf-8"))

    def export_zip(self, database: Path, extra: dict[str, bytes]) -> Path:
        import zipfile

        archive = self.root / "export.zip"
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("manifest.json", json.dumps({
                "library_root": str(self.library), "schema_version": 1, "photo_count": 1,
            }))
            package.write(database, "database.sqlite3")
            for name, data in extra.items():
                package.writestr(name, data)
        return archive

    def import_from(self, archive: Path):
        with patch.object(self.photo_search, "choose_file", return_value=str(archive)):
            return self.post("/api/settings/import", {})

    def test_importing_skips_pickle_files_and_keeps_other_face_data(self):
        archive = self.export_zip(self.database, {
            "FaceData/named_refs.pkl": b"not trusted", "FaceData/notes/readme.txt": b"kept",
        })

        result = self.json_response(self.import_from(archive))

        self.assertTrue(result["ok"])
        self.assertIn("1 pickle file were not imported", result["message"])
        face_data = self.data / "Face Data"
        self.assertFalse((face_data / "named_refs.pkl").exists())
        self.assertEqual((face_data / "notes" / "readme.txt").read_bytes(), b"kept")

    def test_importing_refuses_a_database_that_is_not_a_catalog(self):
        for label, content in (("damaged", b"this is not a database" * 200), ("other", None)):
            with self.subTest(label):
                broken = self.root / f"{label}.sqlite3"
                if content is None:
                    other = sqlite3.connect(broken)
                    other.execute("CREATE TABLE unrelated(x)")
                    other.commit()
                    other.close()
                else:
                    broken.write_bytes(content)
                before = self.database.read_bytes()

                with self.assertRaises(urllib.error.HTTPError) as caught:
                    self.import_from(self.export_zip(broken, {}))
                self.assertEqual(caught.exception.code, 400)
                caught.exception.close()

                self.assertEqual(self.database.read_bytes(), before, "the catalog must be left as it was")

    def test_custom_date_picker_renders_hidden_field_and_trigger_label(self):
        # The toolbar's date filter used to be a native <input type="date">,
        # which renders a different picker UI per browser. It's now a hand
        # -built dropdown; the hidden field it drives must still carry the
        # real ?date= value so form submission and changeDay() keep working.
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn('id="dateTrigger"', page)
        self.assertIn(">Any date<", page)
        self.assertIn('type="hidden" name="date" id="datePicker" value=""', page)
        self.assertNotIn('type="date"', page)

        with self.get("/?date=2019-03-15") as response:
            dated_page = response.read().decode("utf-8")
        self.assertIn('id="datePicker" value="2019-03-15"', dated_page)
        self.assertIn(">2019-03-15<", dated_page)

        with self.get("/web/js/viewer.js") as response:
            script = response.read().decode("utf-8")
        self.assertIn("function openCalendar", script)
        self.assertIn("function chooseDate", script)

    def test_person_picker_replaces_native_autofill_prone_inputs_everywhere(self):
        # A plain <input list=datalist> with autocomplete="off" still let
        # Firefox's own address-autofill pop suggestions over the field --
        # autocomplete="off" is largely ignored by Firefox's Form Autofill.
        # Every person-name field is now a <button> (never an autofill
        # target) that opens a custom dropdown built from person-picker.js.
        with self.get("/") as response:
            viewer_page = response.read().decode("utf-8")
        self.assertIn('id="personPickerContainer"', viewer_page)
        self.assertIn("js/person-picker.js", viewer_page)
        self.assertIn("css/person-picker.css", viewer_page)
        self.assertNotIn('id="newPerson"', viewer_page)
        self.assertNotIn('id="addPerson"', viewer_page)
        self.assertNotIn('id="peopleOptions"', viewer_page)

        # The side panel explains itself in plain lines, not behind "i" buttons,
        # and each kind of tag is added in its own section.
        sidebar = viewer_page[viewer_page.index('id="sidebar"'):viewer_page.index('class="publish-bar"')]
        self.assertNotIn("info-button", sidebar)
        self.assertNotIn("help-popover", sidebar)
        self.assertGreaterEqual(sidebar.count('class="section-hint"'), 6)
        self.assertNotIn('id="tagScope"', sidebar)
        self.assertIn('id="newTag"', sidebar)
        self.assertLess(sidebar.index('id="contextTags"'), sidebar.index('id="newFolderTag"'))
        with self.get("/people") as response:
            faces_page = response.read().decode("utf-8")
        self.assertIn("js/person-picker.js", faces_page)
        self.assertIn("css/person-picker.css", faces_page)
        self.assertNotIn('id="peopleOptions"', faces_page)
        self.assertNotIn('<input list="peopleOptions"', faces_page)

        with self.get("/people/review") as response:
            people_review_page = response.read().decode("utf-8")
        self.assertIn("js/person-picker.js", people_review_page)
        self.assertIn("css/person-picker.css", people_review_page)
        self.assertNotIn('id="peopleOptions"', people_review_page)

        with self.get("/web/js/person-picker.js") as response:
            script = response.read().decode("utf-8")
        self.assertIn("function createPersonPicker", script)
        self.assertIn("+ New person", script)

    def test_onboarding_page_shown_for_true_first_run(self):
        from photo_index import connect

        empty_database = self.root / "empty.sqlite3"
        connect(empty_database).close()
        self.photo_search.SearchHandler.current_library = (self.library.resolve(), empty_database)
        state_path = self.data / "library-state.json"
        if state_path.is_file():
            state_path.unlink()
        try:
            with self.get("/") as response:
                page = response.read().decode("utf-8")
        finally:
            self.photo_search.SearchHandler.current_library = (self.library.resolve(), self.database)
        self.assertIn("Let’s find your photo library", page)
        self.assertIn(".LensLedger", page)
        self.assertIn("startOcr", page)

    def test_reconnection_page_shown_when_library_known_but_database_empty(self):
        from library_config import save_library_state
        from photo_index import connect

        save_library_state(self.library.resolve())
        empty_database = self.root / "empty.sqlite3"
        connect(empty_database).close()
        self.photo_search.SearchHandler.current_library = (self.library.resolve(), empty_database)
        try:
            with self.get("/") as response:
                page = response.read().decode("utf-8")
        finally:
            self.photo_search.SearchHandler.current_library = (self.library.resolve(), self.database)
        self.assertIn("Welcome back", page)
        self.assertIn("Your library couldn", page)
        self.assertIn("reconnect.js", page)

    def test_update_status_runs_in_background_and_reports_current_release(self):
        release = {
            "version": self.photo_search.APP_VERSION,
            "tag": "v" + self.photo_search.APP_VERSION,
            "name": "Current release",
            "page_url": "https://example.test/release",
            "asset_api_url": "https://example.test/asset",
            "asset_name": "LensLedger-current.zip",
            "asset_size": 10,
            "digest": "sha256:" + "0" * 64,
        }
        with patch.object(
            self.photo_search, "check_for_update",
            return_value={"current_version": self.photo_search.APP_VERSION, "available": False, "release": release},
        ):
            for _ in range(100):
                status = self.json_response(self.get("/api/update/status"))
                if status["state"] != "checking":
                    break
                time.sleep(0.01)
        self.assertEqual(status["state"], "current")
        self.assertFalse(status["available"])
        self.assertIn("managed_install_root", status)

    def test_install_update_is_refused_for_an_unmanaged_non_git_copy(self):
        """An extracted download with no .git still has nothing it can do."""
        with patch.object(self.photo_search, "is_git_install", return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/update/install", {})
        self.assertEqual(rejected.exception.code, 400)
        body = json.loads(rejected.exception.read().decode("utf-8"))
        self.assertIn("not a managed installation", body["error"])
        rejected.exception.close()

    def test_install_update_uses_git_for_a_source_checkout(self):
        """A source checkout used to be a dead end. It now fetches and checks
        out the newest release tag instead of telling the user to run git."""
        result = {"ok": True, "mode": "git", "previous_version": "0.9.0",
                  "new_version": "0.9.1", "target": "v0.9.1", "changed": True}
        with patch.object(self.photo_search, "is_git_install", return_value=True),              patch.object(self.photo_search, "git_available", return_value=True),              patch.object(self.photo_search, "git_update", return_value=result),              patch.object(self.photo_search.SearchHandler, "_spawn_updater_helper",
                          lambda self, extra_args: None),              patch.object(self.photo_search.SearchHandler, "_schedule_shutdown",
                          lambda self: None):
            body = self.json_response(self.post("/api/update/install", {}))
        self.assertEqual(body["state"], "restarting")
        self.assertEqual(body["new_version"], "0.9.1")

    def test_install_update_reports_already_current_without_restarting(self):
        result = {"ok": True, "mode": "git", "previous_version": "0.9.1",
                  "new_version": "0.9.1", "target": "v0.9.1", "changed": False}
        spawned = []
        with patch.object(self.photo_search, "is_git_install", return_value=True),              patch.object(self.photo_search, "git_available", return_value=True),              patch.object(self.photo_search, "git_update", return_value=result),              patch.object(self.photo_search.SearchHandler, "_spawn_updater_helper",
                          lambda self, extra_args: spawned.append(extra_args)):
            body = self.json_response(self.post("/api/update/install", {}))
        self.assertEqual(body["state"], "current")
        self.assertEqual(spawned, [], "nothing to install means nothing to restart")

    def test_install_update_surfaces_a_git_refusal_to_the_user(self):
        """A dirty or in-progress checkout must fail loudly, not silently reset."""
        with patch.object(self.photo_search, "is_git_install", return_value=True),              patch.object(self.photo_search, "git_available", return_value=True),              patch.object(self.photo_search, "git_update",
                          side_effect=self.photo_search.UpdateError(
                              "This checkout has local work")):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/update/install", {})
        self.assertEqual(rejected.exception.code, 400)
        body = json.loads(rejected.exception.read().decode("utf-8"))
        self.assertIn("local work", body["error"])
        rejected.exception.close()

    def test_install_update_requires_git_to_be_installed(self):
        with patch.object(self.photo_search, "is_git_install", return_value=True),              patch.object(self.photo_search, "git_available", return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/update/install", {})
        self.assertEqual(rejected.exception.code, 400)
        body = json.loads(rejected.exception.read().decode("utf-8"))
        self.assertIn("git is not installed", body["error"].lower())
        rejected.exception.close()

    def test_update_status_carries_the_changelog_for_an_available_update(self):
        release = {
            "version": "99.0.0", "tag": "v99.0.0", "name": "Synthetic release",
            "page_url": "https://example.test/release", "asset_api_url": "https://example.test/asset",
            "asset_name": "LensLedger-v99.0.0.zip", "asset_size": 10, "digest": "sha256:" + "0" * 64,
        }
        changelog = {
            "releases": [{"version": "99.0.0", "title": "", "notes": "- A synthetic change.", "url": ""}],
            "truncated": False,
        }
        with patch.object(
            self.photo_search, "check_for_update",
            return_value={"current_version": self.photo_search.APP_VERSION, "available": True,
                          "release": release, "changelog": changelog},
        ):
            for _ in range(100):
                status = self.json_response(self.get("/api/update/status"))
                if status["state"] != "checking":
                    break
                time.sleep(0.01)
        self.assertEqual(status["state"], "available")
        self.assertEqual(status["changelog"], changelog)

    def test_the_shared_changelog_script_and_stylesheet_are_served_to_the_page(self):
        with self.get("/?scope=people") as response:
            page = response.read().decode("utf-8")
        # The script copies its own ?v= onto the stylesheet link it adds, so a
        # changed stylesheet is not served stale from the immutable asset cache.
        self.assertIn(f"/web/js/release-changelog.js?v={self.photo_search.APP_VERSION}", page)
        self.assertLess(page.index("release-changelog.js"), page.index("/web/js/viewer.js"))
        with self.get("/web/js/release-changelog.js") as response:
            self.assertEqual(response.headers.get_content_type(), "text/javascript")
            self.assertIn("window.ReleaseChangelog", response.read().decode("utf-8"))
        # The script loads its stylesheet from the folder it was served from.
        with self.get("/web/js/release-changelog.css") as response:
            self.assertEqual(response.headers.get_content_type(), "text/css")
            self.assertIn(".rc-box", response.read().decode("utf-8"))

    def test_update_status_reports_restart_ready_when_running_process_is_stale(self):
        # The test suite itself runs from this repo's real checkout, so
        # `on_disk_version` always reflects the real product.py. Patching only
        # APP_VERSION (the value baked into this running process) simulates
        # `git pull` having moved the on-disk code past what's loaded in memory.
        release = {
            "version": "0.0.0-test-stale", "tag": "v0.0.0-test-stale", "name": "Stale",
            "page_url": "https://example.test/release", "asset_api_url": "https://example.test/asset",
            "asset_name": "LensLedger-stale.zip", "asset_size": 10, "digest": "sha256:" + "0" * 64,
        }
        with patch.object(
            self.photo_search, "check_for_update",
            return_value={"current_version": "0.0.0-test-stale", "available": False, "release": release},
        ), patch.object(self.photo_search, "APP_VERSION", "0.0.0-test-stale"):
            status = self.json_response(self.get("/api/update/status"))
        self.assertTrue(status["is_source_checkout"])
        self.assertEqual(status["current_version"], "0.0.0-test-stale")
        self.assertIsNotNone(status["on_disk_version"])
        self.assertNotEqual(status["on_disk_version"], "0.0.0-test-stale")
        self.assertTrue(status["restart_ready"])

    def test_restart_source_marks_state_restarting_without_actually_spawning_a_process(self):
        with patch.object(self.photo_search.SearchHandler, "_spawn_updater_helper", lambda self, extra_args: None), \
             patch.object(self.photo_search.SearchHandler, "_schedule_shutdown", lambda self: None):
            result = self.json_response(self.post("/api/update/restart-source", {}))
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "restarting")
        self.assertEqual(self.photo_search.SearchHandler.update_job["state"], "restarting")

    def test_menu_restart_server_relaunches_this_copy_in_place(self):
        spawned = []
        handler = self.photo_search.SearchHandler
        with patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: spawned.append(extra_args)), \
             patch.object(handler, "_schedule_shutdown", lambda self: None), \
             patch.object(self.photo_search, "is_git_install", return_value=False):
            result = self.json_response(self.post("/api/restart", {}))
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "restarting")
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][0], "restart-source")
        self.assertIn("--old-window-pid", spawned[0])

    def test_restart_leaves_the_relaunch_to_the_launcher_window_when_it_supports_that(self):
        marker = self.root / "restart.pending"
        spawned = []
        handler = self.photo_search.SearchHandler
        with patch.dict(os.environ, {"LENSLEDGER_RESTART_MARKER": str(marker)}), \
             patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: spawned.append(extra_args)), \
             patch.object(handler, "_schedule_shutdown", lambda self: spawned.append("shutdown")), \
             patch.object(self.photo_search, "is_git_install", return_value=False):
            result = self.json_response(self.post("/api/restart", {}))
        self.assertEqual(result["state"], "restarting")
        self.assertEqual(spawned, ["shutdown"], "no helper window may be opened; the launcher relaunches in place")
        self.assertFalse(marker.exists())

    def test_managed_update_holds_the_launcher_until_the_install_finishes(self):
        marker = self.root / "restart.pending"
        spawned = []
        handler = self.photo_search.SearchHandler
        with patch.dict(os.environ, {"LENSLEDGER_RESTART_MARKER": str(marker)}), \
             patch.object(handler, "update_job", {"state": "available", "release": {"version": "9.9.9"}}), \
             patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: spawned.append(extra_args)), \
             patch.object(handler, "_schedule_shutdown", lambda self: None), \
             patch.object(self.photo_search, "is_git_install", return_value=False), \
             patch.object(self.photo_search, "is_managed_install", return_value=True):
            result = self.json_response(self.post("/api/update/install", {}))
        self.assertEqual(result["state"], "restarting")
        self.assertTrue(marker.is_file(), "the launcher waits while this file exists")
        args = spawned[0]
        self.assertEqual(args[0], "install-latest")
        self.assertIn("--no-launch", args)
        self.assertEqual(args[args.index("--restart-marker") + 1], str(marker))

    def test_managed_update_that_cannot_start_its_helper_releases_the_launcher(self):
        marker = self.root / "restart.pending"
        handler = self.photo_search.SearchHandler

        def broken_helper(self, extra_args):
            raise OSError("cannot start helper")

        with patch.dict(os.environ, {"LENSLEDGER_RESTART_MARKER": str(marker)}), \
             patch.object(handler, "update_job", {"state": "available", "release": {"version": "9.9.9"}}), \
             patch.object(handler, "_spawn_updater_helper", broken_helper), \
             patch.object(self.photo_search, "is_git_install", return_value=False), \
             patch.object(self.photo_search, "is_managed_install", return_value=True):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                self.post("/api/update/install", {})
            failed.exception.close()
        self.assertFalse(marker.exists(), "a stuck marker would hold the launcher for ten minutes")

    def test_menu_restart_server_is_refused_while_a_job_runs(self):
        handler = self.photo_search.SearchHandler
        with patch.object(handler, "face_scan_job", {"state": "running"}), \
             patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: None), \
             patch.object(handler, "_schedule_shutdown", lambda self: None):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/restart", {})
            body = json.loads(rejected.exception.read().decode("utf-8"))
            rejected.exception.close()
        self.assertEqual(rejected.exception.code, 409)
        self.assertIn("face detection", body["error"])
        self.assertEqual(body["running_jobs"], ["face detection"])

    def test_stop_and_restart_stops_the_running_job_then_restarts(self):
        import threading
        handler = self.photo_search.SearchHandler
        job = {"state": "scanning"}
        cancel = threading.Event()

        def job_honours_cancel():
            if cancel.wait(10):
                job["state"] = "cancelled"

        threading.Thread(target=job_honours_cancel, daemon=True).start()
        spawned = []
        with patch.object(handler, "library_job", job), \
             patch.object(handler, "library_cancel", cancel), \
             patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: spawned.append(extra_args)), \
             patch.object(handler, "_schedule_shutdown", lambda self: None):
            result = self.json_response(self.post("/api/restart", {"stop_running": True}))
        self.assertTrue(cancel.is_set(), "the running scan must be asked to stop")
        self.assertEqual(job["state"], "cancelled")
        self.assertEqual(result["state"], "restarting")
        self.assertEqual(len(spawned), 1)

    def test_settings_page_shows_the_terminal_tab_choice_from_the_saved_value(self):
        def terminal_tab_input():
            with self.get("/settings") as response:
                page = response.read().decode("utf-8")
            self.assertIn("Open the launcher in a Windows Terminal tab", page)
            start = page.index('id="terminalTab"')
            return page[start:page.index(">", start)]

        try:
            self.assertIn("checked", terminal_tab_input(), "on by default")
            self.json_response(self.post("/api/settings/save", {"settings": {"startup": {"terminal_tab": False}}}))
            self.assertNotIn("checked", terminal_tab_input())
            self.json_response(self.post("/api/settings/save", {"settings": {"startup": {"terminal_tab": True}}}))
            self.assertIn("checked", terminal_tab_input())
        finally:
            self.post("/api/settings/save", {"settings": {"startup": {"terminal_tab": True}}}).close()

    def test_every_page_menu_offers_restart_server(self):
        with self.get("/settings") as response:
            page = response.read().decode("utf-8")
        self.assertIn('id="restartServerMenu"', page)

    def test_restart_is_refused_while_tags_are_being_written(self):
        handler = self.photo_search.SearchHandler
        with patch.object(handler, "write_tags_job", {"state": "running"}), \
             patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: self.fail("must not restart")), \
             patch.object(handler, "_schedule_shutdown", lambda self: self.fail("must not shut down")):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/update/restart-source", {})
            body = json.loads(rejected.exception.read().decode("utf-8"))
            rejected.exception.close()
        self.assertEqual(rejected.exception.code, 409)
        self.assertIn("writing tags", body["error"])
        self.assertIn("Write outstanding tags", body["warnings"][0])

    def queue_a_write(self):
        from photo_index import connect
        import tag_queue

        con = connect(self.database)
        tag_queue.add(con, [self.asset_id])
        con.commit()
        con.close()

    def refused_restart(self, path="/api/restart"):
        handler = self.photo_search.SearchHandler
        with patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: self.fail("must not restart")), \
             patch.object(handler, "_schedule_shutdown", lambda self: self.fail("must not shut down")):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post(path, {})
            body = json.loads(rejected.exception.read().decode("utf-8"))
            rejected.exception.close()
        self.assertEqual(rejected.exception.code, 409)
        return body

    def test_restart_warns_while_photos_wait_for_automatic_writing(self):
        self.queue_a_write()
        for path in ("/api/restart", "/api/update/restart-source"):
            body = self.refused_restart(path)
            self.assertEqual(body["running_jobs"], ["writing tags"])
            self.assertIn("1 photo is still waiting", body["error"])
            self.assertIn("changes stay saved", body["warnings"][0])

    def test_restart_warning_names_a_running_job_and_the_waiting_photos(self):
        self.queue_a_write()
        with patch.object(self.photo_search.SearchHandler, "face_scan_job", {"state": "running"}):
            body = self.refused_restart()
        self.assertEqual(body["running_jobs"], ["face detection", "writing tags"])

    def test_stop_and_restart_keeps_the_waiting_photos_queued(self):
        from photo_index import connect
        import tag_queue

        self.queue_a_write()
        handler = self.photo_search.SearchHandler
        with patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: None), \
             patch.object(handler, "_schedule_shutdown", lambda self: None):
            result = self.json_response(self.post("/api/restart", {"stop_running": True}))
        self.assertEqual(result["state"], "restarting")
        con = connect(self.database)
        self.assertEqual(tag_queue.counts(con)["waiting"], 1)
        con.close()

    def test_restart_does_not_warn_when_automatic_writing_is_off(self):
        self.queue_a_write()
        handler = self.photo_search.SearchHandler
        with patch.object(self.photo_search, "auto_write_enabled", return_value=False), \
             patch.object(handler, "_spawn_updater_helper", lambda self, extra_args: None), \
             patch.object(handler, "_schedule_shutdown", lambda self: None):
            result = self.json_response(self.post("/api/restart", {}))
        self.assertEqual(result["state"], "restarting")

    def test_csrf_metadata_publish_restore_and_review_bin(self):
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.post("/api/subject", {"id": self.asset_id, "subject": "Blue test image"}, csrf="wrong")
        self.assertEqual(rejected.exception.code, 403)
        rejected.exception.close()

        self.json_response(self.post(
            "/api/subject", {"id": self.asset_id, "subject": "Blue test image"}
        ))
        preview = self.json_response(self.post(
            "/api/publish/preview", {"id": self.asset_id, "description": "Safe test description"}
        ))
        published = self.json_response(self.post(
            "/api/publish",
            {
                "id": self.asset_id,
                "description": "Safe test description",
                "expected_after": preview["after"],
            },
        ))
        self.assertTrue(published["ok"])
        self.assertTrue(self.photo.is_file())
        restored = self.json_response(self.post("/api/publish/restore", {"id": self.asset_id}))
        self.assertTrue(restored["ok"])

        moved = self.json_response(self.post("/api/review-bin", {"id": self.asset_id}))
        self.assertFalse(self.photo.exists())
        restored_bin = self.json_response(self.post(
            "/api/review-bin/restore", {"review_id": moved["review_id"]}
        ))
        self.assertTrue(restored_bin["ok"])
        self.assertTrue(self.photo.is_file())

    def test_trashing_a_photo_waits_for_the_database_before_its_file_moves(self):
        from photo_index import connect

        holder = connect(self.database)
        holder.execute("BEGIN IMMEDIATE")
        result: dict = {}

        def trash():
            result["response"] = self.json_response(self.post("/api/review-bin", {"id": self.asset_id}))

        worker = threading.Thread(target=trash)
        worker.start()
        worker.join(timeout=1.5)
        self.assertTrue(worker.is_alive(), "the request has to wait for the write lock")
        self.assertTrue(self.photo.is_file(), "the file must not move before the database change can be recorded")
        holder.commit()
        holder.close()
        worker.join(timeout=20)
        self.assertTrue(result["response"]["ok"])
        self.assertFalse(self.photo.exists())

    def test_trashing_a_photo_a_scan_already_removed_leaves_the_file_alone(self):
        from photo_index import connect

        con = connect(self.database)
        con.execute("DELETE FROM assets WHERE id=?", (self.asset_id,))
        con.commit()
        con.close()
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/review-bin", {"id": self.asset_id})
        refused.exception.close()
        self.assertTrue(self.photo.is_file())

    def test_the_publish_page_has_an_activity_log_fed_by_live_lines(self):
        import console_log

        page = self.get("/publish").read().decode("utf-8")
        self.assertIn('id="activityLog"', page)
        self.assertIn("activity-log.js", page)
        before = self.json_response(self.get("/api/log/live?after=0"))["last"]
        console_log._remember("09:00:00 AM", "Activity test: started")
        data = self.json_response(self.get(f"/api/log/live?after={before}"))
        self.assertEqual([line["text"] for line in data["lines"]], ["Activity test: started"])
        self.assertEqual(data["last"], before + 1)
        junk = self.json_response(self.get("/api/log/live?after=oops"))
        self.assertTrue(junk["ok"])

    def test_a_finished_publish_is_not_reported_as_interrupted(self):
        preview = self.json_response(self.post(
            "/api/publish/preview", {"id": self.asset_id, "description": "Finished write"}
        ))
        self.json_response(self.post(
            "/api/publish",
            {"id": self.asset_id, "description": "Finished write", "expected_after": preview["after"]},
        ))
        self.assertEqual(self.photo_search.interrupted_publications(self.database), [])

    def test_media_path_outside_library_is_refused(self):
        outside = self.root / "outside.jpg"
        Image.new("RGB", (8, 8), "red").save(outside)
        con = sqlite3.connect(self.database)
        con.execute("UPDATE assets SET path=? WHERE id=?", (str(outside), self.asset_id))
        con.commit()
        con.close()
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.get(f"/media?id={self.asset_id}")
        self.assertEqual(rejected.exception.code, 403)
        rejected.exception.close()

    def test_diagnostics_verified_backup_and_background_ocr(self):
        diagnostics = self.json_response(self.get("/api/diagnostics"))
        self.assertEqual(diagnostics["integrity"], "ok")
        self.assertEqual(diagnostics["schema_version"], diagnostics["current_schema"])
        self.assertEqual(diagnostics["counts"]["ocr_pending"], 1)

        with patch(
            "photo_index.run_windows_ocr",
            return_value=(str(self.photo), "sample recognized text", None),
        ), patch.object(self.photo_search, "ocr_is_available", return_value=True):
            started = self.json_response(self.post("/api/ocr/start", {"workers": 1}))
            self.assertEqual(started["state"], "running")
            for _ in range(100):
                status = self.json_response(self.get("/api/ocr/status"))
                if status["state"] != "running":
                    break
                time.sleep(0.02)
            self.assertEqual(status["state"], "complete")
            self.assertEqual(status["attempted"], 1)

        backup = self.json_response(self.post("/api/database/backup", {}))
        backup_path = Path(backup["path"])
        self.assertTrue(backup_path.is_file())
        # Hosted Windows runners may report the temp root once via its 8.3 alias
        # and once via its expanded user name; compare canonical paths.
        self.assertTrue(
            backup_path.resolve().is_relative_to((self.data / "Database Backups").resolve())
        )
        con = sqlite3.connect(backup_path)
        self.assertEqual(con.execute("PRAGMA quick_check").fetchone()[0], "ok")
        con.close()

    def test_people_queue_can_defer_a_person_across_sessions(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Test Person')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at)
               VALUES (?,?,'suggested',0.91,'test',?)""",
            (self.asset_id, person_id, utc_now()),
        )
        con.commit()
        con.close()

        queue = self.json_response(self.get("/api/people/review/queue"))
        self.assertEqual(queue["person"]["id"], person_id)
        deferred = self.json_response(self.post(
            "/api/people/review/defer", {"person_id": person_id, "days": 7}
        ))
        self.assertEqual(deferred["person"], "Test Person")
        queue = self.json_response(self.get("/api/people/review/queue"))
        self.assertIsNone(queue["person"])
        self.assertEqual(queue["deferred_people"], 1)

    def test_tag_faces_button_counts_the_faces_the_page_lists(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        for source_id, skipped in ((1, None), (2, None), (3, utc_now())):
            con.execute(
                """INSERT INTO face_embeddings(
                       source,source_face_id,asset_id,relative_path,gender_marker,dimensions,embedding_f32,
                       box_left,box_top,box_right,box_bottom,skipped_at
                   ) VALUES ('test',?,?,?,?,?,?,?,?,?,?,?)""",
                (source_id, self.asset_id, self.photo.name, "F", 2, b"12345678",
                 0.1, 0.2, 0.4, 0.6, skipped),
            )
        face_id = int(con.execute("SELECT MIN(id) FROM face_embeddings").fetchone()[0])
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Counted Person')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
               VALUES (?,?,'suggested',0.93,?,'test',?)""",
            (self.asset_id, person_id, face_id, utc_now()),
        )
        con.commit()
        con.close()

        page = self.get("/?scope=people").read().decode("utf-8")
        self.assertIn("Tag faces (2)", page)
        listed = self.json_response(self.get("/api/faces/unidentified"))
        self.assertEqual(listed["total"], 2)

    def test_overview_people_to_review_counts_people_not_suggestions(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        first = int(con.execute("INSERT INTO people(name) VALUES ('First Person')").lastrowid)
        second = int(con.execute("INSERT INTO people(name) VALUES ('Second Person')").lastrowid)
        for number, person_id in enumerate((first, first, second)):
            name = f"suggested-{number}.jpg"
            fake_asset = int(con.execute(
                """INSERT INTO assets(path,relative_path,folder,filename,extension,media_type,size_bytes,mtime_ns,indexed_at)
                   VALUES (?,?,'',?,'.jpg','image',1,1,?)""",
                (name, name, name, utc_now()),
            ).lastrowid)
            con.execute(
                """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at)
                   VALUES (?,?,'suggested',0.9,'test',?)""",
                (fake_asset, person_id, utc_now()),
            )
        con.commit()
        con.close()

        counts = self.json_response(self.get("/api/diagnostics"))["counts"]
        self.assertEqual(counts["people_pending"], 2)

    def test_people_queue_returns_the_exact_face_bounds(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,gender_marker,dimensions,embedding_f32,
                   box_left,box_top,box_right,box_bottom,localization_similarity,localized_at
               ) VALUES ('test',1,?,?,?,?,?,?,?,?,?,?,?)""",
            (self.asset_id, self.photo.name, "F", 2, b"12345678", 0.1, 0.2, 0.4, 0.6, 0.99, utc_now()),
        ).lastrowid)
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Bounded Person')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
               VALUES (?,?,'suggested',0.93,?,'test',?)""",
            (self.asset_id, person_id, face_id, utc_now()),
        )
        con.commit()
        con.close()

        queue = self.json_response(self.get("/api/people/review/queue"))
        suggestion = queue["suggestions"][0]
        self.assertEqual(suggestion["face_id"], face_id)
        self.assertEqual(
            [suggestion[key] for key in ("box_left", "box_top", "box_right", "box_bottom")],
            [0.1, 0.2, 0.4, 0.6],
        )
        with self.get("/people/review") as response:
            page = response.read().decode("utf-8")
        self.assertIn("/web/js/people-review.js", page)
        with self.get("/web/js/people-review.js") as response:
            script = response.read().decode("utf-8")
        self.assertIn("Face being checked", script)
        self.assertIn("ResizeObserver", script)

    def test_people_review_decision_not_a_person_marks_the_face_and_undoes_cleanly(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,dimensions,embedding_f32
               ) VALUES ('test',1,?,?,2,?)""",
            (self.asset_id, self.photo.name, b"12345678"),
        ).lastrowid)
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Maybe Someone')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
               VALUES (?,?,'suggested',0.8,?,'test',?)""",
            (self.asset_id, person_id, face_id, utc_now()),
        )
        con.commit()
        con.close()

        result = self.json_response(self.post(
            "/api/people/review/decision",
            {"asset_id": self.asset_id, "person_id": person_id, "action": "not_a_person"},
        ))
        self.assertTrue(result["ok"])
        action_id = result["action_id"]

        con = sqlite3.connect(self.database)
        state, = con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?", (self.asset_id, person_id)
        ).fetchone()
        self.assertEqual(state, "rejected")
        ignored_at, unknown_at = con.execute(
            "SELECT ignored_at, unknown_at FROM face_embeddings WHERE id=?", (face_id,)
        ).fetchone()
        self.assertIsNotNone(ignored_at)
        self.assertIsNone(unknown_at)
        con.close()

        undone = self.json_response(self.post("/api/people/review/undo", {"action_id": action_id}))
        self.assertTrue(undone["ok"])
        con = sqlite3.connect(self.database)
        state, = con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?", (self.asset_id, person_id)
        ).fetchone()
        self.assertEqual(state, "suggested")
        ignored_at, = con.execute("SELECT ignored_at FROM face_embeddings WHERE id=?", (face_id,)).fetchone()
        self.assertIsNone(ignored_at)
        con.close()

    def test_people_review_batch_decision_unknown_person_marks_the_face_and_publishes(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,dimensions,embedding_f32
               ) VALUES ('test',1,?,?,2,?)""",
            (self.asset_id, self.photo.name, b"12345678"),
        ).lastrowid)
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Batch Someone')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
               VALUES (?,?,'suggested',0.8,?,'test',?)""",
            (self.asset_id, person_id, face_id, utc_now()),
        )
        con.commit()
        con.close()

        result = self.json_response(self.post(
            "/api/people/review/batch",
            {"person_id": person_id, "decisions": [{"asset_id": self.asset_id, "action": "unknown_person"}]},
        ))
        self.assertTrue(result["ok"])
        self.assertEqual(self.queued_photos(), [self.asset_id])

        con = sqlite3.connect(self.database)
        state, = con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?", (self.asset_id, person_id)
        ).fetchone()
        self.assertEqual(state, "rejected")
        unknown_at, ignored_at = con.execute(
            "SELECT unknown_at, ignored_at FROM face_embeddings WHERE id=?", (face_id,)
        ).fetchone()
        self.assertIsNotNone(unknown_at)
        self.assertIsNone(ignored_at)
        con.close()

    def test_naming_a_face_returns_similar_unidentified_faces_as_matches(self):
        from face_learning import SUGGESTION_THRESHOLD
        from photo_index import scan_library, utc_now

        second_photo = self.library / "2026-08-10 second.jpg"
        Image.new("RGB", (32, 24), (60, 120, 180)).save(second_photo, quality=92)
        third_photo = self.library / "2026-08-11 third.jpg"
        Image.new("RGB", (32, 24), (10, 10, 10)).save(third_photo, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        second_asset_id = int(con.execute(
            "SELECT id FROM assets WHERE relative_path=?", (second_photo.name,)
        ).fetchone()[0])
        third_asset_id = int(con.execute(
            "SELECT id FROM assets WHERE relative_path=?", (third_photo.name,)
        ).fetchone()[0])

        def insert_face(source_face_id, asset_id, filename, vector):
            return int(con.execute(
                """INSERT INTO face_embeddings(
                       source,source_face_id,asset_id,relative_path,dimensions,embedding_f32,
                       box_left,box_top,box_right,box_bottom,localized_at
                   ) VALUES ('test',?,?,?,?,?,0.1,0.2,0.4,0.6,?)""",
                (source_face_id, asset_id, filename, 2, vector, utc_now()),
            ).lastrowid)

        named_face_id = insert_face(1, self.asset_id, self.photo.name, array.array("f", [1.0, 0.0]).tobytes())
        similar_face_id = insert_face(2, second_asset_id, second_photo.name, array.array("f", [0.99, 0.14]).tobytes())
        different_face_id = insert_face(3, third_asset_id, third_photo.name, array.array("f", [0.0, 1.0]).tobytes())
        con.commit()
        con.close()

        result = self.json_response(self.post("/api/faces/name", {"face_id": named_face_id, "name": "Match Person"}))
        self.assertTrue(result["ok"])
        match_ids = {match["face_id"]: match["score"] for match in result["matches"]}
        self.assertIn(similar_face_id, match_ids)
        self.assertGreaterEqual(match_ids[similar_face_id], SUGGESTION_THRESHOLD)
        self.assertNotIn(different_face_id, match_ids)
        self.assertNotIn(named_face_id, match_ids)

        unidentified = self.json_response(self.get("/api/faces/unidentified"))
        remaining_ids = {face["face_id"] for face in unidentified["faces"]}
        self.assertNotIn(named_face_id, remaining_ids)
        self.assertIn(similar_face_id, remaining_ids)
        by_id = {face["face_id"]: face for face in unidentified["faces"]}
        self.assertEqual(
            (by_id[similar_face_id]["box_left"], by_id[similar_face_id]["box_top"],
             by_id[similar_face_id]["box_right"], by_id[similar_face_id]["box_bottom"]),
            (0.1, 0.2, 0.4, 0.6),
        )

    def _add_unnamed_faces(self, angles):
        """One synthetic photo and one 2-D face per angle (degrees); returns
        the face ids in the same order."""
        import math
        from photo_index import scan_library, utc_now

        photos = []
        for index, _angle in enumerate(angles):
            photo = self.library / f"2026-09-{index + 1:02d} synthetic {index}.jpg"
            Image.new("RGB", (32, 24), (index * 9 % 256, 40 + index * 7 % 200, 90)).save(photo, quality=92)
            photos.append(photo)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        face_ids = []
        for index, (photo, angle) in enumerate(zip(photos, angles)):
            asset_id = int(con.execute(
                "SELECT id FROM assets WHERE relative_path=?", (photo.name,)
            ).fetchone()[0])
            vector = array.array("f", [math.cos(math.radians(angle)), math.sin(math.radians(angle))]).tobytes()
            face_ids.append(int(con.execute(
                """INSERT INTO face_embeddings(
                       source,source_face_id,asset_id,relative_path,dimensions,embedding_f32,
                       box_left,box_top,box_right,box_bottom,localized_at
                   ) VALUES ('test',?,?,?,2,?,0.1,0.2,0.4,0.6,?)""",
                (index + 1, asset_id, photo.name, vector, utc_now()),
            ).lastrowid))
        con.commit()
        con.close()
        return face_ids

    def test_unidentified_faces_offer_the_biggest_look_alike_group_first(self):
        from face_math import numpy_available

        if not numpy_available():
            self.skipTest("grouping needs NumPy")
        # Angles 0/4/-4/2 are one person (4 faces), 90/94 another (2), 200 a
        # stranger seen once; 2-D unit vectors 4 degrees apart score ~0.998.
        ids = self._add_unnamed_faces([200, 90, 0, 94, 4, -4, 2])
        stranger, near_90_a, near_0_a, near_90_b, near_0_b, near_0_c, near_0_d = ids

        data = self.json_response(self.get("/api/faces/unidentified"))
        faces = data["faces"]
        self.assertEqual(len(faces), 3, "one representative per group")
        self.assertIn(faces[0]["face_id"], {near_0_a, near_0_b, near_0_c, near_0_d})
        self.assertEqual(faces[0]["similar_count"], 3)
        self.assertIn(faces[1]["face_id"], {near_90_a, near_90_b})
        self.assertEqual(faces[1]["similar_count"], 1)
        self.assertEqual(faces[2]["face_id"], stranger)
        self.assertEqual(faces[2]["similar_count"], 0)
        self.assertEqual(data["total"], 7)

    def _name_faces(self, face_ids, name="Invented Person"):
        result = None
        for face_id in face_ids:
            result = self.json_response(self.post("/api/faces/name", {"face_id": face_id, "name": name}))
        return result["person_id"]

    def _face_on_a_big_photo(self, name, box, *, rotated=False):
        """A 1600x1200 photo with a red square exactly under `box` (fractions of the displayed
        photo), and one face row for it. With rotated=True the file stores the photo turned a
        quarter, with the EXIF orientation that turns it back."""
        import io
        from photo_index import scan_library, utc_now

        photo = Image.new("RGB", (1600, 1200), (255, 255, 255))
        left, top, right, bottom = box
        photo.paste((255, 0, 0), (int(left * 1600), int(top * 1200), int(right * 1600), int(bottom * 1200)))
        path = self.library / name
        if rotated:
            exif = Image.Exif()
            exif[0x0112] = 6
            photo.rotate(90, expand=True).save(path, quality=92, exif=exif.tobytes())
        else:
            photo.save(path, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        asset_id = int(con.execute("SELECT id FROM assets WHERE relative_path=?", (name,)).fetchone()[0])
        next_number = int(con.execute("SELECT COALESCE(MAX(source_face_id),0)+1 FROM face_embeddings").fetchone()[0])
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(source,source_face_id,asset_id,relative_path,dimensions,embedding_f32,
                   box_left,box_top,box_right,box_bottom,localized_at)
               VALUES ('test',?,?,?,2,?,?,?,?,?,?)""",
            (next_number, asset_id, name, array.array("f", [1.0, 0.0]).tobytes(), left, top, right, bottom, utc_now()),
        ).lastrowid)
        con.commit()
        con.close()
        return face_id

    def _picture(self, path: str, held: str = ""):
        """(status, ETag, Cache-Control, body) of a picture, asked for as a browser
        that already holds the one tagged ``held`` asks."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request("GET", path, headers={"If-None-Match": held} if held else {})
            response = connection.getresponse()
            return (response.status, response.getheader("ETag"), response.getheader("Cache-Control"),
                    response.read())
        finally:
            connection.close()

    def test_a_picture_the_browser_holds_is_checked_before_it_is_shown_again(self):
        face_id = self._face_on_a_big_photo("held.jpg", (0.40, 0.35, 0.60, 0.65))
        for path in (f"/thumb?id={self.asset_id}", f"/media?id={self.asset_id}",
                     f"/media-face?face_id={face_id}"):
            with self.subTest(path=path):
                status, etag, cache, body = self._picture(path)
                self.assertEqual((status, cache), (200, "private, no-cache"))
                self.assertTrue(etag and body)
                status, again, _cache, body = self._picture(path, etag)
                self.assertEqual((status, again, body), (304, etag, b""))

    def test_a_changed_photo_is_sent_again(self):
        path = f"/thumb?id={self.asset_id}"
        _status, etag, _cache, body = self._picture(path)
        Image.new("RGB", (48, 36), (200, 20, 20)).save(self.photo, quality=92)

        status, new_etag, _cache, new_body = self._picture(path, etag)

        self.assertEqual(status, 200)
        self.assertNotEqual(new_etag, etag)
        self.assertNotEqual(new_body, body)

    def test_another_library_s_photo_with_the_same_number_is_sent_in_place_of_the_held_one(self):
        from photo_index import scan_library

        other = self.root / "other photos"
        other.mkdir()
        Image.new("RGB", (32, 24), (200, 160, 20)).save(other / "different.jpg", quality=92)
        database = self.root / "other.sqlite3"
        self.assertEqual(scan_library(other, database), 0)
        paths = (f"/thumb?id={self.asset_id}", f"/media?id={self.asset_id}")
        held = {path: self._picture(path) for path in paths}

        self.photo_search.SearchHandler.current_library = (other.resolve(), database)

        for path, (_status, etag, _cache, body) in held.items():
            with self.subTest(path=path):
                status, _etag, _cache, new_body = self._picture(path, etag)
                self.assertEqual(status, 200)
                self.assertNotEqual(new_body, body)

    def test_automatic_tags_are_found_by_everything_and_photo_contents_searches(self):
        from photo_index import connect, rebuild_search_row, set_source_tags

        con = connect(self.database)
        set_source_tags(con, self.asset_id, "semantic_auto", ["lighthouse"])
        rebuild_search_row(con, self.asset_id)
        con.commit()
        con.close()

        for scope in ("all", "image"):
            with self.subTest(scope=scope):
                page = self.json_response(self.get(f"/api/library/items?q=lighthouse&scope={scope}"))
                self.assertEqual([item["id"] for item in page["items"]], [self.asset_id])

    def _thumbnail(self, face_id, size=None):
        import io
        query = f"/media-face?face_id={face_id}" + (f"&size={size}" if size is not None else "")
        data = self.get(query).read()
        return Image.open(io.BytesIO(data))

    def test_a_small_face_thumbnail_is_made_from_the_right_part_of_the_photo(self):
        for rotated in (False, True):
            with self.subTest(rotated=rotated):
                face_id = self._face_on_a_big_photo(f"big-{rotated}.jpg", (0.40, 0.35, 0.60, 0.65), rotated=rotated)
                small = self._thumbnail(face_id, 160)
                self.assertEqual(small.format, "JPEG")
                self.assertEqual(max(small.size), 160, "decoded at reduced scale, yet not smaller than asked")
                red, green, blue = small.convert("RGB").getpixel((small.width // 2, small.height // 2))
                self.assertGreater(red, 200)
                self.assertLess(green, 60)
                self.assertLess(blue, 60)
                corner = small.convert("RGB").getpixel((1, 1))
                self.assertGreater(min(corner), 200, "the padding around the face is the white of the photo")

    def test_face_thumbnail_size_is_limited_and_defaults_to_the_old_360(self):
        face_id = self._face_on_a_big_photo("limits.jpg", (0.30, 0.30, 0.70, 0.70))
        self.assertEqual(max(self._thumbnail(face_id).size), 360)
        self.assertEqual(max(self._thumbnail(face_id, 9999).size), 360)
        self.assertEqual(max(self._thumbnail(face_id, 1).size), 64)
        self.assertEqual(max(self._thumbnail(face_id, "abc").size), 360)

    def test_naming_a_face_offers_look_alikes_down_to_the_review_similarity(self):
        # cos 10 = 0.98, cos 50 = 0.64, cos 58 = 0.53, cos 100 = -0.17
        ids = self._add_unnamed_faces([0, 10, 50, 58, 100])
        result = self.json_response(self.post("/api/faces/name", {"face_id": ids[0], "name": "Invented Person"}))
        by_id = {match["face_id"]: match for match in result["matches"]}
        self.assertEqual(set(by_id), {ids[1], ids[2]})
        self.assertFalse(by_id[ids[1]]["lower"], "a close match is not marked lower")
        self.assertTrue(by_id[ids[2]]["lower"], "a match under 0.72 is marked lower so the page can outline it")
        self.assertEqual([m["face_id"] for m in result["matches"]], [ids[1], ids[2]], "highest score first")

    def test_the_badge_on_a_card_equals_the_group_offered_once_it_is_named(self):
        from face_math import numpy_available

        if not numpy_available():
            self.skipTest("grouping needs NumPy")
        self._add_unnamed_faces([0, 20, 40, 50, 100, 250])
        card = self.json_response(self.get("/api/faces/unidentified"))["faces"][0]
        result = self.json_response(self.post("/api/faces/name", {"face_id": card["face_id"], "name": "Invented Person"}))
        self.assertGreater(card["similar_count"], 0)
        self.assertEqual(len(result["matches"]), card["similar_count"])

    def test_find_more_offers_every_match_for_review_and_confirms_none(self):
        # Ten faces at 0 degrees are the person. cos 10 = 0.98 (very close),
        # cos 43 = 0.73 (>= 0.72), cos 45 = 0.71 (lower), cos 55 = 0.57 (not offered).
        ids = self._add_unnamed_faces([0] * 10 + [10, 43, 45, 55])
        person_id = self._name_faces(ids[:10])
        auto, near, nearer, far = ids[10], ids[11], ids[12], ids[13]

        more = self.json_response(self.post("/api/faces/find-more", {"person_id": person_id}))
        self.assertNotIn("auto_confirmed", more)
        self.assertEqual([m["face_id"] for m in more["matches"]], [auto, near, nearer],
                         "highest score first, 0.57 left out")
        self.assertEqual([m["lower"] for m in more["matches"]], [False, False, True])
        self.assertEqual(more["total_remaining"], 2, "only what 'Confirm all remaining' will confirm is counted")
        con = sqlite3.connect(self.database)
        owner = dict(con.execute(
            "SELECT id, person_id FROM face_embeddings WHERE id IN (?,?,?,?)", (auto, near, nearer, far)
        ).fetchall())
        con.close()
        for face_id in (auto, near, nearer, far):
            self.assertIsNone(owner[face_id], "no face is confirmed until someone looks")

    def test_confirm_all_remaining_still_stops_at_the_strict_similarity(self):
        ids = self._add_unnamed_faces([0] * 10 + [45])  # cos 45 = 0.71: in the review band, below 0.72
        person_id = self._name_faces(ids[:10])
        body = self.post("/api/faces/confirm-remaining", {"person_id": person_id}).read().decode()
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        self.assertEqual(events[-1]["confirmed"], 0)
        con = sqlite3.connect(self.database)
        (owner,) = con.execute("SELECT person_id FROM face_embeddings WHERE id=?", (ids[10],)).fetchone()
        con.close()
        self.assertIsNone(owner, "a face nobody has looked at is never confirmed below 0.72")

    def test_unidentified_faces_still_work_without_numpy(self):
        ids = self._add_unnamed_faces([0, 4, 90])
        with patch.object(self.photo_search, "numpy_available", return_value=False):
            data = self.json_response(self.get("/api/faces/unidentified"))
        self.assertEqual(len(data["faces"]), 2)
        self.assertTrue({face["face_id"] for face in data["faces"]} <= set(ids))
        self.assertTrue(all("similar_count" not in face for face in data["faces"]))

    def test_unidentified_faces_keep_faces_without_a_usable_embedding_reachable(self):
        from face_math import numpy_available

        if not numpy_available():
            self.skipTest("grouping needs NumPy")
        ids = self._add_unnamed_faces([0, 4, 90])
        con = sqlite3.connect(self.database)
        con.execute("UPDATE face_embeddings SET embedding_f32=? WHERE id=?", (b"", ids[2]))
        con.commit()
        con.close()
        shown = {face["face_id"] for face in self.json_response(self.get("/api/faces/unidentified"))["faces"]}
        self.assertIn(ids[2], shown)

    def test_repair_refuses_anything_that_is_not_a_jpeg_and_leaves_the_file_alone(self):
        for name in ("sample.heic", "sample.heif", "sample.tiff"):
            target = self.library / name
            target.write_bytes(b"not really this format")
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/publish/repair", {"path": name})
            self.assertEqual(refused.exception.code, 400)
            self.assertIn("Only JPEG photos can be repaired", json.loads(refused.exception.read())["error"])
            refused.exception.close()
            self.assertEqual(target.read_bytes(), b"not really this format", name)

    def test_repair_resaves_a_jpeg_keeping_its_exif_and_xmp_and_a_backup(self):
        from PIL import ImageFile

        xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
               b'<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:subject>invented keyword</dc:subject>'
               b'</rdf:Description></rdf:RDF></x:xmpmeta>')
        exif = Image.Exif()
        exif[0x010E] = "invented description"
        Image.new("RGB", (48, 32), (24, 80, 140)).save(self.photo, quality=90, exif=exif.tobytes(), xmp=xmp)

        result = self.json_response(self.post("/api/publish/repair", {"path": self.photo.name}))
        self.assertTrue(result["ok"])
        self.assertTrue(Path(result["backup"]).is_file())
        ImageFile.LOAD_TRUNCATED_IMAGES = False
        with Image.open(self.photo) as repaired:
            repaired.load()
            self.assertEqual((repaired.format, repaired.size), ("JPEG", (48, 32)))
            self.assertEqual(repaired.getexif().get(0x010E), "invented description")
            self.assertIn(b"invented keyword", repaired.info.get("xmp", b""))

    def test_repair_turns_a_truncated_jpeg_into_one_that_decodes_completely(self):
        import random
        from PIL import ImageFile

        generator = random.Random(5)
        noisy = Image.new("RGB", (96, 96))
        noisy.putdata([(generator.randrange(256), generator.randrange(256), generator.randrange(256)) for _ in range(96 * 96)])
        noisy.save(self.photo, quality=90)
        whole = self.photo.read_bytes()
        self.photo.write_bytes(whole[: int(len(whole) * 0.6)])
        ImageFile.LOAD_TRUNCATED_IMAGES = False
        with self.assertRaises(OSError):
            with Image.open(self.photo) as damaged:
                damaged.load()

        self.assertTrue(self.json_response(self.post("/api/publish/repair", {"path": self.photo.name}))["ok"])
        ImageFile.LOAD_TRUNCATED_IMAGES = False
        with Image.open(self.photo) as repaired:
            repaired.load()
            self.assertEqual(repaired.size, (96, 96))

    def test_faces_unknown_marks_the_face_and_removes_it_from_the_queue(self):
        con = sqlite3.connect(self.database)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,dimensions,embedding_f32,
                   box_left,box_top,box_right,box_bottom
               ) VALUES ('test',1,?,?,2,?,0.1,0.2,0.4,0.6)""",
            (self.asset_id, self.photo.name, b"12345678"),
        ).lastrowid)
        con.commit()
        con.close()

        before = self.json_response(self.get("/api/faces/unidentified"))
        self.assertIn(face_id, {face["face_id"] for face in before["faces"]})

        result = self.json_response(self.post("/api/faces/unknown", {"face_id": face_id}))
        self.assertTrue(result["ok"])

        con = sqlite3.connect(self.database)
        unknown_at, ignored_at = con.execute(
            "SELECT unknown_at, ignored_at FROM face_embeddings WHERE id=?", (face_id,)
        ).fetchone()
        self.assertIsNotNone(unknown_at)
        self.assertIsNone(ignored_at)
        con.close()

        after = self.json_response(self.get("/api/faces/unidentified"))
        self.assertNotIn(face_id, {face["face_id"] for face in after["faces"]})

        with self.assertRaises(urllib.error.HTTPError) as repeat:
            self.post("/api/faces/unknown", {"face_id": face_id})
        self.assertEqual(repeat.exception.code, 400)
        repeat.exception.close()

        with self.assertRaises(urllib.error.HTTPError) as also_ignore:
            self.post("/api/faces/ignore", {"face_id": face_id})
        self.assertEqual(also_ignore.exception.code, 400)
        also_ignore.exception.close()

    def _insert_face(self, source_face_id):
        con = sqlite3.connect(self.database)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,dimensions,embedding_f32,
                   box_left,box_top,box_right,box_bottom
               ) VALUES ('test',?,?,?,2,?,0.1,0.2,0.4,0.6)""",
            (source_face_id, self.asset_id, self.photo.name, b"12345678"),
        ).lastrowid)
        con.commit()
        con.close()
        return face_id

    def test_set_aside_lists_each_kind_separately_with_counts(self):
        unknown_id = self._insert_face(1)
        ignored_id = self._insert_face(2)
        untouched_id = self._insert_face(3)
        self.json_response(self.post("/api/faces/unknown", {"face_id": unknown_id}))
        self.json_response(self.post("/api/faces/ignore", {"face_id": ignored_id}))

        unknown = self.json_response(self.get("/api/faces/set-aside?kind=unknown"))
        self.assertEqual([face["face_id"] for face in unknown["faces"]], [unknown_id])
        self.assertEqual(unknown["total"], 1)
        self.assertEqual(unknown["counts"], {"unknown": 1, "not_a_person": 1})

        not_a_person = self.json_response(self.get("/api/faces/set-aside?kind=not_a_person"))
        self.assertEqual([face["face_id"] for face in not_a_person["faces"]], [ignored_id])
        self.assertNotIn(untouched_id, {face["face_id"] for face in unknown["faces"] + not_a_person["faces"]})

        with self.assertRaises(urllib.error.HTTPError) as bad_kind:
            self.get("/api/faces/set-aside?kind=everything")
        self.assertEqual(bad_kind.exception.code, 400)
        bad_kind.exception.close()

    def test_putting_a_set_aside_face_back_returns_it_to_the_unidentified_queue(self):
        face_id = self._insert_face(1)
        self.json_response(self.post("/api/faces/ignore", {"face_id": face_id}))
        self.assertNotIn(face_id, {f["face_id"] for f in self.json_response(self.get("/api/faces/unidentified"))["faces"]})

        result = self.json_response(self.post("/api/faces/restore", {"face_ids": [face_id]}))
        self.assertEqual(result["restored"], 1)

        self.assertEqual(self.json_response(self.get("/api/faces/set-aside?kind=not_a_person"))["faces"], [])
        self.assertIn(face_id, {f["face_id"] for f in self.json_response(self.get("/api/faces/unidentified"))["faces"]})
        again = self.json_response(self.post("/api/faces/restore", {"face_ids": [face_id]}))
        self.assertEqual(again["restored"], 0)

    def test_naming_a_set_aside_face_clears_the_mark(self):
        face_id = self._insert_face(1)
        self.json_response(self.post("/api/faces/unknown", {"face_id": face_id}))

        self.json_response(self.post("/api/faces/name", {"face_id": face_id, "name": "Invented Person"}))

        con = sqlite3.connect(self.database)
        person_id, unknown_at, ignored_at = con.execute(
            "SELECT person_id, unknown_at, ignored_at FROM face_embeddings WHERE id=?", (face_id,)
        ).fetchone()
        con.close()
        self.assertIsNotNone(person_id)
        self.assertIsNone(unknown_at)
        self.assertIsNone(ignored_at)
        self.assertEqual(self.json_response(self.get("/api/faces/set-aside?kind=unknown"))["faces"], [])

    def test_set_aside_page_is_served(self):
        with self.get("/people/set-aside") as response:
            body = response.read().decode("utf-8")
        self.assertIn("Set-aside faces", body)
        self.assertIn("js/set-aside.js", body)

    def test_person_view_exposes_pending_matches_and_the_focused_face(self):
        from photo_index import scan_library, utc_now

        second_photo = self.library / "2026-08-10 second.jpg"
        Image.new("RGB", (32, 24), (60, 120, 180)).save(second_photo, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        second_asset_id = int(con.execute(
            "SELECT id FROM assets WHERE relative_path=?", (second_photo.name,)
        ).fetchone()[0])
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,gender_marker,dimensions,embedding_f32,
                   box_left,box_top,box_right,box_bottom,localization_similarity,localized_at
               ) VALUES ('test',1,?,?,?,?,?,?,?,?,?,?,?)""",
            (self.asset_id, self.photo.name, "F", 2, b"12345678", 0.1, 0.2, 0.4, 0.6, 0.99, utc_now()),
        ).lastrowid)
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Focused Person')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
               VALUES (?,?,'confirmed',0.93,?,'test',?)""",
            (self.asset_id, person_id, face_id, utc_now()),
        )
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at)
               VALUES (?,?,'suggested',0.82,'test',?)""",
            (second_asset_id, person_id, utc_now()),
        )
        con.commit()
        con.close()

        with self.get(f"/?scope=people&person={person_id}") as response:
            page = response.read().decode("utf-8")
        self.assertIn("1 confirmed photo", page)
        self.assertIn("1 exact face box", page)
        self.assertIn(f'/people/review?person={person_id}', page)
        self.assertIn("Review 1 possible match", page)
        detail = self.json_response(self.get(
            f"/api/asset?id={self.asset_id}&person_id={person_id}"
        ))
        focused = detail["focused_person_face"]
        self.assertEqual(focused["name"], "Focused Person")
        self.assertEqual(
            [focused[key] for key in ("box_left", "box_top", "box_right", "box_bottom")],
            [0.1, 0.2, 0.4, 0.6],
        )

    def _restore_from_photo_names(self):
        from photo_index import connect, relink_people_from_embedded_names

        con = connect(self.database)
        try:
            with con:
                return relink_people_from_embedded_names(con)
        finally:
            con.close()

    def _people_for_relink(self):
        from photo_index import connect, set_source_tags

        con = connect(self.database)
        found = int(con.execute("INSERT INTO people(name) VALUES ('Casey Example')").lastrowid)
        refused = int(con.execute("INSERT INTO people(name) VALUES ('Robin Sample')").lastrowid)
        set_source_tags(con, self.asset_id, "embedded_people", ["casey example", "Robin Sample", "Nobody Listed"])
        set_source_tags(con, self.asset_id, "embedded_xmp", ["Pat Keyword"])
        con.execute("INSERT INTO people(name) VALUES ('Pat Keyword')")
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,source,updated_at)
               VALUES (?,?,'rejected','manual','2026-01-01T00:00:00+00:00')""",
            (self.asset_id, refused),
        )
        con.commit()
        con.close()
        return found, refused

    def test_restore_from_photo_names_links_only_exact_embedded_people_names(self):
        found, refused = self._people_for_relink()
        result = self._restore_from_photo_names()
        self.assertEqual((result["links"], result["people"], result["photos"]), (1, 1, 1))
        con = sqlite3.connect(self.database)
        link = con.execute(
            "SELECT state, source, face_id, published_at FROM asset_people WHERE asset_id=? AND person_id=?",
            (self.asset_id, found)).fetchone()
        self.assertEqual((link[0], link[1], link[2]), ("confirmed", "embedded_names", None))
        self.assertIsNotNone(link[3])
        self.assertEqual(con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?",
            (self.asset_id, refused)).fetchone()[0], "rejected")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM asset_people").fetchone()[0], 2)
        self.assertEqual(con.execute(
            "SELECT COUNT(*) FROM asset_tags at JOIN tags t ON t.id=at.tag_id "
            "WHERE at.source='person' AND t.name='Casey Example'").fetchone()[0], 1)
        con.close()
        self.assertEqual(self._restore_from_photo_names()["links"], 0)

    def test_restore_from_photo_names_skips_photos_in_the_review_bin(self):
        self._people_for_relink()
        con = sqlite3.connect(self.database)
        con.execute("UPDATE assets SET in_review_bin=1 WHERE id=?", (self.asset_id,))
        con.commit()
        con.close()
        self.assertEqual(self._restore_from_photo_names()["links"], 0)

    def test_restore_from_photo_names_respects_a_name_hidden_from_the_photo(self):
        found, _refused = self._people_for_relink()
        con = sqlite3.connect(self.database)
        relative = con.execute("SELECT relative_path FROM assets WHERE id=?", (self.asset_id,)).fetchone()[0]
        con.execute("INSERT INTO asset_tag_exclusions(relative_path,tag) VALUES (?, 'Casey Example')", (relative,))
        con.commit()
        con.close()
        self.assertEqual(self._restore_from_photo_names()["links"], 0)

    def test_a_person_removed_from_a_photo_stays_removed_after_a_scan(self):
        found, _refused = self._people_for_relink()
        self._restore_from_photo_names()
        self.json_response(self.post("/api/person/state", {"id": self.asset_id, "name": "Casey Example", "state": "rejected"}))
        self._finish_a_scan()
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?",
            (self.asset_id, found)).fetchone()[0], "rejected")
        con.close()

    def _finish_a_scan(self):
        from unittest.mock import patch

        class Handler:
            library_lock = threading.Lock()
            library_job = {"state": "idle", "message": ""}
            library_cancel = threading.Event()
            current_library = (self.library.resolve(), self.database)

        with patch.object(self.photo_search, "save_library_state"):
            self.photo_search._run_library_scan_job(
                Handler, self.library.resolve(), self.database, "2026-01-01T00:00:00Z")
        return Handler

    def test_a_finished_scan_restores_people_from_photo_names_by_default(self):
        found, refused = self._people_for_relink()
        self.assertEqual(self._finish_a_scan().library_job["state"], "complete")
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?",
            (self.asset_id, found)).fetchone()[0], "confirmed")
        self.assertEqual(con.execute(
            "SELECT state FROM asset_people WHERE asset_id=? AND person_id=?",
            (self.asset_id, refused)).fetchone()[0], "rejected")
        con.close()

    def test_a_scan_that_was_paused_does_not_restore_people(self):
        found, _refused = self._people_for_relink()

        class Handler:
            library_lock = threading.Lock()
            library_job = {"state": "idle", "message": ""}
            library_cancel = threading.Event()
            current_library = (self.library.resolve(), self.database)

        from unittest.mock import patch
        with patch.object(self.photo_search, "save_library_state"),                 patch.object(self.photo_search, "scan_library", return_value=3):
            self.photo_search._run_library_scan_job(
                Handler, self.library.resolve(), self.database, "2026-01-01T00:00:00Z")
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute(
            "SELECT COUNT(*) FROM asset_people WHERE person_id=?", (found,)).fetchone()[0], 0)
        con.close()

    def test_merge_people_keeps_aliases_and_strongest_photo_decision(self):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        target_id = int(con.execute("INSERT INTO people(name) VALUES ('James Robert Thornton III')").lastrowid)
        source_id = int(con.execute("INSERT INTO people(name) VALUES ('J. Robert Thornton III')").lastrowid)
        con.execute(
            "INSERT INTO person_aliases(person_id,alias) VALUES (?,?)",
            (source_id, "Jim Thornton"),
        )
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at)
               VALUES (?,?,'suggested',0.80,'test',?)""",
            (self.asset_id, target_id, utc_now()),
        )
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at)
               VALUES (?,?,'confirmed',0.70,'manual',?)""",
            (self.asset_id, source_id, utc_now()),
        )
        action_id = int(con.execute(
            """INSERT INTO people_review_actions(asset_id,person_id,action,previous_json,created_at)
               VALUES (?,?, 'confirmed', '{}', ?)""",
            (self.asset_id, source_id, utc_now()),
        ).lastrowid)
        con.commit()
        con.close()

        with patch.object(
            self.photo_search, "learn_faces", return_value={"suggestions": 0},
        ):
            result = self.json_response(self.post(
                "/api/person/merge",
                {"target_person_id": target_id, "source_person_ids": [source_id]},
            ))

        self.assertTrue(result["ok"])
        self.assertEqual(result["person"], "James Robert Thornton III")
        self.assertEqual(result["merged_names"], ["J. Robert Thornton III"])
        self.assertEqual(self.queued_photos(), [self.asset_id])
        self.assertTrue(Path(result["database_backup"]).is_file())
        con = sqlite3.connect(self.database)
        try:
            self.assertIsNone(con.execute("SELECT 1 FROM people WHERE id=?", (source_id,)).fetchone())
            aliases = [row[0] for row in con.execute(
                "SELECT alias FROM person_aliases WHERE person_id=? ORDER BY alias", (target_id,)
            )]
            self.assertEqual(aliases, ["J. Robert Thornton III", "Jim Thornton"])
            association = con.execute(
                "SELECT person_id,state,source FROM asset_people WHERE asset_id=?", (self.asset_id,)
            ).fetchone()
            self.assertEqual(association, (target_id, "confirmed", "person-merge"))
            action = con.execute(
                "SELECT person_id,undone_at FROM people_review_actions WHERE id=?", (action_id,)
            ).fetchone()
            self.assertEqual(action[0], target_id)
            self.assertIsNotNone(action[1])
        finally:
            con.close()

    def merge_two_people_on_the_sample_photo(self, extension=".jpg"):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        target_id = int(con.execute("INSERT INTO people(name) VALUES ('Mara Quillfeather')").lastrowid)
        source_id = int(con.execute("INSERT INTO people(name) VALUES ('M. Quillfeather')").lastrowid)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(source,source_face_id,asset_id,relative_path,dimensions,embedding_f32,person_id)
               VALUES ('test',1,?,?,4,?,?)""",
            (self.asset_id, self.photo.name, bytes(16), source_id),
        ).lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
               VALUES (?,?,'confirmed',0.9,?,'manual',?)""",
            (self.asset_id, source_id, face_id, utc_now()),
        )
        con.execute("UPDATE assets SET extension=? WHERE id=?", (extension, self.asset_id))
        con.commit()
        con.close()
        with patch.object(self.photo_search, "learn_faces", return_value={"suggestions": 0}):
            self.json_response(self.post(
                "/api/person/merge",
                {"target_person_id": target_id, "source_person_ids": [source_id]},
            ))
        return target_id, face_id

    def test_merged_faces_stay_assigned_to_the_person_that_was_kept(self):
        target_id, face_id = self.merge_two_people_on_the_sample_photo()

        con = sqlite3.connect(self.database)
        try:
            owner = con.execute("SELECT person_id FROM face_embeddings WHERE id=?", (face_id,)).fetchone()[0]
        finally:
            con.close()
        self.assertEqual(owner, target_id, "a confirmed face must not fall back to unidentified after a merge")

    def test_merge_rewrites_every_publishable_file_type_not_only_jpeg(self):
        self.merge_two_people_on_the_sample_photo(extension=".png")

        self.assertEqual(self.queued_photos(), [self.asset_id])

    def test_a_malformed_query_value_gets_an_answer_instead_of_a_dropped_connection(self):
        for path in ("/people-review?person=%C2%B2", "/?person=%C2%B2", "/?photo=%C2%B2",
                     "/people/review?person=%C2%B2"):
            with self.subTest(path=path):
                response = self.raw_request("GET", path)
                self.assertIn(response.status, (200, 301, 400, 404), "the server must answer, not hang up")

    def test_a_failure_inside_a_page_is_answered_as_an_error(self):
        with patch.object(self.photo_search.SearchHandler, "library_status", side_effect=ValueError("bad value")):
            response = self.raw_request("GET", "/api/library/status")
        self.assertEqual(response.status, 400)
        with patch.object(self.photo_search.SearchHandler, "library_status", side_effect=RuntimeError("broken")):
            response = self.raw_request("GET", "/api/library/status")
        self.assertEqual(response.status, 500)

    def test_saving_a_bad_setting_is_refused_without_changing_the_saved_file(self):
        settings_file = self.data / "settings.json"
        self.post("/api/settings/save", {"settings": {"watch": {"enabled": False, "interval_minutes": 15}}})
        before = settings_file.read_text(encoding="utf-8")

        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/settings/save", {"settings": {"watch": {"enabled": True, "interval_minutes": 1}}})

        self.assertEqual(refused.exception.code, 400)
        self.assertIn("Folder watching check interval", json.loads(refused.exception.read())["error"])
        self.assertEqual(settings_file.read_text(encoding="utf-8"), before)

    def test_the_settings_page_opens_when_the_saved_file_holds_unusable_values(self):
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "settings.json").write_text(json.dumps({
            "watch": {"interval_minutes": "abc"}, "ingest": {"interval_minutes": None},
            "publish": {"backup_keep_days": "forever", "backup_max_gb": "lots"},
            "scan": {"semantic_batch_size": []},
        }), encoding="utf-8")

        self.assertEqual(self.get("/settings").status, 200)

    def build_export(self, name="export.zip", *, extra=None, schema=1):
        import zipfile

        path = self.root / name
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("manifest.json", json.dumps({
                "schema_version": schema, "library_root": str(self.library), "photo_count": 1,
            }))
            archive.write(self.database, "database.sqlite3")
            archive.writestr("FaceData/crops/one.txt", "face")
            for entry in extra or []:
                archive.writestr(entry, "outside")
        return path

    def import_export(self, path):
        with patch.object(self.photo_search, "choose_file", return_value=str(path)):
            return self.post("/api/settings/import", {})

    def test_an_export_that_reaches_outside_the_face_data_folder_is_not_imported(self):
        export = self.build_export(extra=["FaceData/../../escaped.txt"])
        database_before = self.database.read_bytes()

        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.import_export(export)

        self.assertEqual(refused.exception.code, 400)
        self.assertFalse((self.root / "escaped.txt").exists())
        self.assertFalse((self.data / "escaped.txt").exists())
        self.assertFalse((self.data / "Face Data" / "crops" / "one.txt").exists(),
                         "nothing from a refused export is written")
        self.assertEqual(self.database.read_bytes(), database_before)

    def test_import_is_refused_while_a_scan_is_running(self):
        export = self.build_export()
        handler = self.photo_search.SearchHandler

        with patch.object(handler, "ocr_job", {"state": "running"}),              patch.object(self.photo_search, "choose_file") as chooser:
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/settings/import", {})

        self.assertEqual(refused.exception.code, 400)
        self.assertIn("text recognition", json.loads(refused.exception.read())["error"])
        chooser.assert_not_called()
        self.assertTrue(export.is_file())

    def test_import_replaces_the_database_and_clears_the_old_write_ahead_files(self):
        wal = self.database.with_name(self.database.name + "-wal")
        shm = self.database.with_name(self.database.name + "-shm")
        wal.write_bytes(bytes(32))
        shm.write_bytes(bytes(32))

        result = self.json_response(self.import_export(self.build_export()))

        self.assertTrue(result["ok"])
        self.assertFalse(wal.exists())
        self.assertFalse(shm.exists())
        self.assertTrue((self.data / "Face Data" / "crops" / "one.txt").is_file())
        self.assertTrue(list((self.data / "Database Backups").glob("*.sqlite3")),
                        "the database being replaced is backed up first")
        con = sqlite3.connect(self.database)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 1)
        finally:
            con.close()

    def test_an_export_with_an_unreadable_schema_version_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.import_export(self.build_export(schema="newest"))

        self.assertEqual(refused.exception.code, 400)

    def confirm_a_person_on_the_sample_photo(self, *, published=False):
        from photo_index import utc_now

        con = sqlite3.connect(self.database)
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Orla Brightwater')").lastrowid)
        con.execute(
            """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at,published_at)
               VALUES (?,?,'confirmed',0.9,'manual',?,?)""",
            (self.asset_id, person_id, utc_now(), utc_now() if published else None),
        )
        con.commit()
        con.close()
        return person_id

    def wait_until(self, condition, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(0.02)
        return False

    def save_publish_settings(self, **values):
        from settings_config import load_settings, save_settings
        settings = load_settings()
        settings["publish"] = {**settings.get("publish", {}), **values}
        save_settings(settings)

    def published_at(self):
        con = sqlite3.connect(self.database)
        try:
            return con.execute("SELECT published_at FROM asset_people WHERE asset_id=?", (self.asset_id,)).fetchone()[0]
        finally:
            con.close()

    def test_two_tag_runs_cannot_both_start_while_the_first_is_still_preparing(self):
        handler = self.photo_search.SearchHandler
        entered, release = threading.Event(), threading.Event()

        def slow_start(handler_self, body):
            entered.set()
            release.wait(10)
            return handler_self.send_json({"ok": True, "state": "running", "total": 0}, 202)

        outcome = {}
        with patch.object(handler, "_start_write_tags_batch", slow_start):
            worker = threading.Thread(
                target=lambda: outcome.update(self.json_response(self.post("/api/write-tags/batch", {}))))
            worker.start()
            self.assertTrue(entered.wait(10))
            self.assertEqual(handler.write_tags_job["state"], "running",
                             "the run is claimed before the slow preparation, not after it")
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/write-tags/batch", {})
            self.assertEqual(refused.exception.code, 400)
            self.assertIn("already running", json.loads(refused.exception.read())["error"])
            release.set()
            worker.join(10)
        self.assertTrue(outcome["ok"])
        handler.write_tags_job = {"state": "idle", "message": ""}

    def test_a_tag_run_that_cannot_start_does_not_leave_itself_marked_running(self):
        handler = self.photo_search.SearchHandler
        handler.write_tags_job = {"state": "idle", "message": "before"}
        with patch.object(handler, "_start_write_tags_batch", side_effect=ValueError("Not enough disk space")):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/write-tags/batch", {})
            refused.exception.close()

        self.assertEqual(handler.write_tags_job, {"state": "idle", "message": "before"})
        with patch.object(handler, "_start_write_tags_batch",
                          lambda handler_self, body: handler_self.send_json({"ok": True})):
            self.assertTrue(self.json_response(self.post("/api/write-tags/batch", {}))["ok"])
        handler.write_tags_job = {"state": "idle", "message": ""}

    def test_another_library_cannot_be_opened_while_tags_are_being_written(self):
        handler = self.photo_search.SearchHandler
        other = self.root / "other photos"
        other.mkdir()
        with patch.object(handler, "write_tags_job", {"state": "running"}), \
             patch.object(self.photo_search, "associate_db_path") as associate:
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/library/open", {"path": str(other)})
        self.assertEqual(refused.exception.code, 400)
        self.assertIn("written", json.loads(refused.exception.read())["error"])
        associate.assert_not_called()
        self.assertEqual(handler.current_library[0], self.library.resolve())

    def test_a_failed_helper_start_leaves_a_downloaded_update_available(self):
        handler = self.photo_search.SearchHandler
        available = {"state": "available", "release": {"version": "9.9.9"}}

        def broken_helper(handler_self, extra_args):
            raise OSError("cannot start helper")

        with patch.object(handler, "update_job", dict(available)), \
             patch.object(handler, "_spawn_updater_helper", broken_helper), \
             patch.object(self.photo_search, "is_git_install", return_value=False), \
             patch.object(self.photo_search, "is_managed_install", return_value=True):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                self.post("/api/update/install", {})
            failed.exception.close()
            self.assertEqual(handler.update_job["state"], "available",
                             "the user must be able to try again, not be told no update is ready")

    def test_a_git_update_that_cannot_restart_says_what_to_do(self):
        handler = self.photo_search.SearchHandler
        result = {"ok": True, "mode": "git", "previous_version": "0.9.0",
                  "new_version": "0.9.1", "target": "v0.9.1", "changed": True}

        def broken_helper(handler_self, extra_args):
            raise OSError("cannot start helper")

        with patch.object(self.photo_search, "is_git_install", return_value=True), \
             patch.object(self.photo_search, "git_available", return_value=True), \
             patch.object(self.photo_search, "git_update", return_value=result), \
             patch.object(self.photo_search, "launcher_restart_marker", return_value=None), \
             patch.object(handler, "_spawn_updater_helper", broken_helper), \
             patch.object(handler, "_schedule_shutdown", lambda handler_self: self.fail("must not shut down")), \
             patch.object(handler, "update_job", {"state": "available"}):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                self.post("/api/update/install", {})
            message = json.loads(failed.exception.read())["error"]
            self.assertEqual(handler.update_job["state"], "error")
        self.assertIn("start it again", message)

    def test_restoring_a_photo_makes_its_names_ready_to_publish_again(self):
        from photo_index import utc_now

        self.confirm_a_person_on_the_sample_photo(published=True)
        backup_root = self.data / "Metadata Backups"
        backup_root.mkdir(parents=True, exist_ok=True)
        backup = backup_root / "sample.before-test-20260101T000000000000Z.jpg"
        backup.write_bytes(self.photo.read_bytes())
        con = sqlite3.connect(self.database)
        con.execute(
            """INSERT INTO metadata_publications
               (asset_id,relative_path,backup_path,before_json,after_json,published_at,completed_at)
               VALUES (?,?,?,'{}','{}',?,?)""",
            (self.asset_id, self.photo.name, str(backup), utc_now(), utc_now()),
        )
        con.commit()
        con.close()

        self.json_response(self.post("/api/publish/restore", {"id": self.asset_id}))

        con = sqlite3.connect(self.database)
        try:
            marked = con.execute(
                "SELECT published_at FROM asset_people WHERE asset_id=?", (self.asset_id,)
            ).fetchone()[0]
        finally:
            con.close()
        self.assertIsNone(marked, "the restored file no longer carries the name, so it is pending again")

    def run_meaning_search_with_auto_classify(self):
        handler = self.photo_search.SearchHandler
        index_result = {"indexed": 0, "errors": 0, "total": 0, "cancelled": False, "failures": []}
        classify = MagicMock(return_value={"classified": 2, "tags_added": 5})
        with patch.object(self.photo_search, "semantic_model_cache_info",
                          return_value={"ViT-B-32/openai": {"downloaded": True}}),              patch.object(self.photo_search, "semantic_encoder_for", return_value=object()),              patch.object(self.photo_search, "build_semantic_index", return_value=index_result),              patch.object(self.photo_search, "get_setting", return_value=True),              patch.object(self.photo_search, "classify_library", classify):
            self.photo_search._run_semantic_index_job(handler, self.database, 16, "2026-01-01T00:00:00Z")
        return classify

    def test_auto_classify_after_meaning_search_takes_and_frees_the_classify_lock(self):
        handler = self.photo_search.SearchHandler

        classify = self.run_meaning_search_with_auto_classify()

        classify.assert_called_once()
        self.assertFalse(handler.classify_lock.locked())
        self.assertEqual(handler.classify_job["state"], "complete")

    def test_auto_classify_is_skipped_while_a_classification_is_already_running(self):
        handler = self.photo_search.SearchHandler
        self.assertTrue(handler.classify_lock.acquire(blocking=False))
        try:
            classify = self.run_meaning_search_with_auto_classify()
            still_held = handler.classify_lock.locked()
        finally:
            handler.classify_lock.release()

        classify.assert_not_called()
        self.assertTrue(still_held, "the running classification keeps its lock")

    def run_automatic_scan(self, indexed: int, auto_classify: bool):
        """The folder watching / Auto-import scan, with every engine faked."""
        handler = self.photo_search.SearchHandler
        handler.classify_job = {"state": "idle", "message": ""}
        order: list[str] = []

        def finishes(step, job_attr):
            def run(handler_class, *_args):
                self.assertTrue(handler_class.automatic_scan_active.is_set())
                order.append(step)
                setattr(handler_class, job_attr, {"state": "complete"})
            return run

        def index(*_args, **_kwargs):
            order.append("meaning search")
            return {"indexed": indexed, "errors": 0, "total": indexed, "cancelled": False, "failures": []}

        def classify(*_args, **_kwargs):
            order.append("photo tagging")
            return {"classified": indexed, "tags_added": 1}

        search = self.photo_search
        with patch.object(search, "pending_scan_counts", return_value={"ocr": 1, "semantic": 1, "face": 1}), \
             patch.object(search, "semantic_is_available", return_value=True), \
             patch.object(search, "face_is_available", return_value=True), \
             patch.object(search, "_run_ocr_job", finishes("text recognition", "ocr_job")), \
             patch.object(search, "_run_face_scan_job", finishes("face detection", "face_scan_job")), \
             patch.object(search, "_run_face_crop_pass"), \
             patch.object(search, "semantic_model_cache_info",
                          return_value={"ViT-B-32/openai": {"downloaded": True}}), \
             patch.object(search, "semantic_encoder_for", return_value=object()), \
             patch.object(search, "build_semantic_index", index), \
             patch.object(search, "get_setting", return_value=auto_classify), \
             patch.object(search, "classify_library", classify):
            result = search._run_automatic_scan(handler)
        self.assertFalse(handler.automatic_scan_active.is_set())
        self.assertFalse(handler.classify_lock.locked())
        return result, order

    def test_an_automatic_scan_runs_every_scan_with_tagging_after_meaning_search_off(self):
        result, order = self.run_automatic_scan(indexed=2, auto_classify=False)

        self.assertIsNot(result, False)
        self.assertEqual(order, ["text recognition", "meaning search", "photo tagging", "face detection"])
        self.assertEqual(self.photo_search.SearchHandler.library_job["state"], "complete")

    def test_an_automatic_scan_tags_once_when_the_tagging_setting_is_on(self):
        _result, order = self.run_automatic_scan(indexed=2, auto_classify=True)

        self.assertEqual(order.count("photo tagging"), 1)

    def test_an_automatic_scan_that_indexes_nothing_new_does_not_force_tagging(self):
        _result, order = self.run_automatic_scan(indexed=0, auto_classify=False)

        self.assertNotIn("photo tagging", order)

    def test_an_automatic_scan_with_only_a_video_left_starts_no_photo_scans(self):
        from photo_index import connect

        (self.library / "clip.mp4").write_bytes(b"video")
        con = connect(self.database)
        con.execute("UPDATE assets SET face_scanned=1")
        con.execute("UPDATE text_data SET ocr_scanned=1")
        con.execute(
            """INSERT INTO semantic_embeddings(asset_id,model,dimensions,embedding_f32,updated_at)
               VALUES (?,'ViT-B-32/openai',1,?,'2026-01-01T00:00:00Z')""",
            (self.asset_id, array.array("f", [1.0]).tobytes()),
        )
        con.commit()
        con.close()
        search = self.photo_search
        with patch.object(search, "semantic_is_available", return_value=True), \
             patch.object(search, "face_is_available", return_value=True), \
             patch.object(search, "_run_ocr_job") as ocr, \
             patch.object(search, "_run_semantic_index_job") as meaning, \
             patch.object(search, "_run_face_scan_job") as faces:
            search._run_automatic_scan(search.SearchHandler)

        self.assertEqual(search.SearchHandler.library_job["state"], "complete")
        con = connect(self.database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 2,
                         "the video was indexed by the photo location scan")
        con.close()
        ocr.assert_not_called()
        meaning.assert_not_called()
        faces.assert_not_called()

    def test_an_automatic_scan_reports_that_it_was_skipped_for_a_running_scan(self):
        handler = self.photo_search.SearchHandler
        handler.ocr_job = {"state": "running", "message": ""}

        self.assertIs(self.photo_search._run_automatic_scan(handler), False)
        self.assertEqual(handler.library_job["state"], "idle", "nothing may start")

    def test_possible_duplicate_people_can_be_listed_and_dismissed(self):
        con = sqlite3.connect(self.database)
        left = int(con.execute("INSERT INTO people(name) VALUES ('Katherine Vollmer')").lastrowid)
        right = int(con.execute("INSERT INTO people(name) VALUES ('Kathrine Vollmer')").lastrowid)
        con.execute("INSERT INTO people(name) VALUES ('Tobias Wren')")
        con.commit()
        con.close()

        pairs = self.json_response(self.get("/api/people/duplicates"))["pairs"]
        self.assertEqual(len(pairs), 1)
        self.assertEqual({person["id"] for person in pairs[0]["people"]}, {left, right})
        self.assertIn("Find duplicates", self.get("/?scope=people").read().decode("utf-8"))

        self.assertTrue(self.json_response(self.post(
            "/api/people/duplicates/dismiss", {"person_ids": [left, right]},
        ))["ok"])
        self.assertEqual(self.json_response(self.get("/api/people/duplicates"))["pairs"], [])
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/people/duplicates/dismiss", {"person_ids": [left, 99999]})
        self.assertEqual(refused.exception.code, 400)

    def test_merge_people_reports_a_safe_conflict_when_catalog_is_busy(self):
        import photo_index

        lock = sqlite3.connect(self.database, timeout=1)
        lock.execute("BEGIN EXCLUSIVE")
        try:
            with patch.object(photo_index, "SQLITE_BUSY_TIMEOUT_MS", 50):
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    self.post(
                        "/api/person/merge",
                        {"target_person_id": 1, "source_person_ids": [2]},
                    )
            error = blocked.exception
            try:
                self.assertEqual(error.code, 409)
                body = json.loads(error.read().decode("utf-8"))
                self.assertTrue(body["busy"])
                self.assertIn("catalog", body["error"])
            finally:
                error.close()
        finally:
            lock.rollback()
            lock.close()

    def test_catalog_busy_message_is_not_specific_to_merge_on_other_routes(self):
        # The 409 handler in do_POST is a global catch-all for every route,
        # not just /api/person/merge -- naming a face while a scan holds the
        # write lock used to surface a message about "names being merged"
        # even though no merge was involved. Confirms the fix reads the same
        # regardless of which route hit it.
        import photo_index

        con = sqlite3.connect(self.database)
        face_id = int(con.execute(
            """INSERT INTO face_embeddings(
                   source,source_face_id,asset_id,relative_path,dimensions,embedding_f32
               ) VALUES ('test',1,?,?,2,?)""",
            (self.asset_id, self.photo.name, b"12345678"),
        ).lastrowid)
        con.commit()
        con.close()

        lock = sqlite3.connect(self.database, timeout=1)
        lock.execute("BEGIN EXCLUSIVE")
        try:
            with patch.object(photo_index, "SQLITE_BUSY_TIMEOUT_MS", 50):
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    self.post("/api/faces/name", {"face_id": face_id, "name": "Someone"})
            error = blocked.exception
            try:
                self.assertEqual(error.code, 409)
                body = json.loads(error.read().decode("utf-8"))
                self.assertTrue(body["busy"])
                self.assertNotIn("merged", body["error"])
            finally:
                error.close()
        finally:
            lock.rollback()
            lock.close()

    def test_learn_people_writes_nothing_because_it_only_suggests(self):
        fake_learn_result = {"profiles": 1, "eligible_profiles": 1, "suggestions": 3}
        with patch.object(self.photo_search, "learn_faces", return_value=fake_learn_result):
            result = self.json_response(self.post("/api/people/learn", {}))

        self.assertTrue(result["ok"])
        self.assertEqual(result["suggestions"], 3)
        self.assertNotIn("auto_confirmed", result)
        self.assertEqual(self.queued_photos(), [])

    def test_near_filter_shows_only_photos_at_that_rounded_location(self):
        from photo_index import scan_library

        second = self.library / "2026-08-10 other place.jpg"
        Image.new("RGB", (32, 24), (200, 100, 50)).save(second, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        other_id = int(con.execute("SELECT id FROM assets WHERE filename=?", (second.name,)).fetchone()[0])
        con.execute("UPDATE assets SET gps_latitude=?, gps_longitude=? WHERE id=?", (33.7, -117.8, self.asset_id))
        con.execute("UPDATE assets SET gps_latitude=?, gps_longitude=? WHERE id=?", (51.5, -0.1, other_id))
        con.commit()
        con.close()

        with self.get("/?near=33.7,-117.8&scope=all") as response:
            page = response.read().decode("utf-8")
        self.assertIn(self.photo.name, page)
        self.assertNotIn(second.name, page)
        self.assertIn("Photos near this location", page)

        items = self.json_response(self.get("/api/library/items?near=33.7,-117.8&scope=all"))
        self.assertEqual([item["filename"] for item in items["items"]], [self.photo.name])

    def test_optional_semantic_job_and_viewer_scope(self):
        def fake_build(_database, **kwargs):
            counts = {"total": 1, "indexed": 1, "errors": 0, "cancelled": False}
            kwargs["progress"](counts)
            return counts

        mock_encoder = MagicMock()
        fake_cache = {"ViT-B-32/openai": {"downloaded": True, "size_bytes": 100}}
        with patch.object(self.photo_search, "build_semantic_index", side_effect=fake_build), \
             patch.object(self.photo_search, "semantic_encoder_for", return_value=mock_encoder), \
             patch.object(self.photo_search, "semantic_model_cache_info", return_value=fake_cache):
            started = self.json_response(self.post("/api/semantic/start", {"batch_size": 1}))
            self.assertEqual(started["state"], "running")
            for _ in range(100):
                job = self.json_response(self.get("/api/semantic/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
            self.assertEqual(job["state"], "complete")

            self.assertEqual(job["indexed_this_pass"], 1)

        with patch.object(self.photo_search, "semantic_search", return_value=[(self.asset_id, 0.9)]), patch.object(
            self.photo_search, "semantic_strong", return_value={self.asset_id}), patch.object(
            self.photo_search, "semantic_status", return_value={
                "indexed": 1, "eligible": 1, "remaining": 0, "model": "test"
            }
        ):
            with self.get("/?scope=semantic&q=blue+scene") as response:
                page = response.read().decode("utf-8")
        self.assertIn("Meaning (AI)", page)
        self.assertIn("Try: sunset over water, dog playing in snow", page)
        self.assertIn(self.photo.name, page)

    def test_scan_photos_page_renders_all_job_cards(self):
        with self.get("/scan-photos") as response:
            page = response.read().decode("utf-8")
        self.assertIn("Scan your photos", page)
        self.assertIn("Run all scans", page)
        self.assertIn("Photo locations (GPS)", page)
        self.assertIn("Local text recognition (OCR)", page)
        self.assertIn("Meaning search (optional)", page)
        self.assertIn("Face detection (optional)", page)
        self.assertIn("/web/js/scan-photos.js", page)
        with self.get("/web/css/scan-photos.css") as response:
            self.assertEqual(response.headers.get_content_type(), "text/css")
        with self.get("/web/js/scan-photos.js") as response:
            script = response.read().decode("utf-8")
        self.assertIn("startLocation", script)
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn('href="/scan-photos"', page)

    def test_semantic_install_refuses_when_already_installed(self):
        with patch.object(self.photo_search, "semantic_is_available", return_value=True):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/semantic/install", {})
        self.assertEqual(rejected.exception.code, 400)
        body = json.loads(rejected.exception.read().decode("utf-8"))
        self.assertIn("already installed", body["error"])
        rejected.exception.close()

    def test_semantic_install_runs_and_reports_completion(self):
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with patch.object(self.photo_search, "semantic_is_available", return_value=False), \
             patch.object(self.photo_search.subprocess, "run", return_value=completed):
            started = self.json_response(self.post("/api/semantic/install", {}))
            self.assertEqual(started["state"], "installing")
            for _ in range(100):
                job = self.json_response(self.get("/api/semantic/status"))
                if job["install"]["state"] != "installing":
                    break
                time.sleep(0.02)
        self.assertEqual(job["install"]["state"], "complete")

    def test_face_scan_is_refused_when_not_installed(self):
        with patch.object(self.photo_search, "face_is_available", return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/faces/start", {})
        self.assertEqual(rejected.exception.code, 400)
        body = json.loads(rejected.exception.read().decode("utf-8"))
        self.assertIn("not set up yet", body["error"])
        rejected.exception.close()

    def test_face_install_refuses_when_already_installed(self):
        with patch.object(self.photo_search, "face_is_available", return_value=True):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/faces/install", {})
        self.assertEqual(rejected.exception.code, 400)
        body = json.loads(rejected.exception.read().decode("utf-8"))
        self.assertIn("already installed", body["error"])
        rejected.exception.close()

    def test_face_install_runs_and_reports_completion(self):
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with patch.object(self.photo_search, "face_is_available", return_value=False), \
             patch.object(self.photo_search.subprocess, "run", return_value=completed):
            started = self.json_response(self.post("/api/faces/install", {}))
            self.assertEqual(started["state"], "installing")
            for _ in range(100):
                job = self.json_response(self.get("/api/faces/status"))
                if job["install"]["state"] != "installing":
                    break
                time.sleep(0.02)
        self.assertEqual(job["install"]["state"], "complete")

    def test_face_scan_runs_and_reports_completion(self):
        def fake_scan(_database, _library, **kwargs):
            counts = {"total": 1, "processed": 1, "faces_found": 3, "errors": 0, "cancelled": False}
            kwargs["progress"](counts)
            return counts

        with patch.object(self.photo_search, "face_is_available", return_value=True), \
             patch.object(self.photo_search, "scan_for_faces", side_effect=fake_scan):
            started = self.json_response(self.post("/api/faces/start", {}))
            self.assertEqual(started["state"], "running")
            for _ in range(100):
                job = self.json_response(self.get("/api/faces/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(job["state"], "complete")
        self.assertEqual(job["faces_found"], 3)

    def test_face_rescan_everything_passes_the_mode_through(self):
        seen = {}

        def fake_scan(_database, _library, **kwargs):
            seen["rescan"] = kwargs.get("rescan")
            counts = {"total": 1, "processed": 1, "faces_found": 0, "errors": 0, "cancelled": False}
            kwargs["progress"](counts)
            return counts

        with patch.object(self.photo_search, "face_is_available", return_value=True),              patch.object(self.photo_search, "scan_for_faces", side_effect=fake_scan):
            self.post("/api/faces/start", {"mode": "all"})
            for _ in range(100):
                job = self.json_response(self.get("/api/faces/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(job["state"], "complete")
        self.assertIs(seen["rescan"], True)

    def test_face_scan_rejects_an_unknown_mode(self):
        with patch.object(self.photo_search, "face_is_available", return_value=True):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post("/api/faces/start", {"mode": "sideways"})
        self.assertEqual(caught.exception.code, 400)

    def test_scan_all_chains_location_then_ocr_when_optional_scans_not_set_up(self):
        with patch.object(self.photo_search, "semantic_is_available", return_value=False), \
             patch.object(self.photo_search, "face_is_available", return_value=False), \
             patch.object(self.photo_search, "ocr_is_available", return_value=True), \
             patch("photo_index.run_windows_ocr", return_value=(str(self.photo), "sample recognized text", None)):
            started = self.json_response(self.post("/api/scan-all/start", {}))
            self.assertEqual(started["state"], "running")
            for _ in range(200):
                job = self.json_response(self.get("/api/scan-all/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(job["state"], "complete")
        ocr_job = self.json_response(self.get("/api/ocr/status"))
        self.assertEqual(ocr_job["state"], "complete")
        self.assertEqual(ocr_job["attempted"], 1)
        library_job = self.json_response(self.get("/api/library/status"))
        self.assertEqual(library_job["state"], "complete")

    def test_scan_all_chains_all_four_steps_when_optional_scans_are_installed(self):
        order = []

        def fake_semantic(_database, **kwargs):
            order.append("semantic")
            counts = {"total": 1, "indexed": 1, "errors": 0, "cancelled": False}
            kwargs["progress"](counts)
            return counts

        def fake_faces(_database, _library, **kwargs):
            order.append("face")
            counts = {"total": 1, "processed": 1, "faces_found": 2, "errors": 0, "cancelled": False}
            kwargs["progress"](counts)
            return counts

        mock_encoder = MagicMock()
        fake_cache = {"ViT-B-32/openai": {"downloaded": True, "size_bytes": 100}}
        with patch.object(self.photo_search, "semantic_is_available", return_value=True), \
             patch.object(self.photo_search, "face_is_available", return_value=True), \
             patch.object(self.photo_search, "ocr_is_available", return_value=True), \
             patch.object(self.photo_search, "build_semantic_index", side_effect=fake_semantic), \
             patch.object(self.photo_search, "semantic_encoder_for", return_value=mock_encoder), \
             patch.object(self.photo_search, "semantic_model_cache_info", return_value=fake_cache), \
             patch.object(self.photo_search, "scan_for_faces", side_effect=fake_faces), \
             patch("photo_index.run_windows_ocr", return_value=(str(self.photo), "sample recognized text", None)):
            started = self.json_response(self.post("/api/scan-all/start", {}))
            self.assertEqual(started["state"], "running")
            for _ in range(200):
                job = self.json_response(self.get("/api/scan-all/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(job["state"], "complete")
        self.assertEqual(order, ["semantic", "face"])
        semantic_job = self.json_response(self.get("/api/semantic/status"))
        self.assertEqual(semantic_job["state"], "complete")
        face_job = self.json_response(self.get("/api/faces/status"))
        self.assertEqual(face_job["state"], "complete")
        self.assertEqual(face_job["faces_found"], 2)

    def test_scan_all_skips_text_recognition_where_it_cannot_run(self):
        with patch.object(self.photo_search, "semantic_is_available", return_value=False), \
             patch.object(self.photo_search, "face_is_available", return_value=False), \
             patch.object(self.photo_search, "ocr_is_available", return_value=False), \
             patch("photo_index.run_windows_ocr") as ocr:
            self.json_response(self.post("/api/scan-all/start", {}))
            for _ in range(200):
                job = self.json_response(self.get("/api/scan-all/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
            status = self.json_response(self.get("/api/ocr/status"))
        self.assertEqual(job["state"], "complete")
        ocr.assert_not_called()
        self.assertEqual(status["state"], "idle")
        self.assertFalse(status["available"])

    def test_ratings_are_set_cleared_and_filter_the_photos(self):
        from photo_index import scan_library
        Image.new("RGB", (32, 24), (140, 80, 24)).save(self.library / "2026-08-10 other.jpg", quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)
        con = sqlite3.connect(self.database)
        other_id = int(con.execute("SELECT id FROM assets WHERE id<>?", (self.asset_id,)).fetchone()[0])
        con.close()

        self.json_response(self.post("/api/rating", {"ids": [self.asset_id], "rating": 4}))
        self.assertEqual(self.json_response(self.get(f"/api/asset?id={self.asset_id}"))["rating"], 4)
        self.assertEqual(self.json_response(self.get(f"/api/asset?id={other_id}"))["rating"], 0)

        listing = self.json_response(self.get("/api/library/items?page=1"))
        self.assertEqual({item["id"]: item["rating"] for item in listing["items"]}, {self.asset_id: 4, other_id: 0})
        for rating, expected in ((4, [self.asset_id]), (5, []), (0, [other_id, self.asset_id])):
            listing = self.json_response(self.get(f"/api/library/items?page=1&sort=newest&rating={rating}"))
            self.assertEqual(sorted(item["id"] for item in listing["items"]), sorted(expected), rating)
        listing = self.json_response(self.get("/api/library/items?page=1&q=sample&scope=all&rating=3"))
        self.assertEqual([item["id"] for item in listing["items"]], [self.asset_id])

        with self.get("/?rating=4") as response:
            page = response.read().decode("utf-8")
        self.assertIn('<option value="4" selected>', page)
        self.assertIn("rated ★★★★+ • 1–1 of 1", page)

        self.json_response(self.post("/api/rating", {"ids": [self.asset_id, other_id], "rating": 2}))
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT rating FROM asset_ratings").fetchall(), [(2,), (2,)])
        con.close()
        self.json_response(self.post("/api/rating", {"ids": [self.asset_id], "rating": 0}))
        self.assertEqual(self.json_response(self.get(f"/api/asset?id={self.asset_id}"))["rating"], 0)

        for bad in ({"ids": [self.asset_id], "rating": 6}, {"ids": [], "rating": 3}):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/rating", bad)
            self.assertEqual(rejected.exception.code, 400)
            rejected.exception.close()

    def test_scan_all_can_be_stopped_after_the_current_step(self):
        def slow_scan_library(_root, _database, **kwargs):
            should_cancel = kwargs.get("should_cancel")
            for _ in range(200):
                if should_cancel and should_cancel():
                    return 3
                time.sleep(0.02)
            return 0

        with patch.object(self.photo_search, "scan_library", side_effect=slow_scan_library):
            started = self.json_response(self.post("/api/scan-all/start", {}))
            self.assertEqual(started["state"], "running")
            for _ in range(50):
                job = self.json_response(self.get("/api/scan-all/status"))
                if job.get("step") == "location":
                    break
                time.sleep(0.02)
            cancelled = self.json_response(self.post("/api/scan-all/cancel", {}))
            self.assertEqual(cancelled["state"], "cancelling")
            for _ in range(200):
                job = self.json_response(self.get("/api/scan-all/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(job["state"], "cancelled")

    def test_scan_all_is_refused_while_already_running(self):
        def slow_scan_library(_root, _database, **kwargs):
            should_cancel = kwargs.get("should_cancel")
            for _ in range(200):
                if should_cancel and should_cancel():
                    return 3
                time.sleep(0.02)
            return 0

        with patch.object(self.photo_search, "scan_library", side_effect=slow_scan_library):
            self.json_response(self.post("/api/scan-all/start", {}))
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/scan-all/start", {})
            self.assertEqual(rejected.exception.code, 400)
            rejected.exception.close()
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("/api/ocr/start", {})
            self.assertEqual(rejected.exception.code, 400)
            rejected.exception.close()
            self.post("/api/scan-all/cancel", {})
            for _ in range(200):
                job = self.json_response(self.get("/api/scan-all/status"))
                if job["state"] != "running":
                    break
                time.sleep(0.02)

    def test_everything_scope_search_ranks_by_relevance_without_crashing(self):
        # Regression test: scope='all' combined FTS's MATCH with a
        # confirmed-person-name OR inside one WHERE clause, which SQLite's
        # FTS5 refuses to evaluate at all ("unable to use function MATCH in
        # the requested context") -- every scope='all' search with a real
        # query silently returned zero results and an error banner.
        from photo_index import scan_library, set_source_tags, rebuild_search_row, utc_now

        strong = self.library / "2026-08-11 beach strong.jpg"
        weak = self.library / "2026-08-12 beach weak.jpg"
        unrelated = self.library / "2026-08-13 birthday.jpg"
        for path in (strong, weak, unrelated):
            Image.new("RGB", (32, 24), (10, 10, 10)).save(path, quality=92)
        self.assertEqual(scan_library(self.library, self.database), 0)

        con = sqlite3.connect(self.database)
        con.row_factory = sqlite3.Row
        ids = {row["relative_path"]: int(row["id"]) for row in con.execute("SELECT id, relative_path FROM assets")}
        set_source_tags(con, ids[strong.name], "asset_rule", ["beach", "sunset", "beach party"])
        con.execute("UPDATE text_data SET ocr_text=? WHERE asset_id=?", ("a faint mention of beach", ids[weak.name]))
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Beach Bob')").lastrowid)
        con.execute(
            "INSERT INTO asset_people(asset_id,person_id,state,source,updated_at) VALUES (?,?,'confirmed','manual',?)",
            (ids[unrelated.name], person_id, utc_now()),
        )
        for asset_id in ids.values():
            rebuild_search_row(con, asset_id)
        con.commit()
        con.close()

        page = self.json_response(self.get("/api/library/items?q=beach&scope=all&sort=relevance"))
        self.assertEqual(page["total"], 3)
        filenames = [item["filename"] for item in page["items"]]
        self.assertEqual(filenames[0], strong.name)
        self.assertLess(filenames.index(weak.name), filenames.index(unrelated.name))

        with self.get("/?q=beach&scope=all") as response:
            html_page = response.read().decode("utf-8")
        self.assertNotIn("unable to use function MATCH", html_page)
        self.assertIn("Best match", html_page)


    def test_dev_tools_page_and_overrides(self):
        with self.get("/dev-tools") as response:
            page = response.read().decode("utf-8")
        self.assertIn("Dev Tools", page)
        self.assertIn("override-btn", page)

        status = self.json_response(self.get("/api/dev/status"))
        self.assertEqual(status["override"], "")

        result = self.json_response(self.post("/api/dev/set", {"mode": "onboarding"}))
        self.assertEqual(result["override"], "onboarding")
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn("Set up LensLedger", page)

        result = self.json_response(self.post("/api/dev/set", {"mode": "reconnection"}))
        self.assertEqual(result["override"], "reconnection")
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn("Welcome back", page)

        result = self.json_response(self.post("/api/dev/set", {"mode": "picker"}))
        self.assertEqual(result["override"], "picker")
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn("Choose a library", page)

        result = self.json_response(self.post("/api/dev/set", {"mode": ""}))
        self.assertEqual(result["override"], "")
        with self.get("/") as response:
            page = response.read().decode("utf-8")
        self.assertIn('aria-label="Search in"', page)

        try:
            self.post("/api/dev/set", {"mode": "bogus"})
            self.fail("expected 400")
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)

        self.photo_search.SearchHandler.dev_override = ""


class FirstRunTests(unittest.TestCase):
    """Before a library is chosen, the startup root is only a guess."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.pictures = self.root / "Pictures"
        self.pictures.mkdir()
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.pictures / "IMG_0001.jpg", quality=92)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.data)})
        self.environment.start()
        import photo_search

        self.handler = photo_search.SearchHandler
        self.saved = (getattr(self.handler, "current_library", None), self.handler.root_given_at_launch)
        self.handler.current_library = (self.pictures.resolve(), self.pictures / ".LensLedger" / "guess.sqlite3")
        self.handler.root_given_at_launch = False
        self.handler.csrf_token = "test-csrf"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        current_library, self.handler.root_given_at_launch = self.saved
        if current_library is None:
            del self.handler.current_library
        else:
            self.handler.current_library = current_library
        self.environment.stop()
        self.temporary.cleanup()

    def test_opening_the_app_shows_setup_and_writes_nothing_into_the_guessed_folder(self):
        url = f"http://127.0.0.1:{self.server.server_port}/"
        for _ in range(2):
            with urllib.request.urlopen(url, timeout=10) as response:
                self.assertIn("<title>Set up LensLedger</title>", response.read().decode("utf-8"))

        self.assertEqual(sorted(path.name for path in self.pictures.iterdir()), ["IMG_0001.jpg"])
        self.assertFalse(self.handler.library_is_chosen())

    def test_a_library_counts_as_chosen_once_it_is_recorded(self):
        from library_config import save_library_state

        save_library_state(self.pictures)

        self.assertTrue(self.handler.library_is_chosen())


if __name__ == "__main__":
    unittest.main()
