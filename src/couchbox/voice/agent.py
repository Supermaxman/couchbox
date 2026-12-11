"""The agent loop: a spoken request -> model with tools (any OpenAI-compatible chat API with
tool calling) -> actions on the TV -> one short reply.

Each request is a fresh session, except an answer to a question the assistant just asked
(within ANSWER_WINDOW), which continues it. A long session is compacted: older turns are
summarised by the model into a few lines kept in the system prompt. Interactive model calls
use bounded timeouts, genuine socket-level cancellation, and a short outage cooldown."""

import http.client
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.parse

import requests

from . import tools

PROMPT = os.path.join(os.path.dirname(__file__), "prompt.md")
# "who directed X", "X's IMDb rating", "what else has X been in", "Villeneuve's movies"...
MOVIE_FACTS = re.compile(
    r"\b(direct(ed|or|s)|imdb|rotten tomatoes|rated|rating|starr(ed|ing|s)|cast of|the cast|who plays|played by|"
    r"been in|acted in|filmography|written by|wrote|(movies|films|shows) (by|with|from)|'s (movies|films|shows|work))\b",
    re.I,
)
MAX_STEPS = 14
TOOL_RESULT_CHARS = 3000
COMPACT_CHARS = 36000  # about 10k tokens of history
KEEP_RECENT = 2  # requests kept verbatim when compacting
ANSWER_WINDOW = 120  # seconds to answer the assistant's question and keep its session

CONNECT_TIMEOUT = 3.0
READ_TIMEOUT = 25.0
QUICK_READ_TIMEOUT = 45.0
REQUEST_BUDGET = 35.0
QUICK_BUDGET = 60.0
WARM_TIMEOUT = (CONNECT_TIMEOUT, 45.0)
LOOK_TIMEOUT = (CONNECT_TIMEOUT, 60.0)
TRANSIENT_RETRY_DELAY = 1.5  # single retry on 503/429 before any tool has executed
COOLDOWN_SECONDS = 30.0  # short outage cooldown so consecutive presses avoid retry storms

_DEFAULT_POST = requests.post


class Cancelled(Exception):
    pass


class PicturesRefused(Exception):
    """The model server turned down a request with a picture in it (a model that reads text only)."""


class ModelUnavailable(RuntimeError):
    """The model server is unreachable, timed out, returned 5xx, or is in outage cooldown."""

    def __init__(self, message, *, reason="unreachable", ran_tool=False):
        super().__init__(message)
        self.reason = reason
        self.ran_tool = ran_tool


class Cancel(threading.Event):
    """A threading.Event that notifies registered abort hooks immediately on set()."""

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._callbacks = []

    def on_cancel(self, fn):
        with self._lock:
            if self.is_set():
                run_now = True
            else:
                self._callbacks.append(fn)
                run_now = False
        if run_now:
            try:
                fn()
            except Exception:
                pass

    def off_cancel(self, fn):
        with self._lock:
            try:
                self._callbacks.remove(fn)
            except ValueError:
                pass

    def set(self):
        super().set()
        with self._lock:
            cbs, self._callbacks = self._callbacks, []
        for fn in cbs:
            try:
                fn()
            except Exception:
                pass


class _Response:
    """Minimal requests.Response-compatible wrapper for cancellable stdlib HTTP responses."""

    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        self.text = text

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 400

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}: {self.text[:200]}")


def _shutdown_close(sock):
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


def _create_abortable_socket(host, port, timeout, on_sock):
    """Open a TCP socket, registering it with on_sock BEFORE connect() so cancellation aborts it."""
    last_err = None
    for af, socktype, proto, _, sa in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
        sock = None
        try:
            sock = socket.socket(af, socktype, proto)
            sock.settimeout(timeout)
            if on_sock:
                on_sock(sock)
            sock.connect(sa)
            return sock
        except OSError as err:
            last_err = err
            if sock is not None:
                _shutdown_close(sock)
    raise last_err or OSError(f"Cannot connect to {host}:{port}")


