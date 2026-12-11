"""The Search app's back end: what typed text opens, the recent searches, the reader's
tidying, and the model's prompts and answers (through couchboxd's assistant.complete)."""

import json

import pytest

from couchbox import settings
from couchbox.services import search


def test_typed_text_opens_an_address_or_a_google_search():
    assert search.address("example.org") == "https://example.org"
    assert search.address("http://192.168.1.20:8080/x") == "http://192.168.1.20:8080/x"
    assert search.address("localhost:8971") == "https://localhost:8971"
    u = search.address("how tall is the eiffel tower")
    assert u.startswith("https://www.google.com/search?") and "q=how+tall+is+the+eiffel+tower" in u
    assert search.address("e.g.").startswith("https://www.google.com/search?")
    assert search.query_of(u) == "how tall is the eiffel tower"
    assert search.query_of("https://example.org/search?q=x") == ""
    assert search.is_consent("https://consent.google.com/ml?continue=x")


def test_history_keeps_the_newest_once(tmp_path):
    h = search.History(tmp_path / "h.json")
    assert h.load() == []
    h.add("pizza dough")
    h.add("Eiffel  tower")
    assert h.add("PIZZA DOUGH") == ["PIZZA DOUGH", "Eiffel tower"]
    for i in range(20):
        h.add(f"q{i}")
    assert len(h.load()) == search.HISTORY_MAX and h.load()[0] == "q19"
    assert h.clear() == [] and h.load() == []


def test_reader_blocks_are_tidied():
    a = search.blocks(
        {
            "title": "  A   title ",
            "site": "example.org",
            "blocks": [
                {"k": "p", "t": "One  two[12]\nthree[citation needed]"},
                {"k": "p", "t": "One two three"},
                {"k": "x", "t": "odd kind"},
                {"k": "h", "t": ""},
                {"k": "pre", "t": "  code\n  here"},
            ],
        }
    )
    assert a["title"] == "A title"
    assert a["blocks"] == [{"k": "p", "t": "One two three"}, {"k": "p", "t": "odd kind"}, {"k": "pre", "t": "code\n  here"}]
    assert a["minutes"] == 1
    assert search.page_text(search.DEMO_ARTICLE).startswith("The Eiffel Tower is a wrought-iron")
    assert "## How tall is it?" in search.page_text(search.DEMO_ARTICLE)
    assert len(search.page_text(search.DEMO_ARTICLE, 100)) <= 102


def test_prompts_carry_the_page_or_the_results():
    m = search.summary_messages(search.DEMO_ARTICLE)
    assert m[0]["role"] == "system" and "330 metres" in m[1]["content"] and "bullet" in m[1]["content"]
    m = search.summary_messages(search.DEMO_ARTICLE, "when was it built?")
    assert "when was it built?" in m[1]["content"]
    m = search.answer_messages("eiffel tower height", search.DEMO_RESULTS)
    assert "[1] Eiffel Tower - Wikipedia" in m[1]["content"] and "Search: eiffel tower height" in m[1]["content"]


def test_answers_are_cleaned_for_the_tv():
    t = search.clean_answer("<think>hmm</think>\n## Summary\n- **Tall**: 330 m\n* Old")
    assert t == "Summary\n• Tall: 330 m\n• Old"


def test_ask_model_goes_through_couchboxd(monkeypatch):
    with pytest.raises(search.NoModel):
        search.ask_model([{"role": "user", "content": "hi"}])
    settings.update({"voice.llm.url": "http://llm.example/v1", "voice.llm.model": "m"})
    seen = {}

    def call(method, timeout=30, **params):
        seen.update(method=method, **params)
        return {"text": "**Yes.**"}

    from couchbox import ipc

    monkeypatch.setattr(ipc, "call", call)
    assert search.ask_model([{"role": "user", "content": "hi"}], max_tokens=50) == "Yes."
    assert seen["method"] == "assistant.complete" and seen["max_tokens"] == 50


class Resp:
    def __init__(self, status, body):
        self.status_code, self.body = status, body
        self.text = json.dumps(body)

    def json(self):
        return self.body


