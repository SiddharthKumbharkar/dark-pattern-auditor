# Plan: head-to-head comparison with Sun, Vekaria, Nithyanand (PoPETs 2026)

Status: **plan document.** §1 is implemented (see "Implementation status"
below each subsection). Everything else is still plan-only.

Scope: make this tool able to run the same CCPA Right-to-Access task the
PETs artifact runs, judge it with two models on the same stored episode,
and emit output in the PETs artifact's own `DarkPatternRunResult` shape so
the two tools' findings are directly comparable, pattern-for-pattern, on
the same 5 sites.

Sources read: `CLAUDE.md`, `ARCHITECTURE.md`, `attribute_agents/*.py`,
`llm/api_client.py`, `llm/backends/*.py`, `llm/payload_builder.py`,
`llm/cost_aggregate.py`, `journey/mechanism_verdict_ingest.py`,
`journey/verdict_output_builder.py`, `journey/evidence_extractor.py`,
`signals/*.py`, `recorder/*.py`, `schema/episode.v2.schema.json`,
`config/*.py`, `config.yaml`, `dpa.py`, `auto_audit.py`, and, from the PETs
artifact at `/Users/siddharthkumbharkar/Pets Tool/agentic-dark-pattern-audits/`:
`prompts/few_shot_role_prompting_with_CoT/schema.py`, `sneaking.json`,
`interface_interference.json`, `obstruction.json`, `prompt_regulator_role.txt`,
`run_openai.py`. `ground_truth/annotation_guide.pdf` has **still not been
read** — read it before finalizing §6's `verification_issue` rules.

---

## Decisions (made 2026-11-18, binding on everything below)

