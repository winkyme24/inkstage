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
  <i>An open-source, scene-centered writing workshop: plan, write and revise a story that holds up,<br>
  with AI help on your own model keys, and turn it into a novel or a screenplay.</i>
</p>

---

## Status

Inkstage is in early development. The browser app and portable Windows build are available from this repository. The sections after this one describe the longer-term design.

### What you can do today

- **Start on Windows.** Unzip an Inkstage Windows build, double-click `Start Inkstage.cmd`, and follow the browser setup. The package includes backup, restore and password reset shortcuts. [Windows instructions](packaging/windows/Read%20me.txt) · [Windows builds](https://github.com/winkyme24/inkstage/actions/workflows/windows-package.yml)
- **Organize a story in your browser.** Create projects, write an outline, plan scenes, keep cards for your characters and world, and collect ideas. Draft recovery helps you recover interrupted edits. You can find recently deleted projects, outline sections, cards, ideas and rules and restore them.
- **Ask for help with the outline.** Use your own model key to ask a question, work through a gap, explore an emotion or stress-test a plot. You can edit, adopt and undo supported suggestions. The usage screen shows known costs and flags calls whose cost is unknown.
- **Move your work.** Export a project file and import it as a separate project. You can also export the project, part of an outline or selected cards as Markdown. The app flags a project bundle that exceeds the import limits.
- **Write and revise a scene.** Plan scenes in the browser, edit working drafts, save versions and choose the text that goes into the book. With a model key, preview what will be sent and its estimated cost, then ask for approaches, drafts, revisions or continuations.
- **Import a manuscript and export a book.** Review chapter breaks when importing a Word, plain-text or Markdown manuscript. Export the chosen prose as Word, plain text, Markdown or EPUB from Book.
- **Write and export a screenplay.** Adapt chosen prose one scene at a time or up to ten scenes per run. Compare and edit script versions, then export the chosen screenplay as Word or plain text. [Chinese screenplay guide](docs/guide/zh-CN/screenplay.md)

With a remote model, the text a tool needs is sent to the provider you configure. Depending on the tool, that can include your question, relevant outline and cards, rules, earlier scene text, scene notes or style samples. The scene context preview shows what fits and what was cut.

### Still in development

The remaining adoption flows and one-command Docker setup are in development. A story ledger you keep by hand is planned for this repository. AI panel review, the AI crew, images, audio, video and team collaboration are planned as paid add-ons on an official hosted service and will not be part of this repository; see [Open core](#open-core). Developers can [run the server directly](server/README.md).

## Why Inkstage

AI has made it easier than ever to generate words, images and video. Yet the easier it becomes to generate, the rarer a good story gets.

What makes a story good is hard: characters need their own motives and blind spots, so events happen for a reason. Foreshadowing must hold, and a twist must survive a second reading. Emotion has to land in concrete events and images, not in adjectives. These are exactly where writers get stuck when they work alone.

Inkstage is not a machine that writes for you. It is a set of tools that works the way a production does:

- **Like a crew.** A head writer keeps the throughline, each actor plays only what their character knows, a historian flags anachronisms, and a reviewer catches holes in the logic.
- **Like a ledger with a perfect memory.** Who learned what, and when. Which hints were planted, which promises are still owed, and which later scenes break if you change an earlier one.
- **Like a partner who learns you.** From every choice you make and every edit you keep, it learns your taste and your voice.

Of these, the ledger you keep yourself belongs to this open-source edition. The crew, automatic checking and learning are planned as add-ons on the official hosted service ([Open core](#open-core)).

But it is only ever a pen. You pick the ideas, you set the taste, you decide where the story goes. The same pen writes very different works in different hands — the quality of the result still belongs to the creator.

## The Scene Workbench

This is the design for the full workbench. Planning, drafts, versions and model-assisted writing are in the open edition and are listed above. The actors and the review panel are not built; they are planned as hosted add-ons.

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

Everything in this section is planned, not built. The records behind it (who knows what, promises owed, what a change affects) will be kept by the author in the open edition. The automatic checks, the review by several models and the learning are planned as hosted add-ons.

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

The story layer is format-agnostic. Each output is a pluggable module that declares its inputs, the kind of model it calls and the format it produces — so adding a new medium means adding a module. Novel and screenplay are in the open edition. Storyboard, comics, images, audio, video and translation are planned as hosted add-ons, where character cards will hold **visual** and **voice** settings so that the same person looks and sounds the same across every image, panel and line of dialogue.

## Any Step In, Any Step Out

Walk the whole path, or use just one step. Import a half-finished manuscript, adapt it into a screenplay, and take the result to your own tools.

The table lists planned formats; those not yet built are plans, not promises. The storyboard row belongs to a planned hosted add-on, not to this repository. The browser currently supports project bundle import and export, project Markdown export, manuscript import from Word, plain text or Markdown, novel export to Word, plain text, Markdown or EPUB, and screenplay export to Word or plain text.

| Stage | Import | Export |
| --- | --- | --- |
| World & characters | Markdown, Word, plain text, JSON | Markdown, JSON, PDF |
| Outline & scenes | Markdown, Word, Excel | Markdown, JSON, Excel |
| Novel | Word, TXT, Markdown, EPUB | Word, TXT, Markdown, EPUB |
| Screenplay | Fountain, Final Draft (.fdx), Word | Fountain, FDX, PDF |
| Storyboard *(hosted add-on, planned)* | Excel, CSV | Excel, CSV, PDF |
| Whole project | Project bundle | Project bundle (portable between servers) |

Every feature is also exposed through an API. **Your work always belongs to you.**

## Built for Every Genre

Wuxia, xianxia, fantasy, sci-fi, mystery, detective, horror, the supernatural, historical drama, political intrigue, romance, urban, workplace, comedy and more — mix them freely. Each genre brings its own templates, and two dials — **logic rigor** and **setting/historical rigor** — let you decide how strict to be, per book or per scene. Genre reviewers (a detective consultant who checks that clues play fair, a historian who checks the period) are part of the planned hosted add-ons.

## Open by Design

- **Self-hosted first.** Runs on your own server; one-command Docker deployment is planned. No secrets in the repository.
- **Bring your own keys.** Connect Anthropic, OpenAI and OpenAI-compatible providers for text. Keys are stored encrypted. Image, voice and video models are not supported; they are planned with the hosted add-ons that need them.
- **Multi-user from day one.** Per-user data isolation, tiered admin roles, audit logs and usage metering are part of the core.
- **Multilingual.** The interface language is independent of the language you write in. The interface ships in English and Simplified Chinese.

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 1 · Foundation | Accounts, model keys, costs, projects, outline, cards, ideas, adoption and undo, portable Windows start. Docker and the remaining screen work follow. | Usable |
| 2 · Scene Workbench | Planning, working drafts, versions and model-assisted writing are available in the browser. Knowledge states and canon, kept by hand, come later. | In progress |
| 3 · Story Ledger | Kept by the author: who knows what, owed promises, foreshadowing, and the list of what a change affects | Planned |
| 4 · Scripts & Release | The screenplay workbench is available. The admin console and public release are planned. | In progress |
| 5 · Hosted Edition | Official hosted service for creators who would rather not self-host | Planned |
| 6 · Hosted add-ons (paid, not in this repository) | AI review first; then automatic checking, the AI crew, style & preference learning, translation, storyboard, images, comics, audio, video | Planned |

## Where It Comes From

Inkstage began with a wuxia novel set in China's Northern and Southern Dynasties that got stuck halfway. To finish it, its author started building this tool. We believe the best test of a creative tool is finishing a real work with it — and that is how Inkstage is being made.

## Contributing

Inkstage is at its very beginning, which makes it a good time to shape it. Open an issue to share an idea, a workflow you wish existed, or a genre that needs special care.

If you want to read or work on the code: [`AGENTS.md`](AGENTS.md) holds the rules every change follows, [`docs/workflow.md`](docs/workflow.md) how work is designed, reviewed and merged, [`docs/design/`](docs/design/) the designs, and [`docs/tasks/`](docs/tasks/) the tasks done and planned. Full contribution guidelines will follow.

Before an outside contribution is merged, its author will be asked to sign a contributor license agreement: you keep the copyright to your work and grant the project the right to license it under other terms as well. The agreement text will be published with the contribution guidelines.

## Open core

Inkstage is open core. This repository is released under the AGPL and always will be.

- **It is a complete writing tool on its own**, with no add-on installed.
- **Everything merged into this repository stays AGPL, and on the desktop package and on a self-hosted server it will never be locked behind a payment**: the outline and its help tools, ideas, cards, scenes, model-assisted writing and revising, the novel and screenplay outputs, manuscript import, export, your own model keys and usage records. A story ledger you keep by hand will be built here too.

Some later features will not be in this repository: automatic checking of a story, review by several AI reviewers, the AI crew, style and preference learning, translation, storyboard, images, comics, audio and video, and team features. They are planned as paid add-ons offered only on the official hosted service. The desktop package and self-hosted servers stay free and do not include them. How the hosted service offers the features of this repository is not decided yet and is not promised here. What you make with an add-on stays yours to read and export.

How add-ons attach to the core is described in [`docs/design/extension-points.md`](docs/design/extension-points.md).

## License

[GNU Affero General Public License v3.0](LICENSE). You are free to use, modify and self-host Inkstage. If you offer a modified version as a network service, you must make your changes available under the same license.
