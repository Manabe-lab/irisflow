"""Launcher: start the local engine and open the UI.

    python -m cytowb.app            # dedicated window if pywebview is installed, else browser
    python -m cytowb.app --browser  # always use the default browser
    python -m cytowb.app --serve --host 0.0.0.0 --port 8765   # server mode, no UI
    python -m cytowb.app --app      # the installed standalone version: one fixed port, the default browser;
                                    # a second start only opens the browser on the copy that is running
"""

from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser

import uvicorn

from . import session
from .api import create_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


APP_PORT = 8791  # the standalone version (--app)


def _running(port: int) -> bool | None:
    """True if Irisflow answers on the port, False if the port is free, None if another program uses it."""
    import json
    import urllib.request

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", port)) != 0:
            return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/capabilities", timeout=5) as r:
            return "multiuser" in json.load(r)
    except Exception:
        return None


def main() -> None:
    ap = argparse.ArgumentParser(prog="cytowb")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser", action="store_true", help="open in the default browser")
    ap.add_argument("--serve", action="store_true", help="server mode: do not open any UI")
    ap.add_argument("--app", action="store_true", help="standalone version: fixed port, default browser, one copy at a time")
    ap.add_argument("--reset-password", metavar="NAME", help="multi-user server: print a temporary password for this user and exit")
    ap.add_argument("--list-users", action="store_true", help="multi-user server: print the registered users and exit")
    args = ap.parse_args()
    if args.reset_password or args.list_users:  # for whoever runs the server; the folder is $CYTOWB_USER_ROOT
        import os
        from pathlib import Path

        accounts = session.Accounts(Path(os.path.expanduser(os.environ.get("CYTOWB_USER_ROOT", "~/irisflow_data"))).resolve())
        if args.list_users:
            for u in accounts.users():
                print(u["name"] + ("  (administrator)" if u["admin"] else "") + ("  (temporary password)" if u["must_change"] else ""))
        else:
            try:
                print(f"temporary password for {args.reset_password}: {accounts.reset(args.reset_password)}")
            except session.AuthError as e:
                raise SystemExit(str(e))
        return

    if args.app:
        args.browser = True
        args.port = args.port or APP_PORT
        state = _running(args.port)
        if state:
            url = f"http://127.0.0.1:{args.port}/"
            print(f"Irisflow はすでに起動しています / Irisflow is already running: {url}", flush=True)
            webbrowser.open(url)
            return
        if state is None:
            raise SystemExit(f"ポート {args.port} はほかのプログラムが使っています。--port で別の番号を指定してください。\n"
                             f"Port {args.port} is used by another program. Choose another one with --port.")
    port = args.port or _free_port()
    application = create_app
    if args.serve and session.enabled():  # every browser gets its own workspace and folder (see session.py)
        import os

        accounts = os.environ.get("CYTOWB_AUTH", "1").strip().lower() not in ("0", "false", "no")
        multi = session.MultiUser(lambda sess: create_app(sess=sess), accounts=accounts)
        print(f"multi-user mode ({'accounts with passwords' if accounts else 'no accounts, one folder per browser'}): user folders in {multi.root}, "
              f"shared (read-only): {[str(p) for p in multi.shared] or 'none'}", flush=True)
        application = lambda: multi  # noqa: E731
    config = uvicorn.Config(application(), host=args.host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    url = f"http://127.0.0.1:{port}/"

    if args.serve:
        print(f"Irisflow serving on http://{args.host}:{port}/", flush=True)
        server.run()
        return

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    window = None
    if not args.browser:
        try:
            import webview  # pywebview, optional

            window = webview.create_window("Irisflow", url, width=1440, height=900)
        except ImportError:
            window = None
    if window is not None:
        webview.start()
    else:
        print(f"Irisflow: {url}", flush=True)
        print("このウィンドウを閉じると Irisflow は終了します(Ctrl+C でも終了)。保存していない解析は失われます。", flush=True)
        print("Closing this window (or Ctrl+C) stops Irisflow. Work that was not saved is lost.", flush=True)
        webbrowser.open(url)
        try:
            while thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    server.should_exit = True


if __name__ == "__main__":
    main()
