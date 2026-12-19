"""Multi-user server mode: every user gets a fully separate workspace.

    CYTOWB_MULTIUSER=1                  turn it on (python -m cytowb.app --serve)
    CYTOWB_USER_ROOT=~/irisflow_data    one folder per user below it
    CYTOWB_SHARED_DIRS=/a:/b            folders every user may read (never written to)
    CYTOWB_AUTH=0                       no accounts: a browser is recognised by a random cookie (the first design)
    CYTOWB_ADMINS=name1,name2           users who may reset other users' passwords (besides the first one registered)

Users register a name and a password and log in (Accounts). Nobody sees another user's files or analysis. A user
who forgot the password asks an administrator, who issues a temporary one (the user has to change it at the next
login); `python -m cytowb.app --reset-password NAME` does the same from the server's shell.
Passwords are never stored: only scrypt(password, random salt) from Python's hashlib; login tokens are kept as
their SHA-256. The files are in <root>/.accounts/, which no user can read through the app.

Each user owns an Engine (samples, gates, history), a lock, its progress state, and a folder holding

    uploads/    files sent from the user's own computer
    derived/    files this app writes (merged samples, corrected samples, added parameters)
    config/     compensation presets
    workspace.autosave.cwb   the automatic save, loaded again when the session comes back

A session may read its own folder and the shared folders, and write to its own folder only.
Outside server mode there is no session and nothing here applies.
"""

from __future__ import annotations

import os
import re
import secrets
import threading
import time
from contextvars import ContextVar
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .lang import COOKIE as LANG_COOKIE
from .lang import LangMiddleware, tr

COOKIE = "irisflow_sid"  # without accounts: the browser's session. With accounts: only read, to hand an old folder over
AUTH_COOKIE = "irisflow_auth"  # the login token
TOKEN_DAYS = 30
MIN_PASSWORD = 8
FAILED_LOGINS, LOCK_SECONDS = 5, 60.0  # after this many wrong passwords in a row, the name waits this long
_NAME = re.compile(r"^[^\W_][\w.\-]{0,31}$")  # letters and digits of any script, then also _ . -; 1 to 32 characters
_SID = re.compile(r"^[0-9a-f]{32}$")
# Names nobody can register (compared without regard to case). "lab" is the shared account of the lab (the one the
# public address asks for before IrisFlow's own login): a personal account of that name would be mistaken for it.
# More can be added with CYTOWB_RESERVED_NAMES=name1,name2.
RESERVED_NAMES = {"lab"}


def reserved_names() -> set[str]:
    return {n.casefold() for n in RESERVED_NAMES} | {n.strip().casefold() for n in os.environ.get("CYTOWB_RESERVED_NAMES", "").split(",") if n.strip()}
IDLE_HOURS = 12.0  # an unused session is dropped from memory (its files and automatic save stay)


class Session:
    def __init__(self, sid: str, root: Path, shared: list[Path]):
        self.id, self.root, self.shared = sid, root, shared
        self.progress: dict = {}
        for sub in ("uploads", "derived", "config"):
            (root / sub).mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _inside(path: Path, base: Path) -> bool:
        return path == base or base in path.parents

    def resolve(self, path: str) -> Path:
        """Absolute path of what the user typed: "~" is the session's own folder."""
        if path == "~" or path.startswith("~/"):
            return (self.root / path[2:]).resolve()
        return Path(path).resolve()

    def can_write(self, path: str | os.PathLike) -> bool:
        return self._inside(Path(path).resolve(), self.root)

    def can_read(self, path: str | os.PathLike) -> bool:
        p = Path(path).resolve()
        return self._inside(p, self.root) or any(self._inside(p, s) for s in self.shared)

    def roots(self) -> list[dict]:
        return [{"name": "自分のフォルダ", "path": str(self.root), "writable": True},
                *({"name": f"共有: {s.name or s}", "path": str(s), "writable": False} for s in self.shared)]


