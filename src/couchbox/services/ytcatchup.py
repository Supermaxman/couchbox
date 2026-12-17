"""The signed-in viewer's local Catch up list. Network reads are staged until the foreground visit accepts them."""

import copy
import os
import threading
import time

from couchbox.services import youtube as yt
from couchbox.services import ytauth

LIVE_SECONDS = 300
MAX_PAGES = 3


class Incomplete(ValueError):
    """The response cannot establish which uploads belong before the previous head."""


def _tab_channel(tab):
    return yt.subscription_owner(yt.dig(tab, "endpoint", "browseEndpoint") or {})


def _shelf_rows(section_list):
    """YouTube's own one-channel Subscriptions view: untitled rows of three, newest first, and a Shorts row."""
    if not isinstance(section_list, dict) or not isinstance(section_list.get("contents"), list):
        raise Incomplete
    items = []
    for section in section_list["contents"]:
        content = yt.dig(section, "shelfRenderer", "content") or {}
        shelf = content.get("horizontalListRenderer") or content.get("gridRenderer")
        if not isinstance(shelf, dict) or not isinstance(shelf.get("items"), list):
            raise Incomplete
        items += shelf["items"]
    return {"items": items, "continuations": section_list.get("continuations") or []}


def _grid(response, tab, continuation=""):
    """Read only a chronological subscription feed. Never harvest unrelated cards from a channel Home.
    continuation: "" for the first page, else the first page's kind ("filtered" or "grid")."""
    cid = tab["channelId"]
    scoped = tab["id"] == "FEsubscriptions" and yt.subscription_owner({"browseId": tab["id"], "params": tab["params"]}) == cid
    filtered = continuation == "filtered"
    if filtered:
        grid = _shelf_rows((response.get("continuationContents") or {}).get("sectionListContinuation"))
    elif continuation:
        cc = response.get("continuationContents") or {}
        grid = cc.get("gridContinuation") or cc.get("horizontalListContinuation")
    else:
        content = yt.dig(response, "contents", "tvBrowseRenderer", "content", "tvSurfaceContentRenderer", "content") or {}
        nav = next(yt._find(response.get("contents", {}), "tvSecondaryNavRenderer"), {})
        if nav:
            tabs = [
                t.get("tabRenderer", {})
                for s in nav.get("sections", [])
                for t in s.get("tvSecondaryNavSectionRenderer", {}).get("tabs", [])
            ]
            selected = next((t for t in tabs if t.get("selected")), {})
            content = selected.get("content") or {}
            content = (content.get("tvSurfaceContentRenderer") or {}).get("content", content)
            # The TV answers a channel's own Subscriptions tab with an "All" tab that names no channel.
            # The request's params chose the channel; an answer that lists channels ignored them.
            filtered = scoped and bool(selected) and "sectionListRenderer" in content and not any(_tab_channel(t) for t in tabs)
            if not filtered and _tab_channel(selected) != cid:
                raise Incomplete
        grid = None if filtered else content.get("gridRenderer")
        title = yt.text(yt.dig(grid, "header", "gridHeaderRenderer", "title")).casefold()
        ordered = ("latest uploads", "recently uploaded", "latest")
        if filtered:
            # A channel that has never uploaded answers with an empty list: nothing yet, not a gap.
            grid = _shelf_rows(content["sectionListRenderer"] or {"contents": []})
        elif grid is None:
            # Only a specifically identified upload grid is safe on a general UC channel page.
            grids = []
            for section in yt.dig(content, "sectionListRenderer", "contents") or []:
                shelf = section.get("shelfRenderer") or {}
                if yt.shelf_title(shelf)[0].casefold() in ordered:
                    grids.append(yt.dig(shelf, "content", "gridRenderer") or yt.dig(shelf, "content", "horizontalListRenderer"))
            if len(grids) == 1:
                grid = grids[0]
        elif title not in ordered:
            raise Incomplete
    if not isinstance(grid, dict) or not isinstance(grid.get("items", grid.get("contents")), list):
        raise Incomplete
    cards = []
    token = yt._continuation(grid)
    for row in grid.get("items", grid.get("contents")):
        if "continuationItemRenderer" in row:
            token = yt.dig(row, "continuationItemRenderer", "continuationEndpoint", "continuationCommand", "token") or token
            continue
        card = yt.parse_any(row)
        if not card:
            if not any(k in yt.AD_RENDERERS for k in row):
                raise Incomplete
            continue
        if card["type"] not in ("video", "live", "short"):
            raise Incomplete
        owner = card.get("channelId")
        # YouTube's own channel view includes collaborations credited to a partner channel first.
        for browse in () if filtered else yt._find(row, "browseEndpoint"):
            # Some renderers project the linked byline to plain text. Do not trust a filtered
            # endpoint when the raw card itself points at a different channel.
            linked = yt.subscription_owner(browse) if isinstance(browse, dict) else ""
            if linked and linked != cid:
                raise Incomplete
        if not filtered and ((owner and owner != cid) or (not owner and not scoped)):
            raise Incomplete
        # A scheduled premiere has an ID too. Only a live overlay or a playable duration is eligible.
        scheduled = any(True for _ in yt._find(row, "upcomingEventData")) or any(
            str(v).upper().endswith(("UPCOMING", "SCHEDULED")) for key in ("style", "badgeStyle") for v in yt._find(row, key)
        )
        if scheduled:
            card["type"] = "upcoming"
        elif card["type"] == "short" or (not card["live"] and not yt.seconds(card["duration"])):
            card["type"] = "skip"
        cards.append(card)
    return cards, token or "", "filtered" if filtered else "grid"


