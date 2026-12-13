<p align="center">
  <img src="docs/assets/banner.png" alt="Inkstage 墨台 — Universal Creator Platform" width="100%">
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: AGPL v3" src="https://img.shields.io/badge/license-AGPL--3.0-b3261e"></a>
  <img alt="Status: early development" src="https://img.shields.io/badge/status-early%20development-555">
  <img alt="Self-hosted" src="https://img.shields.io/badge/self--hosted-yes-2b2b2b">
  <img alt="Bring your own API key" src="https://img.shields.io/badge/models-bring%20your%20own%20key-2b2b2b">
</p>

<p align="center">
  <i>An open-source, scene-centered creative workshop where an AI crew helps you build stories that hold up —<br>
  and turn them into novels, screenplays, storyboards, comics, audio and video.</i>
</p>

---

## Status

> 🚧 **Inkstage is in early development.** What exists today is a backend API with tests; there is no user interface yet. Everything listed under "What works today" is merged and working. The sections after it describe what Inkstage is being built to do.

### What works today

A backend API (Python, FastAPI) that runs on SQLite or PostgreSQL. Every feature below is tested on both databases in CI. Model features use your own API key. When you use one, the text it works on is sent to the model provider you configured, and a remote model receives the text sent to it: what you typed or pasted, the title of every node in your outline, the full text of the nodes around the place you asked about, the cards involved and your rules; some tools also send a one-line list of all your characters and factions, or your ideas.

Scene writing runs can also send the chosen text of earlier scenes, your style samples and the scene's notes. The context preview reports what fits and what was cut.

- **Bring in your outline, word for word** — paste an outline and it becomes a tree of editable nodes. The model only marks where to cut; the server slices your text, so nothing you wrote is reworded.
- **You approve what goes into your story** — AI suggestions arrive as proposals. You read them, edit them, and only then write them into the outline, at the place you pointed to. If the outline changed in the meantime, you are told what changed before anything is written.
- **An outline that knows what is settled** — each node is fixed, rough or still open; scenes you are determined to show can be pinned; fragments can wait unplaced until you know where they go.
- **Help at a place on the outline** — point at a gap or a node and ask for ways to get from one point to another, to make a required turn believable and lasting, to ground an emotion in concrete events, or to open a thin node into its beats. Every way says why a reader will believe it, what it draws on and what it costs, and one of them is a deliberate surprise.
- **People who are not stock figures** — a reading of what your cast lacks, then proposed figures who want something for themselves, each with a card and a short side line you can adopt together.
- **A sceptical read of your outline** — a stress test reports the links nobody will believe, the missing causes, the threads left open and the pinned scenes the story has not yet earned.
- **Fragments put in order** — for loose pieces without a place, proposed orderings with a reason for each placement and the gaps that remain.
- **Ask about your own story** — a question is answered against your outline, your characters and your rules, in the background, with the cost of each run recorded.
- **Characters and world** — characters (public persona and true self), places, factions, items and lore with provenance and sources; every change is kept as a version you can restore.
- **Idea pool** — fragments, tags, search, discard and restore.
- **Take it out, bring it back** — export the whole project, one stretch of the outline or selected cards, as Markdown to read and paste elsewhere or as a project file. A project file imports as a new project with your settings, rules, cards, outline and ideas as they were; the history of card changes is included on request, the record of AI suggestions is not, and a very large project can exceed the import limits.
- **Projects** — genres, target forms, logic and setting rigor, and your own standing rules for the AI.
- **Your own model keys** — Anthropic, OpenAI and any OpenAI-compatible provider (for example xAI's Grok, DeepSeek or Gemini's compatible endpoint). Keys are encrypted at rest, with priorities, monthly caps and failover between keys.
- **Usage metering** — every model call records tokens and cost, priced from your own price list; unknown cost is shown as unknown, never as zero.
- **Accounts and isolation** — four account tiers, server-side sessions, an append-only audit log, and every user's work scoped to that user in one central place; a test fails if any route is left uncovered.

Next: a record and an undo for everything you adopt, a writing interface, and a way to start it with one command. After that, a first workbench for writing scenes, and the novel and screenplay outputs. To run the backend locally, see [`server/README.md`](server/README.md).

## Why Inkstage

AI has made it easier than ever to generate words, images and video. Yet the easier it becomes to generate, the rarer a good story gets.

