"""MpvVideo: libmpv drawn inside Qt Quick (as Jellyfin Desktop does), for our TV apps.

mpv decodes and renders into the item's OpenGL framebuffer (libmpv's render API); QML draws
its own controls on top. H.264 is decoded in software on all four cores (the Pi 5 has no
H.264 hardware); HEVC uses the Pi's hardware decoder (hwdec=drm-copy, which needs the Pi
build of ffmpeg in /opt/couchbox/ffmpeg-rpi: couchbox-streaming runs with it, like Jellyfin Desktop).

QML:
    MpvVideo { id: video; anchors.fill: parent }
    video.load(url, startSeconds)      video.togglePause()   video.seek(+10)
    video.position / duration / paused / buffering / ended / subtitles / subtitle
    video.setSubtitle(id)  (0: off)    video.stop()
Set COUCHBOX_MUTE=1 to play without sound (tests while the TV is in use).

Settings → Display and sound, followed live (couchbox.playback): Video drawing (below), Match
the TV's refresh rate (a Follower per player, polled once a second), Night mode (an audio
filter) and Surround sound passthrough (audio-spdif).
"""

import atexit
import ctypes
import os
import resource
import threading
import time
import weakref

import mpv
from PySide6.QtCore import Property, Qt, QTimer, Signal, Slot
from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
from PySide6.QtQuick import QQuickFramebufferObject

from couchbox import playback

try:
    from PySide6.QtQuick import QQuickOpenGLUtils
except ImportError:  # older PySide6
    QQuickOpenGLUtils = None

# Video can hold many files open (see the fence leak below): take the full allowance up front,
# rather than crashing at the usual 1024. couchbox-memory also raises it for any app past 256.
try:
    resource.setrlimit(resource.RLIMIT_NOFILE, (resource.getrlimit(resource.RLIMIT_NOFILE)[1],) * 2)
except (OSError, ValueError):
    pass

_egl = ctypes.CDLL("libEGL.so.1")
_egl.eglGetProcAddress.restype = ctypes.c_void_p
_egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]


# libmpv 0.41's OpenGL render API makes a GL fence at the end of every frame and keeps it for
# a buffer swap that only its own windows do (fixed upstream after 0.41), so it never deletes it.
# On the Pi each fence holds a file descriptor: about 4 minutes of live video used up all 1024,
# after which Mesa failed every frame ("Export failed") and the app crashed. glFenceSync goes
# through _fence_sync, which notes the newest fence; after each frame _Renderer deletes the
# frame's last one, which is that end-of-frame fence (mpv makes it after everything else).
_FenceSyncFn = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint)
_DeleteSyncFn = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
_gl = {"fence": None, "delete": None, "last": None}

# glibc keeps memory freed by mpv's threads (each video's packets and frames) in per-thread
# arenas, fragmented, rather than giving it back: measured, a player's resident memory grew
# from 224 to 395 MB over 8 videos. Fewer arenas, and a trim as each new file starts: it
# stays at ~210-320.
try:
    _libc = ctypes.CDLL("libc.so.6")
    _libc.mallopt(-8, 2)  # M_ARENA_MAX (for arenas made from now on)
except (OSError, AttributeError):
    _libc = None


def _trim():
    """Give the memory freed since back to the system (in a thread: it can take a while)."""
    if _libc is not None:
        threading.Thread(target=_libc.malloc_trim, args=(0,), daemon=True).start()


def _fence_sync(condition, flags):
    fence = _gl["fence"](condition, flags)
    _gl["last"] = fence
    return fence


_fence_sync_fn = _FenceSyncFn(_fence_sync)


def _get_proc_address(_ctx, name):
    addr = _egl.eglGetProcAddress(name) or 0
    if name == b"glFenceSync" and addr:
        _gl["fence"] = _FenceSyncFn(addr)
        return ctypes.cast(_fence_sync_fn, ctypes.c_void_p).value
    if name == b"glDeleteSync" and addr:
        _gl["delete"] = _DeleteSyncFn(addr)
    return addr


def _drop_frame_fence():
    fence, _gl["last"] = _gl["last"], None
    if fence and _gl["delete"]:
        _gl["delete"](fence)


_proc_fn = mpv.MpvGlGetProcAddressFn(_get_proc_address)