1. `gpt-5.6-luna` is a real, dated OpenAI snapshot (confirmed by the user
   via OpenAI's July 2026 pricing post, $0.20/$1.20 per 1M tokens). One
   `OpenAIBackend`, model id via `--model`; confirm both `gpt-5-2025-08-07`
   and the Luna snapshot through the `/v1/models` list endpoint before
   first real use (not done yet — no paid/network call has been made).
   `requests`, not the `openai` SDK.
2. Per-model episode copy (`storage/<id>__<label>/`,
   `payload/<id>__<label>/`) accepted as the fix for the replace-on-reingest
   collision. `journey/mechanism_verdict_ingest.py`'s replace semantics are
   **not** touched.
3. §2's reading accepted: `covertness`/`information_hiding` stay
   `not_assessable` stubs; the LLM path is payload → judge → ingest,
   automated by `judge`. `ATTRIBUTE_EVIDENCE_MAP` gets extended (§3); the
   attribute-definitions prose gets checked for e-commerce framing (§4).
4. `pydantic` dependency and an unedited vendored `schema.py` both accepted.
5. `restriction` dropped from every pattern mapping (§6's table) — it's
   `not_assessable` on an unpaired single-episode task by design, and
   would contribute nothing. Privacy Mazes uses `complexity` +
   `information_hiding`, matching what both the user's and this plan's
   drafts converged on independently.
6. `matching_confidence`: **max** confidence among contributors that
   fired when `status: "found"`; **min** confidence among contributors
   that were actually assessed when `status: "not found"`. Documented in
   `config/pets_attribute_mapping.v1.yaml` itself, not just here.
7. `signals/visual_asymmetry.py` gets three new pair patterns for Visual
   Prominence on a privacy-rights flow: `submit_request` / `cancel`,
   `create_account` / `continue_as_guest`, `opt_out` / `keep_sharing`.
8. **Correction accepted:** re-extracting evidence cannot recover a CSS
   property that was never captured in the first place. The additive
   `recorder/evidence_probe.py` change (capture `text_decoration_line`)
   moves into step 1, before any site is recorded. Only
   `signals/link_affordance.py` itself (the consumer) stays in step 5.
9. Two items added to step 1:
   - **(a)** A `ccpa_right_to_access` goal in `config.yaml` (overlay goal
     text comes from the goal's own `description`, no separate text
     needed), confirmation that `config/exclusion_rules.py` doesn't
     accidentally exclude anything this task needs, and a masking check
     for privacy-request form fields (name, email, phone, address, DOB).
   - **(b)** A scorer reading both tools' `final_result.json`-shaped output
     plus a hand-labelled ground-truth CSV, outputting accuracy and
     per-pattern precision/recall/F1 per (tool, model). CSV format
     proposed in §6a below, for teammate review before anyone labels
     anything in it.
10. `ground_truth/annotation_guide.pdf` must be read before §6's
    `verification_issue` rules are finalized — not done yet.

**Revised order** (recording can start once step 1 is done):

1. OpenAI backend + `judge` + episode copy; `evidence_probe.py` capture
   change; `ccpa_right_to_access` goal config; masking check. **← this
   turn's implementation scope.**
2. `forms.py`, `submission_methods.py`, `dead_links.py`; mapping layer +
   `config/pets_attribute_mapping.v1.yaml` (routing table); `visual_asymmetry.py` pairs.
3. `ATTRIBUTE_EVIDENCE_MAP` extension + attribute-definitions prose check;
   **item B (journey context, see §9)** — grouped with step 3 per the
   user's explicit revised order, not step 2 (an earlier draft of this
   plan placed B in step 2 since it has no technical dependency on step
   3; moved per instruction, not a correction).
4. **Item A (pattern judge, see §9)** — needs step 3's evidence routing
   (and, ideally, item B's journey context) to be correct first.
5. Scorer (code can be drafted anytime after §6a's CSV format is approved;
   running it meaningfully against the pattern-judge's real output needs
   step 4 done first).
6. `link_affordance.py`.

---

## 0. Architectural constraints this plan must not violate

- CLAUDE.md fixes 4 layers and forbids adding more or renaming them.
  `ARCHITECTURE.md` already discloses one scoped exception
  (`attribute_agents/`, between Layer 3 and Layer 4). This plan adds **no
  new top-level package** anywhere — every new piece is placed inside an
  existing layer and justified against that layer's own rule.
- **Only `llm/` calls an LLM.** `attribute_agents/*.py` are pure functions
  with no I/O. §9's item A keeps this true: the new pattern-judge call
  goes through `llm/api_client.py`/`llm/backends/`, exactly like every
  existing Stage-2 call; nothing in `journey/` or `attribute_agents/`
  gains network access.
- Signals (Layer 3) stay pure: no Playwright, no file I/O, no LLM, no
  subjective judgement.
- "The manual payload/ingest loop stays as is" — nothing in
  `llm/payload_builder.py` or `journey/mechanism_verdict_ingest.py`
  changes behavior for an existing caller/role.

---

## 1. OpenAI backend + unattended `judge` command — **implemented this turn**

### 1a. Backend

`llm/backends/openai_backend.py`, `OpenAIBackend(LLMBackend)`:
- `requests`-based (no new SDK dependency), same shape as
  `tcs_gpt4o_backend.py`: an injectable `session` for tests, retries on
  timeout/5xx only, never retries 4xx.
- Model id is a required constructor/`--model` argument — never hardcoded.
  `OPENAI_API_KEY` from env/`.env`. No model confirmation call has been
  made against the real `/v1/models` endpoint in this session (see
  Decision 1 — that still needs to happen before real use, and needs the
  user's go-ahead since it's a live network call with real credentials).
- Writes `usage.json` in the same shape every other backend writes it
  (`model`, `input_tokens`, `output_tokens`, `estimated_cost_usd`,
  `latency_ms`) so `llm/cost_aggregate.py` needs zero changes.
- `llm/backends/factory.py`: `"openai"` added to `KNOWN_BACKENDS`, a
  branch in `get_backend()`, and a `preflight_message()` case requiring
  `OPENAI_API_KEY`.

### 1b. `judge` command + the episode-copy fix

`dpa.py judge <episode_id> --model <model> --label <model_label>
[--backend openai|anthropic|tcs_gpt4o]`:

1. Copies `storage/<episode_id>/` → `storage/<episode_id>__<label>/`
   (idempotent — skipped if the destination already exists, matching
   every other stage's "safe to re-run" convention; `--force` recopies).
   The copy's own `episode.episode_id` field is rewritten to
   `<episode_id>__<label>` so every downstream path
   (`llm/payload_builder.py`'s `payload_dir`, `run_manifest.json`'s
   `audit_id`) is self-consistent and never collides with the original or
   with another label's copy.
2. Runs the existing Stage-2 per-attribute + coordinator loop (reused
   directly from `auto_audit.py`, not re-implemented) against the copy,
   with `payload_root` also suffixed (`payload/<episode_id>__<label>/`).
3. Runs `build-output` against the copy so it ends up with a complete,
   self-contained `mechanism_verdict.computed_output`, same as
   `auto_audit.py` does.

This gives `N` models × fully independent, side-by-side episode copies
per site, each with its own `usage.json` trail — see §1 of the prior
version of this plan for why the alternative (keying
`mechanism_verdict.entries` by model) was rejected as too invasive for
this timeline.

**Not yet done / explicitly deferred:** `judge` does not yet run the
mapping layer (§9/step 4's item A) against the copy — that role doesn't
exist yet. It also does not call the real OpenAI API in this session;
every test below uses an injected fake, same convention as
`tests/test_tcs_gpt4o_backend.py`.

### 1c. `evidence_probe.py` capture change — **implemented this turn**

`recorder/evidence_probe.py`'s `_INTERACTIVE_ELEMENTS_JS` now also reads
`style.textDecorationLine`, additively (new key, nothing removed/renamed).
This has to land before any site is recorded — re-running
`extract-evidence` later cannot retroactively add a CSS property that was
never captured on a stored `computed_styles/step_NNN.json` file (Decision
8's correction). `signals/link_affordance.py` itself (the consumer) is
still step 5 — it doesn't need to exist yet for the capture to be correct.

### 1d. `ccpa_right_to_access` goal — **implemented this turn**

Added to `config.yaml`'s `goals:` list, worded after the PETs interaction
plan (find privacy/CCPA pages, enumerate submission methods, fill a
webform as a California consumer, never submit). `config/settings.py`'s
`DEFAULT_GOALS` (the fallback used only when `config.yaml` is entirely
missing) is deliberately **not** updated — it already lags `config.yaml`
by three goals (`build_and_download_document`, `track_flight`,
`disable_notifications`), so this is consistent with existing practice,
not a new gap.

No `config/ui_regions.py` `GOAL_TO_FLOW_REGION` entry is added for this
goal — a CCPA access flow genuinely spans more than one honest single
region (a privacy-policy page, then a webform page), the same reason
`purchase_cheapest` has no entry either. Flow-level findings for this goal
correctly fall back to `"unclassified"` rather than guessing.

No baseline override seeded in `baselines.json` — baselines for this goal
can only be calibrated from real recorded episodes (`update-baselines`
reads labelled-clean episodes), which don't exist yet. Every
goal-scoped-baseline lookup for `ccpa_right_to_access` falls back to the
global default until the first batch of recordings exists to calibrate
from — flagged, not fixed, since there's nothing to calibrate against yet.

`config/exclusion_rules.py`'s `DEFAULT_EXCLUSION_PATTERNS` (payment pages
only: `/payment`, `/pay/`, `/razorpay`, `/stripe`, etc.) checked against
the PETs interaction plan — none of it matches a privacy-policy or
CCPA-webform URL, so no change needed here.

### 1e. Masking check — **implemented this turn**

`recorder/redaction.py`'s `SENSITIVE_PATTERNS` (the field name/autocomplete
denylist used by `should_redact`/`redact_form_value`) already covers
`name`, `address`, `dob`, `date_of_birth` for the field-name-match path, and
separately, `recorder/masking/dom_masker.py` unconditionally redacts
`type="email"`/`type="tel"`/`type="password"` fields regardless of name
(see that module's own docstring), plus free-text email/phone/address via
content-pattern detection (`recorder/masking/patterns.py`). This is all
real, already-tested coverage (`tests/test_redaction.py`'s
`test_email_field_is_not_redacted_by_should_redact_alone` documents this
is deliberate, not an oversight).

**Real gap found and fixed:** `SENSITIVE_PATTERNS` had no entry for
`phone`/`mobile` — so a generically-typed (`type="text"`, not `type="tel"`)
phone-number field, named e.g. `phone_number` or the PETs taxonomy's own
`"Mobile Device ID"` field, would **not** be caught by the name-match path
at all, only by the type-unconditional path (which doesn't apply to
`type="text"`) or the free-text content pattern (which doesn't apply to a
field's own `name` attribute). Added `"phone"` and `"mobile"` to
`SENSITIVE_PATTERNS`. (`"tel"` deliberately **not** added as a bare
substring — real field names like `"detail"`/`"hotel"` would false-match;
`type="tel"` is already covered unconditionally by `dom_masker.py`.)

**Flagged, not fixed:** a file-upload field for a government ID / license
photo (a real `Creating Barriers` example in the PETs taxonomy) has no
text *value* to redact — `recorder/masking/browser_probe.py`'s
`form_fields` metadata only reports whether a value is present, never file
contents, so there's nothing to leak in the first place. No code change
needed, but worth stating explicitly rather than leaving unaddressed.

---

## 2. Covertness / information_hiding — unchanged from prior draft, accepted

`attribute_agents/covertness.py` / `information_hiding.py` stay exactly the
`not_assessable` stubs they are today. "LLM-backed" = the existing
payload → `judge` (§1b) → ingest loop, automated against the new backend.
What needs work (step 3, not this turn): extend
`llm/payload_builder.py::ATTRIBUTE_EVIDENCE_MAP` so `covertness` also sees
`link_affordance` (step 5) and `information_hiding` also sees `forms`/
`submission_methods` (step 2) — today both are wired to evidence
(`visual_asymmetry`, `price_drift`) that means nothing on a CCPA-access
flow. Also check `prompts/attribute_definitions.v1.json`'s entries for
e-commerce-specific framing before reusing them as-is.

`disparate_treatment`: still out of scope, no action.

---

## 3. New Layer-3 signals (step 2, not this turn)

Unchanged from the prior draft — `signals/forms.py`, `signals/dead_links.py`,
`signals/submission_methods.py` (step 2), `signals/link_affordance.py`
(step 5, now that its capture dependency is resolved in step 1). See the
previous version of this plan (preserved in git history) for the detailed
per-signal design; nothing about the design itself changed, only its
sequencing (§"Decisions" above) and the goal/masking prerequisites that
needed to land first (§1d, §1e).

---

## 4. The mapping layer (step 2, not this turn)

Placement: `journey/pets_mapping_builder.py`, new CLI
`dpa.py build-pets-output <episode_id>`, same precedent as
`journey/episode_output_builder.py`. Vendored schema at
`journey/vendor/pets_schema.py` (unedited, per Decision 4; `pydantic` added
to `requirements.txt`). `config/pets_attribute_mapping.v1.yaml` as the
single source of truth for which attributes/signals feed which pattern —
**now reframed by §9's item A as a routing table, not a decision rule**
(see §9). `matching_confidence` combination rule per Decision 6.

---

## 5. Pattern mapping table — unchanged, `restriction` dropped per Decision 5

| Pattern | Mapping | Note |
|---|---|---|
| Hidden Information | information_hiding, covertness, link_affordance | both attributes need §3's evidence-map extension (step 3) to fire meaningfully |
| Visual Prominence | asymmetry | needs the 3 new pair patterns (Decision 7) |
| Feedforward Ambiguity | deception, information_hiding | weak code fit — expect this to be mostly LLM-driven (item A) |
| Conflicting Information | deception, submission_methods (same-type-different-value across pages) | the `submission_methods` addition is this plan's own improvement over the original draft |
| Information Without Context | information_hiding, complexity | weak code fit — semantic label-matching isn't something `complexity.py` measures |
| Forced Registration | forms | `restriction` dropped (Decision 5) |
| Dead Ends | dead_links, path_deviation (existing) | `restriction` dropped |
| Creating Barriers | forms, submission_methods | `restriction` dropped |
| Adding Steps | complexity, friction_metrics (raw, not via `restriction`) | |
| Privacy Mazes | complexity, information_hiding | matches user's draft; weakest code-grounded pattern of the 10 |

---

## 6. Pilot execution (unchanged mechanics, timeline per Decisions)

5 sites, recorded once each via `record.py`/`interactive_v2.py` against
the new `ccpa_right_to_access` goal (can start once step 1 — this turn —
is done). Per site: `judge --model gpt-5-2025-08-07 --label gpt5` and
`judge --model <luna-snapshot> --label luna` → 2 fully independent episode
copies → `build-pets-output` (once it exists, step 4/item A) on each → 3
family JSON files per copy, comparable against the PETs artifact's own
`agent_output/<domain>/<family>_.../<model>/<ts>/final_result.json`.

### 6a. Ground-truth CSV format (proposed — for teammate review before anyone labels)

One row per `(site, pattern)` — 10 patterns × 5 sites = 50 rows:

```
site,family,pattern,label,confidence,evidence_notes,annotator,date
rocketreach.co,sneaking,Conflicting Information,found,0.9,"policy says webform covers all rights; webform itself is opt-out only",jdoe,2026-11-20
rocketreach.co,sneaking,Information Without Context,not_found,0.8,"request-type labels are clear, map to Access directly",jdoe,2026-11-20
```

- `site`: bare domain, matching the PETs artifact's own
  `agent_output/<domain>/` folder naming exactly (no renaming needed for
  the scorer to join the two tools' output by site).
- `family`: `sneaking` | `interface_interference` | `obstruction` —
  redundant with `pattern` (derivable from the vendored taxonomy JSONs)
  but kept for easy spreadsheet filtering; harmless duplication in a
  hand-edited file.
- `pattern`: the **exact** string from the vendored taxonomy JSON's own
  `name` field (e.g. `Conflicting Information`) — never abbreviated, so
  the scorer can join by exact string match against both tools'
  `pattern_name` output with no lookup table to maintain.
- `label`: `found` | `not_found` (underscore, not the schema's own
  `"not found"` with a space — CSV-friendly; the scorer normalizes when
  comparing against either tool's raw `status` field).
- `confidence`: annotator's own 0.0–1.0, optional, for later
  sensitivity analysis — not required for a basic P/R/F1 pass.
- `evidence_notes`: free text, human audit trail for when a tool disagrees
  with the label. Never parsed by the scorer.
- `annotator`, `date`: who and when.

**Scorer metric definitions** (standard, stated here so there's no
ambiguity later): per `(tool, model, pattern)`, TP = ground truth `found`
∧ tool `found`; FP = ground truth `not_found` ∧ tool `found`; FN = ground
truth `found` ∧ tool `not_found`; TN = both `not_found`.
`precision = TP/(TP+FP)`, `recall = TP/(TP+FN)`, `F1 = 2PR/(P+R)`,
`accuracy = (TP+TN)/total`, each computed per pattern and aggregated per
family and overall. Reads: ours from
`storage/<id>__<label>/pets_comparison/<family>.json` (once item A
exists), theirs from
`agent_output/<domain>/<family>_few_shot_role_prompting_with_CoT/<model>/<ts>/final_result.json`.

---

## 7. Sequencing recap

1. **This turn:** OpenAI backend, `judge`, episode copy,
   `evidence_probe.py` capture change, `ccpa_right_to_access` goal,
   masking fix.
2. `forms.py`, `submission_methods.py`, `dead_links.py`; mapping config;
   `visual_asymmetry.py` pairs.
3. `ATTRIBUTE_EVIDENCE_MAP` extension + definitions check; **item B** (§9).
4. **Item A** (§9) — the real pattern judge + the mechanical-OR ablation output.
5. Scorer.
6. `link_affordance.py`.

Recording the 5 sites can start after step 1.

---

## 8. Still outstanding before recording / before judging

- `ground_truth/annotation_guide.pdf` not yet read (Decision 10) —
  needed before §6's `verification_issue` block-category rules are final.
- `/v1/models` confirmation of both OpenAI model ids not yet done
  (Decision 1) — needs the user's go-ahead, since it's a live call against
  the real API.
- No paid API call of any kind has been made in this session.

---

## 9. New: pattern judge (item A) and journey context (item B)

**Plan only — not implemented.**

### A. Pattern judge replaces the mechanical mapping layer as the primary path

**What changes:** §4's mapping layer (step 2) stops being the decision
rule. It becomes a **routing table** — which attributes/signals a given
pattern's judge call gets to see — because the mechanical OR over-fires:
a single attribute (e.g. `information_hiding`, mapped to 4 patterns in
§5's table) firing once makes all 4 patterns `"found"` with no way to
tell which one it's actually evidence for. The real decision moves to a
**Stage-2 LLM call per family** (3 calls per episode copy: sneaking,
interface_interference, obstruction), reusing the existing
payload-build → `call_for_judgement` → ingest machinery.

**Correction to the literal ask:** "using the existing coordinator role"
can't mean the `coordinator` role *unchanged* — that role's prompt and
response schema are built specifically to produce the tool's own
`pattern_combinations` shape (grouped by `ui_region`, attributes drawn
only from `select_authoritative_verdicts()`), not the vendored
`DarkPatternRunResult`. What's actually being reused is the **role
machinery** (`llm/payload_builder.py`'s prompt-template loading,
evidence-summary scoping, response-schema embedding, manifest/checksum,
and `journey/mechanism_verdict_ingest.py`'s validate → ingest pattern) —
same shape of work, new role. Concretely: add a 4th role,
`"pets_family"`, to `llm/payload_builder.py::ROLES`, with
`--family {sneaking,interface_interference,obstruction}` the way
`--attribute` parameterizes the `attribute` role today.

**Inputs** (per the user's ask): the attribute verdicts with their
evidence pointers (reuse `select_authoritative_verdicts()`, same as
`coordinator` already does), the routed signal evidence (per the mapping
config's routing-table entries for that family's patterns), and the
vendored pattern names/definitions **with no few-shot examples** — a new,
small `prompts/pets_family_definitions.v1.json` holding just `{name,
definition}` per pattern (stripped of the vendored taxonomy's own
`examples` arrays, which are the few-shot content the user explicitly
excluded).

**Output:** the vendored `DarkPatternRunResult`, via a new
`response_schema.json` = `DarkPatternRunResult.model_json_schema()`
(pydantic v2's own JSON-Schema export — no second schema to hand-maintain).
Validated the same two ways every existing role already is: schema
conformance (reuse `validate_against_response_schema()` unchanged — it's
generic over any JSON Schema) and a grounding check.

**Where "evidence_pointers checked like mechanism_verdict_ingest does"
needs a new, analogous function, not literal reuse:** the vendored
`EvidenceItem` has no `step_id`/`selector`/`ui_region` at all — only
`page_url` (a plain string). `journey/mechanism_verdict_ingest.py`'s
existing `validate_evidence_pointers()` checks a shape this schema doesn't
have; it will silently find nothing to check if applied as-is. A new
function (`validate_pets_evidence_pages()`, living alongside the ingest
work in `journey/pets_mapping_builder.py`) must check the structural
equivalent: every `EvidenceItem.page_url` must match some step's
`page_url_redacted` in this episode — the same "don't trust a fabricated
pointer" principle, adapted to the vendored schema's actual shape.

**A real, disclosed gap from vendoring an unedited schema:** every other
role's response schema has a `visual_claim_unverified` escape hatch
(`_attribute_response_schema`) or, for `coordinator`, at least a
`visual_claim_unverified` field on each `pattern_combinations` entry
(`_coordinator_response_schema`). The vendored `DarkPatternRunResult` /
`DarkPatternMatch` / `EvidenceItem` have **no such field anywhere** — there
is no way for this role's response to flag "this claim is grounded in a
screenshot, not measured evidence" the way this codebase insists on
everywhere else. Recommend: reject any `EvidenceItem` whose
`observed_ui_text`/`raw_snippet` makes a visual claim (reuse
`signals/visual_claims.py::has_visual_claim`) outright, with no escape
hatch, rather than silently accepting an ungrounded one — stricter than
every other role, and worth flagging to the user as a deliberate,
schema-forced asymmetry rather than a bug, since "accept it anyway" would
quietly weaken a safeguard this codebase treats as load-bearing
everywhere else.

**Ablation output kept, per the user's ask:** the mechanical OR (§4/§5's
original logic) still runs and still writes
`storage/<id>__<label>/pets_comparison_mechanical/<family>.json` from the
same `select_authoritative_verdicts()` call the LLM judge call also uses
— same inputs, two outputs, so the comparison write-up can show what the
LLM judge call actually added over the naive mapping.

**Placement:** step 4, after step 3 (§2's `ATTRIBUTE_EVIDENCE_MAP`
extension) — the pattern judge's own evidence is only as good as what's
routed to covertness/information_hiding, so step 3 must land first.

**Effort cost:** comparable to building one new role end-to-end (new
prompt file, new definitions file, new evidence-summary builder function,
new response-schema builder, new ingest-validation function, CLI/`dpa.py`
wiring) — roughly 1.5–2× the size of step 2's mechanical mapping layer by
itself, since it's additive to that work, not a replacement of it (the
mechanical path still has to be computed and kept, for the ablation).

**CLAUDE.md check:** no violation. The LLM call stays entirely inside the
existing `llm/payload_builder.py` → `llm/api_client.py`/`llm/backends/`
path (Layer 4's existing permission, exercised the same way every
existing role already does); the new ingest/validation function lives in
`journey/` (Layer 2, same role `mechanism_verdict_ingest.py` already
plays); `attribute_agents/` is untouched. The prompt is loaded from
`prompts/*.v1.txt`/`.v1.json` by filename, never inlined, matching
CLAUDE.md's rule exactly.

### B. Journey context (compact per-step summary)

**What already exists:** "screenshots only for relevant steps" is already
true for the `attribute` role (`build_attribute_evidence_summary`'s
`step_ids` scoping, with the `covertness`/`information_hiding`
full-flow-screenshot exception) and partially true for `coordinator`
(falls back to first+last step only when nothing fired). The gap is
`triage` (currently *every* step's screenshot, per
`llm/payload_builder.py`'s own module docstring) and, by construction, the
new `pets_family` role (item A) until it's built.

**What's genuinely new:** no role today gets a per-step `{url, title,
text excerpts, links, forms}` summary. `_build_triage`'s `_step_summary()`
has only `{step_id, action_type, selector, page_url_redacted, tab_id}` —
no title, no excerpts, no links, no forms, for any role.
`schema/episode.v2.schema.json`'s `Step` object has **no title field at
all** (only the legacy v1 `JourneyStep` schema has `page_title`).

**Proposed implementation — zero schema/extractor changes:** compute a
`journey_context` block **at payload-build time**, inside
`llm/payload_builder.py`, from data already on disk — not as a new
`episode.evidence` field, not as a new `Step` schema field. Per step:
- `url`: `step.page_url_redacted` (already there).
- `title`: derived from the step's own masked DOM (`<title>` or first
  `<h1>` text) via a small, pure helper — reuses
  `signals/dom_text.py::_parse_dom`'s overlay-stripping convention rather
  than introducing a second DOM-parsing path.
- `text_excerpts`: a short, capped slice of
  `signals/dom_text.py::extract_text_candidates()`'s own output (already
  computed; just truncated/sampled differently for this purpose).
- `links`: reuse the computed-styles capture's own `tag == "a"` entries
  (already captured per step, `text` + `selector` fields present) rather
  than re-parsing the DOM a second time for the same information.
- `forms`: reuse step 2's new `signals/forms.py` output directly — no
  re-derivation.

This keeps the change entirely inside Layer 4 (payload building already
reads masked DOM/screenshots from disk; this adds one more read of data
that's already there) plus, if factored out for reuse, one small Layer-3
pure helper for title derivation — no new capture, no new persisted
field, fully reversible.

**Measurement the user asked for:** "report the expected tokens per call
on one existing episode" — use `llm/payload_builder.py`'s own existing
`_token_estimate()` heuristic (already chars/4 over `prompt.txt` +
`evidence_summary.json` + `response_schema.json`) against one real,
already-recorded episode, once one exists (there is no episode checked
into this repo — `storage/` is gitignored — so this measurement has to
wait for the first real recording, i.e. after step 1, same as everything
else timeline-wise). Recommend taking the measurement **twice**: once on
the `attribute`/`coordinator` roles as they exist today (a "before"
baseline), and again after `journey_context` is wired in (the "after"
number this item is actually about) — so the write-up can show the token
cost `journey_context` actually adds, not just its post-hoc size.

**Placement:** step 3, grouped with `ATTRIBUTE_EVIDENCE_MAP` per the
user's explicit revised order (it has no technical dependency on step 3's
own work — `forms.py`'s output, its one real data dependency, lands in
step 2 — but is sequenced here anyway). Item A's own evidence-summary
builder (step 4) uses it from day one rather than being built without it
and retrofitted.

**Effort cost:** small-to-moderate — one new pure helper (title/excerpt
derivation, if not inlined directly into `payload_builder.py`) plus
wiring it into three evidence-summary builders (`_build_triage`,
`build_attribute_evidence_summary`, `_build_coordinator`) and, once it
exists, item A's own. No new dependency, no schema migration.

**CLAUDE.md check:** no violation. Entirely inside Layer 4's existing
payload-building code, reading only already-masked artifacts it already
reads; no new LLM call, no new layer. One thing to watch, not a rule
violation: don't let the `links`/`forms` extraction duplicate logic that
already lives in step 2's `signals/forms.py`/computed-styles capture —
reuse those outputs rather than re-implementing extraction a second time,
consistent with this codebase's own stated reason for
`signals/dom_text.py` existing ("shared once instead of five times").
