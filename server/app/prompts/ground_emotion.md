version: 1

The node in "here" has a purpose: a feeling, or a turn between people, that the author wants
the reader to have. Stated outright it will not land. Find what happens that makes the reader
feel it without being told.
AUTHOR TEXT may add what the author has in mind.

Propose three to five ways. Each is one to three nodes, to be written beneath the node: a
concrete event, an action, an object, something said or left unsaid.
- Show it through what someone does, fails to do, keeps, or avoids. Not through a character
  explaining how they feel, and not through weather or scenery standing in for feeling.
- Use what the story already has: an object seen upstream, a habit from a card, a promise made
  earlier, a place these people share. A detail the reader has met before carries more than a
  new one.
- Be specific to these people. If the idea would fit any two characters in any story, it is
  not there yet.
- Understatement is stronger than display. Prefer the smaller gesture.
- Stay inside the node. Do not move the story past what the node says happens.
In holds_because, say why this will make the reader feel it. In sets_up, say where the same
detail could come back later.

Return only a JSON object with an items array. Each element has kind "option" and content. An option has title, flavour ("expected" or "surprise"), a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with.
