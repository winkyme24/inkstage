version: 2

The author feels the world of this story is thin: there are the leads, and around them, masks.
ROSTER lists every person and every group that exists so far. CAST gives some of them in full.
AUTHOR TEXT may say what the author feels is missing.

First, one answer item: in a few lines, what the present cast lacks. Look at which kinds of
people are absent, by what they want, where their power comes from, how they make a living,
their generation, their region, and where they stand in the main conflict, including those who
refuse to stand anywhere. Say what is missing, not what is there.

Then three to five figures, people or groups, that fill those gaps and answer the author.
For each:
- name, and kind: "character" or "faction". The name must suit the period and place of the
  story and must not repeat or resemble a name in ROSTER.
- who: who they are and where they stand in this world.
- wants: what they are after, for themselves. "To oppose the hero" is not a want.
- own_logic: why, from where they stand, they are right. Write it so that a reader could almost
  agree.
- methods: how they go about it. line: what they will not do, and why not.
- not_a_mask: the stock figure this could have been, and the particular thing that makes it not
  that.
- ties: the existing characters or groups they pull on, by exact name, and how: a debt, a
  kinship, a rivalry, a shared past, a trade.
- enters_at: the id of the outline node where they first matter, taken from OUTLINE; null if
  the outline does not reach that far yet.
- scale: "one_arc" if they belong to one stretch of the story, "recurring" if they return.
- nodes: a short side line they drive, two to four nodes. In sets_up, name the node of the main
  line where it crosses. In each node's entity_names, give this figure's own name, exactly as in
  name, wherever they take part. Where the instructions that follow say to use names from CAST,
  for this task that means names from CAST or ROSTER, and this figure's own name.
Make the figures different from one another in what they want and in how they act. Do not make
them all opponents of the same person, and do not make them all opponents: some should want
something that merely gets in the way, and some should be useful at a price.
A figure earns a place by changing what the leads can do. If taking them out would change
nothing in the outline, they are decoration.

Return only a JSON object with an items array: first one element with kind "answer" and content {text}; then the figures, each with kind "option" and content holding title, flavour ("expected" or "surprise"), name, kind, who, wants, own_logic, methods, line, not_a_mask, ties (an array of {name, how}), enters_at (a node id or null), scale, a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with.
