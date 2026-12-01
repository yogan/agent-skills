# Shared vocabulary

One agreed word per concept, so that a report, a commit message or an explanation means the
same thing to both of us. **The code may keep its own names; anything written for a person
uses the words in this file.**

The rule this exists to serve is in [CLAUDE.md](CLAUDE.md) under "Working agreement". Short
version: an internal name is fine where it is defined and useless anywhere else, so a sentence
addressed to a human never carries one.

Only terms that have actually caused trouble are here. A word that reads the same to both of us
does not need an entry, and a glossary nobody finishes reading protects nothing.

---

## The diagram engine

The shared code under `lib/diagram/` that turns a description of something into a finished,
quality-checked picture. `/visualize` and the explainer skills all use it — so it is never
called "the visualize renderer", because a change to it changes every skill that draws.

| say this | not this | what it means |
|---|---|---|
| **diagram engine** | the renderer, the pipeline, the visualize renderer | The whole thing: description in, checked picture out. |
| **diagram** | figure, drawing, graphic | One finished picture. Ten of them exist as test material. |
| **diagram kind** | type | Which of the five shapes a diagram is: architecture, sequence, ER, class, state. |
| **description** | spec | What the diagram is meant to show, before anything is drawn. Written by a skill, not by a person. |
| **note** | callout, annotation | The small labelled box pinned to something in a diagram. The description already calls this field `note`. A **diff note** in `rework-mr` is a different thing with the same name (see below); they never meet — one is drawn into a picture, the other anchored to a line of a diff — so each keeps the word its own tooling uses, and a sentence says which only where both could be meant. |
| **note placement** | anchor search, the placement pass | Choosing where a note sits so it covers as little as possible. Expensive: it tries every candidate position and measures each. |
| **layout search** | the ladders, escalation, picking a candidate | Trying several arrangements of the same diagram and keeping the one that reads best. |
| **spacing step** | rung, ladder rung | One step in the run of spacing values the layout search walks. **Never say "rung".** Give the number and its unit — "25px of space between an arrow and the box it points at". |
| **quality check** | gate | An automatic check on the finished diagram — text too small, text hidden, text cut off, contrast too low. A diagram that fails one is reported, not silently shipped. |
| **sample set** | corpus, corpora | One of three fixed collections of diagrams used to test every change — 11 in all. Two hold five each, one per kind: one the engine was tuned against, one taken from a real unsteered run. The third holds a single ER diagram three times the area of anything else, because crowded arrows and labels only exist at that size. |

### Words for how it is measured

These appear in the performance report and nowhere a person reads otherwise.

| say this | not this | what it means |
|---|---|---|
| **layout candidate** | d2 compile, draw attempt | One differently arranged version of a picture, produced while searching for the best one. Most are discarded. A single diagram costs many, because both the arrangement search and note placement try alternatives. |
| **inspection** | harness page, measuring | Opening a laid-out picture and reading back where its text and boxes actually landed. "Measurement" on its own means a whole recorded benchmark run, so it is not a synonym for this. |
| **browser start** | launch, spawning node/Chrome | Starting a fresh headless browser to carry out inspections. Costs about 0.74s whatever it is then asked to do, so the count of these matters more than what happens inside them. |
| **job** | scenario, case | One of the four things the performance report times — a whole piece of work the engine does, not a step inside one. |
| **core usage** | idle share, cores idle | How much of the machine a job kept busy: the average number of things running at once, as a share of the cores available. Low means speed is still available, though not always reachable. **Higher is better** — which is why it is never stated as "idle". |

**A layout candidate costs no browser; an inspection is the thing that needs one.** That split is
the single most useful fact about these three numbers, and it is why an inspection is expensive
and a candidate is not. Keep "browser" out of the *term* — it is how the work is done, not what
the work is — but say it plainly wherever the cost is being explained.

Neither of the first two is a share of the other. Many candidates are never inspected (the
arrangement search compares them on size and shape alone and only opens the one it keeps), and
some inspections are of diagrams laid out earlier (the legibility checks produce no candidates at
all). Either total can be the larger, and on a full run they land within one of each other purely
by coincidence.

### Why a browser is involved at all

Worth knowing, because it is most of the cost and looks like an odd choice. The engine has to
know where text actually landed — how wide a word came out, whether a note covers a label,
whether a shadow is cut off at the edge. Nothing outside a real browser can answer that for
the notes, because a note is real HTML laid out with the page's own stylesheet. So the engine
draws a candidate, opens it, measures it, and decides. That is why inspections and browser
starts are the numbers that move everything else.

---

## The merge-request skills

`review-mr` reviews someone else's merge request; `rework-mr` works through the feedback on your
own. They are mirrors of each other, and these words mean the same thing on both sides.

