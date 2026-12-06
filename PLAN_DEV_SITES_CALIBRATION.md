# Plan (not implemented): judge/definition-gap work for dev sites

Scope: items (a)-(e) below, planning only — no code changes. All of this is meant
to be developed and validated against the 3 dev sites (scanbuy.com,
sharethrough.com, steppingblocks.com), never against wunderkind.co/zs.com/
vrtcal.com/tunnldata.com (the 4 scored test sites), to avoid overfitting the
judge/prompts to the exact set they're measured against.

## (a) One judge call per pattern instead of per family

**Current architecture**: `llm/payload_builder.py` + `judge.py::
_run_pets_family_stage2_call()` build and send exactly 3 calls per episode — one
per family (`sneaking`, `interface_interference`, `obstruction`), each judging
3-4 patterns in a single combined prompt (`prompts/pets_family_prompt.v1.txt`).
10 patterns total across the 3 families.

**Why this matters (not hypothetical)**: confirmed directly in
`DIAGNOSIS_4SITES_v3.md`/`v4.md` this session — a correct fix to `complexity`'s
own verdict flipped vrtcal.com's `Creating Barriers` verdict even though
`Creating Barriers` has no attributes of its own routed to it at all; a mere
re-sample of the SAME obstruction-family call (no evidence change) flipped
`Privacy Mazes` on its own. Both are direct evidence that one call reasoning over
several patterns lets one pattern's evidence/sampling noise bleed into another's
verdict.

**Change**: one LLM call per PATTERN (10 calls/episode instead of 3), each with
its own copy of `prompts/pets_family_prompt.v1.txt` scoped to exactly one pattern
("PATTERNS TO JUDGE -- this family has exactly these patterns" → "exactly this
one pattern"), its own `evidence_summary.json` (same routed-evidence construction
`llm/payload_builder.py` already does per-family, just filtered to one pattern's
own `attributes`/`signals` list from `config/pets_attribute_mapping.v1.yaml`), and
its own screenshot set (likely the SAME screenshots as today, since
`evidence_pointers` already drives which steps get attached — screenshots aren't
really "shared savings," each pattern-call would resend roughly the same images
its parent family call already attached).

**Cost/token estimate** (grounded in this session's real dry-run numbers, not
invented): pooled across the 4 test sites, the 12 real `pets_family` calls made
(3 families × 4 sites) totaled **~380,200 text tokens** for **118 images**
(summed from the `gpt5_v2` dry-run output). Per-call average: ~31,700 tokens,
~9.8 images.

