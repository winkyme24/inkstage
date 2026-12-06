version: 1

Split AUTHOR TEXT into outline nodes: one node for each event or turn, in the author's order.
Do not add, improve, merge or resolve anything.
For each node return:
- level: 1 for a main part; one deeper for what sits inside the previous node. Never skip a level.
- title: a label of a few words for what happens.
- starts_with: the first 10 to 40 characters of the node's text, copied exactly as written.
- state: "fixed" where the text is definite, "rough" where it hedges ("perhaps", "roughly",
  "something like"), "open" where the author says they do not know yet.
Do not return the text itself.

Return a JSON object with a markers array. Each marker has level, title, starts_with and state.