| say this | not this | what it means |
|---|---|---|
| **topic** | finding, item, comment | One point being worked through — `t1`, `t2`. The unit both skills work in: raised, agreed and closed one at a time, never several at once. Two threads making the same point are merged into one topic. |
| **current topic** | focus, active topic, selected topic | The one topic being decided right now, kept in the state file of both skills. The opener shows it; "skip this, do t7 first" moves it (`quote <t> --focus`); it moves on by itself once the topic no longer needs you. A view of any other topic is **research**: it informs the agent and is not shown to you. (`focus` is the code's name for it.) |
| **summary** | title, headline, the comment | A topic's one-line name, in the tables and every topic heading. **Written by the skill, in English, in both of them** — never the reviewer's own first sentence, which is what the column falls back to while nobody has authored one, and which both skills flag and refuse to show. |
| **thread** | discussion | The exchange on the merge request that a topic corresponds to. Whether it exists and whether it is resolved is GitLab's answer, never the skill's — both skills only read. GitLab calls the individual comments inside one "notes"; we call those **comments**, so that "note" keeps the two meanings below and gains no third. |
| **Hunk window** | viewer window, the viewer, diff viewer, diff window | The tmux window beside the chat where [Hunk](https://hunk.dev/) shows a diff — a topic's fix, an author's push, a self-review piece — and where you write diff notes on its lines. Named after the program on screen, so a person knows which window to look at. The code calls it the viewer (`viewer_name`, `hunk-window`); that word stops at the code. |
| **diff note** | comment, annotation, remark | A short note anchored to a line of a diff in the Hunk window, in `review-mr`, `rework-mr` and `self-review`. In `rework-mr` either direction: the agent pins at most three to flag where a change deviates from the plan, and you answer on the lines themselves instead of typing in the chat. In `self-review` you start one and the agent answers under it — or, when you ask it to point something out, the agent starts one and you can answer under that. Hunk calls this a note, so we do too. |
| **note card** | note block, note thread card | The card the review-ui mod draws in the chat for one diff note and everything written under it: where it is, the change it sits on with the noted lines marked, and each part of the exchange under "You" or "Agent". The agent's answer goes into it. An older copy folds to its header line once the same note's card is drawn anew. Not called a *thread* card: **thread** is the merge request's word. |
| **MR-level** | no location, missing file, global | A topic or thread that belongs to the merge request itself — its title, its description, a test nobody's diff adds — so there is no diff line to hang it on. Normal, not missing data: it is posted on the merge request instead of on a file. It is also what the tables print where a `file:line` would go. |
| **prepared input** | cached seed, frozen explainer, the artifact | An explainer or a review-branch seed recorded against the branch tip it was made at, so opening the same merge request again reuses it instead of spending minutes regenerating it. Say which one you mean — *a prepared explainer*, *a prepared seed*. It stops being one the moment somebody pushes, and is then regenerated rather than reused. |
| **review worktree** | the checkout, the clone, the copy | The disposable checkout `review-mr` reads the code from, recorded per merge request. The path is remembered; what is checked out in it never is, so it is re-checked-out onto the merge request's tip on every run. |
| **News** | inbox, the inbox box | The sidebar's box that lists what arrived since you last worked through the topics: a reply, a push, a resolve, an approval. It is headed "News" on screen, so that is its only name in anything a person reads. (`inbox` is the code's name for it.) |
| **a topic's context** | the boilerplate, the surroundings, the repeat | Everything in a topic's rendered view except the thing being decided: the topic's own header line, the code a comment is anchored to, the thread. Shown when the topic comes up, and not again while you stay on that topic — both skills take `--refine` for the render that leaves it out, so a reworded draft comes back on its own. Say the part's name when you mean one part (a *header line*, a draft's *meta header*, the *thread*); this word is for all of it together. |

**English everywhere, with two exceptions.** A **draft** — the comment or reply about to be
posted on the merge request — is in the thread's language, and a **quoted note** is reproduced
verbatim, never translated. Everything else a person reads here is English: summaries, headings,
tables, prose.

**What a person reads is one vocabulary for both skills.** Where the review-ui mod draws (its
cards, its panel, its band), a topic's state is one of seven words, each meaning the same thing
in both skills, and each with its own icon:

| say this | what it means |
|---|---|
| **new** | nobody has answered it yet, and it is your move |
| **draft** | your words are written and waiting to be posted |
| **waiting** | you said your piece; it is the other side's move |
| **answered** | the other side replied; your move again |
| **done** | settled |
| **won't fix** | settled as not to be fixed |
| **dropped** | not raised after all (review-mr only) |

"Current" is not a state: it is the topic being decided, shown as a highlight.

The scripts keep their own status words underneath, and those still differ, deliberately:
reviewing, a topic is *draft, open, needs-ack, acked, wontfix* or *dropped*; reworking,
*reply-pending, open, waiting* or *done*. They are what the views say without the mod, and
"open" means "waiting on the other person" in both, a different person in each. In a sentence
for a person, use the seven words above; a script's own word belongs only where that script's
output is being quoted.

---

## Reviewing your own change

`self-review` takes you through your own change before a merge request exists. It shares the
Hunk window with the merge-request skills, and the **diff note** with them too.

| say this | not this | what it means |
|---|---|---|
| **piece** | item, step, chunk | What the Hunk window shows for review at one time: one commit of the branch, named by its number (1 = the oldest), or the uncommitted change. |
| **diff note** | comment, conversation | As above — and here it means the note together with what is written under it: the agent's answer, and anything you reply. It is not a **thread**: that is the merge request's word, and there is no merge request yet. A diff note whose code a fix moved or rewrote is re-created next to that code, labelled `you (moved from …)`. |
| **ACK** | approval, sign-off | You accepting the piece in the window: you said done, and no diff note awaits an answer. Its diff notes are then cleared and the next piece comes up. "Done" is not one: said here, it only means you have finished writing diff notes, and as a word it is a topic's state in the merge-request skills. |

---

## The explainer skills

`explain-diff` and `explain-branch` generate a self-contained page that teaches a change.

| say this | not this | what it means |
|---|---|---|
| **explainer** | the doc, the article, the output | The generated page. Self-contained: it carries its own styling, diagrams and quizzes, so it can be sent to somebody with nothing else. |
| **section** | block, part | One stretch of an explainer — background, intuition, code walkthrough. |
| **chapter** | part | One commit's section in an `explain-branch` explainer. Every chapter is a section; the intro and the summary are sections that are not chapters. A commit too small to deserve one is folded into its neighbour instead. `explain-diff` is flat and has none. |
| **quiz** | questions, the test | The short self-check under a chapter, or at the end of a flat explainer. |

A picture inside an explainer is a **diagram**, exactly as above — never a "figure". It is drawn
by the same diagram engine, so everything in that section applies unchanged.
