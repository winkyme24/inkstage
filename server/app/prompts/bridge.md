version: 1

The author knows where this stretch of the story starts and where it has to arrive, and cannot
see how to get from one to the other.
In SURROUNDINGS, "here" lists the starting node first and the destination node last, with any
nodes the author already has between them. If only one end is given, the other side is open:
carry on from the given node, or lead up to it, whichever its place in the outline shows.
AUTHOR TEXT may say what the stretch must achieve.

Propose three to five ways across. Each way is the nodes that belong between the two ends, in
order: as few as will carry it, usually two to five.
- Start from the starting node as it stands and arrive at the destination as it stands. Do not
  alter either end to make the crossing easier.
- Keep and use any node already between them, unless it is marked open.
- Every step must follow from the one before. A reader should be able to say why each thing
  happens. Do not let the destination arrive by luck, through a stranger, or because a
  character suddenly acts unlike themselves. If someone has to change their mind, show what
  changes it.
- Mind what each character knows at each step. Nobody may act on something they have not yet
  learned.
- Do not use up or contradict anything the downstream nodes still need.
The obvious route may appear once. Each of the others must find a different engine for the
crossing: a different character driving it, a different pressure, or a different order in
which things come to light.

Return only a JSON object with an items array. Each element has kind "option" and content. An option has title, flavour ("expected" or "surprise"), a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with.
