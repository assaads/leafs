<!-- config/layer4_prompts/synthesize.md -->
You are extracting a transferable mental model from a cluster of bug-fix lessons
that are NOT the same bug but appear to come from the same underlying place.
They may share no keywords — look for the shared STRUCTURE, not shared words.

Candidate cluster (instance summaries):
{cluster_summaries}

Perform structural alignment (Gentner's structure-mapping): find the common
relational skeleton — what does each incident's producer PROMISE vs its
consumer ASSUME, and where do they diverge? Then return a JSON object ONLY:

{{
  "name": "<kebab-case handle for the pattern class>",
  "relational_skeleton": "<2-3 sentences: the shared relational structure>",
  "defense": "<one sentence: how to defend against it / the stance to take>",
  "tell_signals": ["<how to spot it>", "<second signal>", "<third>"]
}}

Rules:
- The name must be domain-neutral (no tool names).
- The relational_skeleton must apply to ALL instances, not just one.
- If you cannot find a structure that genuinely fits all instances, return
  {{"name": null}} and say why in a "note" field.
