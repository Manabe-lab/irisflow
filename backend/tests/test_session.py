"""Multi-user server mode: every browser session is separate (state, files, progress)."""

from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from cytowb import session
from cytowb.api import create_app
from synth import write_fcs


def _server(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    write_fcs(shared / "lab.fcs", 3000, seed=1)
    secret = tmp_path / "secret"
    secret.mkdir()
    write_fcs(secret / "private.fcs", 1000, seed=2)
    multi = session.MultiUser(lambda sess: create_app(sess=sess), root=tmp_path / "users", shared=[shared])
    return multi, shared, secret


def test_sessions_are_separate(tmp_path):
    multi, shared, secret = _server(tmp_path)
    a, b = TestClient(multi), TestClient(multi)
    assert a.get("/api/state").json()["samples"] == []
    sid_a, sid_b = a.cookies[session.COOKIE], (b.get("/api/state"), b.cookies[session.COOKIE])[1]
    assert sid_a != sid_b and (multi.root / sid_a / "uploads").is_dir()
    caps = a.get("/api/capabilities").json()
    assert caps["multiuser"] and [r["writable"] for r in caps["roots"]] == [True, False]

    # A opens the shared file and draws a gate; B sees nothing of it
    r = a.post("/api/samples", json={"path": str(shared / "lab.fcs")})
    assert r.status_code == 200, r.text
    sa = r.json()["added"][0]["id"]
    assert len(a.get("/api/state").json()["samples"]) == 1 and b.get("/api/state").json()["samples"] == []
    assert b.get(f"/api/samples/{sa}/hist", params={"x": "FSC-A"}).status_code == 404

    # files: the own folder and the shared folder only
    assert a.post("/api/samples", json={"path": str(secret / "private.fcs")}).status_code == 403
    assert a.get("/api/fs", params={"dir": str(secret)}).status_code == 403
    assert a.get("/api/fs", params={"dir": str(multi.root / sid_b)}).status_code == 403  # another user's folder
    home = a.get("/api/fs").json()
    assert home["dir"] == str(multi.root / sid_a) and home["parent"] == home["dir"] and home["writable"]
    top = a.get("/api/fs", params={"dir": str(shared)}).json()
    assert top["files"] == ["lab.fcs"] and top["parent"] == str(shared) and not top["writable"]
    assert a.post("/api/workspace/save", json={"path": str(shared / "x.cwb")}).status_code == 403
    assert a.post("/api/workspace/save", json={"path": "~/mine.cwb"}).status_code == 200
    assert (multi.root / sid_a / "mine.cwb").is_file()
    # a workspace file that points outside is opened without those samples
    doc = (multi.root / sid_a / "mine.cwb").read_text().replace("shared/lab.fcs", "secret/private.fcs")  # absolute and relative
    (multi.root / sid_b / "evil.cwb").write_text(doc)
    r = b.post("/api/workspace/load", json={"path": "~/evil.cwb"})
    assert r.status_code == 200 and r.json()["samples"] == [] and r.json()["missing"]

    # upload: stored in the session's folder, usable at once, invisible to the other session
    data = (shared / "lab.fcs").read_bytes()
    r = b.put("/api/upload", params={"name": "../../my file.fcs"}, content=data)
    assert r.status_code == 200, r.text
    up = Path(r.json()["path"])
    assert up.parent == multi.root / sid_b / "uploads" and up.read_bytes() == data
    assert b.put("/api/upload", params={"name": "my file.fcs"}, content=data).json()["existing"]
    assert b.put("/api/upload", params={"name": "x.exe"}, content=b"x").status_code == 400
    assert b.post("/api/samples", json={"path": str(up)}).status_code == 200
    assert a.post("/api/samples", json={"path": str(up)}).status_code == 403

    # derived files go to the user's own folder, never next to the shared data
    r = a.post("/api/derive/concatenate", json={"items": [{"sample_id": sa, "gate_id": None}], "name": "m", "max_per_sample": 500, "seed": 0, "keywords": []})
    assert r.status_code == 200, r.text
    made = [s["path"] for s in r.json()["samples"] if s["id"] == r.json()["sample_id"]][0]
    assert Path(made).parent == multi.root / sid_a / "derived" and sorted(p.name for p in shared.iterdir()) == ["lab.fcs"]


def test_session_comes_back_after_restart(tmp_path):
    multi, shared, _ = _server(tmp_path)
    a = TestClient(multi)
    sid = a.post("/api/samples", json={"path": str(shared / "lab.fcs")}).json()["added"][0]["id"]
    cookie = a.cookies[session.COOKIE]
    assert (tmp_path / "users" / cookie / "workspace.autosave.cwb").is_file()  # saved by opening the sample alone
    # a new server process: the cookie leads back to the same folder and its automatic save
    multi2 = session.MultiUser(lambda sess: create_app(sess=sess), root=tmp_path / "users", shared=[shared])
    again = TestClient(multi2, cookies={session.COOKIE: cookie})
    st = again.get("/api/state").json()
    assert [s["name"] for s in st["samples"]] == ["lab.fcs"] and session.COOKIE not in again.get("/api/state").headers.get("set-cookie", "")
    # closing the sample is remembered too
    assert again.delete(f"/api/samples/{sid}").status_code == 200
    multi3 = session.MultiUser(lambda sess: create_app(sess=sess), root=tmp_path / "users", shared=[shared])
    assert TestClient(multi3, cookies={session.COOKIE: cookie}).get("/api/state").json()["samples"] == []
    # an unknown or malformed cookie gets a fresh, empty session instead of somebody's folder
    other = TestClient(multi2, cookies={session.COOKIE: "../" + cookie})
    assert other.get("/api/state").json()["samples"] == []
    forged = TestClient(multi2, cookies={session.COOKIE: "0" * 32})
    assert forged.get("/api/state").json()["samples"] == [] and not (multi2.root / ("0" * 32)).exists()


def test_single_user_mode(tmp_path, fcs_path, monkeypatch):
    from cytowb.engine import Engine

    client = TestClient(create_app(Engine(cache_dir=tmp_path)))
    caps = client.get("/api/capabilities").json()
    assert caps["multiuser"] is False and caps["roots"] == []
    # a dropped file is copied into the upload folder (the browser cannot pass its path)
    monkeypatch.setenv("CYTOWB_UPLOAD_DIR", str(tmp_path / "up"))
    r = client.put("/api/upload", params={"name": "a.fcs"}, content=fcs_path.read_bytes())
    assert r.status_code == 200 and Path(r.json()["path"]) == tmp_path / "up" / "a.fcs"
    assert client.post("/api/samples", json={"path": r.json()["path"]}).status_code == 200
    # an ordinary ZIP of data files: unpacked beside it, event files added, others reported
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("run1/b.fcs", fcs_path.read_bytes())
        z.writestr("run1/statistics.csv", "name,value\nabc,def\n")
        z.writestr("../evil.fcs", fcs_path.read_bytes())
        z.writestr("notes.txt", "x")
    up = client.put("/api/upload", params={"name": "plate 1.zip"}, content=buf.getvalue()).json()["path"]
    j = client.post("/api/workspace/bundle/open", json={"path": up}).json()
    assert j["bundle"] is False and len(j["added"]) == 2 and [s["name"] for s in j["skipped"]] == ["statistics.csv"]
    assert sorted(p.name for p in Path(j["folder"]).iterdir()) == ["b.fcs", "evil.fcs", "statistics.csv"] and not (tmp_path / "evil.fcs").exists()
    assert sorted(s["group"] for s in j["samples"] if s["id"] in j["added"]) == ["plate 1", "run1"]  # sub-folder name, else the ZIP name
    assert client.post("/api/samples", json={"path": str(fcs_path)}).status_code == 200
    listing = client.get("/api/fs", params={"dir": str(tmp_path)}).json()
    assert "roots" not in listing and listing["upload_dir"] == str(tmp_path / "up")


def accounts_server(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir(exist_ok=True)
    return session.MultiUser(lambda sess: create_app(sess=sess), root=tmp_path / "users", shared=[shared], accounts=True)


def test_accounts_register_login_and_separate_folders(tmp_path, fcs_path):
    multi = accounts_server(tmp_path)
    a, b, visitor = TestClient(multi), TestClient(multi), TestClient(multi)
    # nobody is logged in: the API is closed, the registration is open
    assert visitor.get("/api/state").status_code == 401 and visitor.get("/api/auth/me").json() == {
        "enabled": True, "user": None, "admin": False, "must_change": False, "min_password": 8}
    for bad in ({"name": "a b", "password": "longenough"}, {"name": "alice", "password": "short"}):
        assert visitor.post("/api/auth/register", json=bad).status_code == 400
    r = a.post("/api/auth/register", json={"name": "Alice", "password": "alice-secret"})
    assert r.status_code == 200 and r.json()["user"] == "Alice" and r.json()["admin"] is True  # the first user administers
    assert session.AUTH_COOKIE in a.cookies and "httponly" in r.headers["set-cookie"].lower()
    assert b.post("/api/auth/register", json={"name": "alice", "password": "another-one"}).status_code == 409  # same name, other case
    r = b.post("/api/auth/register", json={"name": "ボブ", "password": "bob-secret-1"})
    assert r.status_code == 200 and r.json()["admin"] is False
    # each has a folder of their own, named after them; neither sees the other's files or samples
    root = tmp_path / "users"
    assert (root / "users" / "Alice" / "uploads").is_dir() or a.get("/api/state").status_code == 200
    assert a.get("/api/state").json()["samples"] == [] and (root / "users" / "Alice" / "uploads").is_dir()
    up = a.put("/api/upload?name=mine.fcs", content=fcs_path.read_bytes())
    assert up.status_code == 200 and up.json()["path"].startswith(str(root / "users" / "Alice"))
    assert a.post("/api/samples", json={"path": up.json()["path"]}).status_code == 200
    assert len(a.get("/api/state").json()["samples"]) == 1 and b.get("/api/state").json()["samples"] == []
    assert b.post("/api/samples", json={"path": up.json()["path"]}).status_code == 403
    assert b.get("/api/fs", params={"dir": str(root / "users" / "Alice")}).status_code == 403
    # the account files cannot be reached through the app
    for client in (a, b):
        assert client.get("/api/fs", params={"dir": str(root / ".accounts")}).status_code == 403
        assert client.post("/api/workspace/load", json={"path": str(root / ".accounts" / "users.json")}).status_code == 403
    stored = (root / ".accounts" / "users.json").read_text()
    assert "alice-secret" not in stored and "bob-secret-1" not in stored
    # another browser of the same user: the same workspace; logout closes this browser only
    a2 = TestClient(multi)
    assert a2.post("/api/auth/login", json={"name": "ALICE", "password": "alice-secret"}).json()["user"] == "Alice"
    assert len(a2.get("/api/state").json()["samples"]) == 1
    assert a2.post("/api/auth/logout").status_code == 200 and a2.get("/api/state").status_code == 401
    assert a.get("/api/state").status_code == 200
    # a restart of the server keeps the logins and the folders
    again = TestClient(accounts_server(tmp_path), cookies={session.AUTH_COOKIE: a.cookies[session.AUTH_COOKIE]})
    assert again.get("/api/auth/me").json()["user"] == "Alice" and again.get("/api/state").status_code == 200


def test_accounts_passwords(tmp_path, monkeypatch):
    multi = accounts_server(tmp_path)
    admin, user = TestClient(multi), TestClient(multi)
    admin.post("/api/auth/register", json={"name": "admin", "password": "admin-secret"})
    user.post("/api/auth/register", json={"name": "carol", "password": "carol-secret"})
    # wrong passwords: refused, and after five in a row the name has to wait, even with the right one
    other = TestClient(multi)
    for _ in range(session.FAILED_LOGINS):
        assert other.post("/api/auth/login", json={"name": "carol", "password": "wrong-guess"}).status_code == 401
    assert other.post("/api/auth/login", json={"name": "carol", "password": "carol-secret"}).status_code == 429
    multi.accounts.failed.clear()
    assert other.post("/api/auth/login", json={"name": "nobody", "password": "whatever-1"}).status_code == 401
    # the user changes the password: the old one is needed, the new one works
    assert user.post("/api/auth/password", json={"old": "nope-nope", "new": "carol-second"}).status_code == 401
    multi.accounts.failed.clear()
    assert user.post("/api/auth/password", json={"old": "carol-secret", "new": "short"}).status_code == 400
    assert user.post("/api/auth/password", json={"old": "carol-secret", "new": "carol-second"}).status_code == 200
    assert other.post("/api/auth/login", json={"name": "carol", "password": "carol-second"}).status_code == 200
    # forgotten: only an administrator resets; the temporary password logs in once more and has to be changed
    assert user.post("/api/auth/reset", json={"name": "admin"}).status_code == 403 and user.get("/api/auth/users").status_code == 403
    assert [u["name"] for u in admin.get("/api/auth/users").json()["users"]] == ["admin", "carol"]
    assert admin.post("/api/auth/reset", json={"name": "dave"}).status_code == 404
    temp = admin.post("/api/auth/reset", json={"name": "carol"}).json()["password"]
    assert user.get("/api/state").status_code == 401  # every login of that user ended
    assert other.post("/api/auth/login", json={"name": "carol", "password": "carol-second"}).status_code == 401
    multi.accounts.failed.clear()
    r = user.post("/api/auth/login", json={"name": "carol", "password": temp})
    assert r.status_code == 200 and r.json()["must_change"] is True
    assert user.post("/api/auth/password", json={"old": temp, "new": "carol-third!"}).json()["must_change"] is False
    # administrators can also be named by the server's configuration
    monkeypatch.setenv("CYTOWB_ADMINS", "Carol")
    assert user.get("/api/auth/me").json()["admin"] is True
    # from the server's shell
    monkeypatch.setenv("CYTOWB_USER_ROOT", str(tmp_path / "users"))
    monkeypatch.setattr("sys.argv", ["cytowb", "--reset-password", "admin"])
    from cytowb import app as app_module

    app_module.main()
    assert admin.get("/api/state").status_code == 401 and multi.accounts.get("admin")["must_change"] is True


def test_accounts_take_over_the_folder_of_the_old_session(tmp_path, fcs_path):
    """A browser that used the server before there were accounts keeps its folder: it becomes the user's."""
    old = session.MultiUser(lambda sess: create_app(sess=sess), root=tmp_path / "users", shared=[])
    before = TestClient(old)
    up = before.put("/api/upload?name=old.fcs", content=fcs_path.read_bytes())
    before.post("/api/samples", json={"path": up.json()["path"]})
    sid = before.cookies[session.COOKIE]
    multi = accounts_server(tmp_path)
    c = TestClient(multi, cookies={session.COOKIE: sid})
    assert c.get("/api/state").status_code == 401  # the old cookie alone opens nothing any more
    assert c.post("/api/auth/register", json={"name": "erin", "password": "erin-secret"}).status_code == 200
    assert multi.accounts.get("erin")["folder"] == sid
    assert [s["name"] for s in c.get("/api/state").json()["samples"]] == ["old.fcs"]  # the automatic save of that session
    # the same old cookie in another registration does not get the folder a second time
    d = TestClient(multi, cookies={session.COOKIE: sid})
    d.post("/api/auth/register", json={"name": "frank", "password": "frank-secret"})
    assert multi.accounts.get("frank")["folder"] == "users/frank" and d.get("/api/state").json()["samples"] == []


def test_reserved_names_cannot_be_registered(tmp_path, monkeypatch):
    """"lab" is the lab's shared account, not a person: nobody can register it, in any spelling of upper and lower case."""
    multi = accounts_server(tmp_path)
    client = TestClient(multi)
    for name in ("lab", "Lab", "LAB", " lab "):
        r = client.post("/api/auth/register", json={"name": name, "password": "long-enough-1"})
        assert r.status_code == 409 and "lab" in r.json()["detail"].lower(), (name, r.text)
    assert multi.accounts.users() == [] and client.get("/api/auth/me").json()["user"] is None
    # nothing is registered, so the name cannot log in either; names that only contain it are fine
    assert client.post("/api/auth/login", json={"name": "lab", "password": "long-enough-1"}).status_code == 401
    assert client.post("/api/auth/register", json={"name": "labmate", "password": "long-enough-1"}).status_code == 200
    # more names can be reserved by whoever runs the server
    monkeypatch.setenv("CYTOWB_RESERVED_NAMES", "guest, Test")
    other = TestClient(multi)
    assert other.post("/api/auth/register", json={"name": "GUEST", "password": "long-enough-1"}).status_code == 409
    assert other.post("/api/auth/register", json={"name": "test", "password": "long-enough-1"}).status_code == 409
    assert other.post("/api/auth/register", json={"name": "lab", "password": "long-enough-1"}).status_code == 409
    assert [u["name"] for u in multi.accounts.users()] == ["labmate"]
