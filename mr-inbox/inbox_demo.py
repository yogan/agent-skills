"""An invented project for `mr_inbox.py --demo`: every kind of row, and updates that move by
themselves, so the window can be tried and shown without GitLab, tmux or a repository.

The dependency updates go round for ever: their pipeline runs, they can be approved, they ride
the merge train, they are merged, and a while later the next one is there.
"""
import datetime
import os
import random
import re
import threading
import time

import inbox_activity
import inbox_local
import inbox_news
import inbox_rows
from inbox_fixture import ME, event, mr, note, review, session, thread
from lib import tab

ASK_S, APPROVE_S = 0.5, 0.8                 # how long "GitLab" takes
RUN_S, JOIN_S, TRAIN_S, REST_S = 24, 3, 18, 12     # an update's pipeline, the wait for the train, the train, the gap
JOBS = 12
CLOSED_S = 40                               # when the colleague's experiment is closed
QUIET_S = 8                                 # when a reviewer's comments count as all of them
APPROVED_S, COMMENTS_S, AGAIN_S = 12, (30, 34, 38), 100     # the review of the user's own MR, and when all this starts over
CHANGES_S, MORE_S = 50, (54, 56)            # the reviews of two others of the user's: more news than fits in one line
REPLY_S, ASKED_S = 22, 60                   # a colleague answers the user, another asks for a review
STEP_S = 15                                 # one session works, is done, works, asks, and so on


def following(package):
    """The update after `package` ("rope to v3.0.1"): its version's last number, one up."""
    start, last = re.fullmatch(r"(.*?)(\d+)", package).groups()
    return f"{start}{int(last) + 1}"


class Update:
    """One bot's MR; `born` and `approved` are the clock's."""
    def __init__(self, iid, package, size, born, approved=None):
        self.iid, self.package, self.size, self.born, self.approved = iid, package, size, born, approved

    def merged(self):
        return self.approved + JOIN_S + TRAIN_S if self.approved is not None else None

    def mr(self, now, when):
        def pipeline(started, takes, kind):
            done = min(JOBS, max(0, int(JOBS * (now - started) / takes)))
            return {"status": "RUNNING" if done < JOBS else "SUCCESS", "finishedAt": when(0),
                    "mergeRequestEventType": kind, "done": {"count": done}, "all": {"count": JOBS}}
        over = {"headPipeline": pipeline(self.born, RUN_S, "DETACHED")}
        if self.approved is not None:
            over["autoMergeStrategy"] = "merge_train"
            if now >= self.approved + JOIN_S:
                over["headPipeline"] = pipeline(self.approved + JOIN_S, TRAIN_S, "MERGE_TRAIN")
        return mr(self.iid, "renobot", title=f"chore(deps): update dependency {self.package}",
                  labels={"nodes": [{"title": self.size}]}, approved=[ME] if self.approved is not None else [],
                  sourceBranch=f"renovate/{self.package.split()[0]}", diffHeadSha=f"head-{self.iid}",
                  createdAt=when((now - self.born) / 3600), updatedAt=when(0), **over)


def change(iid, kind, title, at, *tickets, scope=None, version=None):
    """A merged MR that some target does not have yet."""
    return {"sha": f"c{iid}", "iid": iid, "url": f"https://gitlab.example/shop/-/merge_requests/{iid}", "kind": kind, "scope": scope, "title": title,
            "tickets": [{"id": x, "url": f"https://tickets.example/browse/{x}"} for x in tickets], "at": at, "version": version}


