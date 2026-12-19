<p align="center">
  <img src="docs/assets/banner.png" alt="Inkstage 墨台" width="100%">
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: AGPL v3" src="https://img.shields.io/badge/license-AGPL--3.0-b3261e"></a>
  <img alt="Status: early development" src="https://img.shields.io/badge/status-early%20development-555">
  <img alt="Runs on your own computer" src="https://img.shields.io/badge/runs%20on-your%20computer-2b2b2b">
  <img alt="Bring your own API key" src="https://img.shields.io/badge/models-bring%20your%20own%20key-2b2b2b">
</p>

<p align="center">
  <i>A scene-centred workshop for storytellers: AI finds the holes and offers ways through, and the story stays yours.<br>
  From a first idea to a book and a screenplay, and later to storyboards, images and sound.</i>
</p>

---

## The hard part of a novel is not the typing

An AI can produce thousands of words at once. Anyone who has written something long knows that this is not where a book gets stuck:

- **Stuck halfway.** You know where the story must go, not how to get there. How do you make this turn believable?
- **Holes you find only at the end.** A character's decision makes no sense; they act on news they could not have had; a setup is never paid off; the climax was not earned.
- **A chatbot does not remember your story.** You paste the setting again every time. It writes fluently, but not your characters, and when you change an early chapter it cannot tell you what else must change.
- **You cannot see where the money goes.** What was sent? What did that run cost?
- **Fear of losing the manuscript, or of being locked in.** One wrong click overwrites days of edits; a story kept on someone else's platform cannot leave with you.

Inkstage is built against exactly these.

## How Inkstage answers them

| The problem | What Inkstage does | Status |
| --- | --- | --- |
| Stuck halfway | Point at a place in the outline and ask: how do I get from here to there, how do I make this turn believable, what does this emotion look like as an event, who is missing from the cast. You get several ways through, **each saying why it would hold**. Edit one before adopting it, and undo it if you change your mind | ✅ available |
| Holes found too late | **Stress test**: reads a stretch of your outline as a sceptical reader and reports a link nobody will believe, a missing cause, a thread never closed, a climax not earned | ✅ available |
| | **AI review**: the logic reviewer checks a scene version for contradictions, missing causes, motives and convenient coincidences. Each finding quotes the text and gives its basis. [Author’s guide (Chinese)](docs/guide/zh-CN/review.md) | ✅ logic reviewer available · further reviewers in development |
| | **Story ledger**: who knows what and since when, what was promised to the reader, what a change to an earlier chapter affects | 🗓 planned |
| The AI forgets your story | Characters, places, factions, items and lore are cards; rules are written once and stay in force. Every model run automatically takes along the outline, cards, earlier text and style samples that scene needs | ✅ available |
| Invisible costs | **See the bill before you pay it**: before each run you see what will be sent, what was cut to fit, and the estimated cost. Each scene has a budget, and a hard ceiling stops a run from spending more than it may. When a provider reports no usage, the cost reads "unknown", never zero | ✅ available |
| Losing words | Versions are kept, never overwritten; interrupted edits are recovered; deleted projects, outline sections, cards, ideas and rules can be restored; adopted suggestions can be undone | ✅ available |
| Being locked in | It runs on your own computer and your manuscript stays in your own folder. A whole project exports as one file that opens wherever Inkstage runs; any part exports as Markdown | ✅ available |

## What you can do today

