import pytest
from fastapi.testclient import TestClient
from simasset_review.engine_view import checked_file, app_for


def test_only_declared_files_are_readable_and_seekable(tmp_path):
    video = tmp_path / "sample.mp4"
    video.write_bytes(b"0123456789")
    with TestClient(app_for({"media/sample.mp4": video})) as client:
        r = client.get("/media/sample.mp4", headers={"Range": "bytes=2-4"})
        assert r.status_code == 206 and r.content == b"234"
        assert client.post("/media/sample.mp4").status_code == 405
        assert client.get("/sample.mp4").status_code == 404
        assert client.get("/docs").status_code == 404


def test_no_references_outside_snapshot(tmp_path):
    root = tmp_path / "public"
    root.mkdir()
    secret = tmp_path / "unpublished"
    secret.write_text("private")
    (root / "alias").symlink_to(secret)
    with pytest.raises(ValueError):
        checked_file(root, "alias")