def test_assistant_complete_calls_the_model(monkeypatch):
    import requests

    from couchbox.daemon import api, api_assistant

    with pytest.raises(api.UserError):
        api_assistant.complete([{"role": "user", "content": "hi"}])
    settings.update({"voice.llm.url": "http://llm.example/v1/", "voice.llm.model": "m"})
    sent = {}

    def post(url, json=None, timeout=None, headers=None):
        sent.update(url=url, body=json)
        return Resp(200, {"choices": [{"message": {"content": "ready"}}]})

    monkeypatch.setattr(requests, "post", post)
    msgs = [{"role": "system", "content": "s"}, {"role": "tool", "content": "dropped"}, {"role": "user", "content": "hi"}]
    assert api_assistant.complete(msgs, max_tokens=99999) == {"text": "ready"}
    assert sent["url"] == "http://llm.example/v1/chat/completions"
    assert [m["role"] for m in sent["body"]["messages"]] == ["system", "user"]
    assert sent["body"]["max_tokens"] == 4000 and "tools" not in sent["body"]
    monkeypatch.setattr(requests, "post", lambda *a, **k: Resp(200, {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}))
    with pytest.raises(api.UserError, match="ran out of room"):
        api_assistant.complete([{"role": "user", "content": "hi"}])
    monkeypatch.setattr(requests, "post", lambda *a, **k: Resp(500, {}))
    with pytest.raises(api.UserError):
        api_assistant.complete([{"role": "user", "content": "hi"}])
    with pytest.raises(api.UserError):
        api_assistant.complete([{"role": "user", "content": "x" * 70000}])
    assert api.METHODS["assistant.complete"].write is True