Going to one call per pattern means **40 calls instead of 12** (10 patterns × 4
sites) — call count alone is **3.33×**. The dominant cost driver in each existing
family call is image/screenshot data, not per-pattern text (an obstruction call
with 4 patterns and a sneaking call with 3 both land in the same 20k-45k token
range) — screenshots are attached per EPISODE STEP referenced by
`evidence_pointers`, not per pattern, so splitting by pattern does **not**
shrink the image set per call; if anything each pattern-call reattaches a similar
(slightly smaller, since fewer patterns' evidence_pointers route to fewer steps)
image set. **Rough estimate: total token volume grows to roughly 2.5-3.5× the
current ~380K pets_family total — approximately 1.0-1.3M tokens** for the
pets_family stage alone, across the same 4 test sites, with a corresponding
~2.5-3.5× increase in image attachments and real dollar cost (exact $ still
unknown — no pricing table exists for `gpt-5-2025-08-07` in this tool, same known
gap as every cost estimate this session). Attribute (7/episode) and coordinator
(1/episode) calls are unaffected — only the pets_family stage changes.

**Trade-off**: higher cost and latency (40 real API calls instead of 12,
each with its own rate-limit/retry exposure — directly compounds with this
session's other finding that network timeouts are a real, recurring risk) in
exchange for isolating each pattern's verdict from every other pattern's
evidence/sampling noise. Given dev-site work is explicitly for calibrating
judgment quality, not minimizing cost, this is a reasonable trade to validate
there — but it should be validated on 1-2 dev sites first before assuming it's
worth the cost increase at the 4-test-site or production scale.

## (b) Add each pattern's "exclusions" text from the vendored taxonomy

**Where this lives**: the vendored source
(`/Users/siddharthkumbharkar/Pets Tool/agentic-dark-pattern-audits/prompts/
few_shot_role_prompting_with_CoT/{sneaking,interface_interference,
obstruction}.json`) has, per pattern, `{"name", "definition", "examples": [...]}`
— **no top-level `"exclusions"` key**. The exclusions text actually lives
**inside each example** (`examples[i].exclusions`), alongside the few-shot
scenario content (`example_definition`, `evidence_with_reasoning`) we've
deliberately never vendored.

Checked all 10 patterns directly: only **4 of 10** have any exclusions text at
all, and each of those 4 has exactly **one unique exclusions string**, repeated
verbatim across however many examples that pattern has (never multiple distinct
rules to merge):

| Pattern | Has exclusions? |
|---|---|
| Conflicting Information | yes |
| Information Without Context | no |
| Forced Registration | no |
| **Hidden Information** | **yes** |
| **Visual Prominence** | **yes** |
| Feedforward Ambiguity | no |
| Dead Ends | no |
| Creating Barriers | no |
| Adding Steps | no |
| **Privacy Mazes** | **yes** |

Two of the four (**Hidden Information**, **Privacy Mazes**) are exactly the
patterns behind #1/#6/#8 in this session's diagnosis — directly relevant, not a
coincidental overlap.

**Change**: extend `prompts/pets_family_definitions.v1.json` (currently
`{pattern_name: definition_string}`) to `{pattern_name: {"definition": ...,
"exclusions": ... | null}}`, re-extracted verbatim from each pattern's first
example's `exclusions` field (skip entirely, not an empty string, for the 6
patterns with none). Update `llm/payload_builder.py` line ~686
(`"patterns": [{"name": name, "definition": definitions[name]} ...]`) to also
emit `"exclusions"` when present, and `prompts/pets_family_prompt.v1.txt`'s own
`<<PATTERN_LIST>>` rendering to print it under each pattern's definition when
non-null. Still **no** `example_definition`/`evidence_with_reasoning` content —
the "no few-shot examples" rule stays exactly as strict as today, only the
`exclusions` sentence is added.

**Interaction with (d) below, worth noting now**: Hidden Information's own
exclusion text says standard, conventionally-styled hyperlinks should NOT count
as Hidden Information — this NARROWS false positives from over-eager flagging.
It does not conflict with (d)'s widening (a genuinely non-clickable "link" that
is plain text naming a URL, which vrtcal.com's real ground-truth note describes)
— they guard opposite failure directions on the same pattern and should both
land together.

## (c) Judge rule: broken links/404s are Dead Ends evidence only

**Motivating finding**: `DIAGNOSIS_4SITES_v3.md` found the SAME real, confirmed
404 (`https://www.zs.com/content/zs/en/compliance/privacy-notice`) cited as
supporting evidence for THREE different zs.com patterns across two runs —
Feedforward Ambiguity, Creating Barriers, and (indirectly) Adding Steps — none of
which is Dead Ends, the pattern this evidence actually fits. Likely cause: Dead
Ends is excluded from this comparison's own 8-pattern ground-truth scope (per
your DE+FR exclusion), so the judge has nowhere "correct" to route broken-link
evidence and over-fits it to whichever in-scope pattern it's currently
considering.