def read_feed(youtube, profile, tab, previous):
    """Stop on a proven overlap. A missing head beyond our read budget is a gap, not a new batch."""
    if isinstance(youtube, yt.Demo):
        n = next(i for i, ch in enumerate(yt.DEMO_CHANNELS) if ch[0] == tab["channelId"])
        base = youtube._video(n)
        later = [youtube._video(n + 12, "live"), youtube._video(n + 6)] if previous is not None else []
        return later + [base], True, time.time()
    body = {"browseId": tab["id"]}
    if tab.get("params"):
        body["params"] = tab["params"]
    # A pinned live stream can precede the new uploads on every page. Only an upload can stop that scan.
    boundary = {vid for vid, kind in (previous or {}).items() if kind == "video"}
    items, tokens, kind = {}, set(), ""
    for _ in range(MAX_PAGES):
        raw = youtube.call("browse", body, cache=False, profile=profile)
        received = time.time()
        page, more, kind = _grid(raw, tab, kind)
        for card in page:
            if card["live"]:
                card["confirmed"] = received
            items.setdefault(card["id"], card)
        seed_has_upload = previous is None and any(card["type"] == "video" for card in items.values())
        if seed_has_upload or not more or boundary.intersection(items):
            if boundary and not boundary.intersection(items):
                raise Incomplete
            common = [vid for vid, item in items.items() if (previous or {}).get(vid) == "video" and item["type"] == "video"]
            known = set(common)
            if common != [vid for vid in previous or {} if vid in known]:
                raise Incomplete
            return list(items.values()), not more, time.time()
        if more in tokens:
            break
        tokens.add(more)
        body = {"continuation": more}
    raise Incomplete


