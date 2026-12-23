"""An invented project for `mr_inbox.py --demo`: every kind of row, and updates that move by
themselves, so the window can be tried and shown without GitLab, tmux or a repository.

The dependency updates go round for ever: their pipeline runs, they can be approved, they ride
the merge train, they are merged, and a while later the next one is there.
"""
import datetime
import re
import threading
import time

import inbox_local
import inbox_rows
from inbox_fixture import ME, event, mr, note, review, session, thread
from lib import tab

ASK_S, APPROVE_S = 0.5, 0.8                 # how long "GitLab" takes
RUN_S, JOIN_S, TRAIN_S, REST_S = 24, 3, 18, 12     # an update's pipeline, the wait for the train, the train, the gap
JOBS = 12
CLOSED_S = 40                               # when the colleague's experiment is closed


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


class DemoSource:
    """Stands in for `mr_inbox.Source`."""
    name, trees = "Demo", [{"path": "/src/shop", "branch": "main"}]

    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep, self.start = clock, sleep, clock()
        self.mrs, self.ended, self.lock = None, {}, threading.Lock()
        t = self.start
        self.updates = [Update(41, "paddle to v4.2", "minor", t - 7200), Update(42, "lantern to v1.8.3", "patch", t - 3600),
                        Update(43, "compass to v9", "major", t - 90000), Update(44, "anchor to v2.1", "minor", t),
                        Update(45, "rope to v3.0.1", "patch", t - 5400, approved=t)]
        self.next = 46
        self.reviews = {31: review(), 32: review(), 33: review()}
        self.sessions = [{**session(3, 32, "review-mr", name="Review !32"), "icon": tab.REVIEW_ICON},
                         {**session(5, 24, "rework-mr", asks=True, name="Rework !24"), "icon": inbox_local.ASKING_ICON},
                         {**session(7, name="Tidy the Docs"), "icon": "\U000f09ee"}]     # md-file_document_outline
        self.stale = [{"iid": 12, "path": "/src/shop.wt/review-12", "dirty": True}]

    def ask(self):
        self.sleep(ASK_S)
        with self.lock:
            now, ended = self.clock(), {}
            for u in [u for u in self.updates if u.merged() is not None and now >= u.merged()]:
                ended[u.iid] = "merged"
                self.updates.remove(u)
                self.updates.append(Update(self.next, following(u.package), u.size, now + REST_S))
                self.next += 1
            mrs = self.people(now) + [u.mr(now, self.when) for u in self.updates if u.born <= now]
            if any(m["iid"] == "34" for m in self.mrs or []) and not any(m["iid"] == "34" for m in mrs):
                ended[34] = "closed"
            self.mrs, self.ended = mrs, ended

    def approve(self, row):
        self.sleep(APPROVE_S)
        with self.lock:
            next(u for u in self.updates if u.iid == row["iid"]).approved = self.clock()
            inbox_rows.approve_at_once(self.mrs, ME, {row["iid"]: row["head"]})

    def rows(self):
        return None if self.mrs is None else inbox_rows.rows(ME, self.mrs, self.reviews, self.sessions, self.stale)

    @staticmethod
    def when(hours):
        """The time `hours` ago, as GitLab writes it."""
        t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")

    def people(self, now):
        """The MRs of people, which stay as they are, but for the one that is closed."""
        when = self.when

        def one(iid, by, hours, title, *discussions, **over):
            return mr(iid, by, *discussions, title=title, createdAt=when(hours), updatedAt=when(hours / 2), **over)

        def asked(hours, who=ME):
            return event(when(hours), f"requested review from @{who}")

        failed = {"headPipeline": {"status": "FAILED", "finishedAt": when(1), "mergeRequestEventType": "DETACHED",
                                   "done": {"count": JOBS}, "all": {"count": JOBS}}}
        found = [
            one(30, "alice", 5, "Let Customers Save a Basket for Later", asked(4), reviewers=[ME]),
            one(31, "bob", 30, "Show Delivery Times on the Product Page",
                thread("a", note(ME, when(20), "Why twice?"), note("bob", when(2), "Fixed.")), reviewers={ME: "REVIEWED"}, **failed),
            one(32, "alice", 26, "Speed Up the Search Suggestions", asked(7), reviewers=[ME]),
            one(33, "bob", 50, "Send One Mail per Order", thread("b", note(ME, when(9), "A test?")), reviewers={ME: "REVIEWED"}),
            one(20, ME, 48, "Print Return Labels in the Browser",
                thread("c", note("alice", when(3), "Is this used?")), reviewers=["alice"]),
            one(21, ME, 9, "Round Prices the Same Way Everywhere", reviewers=["bob"], **failed),
            one(22, ME, 60, "Move the Address Form Into Its Own Page", reviewers=["bob"], conflicts=True),
            one(23, ME, 28, "Remember the Chosen Store", event(when(1), "approved this merge request"),
                reviewers={"alice": "APPROVED"}, approved=["alice"]),
            one(24, ME, 33, "Explain Why a Voucher Was Refused", asked(6, "bob"), reviewers=["bob"]),
            one(25, ME, 4, "Warn Before a Basket Expires", asked(3, "alice"), reviewers=["alice", "bob"]),
            one(35, "bob", 70, "Try a New Colour for the Buttons", draft=True),
            one(36, "alice", 90, "Count Visits per Store")]
        if now < self.start + CLOSED_S:
            found.append(one(34, "bob", 80, "Experiment With a Shorter Checkout",
                             thread("d", note(ME, when(12), "Shall we wait?")), reviewers={ME: "REVIEWED"}))
        return found