# ------------------------------------------------------------------ On this TV isolation & QML behavior
def _load_search_bin():
    import importlib.machinery
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "bin/couchbox-search"
    loader = importlib.machinery.SourceFileLoader("couchbox_search_bin", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_search_backend_isolates_slow_and_failing_tv_providers(monkeypatch):
    import threading
    import time

    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtCore import Qt

    from couchbox import ontv

    mod = _load_search_bin()
    backend = mod.Backend(demo=False)
    assert backend.tv_pool is not backend.pool

    gate = threading.Event()
    got = {}
    done_ev = {k: threading.Event() for k in (1, 2, 3, 4, 5)}

    def fake_search(source, query, clients=None):
        if source == "dropout":
            gate.wait(timeout=5)
            return [ontv.item("dropout", "1", "Slow Show", "dropout:play:1")]
        if source == "jellyfin":
            return [ontv.item("jellyfin", "j1", "The Long Harbor", "jellyfin:0f3a9c2e8b7d4e10")]
        if source == "nebula":
            raise RuntimeError("upstream 503")
        if source == "twitch":
            raise ontv.NotSignedIn("Twitch: not signed in")
        return []

    monkeypatch.setattr(ontv, "search", fake_search)

    def on_reply(rid, payload):
        got[rid] = json.loads(payload)
        if rid in done_ev:
            done_ev[rid].set()

    backend.reply.connect(on_reply, Qt.DirectConnection)
    try:
        # Start a slow/hung provider plus fast, failing, and signed-out providers on tv_pool
        backend.call(1, "tv", json.dumps({"source": "dropout", "query": "harbor"}))
        backend.call(2, "tv", json.dumps({"source": "jellyfin", "query": "harbor"}))
        backend.call(3, "tv", json.dumps({"source": "nebula", "query": "harbor"}))
        backend.call(4, "tv", json.dumps({"source": "twitch", "query": "harbor"}))
        t0 = time.monotonic()
        backend.call(5, "address", json.dumps({"text": "the long harbor"}))

        assert done_ev[5].wait(timeout=1.5), "address was blocked by hung tv provider"
        assert time.monotonic() - t0 < 1.5
        assert got[5]["query"] == "the long harbor"

        assert done_ev[2].wait(timeout=1.5) and [x["key"] for x in got[2]["items"]] == ["jellyfin:j1"]
        assert done_ev[3].wait(timeout=1.5) and got[3] == {"items": [], "failed": True}
        assert done_ev[4].wait(timeout=1.5) and got[4] == {"items": []}
        assert not done_ev[1].is_set()
    finally:
        gate.set()
        done_ev[1].wait(timeout=2)
        backend.pool.shutdown(wait=False, cancel_futures=True)
        backend.tv_pool.shutdown(wait=False, cancel_futures=True)


def test_on_this_tv_qml_immediate_stale_discard_focus_and_resilience():
    import os
    from pathlib import Path

    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QUrl, Signal, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine

    from couchbox import ontv

    app = QGuiApplication.instance() or QGuiApplication([])
    root = Path(__file__).resolve().parents[2]

    class FakeBackend(QObject):
        reply = Signal(int, str)

        def __init__(self):
            super().__init__()
            self.pending_tv = []

        @Slot(int, str, str)
        def call(self, rid, op, raw):
            a = json.loads(raw or "{}")
            if op == "status":
                self.reply.emit(
                    rid,
                    json.dumps(
                        {
                            "ai": False,
                            "aiAnswer": False,
                            "history": [],
                            "zoom": 1.5,
                            "tv": [
                                {"app": "jellyfin", "name": "Jellyfin", "glow": "#8a5cff"},
                                {"app": "nebula", "name": "Nebula", "glow": "#3a5bff"},
                                {"app": "youtube", "name": "YouTube", "glow": "#ff1f1f"},
                            ],
                        }
                    ),
                )
            elif op == "address":
                t = a["text"]
                self.reply.emit(rid, json.dumps({"url": search.address(t), "query": "" if search.looks_like_url(t) else t.strip()}))
            elif op == "remember":
                self.reply.emit(rid, json.dumps({"history": [a["query"]]}))
            elif op == "tv":
                self.pending_tv.append((rid, a["source"], a["query"]))
            else:
                self.reply.emit(rid, json.dumps({"ok": True}))

        def deliver(self, source, query, items):
            for i, (rid, src, q) in enumerate(self.pending_tv):
                if src == source and q == query:
                    self.pending_tv.pop(i)
                    self.reply.emit(rid, json.dumps({"items": items}))
                    return
            raise AssertionError(f"no pending tv call for {source!r}, {query!r}")

        @Slot(str, result=str)
        def script(self, name):
            return ""

        @Slot(result=bool)
        def demoMode(self):
            return True

    class FakeControl(QObject):
        command = Signal(str)
        readPage = Signal(int)
        evalJs = Signal(int, str)
        shot = Signal(str)

        @Slot(str)
        def setState(self, js):
            pass

    class FakeShooter(QObject):
        @Slot(str)
        def save(self, path):
            pass

        @Slot(str)
        def press(self, name):
            pass

    backend = FakeBackend()
    control = FakeControl()
    shooter = FakeShooter()
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(root / "ui"))
    engine.addImportPath(str(root / "ui/stubs"))
    ctx = engine.rootContext()
    ctx.setContextProperty("backend", backend)
    ctx.setContextProperty("control", control)
    ctx.setContextProperty("shooter", shooter)
    ctx.setContextProperty("demo", True)
    ctx.setContextProperty("muted", True)
    engine.load(QUrl.fromLocalFile(str(root / "ui/search/Main.qml")))
    assert engine.rootObjects(), "Main.qml failed to load"
    win = engine.rootObjects()[0]
    tv_strip = win.findChild(QObject, "tvStrip")
    tv_list = win.findChild(QObject, "tvList")
    web_view = win.findChild(QObject, "webView")
    tv_deadline = win.findChild(QObject, "tvDeadline")

    def pump():
        for _ in range(4):
            app.processEvents()

    try:
        pump()
        # 1. Immediate trigger in go() BEFORE web view finishes loading (view.loading is still True!)
        QMetaObject.invokeMethod(win, "go", Q_ARG("QVariant", "harbor"))
        pump()
        assert web_view.property("loading") is True
        assert win.property("query") == "harbor"
        assert win.property("tvShown") is True
        assert [(s, q) for _, s, q in backend.pending_tv] == [("jellyfin", "harbor"), ("nebula", "harbor"), ("youtube", "harbor")]
        h_loading = tv_strip.property("height")
        assert h_loading > 200  # opens at full fixed height immediately

        # 2. Zero layout shift & focus stays pinned on focusedKey when an earlier-ordered provider arrives later
        neb_item = ontv.item("nebula", "v1", "The Truth About Harbors", "nebula:play:v1")
        jf_items = [
            ontv.item("jellyfin", "s1", "The Long Harbor", "jellyfin:0f3a9c2e8b7d4e20"),
            ontv.item("jellyfin", "s2", "Harbor: The Return", "jellyfin:0f3a9c2e8b7d4e21"),
        ]
        backend.deliver("nebula", "harbor", [neb_item])
        pump()
        assert tv_strip.property("height") == h_loading
        assert tv_strip.property("focusedKey") == "nebula:v1"
        assert tv_list.property("currentIndex") == 0

        # Now Jellyfin arrives BEFORE Nebula in app order -> height unchanged AND focus stays on nebula:v1 (index 2)
        backend.deliver("jellyfin", "harbor", jf_items)
        pump()
        assert tv_strip.property("height") == h_loading
        assert tv_strip.property("focusedKey") == "nebula:v1"
        assert tv_list.property("currentIndex") == 2

        # 3. Stale-response discard: start a new query while youtube for "harbor" is still in flight
        QMetaObject.invokeMethod(win, "go", Q_ARG("QVariant", "northwind"))
        pump()
        assert win.property("query") == "northwind"
        # Deliver the LATE youtube reply from the earlier "harbor" query -> must be discarded!
        backend.deliver("youtube", "harbor", [ontv.youtube_item("harbor")])
        pump()
        tv_state = win.property("tv").toVariant()
        assert tv_state["query"] == "northwind" and tv_state["items"] == [] and tv_state["pending"] == 3

        # Deliver Jellyfin for "northwind"
        nw_item = ontv.item("jellyfin", "nw1", "Northwind Station", "jellyfin:0f3a9c2e8b7d4e12")
        backend.deliver("jellyfin", "northwind", [nw_item])
        pump()
        assert [x["key"] for x in win.property("tv").toVariant()["items"]] == ["jellyfin:nw1"]

        # 4. Consent redirect preserves pendingQuery & On this TV results
        web_view.setProperty("url", QUrl("https://consent.google.com/m?continue=https%3A%2F%2Fwww.google.com%2Fsearch%3Fq%3Dnorthwind"))
        web_view.setProperty("loading", False)
        QMetaObject.invokeMethod(win, "pageLoaded")
        pump()
        assert win.property("consent") is True
        assert win.property("query") == "northwind"
        assert win.property("tvShown") is True
        assert [x["key"] for x in win.property("tv").toVariant()["items"]] == ["jellyfin:nw1"]

        # 5. Offline error page retains local Jellyfin results AND moves focus to OnThisTv
        web_view.setProperty("url", QUrl("chrome-error://chromewebdata/"))
        web_view.setProperty("loading", False)
        QMetaObject.invokeMethod(win, "pageLoaded")
        pump()
        assert win.property("webFailed") is True
        assert win.property("query") == "northwind"
        assert win.property("tvShown") is True
        assert tv_strip.property("activeFocus") is True

        # 6. Deadline clears stalled providers cleanly and discards late replies
        tv_deadline.triggered.emit()
        pump()
        assert win.property("tv").toVariant()["pending"] == 0
        backend.deliver("nebula", "northwind", [ontv.item("nebula", "late1", "Too Late", "nebula:play:late1")])
        pump()
        assert [x["key"] for x in win.property("tv").toVariant()["items"]] == ["jellyfin:nw1"]

        # 7. Navigating from results to a normal external webpage hides On this TV
        web_view.setProperty("url", QUrl("https://example.org/wiki/Northwind"))
        web_view.setProperty("loading", False)
        QMetaObject.invokeMethod(win, "pageLoaded")
        pump()
        assert win.property("query") == ""
        assert win.property("tvShown") is False

        # 8. Direct URL hides On this TV cleanly
        QMetaObject.invokeMethod(win, "go", Q_ARG("QVariant", "https://example.org/article"))
        pump()
        assert win.property("query") == ""
        assert win.property("tvShown") is False
    finally:
        win.close()
        pump()