class _AbortableHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *a, on_sock=None, **kw):
        super().__init__(*a, **kw)
        self._on_sock = on_sock

    def connect(self):
        self.sock = _create_abortable_socket(self.host, self.port, self.timeout, self._on_sock)


class _AbortableHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *a, on_sock=None, **kw):
        super().__init__(*a, **kw)
        self._on_sock = on_sock

    def connect(self):
        raw = _create_abortable_socket(self.host, self.port, self.timeout, self._on_sock)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        if self._on_sock:
            self._on_sock(self.sock)


def _cancellable_post(url, body, headers, timeout, cancel=None, deadline=None):
    """POST JSON with genuine socket-level cancellation (shutdown(SHUT_RDWR) + close) and hard deadlines."""
    if cancel is not None and cancel.is_set():
        raise Cancelled
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise requests.ConnectionError(f"Unsupported URL: {url}")
    connect_s, read_s = timeout if isinstance(timeout, tuple) else (timeout, timeout)
    now = time.monotonic()
    if deadline is not None:
        rem = deadline - now
        if rem <= 0:
            raise requests.Timeout("Request budget exceeded")
        connect_s = min(connect_s, rem)
        read_s = min(read_s, rem)
    read_deadline = min(now + connect_s + read_s, deadline) if deadline is not None else now + connect_s + read_s

    payload = json.dumps(body).encode("utf-8")
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    hdrs = {"Content-Type": "application/json", "Accept": "application/json", "Connection": "close"}
    for k, v in (headers or {}).items():
        if v:
            hdrs[k] = v

    sock_lock = threading.Lock()
    active_sock = [None]
    aborted = threading.Event()
    done = threading.Event()
    wake = threading.Event()
    result = {}

    def track(sock):
        with sock_lock:
            active_sock[0] = sock
            is_aborted = aborted.is_set()
        if is_aborted:
            _shutdown_close(sock)
            raise Cancelled

    def abort():
        aborted.set()
        with sock_lock:
            s = active_sock[0]
        _shutdown_close(s)
        wake.set()

    def worker():
        port = u.port or (443 if u.scheme == "https" else 80)
        if u.scheme == "https":
            conn = _AbortableHTTPSConnection(u.hostname, port, timeout=connect_s, context=ssl.create_default_context(), on_sock=track)
        else:
            conn = _AbortableHTTPConnection(u.hostname, port, timeout=connect_s, on_sock=track)
        try:
            conn.connect()
            if aborted.is_set():
                raise Cancelled
            left = read_deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("Read timed out")
            conn.sock.settimeout(min(read_s, left))
            conn.request("POST", path, body=payload, headers=hdrs)
            resp = conn.getresponse()
            chunks = []
            while True:
                if aborted.is_set():
                    raise Cancelled
                left = read_deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("Read timed out")
                if conn.sock is not None:
                    conn.sock.settimeout(min(read_s, max(0.05, left)))
                chunk = resp.read(65536)
                if not chunk:
                    break
                chunks.append(chunk)
            result["resp"] = _Response(resp.status, b"".join(chunks).decode("utf-8", errors="replace"))
        except Cancelled:
            result["err"] = Cancelled()
        except TimeoutError as err:
            result["err"] = Cancelled() if aborted.is_set() else requests.Timeout(str(err))
        except (OSError, http.client.HTTPException) as err:
            result["err"] = Cancelled() if aborted.is_set() else requests.ConnectionError(str(err))
        finally:
            try:
                conn.close()
            except OSError:
                pass
            done.set()
            wake.set()

    def watch_plain_event():
        while not done.is_set():
            if cancel.wait(0.02):
                abort()
                return

    if isinstance(cancel, Cancel):
        cancel.on_cancel(abort)
    elif cancel is not None:
        threading.Thread(target=watch_plain_event, daemon=True).start()

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    try:
        wake.wait()
        if cancel is not None and cancel.is_set():
            abort()
            t.join(0.25)
            raise Cancelled
        t.join(0.25)
    finally:
        if isinstance(cancel, Cancel):
            cancel.off_cancel(abort)

    if cancel is not None and cancel.is_set():
        raise Cancelled
    if "err" in result:
        raise result["err"]
    if "resp" not in result:
        raise requests.ConnectionError("No response from model server")
    return result["resp"]


