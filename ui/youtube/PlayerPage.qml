// The player, laid out as YouTube's TV app's: the title (up to 2 lines) and channel top left; the
// time and chapter, the progress bar (cut into the video's chapters, with SponsorBlock markers)
// and the length; the controls (channel, Description, bell/Subscribe | prev, play/pause, next |
// like, dislike, comments, save | captions, caption size, settings) with focused button tooltips; and
// the related videos under them, rows of three.
// The remote, as YouTube's TV app has it:
//   OK            with the controls hidden: show them (it doesn't pause); on them: the focused one;
//                 on the bar: pause and play
//   Left / Right  hidden: the controls, on the bar, the video playing on. On the bar: a marker moves
//                 10 s a press (faster while held) with the picture of that moment, the video waiting;
//                 OK plays from there, Back or Down plays on from where it was
//   Up / Down     hidden: controls on Play / Pause; Down again: related videos; Up from the controls:
//                 the bar; Up there: back to the video, or with the marker moved the chapters
//   Rewind / Fast-forward, and skips by voice: at once (10 s; a pill says how far)
//   Back          from related to controls, then hide them, then leave the player
// Description and comments open beside the video; the settings menu has Quality, Playback speed,
// Captions (with full Caption style customization + live preview + Auto-translated), Audio track,
// Autoplay next video, Repeat, and Stats for nerds.
import QtQuick
import QtQuick.Controls
import CouchKit

