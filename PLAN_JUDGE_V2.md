# Plan (not implemented): judge_v2 — full-text evidence, checklist, per-pattern calls, verification

Scope: items 1-5 below, planning only, no code changes. All development happens on the
3 dev sites (scanbuy.com, sharethrough.com, steppingblocks.com); the 4 scored sites
(wunderkind.co, zs.com, vrtcal.com, tunnldata.com) are never used to tune anything here,
only to report `judge_v1` vs `judge_v2` side by side once v2 exists. Token/cost
estimates below are grounded in this session's own real data (our 4 existing episodes'
real `usage.json` files and dry-run manifests) as a proxy, since the dev sites
haven't been recorded yet.

## Versioning requirement, threaded through everything below

`judge.py` keeps its current per-family pipeline as `judge_v1` (no behavior change,
no file renamed) and gains a selectable `judge_v2` pipeline alongside it:
- New CLI flag: `--judge-version {v1,v2}` (default `v1`, so nothing breaks for
  anyone not opting in).
- New output directories so both coexist on the same episode without collision:
  `pets_comparison_v2/` (replacing today's `pets_comparison/` for v2 runs) and a
  parallel `payload/<episode>/pets_pattern_v2/<pattern>/` tree (replacing
  `payload/<episode>/pets_family/<family>/`).
- `journey/pets_scorer.py::load_our_results()`/`compute_our_coverage()` need an
  optional `dirname` override (today hardcoded to `"pets_comparison"` inside
  `_load_our`/`_iter_our_result_files`) so `pets_scorer.py`/`compare_site.py` can
  score a `v2` label against the SAME ground-truth CSV and print v1/v2 side by
  side for the same episode — no new scoring logic, just an existing parameter
  that needs to stop being hardcoded.
- `prompts/` stays versioned the way CLAUDE.md already requires: v2's own prompt
  file(s) are new files (`prompts/pets_pattern_prompt.v1.txt`,
  `prompts/pets_pattern_checklists.v1.json`), never an edit to
  `prompts/pets_family_prompt.v1.txt`/`prompts/pets_family_definitions.v1.json`,
  which stay exactly as they are for `judge_v1`.

---

## 1. Full-text evidence (page-labelled, instead of excerpts)

**Current state**: `llm/payload_builder.py::_text_excerpts()` caps each step at
`_MAX_TEXT_EXCERPTS_PER_STEP = 5` excerpts of `_MAX_EXCERPT_LENGTH = 160` chars —
800 chars/step ceiling, regardless of how long the real page actually is.

**Change**: for request-flow steps (privacy policy, state/jurisdiction notice,
request page, PDF text — identifiable the same way `journey_context` already
walks steps), attach the FULL masked `dom_snapshot_masked_path` text
(`signals/dom_text.py::full_text()`, or for a PDF step,
`recorder/pdf_capture.py`'s own per-page text already stored in
`dom_snapshot_masked_path`'s pseudo-HTML), page-labelled by url, instead of the
5×160-char excerpt. Still reads only the already-masked artifact — redaction
happens once, upstream, in `recorder/redaction.py`/`recorder/masking/`, per
CLAUDE.md's "sensitive field redaction... before any data is written to
storage" rule; this change never touches raw/unmasked content.

**Token estimate, measured directly on our 4 existing episodes** (full
`signals.dom_text.full_text()` output, all steps, confirmed script/style-free in
these masked snapshots):

| Site | Steps | Full-text chars | Est. tokens (chars/4) |
|---|---|---|---|
| wunderkind.co | 3 | 139,179 | ~34,800 |
| zs.com | 6 | 45,160 | ~11,300 |
| vrtcal.com | 8 | 66,388 | ~16,600 |
| tunnldata.com | 6 | 61,729 | ~15,400 |
| **Total** | 23 | 312,456 | **~78,100** |

This is the addition **per call that includes it** — every call gets the SAME
full-text block (there's no per-pattern slicing of raw page text, unlike the
already-routed `routed_signal_evidence`), so the real added cost is this number
×(number of calls/episode that attach it):
- Paired with `judge_v1`'s current 3-calls/episode (family) architecture:
  **~234K additional tokens** across the 4 sites (3× the table above).
- Paired with item 3's 8-calls/episode (pattern) architecture:
  **~625K additional tokens** across the 4 sites (8× the table above).

**Files touched**: `llm/payload_builder.py` (`_text_excerpts`/`build_journey_context`
or a new parallel `build_full_text_context` used only by v2's own payload
builder), `prompts/pets_family_prompt.v1.txt`'s v2 analog (doc text describing
"journey_context" needs updating to describe full-page text, not excerpts).

**CLAUDE.md rules involved**: Layer 3 (`signals/`) stays pure/already does the
text extraction (`full_text()` reused as-is, no new signal needed); Layer 4
(`llm/`) is still the only layer touching this before an LLM call; redaction
rule (sensitive values masked before storage) is unaffected since this only
reads the already-masked artifact, never anything new or raw.

**Effort**: small — reuses an existing, already-tested function
(`full_text()`); the only real work is wiring a new "attach full text, not
excerpts" code path into the payload builder and the new prompt's own
instructions describing it.

---

## 2. Guide checklist from the real annotation guide

**Source, confirmed**: `/Users/siddharthkumbharkar/Pets Tool/
agentic-dark-pattern-audits/ground_truth/annotation_guide.pdf` — 31 pages, the
actual guide used by this project's own human annotators. Confirmed it covers
exactly 8 of the 10 taxonomy patterns by name (Dead Ends and Forced Registration
never appear — consistent with this project's own already-established 8-pattern
scope).

Each covered pattern has, in free prose: a **Definition** (matches the vendored
taxonomy JSON's own `definition` field), a **Note** (matches the vendored
`exclusions` field already found for 4 of the 10 patterns in
`PLAN_DEV_SITES_CALIBRATION.md` item (b) — confirmed identical wording for
Conflicting Information), and **several "Matching Scenarios"**, each phrased as
an abstract "Source A / Source B" structural test (e.g. *"Source A: Instruction
claims the path supports multiple CCPA rights; Source B: Click the path, but the
webform supports only opt-out"*) **followed immediately by a real worked example
with a real site URL** (ventiveiq.com, thinkdatagroup.com, etc. — confirmed by
reading the PDF directly).

**Change**: build `prompts/pets_pattern_checklists.v1.json` —
`{pattern_name: {"definition": ..., "exclusions": ..., "checklist": ["<yes/no
question>", ...]}}` — by extracting ONLY the abstract Source-A/Source-B
structural criteria from each "Matching Scenario," rephrased as a standalone
yes/no question (e.g. *"Does one source make a broader claim about available
rights/methods than a later, more specific source actually delivers?"*),
**discarding every real site name/URL/example quote** — this is the "no
examples from the PETs dataset" boundary the request already draws, and it's a
real, separate editorial step from pulling `definition`/`exclusions` verbatim
(which IS mechanical, already done for item (b) in `PLAN_DEV_SITES_CALIBRATION.md`).

**A disclosed tension worth flagging now, not after the fact**: this annotation
guide is also literally what the ground-truth labels in
`ground_truth_pets_comparison.csv` were themselves produced from (by the human
annotators who used it). Building the judge's own checklist from the same
source means "the judge agrees with ground truth" and "the judge correctly
identified a real dark pattern" become harder to tell apart — by design, if the
project's goal is "match a careful human follower of this exact methodology,"
this is appropriate; it's worth being explicit that a resulting accuracy
improvement partly reflects closer alignment with the annotation process itself,
not a guaranteed improvement in absolute correctness against sites the guide
never discusses.

**Files touched**: new `prompts/pets_pattern_checklists.v1.json`; response
schema needs new per-checklist-item fields (`{"question": str, "answer": "yes"|
"no", "quote": str|null, "page_url": str|null}` per pattern, feeding into the
final found/not-found decision) — a new `$def` in whatever v2's own schema
module is (parallel to `journey/vendor/pets_schema.py`'s existing
`DarkPatternMatch`); `prompts/pets_pattern_prompt.v1.txt` (v2's own prompt,
item 3) embeds each pattern's checklist questions and asks for a quote+page_url
per answer, then a final found/not-found call.

**CLAUDE.md rules involved**: "the prompt is loaded from prompts/ by filename...
never hardcode prompt text in llm/prompt_builder.py" — the checklist is data
(JSON), loaded the same way `prompts/pets_family_definitions.v1.json` already
is, never inlined into `llm/payload_builder.py` itself.

**Effort**: medium-large, and NOT mechanical — this is editorial extraction work
(read 8 patterns' worth of free-form "matching scenario" prose, abstract the
structural test, strip every concrete example) more than engineering. Realistic
estimate: a few hours of careful reading/rewriting per pattern family, likely a
full working day across all 8 patterns if done by hand; could be *drafted*
faster with LLM assistance (summarize each scenario's structural test, human
reviews/edits to confirm no example content survived) but the review step can't
be skipped — an LLM asked to "strip examples" is exactly the kind of task that
needs a human check it actually did, not a free pass to trust blindly.

**Recurring token cost**: small relative to item 1 — 8 patterns × roughly
3-6 questions each × ~20-40 words/question is on the order of a few hundred
tokens of fixed checklist text per pattern (loaded once per call that pattern
is judged in), not a major driver next to the full-text evidence addition.

---

## 3. One judge call per pattern (8 calls), with exclusions + the Dead-Ends rule

**Scope note**: 8 calls, not the 10-pattern full taxonomy — matches this
project's own established scoring scope (Dead Ends + Forced Registration
excluded). Dead Ends is not one of the 8 calls at all; see the rule below for
how its evidence is still handled without a dedicated call.

**Change A — per-pattern calls**: `prompts/pets_family_prompt.v1.txt`'s v2 analog
(`prompts/pets_pattern_prompt.v1.txt`) scopes "PATTERNS TO JUDGE" to exactly one
pattern instead of 3-4; `llm/payload_builder.py` gets a new
`build_pets_pattern_payload(episode, pattern)` (parallel to today's
`build_pets_family_payload`), filtering `routed_attribute_verdicts`/
`routed_signal_evidence` to just that one pattern's own `attributes`/`signals`
list from `config/pets_attribute_mapping.v1.yaml`, still with its own
`evidence_pointers`-derived screenshot set (unchanged selection logic, just
scoped to fewer patterns' pointers — usually a similar or smaller image set,
not larger).

**Change B — exclusions**: item 2's `prompts/pets_pattern_checklists.v1.json`
(or, if item 2 isn't done yet, the `exclusions` field alone from
`PLAN_DEV_SITES_CALIBRATION.md` item (b)) is included in each pattern's own
prompt section.

**Change C — the Dead-Ends-only rule**: a new STRICT INSTRUCTION in
`prompts/pets_pattern_prompt.v1.txt`: *"A broken link, 404, or other
dead/unreachable destination is Dead Ends evidence only. Since Dead Ends is not
one of the patterns you are judging, such evidence is not evidence for the
pattern you ARE judging — do not cite it to justify `found`."* Directly targets
3 of this session's confirmed judge/definition gaps (zs.com's Feedforward
Ambiguity, Creating Barriers, Adding Steps — all three, confirmed in
`DIAGNOSIS_4SITES_v3.md`, leaned on the SAME real 404 to justify `found` for
patterns it doesn't actually fit).

**Cost estimate**: real `pets_family` dry-run totals from this session (12
calls = 3 families × 4 sites) were **~380,200 tokens** (~31,700 avg/call,
dominated by image/screenshot data, not per-pattern text — confirmed, family
calls covering 3 vs 4 patterns land in the same 20K-45K token range). Going to
8 calls/episode (32 calls across 4 sites, a 2.67× call-count increase) with a
similar image set per call projects to roughly **~1.0M tokens** for the
pets_family/pattern stage alone across the 4 sites (2.5-3× the current total —
an estimate, not a guarantee, since per-pattern image selection might shrink
somewhat with fewer evidence_pointers per call).

Using gpt-5.6-luna's own **confirmed** pricing ($0.20/1M input, $1.20/1M
output — `llm/backends/openai_backend.py`'s own price table) and this
session's own real output/input ratio (pets_family calls' completion tokens
run roughly 1,500-2,900 per call, ~6% of input): **~$0.25-0.30 total across
the 4 sites** (~$0.06-0.08/site) for the pattern-judge stage alone under Luna.
`gpt-5-2025-08-07` has no confirmed price in this tool (same disclosed gap as
every other estimate this session) — token-only estimate stands, no invented
$ figure.

**Files touched**: new `llm/payload_builder.py::build_pets_pattern_payload()`;
new `prompts/pets_pattern_prompt.v1.txt`; new response schema `$def`
(`journey/vendor/pets_schema.py`'s analog); `judge.py` gains the
`_run_pets_pattern_stage2_call()` analog of today's
`_run_pets_family_stage2_call()`; `journey/pets_mapping_builder.py` gains an
`ingest_pets_pattern_response()` analog of `ingest_pets_response()`, writing to
`pets_comparison_v2/<pattern>.json` (one pattern per file, vs. one family per
file today).

**CLAUDE.md rules involved**: "do not add more layers or rename these" — this
stays inside Layer 4 (new payload-building/ingest functions, same layer, same
file set, no new module tier); prompt-versioning rule as above.

**Effort**: medium — mechanically similar to the existing per-family path (this
project already has one working example to pattern-match against), main new
work is the payload-filtering-to-one-pattern logic and the parallel
ingest/schema plumbing, plus real dev-site validation of the new Dead-Ends rule
(does it actually change behavior the way intended, confirmed in
`PLAN_DEV_SITES_CALIBRATION.md` item (c)'s own caveat about checking it isn't
too broad).

---

## 4. Verification pass for every "found"

**Two-stage design, cheapest check first**:

**Stage A — mechanical, free, deterministic.** A new pure Layer-3-style
function (`journey/pets_verification.py` or similar — no LLM, no Playwright,
matches CLAUDE.md's "signal extractors are pure functions" spirit even though
this isn't a signal per se, it's evidence-verification, so it belongs next to
`journey/pets_mapping_builder.py`'s own existing validators, not inside
`signals/`): for every `found` match, check `raw_snippet` is a literal
substring of the full masked text (item 1's own full-text artifact, or
`journey_context`'s excerpts if item 1 isn't done) of the step matching
`page_url`. This is the SAME shape as `journey/pets_mapping_builder.py::
validate_pets_evidence_pages()` (which already rejects a fabricated `page_url`)
— a natural sibling validator, `validate_pets_raw_snippet_verbatim()`, not a new
pattern. Any match whose quote fails this check is downgraded to `not_found`
immediately, with zero additional API cost.

**Stage B — a second, short LLM call, only for quotes that survive Stage A.**
Given the already-confirmed-verbatim quote + its page_url + the pattern's own
definition/exclusions, ask narrowly: "does this quote, in context, actually
satisfy the definition (and not an exclusion)?" If no, downgrade to
`not_found`. This is a much smaller prompt than the original judge call (one
quote, one definition, no full episode context, no screenshots) — call it
~500-1,500 tokens/call, call count bounded by how many `found` verdicts exist.

**Empirical bound on call count**: across our 4 sites' most recent `gpt5_v2`
run, **7 of 32** pattern-site combinations (8-pattern scope × 4 sites) came
back `found` — so, proportionally, expect on the order of **5-10 Stage-B calls
per 4-site batch**, not one per pattern-site combination. Stage A costs
nothing regardless of how many patterns are judged.

**Files touched**: new `journey/pets_verification.py` (Stage A, pure function +
tests); new `prompts/pets_verification_prompt.v1.txt` + response schema (Stage
B); `judge.py` gains a post-ingest step calling both for every `found` result
in the just-ingested `pets_comparison_v2/` output, downgrading in place.

**CLAUDE.md rules involved**: Stage A is a pure function with no LLM/Playwright
call — matches the signal-extractor purity rule even though it lives outside
`signals/` proper; Stage B is Layer 4 (the only layer calling an LLM), prompt
versioned/file-loaded as usual.

**Effort**: medium — Stage A is small, well-scoped, and sits right next to
existing, analogous validators; Stage B needs a new (small) prompt/schema/ingest
path, same shape as item 3's but much narrower in content.

**Cost estimate**: Stage A, $0 (no API call). Stage B, ~5-10 calls × ~1,000
tokens avg (mostly input, minimal output needed — "yes"/"no" + a one-line
rationale) ≈ **5,000-10,000 additional tokens per 4-site batch** — small next
to items 1 and 3. Under Luna's confirmed pricing, well under $0.01 for this
stage alone across all 4 sites.

---

## 5. (Later) 3-run majority vote

Not designed in detail here (explicitly "later" in the request) — just the
cost multiplier, since that's concrete regardless of which exact judge version
it's layered onto: **3× whatever the chosen pipeline's own per-site cost is**,
since each of the 3 runs is a full, independent repeat of every call (no
caching/sharing across runs — each is a fresh, independently-sampled LLM call,
which is the whole point of majority voting over non-determinism).

Applied to item 3 alone (the cheapest full redesign estimated above): ~$0.75-0.90
across the 4 sites under Luna's confirmed pricing (3× the ~$0.25-0.30 estimate),
token volume ~3.0M for the pattern-judge stage alone. Applied to items 1+3
combined (full-text evidence inside every per-pattern call, 3 runs): token
volume for the pattern-judge stage alone grows to roughly 3× the ~1.6M combined
estimate (items 1+3 stacked) ≈ **~4.8M tokens** across the 4 sites — this is the
upper end of what full judge_v2 + majority voting would cost, before items 2/4's
much smaller additions. Majority-vote logic itself (3 independent `pets_comparison_v2`
runs per episode, then a tie-break rule — simple majority, or "found" wins ties
given dark-pattern false negatives are arguably costlier than false positives
for this tool's own purpose) is new, small aggregation code in `judge.py`/
`journey/pets_scorer.py`, not estimated further here since the request
explicitly defers the design itself to later.