What makes a story good is hard: characters need their own motives and blind spots, so events happen for a reason. Foreshadowing must hold, and a twist must survive a second reading. Emotion has to land in concrete events and images, not in adjectives. These are exactly where writers get stuck when they work alone.

Inkstage is not a machine that writes for you. It is a set of tools that works the way a production does:

- **Like a crew.** A head writer keeps the throughline, each actor plays only what their character knows, a historian flags anachronisms, and a reviewer catches holes in the logic.
- **Like a ledger with a perfect memory.** Who learned what, and when. Which hints were planted, which promises are still owed, and which later scenes break if you change an earlier one.
- **Like a partner who learns you.** From every choice you make and every edit you keep, it learns your taste and your voice.

But it is only ever a pen. You pick the ideas, you set the taste, you decide where the story goes. The same pen writes very different works in different hands — the quality of the result still belongs to the creator.

## The Scene Workbench

Everything in Inkstage revolves around one unit: **the scene** — a time, a place, the characters present, and what each of them knows at that moment.

```mermaid
flowchart LR
    subgraph C["🎭 Characters"]
        direction TB
        A1["Actor A<br/><sub>knows only what A knows</sub>"]
        A2["Actor B<br/><sub>may have been lied to</sub>"]
        A3["Actor C<br/><sub>hides a true identity</sub>"]
    end
    subgraph S["🎬 Scene"]
        direction TB
        S1["Time · Place · Goal"]
        S2["Takes 1…n<br/><sub>likely paths + a surprise or two</sub>"]
    end
    subgraph R["🧐 Review Panel"]
        direction TB
        R1["Director · pacing & drama"]
        R2["Logic · motives & consistency"]
        R3["Historian · period accuracy"]
        R4["Knowledge · who could know what"]
    end
    C --> S --> R
    R -. "notes, never orders" .-> S
```

1. **Set the scene** — when, where, who, and what this scene must move forward.
2. **Let the actors play it.** Each character is an AI actor who sees only their own knowledge.
3. **Draw your takes.** Several versions come back like a hand of cards: the likely paths, plus one or two unexpected turns.
4. **Hear the review panel.** Serious problems are flagged at once; the rest arrives as a summary.
5. **You decide.** Pick a take, mix several, rerun with a note — or overrule the AI entirely. Logic serves drama, not the other way round.
6. **Lock it in.** The scene becomes canon, and everyone's knowledge updates for the next one.

## What Makes It Different

### Knowledge states, not omniscient characters
Every character carries their own picture of the world — including lies they believe, secrets they keep and things they have only guessed. Inkstage checks each scene for:

| Check | Catches |
| --- | --- |
| **Out-of-knowledge** | A character acting on information they could not have had |
| **Motive** | A choice that makes no sense given what they know and want |
| **Hand of fate** | Several people drifting the way the plot needs, with no reason to |
| **Lies** | The deceived acting as if they knew the truth; a liar's story changing |
| **Twists** | A hidden identity whose early scenes fall apart on a second reading |

### A story that can be written out of order
Write the climax first. Inkstage turns what that scene assumes into a list of **promises the earlier chapters owe**, and reminds you to pay them. Change your mind later, and it shows every scene affected — then offers to rewrite, adjust, or *explain it within the story* and turn the contradiction into a new mystery.

### AI models that check each other
Writing and reviewing never come from the same call, and key reviews come from different model providers. When they disagree, you see both arguments side by side. Ideas are never filtered by the AI — rough edges are where originality lives.

### Your voice, learned
Paste samples of your writing or a style you love. Inkstage learns rhythm, sentence shape and word choice — never copying text — and refines its notes from every edit you make. Both its **style notes** and **preference notes** are visible and editable.

## One Story, Every Form

```mermaid
flowchart LR
    Story(["📖 Story layer<br/><sub>world · characters · scenes · canon</sub>"])
    Story --> Novel["Novel"]
    Story --> Script["Screenplay"]
    Script --> Board["Storyboard"]
    Story --> Comic["Comics"]
    Board --> Image["Images"]
    Story --> Audio["Audio<br/><sub>audiobook · voices · music</sub>"]
    Image --> Video["Video"]
    Audio --> Video
    Story --> Trans["Translation"]
```

The story layer is format-agnostic. Each output is a pluggable module that declares its inputs, the kind of model it calls and the format it produces — so adding a new medium means adding a module. Character cards hold **visual** and **voice** settings, so the same person looks and sounds the same across every image, panel and line of dialogue.

## Any Step In, Any Step Out

