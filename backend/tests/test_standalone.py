"""The standalone version: the downloads a server offers, the page's keep-alive, and the launcher's check for a running copy."""

import hashlib
import importlib
import socket

import pytest
from fastapi.testclient import TestClient

from cytowb import api as api_mod
from cytowb import app as launcher
from cytowb.engine import Engine


def test_no_downloads_unless_configured(tmp_path):
    client = TestClient(api_mod.create_app(Engine(cache_dir=tmp_path)))
    caps = client.get("/api/capabilities").json()
    assert caps["downloads"] is False and caps["idle_exit"] is False and caps["version"].count(".") == 2
    assert client.get("/api/downloads").json() == {"files": []}
    assert client.get("/api/downloads/anything.exe").status_code == 404
    assert client.get("/api/ping").json() == {"ok": True}


def test_downloads_are_listed_and_served(tmp_path, monkeypatch):
    folder = tmp_path / "downloads"
    folder.mkdir()
    content = {"IrisFlow-0.1.0-setup.exe": b"installer" * 100, "IrisFlow-0.1.0-portable.zip": b"portable", "IrisFlow-0.1.0-macos-arm64.zip": b"mac app",
               ".hidden": b"x"}
    for name, data in content.items():
        (folder / name).write_bytes(data)
    (folder / "sub").mkdir()
    (tmp_path / "secret.txt").write_text("not for download")
    monkeypatch.setenv("CYTOWB_DOWNLOADS", str(folder))
    mod = importlib.reload(api_mod)
    try:
        client = TestClient(mod.create_app(Engine(cache_dir=tmp_path)))
        assert client.get("/api/capabilities").json()["downloads"] is True
        files = client.get("/api/downloads").json()["files"]
        assert [(f["name"], f["platform"], f["kind"]) for f in files] == [
            ("IrisFlow-0.1.0-macos-arm64.zip", "macos", "app"), ("IrisFlow-0.1.0-setup.exe", "windows", "installer"), ("IrisFlow-0.1.0-portable.zip", "windows", "portable")]
        for f in files:
            assert f["size"] == len(content[f["name"]]) and f["sha256"] == hashlib.sha256(content[f["name"]]).hexdigest()
            r = client.get(f"/api/downloads/{f['name']}")
            assert r.status_code == 200 and r.content == content[f["name"]] and f["name"] in r.headers["content-disposition"]
        # only the listed files: nothing hidden, no folder, nothing outside
        for name in (".hidden", "sub", "..%2Fsecret.txt", "%2E%2E%2Fsecret.txt", "missing.exe"):
            assert client.get(f"/api/downloads/{name}").status_code == 404
    finally:
        monkeypatch.delenv("CYTOWB_DOWNLOADS")
        importlib.reload(api_mod)


def test_launcher_tells_a_running_copy_from_a_free_or_foreign_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    assert launcher._running(free) is False
    with socket.socket() as s:  # something that is not IrisFlow listens
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        s.settimeout(0.1)
        assert launcher._running(s.getsockname()[1]) is None
