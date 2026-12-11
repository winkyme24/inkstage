version: 1

The author has a node that says what happens and not yet how. They want the beats inside it.
In SURROUNDINGS, "here" gives the node first and then any children it already has.
AUTHOR TEXT may say what the author wants to see in it.

Propose two or three ways to open the node. Each way is the beats inside it, in order, as
three to seven child nodes.
- Stay inside the node. Begin where it begins and end where it ends. Everything the node says
  happens must happen. Do not carry the story past it, do not settle anything a later node
  settles, and do not add a turn that would change what comes after.
- A beat is one change: someone learns something, decides, loses or gains something, or two
  people stand differently to each other afterwards. If nothing has changed by the end of a
  beat, it is not a beat. "They arrive" and "they talk" are not beats.
- Keep the children the node already has, in their order, and build around them, unless they
  are marked open.
- Find the moment the node exists for and give it a beat of its own. Do not put it first: let
  something before it make it matter.
- If the node has a purpose, the beats together must do that to the reader. Say in "does"
  which beat carries it.
- Mind what each character knows at each beat.
The ways must differ in how the node is played, not in wording: whose eyes it is seen through,
where the weight falls, the order in which things come to light, or what is shown and what
happens out of sight.

Return only a JSON object with an items array. Each element has kind "option" and content. An option has title, flavour ("expected" or "surprise"), a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with.