# How mpv draws each frame (Settings → Display and sound → Video drawing). mpv's own defaults
# use scaling filters made for desktop graphics cards: on 1080p60 Twitch they kept the Pi 5's
# GPU ~86% busy, so frames missed their slot (stutter) and the chip ran hot (fan at full).
# "fast" is mpv's fast profile plus bilinear chroma; "quality" puts back mpv's defaults.
FAST = {
    "scale": "bilinear",
    "dscale": "bilinear",
    "cscale": "bilinear",
    "dither": "no",
    "correct-downscaling": "no",
    "linear-downscaling": "no",
    "sigmoid-upscaling": "no",
    "hdr-compute-peak": "no",
}
_DEBUG = bool(os.environ.get("COUCHBOX_MPV_LOG"))  # also: what draws after a seek (MpvVideo._debug)
# mpv's render call can wait for the picture's moment (its default: the picture handed over 50 ms
# early, the call held until it's due). It draws on Qt's thread here, so that held the whole app:
# over a 24-a-second video the controls and the focus moved 24 times a second too, and a key
# waited up to 42 ms (measured: 31-36 ms of every frame inside mpv's render). Now mpv hands the
# picture over when it's due and the call returns at once; it shows with the screen's next
# frame, as before. COUCHBOX_MPV_BLOCK=1: mpv's default again (to compare).
BLOCK = os.environ.get("COUCHBOX_MPV_BLOCK") == "1"
_players = weakref.WeakSet()
# Seeks to the keyframe at or before the spot (COUCHBOX_MPV_KEYFRAME_SEEKS=1, the YouTube app): a
# precise one decodes from that keyframe up to the second asked for, in software on the Pi
# (H.264): 1.5-2 s more for a resumed start or a 10 s skip. Back to 0 stays exact.
KEYFRAMES = os.environ.get("COUCHBOX_MPV_KEYFRAME_SEEKS") == "1"
TIMING = None  # an app's timing hook (couchbox-yt: yttiming.note): how long a file takes to show
_live = {}  # the playback settings (playback.LIVE), followed while the app runs


def _settings_changed(changed):
    """Follow the settings while the app runs, so a change shows on the playing video."""
    _live.update(changed)
    for p in list(_players):
        p.apply_settings(changed)


def _follow_rate(ref):
    """Once a second, show the player's state to its refresh-rate Follower (it may switch the
    TV: kscreen-doctor, here rather than on Qt's thread). Ends with the player."""
    while True:
        time.sleep(1)
        p = ref()
        if p is None or p._closed:
            return
        try:
            p._rate.step(playback.snapshot(p._get), passive=p._live_cam, shown=p._shown)
        except Exception:  # noqa: BLE001
            pass
        del p


@atexit.register
def _put_rate_back():
    """The app is quitting: Settings' mode again, if a player here switched (a guard process
    does it should the app be killed instead)."""
    for p in list(_players):
        p._rate.close()


class _Renderer(QQuickFramebufferObject.Renderer):
    def __init__(self, item):
        super().__init__()
        self.item = item
        self.ctx = None

    def createFramebufferObject(self, size):
        fmt = QOpenGLFramebufferObjectFormat()
        fmt.setAttachment(QOpenGLFramebufferObject.CombinedDepthStencil)
        # keep a Python reference: Qt Quick uses it after this returns
        self.fbo = QOpenGLFramebufferObject(size, fmt)
        return self.fbo

    def render(self):
        if self.ctx is None:
            self.ctx = mpv.MpvRenderContext(self.item.mpv, "opengl", opengl_init_params={"get_proc_address": _proc_fn})
            self.ctx.update_cb = self.item._on_update
        fbo = self.framebufferObject()
        _gl["last"] = None
        # render.h: mpv_render_context_update() after each update callback, before rendering
        new = self.ctx.update()
        self.item._debug(f"render {fbo.width()}x{fbo.height()} new-frame={new}")
        it = self.item
        self.ctx.render(flip_y=False, opengl_fbo={"w": fbo.width(), "h": fbo.height(), "fbo": fbo.handle()}, block_for_target_time=BLOCK)
        if it._await_frame == "render":  # this file's first picture is drawn: what covers it can go
            it._await_frame = ""
            it._prop.emit("frame", True)
            if TIMING and it._t_loaded:
                t = time.monotonic()
                TIMING("frame", open=round((it._t_loaded - it._t_load) * 1000), frame=round((t - it._t_loaded) * 1000), start=it._t_start)
                it._t_load = it._t_loaded = 0.0
        _drop_frame_fence()
        if QQuickOpenGLUtils:
            QQuickOpenGLUtils.resetOpenGLState()

    def __del__(self):
        if self.ctx is not None:
            self.ctx.free()


