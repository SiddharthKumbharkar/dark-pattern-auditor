# Plan: head-to-head comparison with Sun, Vekaria, Nithyanand (PoPETs 2026)

Status: **all 6 steps of §"Revised order" below are implemented** (§1,
§2, §3, §4, §6a's scorer, §9 items A and B, §3's `link_affordance.py` —
see each section's own status marker), plus `judge.py` now automates the
`pets_family` role too (not originally a separate numbered step — see
§9 item A's final update). **§10 (added 2026-11-20): four pre-pilot
fixes implemented and tested, including the real per-model verification
call (confirmed 2026-11-20, both models accept `reasoning_effort="low"`
with no truncation at 20000 tokens)** — reasoning-config parity with the
PETs artifact's own ChatOpenAI, salted-hash masking enabling a real
Conflicting-Information check, a corrected (not excluded) ground-truth
scorer plus a coverage/completion table, and a few-shot-example-site
exclusion rule. **§11 (implemented 2026-11-21): automated browsing via
replaying the PETs agent's own recorded trajectory** (new `replay-pets`/
`compare-site`/`extract-novel-findings`/`score-novel-findings` commands,
`recorder/replay.py`, `journey/pets_trajectory.py`,
`journey/novel_findings.py`), plus §11.6a's two-tier evaluation (shared-
taxonomy P/R/F1 vs. a separately-annotated novel-findings breakdown) so
this tool can be evaluated on accuracy AND on whether it surfaces real
findings outside the PoPETs 10-pattern taxonomy. What's left is **not
code**: the 5 sites still haven't been chosen or recorded/replayed yet
(subject to §10 fix 4's exclusion rule) — a human still has to choose
them and either record or replay each one (see §6's runbook; §11's own
runbook is identical except `record` is replaced by `replay-pets`).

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
`run_openai.py`, and `ground_truth/annotation_guide.pdf` (all 31 pages,
read in full — see Decision 10, resolved).

---

## Decisions (made 2026-11-18, binding on everything below)

1. `gpt-5.6-luna` is a real OpenAI model (confirmed by the user via
   OpenAI's July 2026 pricing post, $0.20/$1.20 per 1M tokens). One
   `OpenAIBackend`, model id via `--model`. `requests`, not the `openai`
   SDK. **Confirmed 2026-11-19** against the real `GET /v1/models`
   endpoint (free, no tokens spent) with the user's own API key: both
   `gpt-5-2025-08-07` and `gpt-5.6-luna` exist and are visible to this
   account. **No separate dated Luna snapshot exists** — `gpt-5.6-luna`
   itself is the only id in the list (confirmed live, matching what
   OpenAI's own docs page already implied — "the default snapshot being
   gpt-5.6-luna" — see the prior search-based note this replaces); unlike
   `gpt-5-2025-08-07`'s baked-in date, Luna has no
   `gpt-5.6-luna-YYYY-MM-DD`-shaped id to pin instead. (The account's
   model list also shows a newer `gpt-6-luna` — out of scope, not
   requested.) Structured-output/JSON-schema acceptance for either model
   is still **not confirmed** — that needs an actual completion call,
   which costs tokens; not done without separate approval (see §8).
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
    `verification_issue` rules are finalized. **Resolved:** read in full
    (all 31 pages). Key finding: the guide's own Label Studio field spec
    tells annotators to IGNORE the `verification_issue`-adjacent "Task
    Completion"/"Problems" fields entirely ("you can ignore evaluating
    this ... it is a required field"), and none of the 31 pages describe
    a `block_category` labeling process at all — `verification_issue` is
    a model self-report the ground-truth process never independently
    scores. `journey/pets_mapping_builder.py::_mechanical_verification_issue()`'s
    simple rule was already sufficient for that reason; its docstring
    now states this explicitly instead of "provisional, pending
    Decision 10." The guide's real content (8 of the 10 patterns' exact
    matching scenarios, false-positive/negative examples) is annotator
    guidance for filling in ground truth by hand — not something this
    plan's own code needed to encode, since no part of this pipeline
    tries to replicate PETs' own fine-grained human-matching heuristics
    (the mechanical-OR ablation is deliberately coarse by design; the
    LLM pattern judge reads the taxonomy + evidence directly). One other
    finding worth passing to your teammates: the guide explicitly says
    annotators can stop after "Classification Accuracy" (skip
    "Explanation Accuracy") whenever a tool's `status` is `"not found"` —
    relevant to how much detail `evidence_notes` needs for `not_found`
    rows in the ground-truth CSV. Two patterns ("Dead Ends",
    "Forced Registration") have no dedicated annotation-guide section at
    all — annotators rely on the vendored taxonomy JSON's own definition
    alone for those two.

**Revised order** (recording can start once step 1 is done):

1. OpenAI backend + `judge` + episode copy; `evidence_probe.py` capture
   change; `ccpa_right_to_access` goal config; masking check. **Done.**
2. `forms.py`, `submission_methods.py`, `dead_links.py`; mapping layer +
   `config/pets_attribute_mapping.v1.yaml` (routing table); `visual_asymmetry.py`
   pairs. **Done.**
3. `ATTRIBUTE_EVIDENCE_MAP` extension + attribute-definitions prose check;
   **item B (journey context, see §9)** — grouped with step 3 per the
   user's explicit revised order, not step 2 (an earlier draft of this
   plan placed B in step 2 since it has no technical dependency on step
   3; moved per instruction, not a correction). **Done.**
4. Item A (pattern judge, see §9) — the 4th `pets_family` role, the
   mechanical-OR ablation, `journey/pets_mapping_builder.py`, two new
   CLIs. **Done.**
5. Scorer. **Done — this turn.** (§6a's CSV format still needs teammate
   review before anyone actually labels anything in it, but the scorer
   itself is ready regardless.)
6. `link_affordance.py`; closed covertness's own deferred
   `ATTRIBUTE_EVIDENCE_MAP` gap from step 3. **Done — this turn**, plus
   one unplanned addition: `judge.py` now also automates the
   `pets_family` role (all 3 families) and writes the mechanical-OR
   ablation alongside it, so one `judge.py` call per model/site is
   sufficient for everything short of scoring — see §9 item A's final
   update and §6's runbook.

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

## 2. Covertness / information_hiding — **step 3 implemented this turn**

`attribute_agents/covertness.py` / `information_hiding.py` stay exactly the
`not_assessable` stubs they are today, unchanged. "LLM-backed" = the
existing payload → `judge` (§1b) → ingest loop, automated against the new
backend.

**Done:** `llm/payload_builder.py::ATTRIBUTE_EVIDENCE_MAP["information_hiding"]`
now also routes `forms`/`submission_methods` (step 2's signals) alongside
the original `price_drift` — two new `_pointers_from_forms()`/
`_pointers_from_submission_methods()` functions added to `_derive_pointers()`'s
dispatch table so evidence_pointers (and the screenshot step selection
they drive) actually derive from the new evidence, not just display it
inertly. Checked `prompts/attribute_definitions.v1.json`'s prose for
e-commerce framing (Decision 3) — confirmed `covertness`'s "the negative/
reject option" and `information_hiding`'s "a price that legitimately
grew" are both e-commerce-specific and would mislead a judge on a CCPA
episode (no cart, no accept/reject pair in the literal sense). Versioned
a new `prompts/attribute_definitions.v2.json` (CLAUDE.md's prompt-
versioning convention) — 5 of 7 attributes' prose carried over unchanged
(already domain-neutral), only `covertness`/`information_hiding` rewritten
to be domain-neutral with examples spanning both e-commerce AND
privacy-rights flows. `llm/payload_builder.py::ATTRIBUTE_DEFINITIONS_FILE`
now points at v2.

**Also closed, step 6:** `covertness`'s own `ATTRIBUTE_EVIDENCE_MAP` entry
now routes `link_affordance` alongside `visual_asymmetry` — see §3's
step-6 writeup. Both Stage-2-only stubs now have CCPA-relevant evidence
routed to their payload.

`disparate_treatment`: still out of scope, no action.

---

## 3. New Layer-3 signals — **step 2 implemented this turn**

`signals/forms.py`, `signals/dead_links.py` (new), `signals/submission_methods.py`
(new) all built and wired end-to-end: `journey/evidence_extractor.py`
now calls all three per step (`forms`/`submission_methods` share one
`compute_form_fields()` call per step, `submission_methods.py`'s
`account_required` entry driven by that same computed value, never
re-derived), and `schema/episode.v2.schema.json`'s `Evidence` object
gained three new, additive, optional properties (`forms`, `dead_links`,
`submission_methods`) plus their `$defs` (`FormFieldEntry`,
`FormsStepEntry`, `DeadLinkEvent`, `SubmissionMethodEntry`) —
`field_type`/`requirement_status`/`method_type` enums deliberately reuse
the vendored PETs schema's own vocabulary (FieldType/RequirementStatus/
SubmissionType) as a head start on Decision 4's later vendoring.

One additive enabling change beyond the three signals themselves:
`signals/dom_text.py` gained a public `parse_masked_dom()` (a thin
wrapper over the existing private `_parse_dom()`) — `forms.py` and
`submission_methods.py` both need direct BeautifulSoup tree access (to
walk `<label>`/`<form>` structure, not just text/selectors), and reusing
the SAME overlay-stripped parse every other function in that module uses
internally was essential, not optional: `recorder/overlay.py` injects a
real `<input id="__dpa_note_input__">` into every captured step, which a
second, naive parse would have picked up as a bogus site form field on
every single step of every episode (exactly the class of bug
`dom_text.py`'s own docstring warns other signals already hit before
centralizing this). Verified with a dedicated test in both
`tests/test_forms.py` and `tests/test_submission_methods.py`.

`signals/submission_methods.py`'s email/phone/mail (physical address)
detection is placeholder-token-based, not raw-value-based — by the time
any signal sees a stored DOM snapshot, masking has already replaced a
real email/phone/address with an opaque token
(`recorder/masking/placeholders.py`). This is a disclosed, real
limitation (documented in that module's own docstring): the module can
detect THAT an email/phone/address is mentioned and roughly where, but
can never compare two mentions' actual VALUES across pages — so the
`Conflicting Information` routing-table entry below (same-type-different-
value across pages) is weaker than it sounds; it's the one place this
plan's own `signals/submission_methods.py` design note (prior draft) is
honestly walked back. `mailto:`/`tel:` href SCHEMES are read directly
(never masked — `dom_masker.py` only touches text nodes and form-field
VALUES, never arbitrary tag attributes) without ever reading the
address/number itself.

**Found this turn, fixed next turn:** while building this, found that a
real email/phone address embedded in an `<a href="mailto:...">`/
`<a href="tel:...">`'s **href attribute** was never masked at all (only
free text nodes and form-field values were) — a real, latent gap in
`recorder/masking/dom_masker.py`, pre-existing and unrelated to this
pilot. Fixed: `dom_masker.py` gained a third redaction pass
(`_mask_href_links`) masking the href value itself (keeping the scheme
prefix, same "keep the shape, lose the value" convention
`recorder/redaction.py::redact_url` already uses for query params).
`signals/submission_methods.py` itself never read or re-exposed the
address/number either way (only the scheme prefix), so this module never
made the gap worse — but the gap itself is now closed, not just
contained. 6 new tests in `tests/test_dom_masker.py`.

**`signals/link_affordance.py` — step 6, implemented this turn.** Pure
measurement over `recorder/evidence_probe.py`'s same computed-styles
capture `visual_asymmetry.py` already reads: a link counts as "styled
like plain text" when BOTH (1) no underline
(`text_decoration_line` doesn't contain `"underline"`) and (2) its color
isn't a conventional blue-dominant link hue — reusing a new public
`signals/visual_asymmetry.py::parse_rgb_color()` (same thin-public-
wrapper pattern as `dom_text.py`'s own `parse_masked_dom()`), not a
second color-parsing implementation. Matches the PETs taxonomy's own
explicit exclusion rule verbatim ("blue and underlined ... should NOT be
classified as Hidden Information"). Deliberately does NOT attempt the
taxonomy's other Hidden Information example (a cross-reference with no
`<a>` tag at all) — left to the LLM pattern judge, which has full page
context a single element's computed style can't provide.

Wired end-to-end: `journey/evidence_extractor.py` computes it per step
(reusing the SAME computed-styles data `visual_asymmetry` already
iterates, no second capture); `schema/episode.v2.schema.json` gained the
additive `link_affordance` property + `LinkAffordanceEntry` $def;
`llm/payload_builder.py` gained `_pointers_from_link_affordance()`
(registered in `_derive_pointers`'s dispatch) and, finally, `covertness`'s
own `ATTRIBUTE_EVIDENCE_MAP` entry now includes `link_affordance`
alongside `visual_asymmetry` — closing the gap step 3 explicitly deferred
("covertness still awaits signals/link_affordance.py"). The routing
table (`config/pets_attribute_mapping.v1.yaml`) already listed
`link_affordance` under Hidden Information's `signals` since step 2, so
no config change was needed there.

Tests: `tests/test_forms.py` (17), `tests/test_dead_links.py` (9),
`tests/test_submission_methods.py` (13), `tests/test_link_affordance.py`
(11, new — underline exclusion, blue-hue exclusion, disguised-black/gray
cases, missing-field defaults), plus new assertions in
`tests/test_evidence_extractor_e2e.py` (the real pipeline test, which
already had a real `<form>` fixture, now also checks a clean
`link_affordance` list against a real browser-rendered default-styled
link) and `tests/test_payload_builder.py` (2 new: covertness's evidence
summary now includes `link_affordance`; a real disguised-link recording
drives real evidence_pointers/screenshot inclusion) and a new
`tests/test_pets_attribute_mapping.py` (7, covering §4's config below).
`ruff check . --select=E9,F` (this project's actual `make lint` rule
set) clean on every file this turn touched.

---

## 4. The mapping layer — **fully implemented**

`config/pets_attribute_mapping.v1.yaml` (step 2) — one entry per pattern
(all 10, grouped by family) listing which attributes and which signals
the pattern judge's (and the mechanical-OR ablation's) evidence summary
should include — a routing table, not a decision rule (see §9's item A),
matching §5's table below exactly. Decision 6's `matching_confidence`
combination rule is documented in the file's own header comment, applied
by `journey/pets_mapping_builder.py::compute_mechanical_pattern_result()`
(step 4). Sanity-tested (`tests/test_pets_attribute_mapping.py` for the
config file itself, `tests/test_pets_mapping_builder.py` for its real
consumers): every pattern name matches the vendored taxonomy's own
vocabulary exactly, every attribute name is real, `restriction` never
appears, every pattern routes at least one real evidence source.

`journey/pets_mapping_builder.py`, `dpa.py build-pets-output`/
`dpa.py ingest-pets-response`, and `journey/vendor/pets_schema.py`
(`pydantic` added to `requirements.txt`) all landed in step 4 — see §9's
item A for the full implementation writeup.

---

## 5. Pattern mapping table — unchanged, `restriction` dropped per Decision 5

| Pattern | Mapping | Note |
|---|---|---|
| Hidden Information | information_hiding, covertness, link_affordance | both attributes' evidence routing done (steps 3 and 6) — ready to fire meaningfully |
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

## 6. Pilot execution — all code ready; the runs themselves still need a human

Everything below is now real, tested, working code. **Nothing left to
build** before the actual pilot runs — what's left is (a) picking the 5
sites (subject to the exclusion rule below), (b) a human recording each
one (this tool is human-in-the-loop by design; `recorder/interactive_v2.py`
is deliberately passive and will never drive a browser on its own — see
CLAUDE.md), and (c) your go-ahead for the real per-model verification
call in section 10's fix 1.

**Site-selection rule (fix 4, section 10):** `wealthfeed.com`,
`thedatagroup.com`, and `truthfinder.com` must never be chosen as a
pilot site — they appear in the PETs-comparison artifact's own few-shot
prompt examples, so scoring the artifact against one of them would be
testing recognition of a rehearsed case, not generalization.
`journey/pets_scorer.py::load_ground_truth()` now enforces this
mechanically (`FEW_SHOT_EXAMPLE_SITES`, raises `ScorerError` if any
ground-truth CSV row names one), but check before recording too — a
recorded episode against one of these three is wasted effort that can
never be scored.

### Runbook — exact commands, per site

```bash
# 0. One-time pre-flight, already done -- nothing to run here before
#    recording the first site. Both model ids' structured-output
#    acceptance (section 8) and the reasoning_effort="low"/
#    max_completion_tokens=20000 defaults (section 10, fix 1) are
#    confirmed against the live API as of 2026-11-20.

# 1. Record the site (a human drives the browser) against the new goal:
python3 dpa.py record --site https://<site> --goal ccpa_right_to_access --operator "<you>"
#    -> prints episode_id, e.g. episode_20261125T...Z

# 2. Free, local, model-independent -- run once per site, not per model:
python3 dpa.py extract-evidence <episode_id>
python3 dpa.py run-attributes <episode_id>

# 3. Judge with each model -- this is the ONLY step that spends money,
#    and the only one that needs repeating per model. Each call copies
#    the episode, runs Stage 2 (7 attributes + coordinator + all 3
#    pets_family families), and writes the mechanical-OR ablation --
#    see §9 item A's "now wired into judge.py" update.
python3 dpa.py judge <episode_id> --model gpt-5-2025-08-07 --label gpt5 --backend openai
python3 dpa.py judge <episode_id> --model gpt-5.6-luna      --label luna --backend openai
#    (--dry-run first on each, to preview token/image counts and cost
#    before spending anything -- see judge.py's own --dry-run flag)

# 4. Their tool runs separately against the same site/goal (already set
#    up, per the user's own note at the top of this plan) -- produces
#    agent_output/<domain>/<family>_few_shot_role_prompting_with_CoT/<model>/<ts>/final_result.json
```

Repeat steps 1-3 for all 5 sites. Per site, this leaves:
`storage/<episode_id>__gpt5/pets_comparison/{sneaking,interface_interference,obstruction}.json`
and the same for `__luna`, each with its own `pets_comparison_mechanical/`
ablation alongside it.

### Scoring, once ground truth exists

```bash
# Teammates label ground_truth_pets_comparison.template.csv (rename/extend
# it) against both tools' own output, using the real annotation_guide.pdf
# scenarios per pattern (see Decision 10's resolution above) as the
# matching rulebook.

python3 dpa.py pets-scorer ground_truth.csv --tool ours     --model gpt5          --out report.json
python3 dpa.py pets-scorer ground_truth.csv --tool ours     --model luna          --out report.json
python3 dpa.py pets-scorer ground_truth.csv --tool ours-mechanical               --out report.json
python3 dpa.py pets-scorer ground_truth.csv --tool theirs   --model gpt-5        --agent-output "<path to agent_output>" --out report.json
python3 dpa.py pets-scorer ground_truth.csv --tool theirs   --model gpt-5.6-luna --agent-output "<path to agent_output>" --out report.json
# report.json now has all 5 runs' precision/recall/F1/accuracy, per
# pattern/family/overall, ready to write up.
```

### What's still outstanding (not code)

- The 5 sites haven't been chosen yet.
- No site has been recorded against `ccpa_right_to_access` yet (a real
  PETs-artifact run already exists for `rocketreach.co` — see §6a's own
  note below — so that's a reasonable first candidate if it fits the
  pilot's selection criteria, but that's your call, not mine).
- ~~Structured-output/JSON-schema acceptance for both
  `gpt-5-2025-08-07` and `gpt-5.6-luna` is still unconfirmed~~ **done
  2026-11-20** — see §8's own entry below; this uncovered a real bug
  (now fixed) in `OpenAIBackend`, not just a yes/no confirmation.
- `ground_truth_pets_comparison.template.csv` needs your teammates'
  actual labels before `pets-scorer` produces a real comparison.
- GPT-5 leaves the OpenAI API 2026-12-11 (per the plan's own original
  timeline note) — today is 2026-11-20, so there are roughly 3 weeks to
  get all 5 sites recorded and judged with `gpt-5-2025-08-07` specifically
  before that model becomes unreachable.

### 6a. Ground-truth CSV format (proposed — for teammate review before anyone labels) — **scorer implemented this turn**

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
`storage/<id>__<label>/pets_comparison/<family>.json`, theirs from
`agent_output/<domain>/<family>_few_shot_role_prompting_with_CoT/<model>/<ts>/final_result.json`.

**Implemented:** `journey/pets_scorer.py` (`load_ground_truth()` —
validates every row's `label`/`pattern` against the real vocabulary at
load time; `load_our_results()`/`load_our_mechanical_results()`/
`load_their_results()` — all three normalize down to the same
`{(site, pattern): {status, matching_confidence}}` shape so `score()`
has exactly one comparison code path regardless of which tool/model
produced a prediction; `score()` — TP/FP/FN/TN per pattern, aggregated
per family and overall, with `None` (not `0.0`) for precision/recall
when their denominator is genuinely zero, and a `missing` list for any
ground-truth row no prediction exists for at all — excluded from every
count, never silently scored as wrong). CLI: `pets_scorer.py` /
`dpa.py pets-scorer`, one `--tool`/`--model` run per invocation,
`--out` accumulates idempotently (re-scoring the same run replaces its
entry). A starter template,
`ground_truth_pets_comparison.template.csv`, has the header + the plan's
own 2 example rows — ready to copy and extend once the 5 real sites are
chosen; not pre-filled with 50 rows since that choice hasn't been made
yet.

**A real PETs-artifact run already exists**, found while building
`load_their_results()` against the genuine directory shape (not
guessed): `agent_output/rocketreach.co/<family>_few_shot_role_prompting_with_CoT/
gpt-5/<timestamp>/final_result.json` for all 3 families, dated
2026-11-18 — confirms the loader's path pattern and the `status`/
`pattern_name` field shapes against real, not synthetic, data. No
equivalent episode exists yet in OUR tool's own `storage/` for
rocketreach.co, so an actual side-by-side score isn't possible until
that site is recorded here too.

**Tests:** 23 in `tests/test_pets_scorer.py` — `load_ground_truth`
validation, every TP/FP/FN/TN/missing case plus the `F1=0 vs None` edge
case, per-family aggregation scoping, `load_their_results()` against a
fixture matching the real observed shape (including "latest timestamp
wins" when more than one run exists), `load_our_results()`/
`load_our_mechanical_results()` against a real recorded episode
(confirming the labelled-copy-vs-base-episode site lookup skips `judge.py`
copies correctly), and a full CLI subprocess run proving `--out`
accumulates idempotently across repeated/differing invocations.

---

## 7. Sequencing recap

1. **Done:** OpenAI backend, `judge`, episode copy,
   `evidence_probe.py` capture change, `ccpa_right_to_access` goal,
   masking fix.
2. **Done:** `forms.py`, `submission_methods.py`,
   `dead_links.py`; mapping config; `visual_asymmetry.py` pairs.
3. **Done:** `ATTRIBUTE_EVIDENCE_MAP` extension + definitions
   check; **item B** (§9); plus one found-while-building masking fix
   (mailto:/tel: href attribute values).
4. **Done:** **item A** (§9) — the `pets_family` role, the
   mechanical-OR ablation output, `journey/pets_mapping_builder.py`, two
   new CLIs.
5. **Done:** Scorer — `journey/pets_scorer.py`, `pets_scorer.py`,
   a starter ground-truth CSV template.
6. **Done:** `link_affordance.py`, plus `judge.py` now automates the
   `pets_family` role end-to-end (unplanned addition, see the step-6
   commit message) so one `judge.py` invocation per model/site ingests
   everything short of scoring.

All 6 steps plus items A and B (§9) are done. Recording the 5 sites can
start now — nothing left in this list is code.

---

## 8. Still outstanding before recording / before judging

- ~~`ground_truth/annotation_guide.pdf` not yet read (Decision 10)~~
  **done 2026-11-20** — read in full. Resolution: `verification_issue` is
  a model self-report the real ground-truth process never independently
  scores (annotators are told to ignore its sibling Task
  Completion/Problems fields in the guide), so the mechanical ablation's
  existing simple rule in `journey/pets_mapping_builder.py` was already
  sufficient — no further rule-writing was needed.
- ~~`/v1/models` confirmation of both OpenAI model ids~~ **done
  2026-11-19** — see Decision 1. Both ids exist; no dated Luna snapshot
  to pin.
- ~~Structured-output/JSON-schema response-format acceptance for
  `gpt-5-2025-08-07` and `gpt-5.6-luna` is still not confirmed~~ **done
  2026-11-20**, with your go-ahead for the minimal test calls. Findings,
  and the production bug they caught (now fixed, not just confirmed):
  - **Both models DO support `response_format: json_schema` /
    structured outputs** — correctly returned `{"ok": true}` against the
    trivial test schema once the two issues below were worked around.
  - **Bug found (now fixed):** `OpenAIBackend.generate()` was
    unconditionally sending `temperature=0.0`. Both
    `gpt-5-2025-08-07` and `gpt-5.6-luna` reject any `temperature`
    other than their own default (`1`) with a hard HTTP 400
    (`"Unsupported value: 'temperature' does not support 0 with this
    model."`). This meant **every real production call from `judge.py`
    would have failed outright** against both pilot models. Fix:
    `temperature` now defaults to `None` and is simply omitted from the
    request body unless a caller explicitly passes one — the only
    correct behavior for models that don't accept a tunable value.
  - **Bug found (now fixed):** `gpt-5-2025-08-07` burns hidden
    "reasoning tokens" out of the same `max_completion_tokens` budget
    before emitting visible output. At `max_tokens=2000` (above this
    codebase's real 4096 default would suggest is plenty) it spent the
    *entire* budget on reasoning and returned no visible text at all
    (`ok: False`, "model did not return valid JSON"). It only succeeded
    once given `max_tokens=8000` (consuming 1364 tokens) for a
    one-boolean-field answer — meaning the 4096 default used throughout
    `call_for_judgement`/`judge.py` was at real risk of silently failing
    on actual pattern-judge calls (much larger prompts/schemas than this
    test). `gpt-5.6-luna` did not show this problem (43/2000 tokens
    used). Fix, confirmed empirically rather than just raising the token
    budget: passing `reasoning_effort: "minimal"` eliminated the hidden
    reasoning entirely — the same call then used 0 reasoning tokens and
    17 completion tokens total. `OpenAIBackend.generate_from_payload()`
    now defaults `reasoning_effort="minimal"` (overridable), with
    `temperature` still omitted. **Not yet confirmed against
    `gpt-5.6-luna` specifically** — Luna's hidden-reasoning usage was
    already low without this flag, so defaulting it on for Luna too is
    believed safe but unverified; flagging rather than silently assuming.
  - Both fixes are in `llm/backends/openai_backend.py`, covered by 5 new
    tests in `tests/test_openai_backend.py`
    (`test_temperature_omitted_from_body_by_default`,
    `test_reasoning_effort_included_when_explicitly_passed`, and others
    — see that file), full suite re-run green (1059 passed).
  - Tokens spent across all of this round's live calls: a handful of
    small completions against a trivial 1-field schema (prompt tokens in
    the tens, completion tokens from 17 up to 2000 for the one
    budget-exhaustion probe) — no image/vision calls, no real judging
    payload sent. Exact per-call usage was inspected live and not logged
    to a file; not re-derivable from this plan doc, only from the
    session transcript.
- No paid API call beyond the structured-output confirmation above has
  been made in this session.

---

## 9. New: pattern judge (item A) and journey context (item B)

**Plan only — not implemented.**

### A. Pattern judge replaces the mechanical mapping layer as the primary path — **implemented this turn**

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

**Implemented, with two deliberate deviations from the design above:**

1. **Response schema is hand-written, not pydantic-derived.** The
   original design said `response_schema.json` =
   `DarkPatternRunResult.model_json_schema()`. Built it hand-written
   instead (`_pets_evidence_item_schema()`/`_pets_dark_pattern_match_schema()`/
   `_pets_verification_issue_schema()`/`_pets_family_response_schema()` in
   `llm/payload_builder.py`), matching the EXISTING convention every
   other role in that file already uses (none of them derive their
   schema from an external model either). Two concrete reasons this beat
   the pydantic-export route: (a) `pattern_name` needs to be constrained
   to an `enum` of exactly this family's own pattern names so a
   structured-output backend can enforce it natively, which the vendored
   `DarkPatternMatch.pattern_name: str` has no mechanism to express
   without subclassing tricks; (b) avoiding pydantic's own `$defs`/`$ref`
   JSON-Schema shape sidesteps any risk of it not surviving
   `response_schema_to_tool()`'s Anthropic-tool-schema embedding
   unchanged. The vendored file itself (`journey/vendor/pets_schema.py`)
   is still what the FINAL merged output is validated against
   (`DarkPatternRunResult.model_validate(...)`), in both
   `compute_mechanical_pattern_result()` and `ingest_pets_response()` —
   so the vendored pydantic model is load-bearing, just not as the
   schema generator.

2. **The "ask" schema is narrower than the full vendored model.**
   `observed_submission_methods`/`meets_two_method_requirement`/
   `form_fields` are NOT part of `response_schema.json` at all — the
   model is asked for ONLY `dark_patterns_detected` + `verification_issue`.
   Those three fields are computed mechanically from
   `signals/submission_methods.py`/`signals/forms.py` (already measured)
   and attached by `ingest_pets_response()` after validation, for BOTH
   the LLM-judge output and the mechanical-OR ablation — this is the
   SAME "compute mechanically, never hand-author what a program already
   derives correctly" principle `_coordinator_response_schema()`'s own
   docstring already states for `overall_verdict`/`top_findings`, applied
   one level further than the user's literal ask described. Avoids
   asking the model to re-derive, three times per episode (once per
   family), numbers that don't change per family and that code already
   measures more reliably.

**Built:** `journey/vendor/pets_schema.py` (vendored unedited, `pydantic`
added to `requirements.txt`), `prompts/pets_family_definitions.v1.json`
(10 patterns, name+definition, no examples), `prompts/pets_family_prompt.v1.txt`,
the 4th role (`llm/payload_builder.py::ROLES`, `build_pets_family_evidence_summary()`,
the 4 schema-builder functions, `--family` wiring through `build_payload()`
and `build_payload.py`'s CLI), `journey/pets_mapping_builder.py`
(routing-table/definitions loaders, `compute_mechanical_pattern_result()`
— the mechanical-OR ablation, deliberately coarse per-signal rules, see
its own docstring — `validate_pets_pattern_names()`/
`validate_pets_evidence_pages()`/`validate_pets_visual_claims()`,
`ingest_pets_response()`), two new CLIs (`build_pets_output.py`,
`ingest_pets_response.py`, both registered in `dpa.py`). Two small
cross-cutting fixes the new nesting depth required:
`llm/api_client.py::_episode_level_dir()` and
`llm/backends/base.py::read_payload()`'s `prompt_id` derivation both
needed a `pets_family` case alongside their existing `attribute` one.

**`verification_issue` for the mechanical-OR ablation is explicitly
PROVISIONAL** (`journey/pets_mapping_builder.py::_mechanical_verification_issue()`'s
own docstring says so) — a simple `outcome.abandoned_reason` check,
pending Decision 10 (reading `ground_truth/annotation_guide.pdf`, still
not done). The LLM judge path produces its own, genuinely judged
`verification_issue` instead (prompt rule 9) and isn't affected by this.

**Now wired into `judge.py` (step 6, "ready to make the final runs"):**
`judge.py` gained `_run_pets_family_stage2_call()` — the `pets_family`
analog of `auto_audit.py::_run_stage2_call()`, same build-payload →
`call_for_judgement` → ingest shape, but calling
`journey.pets_mapping_builder.ingest_pets_response()` instead of
`journey.mechanism_verdict_ingest.ingest_response()` (kept as its own
function rather than generalizing `_run_stage2_call()`, since the two
ingest paths genuinely validate and store different shapes). `judge.py`'s
Stage-2 pass is now 7 attributes + coordinator + all 3 `pets_family`
families, followed by `_write_mechanical_pets_outputs()` (free, always
written when not a dry run, even if Stage 2 was skipped for looking
empty — same "free stages still run" convention `auto_audit.py`'s own
build-output/report already follow). One `judge.py <episode> --model
<m> --label <l>` call now leaves a labelled copy fully self-contained:
every attribute/coordinator/pets_family response ingested, both
`pets_comparison/` (LLM judge) and `pets_comparison_mechanical/`
(ablation) populated for all 3 families — nothing left to run by hand
except `pets_scorer.py` once ground truth exists. Verified with 2 new/
extended tests in `tests/test_judge.py` confirming real call counts
(7 + 1 + 3 = 11 per label), that both outputs land in the labelled copy
only, and that the mechanical output still gets written even when
Stage 2 itself is skipped. The original, fully manual path (separate
`build_payload.py --role pets_family` → `ingest_pets_response.py` →
`build_pets_output.py` calls) still exists and still works — this is
additive convenience, not a replacement.

**Tests:** 25 in `tests/test_pets_mapping_builder.py` (mapping/definitions
loading, every mechanical-OR edge case including the deliberate
over-firing demonstration and `restriction`'s exclusion, all 3 validators,
a real end-to-end ingest against a genuinely recorded episode), 6 new in
`tests/test_payload_builder.py` (role validation, full file/schema
structure, routing correctness, all 3 families build successfully).
`dpa.py`'s existing generic `test_every_registered_command_help_delegates_without_crashing`
covers both new CLIs automatically, no new test needed there.

### B. Journey context (compact per-step summary) — **implemented this turn**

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

**Implemented exactly as designed above:** `signals/dom_text.py` gained a
public `page_title()` (title tag, else first `<h1>`, else `""`);
`llm/payload_builder.py` gained `build_journey_context()` plus small
private readers for the masked DOM/computed-styles paths, and one line
(`evidence_summary["journey_context"] = build_journey_context(episode,
episode_dir)`) added uniformly to `build_payload()`, after the
role-specific dispatch, for **all three roles** (triage/attribute/
coordinator) — the user's own ask named only attribute/coordinator, but
excluding triage arbitrarily would have been inconsistent for zero
benefit, so all three get it. `forms` is read verbatim from
`episode.evidence.forms` (step 2's signal, never re-derived); `links`
reuses the existing computed-styles `tag=="a"` capture, never a second
DOM parse.

**Measurement the user asked for** ("report the expected tokens per call
on one existing episode") — run against a freshly recorded 3-step
episode (the same shape as `tests/test_payload_builder.py`'s own
`cancel_subscription` fixture), via `llm/payload_builder.py`'s existing
`_token_estimate()` heuristic (chars/4, text-only, excludes image
tokens — same caveats as every other dry-run estimate in this codebase):

| call | text chars | estimated tokens | screenshots |
|---|---|---|---|
| `journey_context` block alone (3 steps) | 1,375 | 344 | — |
| `triage` (full payload) | 11,188 | 2,797 | 3 |
| `attribute/complexity` | 19,473 | 4,868 | 3 |
| `attribute/information_hiding` | 19,299 | 4,825 | 3 |
| `coordinator` | 15,247 | 3,812 | 2 |

`journey_context` itself costs roughly 300-350 tokens on a 3-step
episode (~7-12% of a given call's total text tokens here, scaling
linearly with step count, not with which attribute/role is being
judged — it's the one block every call shares verbatim). The two
`attribute` rows are *information_hiding's own now-slightly-larger*
evidence (step 3's own `forms`/`submission_methods` addition, §2) next
to a role unaffected by that change (`complexity`), for a sense of scale
against each other, not a `journey_context`-isolated A/B (isolating that
would need reverting the wiring to re-measure a "before" state, which
isn't worth doing to production code just for one number — the isolated
1,375-char/344-token figure above already answers the question directly).

**Placement:** step 3, grouped with `ATTRIBUTE_EVIDENCE_MAP` per the
user's explicit revised order (it has no technical dependency on step 3's
own work — `forms.py`'s output, its one real data dependency, lands in
step 2 — but is sequenced here anyway). Item A's own evidence-summary
builder (step 4) will use it from day one rather than being built
without it and retrofitted.

**Known, disclosed gap not addressed this turn:** none of the three
prompt templates (`triage_prompt.v1.txt`, `attribute_prompt.v1.txt`,
`coordinator_prompt.v1.txt`) mention `journey_context` by name yet — the
data is in `evidence_summary.json` (which every prompt already tells the
reader to attach/paste), but a model reading only the prompt text itself
has no instruction pointing it at this new field specifically. Rewriting
3 prompt templates (with their own versioning, and several existing
tests asserting exact `prompt_version` strings) is real additional scope
beyond what was asked this turn — flagged here rather than silently
left incomplete.

**Effort cost (actual, not estimated):** one new pure helper
(`page_title`), one new builder function plus 4 small private readers in
`payload_builder.py`, a one-line wiring change, and 5 new tests plus the
measurement above. No new dependency, no schema migration (confirmed the
original estimate of "small-to-moderate" held).

---

## 10. Four pre-pilot fixes — implemented this turn, before any pilot site is recorded

### Fix 1: reasoning config parity with the PETs artifact's own ChatOpenAI

`llm/backends/openai_backend.py`'s `OpenAIBackend.generate_from_payload()`
defaults changed: `reasoning_effort` from `"minimal"` to `"low"`,
`max_tokens` (sent as `max_completion_tokens`) from `4096` to `20000` —
matching, not approximating, their browser-use 0.9.5 `ChatOpenAI` (which
treats any model whose name contains `"gpt-5"` as a reasoning model and
sends `reasoning_effort="low"` — that library has no `"minimal"` level,
so the prior default was never actually comparable to what the artifact
itself sends) and their `run_openai.py` (`max_completion_tokens=20000`
unconditionally). Both are module-level constants
(`DEFAULT_REASONING_EFFORT`/`DEFAULT_MAX_COMPLETION_TOKENS`), each
overridable per call or via `OPENAI_REASONING_EFFORT`/
`OPENAI_MAX_COMPLETION_TOKENS` env vars, resolved at CALL time (not
baked in at import time) via a private `_UNSET` sentinel distinct from
`None` (passing `reasoning_effort=None` explicitly still means "omit it
from the body," unchanged). Both values are now written into every
`usage.json` (`max_completion_tokens`, `reasoning_effort` keys) so a
real pilot run's reasoning config is auditable from the artifact alone.

**A real wiring gap found and fixed while making this land operationally,
not just as a changed default:** `llm/api_client.py::call_for_judgement()`
previously hardcoded `max_tokens=4096` and passed it EXPLICITLY to every
non-Anthropic backend's `generate_from_payload()` — which silently
overrode that backend's own default no matter what it was, including
this fix's new 20000. Fixed: `call_for_judgement`'s own `max_tokens`
default is now `None`; `_call_via_backend()` omits the kwarg entirely
when the caller didn't pass one, letting each backend's OWN default
govern. Anthropic's path (unaffected — still falls back to 4096 when
`None`) and `tcs_gpt4o`'s own default (also 4096) are both unchanged in
practice; only `openai` actually changes behavior, which is the point.
Without this, `judge.py`'s real runs would have kept sending
`max_completion_tokens=4096` regardless of the backend-level default
bump. Confirmed via `tests/test_api_client_backend_dispatch.py`'s
existing fake-backend tests, which still pass unmodified (its fake's own
`max_tokens=4096` default takes over identically to before).

**Confirmed 2026-11-20, with the user's go-ahead** — one small real call
per model against the trivial 1-field boolean schema used for every
prior reasoning-config probe in this plan (section 8):
- `gpt-5-2025-08-07`: `ok=True`, `output_json={"ok": true}`, 59 prompt /
  20 completion tokens.
- `gpt-5.6-luna`: `ok=True`, `output_json={"ok": true}`, 59 prompt / 14
  completion tokens.

Both models accept `reasoning_effort="low"` and return well-formed
output nowhere close to the 20000-token budget (no hidden-reasoning
exhaustion at this budget, for either model). No further verification
needed before judging a real site with these defaults.

Tests: `tests/test_openai_backend.py` — updated the two existing
`generate_from_payload` tests for the new defaults, added coverage for
env-var overrides and an explicit-argument override.

### Fix 2: salted-hash tags for non-form-input email/phone, enabling a real Conflicting-Information check

Form-input email/phone masking (`type="email"`/`type="tel"` fields,
`recorder/masking/dom_masker.py::_mask_form_fields`) is **unchanged** —
still the plain bare `[EMAIL]`/`[PHONE]` tag, per the explicit ask.

Every OTHER email/phone mention — a `mailto:`/`tel:` href's value, or a
free-text contact mention — now gets a **salted-hash** tag instead
(`recorder/masking/placeholders.py::salted_placeholder()`, e.g.
`"[PHONE#3fa1]"`: `sha256(salt + raw_value).hexdigest()[:4]`). Same real
value + same salt → the same tag, always; a different real value →
a different tag, with overwhelming probability. The salt is generated
once per episode (`InteractiveRecorderV2.__init__`, `secrets.token_hex(8)`),
threaded through every step's `mask_dom_for_step()` call, and stored in
the final episode's `privacy.masking_salt` (never the raw value it
hashed — a one-way SHA-256 input, so the stored salt alone cannot
recover anything). `schema/episode.v2.schema.json`'s `Privacy` def
gained the optional, nullable `masking_salt` field (null for a
pre-existing episode, or one recorded via the legacy v1
`recorder/browser.py` pipeline, which has no per-episode salt — that
pipeline's own `redact_text_span()`/`mask_dom_html()` calls pass no
salt, so their behavior is byte-for-byte unchanged).

`recorder/masking/masker.py::residual_pii_found()` and
`verify_masking.py::_scan_text()` both strip a salted tag
(`SALTED_PLACEHOLDER_PATTERN`) before running the PII regex scan — a
hex digest's own digits could otherwise, in rare cases, happen to look
phone/card-shaped and trip a false self-check failure on a
correctly-masked artifact.

**This is what makes `signals/submission_methods.py`'s own
same-type-different-value check possible at all** — the module's prior
docstring explicitly said comparing two mentions' real values across
pages ("Conflicting Information" in the PETs taxonomy) was undetectable,
since both masked to the identical bare token. Every entry
`detect_submission_methods()` returns for an email/phone mention now
carries `value_tag` (the hex digest) when one is present (never for
`webform`/`account` entries, which have no value to tag; never for a
legacy-v1-recorded episode, which has no per-episode salt). New
`find_conflicting_submission_values(entries)` — a pure, episode-wide
(not per-step) pass over `evidence.submission_methods` — flags a
`method_type` for which more than one distinct `value_tag` appears
anywhere in the episode. Wired into `journey/evidence_extractor.py`
(new `evidence.submission_value_conflicts` field, additive,
`schema/episode.v2.schema.json`'s new `SubmissionValueConflict` $def).

**Disclosed, not yet closed:** `submission_value_conflicts` is computed
and stored but not yet routed into `llm/payload_builder.py`'s
`ATTRIBUTE_EVIDENCE_MAP`/evidence-summary builders the way
`forms`/`submission_methods` already are (section 2/3 above) — so
today a human (or a future step) has to read it from the stored episode
JSON directly; the pattern judge/mechanical-OR ablation calls don't yet
see it as evidence for Conflicting Information. Flagged as a real gap
rather than silently left half-wired, since it's additional scope beyond
"update submission_methods.py so its check compares these tags."

Tests: `tests/test_dom_masker.py` (7 new — salt-none vs salt-given,
same-value-same-tag, different-value-different-tag, different-salt-
different-tag, form-input stays bare), `tests/test_submission_methods.py`
(7 new — bare-tag-no-value_tag, salted-tag extraction from text and
href, no-conflict, conflict-across-steps, untagged-entries-never-conflict,
email/phone conflicts tracked independently), `tests/test_interactive_v2_e2e.py`
(updated the existing PII-redaction test for the new salted format,
added a `masking_salt`-is-populated assertion), `tests/test_masker.py`/
`tests/test_verify_masking.py` (existing suites re-verified green; the
self-check fix has no dedicated new test since no existing or
newly-written fixture's hash happens to collide with a phone/card
shape — the fix is defensive, not exercised by a reproducible example).

### Fix 3: ground-truth scorer — missing predictions scored, not excluded; coverage/completion table; name normalization

`journey/pets_scorer.py::score()` — the prior, DELIBERATE "a ground-truth
row with no matching prediction is excluded from every count" behavior
(section 6a above) is corrected: a missing prediction is now scored as
the tool's own `"not_found"` (a ground-truth `"found"` row becomes a FN;
a ground-truth `"not_found"` row becomes a TN). `missing` is still
returned, now purely informational. Rationale for the reversal: the
prior behavior silently rewarded a tool for producing no output at all
on the patterns it would have gotten wrong — "said nothing" and "said
not_found and was right" are different real events, and a tool that
systematically fails to produce output must not score better than one
that tried and failed.

Pattern-name matching is now case/whitespace-tolerant
(`_normalize_pattern_key()` — collapses whitespace runs, casefolds) —
`score()` builds a normalized lookup from whatever `predictions` dict
it's given, so a model's own formatting drift on a pattern name never
produces a spurious "missing" row regardless of which loader (or a
hand-built dict) produced it; `load_ground_truth()`'s own vocabulary
check is likewise normalization-tolerant now. Status matching
(`_normalize_status()`) is now also case/whitespace-tolerant (`"Found"`,
`" FOUND "`), not just exact-string `"found"` vs. anything else — `"not
found" == "not_found"` was already true before this fix (anything not
literally `"found"` already became `"not_found"`), so this specific
equivalence needed no code change, just confirmation (see the new
`test_normalize_status_is_case_and_whitespace_tolerant`).

New coverage/completion report, per `(tool, model)`:
`compute_our_coverage()`, `compute_our_mechanical_coverage()`,
`compute_their_coverage()` — `{sites_attempted, sites_with_output,
sites_missing_output, verification_issue_blocked_runs,
verification_issue_blocked_sites}`. Built on a shared private iterator
(`_iter_our_result_files()`/`_iter_their_result_files()`, refactored out
of the existing predictions loaders) so the coverage tally and the
predictions loader read the exact same on-disk shape once, not twice.
`pets_scorer.py`'s CLI now computes and attaches `coverage` to every
run's report (printed, and included in `--out`'s accumulated JSON).

Tests: `tests/test_pets_scorer.py` — 2 new tests replace the old
"excluded" test (now FN/TN), 2 new normalization tests, 1 new fix-4 test
(below), 4 new coverage tests (their-tool sites-with/without-output,
their-tool blocked-runs/sites, our-tool against a real labelled copy,
our-mechanical against the base episode) — all passing against real
on-disk fixtures, not just synthetic dicts, for the coverage functions.

### Fix 4: reject three few-shot-example sites from the pilot set

`journey/pets_scorer.py::FEW_SHOT_EXAMPLE_SITES = frozenset({"wealthfeed.com",
"thedatagroup.com", "truthfinder.com"})` — these three domains appear in
the PETs-comparison artifact's own few-shot prompt examples, so scoring
it against one would measure recognition of a rehearsed case, not
generalization. `load_ground_truth()` now raises `ScorerError` if any
row's `site` (case-insensitive) is one of these three — fails loudly at
CSV-load time, before any scoring happens, for whichever teammate labels
the CSV. The pilot runbook (section 6 above) also states the rule in
prose, since a wasted RECORDING (before any ground truth exists to
reject it) can't be caught by this code path at all — only a human
choosing the 5 sites can prevent that.

Test: `tests/test_pets_scorer.py::test_load_ground_truth_rejects_a_few_shot_example_site`.

### Full suite

All four fixes landed together; `python3 -m pytest` run clean across the
whole suite (no regressions in `tests/test_browser.py`/
`tests/test_browser_probe.py` for the legacy v1 masking path, which this
turn's fix 2 deliberately leaves behaviorally unchanged).

**CLAUDE.md check:** no violation. Entirely inside Layer 4's existing
payload-building code, reading only already-masked artifacts it already
reads; no new LLM call, no new layer. One thing to watch, not a rule
violation: don't let the `links`/`forms` extraction duplicate logic that
already lives in step 2's `signals/forms.py`/computed-styles capture —
reuse those outputs rather than re-implementing extraction a second time,
consistent with this codebase's own stated reason for
`signals/dom_text.py` existing ("shared once instead of five times").

---

## 11. Automated browsing: replay the PETs agent's trajectory — **implemented 2026-11-21**, approved by the user

Implemented as planned below, including §0.1's "fix both" decision and
§11.6a's two-tier novel-findings evaluation. New: `journey/pets_trajectory.py`,
`recorder/replay.py`, `journey/novel_findings.py`, `replay_pets.py`,
`compare_site.py`, `extract_novel_findings.py`, `score_novel_findings.py`,
`novel_findings_annotation.template.csv`, 4 schema additions
(`Action.source_label`, `Step.capture_excluded`/`exclusion_reason`,
`Episode.collection_mode` enum, `Episode.replay_source`), the
`interactive_v2.py` exclusion-check fix, and `ARCHITECTURE.md`/`CLAUDE.md`
updates disclosing `recorder/replay.py` as the one exception to "no
autonomous browsing." A real bug was caught and fixed before any test
ran against real data: merging the 3 passes by full run-directory PATH
sorted by family name alphabetically, not by timestamp (fixed to sort
by the directory's own basename). Verified against the real
rocketreach.co fixture: all 3 passes converge on exactly 4 distinct
URLs, matching a by-hand check of the raw `urls.txt` files. Full suite
(1135 tests) passes; ruff clean on every touched file. No paid API
call was made anywhere in this work.

New requirement: our tool must browse automatically and see the SAME
pages as the PETs tool, by replaying its own recorded trajectory rather
than driving a browser with an LLM agent of our own. Sources read for
this section: `recorder/interactive_v2.py` (full), `recorder/exclusion.py`,
`recorder/evidence_probe.py`, `recorder/network_capture.py`,
`recorder/masking/masker.py`, `journey/privacy.py`, `journey/pets_scorer.py`,
`schema/episode.v2.schema.json`, `ARCHITECTURE.md`, `config/settings.py`,
`config/exclusion_rules.py`, `record.py`, `dpa.py`, and, from the PETs
artifact, `prompts/few_shot_role_prompting_with_CoT/run_openai.py` and a
real run's output tree at
`agent_output/rocketreach.co/{sneaking,interface_interference,obstruction}_few_shot_role_prompting_with_CoT/gpt-5/<ts>/{urls.txt,action_names.txt,model_actions.json,action_history.json,final_result.json}`.

### 0. Four things found during research that change the plan

1. **`recorder/exclusion.py::is_excluded()` is never called by
   `recorder/interactive_v2.py`.** CLAUDE.md's "Interactive Recording
   Mode" section states "the exclusion check still applies in
   interactive mode" as if this already works — it doesn't; only the
   legacy v1 `recorder/browser.py` pipeline calls it today. This is a
   real, pre-existing gap between CLAUDE.md's contract and the actual
   code, independent of this feature. Replay mode genuinely needs a
   working exclusion check (an automated process has no human judgment
   to avoid navigating to a payment page the PETs agent itself may have
   touched) — see §2 below for where this lands. **Open question for
   you:** fix the same gap in `interactive_v2.py` while touching this
   code, or leave that pre-existing bug exactly as-is and only make
   replay mode correct? Recommend fixing both (one extra `is_excluded()`
   call site, low risk), but flagging rather than silently bundling it.
2. **`action_history.json` is not valid JSON** — it's Python's `repr()`
   of the action list (single-quoted strings, `DOMRect(...)`/
   `DOMInteractedElement(...)` objects with no `__repr__` that round-trips
   through `json.loads` or even `ast.literal_eval`). `model_actions.json`
   in the same run directory IS valid JSON and carries the same action
   sequence, except `interacted_element` is itself a STRING containing
   that same Python repr (e.g. `"DOMInteractedElement(... attributes={'href': '/privacy'} ...)"`)
   — structured fields (`href`, visible text) have to be regex-extracted
   from that string, not parsed. This tool will read `model_actions.json`
   only; `action_history.json` is left untouched as a human-readable
   cross-reference, never fed to `json.loads` anywhere in this codebase.
3. **`urls.txt` does not have one line per action.** A real example
   (rocketreach.co, `sneaking` pass): 37 actions in `action_names.txt`
   / `model_actions.json`, only 12 lines in `urls.txt`. The PETs agent
   opens the privacy-policy link in a NEW TAB and repeatedly `switch`es
   between it and the original tab; `urls.txt` records the active tab's
   URL at specific checkpoints, not every action. This means action
   labelling (the "PETs action that led there" ask) can only be
   best-effort — see §3.
4. **No `compare-site` command exists anywhere in this codebase today**
   (`grep` across the repo: zero matches). This plan treats it as a NEW
   command to design and build, not an update to something that already
   exists — see §6.

### 1. Input parsing: `journey/pets_trajectory.py` (new, Layer 2, pure — no Playwright, no LLM, no file WRITES)

Mirrors `journey/pets_scorer.py`'s own split between "parse the PETs
artifact's output" (pure, testable without a browser) and "drive our own
pipeline" (Layer 1/4) — reuses `pets_scorer.py`'s existing
`_THEIRS_RUN_TYPE_SUFFIX`/latest-timestamp-wins glob pattern rather than
re-deriving it a second time (small shared helper factored out of
`journey/pets_scorer.py::_iter_their_result_files()` into something both
modules call, e.g. `latest_timestamped_run_dir(run_type_dir, model)`).

- `read_urls_txt(run_dir) -> List[str]`: raw lines, unfiltered, in
  order — exactly what's on disk, no interpretation. This is what gets
  shown as the "per-pass list" in the report (full transparency).
- `read_model_actions(run_dir) -> List[Dict]`: `json.load`s
  `model_actions.json`. Never touches `action_history.json`.
- `normalize_url(url) -> Optional[str]`: strips the `#fragment`, returns
  `None` for `about:blank` and any `chrome://` URL (case-insensitive) —
  exactly the two literal rules asked for. Deliberately does **not**
  normalize `www.` vs bare domain or a trailing slash (rocketreach.co's
  own `urls.txt` opens with `https://www.rocketreach.co` then
  `https://rocketreach.co/` as its very next line — these are left as
  two distinct URLs; collapsing them would be guessing at a redirect
  relationship the raw data doesn't actually assert, and no such rule
  was asked for).
- `merge_pass_urls(passes: Dict[str, List[str]]) -> List[str]`: passes
  keyed by family (`sneaking`/`interface_interference`/`obstruction`),
  concatenated in **ascending run-directory-timestamp order** (the
  chronological order the three independent agent runs actually
  happened in, not a fixed family order), each normalized, then
  globally de-duplicated keeping first occurrence. This is the literal
  "ordered, de-duplicated" list the ask describes.
- `label_for_url(normalized_url, model_actions) -> Optional[str]`:
  best-effort only, exactly per the "when known" qualifier in the ask.
  Walks `model_actions` in order; a `navigate` action's own `url` is an
  exact match attempt; a `click` action's `interacted_element` string
  is regex-scanned for `'href': '([^']*)'` and resolved against the
  current base URL. The FIRST unconsumed action whose resolved URL
  matches is consumed and its label returned (`"navigate"`, or
  `"click: <href or visible text>"`); if nothing matches, `None`. Given
  finding 3 above, this will often be `None` for a page re-visited via
  a tab `switch` rather than a fresh navigate/click — disclosed as a
  real limit (§7), not hidden.
- `build_merged_trajectory(pets_run_root, domain, model) -> Dict`: the
  one function `replay-pets` (§2) and `compare-site` (§6) both call —
  `{"per_pass": {family: {"run_dir", "raw_urls", "labelled_urls"}},
  "merged": [{"url", "source_label", "source_family"}], "warnings": []}`.
  A `warnings` entry is added per family with no run directory found for
  this `(domain, model)` (not a hard failure — a tool run that was never
  made for one family shouldn't block replaying the other two).

### 2. Navigation: `recorder/replay.py` (new, Layer 1)

**Design decision (mine, disclosed, not asked as a question): does NOT
refactor `recorder/interactive_v2.py`'s own `_capture_step()`.** Instead
it calls the exact same underlying Layer-1 primitives that function
already calls — `recorder.dom.extract_dom`, `recorder.screenshot.capture_screenshot`,
`recorder.evidence_probe.capture_interactive_elements`,
`recorder.masking.masker.mask_dom_for_step`/`mask_screenshot_for_step`,
`recorder.network_capture.NetworkCapture`, `recorder.exclusion.is_excluded`
— so "the same capture path" is true at the level of shared, tested
primitives (same masking, same privacy self-check, same exclusion rule,
same evidence-probe capture), without touching the existing, working,
heavily-tested interactive hot loop. Rejected alternative: extracting a
shared `capture_page_state()` core both modules call — more DRY, but a
real risk to `interactive_v2.py`'s existing test suite for a feature
that doesn't need it; the small amount of glue duplicated here (~40
lines, the same order of operations `_capture_step` already has) is a
better trade.

**What it does, one browser session per `replay-pets` invocation:**
1. Launches Chromium **matching the PETs run's own browser profile**,
   not `interactive_v2.py`'s `DESKTOP_VIEWPORT` (1440×900) default:
   `viewport={"width": 1920, "height": 1080}`, `locale="en-US"`,
   `user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"`
   — the exact string in their `run_openai.py`'s `BrowserProfile`.
   `headless` defaults to `True` here (unlike `interactive_v2.py`'s
   `False` default) — there is no human to show a window to; `--headed`
   available for debugging.
2. For each URL in the merged list, in order:
   - `is_excluded(url)` check FIRST — if excluded, record a step with
     `capture_excluded=True` and no navigation at all (no screenshot,
     DOM, network, masking even attempted), identical in spirit to
     CLAUDE.md's existing URL-list-mode rule, now ALSO true for replay
     (and, per §0.1, newly true for interactive mode if that fix is
     approved too).
   - Otherwise: `page.goto(url, wait_until="networkidle", timeout=...)`,
     then `page.wait_for_timeout(settle_seconds * 1000)` (default 10.0,
     `--settle-seconds` override) — matches their own
     `wait_for_network_idle_page_load_time=10.0` setting exactly.
   - A `goto` that raises (timeout, DNS failure, a hard redirect to a
     different URL than requested) does NOT abort the whole replay —
     the step is still captured with `capture_error` set, and the
     actual resulting URL (`page.url` after the attempt, or the
     exception text) is compared against the expected one; a mismatch
     beyond a fragment difference is recorded as a `redirect_mismatch`
     warning in the step and surfaced in the CLI's final summary (the
     "flag any URL that fails or redirects differently" ask).
   - Capture: `extract_dom`, `capture_screenshot` (to the same
     `raw_tmp_dir`-then-masked-then-written pattern `interactive_v2.py`
     uses — raw screenshot/DOM never touch the episode folder),
     `capture_interactive_elements` (computed styles, same
     `text_decoration_line` capture `signals/link_affordance.py` needs),
     `NetworkCapture.drain()` (one `NetworkCapture` per page, attached
     once at session start, drained after each settle — CDP-level,
     independent of navigation, so this is unchanged from
     `interactive_v2.py`'s own per-tab wiring).
   - Masking: `mask_dom_for_step(page, dom_html, field_denylist,
     masking_salt)` — the SAME per-episode salt mechanism from
     fix 2 (§10), generated once per replay episode exactly like
     `InteractiveRecorderV2.__init__` does.
   - Privacy gate: same as `interactive_v2.py`'s REAL behavior (not
     `journey/privacy.py`'s unused `find_privacy_violations`/
     `validate_step_privacy` — confirmed those are never actually
     called by the interactive path either, only imported for the
     `PrivacyValidationError` class) — `masker.residual_pii_found()` on
     the masked output; `--strict` aborts the whole replay the same way
     `privacy.strict` aborts an interactive session.
   - No overlay injection (`add_init_script`), no JS trigger-queue
     polling, no click-capture — there is nothing to observe since
     nothing is clicked; each URL produces exactly one step,
     `action.type = "open_page"`.
3. One step per URL, written via the SAME `steps.jsonl`-append +
   `episode_meta.json`-rewrite durability pattern as `interactive_v2.py`
   (crash mid-replay leaves a recoverable partial episode, same
   `recover_incomplete_episode()` already handles — confirmed it only
   reads `episode_meta.json`/`steps.jsonl` generically, no interactive-
   only assumption blocks reusing it here).

### 3. Schema additions (additive only, `schema_version` unchanged)

- `Action.source_label` (new, optional, `["string", "null"]`): "the PETs
  action that led here, when known" (§1's `label_for_url`). Null for
  every existing/interactive-recorded step. Chosen over repurposing
  `Action.selector` (which means "what WE clicked," not "what they
  clicked to get this page we're now just opening") or trying to shoehorn
  this into a `target_text` field the v2 schema's `Action` $def doesn't
  actually have (CLAUDE.md's worked example schema was the ORIGINAL v1
  design; v2's real `Action` shape is `{type, selector, bounding_box,
  input_redacted}` only — confirmed by reading the schema file directly,
  not assumed from CLAUDE.md's example).
- `Episode.collection_mode` enum grows from `["manual"]` to
  `["manual", "replay"]` — its own description already says "expected to
  grow in a later, still-additive schema revision"; this is that
  revision.
- `Episode.replay_source` (new, optional, nullable object): `{pets_run_root,
  pets_model, source_runs: {sneaking, interface_interference, obstruction:
  <run_dir or null>}, replayed_at}` — "episode metadata: navigation_source,
  the source run folders, the PETs model, and the replay timestamp" from
  the ask. `navigation_source` itself is redundant with
  `collection_mode="replay"` plus this block's presence, so it's folded
  into one field (`pets_run_root`) rather than a separate boolean/string
  that would just restate `collection_mode`.
- No change to `Step`/`Evidence`/`Privacy` beyond what fix 2 (§10)
  already added (`masking_salt`).

### 4. CLI: `dpa.py replay-pets`

```bash
python3 dpa.py replay-pets <domain> --pets-run-root "<path>/agent_output" \
    --model <gpt-5-2025-08-07|gpt-5.6-luna> --goal ccpa_right_to_access \
    [--operator <name>] [--settle-seconds 10] [--headed] [--strict] \
    [--dry-run] [--config path]
```
`--dry-run`: runs §1 only (parses, merges, prints per-pass + merged lists
and any warnings) — no browser, no storage write, free. This is how you
verify the merged list BEFORE spending any browse time, and is also the
thing `compare-site` (§6) re-runs to show "what theirs saw" without
needing a second code path. `<domain>` is the bare domain, matching
`agent_output/<domain>/` exactly (same convention `pets_scorer.py`
already uses). Episode id is a fresh `episode_<ts>Z` (same format
`record.py::_new_episode_id()` generates) — a replay is an original
recording, not a labelled copy of an existing one; `judge.py`'s
`--label` copying is unrelated and untouched.

**Model pairing, by construction, not by code enforcement:** a replay
episode is already tied to one `--model` at record time (you only ever
replay ONE model's trajectory per invocation), so "judge the gpt-5
replay episode with gpt-5, the luna replay episode with luna" falls out
naturally — there's no code path that would let you accidentally judge
a gpt-5 replay with `--model gpt-5.6-luna` and not notice, because the
episode itself only has one `replay_source.pets_model` to look at.
Proposed small guard: `judge.py` prints (not blocks on) a warning if
`--model` differs from `episode.episode.replay_source.pets_model`, for
the rare deliberate-mismatch case.

**Decision (confirmed by the user 2026-11-20): fix both.** §0.1's
`interactive_v2.py` exclusion gap is fixed in the same turn as
`recorder/replay.py`'s own exclusion check — one additional
`is_excluded()` call site in `_capture_step`'s navigation path (the step
dict gets `capture_excluded`/`exclusion_reason` fields set and
screenshot/DOM/network capture skipped entirely for an excluded URL,
matching the URL-list-mode behavior CLAUDE.md already documents for v1).
Covered by a new test in `tests/test_interactive_v2_e2e.py` (navigating
to a URL matching a configured exclusion pattern produces no
screenshot/DOM, same assertions `tests/test_exclusion.py` already makes
for the v1 path) alongside the equivalent new test for
`recorder/replay.py`.

### 5. Pipeline per site (unchanged downstream of replay)

```bash
python3 dpa.py replay-pets upscapital.com --pets-run-root "<path>/agent_output" --model gpt-5-2025-08-07 --goal ccpa_right_to_access --dry-run   # preview first
python3 dpa.py replay-pets upscapital.com --pets-run-root "<path>/agent_output" --model gpt-5-2025-08-07 --goal ccpa_right_to_access              # -> episode_id
python3 dpa.py extract-evidence <episode_id>
python3 dpa.py run-attributes <episode_id>
python3 dpa.py judge <episode_id> --model gpt-5-2025-08-07 --label gpt5 --backend openai
python3 dpa.py compare-site upscapital.com --pets-run-root "<path>/agent_output" --model gpt-5-2025-08-07
```
Nothing downstream of `replay-pets` changes — `extract-evidence`,
`run-attributes`, and `judge` already treat any schema-v2-valid episode
identically regardless of how it was recorded (confirmed none of the
three has an interactive-only assumption; they all read
`episode.json`/`steps.jsonl` off disk generically).

### 6. `compare-site` (new command — see §0.4)

```bash
python3 dpa.py compare-site <domain> --pets-run-root "<path>/agent_output" --model <model> \
    [--ground-truth path] [--storage path]
```
A thin orchestration layer, not new scoring logic:
- "Theirs" URL list: `journey/pets_trajectory.py::build_merged_trajectory()`
  — the SAME function `replay-pets --dry-run` uses, so there is exactly
  one code path that decides what "the pages PETs saw" means.
- "Ours" URL list: the replay episode for `(domain, model)` — scans
  `storage/` for a base (non-`__label`) episode whose
  `episode.replay_source.pets_model == model` and `site_domain == domain`
  (same base-vs-labelled-copy skip `journey/pets_scorer.py::_site_episode_dir()`
  already does, extended to also match on model since now more than one
  replay episode can exist per site) — then reads its `steps[].page_url_redacted`
  in order.
- Prints both lists side by side with a simple diff: URLs theirs saw
  that ours is missing (excluded, failed, or a `switch`-only revisit
  §0.3 never gave a distinct `urls.txt` line to replay in the first
  place), and vice versa — this is the "so I can verify they match"
  check from the ask.
- If `--ground-truth` is given: calls `journey/pets_scorer.py::score()`
  for `ours`+this model and `theirs`+this model (reusing
  `load_our_results()`/`load_their_results()` unchanged). **Printed as
  one row per PATTERN (all 10), not per family** — `pets_scorer.py`'s
  own `_print_report()` today only prints per-family/overall, which
  hides exactly the thing a comparison command needs to show (found
  during the plan review for this section): a `theirs | ours | ground
  truth` row per pattern name, family/overall rollups printed below
  that, not instead of it. (`pets_scorer.py`'s own existing console
  output is untouched — this per-pattern table is new, specific to
  `compare-site`, built from the SAME `report["per_pattern"]` dict
  `score()` already computes and already writes to `--out`, just never
  printed before.)

### 6a. Novel findings: two-tier evaluation (added per discussion — not just accuracy, also "did we find something they structurally can't")

**The problem this solves:** §6's pattern table (and `pets_scorer.py`
generally) can only ever compare agreement on the SAME 10 PoPETs
pattern names, by construction — neither tool's output in that path can
show something new. Separately, this tool already runs a `coordinator`
role on every judged episode (independent of the PETs-comparison work
entirely) that names patterns in OPEN vocabulary
(`journey/verdict_output_builder.py::coordinator_pattern_combinations()`
— free-text `pattern_name`/`description`, built from which attributes
co-fired in the same `ui_region`). That output is the actual answer to
"can we detect something the PoPETs taxonomy has no slot for" — it's
just never been surfaced or evaluated.

**Why a raw count is not good enough for a paper:** an unvalidated
"found N more patterns than they did" claim is exactly the kind of
thing a reviewer reads as unverified LLM output / hallucination risk,
not a finding. Two admission rules, enforced before anything is called
a "candidate":
1. **Grounding filter:** a `pattern_combinations` entry with
   `visual_claim_unverified: true` is excluded outright — the
   coordinator's response schema has no evidence-pointer mechanism for
   this role (§9 item A's own disclosed gap, `llm/payload_builder.py`'s
   `_coordinator_response_schema()` docstring), so an entry that makes
   an unverified visual claim has no evidence trail at all and isn't
   admissible as a finding.
2. **Human classification, same rigor as ground-truth labeling:** every
   grounded candidate still needs a human annotator's judgment —
   automated semantic-similarity matching against the 10 PoPETs
   definitions would itself be an unvalidated claim, so this is
   deliberately a manual step, same as labeling `ground_truth_pets_comparison.csv`
   already is.

**New: `novel_findings_annotation.template.csv`** — one row per
candidate finding, same "starter template for teammate review" pattern
as §6's own ground-truth CSV (§6a under "## 6. Pilot execution" above):
```
site,model,episode_id,ui_region,pattern_name,description,attributes,classification,overlaps_pattern,annotator,date,notes
rocketreach.co,gpt5,episode_...,cancel_flow,"obstructed cancellation with visual steering","...",asymmetry;deception,,,,, 
```
- `classification`: blank until annotated; one of `novel` (genuinely
  not represented in the PoPETs 10-pattern taxonomy),
  `overlaps_existing` (the same real issue as one of the 10, just named
  differently — itself a citable finding about taxonomy coverage, not
  a loss), or `noise` (annotator judges this isn't a real, distinct
  issue).
- `overlaps_pattern`: required when `classification=overlaps_existing`,
  validated against the same real 10-pattern vocabulary
  `load_ground_truth()` already validates against
  (`load_pets_attribute_mapping()`); must be blank otherwise.
- `attributes`: semicolon-joined attribute ids, for the annotator's own
  context — never re-derived or re-judged by code.

**New: `journey/novel_findings.py`** (Layer 2, same placement as
`pets_scorer.py` — file I/O only, no LLM, no Playwright):
- `extract_candidate_novel_findings(episode) -> List[Dict]` — calls the
  EXISTING `coordinator_pattern_combinations(episode)`, applies the
  grounding filter (drops `visual_claim_unverified: true`), returns the
  rest as plain dicts. No new LLM call, no new judgement — purely
  filtering what already exists on disk.
- `write_novel_findings_template(path, site, model, episode_id, findings)`
  — appends starter rows (classification/overlaps_pattern/annotator/date
  blank), idempotent accumulation into one shared CSV across episodes/
  sites, same convention `pets_scorer.py`'s `--out` already uses.
- `load_novel_findings_annotations(path) -> List[Dict]` — validates
  `classification` is one of the 3 values and `overlaps_pattern` is
  present iff `classification == "overlaps_existing"` and is a real
  pattern name, failing loudly at load time (same convention as
  `load_ground_truth()`).
- `summarize_novel_findings(rows) -> Dict` — `{"novel": N,
  "overlaps_existing": N, "noise": N, "total": N, "by_overlaps_pattern":
  {pattern_name: count}}`, overall and per (site, model) — THE number
  for the paper: "of N grounded candidate findings beyond the shared
  taxonomy, X were independently confirmed as genuinely novel, Y were
  existing PoPETs patterns under a different name, Z were rejected as
  unsupported."

**CLI:**
```bash
python3 dpa.py extract-novel-findings <episode_id> --site <domain> --model <label> --out novel_findings_candidates.csv
# -> teammates fill in classification/overlaps_pattern/annotator/date by hand
python3 dpa.py score-novel-findings novel_findings_candidates.csv --out novel_findings_report.json
```
Both free (no LLM call) — `extract-novel-findings` only reads an
already-ingested coordinator response; `score-novel-findings` is pure
CSV aggregation, same shape as `pets-scorer`.

**`compare-site` gets a third section** (after §6's URL diff and
per-pattern table): the grounded candidate list for that episode,
printed plainly if no annotation exists yet ("N candidate finding(s)
extracted (M visual-claim-unverified entries excluded) — not yet
classified; run extract-novel-findings then annotate before citing
these"), or the classification counts if a
`--novel-findings-report path` is passed.

### 7. Limits to report, not hide (the ask's own list, plus what was found)

- Interactive states (opened dropdowns, filled fields, a multi-tab
  `switch` with no fresh URL) are not reproduced — only distinct pages
  with their own URL are. A page the PETs agent only ever saw by
  switching back to an already-open tab, never by a fresh `navigate`
  CLICK, is invisible to `urls.txt`'s own ledger just as much as to
  ours — this is a limit of the SOURCE DATA, not something a smarter
  replay could recover.
- A URL needing a login/session, or a SPA state with no distinct URL,
  may not replay correctly — flagged per-URL (`capture_error`/
  `redirect_mismatch`) and summarized at the end of the `replay-pets`
  run, never silently skipped without a trace.
- Action-label correlation (§1) is best-effort and frequently `None`
  (§0.3) — disclosed in `source_label`'s own schema description, not
  oversold as a reliable action-to-page mapping.
- `action_history.json` is unusable programmatically (§0.2) — a
  limitation of the PETs artifact's own output, not something this tool
  can fix; `model_actions.json` is the only machine-readable source.
- Replay's browser fingerprint (viewport/locale/UA) matches their
  `BrowserProfile`, but NOT their `stealth=True` flag, Chrome args
  (`--disable-blink-features=AutomationControlled` etc.), or persistent
  per-run Chrome profile dir — a site with bot-detection that
  distinguishes on those signals could still render differently for us
  than it did for them even on an identical URL. Disclosed, not fixed —
  replicating `stealth=True`'s actual fingerprint-patching behavior
  would mean depending on `browser-use`'s own patches, well beyond this
  ask's scope.
- §6a's "candidate novel finding" is exactly that — a candidate, not a
  confirmed finding. `extract-novel-findings`'s own output/CSV header
  says so explicitly; `score-novel-findings`'s numbers are only as good
  as the annotation behind them, same disclosure every ground-truth
  number in this plan already carries.

### 8. Tests (per repo convention — real fixture data, no paid API call)

`tests/fixtures/pets_trajectory_rocketreach/{sneaking,interface_interference,obstruction}/{urls.txt,model_actions.json}`
— the REAL files copied verbatim from the rocketreach.co gpt-5 run
(manually content-checked before proposing this: contains only
`privacy@rocketreach.co`, the SITE'S OWN published contact address, and
`test.ca.consumer@example.com`, an obviously-synthetic
`@example.com` test persona the PETs agent itself typed — no real
third-party PII in either file). Covers:
- `journey/pets_trajectory.py`: `normalize_url` (fragment-strip,
  about:blank/chrome:// drop), `merge_pass_urls` (real 3-pass merge
  against the fixture — asserts the exact merged order and that
  known duplicates like `/privacy` collapse to one entry),
  `label_for_url` against real `model_actions.json` content (asserts at
  least the first `navigate` resolves, and that a `switch`-only
  revisit correctly comes back `None` rather than a wrong guess),
  `build_merged_trajectory` end-to-end against the fixture tree.
- `recorder/replay.py`: same local-HTTP-fixture-server convention
  `tests/test_interactive_v2_e2e.py` already uses (no real network
  call) — exclusion check skips a configured URL with no capture
  attempted, a `goto` failure is captured as `capture_error` not a
  crash, masked DOM/screenshot land in the episode folder exactly like
  `interactive_v2.py`'s own output shape, `action.type == "open_page"`
  and `source_label` populated when `label_for_url` found one.
  `--dry-run` never launches Chromium (assert no browser-related mock
  call happens).
- `dpa.py replay-pets`/`compare-site`: CLI-level smoke tests (`--help`
  delegates, `--dry-run` output shape) — no real site navigation in the
  test suite itself (that would need a live site), matching how
  `tests/test_judge.py`/`tests/test_dpa_cli.py` already draw this line
  for commands that ultimately need something external.
- `journey/novel_findings.py`: synthetic `pattern_combinations`-shaped
  fixtures (no real episode needed) — `extract_candidate_novel_findings`
  drops a `visual_claim_unverified: true` entry and keeps the rest;
  `load_novel_findings_annotations` rejects an unknown `classification`
  value, rejects `overlaps_existing` with no `overlaps_pattern`, rejects
  a typo'd `overlaps_pattern` against the real vocabulary, accepts
  `novel`/`noise` with `overlaps_pattern` blank; `summarize_novel_findings`
  counts correctly across a mixed set including >1 site/model; CLI
  `--out` accumulates idempotently, same convention as `pets_scorer.py`'s
  own test for that behavior.

### 9. `ARCHITECTURE.md` / `CLAUDE.md` updates

`ARCHITECTURE.md` line 8 currently states, unconditionally: "No stage
drives a browser autonomously; recording is always human-driven." This
becomes the SAME kind of disclosed, scoped exception
`attribute_agents/` already is (§"Two packages were added beyond..."
paragraph): a new short paragraph naming `recorder/replay.py` as the
one deliberate exception — it drives a browser, but only by replaying
an externally-recorded URL sequence it did not choose and cannot
deviate from, never by its own autonomous decision-making — plus a row
in Layer 1's own table. `CLAUDE.md`'s "Interactive Recording Mode"
section gets an explicit new rule stated alongside its existing
"DO NOT auto-navigate... the recorder is passive" line: that rule
constrains `interactive_v2.py` specifically; `recorder/replay.py` is a
separate, disclosed mode documented in `ARCHITECTURE.md`, with its own
non-negotiable constraint (navigate ONLY to URLs from a parsed, already-
recorded trajectory file — never a URL it decided to visit on its own,
never a URL from a live model call).

### 10. Effort estimate

New: `journey/pets_trajectory.py` (~150 lines + the small shared
glob-helper extraction from `pets_scorer.py`), `recorder/replay.py`
(~150 lines), `journey/novel_findings.py` (~100 lines),
`replay_pets.py` + `compare_site.py` + `extract_novel_findings.py` +
`score_novel_findings.py` CLI scripts + 4 `dpa.py` entries, 3 schema
`$defs`/property additions, a new `novel_findings_annotation.template.csv`,
2 doc updates. Roughly comparable to step 6's `link_affordance.py` +
`judge.py` automation turn (§"Revised order" step 6) in size, plus two
new modules being genuinely new logic (URL merge/dedup/label
correlation; novel-finding extraction/classification/scoring) rather
than wiring onto an existing signal.

**Not implemented yet — waiting for your approval, per your own
instruction.** §0.1's open question is resolved (see §4's "Decision"
note: fix `interactive_v2.py`'s exclusion gap in the same turn). §6a
(novel findings, two-tier evaluation) reflects the 2026-11-20 discussion
on what makes a defensible research-paper claim: shared-taxonomy P/R/F1
(existing `pets_scorer.py`, unchanged) plus a separately-annotated
novelty breakdown (new), never a raw unvalidated count. Nothing else in
this plan is still open.

---

## 12. Two replay capture-gap fixes — implemented 2026-11-21 (zs.com, vrtcal.com, tunnldata.com)

Found while preparing to replay three new sites their tool has finished
(gpt-5-2025-08-07 and gpt-5.6-luna): replay mode had two real capture
gaps neither fix-1-through-11 ever exercised.

**PDF capture** (`recorder/pdf_capture.py`, new) — vrtcal.com's policy
PDFs (`PrivacyPolicy-Advertising.pdf`, `PrivacyPolicy-Corporate.pdf`,
`subject-access-request-policy.pdf`). A replayed URL serving
`application/pdf` previously had nothing meaningful captured for it —
`extract_dom`/`capture_screenshot` are both Playwright-page-based and
have no real document to read once Chromium turns a direct PDF
navigation into a download (confirmed empirically: `page.goto()` itself
raises `"Download is starting"` and never returns a `Response` at all;
real HTTP PDFs behave the same as a local `file://` one). `pypdf` for
per-page text + clickable link annotations; PyMuPDF (`fitz`, already
installed, now declared in `requirements.txt` alongside `pypdf`) only
for page-image rasterization — pypdf itself cannot render.

Extracted text is wrapped into a small synthetic HTML document (one
`<div class="pdf-page" data-page="N">` per page) — stored as the
step's `dom_snapshot_masked_path`, the SAME field every HTML step uses,
so every existing BeautifulSoup-based consumer (`signals/forms.py`,
`dom_text.py`, `claims.py`, `link_affordance.py`, `dom_masker.py`) reads
PDF content with zero changes on their own end. A clickable link
annotation becomes a real `<a href>` tag; a bare URL found via regex in
the page's own text is wrapped only in a
`<span data-pdf-plaintext-url="true">` marker, deliberately never an
`<a>` — the absence of a real link IS the Hidden-Information evidence a
non-clickable "link" represents.

Masking runs on that synthetic HTML exactly like any other stored DOM
(same text-node PII-pattern pass, agnostic to PDF-vs-HTML origin). Page
images are masked at PAGE granularity, not sub-region: there is no live
DOM to compute a bounding box from for PDF content, so a page whose own
text needed ANY redaction gets its entire rendered image blacked out —
safety-first, deliberately coarser than regular screenshot masking,
disclosed rather than silently assumed safe. Schema additions
(additive): `Step.pdf_page_screenshot_paths` (page 1 stays the
`screenshot_masked_path` for any consumer reading that field
generically); `action.type == "open_pdf"`.

A real perf bug found and avoided while building this: wrapping every
`page.goto()` in `page.expect_download()` preemptively (the "obvious"
way to catch a download) blocks for that call's own timeout on EVERY
normal, non-PDF navigation too — confirmed empirically (2s added per
step at a 2s timeout, for literally every step). Fixed by only calling
`page.wait_for_event("download", ...)` AFTER `page.goto()` itself raises
`"Download is starting"` — the download has, confirmed empirically,
already fired by that point, so this resolves near-instantly and costs
nothing for the common case.

**Shadow DOM** (`recorder/dom.py::extract_dom()`,
`recorder/evidence_probe.py`) — zs.com's zs.bigidprivacy.cloud/consumer
form, nested in an open shadow root. `page.content()` never includes
shadow-root content at all (a genuinely separate tree); a custom,
non-mutating recursive serializer now inlines each open shadow root's
own children as a `<template data-dpa-shadow-root="true">` — real
"declarative shadow DOM" syntax, so `forms.py`/every other
BeautifulSoup-based signal sees shadow content as normal descendant
nodes, zero changes needed on their end. Confirmed field-count,
before/after, in `tests/test_dom_shadow.py`:
`compute_form_fields(1, page.content())` → 0 fields;
`compute_form_fields(1, extract_dom(page))` → 1 (the real shadow-nested
email field). `evidence_probe.py`'s interactive-element traversal got
the same shadow-piercing walk (`queryAllDeep`), for
`visual_asymmetry.py`-type consumers; its own `cssSelector()` marks a
shadow-crossing selector with `" >>> "` for traceability (a real
own-logic bug caught by a failing test here: the pre-existing
`"el.id -> '#'+id"` shortcut fired before the walk ever got a chance to
notice the STARTING element itself was shadow-nested, producing a
selector `document.querySelector` could never actually resolve).

**Scoped out, disclosed rather than silently handled:**
`recorder/masking/browser_probe.py`'s form-field-metadata and
bounding-box live-page probes stay shadow-blind — `document.querySelector`
can never pierce a real shadow boundary with ANY selector string
(including one naming a fake "template" segment that doesn't exist in
the live DOM at all, only in this fix's own synthetic serialization),
so a live re-resolution would need its own custom `>>>`-aware resolver
on BOTH the live-JS side and the BeautifulSoup side. Not built: replay
mode never types into a form, so there is no user-entered VALUE to leak
via the type-based masking path this would protect (the same reasoning
already applies, unchanged, to every non-shadow form field replay
encounters); a masked-but-unboxed PII region on a PDF-adjacent
screenshot is the same class of risk as any selector that fails to
resolve today for an unrelated reason (e.g. a dynamic layout shift).

Tests: `tests/test_pdf_capture.py` (15), `tests/test_replay.py` (+3,
real end-to-end PDF replay including the full-page-blackout
verification), `tests/test_dom_shadow.py` (7, new file), 4 new in
`tests/test_evidence_probe.py`. Full suite (1178 tests) passes; ruff
clean on every touched file.
