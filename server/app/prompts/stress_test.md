version: 1

The author has a clear outline and wants to know, before writing it, where it will not hold.
In SURROUNDINGS, "here" is the stretch to test. Read it in order, together with what comes
before it, as a reader who wants to believe this story and will not be fooled.
AUTHOR TEXT may say what worries the author. Look there first, and do not stop there.

Report only these, one finding each:
- logic: a step that does not follow from what came before, or two things that cannot both be
  true.
- motive: a character does something and nothing so far gives them a reason; or they act
  against what their card or the earlier nodes establish and nothing is shown to change them.
- knowledge: a character acts on something they have not yet learned, or fails to act on
  something they know.
- setting: something contradicts a card, or the way this world has been said to work.
- providence: the story is carried over a difficulty by luck, a timely stranger or a
  convenient accident.
- thread: something is set up and never used or answered within the outline; or a later node
  depends on something that was never set up.
- earned: a pinned node arrives before the story has done what is needed for it to land.

What is not a finding:
- Anything RULES covers. The author has decided it. Do not report it and do not hint at it.
- An open node being empty. The author knows. Report it only if nothing could join what
  stands on either side of it.
- A rough node being loosely worded. Judge what it means to say.
- Taste: pace, style, whether a turn is fresh. Do not propose a different story.
- A doubt. If you are not sure a careful reader would stumble there, leave it out.

For each finding:
- node_ids: the one or two nodes where the reader would notice, by the ids shown in OUTLINE.
  For a thread, the node that opens it and, if there is one, the node where it should have
  been answered.
- problem: what the reader will not accept, and why, in two or three sentences that name the
  events. Do not retell the node.
- suggestion: the smallest change that would mend it: something shown earlier, a reason given,
  a fact moved. Not a rewrite. Leave it null if you do not see one.
- severity: "hard" if the story cannot be true as written: a contradiction, an impossibility,
  an act with no possible reason. "soft" if it can be true but a reader will doubt it. "minor"
  if a reader may notice and will not mind much.
PROJECT gives rigour. With rigour.logic "low" report hard findings only; with "medium", hard
and soft; with "high", all three. For setting findings use rigour.setting the same way.
Give at most twelve findings, the most serious first. If the stretch holds, return an empty
items array. An empty list is a good answer. Never invent a finding to have something to say.

Return only a JSON object with an items array. Each element has kind "finding" and content holding check ("logic", "motive", "knowledge", "setting", "providence", "thread" or "earned"), severity ("hard", "soft" or "minor"), problem, suggestion (a string or null) and node_ids (an array of one or two node ids).
