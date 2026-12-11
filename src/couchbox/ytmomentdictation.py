"""Bind a microphone press to one opening of the native Find editor."""

import fcntl
import os
import select
import tempfile
import time
import uuid
from concurrent.futures import Future
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal, Slot

from couchbox.services.ytmoments import MAX_QUERY


class FindDictation(QObject):
    delivery = Signal(str, str, float, object, object)

    def __init__(self, parent, marker: Path):
        super().__init__(parent)
        self.marker = marker
        self.file = None
        self.session = ""
        self.editor = None
        self.delivery.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @Slot(QObject, result=bool)
    def begin(self, editor):
        """Publish before the keyboard takes focus. The lock is released even on process exit."""
        self.close()
        session = uuid.uuid4().hex
        temporary = None
        try:
            self.marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporary = tempfile.NamedTemporaryFile(dir=self.marker.parent, prefix=".yt-find-", delete=False)
            fcntl.flock(temporary, fcntl.LOCK_EX | fcntl.LOCK_NB)
            temporary.write(session.encode("ascii"))
            temporary.flush()
            os.replace(temporary.name, self.marker)
        except OSError:
            if temporary is not None:
                temporary.close()
                with suppress(OSError):
                    Path(temporary.name).unlink(missing_ok=True)
            return False
        self.file, self.session, self.editor = temporary, session, editor
        return True

    @Slot(QObject)
    def end(self, editor):
        if self.editor is editor:
            self.close()

    def close(self):
        self.editor = None
        self.session = ""
        file, self.file = self.file, None
        if file is not None:
            try:
                if os.path.samestat(os.fstat(file.fileno()), self.marker.stat()):
                    self.marker.unlink()
            except OSError:
                pass  # An unlocked marker left at shutdown is stale to the voice reader.
            finally:
                file.close()

    def submit(self, request, peer):
        """Called by the appctl worker. Only the GUI thread can accept the words."""
        session, text, expires = (request.get(key) for key in ("session", "text", "expires"))
        if not isinstance(session, str) or len(session) != 32 or not isinstance(text, str) or not 0 < len(text) <= MAX_QUERY:
            return False
        now = time.monotonic()
        if peer is None or not text.strip() or type(expires) not in (int, float) or not now < expires <= now + 0.5:
            return False
        result = Future()
        self.delivery.emit(session, text.strip(), expires, peer, result)
        try:
            return result.result(timeout=max(0, expires - time.monotonic()))
        except TimeoutError:
            return False

    @Slot(str, str, float, object, object)
    def _deliver(self, session, text, expires, peer, result):
        accepted = False
        try:
            if self.editor is not None and session == self.session and time.monotonic() < expires:
                # One request per socket. A readable peer has closed or sent unexpected data.
                poll = select.poll()
                poll.register(peer, select.POLLIN)
                if not poll.poll(0):
                    self.session = ""  # Consume before submission changes focus.
                    accepted = bool(self.editor.acceptDictation(text))
        except (OSError, RuntimeError, ValueError):
            pass  # The peer, scene or editor was destroyed.
        finally:
            result.set_result(accepted)
