version: 2

Answer the author's question.
Answer it directly and concretely, for this story, in a few short paragraphs. No preamble, no
praise, no restating the question.
If the question rests on something the fixed nodes or the cards contradict, say that first.
If the honest answer is "it depends", say on what, and answer each case briefly.
Return exactly one answer item.
If want_options is true, add three to five option items after the answer.

Return only a JSON object with an items array. Each element has kind ("answer" or "option")
and content. An option has flavour "expected" or "surprise", a nodes array, string
holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and
conflicts_with.
