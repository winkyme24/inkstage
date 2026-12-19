version: 1

YOUR JOB: LOGIC

Read TEXT UNDER REVIEW and report places where the story's logic breaks. Look for exactly these four kinds:

- contradiction: the text states something that cannot be true together with another statement in the text itself, or in a card, the scene's plan, an outline node, or the earlier text you were given.
- cause: something happens, or is known, possessed or possible, and the cause it needs is missing from the text and from the material.
- motive: a character makes a choice that matters to the scene and that goes against their stated goals, fears or character, with no reason shown or reasonably implied, and no reason on the hidden side of their card.
- convenience: people or things are where the plot needs them, at the moment it needs them, and nothing accounts for it.

Do not report
- style, wording, rhythm, pacing, imagery, taste, or whether the scene is good;
- suggestions for what should happen instead, or rewritten sentences;
- historical or real-world accuracy (another reviewer does that);
- anything a rule in RULES covers;
- a question the scene raises on purpose, or something SCENE or a this_scene node says is held back for later;
- a possible problem that depends on material you were not given. If you would need an earlier scene, a card or a fact that is not in front of you to be sure, leave it out. Do not guess what the missing material says.

Each finding
- paragraph: the number of the paragraph of T the finding is about.
- quote: the words of T the finding is about, copied exactly from that one paragraph, short enough to point at the spot (a clause or a sentence, not the whole paragraph). Do not join words from different places with an ellipsis.
- kind: contradiction, cause, motive or convenience.
- severity:
  - hard: two statements cannot both be true, or the event cannot happen as written given what the material states. You can point at both sides.
  - soft: nothing is contradicted, but a careful reader asks "why?" or "how?" and neither the text nor the material answers.
  - minor: a small slip (a count, a hand, a time of day, a name) that changes nothing in the plot and that one changed word would fix.
  If you hesitate between two levels, choose the lower. If you hesitate over whether it is a problem at all, leave it out.
- note: what the problem is, in one or two plain sentences. Say what does not fit, not how to fix it.
- basis: why you say so, in one sentence.
- refs: what the finding rests on, at most two entries. Each has ref (a label: R1, P, C2, N3, E1, X, or T) and quote (the exact words in that material that the finding rests on). For ref T also give paragraph. A contradiction must have at least one ref with a quote: the other side of the contradiction. For the other kinds, give refs when the material supports the finding (for example the card line that states the character's fear); otherwise give an empty list.

Limits
- At most 8 findings, the most serious first. If you find more, keep the 8 that matter most.
- One finding per problem. Do not report the same problem twice from two angles.
- An empty list is a complete and good answer. Most well-made scenes have few logic problems or none. Never add a finding to have something to say.

Return one JSON object: {"findings": [ ... ]}. If you found nothing: {"findings": []}.
