// couchbox-yt: YouTube as a native TV app (started by /usr/lib/couchbox/bin/couchbox-yt), laid out
// like YouTube's TV app. The guide on the left picks the page (Home, the tabs, Search...);
// channels and the player open on top of the pages, and Back goes back down. Left from a page's
// first column, or Back, goes to the guide; Back from the guide goes Home, and from Home's guide
// leaves the app. With accounts on the TV it starts on "Who's watching" (ProfilesPage); Add
// account shows a code for youtube.com/activate (SignInPage). The back end is
// couchbox.services.youtube, ytauth and ytstream, through Backend's threads.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import CouchPlayer

ApplicationWindow {
    id: win
    width: 1920
    height: 1080
    visible: true
    visibility: shot ? Window.Windowed : Window.FullScreen
    title: "YouTube"
    color: Y.bg
    font.family: Y.font

    readonly property var args: Qt.application.arguments
    function arg(name) { const i = args.indexOf(name); return i >= 0 ? args[i + 1] || "" : ""; }
    readonly property string shot: arg("--shot")
    readonly property real u: height / 1080
    onUChanged: Y.u = u

    property string section: "home"
    readonly property SearchPage headerSearch: stack.currentItem as SearchPage
    property bool ready: false
    readonly property bool playing: stack.depth > 0 && stack.currentItem && stack.currentItem.videoId !== undefined
    onPlayingChanged: if (!playing) control.resetQueueSession()
    // An open player below browsing or Search keeps its place until Back reaches it.
    function playerUnder() {
        for (let i = 0; i < stack.depth; i++) { const it = stack.get(i, StackView.DontLoad); if (it && it.videoId !== undefined) return true; }
        return false;
    }
    readonly property var tabs: ({music: 1, gaming: 1, news: 1, podcasts: 1, movies: 1, live: 1, sports: 1})
    property bool selecting: false
    property bool picking: false               // "Who's watching" is up
    property int pickerDepth: 0                // Add account opens a sign-in page above the picker
    property bool shortsBehind: false          // Shorts opened from the guide, waiting beside it: the guide has the focus
    // Library's tiles that need no account (a guest's Library shows them over its sign-in note)
    readonly property var guestTiles: [{title: "Movies & TV", id: "FEstorefront", colors: ["#7a5600", "#d6a10a"]},
                                       {title: "Podcasts", id: "FEtopics_podcasts", colors: ["#6a0f6a", "#b0209a"]}]
    property bool pickedAtStart: false         // ... as the app started (Back there leaves the app)
    property string pendingOpen: ""            // asked for (control socket) before the app was ready
    property bool viewerReady: false
    readonly property string queueViewerId: Y.profile ? Y.profile.id : ""
    readonly property bool castPlaying: playing && !!stack.currentItem.castOwned
    onCastPlayingChanged: control.resetQueueSession()
    readonly property string phoneQueueProblem: {
        if (picking || selecting || !viewerReady) return "Choose a viewer on the TV, then play a video.";
        if (!active || !playing) return control.queueHint();
        if (castPlaying) return "Use the casting phone to add to this queue.";
        if (Y.queueAuto) return "A playlist is playing. Start a video outside the playlist to add to the queue.";
        const p = stack.currentItem;
        if (!p.start || !p.s || !video.hasFrame || p.ending || video.ended || p.message)
            return "Play a video in the regular YouTube player on the TV, then try again.";
        return "";
    }
    function makeQueueItem(it) {
        const copy = Object.assign({}, it || {});
        if (!copy.entry || !/^[0-9a-f]{32}$/.test(String(copy.entry)))
            copy.entry = control.newQueueEntryId();
        return copy;
    }
    function queueDurationSeconds(it) {
        if (!it || it.live || it.type === "live") return null;
        if (typeof it.seconds === "number" && isFinite(it.seconds) && it.seconds >= 0) return Math.round(it.seconds);
        const dur = String(it.duration || "").trim();
        if (!/^\d+(?::\d{1,2}){1,2}$/.test(dur)) return null;
        return dur.split(":").reduce((n, part) => n * 60 + parseInt(part, 10), 0);
    }
    function queueStateJson() {
        if (picking || selecting || !viewerReady)
            return JSON.stringify({readable: false, canEdit: false, reason: "Choose a viewer on the TV, then play a video."});
        if (!active || !playing)
            return JSON.stringify({readable: false, canEdit: false, reason: control.queueHint()});
        if (castPlaying)
            return JSON.stringify({readable: false, canEdit: false, reason: "Use the casting phone to manage this queue."});
        if (Y.queueAuto)
            return JSON.stringify({readable: false, canEdit: false, reason: "A playlist is playing. Start a video outside the playlist to use the queue."});
        const p = stack.currentItem;
        if (!p || !p.start)
            return JSON.stringify({readable: false, canEdit: false, reason: "Play a regular video in Couchbox YouTube on the TV to use the queue."});
        if (p.message)
            return JSON.stringify({readable: false, canEdit: false, reason: control.queueHint()});

        let mutated = false;
        const normalizedQueue = Y.queue.map(it => {
            if (it && typeof it.entry === "string" && /^[0-9a-f]{32}$/.test(it.entry)) return it;
            mutated = true;
            return win.makeQueueItem(it);
        });
        if (mutated) Y.queue = normalizedQueue;

        let canEdit = true;
        let reason = null;
        if (p.ending) {
            canEdit = false;
            reason = (Y.queue.length > 0 || Y.settings.autoplay !== false)
                ? "Starting the next video on the TV."
                : "This video ended. Play a video on the TV to edit the queue.";
        } else if (!p.s || !video.hasFrame) {
            canEdit = false;
            reason = "Loading the video on the TV.";
        } else if (video.ended) {
            canEdit = false;
            reason = (Y.queue.length > 0 || Y.settings.autoplay !== false)
                ? "Starting the next video on the TV."
                : "This video ended. Play a video on the TV to edit the queue.";
        }

        const curLive = !!p.live;
        const curDur = p.duration > 0 ? Math.round(p.duration) : win.queueDurationSeconds(p.seed);
        const curChannel = (p.v && p.v.channel) || (p.s && p.s.channel)
            || (p.seed && (p.seed.channel || (p.seed.lines && p.seed.lines[0]))) || "";
        const current = p.videoId ? {
            id: String(p.videoId),
            title: String(p.label || ""),
            channel: String(curChannel || ""),
            seconds: curLive ? null : curDur,
            live: curLive
        } : null;

        const entries = Y.queue.map(it => {
            const isLive = !!(it.live || it.type === "live");
            return {
                entry: String(it.entry || ""),
                id: String(it.id || ""),
                title: String(it.title || ""),
                channel: String(it.channel || (it.lines && it.lines[0]) || ""),
                seconds: isLive ? null : win.queueDurationSeconds(it),
                live: isLive
            };
        });
        return JSON.stringify({readable: true, canEdit: canEdit, reason: reason, current: current, entries: entries});
    }
    function applyPhoneQueueEdit(opJson: string) {
        const req = JSON.parse(opJson);
        const op = req.op;
        if (op === "add") {
            const v = req.video;
            const isLive = !!v.live;
            const secs = (!isLive && typeof v.seconds === "number") ? Math.round(v.seconds) : null;
            const item = {
                entry: req.entry,
                type: isLive ? "live" : "video",
                id: v.id,
                title: v.title,
                channel: v.channel,
                lines: v.channel ? [v.channel] : [],
                duration: (!isLive && secs !== null && secs > 0) ? Y.clock(secs) : "",
                seconds: secs,
                live: isLive,
                thumb: demo ? "" : "https://i.ytimg.com/vi/" + v.id + "/hqdefault.jpg"
            };
            const list = Y.queue.slice();
            if (req.before) {
                const idx = list.findIndex(x => x && x.entry === req.before);
                if (idx < 0) return "missing_before";
                list.splice(idx, 0, item);
            } else {
                list.push(item);
            }
            Y.queue = list;
            return "ok";
        }
        if (op === "move") {
            const list = Y.queue.slice();
            const fromIdx = list.findIndex(x => x && x.entry === req.entry);
            if (fromIdx < 0) return "missing_entry";
            if (req.before) {
                if (req.before === req.entry) return "ok";
                if (!list.some(x => x && x.entry === req.before)) return "missing_before";
                const moved = list.splice(fromIdx, 1)[0];
                const toIdx = list.findIndex(x => x && x.entry === req.before);
                list.splice(toIdx, 0, moved);
            } else {
                const moved = list.splice(fromIdx, 1)[0];
                list.push(moved);
            }
            Y.queue = list;
            return "ok";
        }
        if (op === "remove") {
            const list = Y.queue.slice();
            const idx = list.findIndex(x => x && x.entry === req.entry);
            if (idx < 0) return "missing_entry";
            list.splice(idx, 1);
            Y.queue = list;
            return "ok";
        }
        if (op === "clear") {
            Y.queue = [];
            return "ok";
        }
        return "unknown_op";
    }
    function appendPhoneVideo(id: string, seconds: int) {
        Y.queue = Y.queue.concat([win.makeQueueItem({
            type: "video",
            id: id,
            phoneStart: seconds,
            title: "Video from your phone",
            channel: "",
            lines: [],
            thumb: demo ? "" : "https://i.ytimg.com/vi/" + id + "/hqdefault.jpg"
        })]);
    }
    function clearViewerQueue() {
        control.resetQueueSession();
        Y.clearViewerQueues();
    }

    Component.onCompleted: {
        Y.u = u;
        Y.video = video;
        Y.shot = !!shot;
        Y.call("status", {}, r => {
            guide.entries = r.guide;
            ready = true;
            const o = pendingOpen || arg("--open");
            pendingOpen = "";
            const want = args.indexOf("--profile") >= 0 ? arg("--profile") : null;
            const profiles = r.profiles || [];
            const cur = profiles.find(p => p.id === r.current);
            if (want === "pick" || (want === null && !r.demo && profiles.length && !o)) { pickedAtStart = true; showProfiles(); }
            else if (want !== null) win.use(want, o);
            else if (r.demo) win.use(cur ? cur.id : "", o);            // the demo: as its first profile
            else win.use(profiles.find(p => p.id === r.last) ? r.last : "", o);
        }, e => { problem.text = e; });
    }
    // watch as a profile ("" a guest), then Home (or what --open asked for)
    function use(pid, then) {
        if (selecting) return;
        if (picking) toast.opacity = 0;
        selecting = true;
        if (stack.currentItem && stack.currentItem.closeMoment) stack.currentItem.closeMoment();
        control.resetQueueSession();
        Y.call("use", {id: pid || ""}, r => {
            selecting = false;
            started(r, pendingOpen || then);
            pendingOpen = "";
        }, e => {
            selecting = false;
            if (!Y.viewerEpoch) pickedAtStart = true;
            showProfiles(pid || "guest");
            Y.toast(e);
        });
    }
    function resetFeeds() {
        home.reset();
        for (const loader of [tabL, libraryL, subscriptionsL, searchL]) loader.active = false;
    }
    function started(r, then) {
        if ((Y.profile || {}).id !== (r.profile || {}).id) {
            const finals = [];
            for (let i = 0; i < stack.depth; i++) {
                const page = stack.get(i, StackView.DontLoad);
                const report = page instanceof PlayerPage ? page.takeFinalReport() : null;
                if (report) finals.push(report);
            }
            backend.finishViewerHistory(r.settings.viewer_epoch, JSON.stringify(finals));
            clearViewerQueue();
        }
        Y.settings = r.settings;
        Y.profile = r.profile || null;
        viewerReady = true;
        resetFeeds();
        settingsL.active = false;
        home.copy = r.homeCopy || null;
        picking = false;
        stack.clear(StackView.Immediate);
        homeLater = !!then && /^(video|cast):/.test(then);
        choose("home");
        focusPage();
        if (then) openTarget(then);
        updateState();
    }
    property bool homeLater: false
    property string afterPick: ""              // what Who's watching opens once a profile is picked
    function showProfiles(focusId) {
        if (stack.currentItem && stack.currentItem.closeMoment) stack.currentItem.closeMoment();
        control.resetQueueSession();
        pickerDepth = stack.depth;
        picking = true;
        profilesPage.load(focusId || (Y.profile ? Y.profile.id : ""));
        profilesPage.forceActiveFocus();
        updateState();
    }

    // ------------------------------------------------------------------ pages
    // Home is made at the start; the other pages the first time they're shown (Loaders: the app's
    // QML took ~770 ms to load on the box, every page made up front)
    function pg(l) { if (!l.active) l.active = true; return l.item; }
    function page(key) {
        if (key === "home") return home;
        if (key === "search") return pg(searchL);
        if (tabs[key]) return pg(tabL);
        if (key === "settings") return pg(settingsL);
        if (key === "subscriptions" && Y.signedIn) return pg(subscriptionsL);
        if (key === "library" && Y.signedIn) return pg(libraryL);
        return message;
    }
    function entry(key) { return (guide.entries || []).find(e => e.key === key) || {key: key, label: key, browse: ""}; }
    function choose(key) {
        if (key === "shorts") {                // the first one waits beside the guide, as in YouTube's TV app; OK or Right plays it
            if (stack.depth) return;
            shortsBehind = true;
            Y.open({type: "shorts", id: "-"});
            stack.currentItem.fromGuide = true;
            return;
        }
        leaveShorts();
        section = key;
        const e = entry(key);
        if (key === "home") { if (!home.loaded && !homeLater) home.load(); }
        else if (key === "search") { const sp = pg(searchL); sp.begin(sp.query); }
        else if (tabs[key]) { const t = pg(tabL); t.key = key; t.browseId = e.browse; t.label = e.label; t.loaded = false; t.load(); }
        else if (key === "subscriptions" && Y.signedIn) { const sb = pg(subscriptionsL); if (!sb.loaded) sb.load(); }
        else if (key === "library" && Y.signedIn) { const lb = pg(libraryL); if (!lb.loaded) lb.load(); }
        else if (key === "settings") pg(settingsL).load();
        else {
            message.key = key;
            message.facts = [];
            message.action = "";
            message.tiles = key === "library" && !Y.signedIn ? win.guestTiles : [];
            if (key === "subscriptions" || key === "library") {
                message.title = e.label;
                message.body = key === "library" ? "Sign in to see your history, Watch later, playlists and the videos you've liked." : "Sign in to see the latest from the channels you subscribe to.";
                message.action = "Sign in";
            }
        }
        updateState();
    }
    function focusPage() {
        if (picking) profilesPage.forceActiveFocus();
        else if (stack.depth) stack.currentItem.forceActiveFocus();
        else if (section === "search") pg(searchL).forceActiveFocus();
        else page(section).forceActiveFocus();
    }
    function push(c, props) {
        stack.push(c, props, win.shot ? StackView.Immediate : StackView.Transition);
        if (shortsBehind && c !== shortsC) shortsBehind = false;     // (a link or a phone opened something over it)
        if (!shortsBehind) stack.currentItem.forceActiveFocus();
        updateState();
    }
    function enterShort() {                    // from the guide to the Short beside it, which plays
        shortsBehind = false;
        stack.currentItem.forceActiveFocus();
        updateState();
    }
    function leaveShorts() {                   // the guide moved on from Shorts: none is beside it any more
        if (!shortsBehind) return;
        shortsBehind = false;
        if (Y.playbackOwner) Y.playbackOwner.releasePlayback();
        stack.clear(StackView.Immediate);
    }
    onPickingChanged: if (picking) leaveShorts()
    function endPlaylist() { Y.playlist = null; }
    function pop() {
        if (!shortsBehind && stack.depth === 1 && stack.currentItem instanceof ShortsPage && stack.currentItem.fromGuide) {
            shortsBehind = true;               // back on the guide, on Shorts, which waits beside it
            guide.forceActiveFocus();
            guide.cur = Math.max(0, guide.list.findIndex(e => e.key === "shorts"));
            updateState();
            return;
        }
        if (win.playing) endPlaylist();
        if (win.playing && Y.playbackOwner === stack.currentItem) Y.playbackOwner.releasePlayback();
        if (stack.depth > 1) stack.pop(win.shot ? StackView.Immediate : StackView.Transition);
        else stack.clear(StackView.Immediate);            // pop() never takes the last page off
        if (!stack.depth && homeLater) { homeLater = false; if (section === "home" && !home.loaded) home.load(); }
        if (!stack.depth) shortsBehind = false;
        focusPage();
        updateState();
    }
    function play(id, at, seed, castOwned) {
        // Reuse a player opened since the nearest Search page. A player below Search
        // belongs to its invoking channel and stays there for the return trip.
        let player = -1;
        for (let i = stack.depth - 1; i >= 0; i--) {
            const item = stack.get(i, StackView.DontLoad);
            if (item instanceof SearchPage) break;   // the channel and player before Search are its way back
            if (item.videoId !== undefined) { player = i; break; }
        }
        while (player >= 0 && stack.depth > player + 1) stack.pop(StackView.Immediate);
        if (win.playing) {
            if (stack.currentItem.start) {
                stack.currentItem.castOwned = !!castOwned;
                stack.currentItem.seed = seed || {};
                stack.currentItem.start(id, at || 0);
            } else {                                      // replace the Short without activating a page below it
                if (Y.playbackOwner === stack.currentItem) Y.playbackOwner.releasePlayback();
                stack.replace(playerC, {videoId: id, startAt: at || 0, seed: seed || {}, castOwned: !!castOwned}, StackView.Immediate);
            }
            focusPage();
            updateState();
            return;
        }
        push(playerC, {videoId: id, startAt: at || 0, seed: seed || {}, castOwned: !!castOwned, fromSearch: !!headerSearch});
    }
    function back() {
        if (selecting) return;
        if (picking) {
            if (pickedAtStart) Qt.quit();
            else {
                picking = false;
                if (stack.depth) focusPage();
                else guide.forceActiveFocus();
            }
            return;
        }
        if (headerSearch) {
            if (headerSearch.back()) return;
            const button = headerSearch.sourceButton;
            pop();
            if (button) button.forceActiveFocus();
            return;
        }
        if (stack.depth && !shortsBehind) { pop(); return; }
        if (guide.activeFocus) {
            // Back from the guide goes Home first (also when it's only been moved off Home)
            if (shortsBehind || section !== "home" || guide.keyAt(guide.cur) !== "home") { choose("home"); guide.sync(); return; }
            Qt.quit();
            return;
        }
        if (section === "search" && searchL.item && searchL.item.back()) return;
        if (section === "subscriptions" && subscriptionsL.item && subscriptionsL.item.back()) return;
        guide.forceActiveFocus();             // on the page's own entry (Search's too)
    }
    // a setting that changes what the pages hold (Hide Shorts, DeArrow): they load again next time
    property var lastSettings: ({})
    Connections {
        target: Y
        function onSettingsChanged() {
            const a = win.lastSettings, b = Y.settings;
            if (a.viewer_epoch === b.viewer_epoch && a.feed_epoch !== b.feed_epoch)
                win.resetFeeds();
            win.lastSettings = b;
        }
    }
    Connections {
        target: Y
        function onQueueAutoChanged() { control.resetQueueSession(); }
        function onPlayQueue() {
            const first = Y.queue[0];
            if (!first || win.picking || win.selecting) return;
            win.endPlaylist();
            Y.queue = Y.queue.slice(1);
            win.play(first.id, first.phoneStart || 0, first);
        }
        function onOpen(it) {
            if (!it || !it.id) return;
            if (it.type === "short" || it.type === "shorts") {
                if (Y.playbackOwner) Y.playbackOwner.suspendPlayback();
                win.push(shortsC, {startId: it.type === "short" ? it.id : ""});
            } else if (it.type === "video" || it.type === "live") win.play(it.id, it.start || 0, it);
            else if (it.type === "channel" || it.type === "game") win.push(channelC, {channelId: it.id});
            else if (it.type === "playlist") win.push(channelC, {channelId: "VL" + it.id});
            else if (it.type === "browse") win.push(channelC, {channelId: it.id});
            else if (it.type === "search") Y.search(it.id);
        }
        function onToast(t) { toast.show(t); }
        function onToGuide() {
            if (win.headerSearch && !win.picking) {
                const q = win.headerSearch.query;
                stack.clear(StackView.Immediate);
                pg(searchL).query = q;
                win.choose("search");
            }
            if (stack.depth || win.picking) return;
            const sb = subscriptionsL.item;
            if (sb && win.page(win.section) === sb && sb.feedFocused) sb.toChannels();
            else guide.forceActiveFocus();
        }
        function onWhoIsWatching() {
            // from a video YouTube wouldn't play to a guest: once an account is picked, that video
            win.afterPick = win.playing && stack.currentItem.signInOffer ? "video:" + stack.currentItem.videoId : "";
            win.pickedAtStart = false; win.showProfiles();
        }
        function onSignIn() { win.push(signInC, {}); }
        function onOpenList(title, id) { win.push(listC, {title: title, browseId: id}); }
        function onCardMenu(it, back) { cardMenu.open(it, back); }
        // (closed with Back: only what's asked for after that opens it again, not an answer that was on its way)
        function onOffline(asked) { if (asked > network.closedAt) network.show(win.activeFocusItem); }
        function onSearch(q) {
            if (win.headerSearch) {
                if (q) win.headerSearch.search(q);
                else win.headerSearch.begin(win.headerSearch.query);
                return;
            }
            win.choose("search");
            if (q) pg(searchL).search(q);
            pg(searchL).forceActiveFocus();
        }
        function onSearchFromHeader(button) {
            if (Y.playbackOwner) Y.playbackOwner.suspendPlayback();
            win.push(searchC, {sourceButton: button});
        }
    }

    // --open / a second launch / the voice assistant / a link sent to the TV: video:ID[@SECONDS],
    // search:TEXT, channel:ID, browse:ID, playlist:ID, history, home (or a guide entry), and
    // typing:TEXT (Search's keys with that typed: screenshots)
    function openTarget(o) {
        if (!ready || selecting) { pendingOpen = o; return; }   // (still starting: once it's ready)
        if (cardMenu.movieStage) cardMenu.close();
        if (picking) {                             // Who's watching is up: as the last profile watching
            pickedAtStart = false;
            Y.call("profiles", {}, r => win.use((r.profiles || []).some(p => p.id === r.last) ? r.last : "", o), () => win.use("", o));
            return;
        }
        leaveShorts();
        const i = o.indexOf(":"), k = i < 0 ? o : o.slice(0, i), rest = i < 0 ? "" : o.slice(i + 1);
        if (k === "video" || k === "cast") {
            const m = rest.match(/^([\w-]{1,20})(?:@(\d+(?:\.\d+)?))?$/);
            if (m) {
                endPlaylist();
                play(m[1], m[2] ? parseFloat(m[2]) : 0, {}, k === "cast");
            }
        } else if (k === "search") { stack.clear(StackView.Immediate); Y.search(rest); }
        else if (k === "typing") { stack.clear(StackView.Immediate); choose("search"); pg(searchL).begin(rest); pg(searchL).forceActiveFocus(); }
        else if (k === "channel" || k === "browse") { stack.clear(StackView.Immediate); push(channelC, {channelId: rest}); }
        else if (k === "playlist") { stack.clear(StackView.Immediate); push(channelC, {channelId: rest.indexOf("VL") === 0 ? rest : "VL" + rest}); }
        else if (k === "history") {
            stack.clear(StackView.Immediate); choose("library");
            if (Y.signedIn) push(listC, {title: "History", browseId: "FEhistory"});
        }
        else if (k === "home" || tabs[k] || k === "settings" || k === "subscriptions" || k === "library") {
            stack.clear(StackView.Immediate); choose(k); focusPage();
            if (k === "subscriptions" && Y.signedIn) pg(subscriptionsL).refresh();
        }
        else if (k === "profiles") { pickedAtStart = false; showProfiles(); }
        else if (k === "as") win.use(rest === "guest" ? "" : rest, "home");   // watch as a profile (the box check)
        else if (k === "shorts") { stack.clear(StackView.Immediate); push(shortsC, {startId: rest}); }
        else if (k === "signin") push(signInC, {});
    }
    // online again (or Refresh on the panel): what failed for want of a connection, asked for again.
    // The page in front now (Home over its copy from last time: YouTube's new one), the others when
    // they're next shown; a video that couldn't start, started.
    function reconnected() {
        const cur = picking ? null : stack.depth ? stack.currentItem : page(section);
        for (const p of [home, tabL.item, subscriptionsL.item, libraryL.item, cur])
            if (p && p.problem) { p.problem = ""; p.loaded = false; }
        if (home.fromCopy) home.loaded = false;
        if (!cur) return;
        if (cur.videoId !== undefined) { if (cur.message && !cur.s && cur.start) cur.start(cur.videoId, cur.startAt); return; }
        if (cur.loaded === false && cur.load) cur.load();
    }
    function updateState() {
        const cur = stack.depth ? stack.currentItem : null;
        const st = {page: picking ? "profiles" : headerSearch ? "search" : cur ? (cur.videoId !== undefined ? "player" : cur.browseId !== undefined ? "list" : "channel") : section,
                    profile: Y.profile ? Y.profile.name : "guest"};
        if (cur && cur.label) st.showing = cur.label;
        if (cur && cur.channelId) st.id = cur.channelId;
        if (!picking && !cur) st.section = section;
        if (!picking && !cur && section === "search") st.query = searchL.item ? searchL.item.query : "";
        if (!picking && headerSearch) { st.section = "search"; st.query = headerSearch.query; }
        if (win.playing) {
            st.playing = cur.label; st.title = cur.label; st.paused = video.paused; st.position = Math.round(video.position);
            st.videoId = cur.videoId || ""; st.duration = Math.round(video.duration || 0);    // for couchbox-yt-cast
            st.live = !!cur.live;
        }
        control.setState(JSON.stringify(st));
    }
    Connections {
        target: backend
        function onEvent(name, js) {
            const d = JSON.parse(js || "{}");
            if (name === "signedIn") {
                toast.show((d.name || "The account") + " is signed in to YouTube.");
                if (win.picking) profilesPage.load(d.account + ":");
                else if (!Y.signedIn) win.use(d.account + ":", "");          // a guest: watch as the new account
            } else if (name === "signInExpired") {
                // nothing to say unless the sign-in page is up (it shows it)
            } else if (name === "signedOut") {
                if (Y.profile && Y.profile.account === d.account) {
                    win.viewerReady = false;
                    win.clearViewerQueue();
                    if (subscriptionsL.item) subscriptionsL.item.signedOut();
                }
                toast.show((d.name || "An account") + " was signed out of YouTube. Sign in again from Who's watching.");
            } else if (name === "catchUpChanged") {
                if (Y.profile && Y.profile.id === d.profile && subscriptionsL.item) subscriptionsL.item.act("read", {});
            } else if (name === "network") {
                Y.online = !!d.online;
                if (!d.online) network.show(win.activeFocusItem);
                else { network.close(); win.reconnected(); }
            }
        }
    }
    Connections {
        target: control
        function onCommand(js) {
            const c = JSON.parse(js);
            if (c.op === "open") { if (c.target) win.openTarget(c.target); win.raise(); win.requestActivate(); }
            else if (c.op === "media" && win.playing) {
                const a = c.action, n = Number(c.seconds || 10);
                if (win.shortsBehind) { if (a === "play" || a === "toggle") win.enterShort(); return; }
                const on = !!stack.currentItem.letGo && stack.currentItem.letGo();   // (the bar's marker was up: playing on again)
                if (a === "play") video.setPaused(false);
                else if (a === "pause") video.setPaused(true);
                else if (a === "toggle") { if (!on) video.togglePause(); }
                else if (a === "forward") video.seek(n);
                else if (a === "back") video.seek(-n);
                else if (a === "seek") video.seekTo(n);
                else if (a === "restart") video.seekTo(0);
                if (stack.currentItem.showControls) stack.currentItem.showControls();
            }
            win.updateState();
        }
    }

    // ------------------------------------------------------------------ layout
    FocusScope {
        id: ui
        anchors.fill: parent
        focus: true
        // Back acts once per press (a held key's repeats don't run through the pages)
        Keys.onEscapePressed: e => { if (!e.isAutoRepeat) win.back(); }
        Keys.onBackPressed: e => { if (!e.isAutoRepeat) win.back(); }

        // the video, under everything: shown while the player is the page on top
        MpvVideo {
            id: video
            // YouTube's frame rate matching (Settings → Video): films only by default
            readonly property string ratePolicy: Y.settings.match_rate || "off"
            onRatePolicyChanged: setRatePolicy(ratePolicy)
            Component.onCompleted: setRatePolicy(ratePolicy)
            readonly property rect place: Y.previewCard ? win.previewRect : Y.videoRect
            readonly property bool placed: place.width > 0                // Shorts, Home's preview
            // a panel beside the player: the video glides into its place left of it (scaled, not
            // resized: mpv keeps drawing the same picture, nothing reallocated on the way)
            property real side: Y.videoSide && !placed ? 1 : 0
            Behavior on side { NumberAnimation { duration: Y.tPanel; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
            transformOrigin: Item.TopLeft
            scale: 1 - side * (1 - Y.sideRect.width / win.width)
            x: placed ? place.x : side * Y.sideRect.x
            y: placed ? place.y : side * Y.sideRect.y
            width: warming ? 2 : placed ? place.width : parent.width
            height: warming ? 2 : placed ? place.height : parent.height
            visible: win.playing || warming || !!Y.previewCard
            // once Home shows, before any video: mpv's output made (a 2-pixel moment of black, muted)
            property bool warming: false
            Timer {
                running: Y.homeShown && !win.shot && !win.playing && !win.playerUnder() && !video.warmed
                interval: 1500
                onTriggered: { video.warmed = true; if (win.playing) return; video.warming = true; video.warmUp(); warmEnd.start(); }
            }
            property bool warmed: false
            Timer { id: warmEnd; interval: 2500; onTriggered: video.warming = false }
        }
        // The focused card can be preloaded while Play queue starts a different
        // video. Keep that frame behind the player's cover even as the page fades in.
        Rectangle {
            anchors.fill: parent
            color: Y.bg
            visible: stack.currentItem instanceof PlayerPage && !stack.currentItem.pictured
        }

        Item {
            id: pages
            width: parent.width
            height: parent.height
            visible: !stack.depth
            // the open guide pushes the page to the right, as YouTube's does
            x: guide.open ? Y.guideOpen - Y.left : 0
            Behavior on x { NumberAnimation { duration: Y.tMenu; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
            NumberAnimation { id: sectionFade; target: pages; property: "opacity"; from: 0.72; to: 1; duration: Y.tPage; easing.type: Easing.OutCubic }
            Connections { target: win; function onSectionChanged() { if (!win.shot && pages.visible) sectionFade.restart(); } }
            BrowsePage { id: home; objectName: "home"; anchors.fill: parent; key: "home"; browseId: "FEtopics"; visible: win.section === "home" }
            Loader { id: tabL; anchors.fill: parent; active: false; visible: !!win.tabs[win.section]
                     sourceComponent: BrowsePage { objectName: "tab"; key: "music" } }
            Loader { id: searchL; anchors.fill: parent; active: false; visible: win.section === "search"
                     sourceComponent: SearchPage {} }
            MessagePage { id: message; objectName: "message"; anchors.fill: parent; visible: !Y.signedIn && (win.section === "subscriptions" || win.section === "library") }
            Loader { id: subscriptionsL; anchors.fill: parent; active: false; visible: win.section === "subscriptions" && Y.signedIn
                     sourceComponent: SubscriptionsPage { objectName: "subscriptions"
                         foreground: subscriptionsL.visible && !win.picking && !stack.depth && !guide.activeFocus && (win.active || win.shot)
                     } }
            Loader { id: settingsL; anchors.fill: parent; active: false; visible: win.section === "settings"
                     sourceComponent: SettingsPage {} }
            Loader { id: libraryL; anchors.fill: parent; active: false; visible: win.section === "library" && Y.signedIn
                     sourceComponent: LibraryPage { objectName: "library" } }
        }
        Guide {
            id: guide
            newSubscriptions: !!(Y.signedIn && !win.picking && subscriptionsL.item && subscriptionsL.item.newInGuide)
            height: parent.height
            section: win.headerSearch ? "search" : win.section
            visible: !win.picking && (!stack.depth || !!win.headerSearch || win.shortsBehind)
            z: win.headerSearch || win.shortsBehind ? 1 : 0
            onCurChanged: if (win.shortsBehind && cur < 0) win.leaveShorts()   // (onto who's watching; another entry comes with its page)
            onChosen: key => win.choose(key)
            onEnter: {
                if (win.shortsBehind) win.enterShort();
                else {
                    win.focusPage();
                    if (win.section === "subscriptions" && Y.signedIn) pg(subscriptionsL).refresh();
                }
            }
            onOpenChanged: Y.pushed = open
            onActiveFocusChanged: Y.dimmed = activeFocus
        }

        StackView {
            id: stack
            anchors.fill: parent
            visible: depth > 0
            onDepthChanged: if (!depth) win.endPlaylist()
            pushEnter: Transition { PropertyAnimation { property: "opacity"; from: 0; to: 1; duration: Y.tPage; easing.type: Easing.OutCubic } }
            pushExit: Transition { PropertyAnimation { property: "opacity"; from: 1; to: 0; duration: Y.tOut; easing.type: Easing.OutCubic } }
            popEnter: Transition { PropertyAnimation { property: "opacity"; from: 0; to: 1; duration: Y.tPage; easing.type: Easing.OutCubic } }
            popExit: Transition { PropertyAnimation { property: "opacity"; from: 1; to: 0; duration: Y.tOut; easing.type: Easing.OutCubic } }
        }
        ProfilesPage {
            id: profilesPage
            anchors.fill: parent
            visible: win.picking && stack.depth === win.pickerDepth
            busy: win.selecting
            onChosen: p => { const then = p ? win.afterPick : ""; win.afterPick = ""; win.use(p ? p.id : "", then); }
            onAddAccount: win.push(signInC, {})
            onSignOut: p => {
                if (selecting) return;
                selecting = true;
                Y.call("signOut", {account: p.account}, r => {
                    selecting = false;
                    if (r.settings) {
                        started(r, "");
                        showProfiles();
                    } else profilesPage.load("");
                    toast.show(p.name + " is signed out on this TV.");
                }, e => { selecting = false; Y.toast(e); });
            }
            onClosed: win.back()
        }
    }
    Component { id: channelC; ChannelPage { onClosed: win.pop() } }
    Component { id: searchC; SearchPage {} }
    Component { id: listC; ListPage { onClosed: win.pop() } }
    Component { id: shortsC; ShortsPage { behind: win.shortsBehind; onClosed: win.pop() } }
    CardMenu {
        id: cardMenu
        anchors.fill: parent
        onPicked: (k, it) => {
            if (k === "catchUpHide" && subscriptionsL.item) subscriptionsL.item.hide(it);
            else if (k === "next") { Y.queue = [win.makeQueueItem(it)].concat(Y.queue); toast.show("Plays next: " + it.title); }
            else if (k === "queue") { Y.queue = Y.queue.concat([win.makeQueueItem(it)]); toast.show("Added to the queue (" + Y.queue.length + ")"); }
            else if (k === "channel") win.push(channelC, {channelId: it.channelId});   // (the rest: the menu itself)
        }
    }
    Component {
        id: signInC
        SignInPage {
            onClosed: {
                win.pop();
                if (win.picking) { profilesPage.load(""); profilesPage.forceActiveFocus(); }
            }
        }
    }
    Component {
        id: playerC
        PlayerPage {
            onFinished: win.pop()
            onOpenChannel: id => win.push(channelC, {channelId: id})
        }
    }

    NetworkPanel {
        id: network
        anchors.fill: parent
        onRefresh: { network.close(); win.reconnected(); }
    }

    Text {
        id: problem
        anchors.centerIn: parent
        color: Y.dim
        font.family: Y.font; font.pixelSize: 32 * Y.u
    }

    Rectangle {                                  // notices
        id: toast
        function show(t) { toastText.text = t; opacity = 1; toastTimer.restart(); }
        // Keep notices above the controls in the player, Settings and the viewer picker.
        readonly property bool topRight: win.playing || (!stack.depth && (win.picking || win.section === "settings"))
        x: topRight ? parent.width - width - (win.playing ? 96 : 48) * win.u : (parent.width - width) / 2
        y: win.playing ? 18 * win.u : topRight ? 52 * win.u : parent.height - height - 56 * win.u
        width: Math.min(toastText.implicitWidth + 64 * win.u, parent.width * (win.playing ? 0.5 : 0.8))
        height: 76 * win.u
        radius: height / 2
        color: "#f2212121"
        opacity: 0
        z: 200
        Behavior on opacity { NumberAnimation { duration: Y.tMenu; easing.type: Easing.OutCubic } }
        Text {
            id: toastText
            anchors.centerIn: parent
            width: parent.width - 48 * win.u
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            textFormat: Text.PlainText
            color: Y.text
            font.family: Y.font; font.pixelSize: 26 * win.u
        }
        Timer { id: toastTimer; interval: 3500; onTriggered: toast.opacity = 0 }
    }

    // ------------------------------------------------------------------ idle, off-screen tests
    // Quit after half an hour without use, unless a video is playing.
    onActiveFocusItemChanged: { idle.restart(); updateState(); }
    // VacuumTube's "Pause on blur": another window in front pauses the video
    onActiveChanged: if (!active) {
        control.resetQueueSession();
        if (Y.settings.pause_on_blur && win.playing) video.setPaused(true);
    }

    // what has the focus, for the control socket's "focus" op (ci/yt-box-check.sh): the named
    // items from the page down to the focused one, whether it's on screen, and the page's details
    // the card (or Library tile) the focus is on: what it is, not what it's called
    function cardAt(it) {
        for (let p = it; p; p = p.parent) { const c = p.currentItem; if (c && c.item !== undefined && c.kind !== undefined) return c; }
        return null;
    }
    function focusedCard(it) {
        for (let p = it; p; p = p.parent) {
            const c = p.currentItem;
            if (c && c.item !== undefined && c.kind !== undefined) {
                const x = c.item || {};
                const len = String(x.duration || "").split(":").reduce((n, p) => n * 60 + (parseInt(p) || 0), 0);
                return {type: x.type || "video", id: x.id || "", progress: x.progress || 0, live: !!x.live, duration: len};
            }
            if (c && c.modelData && c.modelData.colors) return {type: "tile", id: c.modelData.id || "", title: c.modelData.title || ""};
        }
        return null;
    }
    function focusState() {
        const names = [];
        let it = win.activeFocusItem, shown = !!it;
        for (let p = it; p; p = p.parent) {
            if (p.objectName) names.unshift(p.objectName);
            if (!p.visible || p.opacity === 0) shown = false;
        }
        const cur = stack.depth ? stack.currentItem : null;
        const st = {focus: names.join("/"), item: String(it).split("(")[0], shown: shown, section: headerSearch ? "search" : section, guideOpen: guide.open,
                    toast: toast.opacity > 0 ? toastText.text : "", queue: Y.queue.length + (Y.playlist ? Y.playlist.length : 0),
                    signedIn: Y.signedIn, profile: Y.profile ? Y.profile.id : "", card: focusedCard(it),
                    guideAt: guide.activeFocus ? (guide.cur < 0 ? "who" : guide.keyAt(guide.cur)) : ""};
        if (cur && cur.channelId) st.channelId = cur.channelId;
        if (cardMenu.shown) st.detail = cardMenu.focusDetail();
        else if (picking) st.detail = profilesPage.focusDetail();
        else if (cur && cur.focusDetail) st.detail = cur.focusDetail();
        else if (!cur && page(section).focusDetail) st.detail = page(section).focusDetail();
        return st;
    }
    Timer {
        interval: 300; repeat: true; running: !win.shot
        onTriggered: { const st = win.focusState(); control.setFocus(JSON.stringify(st)); win.cardFocused(st.card); }
    }
    // a video card that keeps the focus: its stream now, for OK (looked at again right after a key)
    function cardFocused(c) {
        const id = c && (c.type === "video" || c.type === "short") && !c.live ? c.id : "";
        const item = id ? cardAt(win.activeFocusItem) : null;
        if (item !== win.restingCard) { win.restingCard = item; win.rested = false; Y.previewCard = null; if (item) rest.restart(); else rest.stop(); }
        if (id !== win.focusedVideo) { win.focusedVideo = id; win.focusedCardInfo = c || null; win.readyUrl = ""; if (id) prefetch.restart(); }
        if (Y.previewCard) placePreview();     // (rows above it came or went)
    }
    // Home's previews (Settings → Player), as YouTube's TV app has them: a card that keeps the focus for
    // 3 s plays its video in its own picture, here without sound, until the focus leaves it (or a minute
    // and a half: nobody's choosing any more). It's the file preloadFocused() has ready: nothing is
    // fetched twice, nothing goes into History, and OK plays it from its start.
    property Item restingCard: null
    property bool rested: false
    property string readyUrl: ""
    property rect previewRect: Qt.rect(0, 0, 0, 0)
    readonly property bool mayPreview: Y.settings.previews !== false && win.section === "home" && !stack.depth && !win.picking && !guide.activeFocus
                                       && !cardMenu.shown && !video.warming && (win.active || win.shot)
    onMayPreviewChanged: if (!mayPreview) Y.previewCard = null; else startPreview()
    Timer { id: rest; interval: 3000; onTriggered: { win.rested = true; win.startPreview(); } }
    Timer { interval: 90000; running: !!Y.previewCard; onTriggered: Y.previewCard = null }
    Connections { target: Y; function onPreviewCardChanged() { if (!Y.previewCard) video.endPreview(); } }
    function placePreview() {
        const a = Y.previewCard.picture, p = a.mapToItem(ui, 0, 0);
        win.previewRect = Qt.rect(p.x, p.y, a.width, a.height);
    }
    function startPreview() {
        const c = win.restingCard;
        if (!mayPreview || !win.rested || !win.readyUrl || !c || Y.previewCard || c.kind !== "video" || c.overVideo || c.item.id !== win.focusedVideo) return;
        if (!video.preview(win.readyUrl)) return;
        Y.previewCard = c;
        placePreview();
    }
    property var focusedCardInfo: null
    // ... and the video itself opened in mpv (paused, muted, reading little ahead): OK then only plays it
    function preloadFocused() {
        const id = win.focusedVideo, c = win.focusedCardInfo;
        if (!id || win.playing || playerUnder() || !c || c.type !== "video") return;   // (a preload would replace its video)
        Y.call("stream", {id: id, quiet: true}, r => {   // (quiet: failing offline, it doesn't open the panel)
            if (win.focusedVideo !== id || win.playing || win.playerUnder() || !r.url || r.live || r.wait > 0) return;
            if (r.url.indexOf("demo://") === 0 && video.ready === undefined) return;   // (only the stand-in player opens the demo's)
            video.preload(r.url, Y.resumeAt(Y.progressOf(c), r.duration || c.duration), r.opts || "");
            win.readyUrl = r.url;
            win.startPreview();
        }, () => {});
    }
    Connections { target: keyfilter; function onPressed() { Qt.callLater(() => win.cardFocused(win.focusedCard(win.activeFocusItem))); } }
    property string focusedVideo: ""
    Timer { id: prefetch; interval: 600; onTriggered: if (win.focusedVideo && !win.playing) { Y.call("prefetch", {id: win.focusedVideo}, () => {}, () => {}); preload.restart(); } }
    Timer { id: preload; interval: 400; onTriggered: win.preloadFocused() }
    Timer { interval: 1000; repeat: true; running: win.playing && !win.shot; onTriggered: win.updateState() }   // the position, for casting
    Timer {
        id: idle
        interval: 30 * 60 * 1000
        running: !win.shot
        onTriggered: if (win.playing && stack.currentItem.watching) restart(); else Qt.quit()
    }

    // --shot FILE [--open ...] [--keys k1,k2,...]
    Timer {
        running: !!win.shot
        interval: 2000
        onTriggered: {
            const keys = win.arg("--keys");
            // the presses as the box delivers them (press, release, gaps, repeats): Shooter.run
            shotTimer.interval = (keys ? shooter.run(keys) : 0) + 1500;
            shotTimer.start();
        }
    }
    Timer { id: shotTimer; interval: 1500; onTriggered: { shooter.note(win.shot + ".focus.json", JSON.stringify(win.focusState())); shooter.save(win.shot); Qt.quit(); } }
}
