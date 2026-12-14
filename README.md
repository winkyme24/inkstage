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
  <i>A writing workshop for fiction that runs on your own computer:<br>
  plan a story, find where it will not hold, write and revise it with AI help on your own model keys, and take the finished book with you.</i>
</p>

---

## What this is

Inkstage is for people who want to write a novel and are willing to let an AI help, without handing the story over to it. This repository is the **personal edition**: one writer, your own computer, your own model API key. Your manuscript stays in a folder on your machine.

It is in early development and already usable from start to finish: from a first idea to an exported book.

## What you can do today

- **Start on Windows without signing in.** Unzip the package and double-click `Start Inkstage.cmd`. On your first start, choose the interface language, add a model key if you want one, and create a project. Inkstage listens on your computer by default. You can set a start password in Settings, and you need one to allow connections from other computers. [Windows instructions](packaging/windows/Read%20me.txt) · [Windows builds](https://github.com/winkyme24/inkstage/actions/workflows/windows-package.yml)
- **Plan the story.** Projects, an outline you can nest and reorder, cards for characters, places, factions, items and lore, and a pool for ideas that have no place yet.
- **Ask for help where you are stuck.** Point at a place in the outline and ask: how do I get from here to there, how do I make this turn believable, what does this emotion look like as an event, who is missing from the cast. You get several ways through. Edit one, adopt it into the outline, and undo it if you change your mind.
- **Write and revise scenes.** Plan a scene, keep a working draft, save versions that are never overwritten, and choose the text that goes into the book. With a model key you can ask for approaches, a draft, a revision to your instruction, or a continuation, in the style of samples you paste.
- **Bring a manuscript, leave with a book.** Import Word, plain text or Markdown and check the chapter breaks. Export the book as Word, plain text, Markdown or EPUB.
- **Adapt to a screenplay.** Turn chosen prose into script form, one scene at a time or up to ten per run; compare, edit and choose versions; export Word or plain text. [Chinese screenplay guide](docs/guide/zh-CN/screenplay.md)
- **Read the guide.** One short page per task, from first setup to moving to another computer. [Author's guide (Chinese)](docs/guide/zh-CN/README.md)

### What it is good at

- **Finding the holes before your readers do.** The stress test reads a stretch of your outline as a sceptical reader and reports what will not hold: a link nobody will believe, a missing cause, a thread opened and never closed, a climax that has not been earned.
- **Showing the bill before you pay it.** Before every model run you see exactly what will be sent, what was cut to fit, and an estimate of the cost. Each scene has a budget. The usage page shows what each key and model cost, and says "unknown" when a provider does not report usage instead of showing zero.
- **Never losing your words.** Versions are kept, not overwritten. Interrupted edits are recovered. Deleted projects, outline sections, cards, ideas and rules can be restored. A suggestion you adopted can be undone.
- **Letting you leave.** The whole project exports as one file that imports anywhere Inkstage runs. Any part exports as Markdown.

### What is sent to the model

With a remote model, the text a tool needs is sent to the provider you chose. Depending on the tool, that can include your question, the relevant outline and cards, project rules, earlier scene text, scene notes or style samples. A character card may be sent with its hidden side. The preview before each run shows what goes out and what was cut.

## What is planned here

Plans, not promises. Each arrives when its work is merged, and this page changes with it.

| Planned for the personal edition | |
| --- | --- |
| A story ledger you keep | Who knows what, and since when; what has been promised to the reader; what a change to an earlier chapter affects |
| A guide for starting from nothing | One question at a time, turning your answers into the first nodes of an outline |
| One-command Docker start | For a machine you run yourself |

Developers can [run the server directly](server/README.md).

## Why Inkstage

AI has made it easy to generate words. The easier it becomes to generate, the rarer a good story gets.

What makes a story good is hard: characters need their own motives and blind spots, so that events happen for a reason. Foreshadowing must hold, and a twist must survive a second reading. Emotion has to land in concrete events and images, not in adjectives. These are exactly the places where a writer working alone gets stuck, and they are where Inkstage tries to help: at a specific place in your story, with several ways through, each saying why it would hold.

It is only ever a pen. You pick the ideas, you set the taste, you decide where the story goes. The same pen writes very different books in different hands.

## Any genre

Wuxia, xianxia, fantasy, science fiction, mystery, horror, historical drama, political intrigue, romance, workplace, comedy, and mixtures of them. Two dials, **logic rigour** and **setting and period rigour**, let you decide how strict the tools are, and project rules let you say what is not to be questioned ("do not ask how high they can leap").

## Formats

| | In | Out |
| --- | --- | --- |
| Manuscript | Word, plain text, Markdown | — |
| Book | — | Word, plain text, Markdown, EPUB |
| Screenplay | — | Word, plain text |
| Outline, cards, whole project | — | Markdown |
| Whole project | project file | project file |

The interface is in English and Simplified Chinese, independent of the language you write in. Models: Anthropic, OpenAI and OpenAI-compatible providers, for text. Keys are stored encrypted on your machine.

## The personal edition and the web edition

**This repository is the personal edition.** It is released under the AGPL, and nothing in its code is locked behind a payment.

**An official web edition is planned**, for writers who would rather not install anything or manage a model key. It will contain the writing features of the personal edition, and add what the personal edition does not have: accounts and teams, review of your text by several AI reviewers, automatic checking of a story against its own facts, an AI crew that acts scenes out, learning your style, translation, advanced screenplay work, and storyboard, images, comics, audio and video. Those are built outside this repository and are not open source. A project file moves between the two editions in both directions. The same additions are also planned under a commercial licence, for an organisation that wants to run them on its own server.

The personal edition will mention the web edition on one page and nowhere else. It will not show disabled buttons or interrupt your writing.

## Where it comes from

Inkstage began with a wuxia novel set in China's Northern and Southern Dynasties that got stuck halfway. To finish it, its author started building this tool. We believe the best test of a writing tool is finishing a real work with it, and that is how Inkstage is being made.

## Contributing

Open an issue to share an idea, a workflow you wish existed, or a genre that needs special care.

If you want to read or work on the code: [`AGENTS.md`](AGENTS.md) holds the rules every change follows, [`docs/workflow.md`](docs/workflow.md) how work is designed, reviewed and merged, [`docs/design/`](docs/design/) the designs (start with [`personal-edition.md`](docs/design/personal-edition.md)), and [`docs/tasks/`](docs/tasks/) the tasks done and planned.

Before an outside contribution is merged, its author will be asked to sign a contributor license agreement: you keep the copyright to your work and grant the project the right to license it under other terms as well. The agreement text will be published with the contribution guidelines.

## License

[GNU Affero General Public License v3.0](LICENSE). You are free to use, modify and run Inkstage. If you offer a modified version as a network service, you must make your changes available under the same license.
