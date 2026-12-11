"""Bind remote mic audio to one opening of the native YouTube Find editor."""

import fcntl
import json
import os
import re
import socket
import stat
import threading
import time

from couchbox import appctl

MAX_AGE = 45.0  # includes time spent recording and transcribing
DELIVERY_TIMEOUT = 0.5


def at_press():
    """Only an absent marker or a retired writer at the same path permits ordinary voice."""
    expires = time.monotonic() + MAX_AGE
    path = appctl.sock_path("yt").with_name("yt-find-editor")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        return FindCapture("", expires)

    try:
        info = os.fstat(fd)
        if stat.S_ISREG(info.st_mode):
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                # The editor holds an exclusive lock from before publication until close.
                if stat.S_IMODE(info.st_mode) == 0o600:
                    token = os.read(fd, 33)
                    if re.fullmatch(b"[0-9a-f]{32}", token):
                        return FindCapture(token.decode("ascii"), expires)
            else:
                if os.path.samestat(info, path.lstat()):
                    return None  # leftover from an app that exited
    except OSError:
        pass
    finally:
        os.close(fd)
    return FindCapture("", expires)  # unreadable, malformed or replaced during the press


class FindCapture(threading.Event):
    """A cancellable mic request. Its transcript may travel only on its one private connection."""

    def __init__(self, session, expires):
        super().__init__()
        self.session = session
        self.expires = expires
        self._peer = None
        self._peer_lock = threading.Lock()

    def set(self):
        with self._peer_lock:
            super().set()
            if self._peer is not None:
                try:
                    self._peer.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def submit(self, text):
        with self._peer_lock:
            session, self.session = self.session, ""  # consumed even on disconnect or an uncertain acknowledgement
        words = text.strip().rstrip(".!?")[:160]  # Match ordinary voice searches when STT adds sentence punctuation.
        deadline = min(self.expires, time.monotonic() + DELIVERY_TIMEOUT)
        if not session or not words or self.is_set() or time.monotonic() >= deadline:
            return False
        request = {"op": "submitDictation", "session": session, "text": words, "expires": deadline}
        # Unlike ordinary appctl calls, Back must disconnect this peer even while Qt is queued.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            try:
                peer.settimeout(max(0, deadline - time.monotonic()))
                peer.connect(str(appctl.sock_path("yt")))
                with self._peer_lock:
                    if self.is_set():
                        return False
                    self._peer = peer
                peer.sendall(json.dumps(request).encode() + b"\n")
                reply = bytearray()
                while len(reply) < 128 and not reply.endswith(b"\n"):
                    peer.settimeout(max(0, deadline - time.monotonic()))
                    chunk = peer.recv(128 - len(reply))
                    if not chunk:
                        return False
                    reply.extend(chunk)
                if reply.endswith(b"\n"):
                    answer = json.loads(reply)
                    return isinstance(answer, dict) and answer.get("accepted") is True
                return False
            except (OSError, ValueError):
                return False
            finally:
                with self._peer_lock:
                    self._peer = None