Walk the whole path, or use just one step. Import a half-finished manuscript, run only the storyboard, and take the result to your own tools.

This table is the plan, not what exists today: at the moment a project can be exported as Markdown or as a project bundle, and only the bundle can be imported. Each other format is named here as available once it is merged and has been opened in the programs it is meant for.

| Stage | Import | Export |
| --- | --- | --- |
| World & characters | Markdown, Word, plain text, JSON | Markdown, JSON, PDF |
| Outline & scenes | Markdown, Word, Excel | Markdown, JSON, Excel |
| Novel | Word, TXT, Markdown, EPUB | Word, TXT, Markdown, EPUB |
| Screenplay | Fountain, Final Draft (.fdx), Word | Fountain, FDX, PDF |
| Storyboard | Excel, CSV | Excel, CSV, PDF |
| Whole project | Project bundle | Project bundle (portable between servers) |

Every feature is also exposed through an API. **Your work always belongs to you.**

## Built for Every Genre

Wuxia, xianxia, fantasy, sci-fi, mystery, detective, horror, the supernatural, historical drama, political intrigue, romance, urban, workplace, comedy and more — mix them freely. Each genre brings its own templates and reviewers (a detective consultant who checks that clues play fair, a historian who checks the period), and two dials — **logic rigor** and **setting/historical rigor** — let you decide how strict to be, per book or per scene.

## Open by Design

- **Self-hosted first.** Runs on your own server; one-command Docker deployment is planned. No secrets in the repository.
- **Bring your own keys.** Connect Anthropic, OpenAI, OpenAI-compatible providers, and image, voice and video models. Keys are stored encrypted.
- **Multi-user from day one.** Per-user data isolation, tiered admin roles, audit logs and usage metering are part of the core.
- **Multilingual.** Interface, writing language and translation are independent. The interface ships in English and Simplified Chinese.

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 1 · Foundation | ✅ Accounts & roles · ✅ model layer with your own keys · ✅ usage metering · ✅ i18n · ✅ project settings · ✅ characters & world · ✅ idea pool · ✅ outline with focused AI help · ✅ project export & import (Markdown, project file)<br>🛠️ undo for adopted suggestions · writing interface · one-command start<br>⏸️ postponed: guided start · logic & historical review | 🛠️ In progress |
| 2 · Scene Workbench | Three-pane workbench, AI actors, takes with surprises, review panel, knowledge states, canon | Planned |
| 3 · Structure & Growth | Owed promises, retcon analysis, foreshadowing ledger, twist re-reading, emotion curve, style & preference learning | Planned |
| 4 · Scripts & Release | Screenplay, storyboard, translation, admin console, public release | Planned |
| 5 · Multimedia | Visual & voice settings, images, comics, audio, video, 3D (reserved) | Planned |
| 6 · Hosted Edition | Official hosted service for creators who would rather not self-host | Planned |

## Where It Comes From

Inkstage began with a wuxia novel set in China's Northern and Southern Dynasties that got stuck halfway. To finish it, its author started building this tool. We believe the best test of a creative tool is finishing a real work with it — and that is how Inkstage is being made.

## Contributing

Inkstage is at its very beginning, which makes it a good time to shape it. Open an issue to share an idea, a workflow you wish existed, or a genre that needs special care.

If you want to read or work on the code: [`AGENTS.md`](AGENTS.md) holds the rules every change follows, [`docs/workflow.md`](docs/workflow.md) how work is designed, reviewed and merged, [`docs/design/`](docs/design/) the designs, and [`docs/tasks/`](docs/tasks/) the tasks done and planned. Full contribution guidelines will follow.

The open-source edition of Inkstage will always be released under the AGPL. It is a complete product on its own: everything a writer needs to build a story with their own model keys on their own server is in this repository, and nothing in it will be locked behind a payment. The official hosted service, and work for business customers, will also use some closed modules kept outside this repository — prepaid model credits, team features, and production outputs such as storyboard, comic, audio and video. How they attach is described in [`docs/design/extension-points.md`](docs/design/extension-points.md). Before an outside contribution is merged, its author will be asked to sign a contributor license agreement: you keep the copyright to your work and grant the project the right to license it under other terms as well. The agreement text will be published with the contribution guidelines.

## License

[GNU Affero General Public License v3.0](LICENSE). You are free to use, modify and self-host Inkstage. If you offer a modified version as a network service, you must make your changes available under the same license.