class MpvVideo(QQuickFramebufferObject):
    frameReady = Signal()
    positionChanged = Signal()
    durationChanged = Signal()
    seekableChanged = Signal()
    pausedChanged = Signal()
    bufferingChanged = Signal()
    endedChanged = Signal()
    tracksChanged = Signal()
    subtitleChanged = Signal()
    subTextChanged = Signal()
    errorChanged = Signal()
    hasFrameChanged = Signal()
    _prop = Signal(str, object)  # from mpv's thread to Qt's

    def __init__(self, parent=None):
        super().__init__(parent)
        mute = os.environ.get("COUCHBOX_MUTE") == "1"
        # hardware decoding only for HEVC (the Pi 5's decoder); H.264 in software on 4 threads
        self.mpv = mpv.MPV(
            vo="libmpv",
            hwdec="drm-copy",
            hwdec_codecs="hevc",
            vd_lavc_threads=4,
            vd_lavc_dr="yes",
            # local playlists (nebula.py writes one with the streams it picked) may
            # point at https segments
            demuxer_lavf_o="protocol_whitelist=[file,http,https,tcp,tls,crypto,data]",
            # HTTP: an app's own options (COUCHBOX_MPV_HTTP, ffmpeg's: the YouTube app's ranged requests)
            **({"stream_lavf_o": os.environ["COUCHBOX_MPV_HTTP"]} if os.environ.get("COUCHBOX_MPV_HTTP") else {}),
            keep_open="yes",
            idle="yes",
            osc="no",
            osd_bar="no",  # the apps draw their own progress bars (mpv's showed on seeks, mid-screen)
            input_default_bindings="no",
            ytdl="no",
            cache="yes",
            demuxer_max_bytes=(os.environ.get("COUCHBOX_MPV_CACHE") or "120MiB,30MiB").split(",")[0],
            demuxer_max_back_bytes=(os.environ.get("COUCHBOX_MPV_CACHE") or "120MiB,30MiB").split(",")[-1],
            hls_bitrate="max",
            sub_auto="no",
            slang="en,eng",
            sid="no",
            sub_font_size=44,
            sub_border_size=3,
            sub_margin_y=60,
            sub_create_cc_track="yes",  # live captions (CEA-608) when a stream has them
            audio_display="no",
            ao="null" if mute else "pipewire,pulse,alsa",
            msg_level="all=warn",
            log_handler=(lambda lvl, comp, msg: print(f"mpv {lvl} {comp}: {msg.strip()}", flush=True))
            if os.environ.get("COUCHBOX_MPV_LOG")
            else None,
        )
        if not BLOCK:
            try:
                self.mpv["video-timing-offset"] = 0  # each picture handed over when it's due (BLOCK, above)
            except Exception:  # noqa: BLE001  (an mpv without the option: early, as before)
                pass
        if os.environ.get("COUCHBOX_MPV_SUB_CLEAR") == "1":
            # the streaming apps' subtitles: after a skip back, mpv read the same lines again and
            # showed them twice (three times after two skips); it forgets them at each seek instead
            try:
                self.mpv["sub-clear-on-seek"] = "yes"
            except Exception:  # noqa: BLE001
                pass
        self._sub_qml = os.environ.get("COUCHBOX_MPV_SUB_QML") == "1"
        if self._sub_qml:
            # QML renders captions itself from mpv's observed sub-text property (full YouTube TV
            # caption customization + smooth vertical gliding + live preview); mpv still decodes
            # WebVTT and live CEA-608 tracks frame-accurately while hiding its own OSD drawing.
            try:
                self.mpv.sub_visibility = False
            except Exception:  # noqa: BLE001
                pass
        elif os.environ.get("COUCHBOX_MPV_SUB_BOX") == "1":
            # an app's caption look, the YouTube app's as VacuumTube draws them (measured at 1080p):
            # Roboto at 48 px on a solid black box, lines left-aligned from 441 px in, the last one
            # 54 px off the bottom (mpv's sizes are for a 720-line screen: two thirds of those)
            try:
                for k, v in {
                    "sub-font": "Roboto",
                    "sub-font-size": 42,
                    "sub-border-style": "background-box",  # (a box a line: ytstream.lines_apart)
                    "sub-border-size": 0,  # (the box's padding: none, as YouTube's)
                    "sub-back-color": "#FF000000",
                    "sub-shadow-offset": 0,
                    "sub-align-x": "left",
                    "sub-justify": "left",
                    "sub-margin-x": 222,
                    "sub-margin-y": 36,
                }.items():
                    self.mpv[k] = v
            except Exception:  # noqa: BLE001  (an mpv without these: as before)
                pass
        self._dbg_until = 0.0  # COUCHBOX_MPV_LOG: log renders and updates until then (after a seek)
        self._t_load = 0.0  # loadfile (TIMING): until the file is loaded, then its first picture
        self._t_loaded = 0.0
        self._t_start = 0
        self._loads = 0  # files loaded (loadWith)
        self._preloaded = None  # (url, start) of the file preload() opened, paused
        self._previewing = False  # ... and preview() moved since: it isn't at its start any more
        self._pictured = False  # mpv has a picture of the file loaded last
        self._leaving = False  # going back to a file's start: positions still come from the place it leaves
        self._start_as = ""  # OK came before mpv had opened the preloaded file: its pause then, "no" or "yes"
        self._rate_was = True
        # the sound off by the viewer (toggleMute): never read back from mpv, whose mute is also on
        # for files opened muted (warmUp's, preload's) while they're loaded
        self._muted = False
        self._pos_pending = False  # a position update is due (they're passed on 10 times a second)
        self._pos = 0.0
        self._dur = 0.0
        self._seekable = False
        self._paused = False
        self._buffering = False
        self._ended = False
        self._tracks = []
        self._sid = 0
        self._sub_text = ""
        self._error = ""
        # a new file's first picture: until it's drawn the item still holds the file before's last
        # one, so the apps cover it (hasFrame). "restart": waiting for mpv to have the picture,
        # "render": for the next render to draw it, "": drawn
        self._has_frame = False
        self._await_frame = ""
        self._queued = None  # the last command given to mpv without waiting for it (_queue)
        self._warm_at = -1  # warmUp's clip is what's loaded while _loads is still this
        self._closed = False
        self._live_cam = False  # loadLive(): a camera (never takes the TV's mode from another player)
        self._shown = True  # the item is visible (apps hide it when the player page isn't on top)
        self.visibleChanged.connect(self._on_visible)
        self._rate = playback.Follower(who=f"player-{id(self)}", on_claim=playback.start_guard)
        self._quality = {}  # mpv's defaults, as text for "set" (cscale's default "" reads back as 0)
        for k in FAST:
            try:
                v = self.mpv[k]
                self._quality[k] = "yes" if v is True else "no" if v is False else str(v or "")
            except Exception:  # noqa: BLE001  (an mpv without the option)
                pass
        if not _live:
            _live.update(playback.live_settings())
            threading.Thread(target=playback.watch_settings, args=(_settings_changed,), daemon=True).start()
        _players.add(self)
        self.apply_settings(_live)
        threading.Thread(target=_follow_rate, args=(weakref.ref(self),), daemon=True).start()
        self.frameReady.connect(self.update, Qt.QueuedConnection)
        self._prop.connect(self._on_prop, Qt.QueuedConnection)
        for name in ("time-pos", "duration", "seekable", "pause", "paused-for-cache", "eof-reached", "track-list", "sid", "sub-text"):
            self.mpv.observe_property(name, lambda n, v: self._prop.emit(n, v))

        @self.mpv.event_callback("file-loaded")
        def _loaded(ev):
            self._pictured = False
            if self._t_load and not self._t_loaded:
                self._t_loaded = time.monotonic()

        @self.mpv.event_callback("playback-restart")
        def _restarted(ev):
            self._pictured = True
            self._prop.emit("restarted", None)  # (after the positions it left behind)
            if self._await_frame == "restart":
                self._await_frame = "render"
                self.frameReady.emit()

        @self.mpv.event_callback("end-file")
        def _end(ev):
            # reason 4 is an error (0 EOF, 2 stop, 3 quit, 5 redirect)
            reason = getattr(getattr(ev, "data", None), "reason", None)
            if reason == 4 or str(reason).lower().endswith("error"):
                self._prop.emit("error", "This video couldn't be played.")

    def createRenderer(self):
        self._renderer = _Renderer(self)  # kept alive for Qt Quick (it owns it in C++)
        return self._renderer

    @Slot()
    def _quiet(self):
        try:
            self.mpv["msg-level"] = "all=warn"
        except Exception:  # noqa: BLE001
            pass

    @Slot()
    def _emit_pos(self):
        self._pos_pending = False
        self.positionChanged.emit()

    @Slot(str, object)
    def _on_prop(self, name, value):
        if name == "restarted":
            self._leaving = False
            if self._previewing or self._start_as:
                # preview() or OK may have come before mpv opened the file, whose own options (preload:
                # paused, silent) then undid what they asked: once more, now that it's open
                if self._start_as:
                    self._queue("set", "mute", "yes" if self._muted else "no")
                self._queue("set", "pause", self._start_as or "no")
                self._start_as = ""
        elif name == "time-pos":
            if self._leaving:
                return
            # every frame's position, passed on at most every 100 ms (each one re-evaluates the
            # player's clock, bar and SponsorBlock check: dozens a second while a start decodes)
            self._pos = float(value or 0)
            if not self._pos_pending:
                self._pos_pending = True
                QTimer.singleShot(100, self._emit_pos)
            self._debug("time-pos")
        elif name == "duration":
            self._dur = float(value or 0)
            self.durationChanged.emit()
        elif name == "seekable":
            self._seekable = bool(value)
            self.seekableChanged.emit()
        elif name == "pause":
            self._paused = bool(value)
            self.pausedChanged.emit()
        elif name == "paused-for-cache":
            self._buffering = bool(value)
            self.bufferingChanged.emit()
        elif name == "eof-reached":
            self._ended = bool(value)
            self.endedChanged.emit()
        elif name == "track-list":
            self._tracks = [
                {"id": t.get("id"), "title": t.get("title") or t.get("lang") or f"Track {t.get('id')}", "lang": t.get("lang") or ""}
                for t in (value or [])
                if t.get("type") == "sub"
            ]
            self.tracksChanged.emit()
        elif name == "sid":
            self._sid = int(value) if isinstance(value, int) else 0
            if not self._sid and self._sub_text:
                self._sub_text = ""
                self.subTextChanged.emit()
            self.subtitleChanged.emit()
        elif name == "sub-text":
            txt = str(value or "")
            if txt != self._sub_text:
                self._sub_text = txt
                self.subTextChanged.emit()
        elif name == "error":
            self._error = value
            self.errorChanged.emit()
        elif name == "frame":
            if not self._await_frame and not self._has_frame:
                self._has_frame = True
                self.hasFrameChanged.emit()

    @Slot()
    def _on_visible(self):
        self._shown = self.isVisible()  # (Qt's thread; the Follower's thread reads it)

    def _get(self, name):
        # a property, as attribute access reads it (mpv[name] would read the option of that name:
        # options/path and options/estimated-vf-fps don't exist, so the Follower saw nothing)
        return getattr(self.mpv, name.replace("-", "_"))

    def apply_settings(self, changed):
        """Playback settings (all of them at start, then each change) on this player."""
        if "video.drawing" in changed:
            self.set_drawing(_live["video.drawing"])
        test = os.environ.get("COUCHBOX_MUTE") == "1"  # someone's watching the TV: leave its mode and sound be
        if "video.match_rate" in changed:
            self._rate.set_enabled(bool(_live["video.match_rate"]) and not test)
        if "audio.night_mode" in changed:
            self._set("af", playback.night_filter(bool(_live["audio.night_mode"])))
        if ("audio.passthrough" in changed or "audio.night_mode" in changed) and not test:
            # mpv starts the audio decoder again, so a playing video changes at once
            codecs = playback.tv_codecs() if _live["audio.passthrough"] == "on" else []
            self._set("audio-spdif", playback.spdif(_live["audio.passthrough"], bool(_live["audio.night_mode"]), codecs))

    def _set(self, k, v):
        try:
            self.mpv.command("set", k, v)
        except Exception:  # noqa: BLE001
            pass

    def set_drawing(self, mode):
        for k, v in (FAST if mode == "fast" else self._quality).items():
            if k in self._quality:
                try:
                    self.mpv.command("set", k, v)
                except Exception:  # noqa: BLE001
                    pass
        self.frameReady.emit()  # redraw (from any thread)

    # ------------------------------------------------------------------ QML API
    @Slot(str, float)
    def load(self, url, start):
        self.loadWith(url, start, "")

    @Slot(str, float, str)
    def loadWith(self, url, start, options):
        """load() with mpv options for this file only, in mpv's syntax ("a=1,b=%5%x,y,z"): the
        YouTube app gives a live stream's sound as audio-file=%LEN%URL. The file preload() has
        ready: it just plays (from start)."""
        if self._preloaded and self._preloaded[0] == url:
            return self._play_preloaded(start)
        self._settle()
        self._cancel_preload()
        self._live_cam = False
        self._ended = False
        self._error = ""
        self.endedChanged.emit()
        opts = ([f"start={int(start)}"] + (["hr-seek=no"] if KEYFRAMES else [])) if start > 0 else []
        # playing, for this file: a preload it replaces ends after the pause = False below, and
        # mpv then puts back the pause it had before that preload (the YouTube app's first video
        # after Home, other than the focused card, stayed paused at 0:00)
        opts.append("pause=no")
        if options:
            opts.append(options)  # as given: its %LEN% quoting may hold commas
        self._t_load, self._t_loaded, self._t_start = time.monotonic(), 0.0, int(start)
        self._loads += 1
        if TIMING and _DEBUG:  # what mpv does while it opens the file (connecting, reading, probing): 4 s of it
            try:
                self.mpv["msg-level"] = "all=warn,cplayer=v,stream=v,demux=v,ffmpeg=v,lavf=v"
                QTimer.singleShot(4000, self._quiet)
            except Exception:  # noqa: BLE001
                pass
        QTimer.singleShot(2000, _trim)  # the file before's buffers, freed by now
        self._new_file()
        self.mpv.command("loadfile", url, "replace", -1, ",".join(opts))
        self.mpv.pause = False

    @Slot(str)
    def loadLive(self, url):
        """A live camera (an endless fMP4 stream): small buffers, start as soon as there's a frame.
        The options are per file, so later load()s play as before."""
        self._settle()
        self._live_cam = True
        self._ended = False
        self._error = ""
        self.endedChanged.emit()
        opts = "cache=no,demuxer-readahead-secs=0,demuxer-lavf-analyzeduration=0.5,demuxer-lavf-probesize=65536,video-latency-hacks=yes"
        self._loads += 1
        self._new_file()
        self.mpv.command("loadfile", url, "replace", -1, opts)
        self.mpv.pause = False

    @Slot(str)
    def addSubtitle(self, url):
        try:
            self.mpv.command("sub-add", url, "auto")
        except Exception:
            pass

    @Slot(str, str)
    def addSubtitleTrack(self, url, title):
        """A subtitle file (the YouTube app's captions), shown at once."""
        try:
            self.mpv.command("sub-add", url, "select", title or "Captions")
        except Exception:
            pass

    @Slot(float)
    def setSpeed(self, speed):
        try:
            self._queue("set", "speed", max(0.25, min(4.0, speed)))
        except Exception:
            pass

    @Slot()
    def togglePause(self):
        if self._start_as:
            return self.setPaused(self._start_as == "no")
        self._settle()
        self.mpv.pause = not self.mpv.pause

    @Slot(bool)
    def setPaused(self, p):
        if self._start_as:
            self._start_as = "yes" if p else "no"
        self._settle()
        self.mpv.pause = p

    @Slot(result=bool)
    def toggleMute(self):
        """Sound off or on again (a keyboard's M); returns whether it's off now."""
        try:
            self._muted = not self._muted
            self._settle()
            self.mpv.mute = self._muted
            return self._muted
        except Exception:  # noqa: BLE001
            return False

    @Slot(float)
    def seek(self, delta):
        # back past the start: to 0 exactly (a relative seek before the start of a stream made of
        # a video and a sound track, the YouTube app's EDL, can leave no picture while paused)
        self._settle()
        try:
            if self._pos + delta < 0.5:
                self.mpv.command("seek", 0, "absolute+exact")
            else:
                exact = "relative+keyframes" if KEYFRAMES else "relative+exact"
                self.mpv.command("seek", delta, exact if abs(delta) < 15 else "relative+keyframes" if KEYFRAMES else "relative")
        except Exception:
            pass
        self._after_seek(f"seek {delta:+g} from {self._pos:.1f}")

    @Slot(float)
    def seekTo(self, pos):
        self._settle()
        try:
            self.mpv.command("seek", pos, "absolute+keyframes" if KEYFRAMES else "absolute")
        except Exception:
            pass
        self._after_seek(f"seek to {pos:.1f} from {self._pos:.1f}")

    @Slot(float, result=bool)
    def seekToCue(self, seconds):
        """Seek a confirmed caption to its source time without changing playback state."""
        self._settle()
        try:
            if not self._has_frame or not self.mpv.seekable or not 0 <= seconds < self._dur:
                return False
            self.mpv.command("seek", seconds, "absolute+exact")
        except Exception:  # noqa: BLE001 - the stream may have ended or been replaced
            return False
        self._after_seek(f"seek to caption at {seconds:.3f}")
        return True

    def _after_seek(self, what):
        """Paused, nothing plays on to draw the new picture: ask Qt to draw it again a few times
        while mpv decodes it (the TV showed black after a paused seek). COUCHBOX_MPV_LOG=1: log
        what happens for the next 4 s (mpv's update calls, our renders, the position)."""
        self._dbg_until = time.monotonic() + 4
        self._debug(f"{what} paused={self._paused}")
        if self._paused:
            for ms in (60, 200, 450, 900, 1600, 2500):
                QTimer.singleShot(ms, self.update)

    def _on_update(self):
        """mpv's render update callback (from mpv's thread): Qt draws the next frame."""
        self._debug("update-cb")
        self.frameReady.emit()

    def _new_file(self, wait="restart"):
        """A file is about to replace what's shown (or nothing will be): no picture of its own yet."""
        self._leaving = False
        self._start_as = ""
        self._await_frame = wait
        if self._has_frame:
            self._has_frame = False
            self.hasFrameChanged.emit()

    def _debug(self, msg):
        if _DEBUG and time.monotonic() < self._dbg_until:
            print(f"mpv-debug {time.monotonic():.3f} pos={self._pos:.2f} {msg}", flush=True)

    def _queue(self, *command):
        """Give mpv a command without waiting for it: while a file moves, mpv may itself wait for this
        thread to draw its picture (setLoop() after OK on a card that was moving: 0.4 s of nothing
        moving, measured). Queued ones keep their order; one that isn't queued can overtake them
        (measured too), so what depends on them calls _settle() first."""
        self._queued = self.mpv.command_async(*command)

    def _settle(self):
        """Until mpv has done what's queued (at once, but for a moment after a preview)."""
        queued, self._queued = self._queued, None
        if queued is not None:
            try:
                queued.result(1.0)
            except Exception:  # noqa: BLE001  (refused, or mpv is closing)
                pass

    @Slot(int)
    def setSubtitle(self, sid):
        self.mpv.sid = sid if sid > 0 else "no"

    @Slot(str)
    def setRatePolicy(self, policy):
        """An app's frame rate matching: "off", "film" (24 and 25 fps films only) or "always"
        (the default, for the apps that don't say)."""
        self._rate.set_policy(policy)

    @Slot(bool)
    def setRateHold(self, on):
        """An app's player is open (on) or closed: while open, the TV keeps its rate between
        videos; closed, Settings' mode comes back a few seconds later."""
        self._rate.set_hold(on)

    @Slot(result=float)
    def cacheTime(self):
        """How far mpv has read ahead (demuxer-cache-time, the video's seconds; 0 when nothing)."""
        if not self._has_frame:  # (asked now, mpv may keep this thread waiting: _queue)
            return 0.0
        try:
            return float(self.mpv.demuxer_cache_time or 0)
        except Exception:  # noqa: BLE001
            return 0.0

    @Slot(bool)
    def setSubtitleShown(self, on):
        """Captions shown (or kept, hidden, under something drawn over them)."""
        if self._sub_qml:
            return
        try:
            self._queue("set", "sub-visibility", "yes" if on else "no")
        except Exception:  # noqa: BLE001
            pass

    @Slot(bool)
    def setLoop(self, on):
        """Repeat the current file (YouTube's Repeat toggle)."""
        try:
            self._queue("set", "loop-file", "inf" if on else "no")
        except Exception:  # noqa: BLE001
            pass

    @Slot(result="QVariantMap")
    def stats(self):
        """Playback diagnostics for the player's Stats for nerds overlay."""

        def _g(prop, default=None):
            try:
                v = getattr(self.mpv, prop)
                return default if v is None else v
            except Exception:  # noqa: BLE001
                return default

        vp = _g("video_params", {}) or {}
        st = _g("demuxer_cache_state", {}) or {}
        pos = float(_g("time_pos", 0) or 0)
        cache_time = float(_g("demuxer_cache_time", 0) or 0)
        cache_sec = float(_g("demuxer_cache_duration", 0) or st.get("cache-duration") or max(0.0, cache_time - pos))
        vcodec = str(_g("video_format") or _g("video_codec") or "")
        acodec = str(_g("audio_codec_name") or _g("audio_codec") or "")
        return {
            "videoInfo": self.videoInfo(),
            "vcodec": vcodec,
            "acodec": acodec,
            "width": int(vp.get("w") or 0),
            "height": int(vp.get("h") or 0),
            "fps": round(float(_g("container_fps", 0) or _g("estimated_vf_fps", 0) or 0), 2),
            "dropped": int(_g("frame_drop_count", 0) or 0),
            "cacheSec": round(max(0.0, cache_sec), 1),
            "cacheMb": round(float(st.get("fw-bytes") or st.get("total-bytes") or 0) / (1024 * 1024), 1),
            "speed": float(_g("speed", 1.0) or 1.0),
        }

    @Slot(int)
    def setSubtitlePosition(self, percent):
        """Where subtitles sit (100: the bottom); raised while the controls are showing."""
        self._queue("set", "sub-pos", max(0, min(150, percent)))

    @Slot(result=str)
    def subText(self):
        """The caption on screen now ("" when none): the box check's proof that captions show."""
        if not self._has_frame:
            return ""
        try:
            return str(self.mpv.sub_text or "")[:200]
        except Exception:  # noqa: BLE001
            return ""

    # ---------------------------------------------------------------- one file ready to play
    PRELOAD_CACHE = "4MiB"  # what's read ahead of a preloaded file (no more: it may never play)

    @Slot(result=str)
    def videoInfo(self):
        """What mpv decodes now: "1920x1080@24 h264" ("" until its first picture): checks and reports."""
        if not self._has_frame:  # (asked now, mpv may keep this thread waiting: _queue)
            return ""
        try:
            vp = self.mpv.video_params or {}
            fps = self.mpv.container_fps or self.mpv.estimated_vf_fps or 0
            if not vp.get("w"):
                return ""
            return f"{vp.get('w')}x{vp.get('h')}@{round(fps)} {self.mpv.video_codec or ''}".strip()
        except Exception:  # noqa: BLE001
            return ""

    @Slot(str, float, str)
    def preload(self, url, start, options):
        """Open url (paused, muted, from start, reading little ahead), so loadWith() of the same
        url only has to play it: the YouTube app's focused card, before OK. The TV's refresh rate
        isn't followed meanwhile. One file at most; a real load replaces it."""
        if self._preloaded and self._preloaded[0] == url:
            return
        if not self._preloaded and not self._ended and not self._paused and self._pos > 0 and self._loads != self._warm_at:
            return  # something plays (not warmUp's clip): leave it
        self._settle()
        if not self._preloaded:
            self._rate.suspend(True)  # (not looked at, and the TV not put back for it either)
        opts = ([f"start={int(start)}"] + (["hr-seek=no"] if KEYFRAMES else [])) if start > 0 else []
        opts += ["pause=yes", "mute=yes", f"demuxer-max-bytes={self.PRELOAD_CACHE}"]
        if options:
            opts.append(options)
        try:
            self.mpv.command("loadfile", url, "replace", -1, ",".join(opts))
            self._preloaded = (url, float(start))
            self._previewing = self._pictured = False
            self._start_as = ""
            self._loads += 1
        except Exception:  # noqa: BLE001
            self._preloaded = None

    PREVIEW_CACHE = "16MiB"  # ... and of one that moves in its card

    @Slot(str, result=bool)
    def preview(self, url):
        """Move the file preload() has ready, still without sound: the YouTube app's focused card on
        Home. hasFrame says when its picture is drawn; loadWith() of the same url then plays it from
        where it's asked to, as after a preload. False when this file isn't the one ready."""
        if not self._preloaded or self._preloaded[0] != url:
            return False
        self._cover()
        self._previewing = True
        try:
            self._queue("set", "demuxer-max-bytes", self.PREVIEW_CACHE)
            self._queue("set", "pause", "no")
        except Exception:  # noqa: BLE001
            pass
        self.frameReady.emit()
        return True

    @Slot()
    def endPreview(self):
        """The card lost the focus, or OK was pressed: its video waits at its start again, as preload()
        left it (one being watched by now is left alone)."""
        if not self._preloaded or not self._previewing:
            return
        self._previewing = False
        self._new_file("restart")  # (the picture it left at counts no more)
        self._queue("set", "pause", "yes")
        self._to_start(self._preloaded[1])

    def _to_start(self, start):
        self._pictured = False
        self._leaving = True
        self._pos = float(start)  # (the player's clock shows it from here on, not the place left)
        self.positionChanged.emit()
        self._queue("seek", start, "absolute+keyframes" if KEYFRAMES else "absolute")

    def _cover(self):
        """The file's picture is covered until it's drawn: on the next render when mpv has it, else once
        it does (it may come from mpv's thread in between: looked at again)."""
        self._new_file("restart")
        if self._pictured:
            self._await_frame = "render"

    @Slot()
    def cancelPreload(self):
        self._cancel_preload(stop=True)

    def _cancel_preload(self, stop=False):
        if not self._preloaded:
            return
        self._preloaded = None
        self._previewing = False
        self._rate.suspend(False)
        if stop:
            self._settle()
            try:
                self.mpv.command("stop")
            except Exception:  # noqa: BLE001
                pass

    def _play_preloaded(self, start):
        _, at = self._preloaded
        far = self._previewing or abs(start - at) > 5  # (a preview has moved on, without sound)
        opening = not self._pictured and not self._leaving
        self._preloaded = None
        self._previewing = False
        self._ended = False
        self._error = ""
        self.endedChanged.emit()
        self._t_load, self._t_loaded, self._t_start = time.monotonic(), time.monotonic(), int(start)
        # its picture is mpv's already (it opened paused): drawn on the next render, unless a seek
        # far from where it opened has to decode another first
        if far:
            self._pictured = False
        leaving = self._leaving  # (its preview just ended: still on the way back)
        self._cover()
        self._leaving = leaving
        self._start_as = "no" if opening else ""
        cache = (os.environ.get("COUCHBOX_MPV_CACHE") or "120MiB,30MiB").split(",")[0]
        self._queue("set", "demuxer-max-bytes", cache)
        # the viewer's mute: not what mpv had then, which may be warmUp's
        self._queue("set", "mute", "yes" if self._muted else "no")
        if far:
            self._to_start(start)
        self._queue("set", "pause", "no")
        self._rate.suspend(False)
        self.frameReady.emit()

    @Slot()
    def warmUp(self):
        """A moment of black and silence, muted, while nothing plays: mpv's video output and render
        context, its decoders and the sound output made before the first real video needs them
        (its first open on the box took 1.1 s, later ones ~0.26)."""
        if self._preloaded:  # the file waiting under a card does as well (and stays: OK plays it)
            return
        a = "av://lavfi:anullsrc=d=0.5"
        try:
            self.mpv.command("loadfile", "av://lavfi:color=c=black:s=16x16:r=10:d=0.5", "replace", -1, f"audio-file=%{len(a)}%{a},mute=yes")
            self.mpv.pause = False
            self._warm_at = self._loads
            QTimer.singleShot(2500, self._warm_done)
        except Exception:  # noqa: BLE001
            pass

    @Slot()
    def _warm_done(self):
        if self._loads == self._warm_at:  # (no real video since)
            try:
                self.mpv.command("stop")
            except Exception:  # noqa: BLE001
                pass

    @Slot()
    def stop(self):
        self._settle()
        self._cancel_preload()
        self._new_file("")
        self.mpv.command("stop")
        QTimer.singleShot(1000, _trim)

    @Slot()
    def shutdown(self):
        self._closed = True
        self._rate.close()
        self.mpv.terminate()

    position = Property(float, lambda s: s._pos, notify=positionChanged)
    seekable = Property(bool, lambda s: s._seekable, notify=seekableChanged)
    duration = Property(float, lambda s: s._dur, notify=durationChanged)
    paused = Property(bool, lambda s: s._paused, notify=pausedChanged)
    buffering = Property(bool, lambda s: s._buffering, notify=bufferingChanged)
    ended = Property(bool, lambda s: s._ended, notify=endedChanged)
    subtitles = Property("QVariantList", lambda s: s._tracks, notify=tracksChanged)
    subtitle = Property(int, lambda s: s._sid, notify=subtitleChanged)
    subTextValue = Property(str, lambda s: s._sub_text, notify=subTextChanged)
    error = Property(str, lambda s: s._error, notify=errorChanged)
    hasFrame = Property(bool, lambda s: s._has_frame, notify=hasFrameChanged)