class CatchUp:
    def __init__(self, directory):
        self.path = os.path.join(directory, "catch-up.json")
        self.lock = threading.RLock()
        self.data = ytauth._read(self.path)
        self.rev = 0
        self.staged = None
        self.session = None

    def reset(self):
        with self.lock:
            self.rev += 1
            self.staged = self.session = None

    def remove_account(self, aid):
        with self.lock:
            self.reset()
            data = {p: st for p, st in self.data.items() if p.partition(":")[0] != aid}
            ytauth._write(self.path, data)
            self.data = data

    def _state(self, pid):
        return self.data.get(pid, {"channels": {}, "guide": False, "hidden": []})

    def _save(self, pid, state):
        data = {**self.data, pid: state}
        ytauth._write(self.path, data)
        self.data = data

    def scan(self, youtube, profile, seed="", *, expected_revision=None):
        pid = profile["id"]
        with self.lock:
            if expected_revision is not None and expected_revision != self.rev:
                return {}
            self.rev += 1
            revision = self.rev
            chosen = copy.deepcopy(self._state(pid)["channels"])
            if seed:
                if seed not in chosen or chosen[seed]["head"] is not None:
                    return {}
                chosen = {seed: chosen[seed]}
        if isinstance(youtube, yt.Demo):
            rail = youtube.subscriptions()["channels"]
        else:
            try:
                raw = youtube.call("browse", {"browseId": "FEsubscriptions"}, cache=False, profile=profile)
                rail = yt.parse_subscriptions(raw)["channels"]
                if not rail or not rail[0].get("all"):
                    raise yt.YouTubeError("Couldn’t read your subscriptions.")
            except (yt.YouTubeError, OSError, ValueError):
                with self.lock:
                    if revision == self.rev:
                        self.session = self.staged = None
                raise
        tabs = {t["channelId"]: t for t in rail if t.get("channelId") and not t.get("all")}
        feeds = {}
        for cid, ch in chosen.items():
            with self.lock:
                if revision != self.rev:
                    return {}
            try:
                feeds[cid] = read_feed(youtube, profile, tabs[cid], ch["head"])
            except (KeyError, Incomplete, yt.YouTubeError, OSError):
                feeds[cid] = None
        with self.lock:
            if revision != self.rev:
                return {}
            self.staged = (pid, revision, feeds, tabs, seed)
            return {"revision": revision}

    def _merge(self, st, feeds):
        for cid, response in feeds.items():
            ch = st["channels"][cid]
            previous = ch["head"]
            for card in ch["items"].values():
                if card.get("live"):
                    card["until"] = 0
            if response is None:
                continue
            cards, complete, at = response
            head = {c["id"]: c["type"] for c in cards}
            known = set(ch.get("seen", []))
            before = previous is not None
            for index, raw in enumerate(cards):
                vid, kind = raw["id"], raw["type"]
                seen = previous is not None and vid in previous
                added = before and vid not in known
                if seen and previous[vid] == "video":
                    before = False
                live_start = seen and previous[vid] != "live" and kind == "live"
                later_upload = seen and previous[vid] == "upcoming" and kind == "video"
                initial_live = previous is None and kind == "live"
                old = ch["items"].get(vid)
                if kind in ("upcoming", "skip") or (old and old["live"] and kind != "live"):
                    ch["items"].pop(vid, None)
                    continue
                if vid in st["hidden"] or not (old or added or live_start or later_upload or initial_live):
                    continue
                entry = {k: raw[k] for k in ("id", "title", "thumb", "type", "duration", "live")}
                entry.update(
                    channelId=cid,
                    lines=[ch["title"]],
                    until=raw.get("confirmed", at) + LIVE_SECONDS if kind == "live" else 0,
                    new=old["new"] if old and not live_start else not initial_live,
                    order=old["order"] if old else at - index / 1000,
                )
                ch["items"][vid] = entry
            if complete:
                ch["items"] = {v: c for v, c in ch["items"].items() if v in head}
            ch["head"] = head
            ch["seen"] = sorted(known.union(head))

    def act(self, profile, args):
        pid = profile["id"]
        with self.lock:
            st = copy.deepcopy(self._state(pid))
            action = args.get("action", "read")
            cid = args.get("channel", "")
            if action == "apply":
                if not self.staged or self.staged[:2] != (pid, args.get("revision")):
                    return dict(self.view(pid), superseded=True)
                _, _, feeds, tabs, seed = self.staged
                self._merge(st, feeds)
                missing = set(self.session[2]) - {seed} if seed and self.session and self.session[0] == pid else set()
                missing.update(cid for cid, result in feeds.items() if result is None)
                self.session = (pid, tabs, sorted(missing))
                self.staged = None
            elif action == "choose":
                if args["on"]:
                    tabs = self.session[1] if self.session and self.session[0] == pid else {}
                    if cid not in tabs:
                        raise ValueError("Refresh Subscriptions to choose this channel.")
                    st["channels"].setdefault(cid, {"title": tabs[cid]["title"], "head": None, "items": {}})
                else:
                    st["channels"].pop(cid, None)
                self.rev += 1
                self.staged = None
            elif action == "guide":
                st["guide"] = bool(args["on"])
                if not st["guide"]:
                    for ch in st["channels"].values():
                        for card in ch["items"].values():
                            card["new"] = False
            elif action in ("ack", "hide"):
                ids = set(args["ids"])
                for ch in st["channels"].values():
                    for vid in ch["items"].keys() & ids:
                        if action == "ack":
                            ch["items"][vid]["new"] = False
                        else:
                            ch["items"].pop(vid)
                            if vid not in st["hidden"]:
                                st["hidden"].append(vid)
            elif action == "read":
                return self.view(pid)
            else:
                raise ValueError("Unknown Catch up action.")
            self._save(pid, st)
            return self.view(pid)

    def view(self, pid):
        st = self._state(pid)
        session = self.session if self.session and self.session[0] == pid else None
        missing = [cid for cid in session[2] if cid in st["channels"]] if session else []
        rows = {}
        for cid, ch in st["channels"].items():
            for vid, c in ch["items"].items():
                if not c["live"] or (session and cid not in missing and c["until"] > time.time()):
                    rows[vid] = c
        return {
            "profile": pid,
            "items": sorted(rows.values(), key=lambda c: (-c["order"], c["id"])),
            "guide": st["guide"],
            "chosen": {cid: ch["title"] for cid, ch in st["channels"].items()},
            "ready": bool(session) and not missing and all(ch["head"] is not None for ch in st["channels"].values()),
            "unavailable": [st["channels"][cid]["title"] for cid in missing],
            "available": [{"id": cid, "title": tab["title"]} for cid, tab in session[1].items()] if session else [],
        }