# The screen, looked at on its own: behind pages of subtitles, a model barely looks at a picture
SEE = (
    "This is a TV screen right now, showing a show, film or video (a round bubble at the bottom may be the TV's assistant: "
    "leave it out). In at most three short lines: who is on screen (how many people, man or woman, roughly how old, "
    "clothes, what they're doing, who seems to be talking) and any words shown. Don't guess names."
)


def has_picture(messages):
    return any(isinstance(m.get("content"), list) for m in messages)


class Agent:
    def __init__(self, url, model, key, log):
        self.url, self.model, self.key, self.log = url.rstrip("/"), model, key, log
        self.turns = []  # [[messages of one request], ...]
        self.summary = ""
        self.last = 0.0
        self.asked = False  # the last reply was a question
        self.tool_list = None  # this request's tools: the same for each of its steps
        self.pictures = True  # the model takes pictures (until its server says otherwise)
        self.no_think = True  # the server takes chat_template_kwargs (llama.cpp, vLLM: not OpenAI's)
        self.warming = False
        self.cooldown_until = 0.0
        self.cooldown_reason = ""
        self._state_lock = threading.Lock()

    def awaiting_answer(self) -> bool:
        """Whether the assistant just asked a question and is waiting for a follow-up answer."""
        return bool(self.asked and time.time() - self.last < ANSWER_WINDOW)

    def in_cooldown(self) -> bool:
        with self._state_lock:
            return time.monotonic() < self.cooldown_until

    def cooldown_remaining(self) -> float:
        with self._state_lock:
            return max(0.0, self.cooldown_until - time.monotonic())

    def _note_outage(self, reason: str):
        with self._state_lock:
            self.cooldown_until = time.monotonic() + COOLDOWN_SECONDS
            self.cooldown_reason = reason

    def _clear_outage(self):
        with self._state_lock:
            self.cooldown_until = 0.0
            self.cooldown_reason = ""

    def _headers(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def _post(self, url, body, timeout, cancel=None, deadline=None):
        headers = self._headers()
        if requests.post is not _DEFAULT_POST:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            return requests.post(url, json=body, timeout=timeout, headers=headers)
        return _cancellable_post(url, body, headers, timeout, cancel=cancel, deadline=deadline)

    # -------------------------------------------------------------- model calls
    def chat(
        self,
        messages,
        with_tools=True,
        cancel=None,
        quick=False,
        max_tokens=None,
        *,
        timeout=None,
        deadline=None,
        allow_retry=True,
        use_cooldown=True,
        ran_tool=False,
    ):
        """quick: without the model's thinking first (a reasoning model can spend minutes thinking
        over a long text), where the server lets that be asked for."""
        if cancel is not None and cancel.is_set():
            raise Cancelled
        if use_cooldown and self.in_cooldown():
            raise ModelUnavailable("The assistant isn't answering right now.", reason="cooldown", ran_tool=ran_tool)
        body = {"model": self.model, "messages": messages}
        if max_tokens:
            body["max_tokens"] = max_tokens
        if with_tools:
            body["tools"] = self.tool_list or tools.schemas()
        if quick and self.no_think:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        req_timeout = timeout or (CONNECT_TIMEOUT, QUICK_READ_TIMEOUT if quick else READ_TIMEOUT)
        max_attempts = 2 if (allow_retry and not ran_tool) else 1
        last_reason = "unreachable"
        for attempt in range(max_attempts):
            if cancel is not None and cancel.is_set():
                raise Cancelled
            if attempt > 0:
                if deadline is not None and deadline - time.monotonic() <= TRANSIENT_RETRY_DELAY + 2.0:
                    break
                self.log(f"retrying the model once in {TRANSIENT_RETRY_DELAY:g}s")
                if cancel is not None:
                    if cancel.wait(TRANSIENT_RETRY_DELAY):
                        raise Cancelled
                else:
                    time.sleep(TRANSIENT_RETRY_DELAY)
            try:
                r = self._post(f"{self.url}/chat/completions", body, timeout=req_timeout, cancel=cancel, deadline=deadline)
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                if r.status_code == 400 and "chat_template_kwargs" in body and "chat_template_kwargs" in r.text:
                    self.log("the model server doesn't take chat_template_kwargs: thinking stays on")
                    self.no_think = False
                    return self.chat(
                        messages,
                        with_tools,
                        cancel,
                        quick=False,
                        max_tokens=max_tokens,
                        timeout=timeout,
                        deadline=deadline,
                        allow_retry=allow_retry,
                        use_cooldown=use_cooldown,
                        ran_tool=ran_tool,
                    )
                if r.status_code == 400 and "context" in r.text.lower() and with_tools:
                    raise OverflowError(r.text[:200])
                refused = r.status_code < 500 or re.search(r"image|vision|multimodal|mmproj", r.text, re.I)
                if r.status_code >= 400 and r.status_code != 429 and refused and has_picture(messages):
                    self.log(f"model HTTP {r.status_code} with a picture: {r.text[:200]}")
                    raise PicturesRefused
                if r.status_code in (503, 429):
                    last_reason = "http_5xx"
                    self.log(f"model HTTP {r.status_code}: {r.text[:200]}")
                    if attempt + 1 < max_attempts:
                        continue
                    break
                if r.status_code >= 500:
                    last_reason = "http_5xx"
                    self.log(f"model HTTP {r.status_code}: {r.text[:200]}")
                    break
                r.raise_for_status()
                j = r.json()
                u = j.get("usage") or {}
                cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
                if cached is None:  # llama.cpp's own numbers
                    cached = (j.get("timings") or {}).get("cache_n")
                self.log(
                    f"model: {u.get('prompt_tokens')} prompt tokens ({cached if cached is not None else '?'} cached), {u.get('completion_tokens')} out"
                )
                if use_cooldown:
                    self._clear_outage()
                return j["choices"][0]["message"]
            except Cancelled:
                raise
            except requests.Timeout as err:
                if cancel is not None and cancel.is_set():
                    raise Cancelled from None
                last_reason = "timeout"
                self.log(f"model timed out: {err}")
                break
            except requests.ConnectionError as err:
                if cancel is not None and cancel.is_set():
                    raise Cancelled from None
                last_reason = "unreachable"
                self.log(f"model unreachable: {err}")
                break
        if cancel is not None and cancel.is_set():
            raise Cancelled
        if use_cooldown:
            self._note_outage(last_reason)
        msg = "The assistant took too long to answer." if last_reason == "timeout" else "The assistant model server isn't answering."
        raise ModelUnavailable(msg, reason=last_reason, ran_tool=ran_tool)

    def warm(self):
        """Have the model server load the model, and read the instructions and tools every request
        starts with (its prompt cache keeps them), ahead of a question: when someone sits down at
        the TV. A model server that has been idle can take a minute to answer its first request."""
        if self.in_cooldown():
            return False
        self.tool_list = self.tool_list or tools.schemas()
        body = {
            "model": self.model,
            "messages": [self.system(), {"role": "user", "content": "(warming up: answer OK)"}],
            "tools": self.tool_list,
            "max_tokens": 1,
        }
        if self.no_think:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        t = time.monotonic()
        self.warming = True
        try:
            r = self._post(f"{self.url}/chat/completions", body, timeout=WARM_TIMEOUT)
        except (requests.ConnectionError, requests.Timeout, Cancelled) as err:
            self.log(f"warming the model: {err}")
            return False
        finally:
            self.warming = False
        self.log(f"warmed the model: HTTP {r.status_code} in {time.monotonic() - t:.1f}s")
        return r.ok

    # -------------------------------------------------------------- memory
    def system(self):
        """Only what rarely changes, so the model server's prompt cache keeps it (with the tools,
        which change only with the home row): the time and the screen go in each request."""
        from couchbox import settings

        text = open(PROMPT).read().strip()
        notes = settings.get("voice.notes").strip()
        if notes:  # the household's own vocabulary (channel nicknames etc.)
            text += "\n\nAbout this household:\n" + notes
        if self.summary:
            text += "\n\nEarlier in this conversation:\n" + self.summary
        return {"role": "system", "content": text}

    @staticmethod
    def note():
        """The per-request context, after the user's words: what's on screen, and the time."""
        from couchbox import settings

        clock = "%H:%M" if settings.derived()["clock24"] else "%-I:%M %p"
        return f"[{tools.screen_summary()} Now: {time.strftime('%a %b %-d, ' + clock)}.]"

    def hint(self, text):
        """A nudge for requests models like to answer from memory (and get wrong): movie facts
        go to the movies tool. Added to that request only, so the cached prompt stays the same."""
        names = {t["function"]["name"] for t in self.tool_list}
        if "movies" in names and MOVIE_FACTS.search(text):
            return " This is a movie or TV fact: look it up with the movies tool, don't answer from memory."
        return ""

    def history(self):
        return [m for t in self.turns for m in t]

    def size(self):
        return len(json.dumps(self.history())) + len(self.summary)

    def compact(self, cancel=None, deadline=None):
        old, self.turns = self.turns[:-KEEP_RECENT], self.turns[-KEEP_RECENT:]
        if not old:
            return
        self.log(f"compacting {len(old)} earlier requests")
        transcript = []
        for m in (x for t in old for x in t):
            if m["role"] == "tool":
                transcript.append("result: " + m["content"][:600])
            elif m.get("tool_calls"):
                transcript.append("action: " + "; ".join(f"{c['function']['name']} {c['function']['arguments']}" for c in m["tool_calls"]))
            elif m.get("content"):
                transcript.append(f"{m['role']}: {m['content']}")
        msg = self.chat(
            [
                {"role": "system", "content": "You condense a TV assistant's conversation log."},
                {
                    "role": "user",
                    "content": ("Earlier summary:\n" + self.summary + "\n\n" if self.summary else "")
                    + "Log:\n"
                    + "\n".join(transcript)
                    + "\n\nWrite at most 8 short lines: what the user asked for, what is playing or open now, "
                    "and ids or names that may matter for follow-ups.",
                },
            ],
            with_tools=False,
            cancel=cancel,
            deadline=deadline,
        )
        self.summary = (msg.get("content") or "").strip()[:2000]

    # -------------------------------------------------------------- one request
    def run(self, text, status, cancel):
        """Handle one request. status(phase, line, note=None) updates the TV indicator."""
        if cancel.is_set():
            raise Cancelled
        if self.in_cooldown():
            raise ModelUnavailable("The assistant isn't answering right now.", reason="cooldown", ran_tool=False)
        if not self.awaiting_answer():
            self.turns, self.summary = [], ""
        self.last = time.time()
        started = time.monotonic()
        deadline = started + REQUEST_BUDGET
        if self.size() > COMPACT_CHARS:
            status("thinking", "Tidying up memory")
            self.compact(cancel, deadline=deadline)
        self.tool_list = tools.schemas()
        turn = [{"role": "user", "content": f"{text}\n\n{self.note()}{self.hint(text)}"}]
        self.turns.append(turn)
        ran_tool = False
        try:
            for _ in range(MAX_STEPS):
                if cancel.is_set():
                    raise Cancelled
                quick = any(c["function"]["name"] in tools.QUICK for m in turn for c in m.get("tool_calls") or [])
                if quick:
                    deadline = max(deadline, started + QUICK_BUDGET)
                if time.monotonic() >= deadline:
                    raise ModelUnavailable("The assistant took too long to answer.", reason="timeout", ran_tool=ran_tool)
                status("thinking", "Warming up the assistant" if self.warming else "Thinking")
                msg = self.step(turn, cancel, deadline=deadline, ran_tool=ran_tool)
                if cancel.is_set():
                    raise Cancelled
                calls = msg.get("tool_calls") or []
                entry = {"role": "assistant", "content": msg.get("content") or ""}
                if calls:
                    entry["tool_calls"] = calls
                turn.append(entry)
                if not calls:
                    reply = re.sub(r"\n\s*\n+", "\n", (msg.get("content") or "Done.").strip())  # lines, not paragraphs
                    self.asked = reply.endswith("?")
                    self.last = time.time()
                    self.log(f"reply: {reply}")
                    return reply
                for c in calls:
                    if cancel.is_set():
                        raise Cancelled
                    name = c["function"]["name"]
                    try:
                        args = json.loads(c["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = None
                    if not isinstance(args, dict):
                        result = "Error: the arguments weren't valid JSON."
                    elif name == "say":
                        status("working", None, str(args.get("text", ""))[:200])
                        self.log(f"say: {args.get('text')}")
                        result = "Shown on the TV."
                    else:
                        status("working", tools.status_text(name, args))
                        self.log(f"tool {name} {json.dumps(args)}")
                        ran_tool = True
                        result = tools.run_tool(name, args)
                    if cancel.is_set():
                        raise Cancelled
                    self.log(f"  -> {result[:300]!r}")
                    limit = tools.RESULT_CHARS.get(name, TOOL_RESULT_CHARS)
                    content = str(result)[:limit]
                    if getattr(result, "image", None):
                        deadline = max(deadline, started + QUICK_BUDGET)
                        status("working", "Looking at the screen")
                        seen = self.see(result.image, cancel, deadline=deadline)
                        if cancel.is_set():
                            raise Cancelled
                        self.log(f"  screen: {seen!r}")
                        content += f"\nOn screen now: {seen}" if seen else "\n(No picture of the screen.)"
                    turn.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": content})
            return "I couldn't finish that in time."
        except Cancelled:
            if turn in self.turns:
                self.turns.remove(turn)
            raise
        except Exception:
            if turn in self.turns and (len(turn) <= 1 or turn[-1].get("tool_calls")):
                self.turns.remove(turn)
            raise

    def see(self, image, cancel=None, deadline=None):
        """What a picture of the screen shows, in a few lines ("" for a model that doesn't take
        pictures: then the answer comes from the text alone)."""
        if not self.pictures:
            return ""
        content = [{"type": "text", "text": SEE}, {"type": "image_url", "image_url": {"url": image}}]
        try:
            msg = self.chat(
                [{"role": "user", "content": content}],
                with_tools=False,
                cancel=cancel,
                quick=True,
                deadline=deadline,
                allow_retry=False,
                use_cooldown=False,
            )
        except PicturesRefused:
            self.log("the model doesn't take pictures: answering from the text")
            self.pictures = False
            return ""
        except RuntimeError as err:
            self.log(f"looking at the screen: {err}")
            return ""
        return re.sub(r"\s*\n\s*", " ", (msg.get("content") or "").strip())[:600]

    def look(self, prompt, images):
        """Pictures and a question, outside any conversation (the home screen's "While you were
        out" captions). PicturesRefused when the model reads text only."""
        content = [{"type": "text", "text": prompt}] + [{"type": "image_url", "image_url": {"url": u}} for u in images]
        t = time.monotonic()
        msg = self.chat(
            [{"role": "user", "content": content}],
            with_tools=False,
            quick=True,
            max_tokens=200,
            timeout=LOOK_TIMEOUT,
            allow_retry=False,
            use_cooldown=False,
        )
        self.log(f"looked at {len(images)} camera pictures in {time.monotonic() - t:.1f}s")
        return (msg.get("content") or "").strip()

    def step(self, turn, cancel, deadline=None, ran_tool=False):
        """One model call on the whole conversation (compacted when it's too long for the model)."""
        quick = any(c["function"]["name"] in tools.QUICK for m in turn for c in m.get("tool_calls") or [])
        for _ in range(3):
            try:
                return self.chat(
                    [self.system()] + self.history(),
                    cancel=cancel,
                    quick=quick,
                    deadline=deadline,
                    allow_retry=not ran_tool,
                    ran_tool=ran_tool,
                )
            except OverflowError:
                self.compact(cancel, deadline=deadline)
        return self.chat(
            [self.system()] + self.history(),
            cancel=cancel,
            quick=quick,
            deadline=deadline,
            allow_retry=not ran_tool,
            ran_tool=ran_tool,
        )