class DemoSource:
    """Stands in for `mr_inbox.Source`."""
    name, trees = "Demo", [{"path": "/src/shop", "branch": "main"}]

    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep, self.start = clock, sleep, clock()
        self.mrs, self.ended, self.lock = None, {}, threading.Lock()
        self.wall, self.rounds = time.time() - self.start, inbox_news.Rounds(QUIET_S)
        t = self.start
        self.updates = [Update(41, "paddle to v4.2", "minor", t - 7200), Update(42, "lantern to v1.8.3", "patch", t - 3600),
                        Update(43, "compass to v9", "major", t - 90000), Update(44, "anchor to v2.1", "minor", t),
                        Update(45, "rope to v3.0.1", "patch", t - 5400, approved=t)]
        self.next = 46
        self.releases, self.riding = [], []      # `riding`: the updates merged since the demo began
        self.reviews = {31: review(), 32: review(), 33: review()}
        self.stale = [{"iid": 12, "path": "/src/shop.wt/review-12", "keep": "uncommitted changes"},
                      {"iid": 15, "path": "/src/shop.wt/review-15", "keep": ""},
                      {"iid": 17, "path": "/src/shop.wt/review-17", "keep": ""},
                      *({"iid": n, "branch": b, "url": f"https://gitlab.example/shop/-/merge_requests/{n}", "path": f"/src/shop.wt/{b[5:]}", "keep": keep} for n, b, keep in (
                          (11, "feat/gift-cards", ""), (10, "feat/wish-list", "uncommitted changes"))),
                      *({"iid": n, "branch": b, "url": f"https://gitlab.example/shop/-/merge_requests/{n}", "keep": keep} for n, b, keep in (
                          (18, "feat/size-guide", ""), (16, "fix/basket-total", ""), (13, "feat/store-finder", "unpushed commits")))]

    def ask(self):
        self.sleep(ASK_S)
        with self.lock:
            now, ended = self.clock(), {}
            for u in [u for u in self.updates if u.merged() is not None and now >= u.merged()]:
                ended[u.iid] = "merged"
                self.updates.remove(u)
                self.riding.insert(0, change(u.iid, "chore", f"update dependency {u.package}", self.when(0), scope="deps"))
                self.updates.append(Update(self.next, following(u.package), u.size, now + REST_S))
                self.next += 1
            mrs = self.people(now) + [u.mr(now, self.when) for u in self.updates if u.born <= now]
            if any(m["iid"] == "34" for m in self.mrs or []) and not any(m["iid"] == "34" for m in mrs):
                ended[34] = "closed"
            self.mrs, self.ended = mrs, ended

    def ask_releases(self):
        self.sleep(ASK_S)
        with self.lock:
            self.releases = self.targets()

    lately, events, whole = None, None, False
    whose = {1: "Alice", 3: "Bob", 5: "Alice", 7: "Bob"}

    def ask_lately(self, progress):
        self.sleep(ASK_S)
        with self.lock:
            targets, web = self.targets(), "https://gitlab.example/shop"
            brought = {c["iid"]: c for t in targets for c in t["changes"]}
            people = {29: ME, 28: "alice", 27: "bob", 26: ME, 19: ME, 18: "bob", 17: "alice", 16: ME, 13: "alice", 10: "bob"}

            def by(who):
                return {"by": who, "name": who.capitalize(), "bot": who == "renobot"}

            def at(hours):
                return inbox_local._iso((self.wall + self.start - hours * 3600) * 1000)
            self.lately = {
                "me": ME, "web": web,
                "merged": [{"iid": i, "title": f"chore(deps): {c['title']}" if c["scope"] == "deps" else c["title"][0].upper() + c["title"][1:], "url": c["url"], "at": c["at"],
                            **by(people.get(i, "renobot"))} for i, c in brought.items()],
                "tags": [{"tag": v, "url": f"{web}/-/tags/{v}", "at": at(h), **by(who)} for v, h, who in (("2.8.0", 22, "alice"), ("2.7.0", 74, ME), ("2.6.1", 125, "bob"))],
                "commits": [{"title": "deploy: 2.6.1 to prod", "url": f"{web}/-/commit/c1", "at": at(119), **by(ME)}]}
            self.events = self.events or self.year()
            self.whole = True
        progress()

    def year(self):
        """What somebody did in a year who takes weekends and holidays off."""
        dice, today, events = random.Random(7), datetime.date.today(), []
        titles = {n: t for n, t in enumerate(("Pick a Delivery Day", "Print Return Labels", "Show Which Vouchers Fit", "Speed Up the Search", "Keep the Basket",
                                              "Explain a Refused Voucher", "Find the Nearest Store", "Send One Mail per Order"), 1)}
        for back in range(7 * inbox_activity.WEEKS):
            day = today - datetime.timedelta(back)
            busy = 0 if day.weekday() > 4 and dice.random() < 0.95 or day.isocalendar()[1] in (8, 16, 31, 32, 42) else dice.choice((0, 4, 8, 12, 18, 25, 40))
            for n in range(busy):
                iid = 1 + (back * 3 + n // 6) % 8
                did = "commented on" if iid % 2 else ("opened", "approved", "accepted", "commented on")[n % 4]
                at = datetime.datetime.combine(day, datetime.time(9 + n // 6 if back else 0, 9 * (n % 6))).astimezone()
                push = n % 5 == 0
                events.append({"id": back * 100 + n, "at": at.isoformat(), "did": "pushed to" if push else did, "iid": None if push else iid,
                               "title": None if push else titles[iid], "commits": 2 * push})
        return events

    def targets(self):
        """A shop with two targets: main has changes that are not on Stage, and Prod is two releases behind it."""
        def at(hours):
            return inbox_local._iso((self.wall + self.start - hours * 3600) * 1000)
        return [
            {"name": "Stage", "version": "2.8.0", "next": None, "release": "npm run release", "changes": [
                *self.riding,
                change(29, "feat", "pick a delivery day at the checkout", at(3), "SHOP-131"),
                change(28, "feat", "show which vouchers fit the basket", at(8), "SHOP-127", "SHOP-119"),
                change(27, "fix", "keep the basket when the session ends", at(20), "SHOP-140"),
                change(26, "docs", "explain how a voucher is checked", at(21))]},
            {"name": "Prod", "version": "2.6.1", "next": "2.8.0", "next_at": at(22), "release": "/release-prod", "changes": [
                change(19, "feat", "offer gift wrapping", at(23), "SHOP-118", version="2.8.0"),
                change(18, "feat", "add a size guide to clothes", at(30), "SHOP-112", version="2.8.0"),
                change(17, "fix", "count a discount only once", at(49), version="2.8.0"),
                change(16, "fix", "correct the basket total after a removal", at(75), "SHOP-109", version="2.7.0"),
                change(13, "feat", "find the nearest store that has a product, with its opening hours", at(98), "SHOP-97", version="2.7.0"),
                change(14, "chore", "update dependency rope to v2.9", at(99), scope="deps", version="2.7.0"),
                change(11, "chore", "update dependency lantern to v1.8.2", at(120), scope="deps", version="2.7.0"),
                change(10, "refactor", "share the price format", at(121), version="2.7.0")]}]

    def approve(self, row):
        self.sleep(APPROVE_S)
        with self.lock:
            next(u for u in self.updates if u.iid == row["iid"]).approved = self.clock()
            inbox_rows.approve_at_once(self.mrs, ME, {row["iid"]: row["head"]})

    def clean(self, ids):
        self.sleep(APPROVE_S)
        self.stale = [t for t in self.stale if inbox_rows.left_id(t) not in ids]
        return ids, []

    def rows(self):
        return inbox_rows.rows(ME, self.mrs, self.reviews, self.sessions(), self.stale if self.mrs else [], {19: "merged"}) + inbox_rows.release_rows(self.releases)

    def news(self, rows):
        return self.rounds.news(ME, self.mrs, rows, self.wall + self.clock())

    def step(self):
        return int((self.clock() - self.start) // STEP_S) % 4

    signs = step

    def sessions(self):
        docs, agent, when = "\U000f09ee", tab.AGENT_ICON, self.when     # md-file_document_outline
        step, into = self.step(), (self.clock() - self.start) % STEP_S
        return [session(3, 32, "review-mr", label="search suggestions", name="!32", icon=tab.REVIEW_ICON, branch="main", since=when(2),
                        prompt="/review-mr !32", said="Here is the first of the two new ones.", card={"id": "T3", "state": "draft", "says": "The suggestions are asked for on every key press",
                              "text": "Could we wait about 200 ms after the last key before asking for suggestions? `useSuggestions` sends one request per letter now."}, topics={"new": 2, "waiting": 1, "done": 4}),
                session(4, 25, made=True, label="basket warning", name="Warn before a basket expires", icon=agent, branch="feat/25", worktree=True, since=when(4),
                        prompt="Looks good, open the MR and ask Alice and Bob for a review",
                        said="Opened !25 and asked Alice and Bob for a review.\n\n- the warning shows **10 minutes** before a basket expires\n- `basket.keep()` starts the time anew\n\nThe pipeline is green."),
                session(5, 24, "rework-mr", asks=True, label="voucher texts", name="!24", icon=inbox_local.ASKING_ICON, branch="feat/24", worktree=True,
                        since=when(0.4), topics={"answered": 1, "draft": 2, "done": 1}, prompt="Yes, but keep the old message for vouchers that have expired",
                        said="Done: an expired voucher keeps its old message, all others now say why they were refused.\n\nThe reply for Bob is drafted. The next topic is about the wording.",
                        calls=[{"what": "", "line": "", "asks": [("How should a voucher that was used before be refused?",
                                ["Say when it was used", "Only say that it was used", "Same message as an expired one"])]}]),
                session(6, asks=step == 3, rang=step == 1, label="search engines", name="Compare two search engines", branch="feat/search", worktree=True,
                        icon=(agent, "\U000f06a9", agent, inbox_local.ASKING_ICON)[step],     # md-robot
                        status="idle" if step == 1 else "busy", since=when(into / 3600),
                        prompt="Try both on last month's searches and show me where they differ, one table is enough",
                        said="## Where they differ\n\n| searched for | today | the new one |\n|---|---|---|\n| umbrela | nothing | umbrella |\n| red shoes 42 | all shoes | red shoes in 42 |\n| gift | 3 products | 41 products |\n\n"
                             "The new one finds something for 9 of 10 searches that find nothing today, and it is as fast.\n\n1. It needs its own index, about 2 GB.\n2. Typing errors are found without a list.\n\n"
                             "I would take the new one. Shall I build it in behind a switch?" if step in (1, 3) else "Both are set up. I am running last month's searches through them now.",
                        calls=[] if step in (1, 3) else [{"what": "Compare the two on last month's searches", "line": "python3 compare.py", "asks": []}]),
                session(7, label="Tidy the docs", name="Tidy the docs", icon=docs, branch="main", since=when(26),
                        prompt="What did we want to do about the outdated pictures?",
                        said="Take them out: they show the old checkout, and nobody has asked for them since."),
                session(8, 19, made=True, label="gift wrapping", name="Offer gift wrapping at the checkout", icon=agent, branch="feat/19",
                        since=when(70), prompt="Merge it once it is green", said="It is merged."),
                session(10, asks=step % 2 == 1, status="busy", label="prod 2.8.0", name="Release 2.8.0 to Prod", icon=inbox_local.ASKING_ICON if step % 2 else tab.RELEASE_ICON, branch="main",
                        since=when(0.1), prompt="/release-prod",
                        said="All checks passed for 2.8.0, with 8 changes since 2.6.1.",
                        calls=[{"what": "Release 2.8.0 to Prod", "line": "make release TARGET=prod VERSION=2.8.0", "asks": []}]),
                session(9, label="dotfiles", name="Clean up the shell configuration", icon=tab.SKILLS_ICON,
                        folder=os.path.expanduser("~/dotfiles"), since=when(3), prompt="Which of these aliases do I still use?",
                        said="Four of the eleven, by your shell's history: `gs`, `gd`, `ll` and `serve`.")]

    @staticmethod
    def when(hours):
        """The time `hours` ago, as GitLab writes it."""
        t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")

    def people(self, now):
        """The MRs of people, which stay as they are, but for the one that is closed and the user's
        own that are reviewed: one approved, then commented on, and then two others. Meanwhile one colleague answers and another
        asks for a review, and after a while all that starts anew."""
        def stamp(t):
            """The clock's time `t`, as GitLab writes it: the same at every look, unlike `when`."""
            return inbox_local._iso((self.wall + t) * 1000)

        def when(hours):
            return stamp(self.start - hours * 3600)

        def one(iid, by, hours, title, *discussions, **over):
            return mr(iid, by, *discussions, title=title, createdAt=when(hours), updatedAt=when(hours / 2), **over)

        def asked(hours, who=ME):
            return event(when(hours), f"requested review from @{who}")

        begun = now - (now - self.start) % AGAIN_S
        approved = now >= begun + APPROVED_S
        said = [thread(f"r{n}", note("bob", stamp(begun + s), text)) for n, (s, text) in enumerate(zip(COMMENTS_S, (
            "What if the shop's clock is wrong?", "This text is cut on a phone.", "Nice!"), strict=True)) if now >= begun + s]
        replied = [note("bob", stamp(begun + REPLY_S), "Added.")] if now >= begun + REPLY_S else []
        wanted, asked_now = now >= begun + ASKED_S, event(stamp(begun + ASKED_S), f"requested review from @{ME}")
        more = [note("alice", stamp(begun + s), text) for s, text in zip(MORE_S, ("And this?", "I would drop it."), strict=True) if now >= begun + s]
        changes = [event(stamp(begun + CHANGES_S), "requested changes", by="bob")] if now >= begun + CHANGES_S else []
        if approved:
            said.append(event(stamp(begun + APPROVED_S), "approved this merge request"))

        failed = {"headPipeline": {"status": "FAILED", "finishedAt": when(1), "mergeRequestEventType": "DETACHED",
                                   "done": {"count": JOBS}, "all": {"count": JOBS}}}
        found = [
            one(30, "alice", 5, "Let Customers Save a Basket for Later", asked(4), reviewers=[ME]),
            one(31, "bob", 30, "Show Delivery Times on the Product Page",
                thread("a", note(ME, when(20), "Why twice?"), note("bob", when(2), "Fixed.")), reviewers={ME: "REVIEWED"}, **failed),
            one(32, "alice", 26, "Speed Up the Search Suggestions", asked(7), reviewers=[ME]),
            one(33, "bob", 50, "Send One Mail per Order", thread("b", note(ME, when(9), "A test?"), *replied), reviewers={ME: "REVIEWED"}),
            one(20, ME, 48, "Print Return Labels in the Browser",
                thread("c", note("alice", when(3), "Is this used?"), *more), reviewers=["alice"]),
            one(21, ME, 9, "Round Prices the Same Way Everywhere", *changes,
                reviewers={"bob": "REQUESTED_CHANGES"} if changes else ["bob"], **failed),
            one(22, ME, 60, "Move the Address Form Into Its Own Page", reviewers=["bob"], conflicts=True),
            one(23, ME, 28, "Remember the Chosen Store", event(when(1), "approved this merge request"),
                reviewers={"alice": "APPROVED"}, approved=["alice"]),
            one(24, ME, 33, "Explain Why a Voucher Was Refused", asked(6, "bob"), reviewers=["bob"]),
            one(25, ME, 4, "Warn Before a Basket Expires", asked(3, "alice"), *said, reviewers=["alice", "bob"],
                approved=["alice"] if approved else []),
            one(35, "bob", 70, "Try a New Colour for the Buttons", draft=True),
            one(36, "alice", 90, "Count Visits per Store", *([asked_now] if wanted else []), reviewers=[ME] if wanted else [])]
        if now < self.start + CLOSED_S:
            found.append(one(34, "bob", 80, "Experiment With a Shorter Checkout",
                             thread("d", note(ME, when(12), "Shall we wait?")), reviewers={ME: "REVIEWED"}))
        return found