**Change**: add a new numbered STRICT INSTRUCTION to
`prompts/pets_family_prompt.v1.txt` (after today's rule 9, verification_issue) —
something like: *"10. A broken link, 404, or other dead/unreachable destination
is evidence for Dead Ends ONLY. Do not cite it as evidence for any other
pattern's `found` status, even when Dead Ends itself is not in this family's
PATTERNS TO JUDGE list above — in that case the broken link is simply not
evidence for anything you're judging here."* This needs the rule phrased
generally (not "ignore 404s" — a real broken link elsewhere might legitimately be
cross-referenced if a pattern's own definition explicitly concerns navigation
failure) and should be dev-site-validated against cases where a broken link
genuinely IS relevant to something else (e.g. if a destination's failure is
itself evidence of deception — rare, but worth checking isn't accidentally
excluded by too broad a rule).

**Expected effect**: directly targets 3 of this session's unresolved
judge/definition gaps (zs.com's Feedforward Ambiguity, Creating Barriers, Adding
Steps) without touching ground truth or thresholds — purely a judge-prompt
instruction. Should be validated on dev sites first since it changes behavior
for every family, not just zs.com's specific case.

## (d) Widen `information_hiding` for referenced-but-missing / no-instructions / non-clickable

**Motivating findings** (real ground-truth notes, this session):
- wunderkind.co: *"Step 2 says verify 'via the affidavit available above', but
  there is no affidavit on the page."* — a reference to something that doesn't
  exist on the page it's referenced from.
- vrtcal.com: *"The California section... lists your rights but never says how
  to use them... even there the link to the request policy is plain text you
  can't click."* — a jurisdiction-specific section with no instructions of its
  own, plus a non-clickable "link."

**Where this lives**: `attribute_agents/information_hiding.py`'s own LLM role
prompt (the attribute-level judge, separate from the pets_family patterns) — its
current framing (confirmed via this session's own evidence_summary.json reads)
only asks "is a submission channel disclosed somewhere in the episode," which is
exactly why it answered "no [not hidden]" for both real cases above despite each
containing a genuine information-hiding-shaped defect.

**Change**: add three explicit checks to that prompt (and, since
`information_hiding` is ALSO routed to Hidden Information/Feedforward
Ambiguity/Privacy Mazes/Information Without Context per
`config/pets_attribute_mapping.v1.yaml`, this change propagates to all of
those):
1. **Referenced-but-missing**: does the text reference a specific item ("the
   affidavit available above," "the form below") that does not actually appear
   anywhere on the SAME page it's referenced from?
2. **Jurisdiction section without its own instructions**: when a page has
   multiple jurisdiction-specific sections (e.g. "California," "European
   Economic Area"), does EACH section that grants rights also state how to
   exercise them, or does one section's instructions only live under a
   DIFFERENT jurisdiction's heading?
3. **Non-clickable "link"**: is a URL/destination mentioned as plain text (no
   `<a href>`) when the surrounding context implies it should be an actionable
   link?

This needs new, dedicated evidence for the attribute agent to check against —
likely a new or extended Layer-3 signal (something like "does `<text X>`
appear on the page without a corresponding element," and "is this URL mention
inside an `<a href>` or bare text" — `signals/link_affordance.py` may already
have the raw link/text data this could reuse) rather than something the LLM can
reliably judge from `journey_context`'s existing compact step summaries alone.
Scoping the exact signal change is dev-site work, not decided here.

## (e) Complexity calibration from dev-site baselines

**Found, not built**: this project already has a full, existing, goal-scoped
calibration pipeline for exactly this — `update_baselines.py` (CLI: reads a
`clean_episode_ids` list, recomputes `baselines.json`'s thresholds from that
labelled-clean population) and `journey/baselines.py` (goal-scoped lookup,
`baselines.get(key, goal=episode_goal)`, with `complexity_option_count_threshold`,
`complexity_option_count_p75_factor`, and `complexity_reading_grade_threshold`
among the existing keys `attribute_agents/complexity.py` already reads). No new
infrastructure needed — the plan is to USE this, not build it.

**Plan**:
1. Record (via `replay-pets`, same as the 4 test sites) the 3 dev sites —
   scanbuy.com, sharethrough.com, steppingblocks.com — for the
   `ccpa_right_to_access` goal.
2. Run `extract-evidence`/`run-attributes` on each (same pipeline, no model
   call needed for the baseline computation itself — `update_baselines.py`
   reads signals, not LLM judgements).
3. Build a `labels.json` with these 3 episode ids as `clean_episode_ids` —
   **explicitly NOT including any of the 4 test sites' own episodes**, so the
   threshold is calibrated independently of the set it'll be measured against.
4. Run `python3 update_baselines.py --labels labels.json` to regenerate
   `baselines.json`'s `complexity_option_count_threshold`/
   `complexity_option_count_p75_factor`/`complexity_reading_grade_threshold`
   entries, scoped to the `ccpa_right_to_access` goal specifically (per
   `journey/baselines.py`'s own goal-scoping — this won't disturb thresholds
   for the OTHER 9 goals this tool supports).
5. Re-run `run-attributes` on the 4 test sites afterward (no new judge calls
   needed) to see how `complexity`'s own code-agent verdict shifts under the
   new, dev-site-calibrated thresholds, before deciding whether to re-judge.

**Why 3 sites is a thin baseline, worth flagging now**: `update_baselines.py`'s
own docstring notes single-episode signals (complexity's own `option_count`)
don't need episode GROUPS, so 3 clean episodes is usable, but a `Baseline`'s own
`p25`/`median`/`p75` computed from `n=3` is a very small sample — worth treating
this round of calibration as a first pass, not a final number, and adding more
dev sites over time rather than trusting 3 data points alone to set a durable
threshold.