class AuthError(Exception):
    """What went wrong, in words for the user; `status` is the HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Accounts:
    """Names, password hashes and login tokens, in <root>/.accounts/ (users.json, tokens.json)."""

    def __init__(self, root: Path):
        self.root = root
        self.dir = root / ".accounts"
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.lock = threading.RLock()
        self.failed: dict[str, list] = {}  # name -> [wrong passwords in a row, time of the last one]

    # --- files -------------------------------------------------------------
    def _read(self, name: str) -> dict:
        import json

        try:
            return json.loads((self.dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, name: str, data: dict) -> None:
        import json

        tmp = self.dir / f"{name}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.dir / name)

    # --- passwords ---------------------------------------------------------
    @staticmethod
    def _hash(password: str, salt: bytes) -> str:
        import hashlib

        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()

    def _set(self, user: dict, password: str, must_change: bool) -> None:
        if len(password) < MIN_PASSWORD:
            raise AuthError(tr(f"パスワードは {MIN_PASSWORD} 文字以上にしてください", f"The password must be at least {MIN_PASSWORD} characters long"))
        salt = secrets.token_bytes(16)
        user.update(salt=salt.hex(), hash=self._hash(password, salt), must_change=must_change, changed=time.time())

    def _matches(self, user: dict, password: str) -> bool:
        import hmac

        return hmac.compare_digest(self._hash(password, bytes.fromhex(user["salt"])), user["hash"])

    # --- users -------------------------------------------------------------
    def users(self) -> list[dict]:
        admins = self._admins()
        with self.lock:
            return [{"name": u["name"], "admin": u.get("admin", False) or u["name"].casefold() in admins, "created": u.get("created"),
                     "must_change": u.get("must_change", False)} for u in self._read("users.json").values()]

    @staticmethod
    def _admins() -> set[str]:
        return {n.strip().casefold() for n in os.environ.get("CYTOWB_ADMINS", "").split(",") if n.strip()}

    def get(self, name: str) -> dict | None:
        with self.lock:
            u = self._read("users.json").get(name.casefold())
        if u is not None:
            u = {**u, "admin": u.get("admin", False) or u["name"].casefold() in self._admins()}
        return u

    def register(self, name: str, password: str, legacy: str | None = None) -> dict:
        """A new user. `legacy`: the folder of the browser's session from before there were accounts; it becomes
        the user's folder when nobody has taken it (the workspace kept there names files by their full path, so
        the folder stays where it is)."""
        name = name.strip()
        if not _NAME.match(name):
            raise AuthError(tr("名前は 1〜32 文字で、文字・数字・「_」「.」「-」が使えます(空白や記号は使えません。先頭は文字か数字)", "The name must be 1 to 32 characters of letters, digits, \"_\", \".\" and \"-\" (no spaces or other symbols; it must start with a letter or digit)"))
        if name.casefold() in reserved_names():
            raise AuthError(tr(f"「{name}」という名前は登録できません。別の名前にしてください", f"The name \"{name}\" cannot be registered. Choose another one"), 409)
        with self.lock:
            users = self._read("users.json")
            if name.casefold() in users:
                raise AuthError(tr("この名前はすでに使われています", "This name is already taken"), 409)
            folder = f"users/{name}"
            if legacy and _SID.match(legacy) and (self.root / legacy).is_dir() and all(u.get("folder") != legacy for u in users.values()):
                folder = legacy
            user = {"name": name, "folder": folder, "admin": not users, "created": time.time()}
            self._set(user, password, False)
            users[name.casefold()] = user
            self._write("users.json", users)
        return self.get(name)

    def check(self, name: str, password: str) -> dict:
        """The user, when the password is right."""
        key, now = name.strip().casefold(), time.time()
        with self.lock:
            count, last = self.failed.get(key, [0, 0.0])
            if count >= FAILED_LOGINS and now - last < LOCK_SECONDS:
                raise AuthError(tr(f"パスワードの間違いが続いたため、あと {int(LOCK_SECONDS - (now - last)) + 1} 秒待ってください", f"Too many wrong passwords: wait {int(LOCK_SECONDS - (now - last)) + 1} more seconds"), 429)
            user = self._read("users.json").get(key)
            if user is None or not self._matches(user, password):
                self.failed[key] = [count + 1 if now - last < LOCK_SECONDS or count < FAILED_LOGINS else 1, now]
                raise AuthError(tr("名前かパスワードが違います", "Wrong name or password"), 401)
            self.failed.pop(key, None)
        return self.get(name)

    def change(self, name: str, old: str, new: str) -> None:
        self.check(name, old)
        with self.lock:
            users = self._read("users.json")
            self._set(users[name.casefold()], new, False)
            self._write("users.json", users)

    def reset(self, name: str) -> str:
        """A temporary password for a user who forgot theirs; every login of that user ends, and the user has to
        choose a new password at the next login."""
        temp = secrets.token_urlsafe(9)
        with self.lock:
            users = self._read("users.json")
            if name.casefold() not in users:
                raise AuthError(tr("この名前の利用者はいません", "There is no user with this name"), 404)
            self._set(users[name.casefold()], temp, True)
            self._write("users.json", users)
            self._write("tokens.json", {k: v for k, v in self._read("tokens.json").items() if v["name"] != name.casefold()})
            self.failed.pop(name.casefold(), None)
        return temp

    # --- login tokens ------------------------------------------------------
    @staticmethod
    def _digest(token: str) -> str:
        import hashlib

        return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()

    def issue(self, name: str) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = time.time()
            tokens = {k: v for k, v in self._read("tokens.json").items() if v["expires"] > now}
            tokens[self._digest(token)] = {"name": name.casefold(), "expires": now + TOKEN_DAYS * 86400}
            self._write("tokens.json", tokens)
        return token

    def user_of(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self.lock:
            rec = self._read("tokens.json").get(self._digest(token))
        if rec is None or rec["expires"] <= time.time():
            return None
        return self.get(rec["name"])

    def revoke(self, token: str | None) -> None:
        if not token:
            return
        with self.lock:
            tokens = self._read("tokens.json")
            if tokens.pop(self._digest(token), None) is not None:
                self._write("tokens.json", tokens)


CURRENT: ContextVar[Session | None] = ContextVar("cytowb_session", default=None)


def current() -> Session | None:
    return CURRENT.get()


def enabled() -> bool:
    return os.environ.get("CYTOWB_MULTIUSER", "").strip() not in ("", "0", "false", "no")


class MultiUser:
    """ASGI application that gives every user (without accounts: every browser session) its own application instance."""

    def __init__(self, factory, root: Path | None = None, shared: list[Path] | None = None, idle_hours: float = IDLE_HOURS,
                 accounts: bool = False):
        self.factory = factory  # (Session) -> ASGI app
        self.root = (root or Path(os.path.expanduser(os.environ.get("CYTOWB_USER_ROOT", "~/irisflow_data")))).resolve()
        if shared is None:
            shared = [Path(os.path.expanduser(p)) for p in os.environ.get("CYTOWB_SHARED_DIRS", "").split(os.pathsep) if p.strip()]
        self.shared = [p.resolve() for p in shared]
        self.root.mkdir(parents=True, exist_ok=True)
        self.idle = idle_hours * 3600.0
        self.sessions: dict[str, list] = {}  # session id or user's folder -> [app, Session, last used]
        self.lock = threading.Lock()
        self.accounts = Accounts(self.root) if accounts else None
        self.auth = _auth_app(self.accounts) if accounts else None
        self.public = None  # the screen for a visitor who is not logged in (the same files, no API)

    def _entry(self, sid: str | None, folder: str | None = None) -> tuple[list, bool]:
        """The session of this cookie value (a new one when the value is missing or unknown), or with accounts
        the session of the user whose folder is given."""
        now = time.time()
        with self.lock:
            for key in [k for k, e in self.sessions.items() if now - e[2] > self.idle]:
                del self.sessions[key]
            fresh = False
            if folder is None:
                fresh = not (sid and _SID.match(sid) and (sid in self.sessions or (self.root / sid).is_dir()))
                if fresh:
                    sid = secrets.token_hex(16)
                key, where = sid, self.root / sid
            else:
                key, where = folder, self.root / folder
            entry = self.sessions.get(key)
            if entry is None:
                sess = Session(sid or key, where, self.shared)
                token = CURRENT.set(sess)
                try:
                    entry = self.sessions[key] = [self.factory(sess), sess, now]
                finally:
                    CURRENT.reset(token)
            entry[2] = now
            return entry, fresh

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        headers = dict(scope.get("headers") or [])
        cookies = {}
        for part in headers.get(b"cookie", b"").decode("latin-1").split(";"):
            name, _, value = part.strip().partition("=")
            cookies[name] = value
        if self.accounts is not None:
            path = scope.get("path", "")
            if path.startswith("/api/auth/"):
                await self.auth(scope, receive, send)
                return
            user = self.accounts.user_of(cookies.get(AUTH_COOKIE))
            if user is None:
                if path.startswith("/api/"):
                    body = ('{"detail":"Login required"}' if cookies.get(LANG_COOKIE) == "en" else '{"detail":"ログインが必要です"}').encode()
                    await send({"type": "http.response.start", "status": 401,
                                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                    await send({"type": "http.response.body", "body": body})
                    return
                if self.public is None:
                    from starlette.staticfiles import StaticFiles

                    from .api import STATIC_DIR

                    self.public = StaticFiles(directory=STATIC_DIR, html=True)
                await self.public(scope, receive, send)
                return
            entry, _ = self._entry(user["name"], user["folder"])
            token = CURRENT.set(entry[1])
            try:
                await entry[0](scope, receive, send)
            finally:
                CURRENT.reset(token)
            return
        sid = cookies.get(COOKIE)
        entry, fresh = self._entry(sid)
        app, sess = entry[0], entry[1]
        secure = headers.get(b"x-forwarded-proto", b"").decode() == "https" or scope.get("scheme") == "https"

        async def send_with_cookie(message):
            if fresh and message["type"] == "http.response.start":
                cookie = f"{COOKIE}={sess.id}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax" + ("; Secure" if secure else "")
                message = {**message, "headers": [*message.get("headers", []), (b"set-cookie", cookie.encode())]}
            await send(message)

        token = CURRENT.set(sess)
        try:
            await app(scope, receive, send_with_cookie)
        finally:
            CURRENT.reset(token)


class Credentials(BaseModel):
    name: str
    password: str


class Change(BaseModel):
    old: str
    new: str


class Name(BaseModel):
    name: str


def _auth_app(accounts: Accounts):
    """Registration, login, logout, password change and (administrators) password reset: /api/auth/..."""
    app = FastAPI()
    app.add_middleware(LangMiddleware)  # the language of the messages (cookie irisflow_lang)

    @app.exception_handler(AuthError)
    async def failed(_: Request, e: AuthError):
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    def me(user: dict | None) -> dict:
        return {"enabled": True, "user": user["name"] if user else None, "admin": bool(user and user.get("admin")),
                "must_change": bool(user and user.get("must_change")), "min_password": MIN_PASSWORD}

    def logged_in(request: Request) -> dict:
        user = accounts.user_of(request.cookies.get(AUTH_COOKIE))
        if user is None:
            raise AuthError(tr("ログインが必要です", "Login required"), 401)
        return user

    def start(request: Request, response: Response, user: dict) -> dict:
        secure = request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
        response.set_cookie(AUTH_COOKIE, accounts.issue(user["name"]), max_age=TOKEN_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/")
        return me(user)

    @app.get("/api/auth/me")
    def who(request: Request):
        return me(accounts.user_of(request.cookies.get(AUTH_COOKIE)))

    @app.post("/api/auth/register")
    def register(body: Credentials, request: Request, response: Response):
        return start(request, response, accounts.register(body.name, body.password, legacy=request.cookies.get(COOKIE)))

    @app.post("/api/auth/login")
    def login(body: Credentials, request: Request, response: Response):
        return start(request, response, accounts.check(body.name, body.password))

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        accounts.revoke(request.cookies.get(AUTH_COOKIE))
        response.delete_cookie(AUTH_COOKIE, path="/")
        return me(None)

    @app.post("/api/auth/password")
    def password(body: Change, request: Request):
        user = logged_in(request)
        accounts.change(user["name"], body.old, body.new)
        return me(accounts.get(user["name"]))

    @app.get("/api/auth/users")
    def users(request: Request):
        if not logged_in(request).get("admin"):
            raise AuthError(tr("管理者だけが使えます", "Only administrators can use this"), 403)
        return {"users": accounts.users()}

    @app.post("/api/auth/reset")
    def reset(body: Name, request: Request):
        """A temporary password for another user (administrators). It is shown once, to be passed on."""
        if not logged_in(request).get("admin"):
            raise AuthError(tr("管理者だけが使えます", "Only administrators can use this"), 403)
        return {"name": body.name, "password": accounts.reset(body.name)}

    return app
