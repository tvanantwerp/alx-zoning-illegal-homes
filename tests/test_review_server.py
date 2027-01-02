"""Tests for the local server behind the review page."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from alx_zoning_illegal_homes.review.server import make_server

REVIEW = {"name": "t", "title": "Test", "sources": ["City's data", "Laser scan"],
          "items": [{"id": "a", "values": {"City's data": "9 ft", "Laser scan": "16 ft"}}]}


@pytest.fixture
def server(tmp_path):
    (tmp_path / "items.json").write_text(json.dumps(REVIEW), encoding="utf-8")
    (tmp_path / "points").mkdir()
    (tmp_path / "points" / "0.json").write_text('{"points": []}', encoding="utf-8")
    running = make_server(tmp_path)
    thread = threading.Thread(target=running.serve_forever, daemon=True)
    thread.start()
    yield running, tmp_path, f"http://127.0.0.1:{running.server_address[1]}"
    running.shutdown()
    running.server_close()


def _get(url):
    with urllib.request.urlopen(url) as response:
        return response.status, response.read()


def _post(url, body, origin=None):
    request = urllib.request.Request(url + "/api/answers", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    if origin:
        request.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def test_page_list_and_answers_are_served(server):
    _, _, url = server
    assert _get(url + "/")[0] == 200
    assert json.loads(_get(url + "/api/list")[1])["title"] == "Test"
    assert json.loads(_get(url + "/api/answers")[1]) == {}


def test_posted_answer_is_saved_to_the_file(server):
    _, folder, url = server
    status, body = _post(url, {"id": "a", "answer": "Laser scan", "note": "tall"}, origin=url)
    assert status == 200 and body["saved"]["answer"] == "Laser scan"
    saved = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
    assert saved["a"]["note"] == "tall"


def test_bad_choice_gets_400_with_a_reason(server):
    _, folder, url = server
    status, body = _post(url, {"id": "a", "answer": "Maybe"})
    assert status == 400 and "choices" in body["error"]
    assert not (folder / "answers.json").exists()


def test_post_from_another_origin_is_refused(server):
    _, folder, url = server
    status, _ = _post(url, {"id": "a", "answer": "Laser scan"}, origin="http://evil.example")
    assert status == 403
    assert not (folder / "answers.json").exists()


def test_files_outside_the_page_folder_are_not_served(server):
    _, _, url = server
    for path in ("/page/../server.py", "/page/%2e%2e/server.py", "/items.json"):
        with pytest.raises(urllib.error.HTTPError) as error:
            _get(url + path)
        assert error.value.code == 404


def test_two_quick_answers_leave_one_whole_answer(server):
    _, folder, url = server
    threads = [threading.Thread(target=_post, args=(url, {"id": "a", "answer": choice}))
               for choice in ("Laser scan", "City's data")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    saved = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
    assert saved["a"]["answer"] in ("Laser scan", "City's data")


def test_points_file_is_served(server):
    _, _, url = server
    assert json.loads(_get(url + "/api/points/0.json")[1]) == {"points": []}


def test_points_outside_the_folder_are_not_served(server):
    _, _, url = server
    for path in ("/api/points/../items.json", "/api/points/%2e%2e/items.json",
                 "/api/points/1.json"):
        with pytest.raises(urllib.error.HTTPError) as error:
            _get(url + path)
        assert error.value.code == 404


def test_library_files_are_served(server):
    _, _, url = server
    status, body = _get(url + "/page/vendor/OrbitControls.js")
    assert status == 200 and b"OrbitControls" in body


def test_an_answer_to_values_the_list_no_longer_shows_is_refused(server):
    """A page left open while the list is rebuilt shows old values; its answer would be
    stamped with values the owner never saw."""
    _, folder, url = server
    shown = {"City's data": "9 ft", "Laser scan": "12 ft"}
    status, body = _post(url, {"id": "a", "answer": "Laser scan", "values": shown}, origin=url)
    assert status == 409
    assert "reload" in body["error"].lower()
    assert not (folder / "answers.json").exists()


def test_an_answer_to_the_values_the_list_shows_is_saved(server):
    _, folder, url = server
    status, _ = _post(url, {"id": "a", "answer": "Laser scan",
                            "values": REVIEW["items"][0]["values"]}, origin=url)
    assert status == 200
    assert json.loads((folder / "answers.json").read_text())["a"]["answer"] == "Laser scan"