FocusScope {
    id: player
    property bool castOwned: false
    objectName: "player"
    // the controls' keys land here (the player handles them): the focus comes back to it, not
    // to whichever panel or row had it last
    Item { id: ctl; objectName: "controls"; focus: true }
    function focusDetail() { return {mode: mode, button: (controls[button] || {}).key || "", panel: panel, position: Math.round(pos), positionMs: Math.round(video.position * 1000), scrub: Math.round(scrub), dvrBehind: Math.round(dvrBehind), liveTarget: Math.round(liveTarget), paused: !!video.paused, row: related.index, rows: related.count,
                                          captions: captionsOn, captionSize: sizePicker.savedSize, previewSize: sizePicker.open ? sizePicker.previewSize : "",
                                          speed: speed, live: live, ending: ending, end: ending ? endScreen.focusDetail() : null, videoId: videoId,
                                          repeat: repeatVideo, stats: statsOn,
                                          card: panel === "description" ? description.index : -1, description: panel === "description" ? description.focusDetail() : null,
                                          moment: panel === "moments" ? {zone: moments.zone, count: moments.rows.length, selected: moments.selected, loading: moments.loading || moments.running} : null,
                                          subscribed: !!v.subscribed, startAt: Math.round(startAt), duration: Math.round(video.duration || 0),
                                          height: s ? Math.min(s.height || 0, s.width || s.height || 0) : 0, fps: s ? Math.round(s.fps || 0) : 0,
                                          itags: s ? (s.itags || []).join("+") : "", audio: s ? s.audio || "" : "", decoded: video.videoInfo(), message: message, signInOffer: signInOffer,
                                          panelItem: panel && panel !== "description" && panel !== "comments" ? ((optionsFor(panel)[sidePanel.index] || {}).label || "") : "",
                                          comments: panel === "comments" ? comments.focusDetail() : null, subText: video.subText ? video.subText() : ""}; }
    // the position, read four times a second as well as on mpv's notices: the clock and the bar
    // follow from the first frame
    property real pos: video.position
    Timer { interval: 250; repeat: true; running: player.ownsPlayback && player.visible && !!player.s
            onTriggered: { player.pos = video.position; if (player.mode !== "hidden") player.cached = video.cacheTime(); } }
    property real cached: 0                    // how far mpv has read ahead (the bar's lighter part)
    Connections { target: video; enabled: player.ownsPlayback; function onPositionChanged() { player.pos = video.position; player.sponsorCheck(); } }

    // ------------------------------------------------------------------ SponsorBlock
    property var segments: []
    property var skippedOnce: ({})
    property var skipNotice: null              // {label, from} while the notice shows
    function sponsorCheck() {
        const st = Y.settings;
        if (!st.sponsorblock || !segments.length || video.paused || !s || live) return;
        for (let i = 0; i < segments.length; i++) {
            const g = segments[i];
            if (g.action !== "skip" || !(st.skip || {})[g.category] || skippedOnce[i]) continue;
            if (pos >= g.start && pos < g.end - 0.5) {
                skippedOnce[i] = true;
                skipNotice = {label: g.label, from: pos};
                video.seekTo(g.end);
                noticeTimer.restart();
                return;
            }
        }
    }
    function undoSkip() {
        if (!skipNotice) return;
        video.seekTo(skipNotice.from);
        skipNotice = null;
    }
    Timer { id: noticeTimer; interval: 6000; onTriggered: player.skipNotice = null }
    property string brandTitle: ""
    property int dislikes: -1
    property string videoId: ""
    property real startAt: 0
    property var seed: ({})                    // the card it was opened from (title while loading)
    property var meta: ({})                    // watch: {video, related, next}
    property var s: null                       // stream: {url, live, duration, chapters, ...}
    property string message: ""
    readonly property bool signInOffer: !Y.signedIn && /\bbot\b|sign in|signed in|login/i.test(message)
    property string mode: "controls"           // hidden | bar | chapters | controls | captionSize | related
    property int button: 4                     // the focused control (index into controls: 4 = play)
    readonly property var video: Y.video
    readonly property bool ownsPlayback: Y.playbackOwner === player
    property bool fromSearch: false
    property var returnPlayback: null
    property string playbackProfile: ""
    property int playbackGeneration: 0
    readonly property var v: meta.video || {}
    readonly property bool live: !!(s && s.live) || !!v.live || seed.type === "live"
    readonly property var chapters: meta.chapters && meta.chapters.length ? meta.chapters : s ? s.chapters || [] : []
    property int chapterPick: 0
    property real speed: 1
    property string captionsOn: ""             // the captions shown (their name), "" none
    property string translateLang: ""          // auto-translated target code if active
    property string audioLang: ""              // Settings → Audio track: the language picked here, "" the video's own
    property bool repeatVideo: false           // Settings → Repeat (loop current video)
    property bool statsOn: false               // Settings → Stats for nerds HUD
    property bool savedHere: false             // video was saved to a playlist in this view
    property var statSnap: ({})
    Timer {
        interval: 1000; repeat: true; running: player.statsOn && player.visible && !!player.s
        onTriggered: if (video && video.stats) player.statSnap = video.stats()
    }
    onStatsOnChanged: if (statsOn && video && video.stats) statSnap = video.stats()
    property bool ending: false                // the end screen is up
    readonly property real duration: video.duration || (s ? s.duration : 0) || 0
    readonly property bool onBar: mode === "bar" || mode === "chapters"
    readonly property bool seeking: scrub >= 0 || landing >= 0 || mode === "chapters"    // the marker moved: its picture (or the chapters) in place of the title and buttons

    // the bar's marker (-1: none, where the video is). Held, Left / Right move it 10 s about ten times a
    // second, and after two seconds evenly faster, up to the pace of YouTube's TV app (measured there on
    // videos of 2 and 4 hours: 21 and 31 minutes a second)
    property real scrub: -1
    property double scrubbedAt: 0
    property double heldSince: 0               // when the button went down, 0: it's up
    readonly property real fullPace: Math.max(100, Math.min(duration / 5, 15 * Math.sqrt(duration)))   // seconds a second
    property int quickAccum: 0                 // accumulated quick-seek delta shown in the feedback pill
    property int quickDir: 1                   // -1 left | 1 right
    Timer { id: quickPillTimer; interval: 900; onTriggered: player.quickAccum = 0 }
    // where OK plays from, while the bar fades out: the video takes a moment to get there, and the
    // marker doesn't go back in the meantime
    property real landing: -1
    Timer { interval: 400; running: player.landing >= 0; onTriggered: player.landing = -1 }
    readonly property real shownPos: scrub >= 0 ? scrub : landing >= 0 ? landing : pos
    // how far the marker goes now, the button down for `held` ms and the last step `since` ms ago (0: not yet)
    function heldStep(held, since) {
        const ramp = Math.min(1, (held - 2000) / 2500);
        if (ramp <= 0) return since < 75 ? 0 : 10;
        return since < 30 ? 0 : (100 + (fullPace - 100) * ramp) * Math.min(250, since) / 1000;
    }
    function scrubBy(dir, held) {
        if (!s || duration <= 0) return;
        const now = Date.now();
        if (!held || !heldSince) heldSince = now;
        const step = held ? heldStep(now - heldSince, now - scrubbedAt) : 10;
        if (!step) return;
        scrubbedAt = now;
        if (scrub < 0) video.setPaused(true);   // the video waits, for as long as the marker is up
        scrub = Math.max(0, Math.min(Math.max(0, duration - 1), (scrub >= 0 ? scrub : pos) + dir * step));
    }
    // OK on the marker or a chapter: on from there, the picture alone. exact: at that very second (a time
    // someone wrote down), not from the picture before it that's quickest to show, up to several seconds earlier
    function playFrom(to, exact) {
        dropScrub();
        landing = to;
        if (!exact || !video.seekToCue(to)) video.seekTo(to);
        video.setPaused(false);
        mode = "hidden";
    }
    // a time in the description. The video isn't here yet, or YouTube still holds it back: it starts there
    function startFrom(to) {
        if (s && waitLeft <= 0) playFrom(to, true); else startAt = to;
    }
    // The marker goes and the video plays on from where it was. Also for what comes from elsewhere
    // while it's up (the remote's media keys, voice, a phone, Home): true when it was up.
    function letGo() {
        if (scrub < 0) return false;
        dropScrub();
        video.setPaused(false);
        if (mode === "chapters") mode = "bar";
        hide.restart();
        return true;
    }
    function cancelScrub() { letGo(); mode = "bar"; }
    function dropScrub() { scrub = -1; heldSince = 0; }
    readonly property int chapter: Y.chapterAt(chapters, shownPos)
    readonly property bool watching: !!s && !video.paused && !video.ended
    readonly property string label: brandTitle || v.title || (s ? s.title : "") || seed.title || ""
    property string panel: ""                  // "" | channel | notify | save | description | comments | settings | quality | speed | captions | captions_translate | caption_style | cs_* | audio
    readonly property bool momentEligible: ownsPlayback && !!s && !live && !preparing && !ending && !video.ended && !!video.hasFrame && !!video.seekable && duration > 0
    readonly property var momentTrack: {
        if (!s) return null;
        const tracks = s.captions || [];
        const selected = tracks.find(c => c.name === captionsOn);
        if (selected) return selected;
        if (translateLang && captionsOn && s.translateBase) {
            const sep = s.translateBase.indexOf("?") >= 0 ? "&" : "?";
            return {name: captionsOn, auto: true, translated: true, url: s.translateBase + sep + "tlang=" + translateLang};
        }
        return preferredCaptions(tracks);
    }
    property int streamGeneration: 0
    readonly property string momentScope: JSON.stringify([cpn, streamGeneration, playbackGeneration, videoId, Y.profile ? Y.profile.id : "", Y.profile ? Y.profile.account : "",
                                                         captionsOn, momentTrack ? momentTrack.url : ""])
    property string displaySource: ""   // only the active playback's original, normally fetched display track
    property string openedMomentScope: ""
    property bool restoreMomentRow: false
    function closeMoment() {
        if (panel !== "moments") return;
        restoreMomentRow = true;
        panel = "description";
    }
    onSChanged: streamGeneration++
    onMomentScopeChanged: { displaySource = ""; closeMoment(); }
    onMomentEligibleChanged: if (!momentEligible) closeMoment()
    Connections {
        target: backend
        function onCaptionSource(scope, url, source) {
            if (scope === player.momentScope && player.momentTrack && player.momentTrack.url === url) player.displaySource = source;
        }
    }
    property var panelMemory: ({})             // remembers focus index per parent panel for smooth Back navigation
    property var saveOptions: []
    property string cpn: ""
    property bool reported: false
    property real lastReport: 0
    signal finished()
    signal openChannel(string id)

    property bool preparing: false
    // A late stream or caption reply must not change the result now playing,
    // even if the viewer has already returned to the same original video.
    function playbackCall(op, args, done, fail) {
        const generation = playbackGeneration;
        const current = () => player && player.ownsPlayback && player.playbackGeneration === generation;
        Y.call(op, args, r => { if (current()) done(r); }, (e, r) => { if (current()) fail(e, r); });
    }
    Timer { id: retryStream; interval: 4000; onTriggered: if (player.preparing && !player.s) player.requestStream(player.videoId) }
    function requestStream(id) {
        playbackCall("stream", {id: id}, r => {
            if (!player || player.videoId !== id) return;
            preparing = false;
            s = r;
            if (r.live && player.seed.phoneStart !== undefined) player.startAt = 0;
            if (!player.startAt && !r.live) player.startAt = Y.resumeAt(Y.progressOf(player.seed), r.duration || player.seed.duration);
            waitLeft = r.wait || 0;
            if (waitLeft <= 0) beginSoon();
            showControls();
        }, (e, r) => {
            if (!player || player.videoId !== id) return;
            if (r && r.notReady) { preparing = true; retryStream.restart(); return; }
            preparing = false;
            message = e || "This video can't be played.";
        });
    }

    function start(id, at) {
        playbackGeneration++;
        finishHistory();
        returnPlayback = null;
        if (s) video.stop();
        pictured = false;
        watchKnown = false; beginWaiting = false; beginLater.stop();
        videoId = id;
        startAt = at || 0;
        s = null; meta = {}; message = ""; waitLeft = 0; pos = 0; panel = ""; panelMemory = {}; reported = false; lastReport = 0;
        related.rows = []; related.index = 0; dropScrub(); dvrBehind = -1; liveTarget = -1; liveGo.stop();
        quickAccum = 0; quickPillTimer.stop();
        repeatVideo = false; savedHere = false;
        if (video.setLoop) video.setLoop(false);
        playbackProfile = Y.viewerId;
        cpn = "";
        const abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
        for (let i = 0; i < 16; i++) cpn += abc[Math.floor(Math.random() * 64)];
        mode = "controls"; button = 4; ending = false; captionsOn = ""; translateLang = ""; captionsOffHere = false; autoCaptionsDone = false; ownLate = false; captionsChecked = false; captionsChoosing = false; audioLang = "";
        if (player.activeFocus && !ctl.activeFocus) ctl.forceActiveFocus();
        if (speed !== 1) video.setSpeed(speed);
        showControls();
        preparing = false;
        requestStream(id);
        segments = []; skippedOnce = ({}); skipNotice = null; brandTitle = ""; dislikes = -1;
        Y.call("segments", {id: id}, r => { if (player && player.videoId === id) player.segments = r.segments || []; }, () => {});
        if (Y.settings.dearrow) Y.call("branding", {id: id}, r => { if (player && player.videoId === id) player.brandTitle = r.title || ""; }, () => {});
        if (Y.settings.dislikes) Y.call("votes", {id: id}, r => { if (player && player.videoId === id && r.dislikes !== undefined) player.dislikes = r.dislikes; }, () => {});
        requestWatch(id);
    }
    function requestWatch(id) {
        playbackCall("watch", {id: id}, r => {
            if (!player || player.videoId !== id) return;
            meta = r;
            watchKnown = true;
            if (r.start > 0 && !player.startAt && !(player.live && player.seed.phoneStart !== undefined)) {
                player.startAt = r.start;
                if (player.s && !player.beginWaiting && video.position < r.start - 5) video.seekTo(r.start);
            }
            if (player.beginWaiting) player.begin();
            const rows = [];
            const rel = r.related || [];
            for (let i = 0; i < rel.length; i += 3) rows.push({kind: "shelf", title: "", items: rel.slice(i, i + 3), more: ""});
            related.rows = rows;
            mprisUpdate();
            const n = upNext();
            if (n && !n.item.live) Y.call("prefetch", {id: n.item.id}, () => {}, () => {});
        }, () => {});
    }
    property bool watchKnown: false
    property bool beginWaiting: false
    Timer { id: beginLater; interval: 600; onTriggered: if (player.beginWaiting) player.begin() }
    function beginSoon() {
        if (watchKnown || startAt > 0 || live) { begin(); return; }
        beginWaiting = true;
        beginLater.restart();
    }
    function begin() {
        beginWaiting = false; beginLater.stop();
        const saved = returnPlayback;
        returnPlayback = null;
        const options = [s.opts, saved && startAt > 0 ? "hr-seek=yes" : "", saved && saved.paused ? "pause=yes" : ""].filter(Boolean).join(",");
        video.loadWith(s.url, startAt, options);
        if (saved && saved.paused) video.setPaused(true);
        if (video.setLoop) video.setLoop(repeatVideo);
        autoCaptionsLater.restart();
        begin2();
    }
    property int waitLeft: 0
    Timer {
        interval: 1000; repeat: true; running: player.ownsPlayback && player.waitLeft > 0
        onTriggered: { player.waitLeft--; if (player.waitLeft <= 0) player.begin(); }
    }
    property bool resumeOnReturn: false
    function leaveFor() { resumeOnReturn = !video.paused && !video.ended; video.setPaused(true); }
    function suspendPlayback() {
        returnPlayback = {position: s && video.duration > 0 ? video.position : startAt,
                          duration: duration, ended: video.ended,
                          paused: !!s && video.paused && !resumeOnReturn, playlist: Y.playlist};
        resumeOnReturn = false;
        playbackGeneration++;
        retryStream.stop(); beginLater.stop(); liveGo.stop(); autoCaptionsLater.stop(); hide.stop(); endScreen.stopCount();
        Y.playlist = null;
        if (reported) report("pause");
        releaseSurface();
    }
    Connections {
        target: Y
        function onClearViewerQueues() { if (player.returnPlayback) player.returnPlayback.playlist = null; }
    }
    StackView.onDeactivating: closeMoment()
    StackView.onActivated: {
        if (returnPlayback && !ownsPlayback) {
            Y.playbackOwner = player;
            startAt = returnPlayback.position;
            Y.playlist = returnPlayback.playlist;
            video.setRateHold(true);
            video.setSpeed(speed);
            if (!watchKnown) requestWatch(videoId);
            if (!s) requestStream(videoId);
            else if (!waitLeft) { begin(); restoreCaptions(); }
        } else if (ownsPlayback && resumeOnReturn) { resumeOnReturn = false; video.setPaused(false); }
        showControls();
    }
    Component.onCompleted: { Y.playbackOwner = player; video.setRateHold(true); start(videoId, startAt); }
    function noteSeen() {
        if (playbackProfile === Y.viewerId && videoId && s && !s.live && duration > 0 && pos > 0) Y.noteSeen(videoId, video.ended ? 1 : pos / duration);
    }
    function releasePlayback() {
        finishHistory();
        if (ownsPlayback) releaseSurface();
    }
    function releaseSurface() {
        noteSeen();
        Y.playbackOwner = null;
        video.setRateHold(false);
        if (video.setLoop) video.setLoop(false);
        video.setSubtitleShown(true);
        if (speed !== 1) video.setSpeed(1);
        Y.videoSide = false;
        video.stop();
        if (typeof mpris !== "undefined" && mpris) mpris.update(false, false, "", "", 0, 0);
    }
    Component.onDestruction: releasePlayback()
    StackView.onRemoved: releasePlayback()
    function upNext() {
        if (!castOwned && Y.queueAuto && Y.playlist.length) return {item: Y.playlist[0], queued: true, playlist: true};
        if (!castOwned && Y.queue.length) return {item: Y.queue[0], queued: true};
        const rel = meta.related || [];
        const n = rel.find(x => x.id === meta.next) || rel[0];
        return n ? {item: n, queued: false} : null;
    }
    function playNext() {
        const n = upNext();
        if (!n) { finished(); return; }
        noteSeen();
        if (n.playlist) Y.playlist = Y.playlist.slice(1);
        else {
            Y.playlist = null;                 // leaving the playlist's last video
            if (n.queued) Y.queue = Y.queue.slice(1);
        }
        seed = n.item;
        askContinue = !Y.settings.block_continue && Date.now() - Y.lastKey > 2 * 3600 * 1000;
        start(n.item.id, n.item.phoneStart || 0);
    }
    property bool askContinue: false
    function begin2() { if (askContinue) video.setPaused(true); }
    function showEnd() {
        if (panel === "moments") panel = "";
        const n = upNext();
        if (!n) { mode = "controls"; showControls(); return; }
        endScreen.next = n.item;
        endScreen.queued = n.queued;
        endScreen.more = (meta.related || []).filter(x => x.id !== n.item.id && (x.type === "video" || !x.type)).slice(0, 3);
        endScreen.current = {title: player.label, thumb: player.seed.thumb || (player.videoId ? "https://i.ytimg.com/vi/" + player.videoId + "/hqdefault.jpg" : "")};
        endScreen.seconds = meta.countdown || 5;
        ending = true;
        endScreen.begin();
        Qt.callLater(() => { if (player && player.ownsPlayback && player.activeFocus && player.ending) endScreen.forceActiveFocus(); });
    }

    // ------------------------------------------------------------------ the remote's media keys (MPRIS)
    function mprisUpdate() {
        if (typeof mpris === "undefined" || !mpris) return;
        mpris.update(!!s && player.duration > 0, video.paused, player.label, v.channel || (s ? s.channel : ""), player.duration, video.position);
    }
    Connections {
        target: typeof mpris !== "undefined" ? mpris : null
        enabled: player.ownsPlayback
        ignoreUnknownSignals: true
        function onCommand(name, arg) {
            const on = player.letGo();
            if (name === "playpause") { if (!on) video.togglePause(); }
            else if (name === "play") video.setPaused(false);
            else if (name === "pause") video.setPaused(true);
            else if (name === "seek" || name === "previous") player.skip(arg);
            else if (name === "seekto") video.seekTo(arg);
            else if (name === "next") player.playNext();
            else if (name === "stop") player.finished();
            player.showControls();
        }
    }
    Timer { interval: 5000; repeat: true; running: player.ownsPlayback && !!player.s; onTriggered: player.mprisUpdate() }
    Connections {
        target: video
        enabled: player.ownsPlayback
        function onPausedChanged() { player.mprisUpdate(); if (video.paused) player.showControls(); }
        function onEndedChanged() { if (video.ended && !player.live && !player.repeatVideo) player.showEnd(); }
        function onErrorChanged() {
            if (video.error && player.dvrBehind >= 0) {
                player.dvrBehind = -1;
                Y.toast("Can't go back that far: live again");
                const id = player.videoId;
                playbackCall("stream", {id: id}, r => { player.s = r; video.loadWith(r.url, 0, r.opts || ""); }, e => { player.message = e; });
                return;
            }
            if (video.error) player.message = video.error;
        }
    }

    // ------------------------------------------------------------------ history (signed in)
    function historyReport(event) {
        if (!reported || !playbackProfile || playbackProfile !== Y.viewerId || !s || s.live) return null;
        const ended = returnPlayback ? returnPlayback.ended : video.ended;
        const length = returnPlayback ? returnPlayback.duration : duration;
        return {id: videoId, profile: playbackProfile, cpn: cpn, event: event || (ended ? "end" : "stop"),
                position: ended ? length : returnPlayback ? returnPlayback.position : video.position, duration: length};
    }
    function report(event) {
        const args = historyReport(event);
        if (args) Y.reportWatch(args);
    }
    function takeFinalReport() {
        const args = historyReport("");
        reported = false;
        return args;
    }
    function finishHistory() {
        const args = takeFinalReport();
        if (args) Y.reportWatch(args);
    }
    Connections {
        target: video
        enabled: player.ownsPlayback
        function onPositionChanged() {
            if (!player.s) return;
            if (!player.reported && !video.paused && video.position > Math.max(1, player.startAt)) { player.reported = true; player.lastReport = video.position; player.report("start"); }
            else if (player.reported && !video.paused && Math.abs(video.position - player.lastReport) >= 10) { player.lastReport = video.position; player.report("progress"); }
        }
        function onPausedChanged() { if (player.reported) player.report(video.paused ? "pause" : "progress"); }
    }

    // ------------------------------------------------------------------ signed in: like, subscribe, save
    function signInFirst(what) { Y.toast("Sign in to " + what + ": the guide's picture, then Add account."); }
    function rate(status) {
        if (!Y.signedIn) return signInFirst("rate videos");
        const now = v.like === status ? "none" : status;
        Y.call("like", {id: videoId, status: now}, () => {
            meta = Object.assign({}, meta, {video: Object.assign({}, v, {like: now})});
            Y.toast(now === "like" ? "Added to Liked videos" : now === "dislike" ? "You dislike this video" : "Rating removed");
        });
    }
    function subscribe(on) {
        if (!Y.signedIn) return signInFirst("subscribe");
        Y.call("subscribe", {id: v.channelId, on: on}, () => {
            meta = Object.assign({}, meta, {video: Object.assign({}, v, {subscribed: on, notify: on ? (v.notify || "personalized") : ""})});
            Y.toast(on ? "Subscribed to " + v.channel : "Unsubscribed from " + v.channel);
            if (!on && panel === "notify") panel = "";
        });
    }
    function openPanel(which) {
        if (which === "save") {
            if (!Y.signedIn) return signInFirst("save videos");
            Y.call("saveOptions", {id: videoId}, r => {
                if (!player || !player.ownsPlayback || !player.activeFocus) return;
                player.saveOptions = r.playlists || [];
                player.savedHere = player.saveOptions.some(x => x.saved);
                player.panel = "save";
            });
            return;
        }
        if (which === "notify" && !Y.signedIn) return signInFirst("choose notifications");
        panelMemory = {};
        panel = which;
        if (which === "comments") { comments.token = (meta.details || {}).commentsToken || ""; comments.count = (meta.details || {}).comments || ""; comments.load(); }
    }
    function switchPanel(next, dir) {
        if (dir > 0 && panel) {
            const m = Object.assign({}, panelMemory);
            m[panel] = sidePanel.index;
            panelMemory = m;
        }
        const wasSide = !!panel && panel !== "description" && panel !== "comments";
        const isSide = !!next && next !== "description" && next !== "comments";
        panel = next;
        if (wasSide && isSide) sidePanel.transition(dir || 1);
    }
    onPanelChanged: {
        if (ownsPlayback) Y.videoSide = !!panel;
        if (panel !== "moments") openedMomentScope = "";
        const opts = optionsFor(panel);
        if (panelMemory[panel] !== undefined && panelMemory[panel] < opts.length) {
            sidePanel.index = panelMemory[panel];
        } else {
            const checked = opts.findIndex(o => o.checked);
            sidePanel.index = checked >= 0 && panel !== "save" ? checked : 0;
        }
        const target = panel === "description" ? description : panel === "comments" ? comments : panel === "moments" ? moments : panel ? sidePanel : null;
        if (panel === "description") {
            description.index = restoreMomentRow && momentEligible ? description.findIndex : 0;
            restoreMomentRow = false;
        } else if (panel === "moments") {
            openedMomentScope = momentScope;
        }
        const opened = panel;
        if (target) {
            target.forceActiveFocus();
            Qt.callLater(() => { if (player && player.activeFocus && player.panel === opened && !target.activeFocus) target.forceActiveFocus(); });
        }
        else { ctl.forceActiveFocus(); mode = "controls"; hide.restart(); }
    }
    readonly property var notifyLevels: [
        {level: "all", label: "All", icon: "bell-all-filled"}, {level: "personalized", label: "Personalized", icon: "bell"},
        {level: "none", label: "None", icon: "bell-off"}
    ]
    readonly property var csPanels: ({
        cs_font: {field: "font", title: "Font family"},
        cs_color: {field: "color", title: "Font color", color: true},
        cs_size: {field: "size", title: "Font size"},
        cs_text_opacity: {field: "text_opacity", title: "Text opacity"},
        cs_edge: {field: "edge", title: "Character edge style"},
        cs_bg_color: {field: "bg_color", title: "Background color", color: true},
        cs_bg_opacity: {field: "bg_opacity", title: "Background opacity"},
        cs_window_color: {field: "window_color", title: "Window color", color: true},
        cs_window_opacity: {field: "window_opacity", title: "Window opacity"}
    })
    readonly property var panelOptions: optionsFor(panel)
    function optionsFor(p) {
        if (p === "channel")
            return [{label: v.subscribed ? "Subscribed" : "Subscribe", trailing: v.subscribed ? ({all: "bell-all", none: "bell-off"})[v.notify] || "bell" : ""},
                    {label: "Go to channel"}];
        if (p === "notify") {
            const have = (v.notifyOptions || []).map(o => o.level);
            return notifyLevels.filter(l => have.length === 0 || have.indexOf(l.level) >= 0)
                .map(l => ({label: l.label, icon: l.icon, checked: v.notify === l.level, level: l.level}))
                .concat([{label: "Unsubscribe", icon: "unsubscribe", level: "unsubscribe"}]);
        }
        if (p === "save")
            return saveOptions.map(o => ({label: o.title, icon: o.id === "WL" ? "history" : "list", checked: o.saved, id: o.id}));
        if (p === "settings")
            return [{label: "Quality", sub: qualityLabel, icon: "hd", chevron: true, key: "quality"},
                    {label: "Playback speed", sub: speed === 1 ? "Normal" : speed + "×", icon: "speed", chevron: true, key: "speed"},
                    {label: "Captions", sub: captionsOn || (captionsChoosing ? "On" : "Off"), icon: "cc", chevron: true, key: "captions"}]
                .concat(audios.length > 1 ? [{label: "Audio track", sub: audioLabel, icon: "audio-track", chevron: true, key: "audio"}] : [])
                .concat([{label: "Autoplay next video", icon: "next", toggle: true, on: Y.settings.autoplay !== false, key: "autoplay"},
                         {label: "Repeat", icon: "repeat", toggle: true, on: repeatVideo, key: "repeat"},
                         {label: "Stats for nerds", icon: "stats", toggle: true, on: statsOn, key: "stats"}]);
        if (p === "quality")
            return [{label: "Auto", checked: !s || !s.maxHeight || s.maxHeight >= 1080, h: 1080}]
                .concat(((s && s.heights) || []).map(h => ({label: h + "p", checked: s.maxHeight === h && h < 1080, h: h})));
        if (p === "speed")
            return [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map(x => ({label: x === 1 ? "Normal" : x + "×", checked: speed === x, x: x}));
        if (p === "captions") {
            const list = [{label: "Caption style", sub: "Change text, color, and background style", chevron: true, key: "caption_style"},
                          {label: "Off", checked: !captionsLit, key: "off"}]
                .concat(((s && s.captions) || []).map(c => ({label: c.name, sub: captionsFrom(c), checked: captionsOn === c.name, c: c})));
            if (s && s.translateBase) {
                const tl = Y.translateLanguages.find(l => l[0] === translateLang);
                list.push({label: "Auto-translated", sub: tl ? tl[1] : "", chevron: true, key: "captions_translate"});
            }
            return list;
        }
        if (p === "captions_translate")
            return Y.translateLanguages.map(l => ({label: l[1], checked: translateLang === l[0] && captionsOn.indexOf("auto-translated") >= 0, code: l[0], langName: l[1]}));
        if (p === "caption_style") {
            const cs = Y.captionStyle();
            return [{label: "Font family", sub: Y.captionLabel("font", cs.font), chevron: true, key: "cs_font"},
                    {label: "Font color", sub: Y.captionLabel("color", cs.color), swatch: Y.captionColorHex(cs.color), chevron: true, key: "cs_color"},
                    {label: "Font size", sub: Y.captionLabel("size", cs.size), chevron: true, key: "cs_size"},
                    {label: "Text opacity", sub: Y.captionLabel("text_opacity", cs.text_opacity), chevron: true, key: "cs_text_opacity"},
                    {label: "Character edge style", sub: Y.captionLabel("edge", cs.edge), chevron: true, key: "cs_edge"},
                    {label: "Background color", sub: Y.captionLabel("bg_color", cs.bg_color), swatch: Y.captionColorHex(cs.bg_color), chevron: true, key: "cs_bg_color"},
                    {label: "Background opacity", sub: Y.captionLabel("bg_opacity", cs.bg_opacity), chevron: true, key: "cs_bg_opacity"},
                    {label: "Window color", sub: Y.captionLabel("window_color", cs.window_color), swatch: Y.captionColorHex(cs.window_color), chevron: true, key: "cs_window_color"},
                    {label: "Window opacity", sub: Y.captionLabel("window_opacity", cs.window_opacity), chevron: true, key: "cs_window_opacity"},
                    {label: "Reset style", key: "reset"}];
        }
        if (csPanels[p]) {
            const info = csPanels[p], curVal = String(Y.captionStyle()[info.field] || "");
            return Y.captionChoiceList(info.field).map(c => ({
                label: c[1], checked: curVal === c[0], field: info.field, val: c[0],
                swatch: info.color ? c[2] : ""
            }));
        }
        if (p === "audio")
            return audios.map((t, i) => ({label: t.name, checked: s.audio === t.lang, lang: t.lang,
                                          section: !t.original && (i === 0 || audios[i - 1].original) ? "Auto-dubbed" : ""}));
        return [];
    }
    readonly property var audios: (s && s.audios) || []
    readonly property string audioLabel: (audios.find(t => t.lang === (s && s.audio)) || {}).name || ""
    readonly property string qualityLabel: s && s.height ? "Auto (" + Math.min(s.height, s.width || s.height) + "p" + (s.fps > 30 ? Math.round(s.fps) : "") + ")" : "Auto"
    function setQuality(h) { reload({max_height: h}); }
    function setAudio(lang) { audioLang = lang; reload({max_height: (s && s.maxHeight) || 0}); }
    function reload(args) {
        streamGeneration++;
        const id = videoId, at = video.position;
        playbackCall("stream", Object.assign({id: id}, args, audioLang ? {audio: audioLang} : {}), r => {
            if (!player || player.videoId !== id) return;
            s = r;
            if (r.url.indexOf("demo://") === 0) video.load(r.url, at); else video.loadWith(r.url, at, r.opts || "");
            if (video.setLoop) video.setLoop(repeatVideo);
            restoreCaptions();
        }, e => Y.toast(e));
    }
    function restoreCaptions() {
        if (captionsChoosing) return chooseCaptions(false);   // (another page took over before the check's answer)
        if (!captionsOn || !s) return;
        const c = (s.captions || []).find(x => x.name === captionsOn);
        if (c) addCaptions(c);
        else if (translateLang && s.translateBase) addCaptions({name: captionsOn, url: s.translateBase + "&tlang=" + translateLang});
    }
    function addCaptions(c) {
        const id = videoId;
        playbackCall("captions", {url: c.url, scope: momentScope}, r => { if (player && player.videoId === id && r.path) video.addSubtitleTrack(r.path, c.name); },
               e => { if (player && player.videoId === id) { Y.toast("Captions aren't available right now."); if (captionsOn === c.name) captionsOn = ""; } });
    }
    property bool captionsOffHere: false
    property bool autoCaptionsDone: false
    // The video's own captions can run seconds behind the speech (a TV station's, typed live for the
    // broadcast). Before one of them is picked by itself, its times are checked against YouTube's
    // generated ones, once a video; late ones are left for the Captions menu.
    property bool ownLate: false
    property bool captionsChecked: false
    property bool captionsChoosing: false      // on, and the check still out: which ones isn't known yet
    readonly property bool captionsLit: !!captionsOn || captionsChoosing
    function checkCaptions(then) {
        const own = captionsChecked ? null : preferredCaptions((s && s.captions) || []);
        if (!own || !own.spoken) return then();
        playbackCall("captionsLate", {id: videoId, own: own.url, spoken: own.spoken},
                     r => { captionsChecked = !r.unsure; ownLate = !!r.late; then(); }, () => then());
    }
    function chooseCaptions(said) {
        captionsChoosing = true;
        checkCaptions(() => {
            if (!captionsChoosing) return;      // turned off meanwhile, or one picked in the menu
            const c = preferredCaptions((s && s.captions) || []);
            setCaptions(c);
            if (c && said) Y.toast("Captions: " + c.name);
        });
    }
    function captionsFrom(c) {
        if (c.auto) return c.translated ? "Translated by YouTube" : "Generated by YouTube";
        return ownLate && c.spoken ? "From the channel, late on this video" : "From the channel";
    }
    function preferredCaptions(all) {
        const list = ownLate ? all.filter(c => c.auto) : all;
        const en = c => String(c.lang || "").split("-")[0] === "en";
        return list.find(c => en(c) && !c.auto) || list.find(c => en(c) && c.auto && !c.translated) || list.find(c => en(c) && c.translated)
            || list.find(c => !c.auto) || list.find(c => c.auto && !c.translated) || null;
    }
    function autoCaptions() {
        if (autoCaptionsDone || !s || s.live || captionsOn || captionsOffHere || Y.settings.captions_always === false) return;
        autoCaptionsDone = true;
        if (preferredCaptions(s.captions || [])) chooseCaptions(false);
    }
    Connections {
        target: video
        enabled: player.ownsPlayback
        function onDurationChanged() { if (video.duration > 0) player.autoCaptions(); }
    }
    Timer { id: autoCaptionsLater; interval: 1500; onTriggered: if (video.duration > 0) player.autoCaptions() }
    function setCaptions(c) {
        captionsChoosing = false;
        if (!c) { video.setSubtitle(0); captionsOn = ""; translateLang = ""; return; }
        captionsOn = c.name;
        const have = video.subtitles.find(t => t.title === c.name);
        if (have) video.setSubtitle(have.id); else addCaptions(c);
    }
    function toggleCaptions() {
        if (captionsLit) { captionsOffHere = true; return setCaptions(null); }
        if (!preferredCaptions((s && s.captions) || [])) return Y.toast("No captions for this video.");
        captionsOffHere = false;
        translateLang = "";
        chooseCaptions(true);
    }
    function panelPick(i) {
        const o = panelOptions[i];
        if (!o) return;
        if (panel === "channel") {
            if (i === 0) { if (v.subscribed) switchPanel("notify", 1); else subscribe(true); }
            else { panel = ""; leaveFor(); player.openChannel(v.channelId); }
        } else if (panel === "notify") {
            if (o.level === "unsubscribe") { subscribe(false); return; }
            const opt = (v.notifyOptions || []).find(x => x.level === o.level);
            if (!opt) return;
            Y.call("notify", {params: opt.params, level: o.level}, () => {
                meta = Object.assign({}, meta, {video: Object.assign({}, v, {notify: o.level})});
            });
        } else if (panel === "settings") {
            if (o.key === "autoplay") Y.setting("autoplay", Y.settings.autoplay === false);
            else if (o.key === "repeat") {
                repeatVideo = !repeatVideo;
                if (video.setLoop) video.setLoop(repeatVideo);
                Y.toast(repeatVideo ? "Repeat is on" : "Repeat is off");
            } else if (o.key === "stats") {
                statsOn = !statsOn;
            } else switchPanel(o.key, 1);
        } else if (panel === "quality") {
            setQuality(o.h); panel = "";
        } else if (panel === "speed") {
            speed = o.x; video.setSpeed(o.x); panel = "";
        } else if (panel === "captions") {
            if (o.key === "caption_style" || o.key === "captions_translate") { switchPanel(o.key, 1); return; }
            captionsOffHere = !o.c;
            translateLang = "";
            setCaptions(o.c || null); panel = "";
        } else if (panel === "captions_translate") {
            if (!s || !s.translateBase) return;
            captionsOffHere = false;
            translateLang = o.code;
            const sep = s.translateBase.indexOf("?") >= 0 ? "&" : "?";
            setCaptions({name: o.langName + " (auto-translated)", url: s.translateBase + sep + "tlang=" + o.code});
            panel = "";
        } else if (panel === "caption_style") {
            if (o.key === "reset") {
                Y.setting("caption_style.reset", true);
                Y.toast("Caption style reset to default");
            } else switchPanel(o.key, 1);
        } else if (csPanels[panel]) {
            Y.setting("caption_style." + o.field, o.val);
        } else if (panel === "audio") {
            if (!o.checked) setAudio(o.lang);
            panel = "";
        } else if (panel === "save") {
            const add = !o.checked;
            Y.call("save", {id: videoId, playlist: o.id, add: add}, () => {
                saveOptions = saveOptions.map(x => x.id === o.id ? Object.assign({}, x, {saved: add}) : x);
                savedHere = saveOptions.some(x => x.saved);
                Y.toast((add ? "Saved to " : "Removed from ") + o.label);
            });
        }
    }

    // ------------------------------------------------------------------ the overlay
    readonly property bool shown: mode !== "hidden" || video.paused || !!message || !s
    function showControls() {
        if (mode === "hidden") { mode = "controls"; }
        hide.restart();
    }
    Timer { id: hide; interval: 5000; onTriggered: if (!video.paused && player.mode !== "related" && player.mode !== "chapters" && !sizePicker.open && !!player.s && !player.ending && !player.panel) player.mode = "hidden" }

    // live stream DVR
    property real dvrBehind: -1
    property real liveTarget: -1
    readonly property real behindLive: dvrBehind >= 0 ? dvrBehind : Math.max(0, duration - pos)
    readonly property real liveBehind: liveTarget >= 0 ? liveTarget : behindLive
    readonly property bool liveBack: dvrBehind >= 0 || liveBehind > 30
    readonly property real liveWindow: s && s.dvr > 0 ? s.dvr : 0
    Timer { id: liveGo; interval: 1200; onTriggered: player.liveApply() }
    function liveSkip(d) {
        if (!s) return;
        const base = liveTarget >= 0 ? liveTarget : behindLive;
        const t = Math.max(0, base - d);
        if (dvrBehind < 0 && liveTarget < 0 && t <= 25) { skip(d); return; }
        liveTarget = (s.dvr > 0 ? Math.min(s.dvr - 30, t) : t);
        Y.toast(liveTarget > 15 ? Y.clock(liveTarget) + " behind live" : "Live");
        if (mode === "hidden") mode = "bar";
        hide.restart();
        liveGo.restart();
    }
    function liveApply() {
        const id = videoId, t = liveTarget;
        liveTarget = -1;
        if (t < 0) return;
        if (t <= 15) {
            if (dvrBehind < 0) return;
            playbackCall("stream", {id: id}, r => { s = r; dvrBehind = -1; video.loadWith(r.url, 0, r.opts || ""); }, e => Y.toast(e));
            return;
        }
        playbackCall("liveBehind", {id: id, behind: t}, r => {
            if (!player || player.videoId !== id) return;
            s = Object.assign({}, s, {url: r.url, opts: r.opts, dvr: r.dvr});
            dvrBehind = t;
            video.loadWith(r.url, 0, r.opts || "");
        }, e => Y.toast(e));
    }
    function skip(d) {
        if (!s) return;
        letGo();
        video.seek(d);
        if (!live) {
            const dir = d >= 0 ? 1 : -1;
            quickAccum = (quickAccum && quickDir === dir) ? quickAccum + d : d;
            quickDir = dir;
            quickPillTimer.restart();
        }
        if (live && duration > 0) Y.toast(duration - pos - d > 8 ? Y.clock(duration - pos - d) + " behind live" : "Live");
        if (mode === "hidden") mode = "bar";
        hide.restart();
    }
    function back() {
        if (panel === "moments") { closeMoment(); return; }
        if (sizePicker.open) { sizePicker.closed(); return; }
        if (csPanels[panel]) { switchPanel("caption_style", -1); return; }
        if (panel === "caption_style" || panel === "captions_translate") { switchPanel("captions", -1); return; }
        if (panel === "quality" || panel === "speed" || panel === "captions" || panel === "audio") { switchPanel("settings", -1); return; }
        if (panel) { panel = ""; return; }
        if (mode === "chapters") { mode = "bar"; return; }
        if (scrub >= 0) { cancelScrub(); return; }
        if (mode === "related") { mode = "controls"; hide.restart(); return; }
        if (mode !== "hidden" && s && !message && !(fromSearch && mode === "controls")) { mode = "hidden"; return; }
        finished();
    }
    // captions smoothly lift above the controls while they're up, and sit inside the inset video
    // when a panel is open (or previewing Caption style)
    readonly property bool captionPreview: sizePicker.open || panel === "captions" || panel === "caption_style" || panel === "captions_translate" || !!csPanels[panel]
    readonly property bool captionsHigh: mode !== "hidden" && !panel
    onCaptionsHighChanged: if (ownsPlayback) video.setSubtitlePosition(captionsHigh ? 58 : 100)
    readonly property bool captionsShown: (mode !== "related" && !seeking) || captionPreview
    onCaptionsShownChanged: if (ownsPlayback) video.setSubtitleShown(captionsShown)
    onModeChanged: {
        if (mode === "hidden") dropScrub(); else landing = -1;
        if (mode === "related") { if (activeFocus) related.forceActiveFocus(); }
        else if (mode === "captionSize") { if (activeFocus) sizePicker.forceActiveFocus(); }
        else { if (activeFocus && !panel && !ending) ctl.forceActiveFocus(); related.index = 0; }
    }
    Connections {
        target: related
        function onAtTop() { player.mode = "controls"; hide.restart(); }
    }

    // the controls, left to right (every button works; no dead Ask / Thanks stubs)
    readonly property var controls: [
        {key: "channel"}, {key: "description", label: "Description"}, {key: "bell", icon: "bell"},
        {key: "prev", icon: "prev"}, {key: "play"}, {key: "next", icon: "next"},
        {key: "like", icon: "like"}, {key: "dislike", icon: "dislike"}, {key: "comments", icon: "comments-round"},
        {key: "save", icon: "save"},
        {key: "cc", icon: "cc"}, {key: "captionSize"}, {key: "settings", icon: "settings"}
    ]
    function tipFor(key) {
        if (key === "channel") return v.channel || (s ? s.channel : "") || "Channel";
        if (key === "bell") return !Y.signedIn || v.subscribed ? "Notifications" : "";
        if (key === "prev") return "Previous";
        if (key === "next") return "Next";
        if (key === "like") return v.like === "like" ? "Liked" : "Like";
        if (key === "dislike") return v.like === "dislike" ? "Disliked" : "Dislike";
        if (key === "comments") return "Comments";
        if (key === "save") return savedHere ? "Saved" : "Save";
        if (key === "cc") return captionsLit ? "Captions on" : "Captions";
        if (key === "captionSize") return "Caption size";
        if (key === "settings") return "Settings";
        return "";
    }
    function act(key) {
        if (key === "play") video.togglePause();
        else if (key === "prev") { if (video.position > 5 || !s) video.seekTo(0); }
        else if (key === "next") playNext();
        else if (key === "channel") { if (v.channelId || (s && s.channelId)) openPanel("channel"); }
        else if (key === "like" || key === "dislike") rate(key);
        else if (key === "save") openPanel("save");
        else if (key === "bell") { if (!Y.signedIn) signInFirst("subscribe"); else if (v.subscribed) openPanel("notify"); else subscribe(true); }
        else if (key === "settings") openPanel("settings");
        else if (key === "description") openPanel("description");
        else if (key === "comments") openPanel("comments");
        else if (key === "cc") toggleCaptions();
        else if (key === "captionSize" && !sizePicker.saving) {
            sizePicker.selectSaved();
            mode = "captionSize";
        }
    }

    Keys.onReleased: e => {
        if ((e.key === Qt.Key_Left || e.key === Qt.Key_Right) && !e.isAutoRepeat) heldSince = 0;
    }
    Keys.onPressed: e => {
        const k = e.key;
        if (ending) { endScreen.key(e); return; }
        if (askContinue) {
            if (k === Qt.Key_Return || k === Qt.Key_Enter) { askContinue = false; video.setPaused(false); showControls(); }
            else if (k === Qt.Key_Escape || k === Qt.Key_Back) { askContinue = false; finished(); }
            e.accepted = true;
            return;
        }
        if (k === Qt.Key_Escape || k === Qt.Key_Back) { if (!e.isAutoRepeat) back(); e.accepted = true; return; }
        if (signInOffer && (k === Qt.Key_Return || k === Qt.Key_Enter)) { if (!e.isAutoRepeat) Y.whoIsWatching(); e.accepted = true; return; }
        const speeds = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
        if ((k === Qt.Key_P || k === Qt.Key_D || k === Qt.Key_A) && !(e.modifiers & Qt.ControlModifier)) {
            const i = speeds.indexOf(speed);
            speed = k === Qt.Key_A ? 1 : speeds[Math.max(0, Math.min(speeds.length - 1, (i < 0 ? 3 : i) + (k === Qt.Key_P ? 1 : -1)))];
            video.setSpeed(speed);
            Y.toast("Playback speed: " + (speed === 1 ? "Normal" : speed + "×"));
            e.accepted = true;
            return;
        }
        if (k === Qt.Key_C && !(e.modifiers & Qt.ControlModifier)) { toggleCaptions(); e.accepted = true; return; }
        if (k === Qt.Key_M && !(e.modifiers & Qt.ControlModifier)) { Y.toast(video.toggleMute() ? "Sound off" : "Sound on"); e.accepted = true; return; }
        if (k === Qt.Key_MediaTogglePlayPause || k === Qt.Key_MediaPlay || k === Qt.Key_MediaPause || k === Qt.Key_Space) {
            if (!letGo()) video.togglePause();
            showControls();
        } else if (k === Qt.Key_AudioRewind || k === Qt.Key_MediaPrevious) {
            skip(-10);
        } else if (k === Qt.Key_AudioForward || k === Qt.Key_MediaNext) {
            skip(10);
        } else if (mode === "hidden") {
            if ((k === Qt.Key_Return || k === Qt.Key_Enter) && skipNotice) undoSkip();
            else if (k === Qt.Key_Return || k === Qt.Key_Enter) { mode = "controls"; button = 4; hide.restart(); }
            else if (k === Qt.Key_Left || k === Qt.Key_Right) { mode = "bar"; button = 4; hide.restart(); }
            else if (k === Qt.Key_Up || k === Qt.Key_Down) { mode = "controls"; button = 4; hide.restart(); }
            else return;
        } else if (mode === "bar") {
            const ok = k === Qt.Key_Return || k === Qt.Key_Enter;
            if (k === Qt.Key_Left || k === Qt.Key_Right) {
                const dir = k === Qt.Key_Left ? -1 : 1;
                if (live) liveSkip(dir * 10); else scrubBy(dir, e.isAutoRepeat);
            }
            else if (ok && scrub >= 0) playFrom(scrub);
            else if (ok) { video.togglePause(); hide.restart(); }
            else if (k === Qt.Key_Up && scrub >= 0 && chapters.length > 1) { chapterPick = Math.max(0, chapter); mode = "chapters"; }
            else if ((k === Qt.Key_Up || k === Qt.Key_Down) && scrub >= 0) cancelScrub();
            else if (k === Qt.Key_Down) { mode = "controls"; hide.restart(); }
            else if (k === Qt.Key_Up) mode = "hidden";
            else return;
        } else if (mode === "chapters") {
            if (k === Qt.Key_Left) chapterPick = Math.max(0, chapterPick - 1);
            else if (k === Qt.Key_Right) chapterPick = Math.min(chapters.length - 1, chapterPick + 1);
            else if (k === Qt.Key_Return || k === Qt.Key_Enter) playFrom(chapters[chapterPick].start);
            else if (k === Qt.Key_Down) mode = "bar";
            else if (k === Qt.Key_Up) { letGo(); mode = "hidden"; }
            else return;
        } else if (mode === "controls") {
            hide.restart();
            if (k === Qt.Key_Left) button = Math.max(0, button - 1);
            else if (k === Qt.Key_Right) button = Math.min(controls.length - 1, button + 1);
            else if (k === Qt.Key_Up) mode = "bar";
            else if (k === Qt.Key_Down) { if (related.count) mode = "related"; }
            else if (k === Qt.Key_Return || k === Qt.Key_Enter) {
                if (!e.isAutoRepeat || controls[button].key !== "description") act(controls[button].key);
            }
            else return;
        } else {
            return;
        }
        e.accepted = true;
    }

    // ------------------------------------------------------------------ the video frame (scales with side panels)
    readonly property real side: video.side !== undefined ? video.side : 0
    property bool pictured: false
    readonly property bool framed: hasVideo && !!video.hasFrame && !!s
    onFramedChanged: if (framed) pictured = true
    Item {
        id: frame
        width: player.width; height: player.height
        transformOrigin: Item.TopLeft
        scale: 1 - player.side * (1 - Y.sideRect.width / player.width)
        x: player.side * Y.sideRect.x; y: player.side * Y.sideRect.y
        Item {
            id: cover
            anchors.fill: parent
            readonly property bool want: !player.pictured
            opacity: 1
            visible: opacity > 0
            onWantChanged: { fade.stop(); if (want) opacity = 1; else fade.start(); }
            NumberAnimation { id: fade; target: cover; property: "opacity"; to: 0; duration: 240; easing.type: Easing.OutCubic }
            Rectangle {
                anchors.fill: parent
                visible: thumbImg.status !== Image.Ready
                color: "black"
                gradient: hasVideo ? undefined : demoGradient
                Gradient {
                    id: demoGradient
                    GradientStop { position: 0; color: Qt.hsla(Y.hue(player.label), 0.35, 0.22, 1) }
                    GradientStop { position: 1; color: Qt.hsla((Y.hue(player.label) + 0.2) % 1, 0.45, 0.08, 1) }
                }
            }
            Image {
                id: thumbImg
                anchors.fill: parent
                source: player.seed.thumb || (hasVideo && player.videoId ? "https://i.ytimg.com/vi/" + player.videoId + "/hqdefault.jpg" : "")
                fillMode: Image.PreserveAspectCrop
                sourceSize: Y.sz(Y.openedW, Math.round(Y.openedW * 9 / 16))
                asynchronous: true
            }
        }
        Corners {                              // the inset video's corners, rounding in as it moves
            anchors.fill: parent
            visible: player.side > 0
            r: player.side * 28 * Y.u / Math.max(0.01, frame.scale)
        }
    }
    DescriptionPanel {
        id: description
        z: 10
        objectName: "description"
        open: player.panel === "description"
        v: player.v
        d: player.dislikes < 0 ? player.meta.details || {} : Object.assign({}, player.meta.details || {}, {
            facts: ((player.meta.details || {}).facts || []).slice(0, 1).concat([{value: Y.count(player.dislikes) || "0", label: "Dislikes"}],
                                                                              ((player.meta.details || {}).facts || []).slice(1))})
        chapters: player.chapters
        onOpenChannel: { player.panel = ""; player.leaveFor(); player.openChannel(player.v.channelId); }
        findAvailable: player.momentEligible
        onFindMoment: if (player.momentEligible) player.checkCaptions(() => {
            if (player.panel === "description" && player.momentEligible) player.openPanel("moments");
        })
        onOpenComments: player.openPanel("comments")
        canSeek: !player.live
        duration: player.duration
        onSeekTo: t => { player.panel = ""; player.startFrom(t); }
        onOpenItem: it => {                    // a link in the description, as from the channel's row: Back comes back here
            player.panel = "";
            if (it.id === player.videoId) { if (it.start) player.startFrom(it.start); return; }
            if (it.type === "channel" || it.type === "playlist") player.leaveFor();
            Y.open(it);
        }
        onClosed: player.panel = ""
    }
    MomentPanel {
        id: moments
        z: 10
        open: player.panel === "moments"
        currentScope: player.momentEligible && player.openedMomentScope === player.momentScope
        track: player.momentTrack || ({})
        cachedSource: player.displaySource
        hasChapters: player.chapters.length > 0
        trackName: player.momentTrack ? player.momentTrack.name : ""
        onSourceRead: source => { if (open && currentScope) player.displaySource = source; }
        onClosed: player.closeMoment()
        onPicked: seconds => {
            if (seconds < 0 || !open || !player.momentEligible || player.openedMomentScope !== player.momentScope) return;
            if (video.seekToCue(seconds)) player.panel = "";
            else Y.toast("Couldn't jump to this caption.");
        }
    }
    CommentsPanel {
        id: comments
        z: 10
        objectName: "comments"
        open: player.panel === "comments"
        onClosed: player.panel = ""
    }
    PlayerPanel {
        id: sidePanel
        z: 10
        objectName: "panel"
        open: !!player.panel && player.panel !== "description" && player.panel !== "comments" && player.panel !== "moments"
        options: player.panelOptions
        avatar: player.panel === "channel" ? player.v.avatar || "" : ""
        name: player.panel === "channel" ? player.v.channel || "" : ""
        line: player.panel === "channel" ? [player.v.handle || "", player.v.subscribers || ""].filter(x => !!x).join(" · ") : ""
        title: player.csPanels[player.panel] ? player.csPanels[player.panel].title
             : ({notify: "Notifications", save: "Save video to…", settings: "Settings", quality: "Quality", speed: "Playback speed",
                 captions: "Subtitles/closed captions", captions_translate: "Auto-translated", caption_style: "Caption style", audio: "Audio track"})[player.panel] || ""
        subtitle: player.panel === "notify" ? "You'll get notified in the mobile app or on YouTube.com based on your account settings"
                : player.panel === "quality" ? "Auto picks the best this TV plays smoothly, up to 1080p at 60 frames a second" : ""
        onPicked: i => player.panelPick(i)
        onClosed: player.back()
    }
    CaptionSizePicker {
        id: sizePicker
        z: 10
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 56 * Y.u }
        open: player.mode === "captionSize" && !player.ending
        status: {
            if (player.captionsLit || !player.s) return "";
            return (player.s.captions || []).length || player.s.translateBase ? "Captions off" : "No captions for this video";
        }
        onClosed: { player.mode = "controls"; hide.restart(); }
    }

    // Video-aligned overlay layer above the controls scrim (so captions, Stats for nerds, and
    // quick-seek feedback stay crisp and un-dimmed, while still scaling with the inset video)
    Item {
        id: frameOverlay
        z: 2
        width: frame.width; height: frame.height
        transformOrigin: Item.TopLeft
        scale: frame.scale
        x: frame.x; y: frame.y

        CaptionOverlay {
            id: captionsOverlay
            anchors.fill: parent
            scaleBase: Y.u
            style: sizePicker.open ? Object.assign({}, Y.captionStyle(), {size: sizePicker.previewSize}) : Y.captionStyle()
            maxWidth: sizePicker.open ? sizePicker.width : width * 0.84
            text: player.captionPreview ? "Subtitles/CC look like this"
                : (player.captionsOn && video && video.subTextValue ? video.subTextValue : "")
            opacity: player.captionsShown && !player.ending ? 1 : 0
            bottomMargin: sizePicker.open ? sizePicker.height + 76 * Y.u
                        : player.captionPreview || player.panel ? 44 * Y.u : (player.captionsHigh ? 430 * Y.u : 54 * Y.u)
        }

        Rectangle {
            id: statsHud
            visible: player.statsOn && !player.ending
            x: 44 * Y.u
            y: player.shown && !player.panel && !player.seeking ? 232 * Y.u : 44 * Y.u
            Behavior on y { NumberAnimation { duration: 180; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
            width: Math.min(parent.width * 0.48, statsCol.implicitWidth + 44 * Y.u)
            height: statsCol.implicitHeight + 32 * Y.u
            radius: 14 * Y.u
            color: "#e0121212"
            border.color: "#38ffffff"; border.width: 1.5 * Y.u
            Column {
                id: statsCol
                x: 22 * Y.u; y: 16 * Y.u
                spacing: 6 * Y.u
                Repeater {
                    model: {
                        const st = player.statSnap || {};
                        const res = st.width && st.height ? (st.width + "×" + st.height + (st.fps ? " @ " + st.fps + " fps" : ""))
                                  : (player.s && player.s.height ? (player.s.width + "×" + player.s.height + (player.s.fps ? " @ " + Math.round(player.s.fps) + " fps" : "")) : "—");
                        const codecs = [st.vcodec || (player.s ? player.s.vcodec : ""), st.acodec || (player.s ? player.s.acodec : "")].filter(x => !!x).join(" / ") || "—";
                        const buf = (st.cacheSec !== undefined ? st.cacheSec.toFixed(1) + " s" : Math.max(0, player.cached - player.pos).toFixed(1) + " s")
                                  + (st.cacheMb ? " (" + st.cacheMb.toFixed(1) + " MB)" : "");
                        return [
                            ["Video ID", player.videoId || "—"],
                            ["Resolution", res],
                            ["Codecs", codecs],
                            ["Buffer", buf],
                            ["Dropped", String(st.dropped || 0) + " frames"],
                            ["Playback", (player.speed === 1 ? "1.0×" : player.speed + "×") + (player.s && player.s.protocol ? " · " + player.s.protocol.toUpperCase() : "")]
                        ];
                    }
                    Row {
                        required property var modelData
                        spacing: 16 * Y.u
                        Text { width: 140 * Y.u; text: parent.modelData[0]; color: Y.dim; font.family: Y.monoSansFont; font.pixelSize: 20 * Y.u }
                        Text { text: parent.modelData[1]; color: Y.text; font.family: Y.monoSansFont; font.pixelSize: 20 * Y.u; font.weight: Font.Medium }
                    }
                }
            }
        }
    }

    // Quick-seek feedback pill (-10s / +10s, accumulating on rapid taps)
    Rectangle {
        id: quickPill
        z: 3
        readonly property bool active: player.quickAccum !== 0 && !player.panel && !player.ending
        x: player.quickDir < 0 ? 180 * Y.u : parent.width - width - 180 * Y.u
        anchors.verticalCenter: parent.verticalCenter
        width: quickText.implicitWidth + 64 * Y.u
        height: 84 * Y.u
        radius: height / 2
        color: "#cc181818"
        opacity: active ? 1 : 0
        visible: opacity > 0
        scale: active ? 1 : 0.92
        Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
        Text {
            id: quickText
            anchors.centerIn: parent
            property int said: 0                // (kept while the pill fades)
            Connections { target: player; function onQuickAccumChanged() { if (player.quickAccum) quickText.said = player.quickAccum; } }
            text: (said > 0 ? "+" : "") + said + " s"
            color: Y.text; font.family: Y.font; font.pixelSize: 32 * Y.u; font.weight: Font.Bold
        }
    }

    Item {
        id: overlay
        anchors.fill: parent
        opacity: player.shown && !player.panel && !sizePicker.open && !player.ending ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }

        Rectangle { anchors.fill: parent; color: player.mode === "related" ? "#c7000000" : "#85000000"; Behavior on color { ColorAnimation { duration: 220 } } }
        Rectangle {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 520 * Y.u
            gradient: Gradient {
                GradientStop { position: 0; color: "#0008051e" }
                GradientStop { position: 0.5; color: "#c708051e" }
                GradientStop { position: 1; color: "#ff08051e" }
            }
        }

        Item {
            id: sheet
            width: parent.width
            height: parent.height
            y: player.mode === "related" ? -480 * Y.u : 0
            Behavior on y { NumberAnimation { duration: 220; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }

            Column {                           // the title (up to 2 lines, as YouTube TV) and channel
                x: 96 * Y.u; y: 80 * Y.u
                width: Math.min(parent.width - 2 * x, 1280 * Y.u)
                spacing: 10 * Y.u
                opacity: player.mode === "related" || player.seeking ? 0 : 1
                Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
                Text {
                    width: parent.width
                    text: player.label
                    textFormat: Text.PlainText
                    color: Y.text
                    font.family: Y.font; font.pixelSize: 40 * Y.u; font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                    lineHeightMode: Text.FixedHeight; lineHeight: 50 * Y.u
                    style: Text.Raised; styleColor: "#40000000"
                }
                Row {
                    spacing: 12 * Y.u
                    Rectangle {
                        visible: player.live
                        width: liveT.implicitWidth + 16 * Y.u; height: liveT.implicitHeight + 4 * Y.u; radius: 4 * Y.u
                        color: player.liveBack ? "#606060" : "#cc0000"
                        anchors.verticalCenter: parent.verticalCenter
                        Text { id: liveT; anchors.centerIn: parent; text: "LIVE"; color: "white"; font.family: Y.font; font.pixelSize: 22 * Y.u; font.weight: Font.Bold }
                    }
                    Text {
                        text: [player.v.channel || (player.s ? player.s.channel : "") || (player.seed.lines || [])[0] || "",
                               player.v.views || "", player.v.date || ""].filter(x => !!x).join(" • ")
                        textFormat: Text.PlainText
                        color: Y.soft
                        font.family: Y.font; font.pixelSize: Y.tMeta
                    }
                }
            }

            // ---------------------------------------------------------------- time, chapter, bar
            Item {
                id: barArea
                x: 96 * Y.u; y: 655 * Y.u
                width: parent.width - 192 * Y.u
                height: 70 * Y.u
                opacity: player.mode === "related" ? 0 : 1
                visible: !player.message
                Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
                Rectangle {
                    visible: player.live
                    width: liveBar.implicitWidth + 20 * Y.u; height: 34 * Y.u; radius: 6 * Y.u
                    color: player.liveBack ? "#606060" : "#cc0000"
                    Text { id: liveBar; anchors.centerIn: parent; text: "LIVE"; color: "white"; font.family: Y.font; font.pixelSize: 22 * Y.u; font.weight: Font.Bold }
                }
                Item {
                    visible: player.live
                    y: 59 * Y.u; width: parent.width; height: 6 * Y.u
                    readonly property real frac: player.liveWindow > 0 ? Math.max(0, Math.min(1, 1 - player.liveBehind / player.liveWindow)) : 1
                    Rectangle { anchors.fill: parent; radius: height / 2; color: "#5affffff" }
                    Rectangle { width: parent.frac * parent.width; height: parent.height; radius: height / 2; color: Y.red }
                    Rectangle {
                        visible: player.liveBack || player.liveTarget >= 0 || player.mode === "bar"
                        x: parent.frac * parent.width - width / 2
                        anchors.verticalCenter: parent.verticalCenter
                        width: 22 * Y.u; height: width; radius: width / 2
                        color: Y.red
                    }
                }
                Text {
                    visible: !player.seeking
                    x: player.live ? liveBar.implicitWidth + 34 * Y.u : 0
                    y: 5 * Y.u
                    text: player.live ? (player.liveBack ? Y.clock(player.liveBehind) + " behind live" : "")
                                      : Y.clock(player.shownPos) + (player.chapter >= 0 ? " • " + player.chapters[player.chapter].title : "")
                    color: "#babac0"
                    font.family: Y.font; font.pixelSize: 24 * Y.u; font.weight: Font.Medium
                }
                Text {
                    visible: !player.seeking
                    anchors.right: parent.right
                    y: 5 * Y.u
                    text: player.live ? "" : Y.settings.remaining_time ? "-" + Y.clock(Math.max(0, player.duration - player.pos)) : Y.clock(player.duration)
                    color: Y.dim
                    font.family: Y.font; font.pixelSize: 24 * Y.u; font.weight: Font.Medium
                }
                Item {                         // the bar, cut at the chapters; thickens cleanly with the focus
                    id: bar
                    visible: !player.live
                    y: 59 * Y.u - height / 2
                    width: parent.width
                    height: player.onBar ? 12 * Y.u : 8 * Y.u
                    Behavior on height { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                    readonly property real frac: player.duration > 0 ? Math.min(1, player.shownPos / player.duration) : 0
                    readonly property var cuts: {
                        const d = player.duration, c = player.chapters;
                        if (!(d > 0) || c.length < 2) return [{a: 0, b: 1}];
                        const out = [];
                        for (let i = 0; i < c.length; i++)
                            out.push({a: Math.min(1, Math.max(0, c[i].start / d)), b: Math.min(1, i + 1 < c.length ? c[i + 1].start / d : 1)});
                        return out;
                    }
                    readonly property real ends: replayed.visible ? 0 : height / 2   // (square under the curve, as YouTube's)
                    ReplayCurve {
                        id: replayed
                        objectName: "replayed"
                        anchors { left: parent.left; right: parent.right; bottom: parent.top }
                        height: 42 * Y.u       // (up to the marker's time over it)
                        parts: player.live ? [] : player.meta.replayed || []
                        cuts: bar.cuts
                        opacity: player.seeking ? 1 : 0
                        visible: opacity > 0 && outline !== ""
                        Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                    }
                    Repeater {
                        model: bar.cuts
                        Item {
                            required property var modelData
                            required property int index
                            readonly property real gapPx: index < bar.cuts.length - 1 ? 5 * Y.u : 0
                            x: modelData.a * bar.width
                            width: Math.max(1, (modelData.b - modelData.a) * bar.width - gapPx)
                            height: bar.height
                            Rectangle { anchors.fill: parent; radius: bar.ends; color: "#5affffff" }
                            Rectangle {
                                width: Math.max(0, Math.min(parent.width, (player.duration > 0 ? Math.min(1, player.cached / player.duration) : 0) * bar.width - parent.x))
                                height: parent.height
                                radius: bar.ends
                                color: "#59ffffff"
                                visible: !player.live
                            }
                            Rectangle {
                                width: Math.max(0, Math.min(parent.width, bar.frac * bar.width - parent.x))
                                height: parent.height
                                radius: bar.ends
                                color: player.onBar ? Y.red : Y.text
                                Behavior on color { ColorAnimation { duration: 150 } }
                            }
                        }
                    }
                    Repeater {
                        model: Y.settings.sponsorblock && player.duration > 0 ? player.segments : []
                        Rectangle {
                            required property var modelData
                            readonly property real w: Math.max(8 * Y.u, (Math.min(modelData.end, player.duration) - modelData.start) / player.duration * bar.width)
                            x: Math.max(0, Math.min(modelData.start / player.duration * bar.width, bar.width - w))
                            width: w
                            height: bar.height
                            radius: x + width >= bar.width - 1 || x <= 0 ? height / 2 : 0
                            color: Y.segmentColors[modelData.category] || Y.sponsor
                        }
                    }
                    Rectangle {                // the playhead with the focus on the bar (scales smoothly in/out)
                        visible: scale > 0.01
                        scale: player.onBar ? 1 : 0
                        Behavior on scale { NumberAnimation { duration: 150; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
                        x: bar.frac * bar.width - width / 2
                        anchors.verticalCenter: parent.verticalCenter
                        width: 32 * Y.u; height: width; radius: width / 2
                        color: Y.text
                    }
                }
            }

            // ---------------------------------------------------------------- storyboard & chapters while seeking
            Image {                            // the whole video in small, kept from the start: a picture at once wherever the marker goes
                readonly property var small: player.s && player.s.storyboard ? player.s.storyboard.small : null
                visible: false
                asynchronous: true
                source: player.pictured && small ? small.sheets[0].url : ""
            }
            Item {
                id: frameAt
                visible: player.seeking && player.chapters.length <= 1 && !player.live
                width: parent.width; height: parent.height
                readonly property real cardW: 336 * Y.u
                readonly property real anchorX: Math.max(96 * Y.u + cardW / 2, Math.min(width - 96 * Y.u - cardW / 2, barArea.x + bar.frac * bar.width))
                BarFrame {
                    x: frameAt.anchorX - frameAt.cardW / 2; y: 387 * Y.u
                    width: frameAt.cardW; height: 189 * Y.u
                    board: player.s ? player.s.storyboard : null
                    at: player.shownPos
                }
                Text {
                    x: frameAt.anchorX - width / 2
                    y: 649 * Y.u - height / 2
                    text: Y.clock(player.shownPos)
                    color: Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Medium
                    style: Text.Raised; styleColor: "#60000000"
                }
            }
            Item {
                id: strip
                visible: player.seeking && player.chapters.length > 1
                width: parent.width
                height: parent.height
                readonly property int cur: player.mode === "chapters" ? player.chapterPick : Math.max(0, player.chapter)
                readonly property real cardW: 336 * Y.u
                readonly property real pitch: cardW + 18 * Y.u
                readonly property real anchorX: Math.max(96 * Y.u + cardW / 2, Math.min(width - 96 * Y.u - cardW / 2, barArea.x + bar.frac * bar.width))
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 340 * Y.u - height / 2
                    text: player.mode === "chapters" ? "OK plays from the chapter" : "Press up to view chapters"
                    color: Y.text; font.family: Y.font; font.pixelSize: 24 * Y.u
                    style: Text.Raised; styleColor: "#80000000"
                }
                Repeater {
                    model: player.chapters
                    Item {
                        id: chap
                        required property var modelData
                        required property int index
                        readonly property bool cur: index === strip.cur
                        readonly property bool picking: cur && player.mode === "chapters"
                        x: strip.anchorX - strip.cardW / 2 + (index - strip.cur) * strip.pitch
                        y: 387 * Y.u
                        visible: x > -strip.cardW && x < strip.width
                        width: strip.cardW; height: 290 * Y.u
                        Behavior on x { NumberAnimation { duration: 160; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
                        Rectangle {
                            width: parent.width; height: 189 * Y.u; radius: 12 * Y.u
                            color: Qt.hsla(Y.hue(chap.modelData.title), 0.45, 0.28, 1)
                            RoundImage {
                                anchors.fill: parent
                                radius: 12 * Y.u
                                cover: true
                                source: chap.modelData.thumb || ""
                                visible: !!chap.modelData.thumb
                            }
                            BarFrame {         // the marker's own moment, in its chapter's place
                                anchors.fill: parent
                                radius: 12 * Y.u
                                board: chap.cur && !chap.picking && player.s ? player.s.storyboard : null
                                at: player.shownPos
                            }
                            Rectangle {
                                opacity: chap.picking ? 1 : 0
                                visible: opacity > 0
                                Behavior on opacity { NumberAnimation { duration: 120 } }
                                x: -Y.ring; y: -Y.ring
                                width: parent.width + 2 * Y.ring; height: parent.height + 2 * Y.ring
                                radius: parent.radius + Y.ring
                                color: "transparent"
                                border.color: Y.text; border.width: Y.ring
                            }
                        }
                        Text {
                            y: 226 * Y.u - height / 2
                            width: parent.width
                            horizontalAlignment: chap.cur ? Text.AlignHCenter : Text.AlignLeft
                            text: chap.modelData.title
                            color: chap.cur ? Y.text : Y.soft
                            font.family: Y.font; font.pixelSize: 24 * Y.u; font.weight: chap.cur ? Font.Bold : Font.Medium
                            elide: Text.ElideRight
                            style: Text.Raised; styleColor: "#60000000"
                        }
                        Text {
                            visible: chap.cur
                            y: 262 * Y.u - height / 2
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            text: Y.clock(player.mode === "chapters" ? chap.modelData.start : player.shownPos)
                            color: Y.text; font.family: Y.font; font.pixelSize: 24 * Y.u
                            style: Text.Raised; styleColor: "#60000000"
                        }
                    }
                }
            }

            // ---------------------------------------------------------------- the controls
            Item {
                id: row
                x: 96 * Y.u; y: 741 * Y.u
                width: parent.width - 192 * Y.u
                height: 96 * Y.u
                opacity: player.mode === "related" || player.seeking ? 0 : 1
                Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
                readonly property bool live: player.mode === "controls" && player.activeFocus
                function on(i) { return live && player.button === i; }

                Row {                          // the channel, Description, the bell / Subscribe
                    id: leftGroup
                    spacing: 14 * Y.u
                    anchors.verticalCenter: parent.verticalCenter
                    Rectangle {
                        id: btn0
                        width: 72 * Y.u; height: width; radius: width / 2
                        color: row.on(0) ? Y.text : "#1fffffff"
                        Behavior on color { ColorAnimation { duration: Y.tFocus } }
                        RoundImage {
                            anchors { fill: parent; margins: row.on(0) ? 5 * Y.u : 0 }
                            source: player.v.avatar || ""
                            fallback: player.v.channel || ""
                        }
                    }
                    Rectangle {
                        id: btn1
                        width: descT.implicitWidth + 66 * Y.u; height: 72 * Y.u; radius: height / 2
                        color: row.on(1) ? Y.text : "#1fffffff"
                        Behavior on color { ColorAnimation { duration: Y.tFocus } }
                        Text { id: descT; anchors.centerIn: parent; text: "Description"; color: row.on(1) ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Medium }
                    }
                    CtlButton {
                        id: btn2Bell
                        visible: !Y.signedIn || !!player.v.subscribed
                        icon: ({all: "bell-all", none: "bell-off"})[player.v.notify] || "bell"
                        on: row.on(2)
                    }
                    Rectangle {
                        id: btn2Sub
                        visible: Y.signedIn && !player.v.subscribed
                        width: subT.implicitWidth + 64 * Y.u; height: 72 * Y.u; radius: height / 2
                        color: row.on(2) ? Y.text : "#1fffffff"
                        Behavior on color { ColorAnimation { duration: Y.tFocus } }
                        Text { id: subT; anchors.centerIn: parent; text: "Subscribe"; color: row.on(2) ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Medium }
                    }
                }
                Row {                          // previous, play/pause, next
                    id: centerGroup
                    anchors.centerIn: parent
                    spacing: 18 * Y.u
                    CtlButton { id: btn3; icon: "prev"; on: row.on(3); anchors.verticalCenter: parent.verticalCenter }
                    CtlButton {
                        id: btn4
                        icon: video.paused || !player.s ? "play" : "pause"
                        big: true
                        on: row.on(4)
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    CtlButton { id: btn5; icon: "next"; on: row.on(5); anchors.verticalCenter: parent.verticalCenter }
                }
                Row {                          // like, dislike, comments, save | captions, caption size, settings
                    id: rightGroup
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                    spacing: 14 * Y.u
                    Rectangle {
                        width: actions.implicitWidth; height: 72 * Y.u; radius: height / 2
                        color: "#1fffffff"
                        Row {
                            id: actions
                            CtlButton { id: likeButton; icon: player.v.like === "like" ? "like-filled" : "like"; on: row.on(6); plain: true }
                            CtlButton { id: dislikeButton; icon: player.v.like === "dislike" ? "dislike-filled" : "dislike"; on: row.on(7); plain: true }
                            CtlButton { id: commentsButton; icon: "comments"; on: row.on(8); plain: true }
                            CtlButton { id: saveButton; icon: player.savedHere ? "save-filled" : "save"; on: row.on(9); plain: true }
                        }
                    }
                    Rectangle {
                        width: captionButtons.implicitWidth; height: 72 * Y.u; radius: height / 2
                        color: "#1fffffff"
                        Row {
                            id: captionButtons
                            CtlButton { id: ccButton; icon: player.captionsLit ? "cc-filled" : "cc"; on: row.on(10); plain: true; marked: player.captionsLit }
                            CtlButton {
                                id: sizeButton
                                on: row.on(11); plain: true
                                Text {
                                    anchors.centerIn: parent
                                    text: "Aa"; color: sizeButton.on ? Y.ink : Y.text
                                    font.family: Y.font; font.pixelSize: 32 * Y.u; font.weight: Font.DemiBold
                                }
                            }
                            CtlButton { id: settingsButton; icon: "settings"; on: row.on(12); plain: true }
                        }
                    }
                }

                // Focused button tooltip directly below the active button (as YouTube TV shows it)
                Text {
                    id: ctlTip
                    readonly property var targets: [btn0, btn1, btn2Bell.visible ? btn2Bell : btn2Sub, btn3, btn4, btn5,
                                                    likeButton, dislikeButton, commentsButton, saveButton, ccButton, sizeButton, settingsButton]
                    readonly property Item activeBtn: targets[player.button] || null
                    readonly property string said: row.live ? player.tipFor((player.controls[player.button] || {}).key || "") : ""
                    property string last: ""
                    onSaidChanged: if (said) last = said
                    text: said || last
                    opacity: said ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                    readonly property real centerInRow: activeBtn ? activeBtn.mapToItem(row, activeBtn.width / 2, 0).x : 0
                    x: Math.max(0, Math.min(row.width - width, centerInRow - width / 2))
                    Behavior on x { enabled: ctlTip.opacity > 0; NumberAnimation { duration: 130; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
                    y: row.height + 10 * Y.u
                    color: Y.text
                    font.family: Y.font; font.pixelSize: 22 * Y.u; font.weight: Font.Medium
                    style: Text.Raised; styleColor: "#80000000"
                }
            }

            // ---------------------------------------------------------------- related videos
            Feed {
                id: related
                objectName: "related"
                y: 948 * Y.u
                width: parent.width
                height: 532 * Y.u
                indent: 96 * Y.u
                cardW: 552 * Y.u
                fixed: true
                behind: "transparent"
                visible: player.mode !== "hidden" && !player.seeking
                onOpen: it => Y.open(it)
            }
        }

        Rectangle {                            // why it won't play: a card over the picture
            visible: !!player.message
            anchors.centerIn: parent
            width: Math.min(parent.width * 0.66, whyText.paintedWidth + 120 * Y.u)
            height: whyText.paintedHeight + 90 * Y.u
            radius: 24 * Y.u
            color: "#e6121212"
            border.color: "#33ffffff"; border.width: 2 * Y.u
        }
        Text {                                 // loading, or why it won't play
            id: whyText
            visible: !player.s || !!player.message || player.waitLeft > 0
            anchors.centerIn: parent
            anchors.verticalCenterOffset: !player.message && player.waitLeft <= 0 ? 52 * Y.u : 0
            width: parent.width * 0.6
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: player.signInOffer ? "YouTube wants you signed in to play this.\nOK: sign in or choose an account · Back to go back."
                : player.message ? player.message + "\nBack to go back."
                : player.preparing ? "Getting YouTube ready. On a new box this takes a minute or two."
                : player.waitLeft > 0 ? "Starting in " + player.waitLeft + " s (YouTube holds it back as long as its ads would play)" : "Loading…"
            color: Y.text
            font.family: Y.font; font.pixelSize: 32 * Y.u
            style: Text.Raised; styleColor: "#80000000"
        }
        Spinner {                              // always moving while loading or preparing a video
            visible: (!player.s || player.preparing) && !player.message && player.waitLeft <= 0
            anchors { horizontalCenter: whyText.horizontalCenter; bottom: whyText.top; bottomMargin: 28 * Y.u }
            color: Y.text
            implicitWidth: 64 * Y.u
        }
    }
    Rectangle {                                // "Video paused. Continue watching?"
        visible: player.askContinue
        anchors.fill: parent
        color: "#b3000000"
        Column {
            anchors.centerIn: parent
            spacing: 36 * Y.u
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Video paused. Continue watching?"; color: Y.text; font.family: Y.font; font.pixelSize: 44 * Y.u; font.weight: Font.Bold }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: yesT.implicitWidth + 96 * Y.u; height: 80 * Y.u; radius: height / 2
                color: Y.text
                Text { id: yesT; anchors.centerIn: parent; text: "Yes"; color: Y.ink; font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Medium }
            }
        }
    }
    Rectangle {                                // SponsorBlock: what was skipped, OK (controls hidden) undoes it
        visible: !!player.skipNotice && !player.panel && !player.ending
        anchors { right: parent.right; rightMargin: 96 * Y.u; top: parent.top; topMargin: 96 * Y.u }
        height: 72 * Y.u
        width: noticeRow.implicitWidth + 56 * Y.u
        radius: height / 2
        color: "#e6212121"
        Row {
            id: noticeRow
            anchors.centerIn: parent
            spacing: 16 * Y.u
            Rectangle { width: 16 * Y.u; height: width; radius: width / 2; anchors.verticalCenter: parent.verticalCenter
                        color: player.skipNotice ? Y.segmentColors[(player.segments.find(g => g.label === player.skipNotice.label) || {}).category] || Y.sponsor : Y.sponsor }
            Text { text: player.skipNotice ? "Skipped: " + player.skipNotice.label : ""; color: Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Medium; anchors.verticalCenter: parent.verticalCenter }
            Text { visible: player.mode === "hidden"; text: "OK to undo"; color: Y.dim; font.family: Y.font; font.pixelSize: 26 * Y.u; anchors.verticalCenter: parent.verticalCenter }
        }
    }
    EndScreen {
        id: endScreen
        z: 20
        objectName: "endscreen"
        anchors.fill: parent
        visible: player.ending
        onPlayNow: { player.ending = false; ctl.forceActiveFocus(); player.playNext(); }
        onReplay: { player.ending = false; ctl.forceActiveFocus(); player.start(player.videoId, 0); }
        onOpenItem: it => { player.ending = false; ctl.forceActiveFocus(); Y.open(it); }
        onLeave: { player.ending = false; player.finished(); }
    }
    Rectangle {                                // buffering
        id: busy
        visible: !!player.s && video.buffering && !video.paused
        anchors.centerIn: parent
        width: 96 * Y.u; height: width; radius: width / 2
        color: "#80000000"
        border.color: Y.text; border.width: 6 * Y.u
        RotationAnimation on rotation { running: busy.visible; from: 0; to: 360; duration: 1200; loops: Animation.Infinite }
        Rectangle { width: 22 * Y.u; height: width; radius: width / 2; color: Y.red; x: parent.width / 2 - width / 2; y: -4 * Y.u }
    }
}
