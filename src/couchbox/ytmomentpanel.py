"""One native player's caption lookup. The Qt event loop owns requests and remote focus."""

import json

import requests
from PySide6.QtCore import QObject, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QLocalSocket, QNetworkAccessManager, QNetworkRequest

from couchbox import paths, settings
from couchbox.services import ytmoments as moments

UNAVAILABLE = "Home model unavailable. Try exact words."
DEMO_VTT = "WEBVTT\n\n00:00:02.970 --> 00:00:05.200\npancakes from scratch\n\n00:00:05.210 --> 00:00:08.000\nmmm that's good\n"


class _CaptionWork(QObject):
    """Parse or search a full track off the remote-input thread."""

    finished = Signal(object)

    def __init__(self, function, *args):
        super().__init__()
        self.function = function
        self.args = args
        self.cues = []

    def run(self):
        self.cues = self.function(*self.args)
        self.finished.emit(self)


class MomentLookup(QObject):
    trackReady = Signal(bool, str)  # usable, configured model destination
    sourceRead = Signal(str)
    result = Signal("QVariantList", str)  # source-backed rows, empty/error message

    def __init__(self, backend):
        super().__init__(backend)
        self.backend = backend
        self.net = QNetworkAccessManager(self)
        self.reply = None
        self.socket = None
        self.work = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._expired)
        self.cues = []
        self.rows = []
        self.host = ""

    @Slot(str, bool, str)
    def openTrack(self, url, automatic, cached):
        self.clear()
        try:
            self.host = moments.destination(settings.load())
        except (OSError, ValueError):
            self.host = ""
        if cached or self.backend.demo:
            source = cached or (DEMO_VTT if url.startswith("demo://captions/") else "")
            self._start_work(moments.parse, source, automatic)
            return
        if not url.startswith("https://"):
            self._start_work(moments.parse, "", automatic)
            return
        # The current stream supplied this signed track. Use the same YouTube headers/cookies
        # as the display caption fetch, without adding the URL to a shared disk cache.
        req = QNetworkRequest(QUrl(url))
        prepared = self.backend.yt.s.prepare_request(requests.Request("GET", url))
        for name in ("User-Agent", "Origin", "Referer", "X-YouTube-Client-Name", "X-YouTube-Client-Version", "Cookie"):
            if name in prepared.headers:
                req.setRawHeader(name.encode(), prepared.headers[name].encode())
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        for attribute in (QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.Attribute.CookieSaveControlAttribute):
            req.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
        reply = self.net.get(req)
        self.reply = reply
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > moments.MAX_TRACK_BYTES else None)
        reply.finished.connect(lambda: self._finished_track(reply, automatic))
        self.timer.start(10_000)

    def _finished_track(self, reply, automatic):
        if reply is not self.reply:
            return
        self.reply = None
        self.timer.stop()
        source = ""
        if (
            reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200
            and not reply.error().value
            and reply.bytesAvailable() <= moments.MAX_TRACK_BYTES
        ):
            source = bytes(reply.readAll()).decode("utf-8", errors="replace")
        reply.deleteLater()
        self._start_work(moments.parse, source, automatic)

    def _start_work(self, function, *args):
        work = _CaptionWork(function, *args)
        work.finished.connect(self._work_finished)
        self.work = work
        QThreadPool.globalInstance().start(work.run)

    @Slot(object)
    def _work_finished(self, work):
        if work is not self.work:
            return
        self.work = None
        if work.function is moments.parse:
            self.cues = work.cues
            if self.cues:
                self.sourceRead.emit(work.args[0])
            self.trackReady.emit(bool(self.cues), self.host)
        elif work.function is moments.literal:
            self._show(work.cues, "No exact match in these captions.")
        else:
            self._rank(work.args[1], work.cues)

    @Slot()
    def cancelSearch(self):
        if self.work and self.work.function is not moments.parse:
            self.work = None
            self.timer.stop()
        if self.socket is not None:
            sock, self.socket = self.socket, None
            self.timer.stop()
            sock.abort()  # EOF on the daemon connection cancels its HTTP request
            sock.deleteLater()
        self.rows = []

    @Slot()
    def clear(self):
        self.work = None
        self.cancelSearch()
        if self.reply is not None:
            reply, self.reply = self.reply, None
            reply.abort()
            reply.deleteLater()
        self.timer.stop()
        self.net.clearAccessCache()
        self.cues = []
        self.host = ""

    @Slot()
    def dispose(self):
        self.clear()
        self.deleteLater()

    def _expired(self):
        if self.reply is not None:
            self.clear()
            self.trackReady.emit(False, "")
        else:
            self.cancelSearch()
            self._show([], UNAVAILABLE)

    def _show(self, cues, message=""):
        self.rows = cues
        self.result.emit([{"time": moments.clock(c.start), "quote": c.text} for c in cues], message)

    @Slot(str, bool)
    def search(self, query, home):
        self.cancelSearch()
        query = query.strip()
        if not query or len(query) > moments.MAX_QUERY:
            self._show([], "Enter up to 160 characters.")
            return
        if not home:
            self._start_work(moments.literal, self.cues, query)
            return
        if not self.host:
            self._show([], UNAVAILABLE)
            return
        self.timer.start(10_000)
        self._start_work(moments.shortlist, self.cues, query)

    def _rank(self, query, candidates):
        if not candidates:
            self.timer.stop()
            self._show([], "No matching excerpts. Try other words.")
            return
        sock = QLocalSocket(self)
        self.socket = sock
        params = {"host": self.host, "query": query, "excerpts": [c.text for c in candidates]}
        request = {"jsonrpc": "2.0", "id": 1, "method": "assistant.findMoment", "params": params}
        sock.connected.connect(lambda: sock.write((json.dumps(request) + "\n").encode()) if sock is self.socket else None)
        sock.readyRead.connect(lambda: self._model_reply(sock, candidates))
        sock.errorOccurred.connect(lambda _err: self._expired() if sock is self.socket else None)
        sock.connectToServer(str(paths.socket_path()))

    def _model_reply(self, sock, candidates):
        if sock is not self.socket or not sock.canReadLine():
            return
        try:
            message = json.loads(bytes(sock.readLine(4096)))
            selected = message["result"]["id"]
            allowed = {f"C{n}": c for n, c in enumerate(candidates, 1)}
            rows = [allowed[selected]] if selected else []
            note = "No match in the excerpts searched."
        except (KeyError, TypeError, ValueError):
            rows, note = [], UNAVAILABLE
        self.cancelSearch()
        self._show(rows, note)

    @Slot(int, result=float)
    def seconds(self, index):
        return self.rows[index].start / 1000 if 0 <= index < len(self.rows) else -1