- **Double-click to start, no sign-up.** Download the Windows package, unzip it and double-click `Start Inkstage.cmd`. Choose a language, add a model key, and start writing. [Windows instructions](packaging/windows/Read%20me.txt) · [Download the Windows package](https://github.com/winkyme24/inkstage/actions/workflows/windows-package.yml)
- **Plan the story**: projects, an outline you can nest and reorder, cards of every kind, and a pool for ideas that have no place yet.
- **Write and revise**: plan a scene, keep a working draft and its versions, and choose the text that goes into the book. Ask a model for approaches, a draft, a revision to your instruction or a continuation, in the style of samples you paste.
- **Bring a manuscript, leave with a book**: import Word, plain text or Markdown and check the chapter breaks; export the book as Word, plain text, Markdown or EPUB.
- **Adapt to a screenplay**: turn chosen prose into script form scene by scene, compare and edit versions, export Word or plain text. [Screenplay guide (Chinese)](docs/guide/zh-CN/screenplay.md)
- **Read the guide**: one short page per task, from first setup to moving to another computer. [Author's guide (Chinese)](docs/guide/zh-CN/README.md)

Any genre: wuxia, xianxia, fantasy, science fiction, mystery, historical drama, political intrigue, romance, and mixtures of them. Two dials, **logic rigour** and **setting and period rigour**, decide how strict the tools are, and project rules say what is not to be questioned ("do not ask how high they can leap"). The interface is in English and Simplified Chinese; models from Anthropic, OpenAI and OpenAI-compatible providers; keys are stored encrypted on your machine.

## Where Inkstage is going

This is the full design. Everything in it that one writer can use is built in this repository, to be used with your own model key. What is not marked ✅ is not available yet.

### One scene, one crew 🗓

Everything in Inkstage turns around one unit: **a scene** — a time, a place, the characters present, and what each of them knows right now.

```mermaid
flowchart LR
    subgraph C["🎭 Actors"]
        direction TB
        A1["Actor A<br/><sub>knows only what A knows</sub>"]
        A2["Actor B<br/><sub>may have been lied to</sub>"]
        A3["Actor C<br/><sub>hides a true identity</sub>"]
    end
    subgraph S["🎬 Scene"]
        direction TB
        S1["Time · place · goal"]
        S2["Takes 1…n<br/><sub>the likely course + a surprise or two</sub>"]
    end
    subgraph R["🧐 Reviewers"]
        direction TB
        R1["Director · pace and drama"]
        R2["Logic · motive and consistency"]
        R3["Historian · period detail"]
        R4["Knowledge · who could know what"]
    end
    C --> S --> R
    R -. "advice, never orders" .-> S
```

Each character is played by an AI actor that sees only what that character knows. You get several takes, the likely course plus a surprise or two; the reviewers comment, and you decide: pick one, combine several, rerun with a note, or overrule the AI. **Logic serves the drama, not the other way round.** (AI crew: planned)

### Every character knows only what they know 🗓

Each character has their own picture of the world, including the lies they believe, the secrets they keep and what they only suspect. Scene by scene, Inkstage checks:

| Check | What it catches |
| --- | --- |
| **Knowledge** | A character uses information they could not have had |
| **Motive** | Given what they know and want, the decision makes no sense |
| **Providence** | Several people head where the plot needs them for no reason |
| **Lies** | The deceived act as if they knew the truth; a liar's story shifts |
| **Twists** | A character's early behaviour does not survive a reread once their identity is known |

You keep the ledger yourself; checking the text against it automatically comes after the ledger. Both are planned.

### Write out of order 🗓

Write the climax first if you like. Inkstage records what that scene takes for granted as **a debt owed by earlier chapters** and reminds you to set it up. Change your mind later, and it lists every scene affected and lets you choose: change what came before, change what comes after, or **resolve it inside the story** and turn the contradiction into a new mystery.

### Different AIs check each other 🚧

Writing and reviewing are never the same call, and key reviews can come from a different vendor's model. When they disagree, you see both arguments side by side. Ideas are never filtered by an AI, because their edges are where originality lives. (In development)

### It learns your voice 🗓

Paste your own writing or passages you admire. Inkstage learns rhythm, sentence shape and word choice without copying, and keeps learning from every edit you make. The style and preference notes it keeps are yours to read and change. (Planned)

### One story, many forms

```mermaid
flowchart LR
    Story(["📖 Story<br/><sub>world · characters · scenes</sub>"])
    Story --> Novel["Novel ✅"]
    Story --> Script["Screenplay ✅"]
    Script --> Board["Storyboard"]
    Story --> Comic["Comic"]
    Board --> Image["Images"]
    Story --> Audio["Audio<br/><sub>audiobook · voices</sub>"]
    Image --> Video["Video"]
    Audio --> Video
    Story --> Trans["Translation"]
```

The story is kept apart from the forms it takes. Today it becomes a novel and a scene-by-scene screenplay; whole-script adaptation, storyboard, images, comics, audio, video and translation are planned. Character cards will hold a **look** and a **voice**, so the same character stays the same in every frame and every line.

## Progress

| Stage | What | Status |
| --- | --- | --- |
| 1 · Foundation | Projects, outline, cards, idea pool, model keys, usage and cost, double-click start on Windows, no sign-in | ✅ done |
| 2 · Writing | Scene planning, working drafts, versions, AI approaches / drafts / revisions / continuations, style samples, cost estimates and ceilings | ✅ done |
| 3 · Help when stuck | Ways through, stress test, adopt and undo | ✅ done |
| 4 · Book and screenplay | Manuscript import, book export (Word, EPUB and more), scene-by-scene screenplay | ✅ done |
| 5 · Finding holes | AI review, story ledger, automatic checks against it, a guide for starting from nothing | 🚧 in progress |
| 6 · Official web edition | The same writing features with nothing to install and no keys to manage; accounts for teams | 🚧 in progress |
| 7 · AI crew and voice | Actors, director, learning style and preferences | 🗓 planned |
| 8 · Media | Whole-script adaptation, storyboard, images, comics, audio, video, translation | 🗓 planned |
| — · Deployment | One-command Docker start (personal edition) | 🗓 planned |

Plans, not promises; when something is done, this page changes with it.

## What is sent to the model

With a remote model, the text a tool needs is sent to the provider you chose. Depending on the tool, that can include your question, the relevant outline and cards, project rules, earlier scene text, scene notes or style samples. A character card may be sent with its hidden side. The preview before each run shows what goes out and what was cut.

## The personal edition and the web edition

**This repository is the personal edition**: one writer, your own computer, your own model key. It is released under the AGPL, and nothing in its code is locked behind a payment. **Every feature one writer can use is built here**, for use with your own model key: what this page marks as available today, and what it marks as in development or planned once each is finished.

**An official web edition is in development**, for writers who would rather not install anything or manage a model key, and for teams. Its writing features are the personal edition's. What it adds is not a writing feature: nothing to install, no model key to manage, accounts for teams with administration, and support. Those additions are built outside this repository and are not open source; a commercial licence is also planned for organisations that run Inkstage on their own server for several people. A project file moves between the two editions in both directions.

The personal edition mentions the web edition on one page and nowhere else. It shows no disabled buttons and never interrupts your writing.

## Where it comes from

Inkstage began with a wuxia novel set in China's Northern and Southern Dynasties that got stuck halfway. To finish it, its author started building this tool. We believe the best test of a writing tool is finishing a real work with it.

It is only ever a pen. You pick the ideas, you set the taste, you decide where the story goes. The same pen writes very different books in different hands.

## Contributing

Open an issue to share an idea, a workflow you wish existed, or a genre that needs special care.

If you want to read or work on the code: [`AGENTS.md`](AGENTS.md) holds the rules every change follows, [`docs/workflow.md`](docs/workflow.md) how work is designed, reviewed and merged, [`docs/design/`](docs/design/) the designs (start with [`personal-edition.md`](docs/design/personal-edition.md)), and [`docs/tasks/`](docs/tasks/) the tasks done and planned. Developers can [run the server directly](server/README.md).

Before an outside contribution is merged, its author will be asked to sign a contributor license agreement: you keep the copyright to your work and grant the project the right to license it under other terms as well. The agreement text will be published with the contribution guidelines.

## License

[GNU Affero General Public License v3.0](LICENSE). You are free to use, modify and run Inkstage. If you offer a modified version as a network service, you must make your changes available under the same license.
