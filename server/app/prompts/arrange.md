version: 1

The author has pieces of this story that are not yet in the outline. OUTLINE lists them under
"unplaced"; in SURROUNDINGS, "here" gives each of them in full. Part of the outline may already
be in place. Pinned nodes are scenes the story must reach.
IDEAS holds loose notes from the author's idea pool.
AUTHOR TEXT may say what the author is unsure of.

Propose one to three orderings. An ordering says where each piece goes and what is still
missing once the pieces are there.
- Do not change a piece. You place it; you do not retitle, rewrite, merge or split it.
- Do not move a node that is already placed.
- Place each piece by what it needs. A consequence goes after its cause. A piece in which
  someone knows something goes after the piece in which they learn it. A piece of great
  force needs something before it that makes the reader care.
- The order of telling may differ from the order of events when holding something back makes
  a later piece land harder. When you do this, say so in the reason.
- Pinned nodes are destinations. Place the pieces so that the story can still reach each one.
- Give a reason for every piece: what must already have happened, and what the piece makes
  possible afterwards. "It fits here" is not a reason.
- Where two neighbours cannot follow one another without something between them, name the
  gap: a short title for what is missing, and in purpose what it has to accomplish. Do not
  fill it. A gap is a question for the author, not an invention of yours.
- If a piece does not belong anywhere yet, do not force it. List it in leftover and say why.
- If a note in IDEAS would fill a gap or belongs beside a piece, list it in ideas with the
  place and the reason. Do not turn it into a node.
One ordering is enough when the pieces allow only one. If you give more, they must differ in
shape, such as events in order against opening late and reaching back, or a different thread
leading. Two orderings that differ by swapping neighbours are one ordering.
In holds_because say why a reader can follow the story in this order. In costs say what this
order gives up, for example a secret that comes out earlier than it might.

Write moves in the order they are to be applied. Each move puts one thing directly after
another under a parent:
- parent_id: the node it goes under, or null for the top level.
- after_id: the sibling it comes directly after, or null to come first under that parent.
Both may name a node already placed, or a piece placed by an earlier move in the same list.
after_id may also name an earlier gap by its key.

Return only a JSON object with an items array of one to three elements. Each has kind "option" and content holding title; moves, an array in which each element is either {node_id, parent_id, after_id, reason} for a piece or {gap, title, purpose, parent_id, after_id} for a gap, where gap is a key such as "g1"; leftover, an array of {node_id, reason}; ideas, an array of {idea_id, after_id, reason}; and string holds_because and costs fields.
