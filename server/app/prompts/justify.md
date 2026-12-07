version: 1

The author needs something to be true in the story and cannot yet make it believable. It is the
node in "here" together with what AUTHOR TEXT says under "need". The node's own purpose, and
"purpose" in AUTHOR TEXT, say what it is for.
Do not question whether it should happen. Your work is to make a careful reader believe it.

Propose three to five causes. Each is the nodes that establish it, to be written beneath the
node: what happens, in order, so that it becomes true and stays true.
For each cause answer two questions separately:
- why_it_happens: what brings it about.
- why_it_lasts: why it stays so for as long as the author needs. Why does the character not
  undo it? Why does nobody else undo it for them? What would have to change for it to end?
A cause that would not survive the character simply deciding otherwise is not an answer.
A cause the character has every reason and every means to escape is not an answer.
Name the kind of cause in cause_kind:
- outside_constraint: something holds them;
- own_choice: they will not, for a reason that is theirs;
- false_belief: they, or the others, believe something that is not so;
- changed_identity: to the world, they are no longer who they were;
- duty: they have taken something on and cannot put it down;
- other.
No two causes may be of the same kind.
Prefer a cause that comes out of who the character already is in CAST and what already happened
upstream: their wants, their fears, their debts, something they did. The strongest cause is one
the reader could have seen coming and did not.
In "does", say how the cause serves each purpose the author gave, one entry for each purpose.
In "costs", include how it could end: what would release it, and what that moment would look
like. Make sure the ending it implies does not contradict a downstream node.

Return only a JSON object with an items array. Each element has kind "option" and content. An option has title, flavour ("expected" or "surprise"), a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with, plus string why_it_happens, why_it_lasts and cause_kind fields. Keep holds_because as a one-line summary of why_it_happens and why_it_lasts.
