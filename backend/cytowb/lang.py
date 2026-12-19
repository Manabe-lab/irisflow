"""The language of the texts the server writes for the user (error messages, warnings, notes, progress texts):
Japanese, the language the app is written in, or English.

The browser says which with the cookie "irisflow_lang" (set by the screen's language switch, frontend i18n.ts), so
that it also reaches downloads opened as links. A text is written in both languages where it is made:
tr("日本語", "English"), with f-strings on both sides when it holds values. Both sides are evaluated: no side
effects inside. Without a request (tests, scripts) the language is Japanese.
"""

from __future__ import annotations

from contextvars import ContextVar

COOKIE = "irisflow_lang"
_lang: ContextVar[str] = ContextVar("irisflow_lang", default="ja")


def current() -> str:
    return _lang.get()


def tr(ja, en):
    """The text in the language of the request."""
    return en if _lang.get() == "en" else ja


class LangMiddleware:
    """Sets the language for the request from the cookie (plain ASGI, so the value reaches the endpoint and the
    worker thread it runs in)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        lang = "ja"
        for name, value in scope.get("headers", []):
            if name == b"cookie":
                for part in value.decode("latin-1").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == COOKIE and v == "en":
                        lang = "en"
        token = _lang.set(lang)
        try:
            await self.app(scope, receive, send)
        finally:
            _lang.reset(token)
