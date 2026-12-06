# Dark Pattern Auditing Tool — Full Project Reference & Changelog

Snapshot generated 2026-11-20, branch `feature/pets-comparison-step1`
(based off `main`, commit `fa3a841`). Written to be self-contained —
pasted elsewhere without needing any other file as context.

**Contents:** §1 what this project is · §2 canonical schema · §3 tech
stack & storage layout · §4 key design rules · §5 interactive recording
mode · §6 full directory tree · §7 file-by-file reference (every source
file, one line each) · §8 the PETs-comparison pilot (why, decisions,
taxonomy, new files, CLIs, runbook, scoring) · §9 changelog by commit ·
§10 git history · §11 outstanding / known limitations.

---

## 1. What this project is

A human-in-the-loop multimodal dark pattern auditing tool. A human
auditor browses a website while the tool records the journey, extracts
structured signals, and passes the evidence to a multimodal LLM that
classifies which dark patterns are present. It is explicitly **not** an
autonomous agent that drives a browser itself — the recorder only
observes.

**4-layer architecture** (fixed by `CLAUDE.md` — no 5th layer, no
renaming):

| Layer | Package | Responsibility |
|---|---|---|
| 1 | `recorder/` | Playwright-based session recorder. Captures URL, screenshot, DOM, visible text, timestamps per step. `redaction.py`/`masking/` mask sensitive fields **before** anything is written to storage. `exclusion.py` skips payment-page URLs by default. |
| 2 | `journey/` | Assembles captured steps into an ordered journey record matching the canonical schema. Handles artifact storage, auto-revisit scheduling, reporting, and (new) episode copying / ground-truth scoring / PETs taxonomy mapping. |
| 3 | `signals/` | One file per extractor function. Each takes page state and returns typed signal fields. Pure functions — no Playwright imports, no API calls, no file I/O. |
| 4 | `llm/` | Builds the prompt, calls the API, parses output. The **only** layer allowed to call an LLM. |

One disclosed, scoped exception to "4 layers only": `attribute_agents/`
sits between Layer 3 and Layer 4 — pure functions that consume
already-computed Layer-3 measurements (`episode.evidence`,
`group_evidence.json`) and produce a verdict with severity/confidence,
without themselves doing any I/O or calling an LLM.

**The 13 dark patterns this tool detects:** False Urgency, Basket
Sneaking, Confirm Shaming, Forced Action, Subscription Trap, Interface
Interference, Bait & Switch, Drip Pricing, Disguised Advertisements,
Nagging, Trick Wording, SaaS Billing, Rogue Malware.

**The 7 code/LLM-judged attributes** (`attribute_agents/`, used to
reason about the 13 patterns above): `asymmetry`, `complexity`,
`covertness`, `deception`, `disparate_treatment`,
`information_hiding`, `restriction`.

---

## 2. Canonical schema — every recorded step has these fields

```json
{
  "step_id": 1,
  "timestamp": "ISO8601",
  "url": "string",
  "page_title": "string",
  "page_type": "product_page|cart_page|checkout_page|...",
  "user_action": {
    "action_type": "open_page|click|scroll|form_input",
    "target_text": "string or null",
    "target_role": "string or null",
    "input_value_masked": "string or null"
  },
  "capture_excluded": false,
  "exclusion_reason": null,
  "state_capture": {
    "screenshot_id": "step_001.png",
    "dom_snapshot_id": "step_001.html",
    "ocr_text_id": "step_001_ocr.txt or null",
    "accessibility_tree_id": null
  },
  "visible_text_summary": ["array", "of", "strings"],
  "extracted_signals": {
    "prices": [{"label": "string", "value": 0.0, "currency": "INR"}],
    "cart_items": [{"name": "string", "quantity": 1, "user_selected": true}],
    "urgency_claims": ["string"],
    "timers": [],
    "popups": [{"popup_id": "string", "type": "string", "occurrence_count_this_journey": 1}],
    "forms": [{"fields": ["string"], "required": ["string"]}]
  },
  "extraction_confidence": {
    "ocr_used": false,
    "dom_extraction_complete": true,
    "low_confidence_fields": []
  }
}
```

This is the **v1** schema. A **v2** schema
(`schema/episode.v2.schema.json`) extends it additively — never
removing or renaming a v1 field — and is the one real recordings use
today; `journey/schema_migration.py` validates both and migrates v1→v2.
v2 adds (among other things) `computed_styles` per step, `network_events`,
and, as of this session, `evidence.forms` / `evidence.dead_links` /
`evidence.submission_methods` / `evidence.link_affordance`.

---

## 3. Tech stack & storage layout

**Stack:** Python 3.10+, `playwright` (browser automation),
`pytesseract` (OCR, optional), `anthropic` (LLM API), `pytest` (tests).
This session added: a direct `requests`-based OpenAI client (no `openai`
SDK) and `pydantic==2.11.1` (for the vendored PETs schema only).

**Storage layout:**

```
storage/screenshots/      PNG files named step_001.png etc.
storage/dom/               HTML snapshots named step_001.html etc.
storage/ocr/                OCR text files named step_001_ocr.txt etc.
benchmark/examples/         Journey JSON input files (no ground truth)
benchmark/ground_truth/     Ground truth label files
benchmark/run_logs/         Raw LLM output from each benchmark run
prompts/                    Versioned prompt .txt files
```

None of `storage/`, `benchmark/examples/`, or `benchmark/ground_truth/`
are committed to git (gitignored, correctly — they hold recorded PII and
run artifacts). `.env` (holds `OPENAI_API_KEY` etc.) is also gitignored
and confirmed not tracked.

---

## 4. Key design rules (binding, from `CLAUDE.md`)

- Signal extractors (Layer 3) are pure functions. No Playwright imports,
  no API calls, no file I/O inside `signals/`.
- Sensitive field redaction happens in `recorder/redaction.py` **before**
  any data is written to storage. Raw form values are never written to
  disk.
- URL pattern exclusion happens in `recorder/exclusion.py`. Payment
  pages (`*/payment*`, `*/pay*`, `*/razorpay*`, `*/stripe*`) are
  excluded by default.
- The prompt is loaded from `prompts/` by filename. The latest versioned
  file is always used — prompt text is never hardcoded in
  `llm/prompt_builder.py` / `llm/payload_builder.py`.
- `extraction_confidence.ocr_used` and `.low_confidence_fields` must be
  populated for every step — the LLM prompt depends on these fields.

---

## 5. Interactive recording mode (`--interactive` / `recorder/interactive_v2.py`)

A human auditor browses freely while the tool records automatically.
Design rules (binding):

- The browser **must** launch headed (`headless=False`). Never
  headless in interactive mode — the auditor needs to see and control
  the browser.
- Click capture uses JS injection via `page.evaluate()`/an init script
  (`recorder/overlay.py`) re-run on every navigation — **not**
  Playwright's own click interception, and never
  `page.on("request")`/route interception for clicks.
- The last detected click is stored as `pending_action` on the recorder
  instance. The **next** navigation capture picks it up as
  `user_action` and clears it.
- The step counter increments on navigation only, not on every click —
  a click followed by a navigation is one step (the navigation step
  carries the click as its `user_action`).
- Ctrl+C is the only way to stop interactive recording.
  `KeyboardInterrupt` is handled cleanly: stop the browser, build the
  journey, save the JSON, exit.
- The exclusion check still applies: navigating to a URL matching
  `config/exclusion_rules.py`'s payment-page patterns sets
  `capture_excluded=True` and takes **no** screenshot or DOM, exactly
  like URL-list mode.
- The recorder never auto-navigates anywhere — it is passive by design,
  it only observes, it never drives.
- Feeds into the **same** `journey/builder.py::add_step()` pipeline as
  URL-list mode; the output JSON schema is identical regardless of which
  recording mode produced it.

---

## 6. Full directory tree (every git-tracked file)

```
├── attribute_agents/              # Layer 3.5 -- per-attribute LLM-facing agents
│   ├── __init__.py
│   ├── asymmetry.py
│   ├── base.py
│   ├── complexity.py
│   ├── covertness.py
│   ├── deception.py
│   ├── disparate_treatment.py
│   ├── information_hiding.py
│   ├── registry.py
│   └── restriction.py
├── benchmark/
│   └── scorer.py
├── config/
│   ├── __init__.py
│   ├── exclusion_rules.py
│   ├── pets_attribute_mapping.v1.yaml   # NEW -- PETs pattern routing table
│   ├── settings.py
│   └── ui_regions.py
├── dashboard/
│   └── index.html
├── demo-site/                     # Next.js demo e-commerce site (dark patterns ON/OFF)
│   └── src/app/... src/components/... src/context/... src/data/... src/lib/...
├── demo-site-vite/                # Vite port of the same demo site
│   └── src/pages/... src/components/... src/context/... src/data/... src/lib/...
├── journey/                       # Layer 2
│   ├── vendor/
│   │   ├── __init__.py
│   │   └── pets_schema.py         # NEW -- vendored PETs artifact's pydantic schema, unedited
│   ├── __init__.py
│   ├── annotation_export.py
│   ├── artifact_store.py
│   ├── attribute_runner.py
│   ├── baselines.py
│   ├── builder.py
│   ├── demo_suite.py
│   ├── episode_copy.py            # NEW -- multi-model episode copy (storage/<id>__<label>/)
│   ├── episode_output_builder.py
│   ├── evidence_extractor.py
│   ├── ground_truth.py
│   ├── group_evidence_extractor.py
│   ├── manifest.py
│   ├── mechanism_verdict_ingest.py
│   ├── pets_mapping_builder.py    # NEW -- PETs routing table + mechanical-OR ablation + ingest
│   ├── pets_scorer.py             # NEW -- TP/FP/FN/TN scorer vs. ground truth
│   ├── privacy.py
│   ├── report_builder.py
│   ├── report_html.py
│   ├── report_site_builder.py
│   ├── report_summary_builder.py
│   ├── report_summary_html.py
│   ├── revisit.py                 # EMPTY -- 0 bytes, see §7
│   ├── schema.py
│   ├── schema_migration.py
│   ├── verdict_output_builder.py
│   └── verdict_reconciliation.py
├── llm/                            # Layer 4
│   ├── backends/                   # NEW this session -- backend-interface abstraction
│   │   ├── __init__.py
│   │   ├── anthropic_backend.py
│   │   ├── base.py
│   │   ├── factory.py              # env var LLM_BACKEND dispatch
│   │   ├── openai_backend.py       # NEW -- direct OpenAI API client (requests, not the SDK)
│   │   └── tcs_gpt4o_backend.py
│   ├── __init__.py
│   ├── api_client.py               # the one function that calls an LLM: call_for_judgement()
│   ├── cost_aggregate.py
│   ├── image_tiling.py
│   ├── judge.py                    # EMPTY -- 0 bytes, see §7 (not the root judge.py CLI)
│   ├── output_parser.py            # EMPTY -- 0 bytes, see §7
│   ├── payload_builder.py          # builds offline payloads for 4 roles (see §8)
│   └── prompt_builder.py           # EMPTY -- 0 bytes, see §7
├── prompts/                        # versioned prompt .txt / definition .json files
│   ├── attribute_definitions.v1.json
│   ├── attribute_definitions.v2.json   # NEW -- domain-neutral covertness/information_hiding
│   ├── attribute_prompt.v1.txt
│   ├── coordinator_prompt.v1.txt
│   ├── pattern_prompt_judge.txt
│   ├── pets_family_definitions.v1.json # NEW -- 10 PETs pattern names + definitions
│   ├── pets_family_prompt.v1.txt       # NEW -- the pattern-judge prompt template
│   └── triage_prompt.v1.txt
├── recorder/                       # Layer 1
│   ├── masking/
│   │   ├── __init__.py
│   │   ├── browser_probe.py
│   │   ├── dom_masker.py            # CHANGED -- added href (mailto:/tel:) masking pass
│   │   ├── masker.py
│   │   ├── network_masker.py
│   │   ├── patterns.py
│   │   ├── placeholders.py
│   │   └── screenshot_masker.py
│   ├── __init__.py
│   ├── browser.py
│   ├── dom.py
│   ├── evidence_probe.py           # CHANGED -- captures text_decoration_line now
│   ├── exclusion.py
│   ├── interactive_v2.py           # passive human-in-the-loop recorder (never drives the browser)
│   ├── network_capture.py
│   ├── ocr.py                      # EMPTY -- 0 bytes, see §7
│   ├── overlay.py
│   ├── redaction.py                # CHANGED -- added "phone"/"mobile" sensitive patterns
│   └── screenshot.py
├── report-viewer/                  # Next.js audit-report viewer
├── report-viewer-vite/             # Vite port of the same viewer
├── schema/
│   ├── episode.v1.schema.json
│   ├── episode.v2.schema.json      # CHANGED -- additive: forms/dead_links/submission_methods/link_affordance
│   ├── group_evidence.v1.schema.json
│   └── mechanism_verdict.v1.schema.json
├── scripts/
│   ├── audit_demo_site.py
│   └── record_checkout_pair.py
├── server/                         # FastAPI relay for TCS-hosted GPT-4o
│   ├── tests/test_execute.py
│   ├── .env.example
│   ├── app.py
│   ├── conftest.py
│   ├── models.py
│   ├── openai_client.py
│   └── requirements.txt
├── signals/                        # Layer 3 -- pure extractor functions, one per file
│   ├── __init__.py
│   ├── cart.py
│   ├── claim_persistence.py
│   ├── claims.py
│   ├── complexity.py
│   ├── confidence.py                # EMPTY -- 0 bytes, see §7
│   ├── dead_links.py                # NEW -- broken-document-link detector
│   ├── dom_text.py                  # CHANGED -- added parse_masked_dom(), page_title()
│   ├── forms.py                     # NEW -- form field / account-required / verification-phrase extractor
│   ├── friction.py
│   ├── link_affordance.py           # NEW -- disguised-link detector (Hidden Information pattern)
│   ├── paired_flow.py
│   ├── path_deviation.py
│   ├── popups.py                    # EMPTY -- 0 bytes, see §7
│   ├── price.py
│   ├── price_drift.py
│   ├── state_diff.py                # EMPTY -- 0 bytes, see §7
│   ├── stated_vs_actual.py
│   ├── submission_methods.py        # NEW -- mailto:/tel:/webform submission-method detector
│   ├── timer_reset.py
│   ├── ui_measurements.py           # EMPTY -- 0 bytes, see §7
│   ├── ui_regions.py
│   ├── urgency.py
│   ├── visual_asymmetry.py          # CHANGED -- 3 new pair patterns, parse_rgb_color() made public
│   └── visual_claims.py
├── test_sites/                      # static fixture sites (homegoods_clean, shopdemo)
├── tests/                            # 1059 tests total as of this commit, ~90 files
│   ├── fixtures/
│   ├── conftest.py
│   └── test_*.py                     # new this session: test_openai_backend.py, test_episode_copy.py,
│                                      # test_judge.py, test_forms.py, test_dead_links.py,
│                                      # test_submission_methods.py, test_pets_attribute_mapping.py,
│                                      # test_pets_mapping_builder.py, test_pets_scorer.py, test_link_affordance.py
├── .env.example
├── .gitignore
├── ARCHITECTURE.md
├── CLAUDE.md                         # project rules -- see §1/§4/§5 above, binding
├── COMMANDS.md
├── Makefile
├── PLAN_PETS_COMPARISON.md           # the living plan doc for the PETs comparison pilot
├── PROJECT_STRUCTURE_AND_CHANGES.md  # this file
├── README.md
├── audit.py
├── auto_audit.py
├── baselines.json
├── build_output.py
├── build_payload.py
├── build_pets_output.py              # NEW CLI -- writes the mechanical-OR ablation output
├── compare_verdicts.py
├── config.yaml                       # CHANGED -- added ccpa_right_to_access goal
├── conftest.py
├── dpa.py                            # top-level CLI dispatcher (COMMAND_TABLE)
├── export_for_annotation.py
├── extract_evidence.py
├── extract_group_evidence.py
├── ground_truth.yaml
├── ground_truth_pets_comparison.template.csv   # NEW -- starter CSV for teammate labelling
├── ingest_pets_response.py           # NEW CLI
├── ingest_response.py
├── judge.py                          # NEW CLI -- the PETs-comparison pilot's main entry point
├── logging_setup.py
├── orchestrator.py                   # EMPTY -- 0 bytes, see §7
├── pets_scorer.py                    # NEW CLI
├── record.py
├── report.py
├── report_site.py
├── requirements-dev.txt
├── requirements.txt                  # CHANGED -- added pydantic==2.11.1
├── run_attributes.py
├── run_demo_suite.py
├── serve.py
├── server.py
├── update_baselines.py
├── validate_against_truth.py
├── validate_episode.py
└── verify_masking.py
```

Not tracked by git (gitignored / local-only, not shown above):
`storage/` (recorded episodes), `benchmark/examples/` and
`benchmark/ground_truth/` input data, `.env`, plus two untriaged
leftover dirs from an earlier cleanup pass (`docs/` — a TCS-GPT4o
architecture HTML/PDF; `test_package/` — a stray `journey`/`payload`/
`README.md` scratch dir).

---

## 7. File-by-file reference

One line per source file (module docstring's first sentence, or a short
factual note where there is none). Grouped to match §6's tree.

### `attribute_agents/` (Layer 3.5)

| File | What it does |
|---|---|
| `__init__.py` | Package doc pointing at `base.py` (interface) and `registry.py` (the list of registered agents). |
| `base.py` | The `AttributeAgent` interface and the hard rules every agent's `assess(episode, group_evidence, baselines) -> partial result` call must obey — individual agents never reimplement these. |
| `registry.py` | `ALL_AGENTS` — the list of registered agents, config-driven enable/disable via `Config.attributes.enabled_agents`. |
| `asymmetry.py` | Does an opposing choice pair (accept/reject, keep/cancel, yes/no, subscribe/decline) show a strong visual imbalance — on contrast, area, or vertical position. |
| `complexity.py` | Is a decision point overloaded with options, is consent/cancellation copy written at an unreasonably high reading grade, or does the flow need an unusually large number of distinct actions. |
| `covertness.py` | Is the negative/reject option deliberately hidden or disguised (distinct from `asymmetry.py`'s purely visual check — judging *intent* from static signals alone is an interpretive call code agents aren't allowed to make, so this is one of the two attributes that stay LLM-only, see §8). |
| `deception.py` | Three verified, structural contradictions between what a control claims and what was observed. |
| `disparate_treatment.py` | Did a linked flow (e.g. signup vs. cancel) treat this episode's path differently from its pair in a way that specifically disadvantages the user. |
| `information_hiding.py` | Was a cost, term, or condition withheld from the user until later in the flow — the other LLM-only attribute (see `covertness.py`). |
| `restriction.py` | Did this episode require disproportionately more steps or more non-skippable interstitials than its paired episode — must return `not_assessable` when there is no paired episode. |

### `journey/` (Layer 2)

| File | What it does |
|---|---|
| `artifact_store.py` | File path management for recorded journey artifacts — one folder per `audit_id` so concurrent/sequential audits never collide. |
| `builder.py` | Assembles captured steps into the canonical journey record. |
| `privacy.py` | Pre-persistence privacy validation gate every step passes through before being appended to a journey. |
| `manifest.py` | Writes `run_manifest.json` into an episode folder (which code, config, operator ran it). |
| `schema.py` | Canonical journey record schema as Python dataclasses. |
| `schema_migration.py` | v1↔v2 episode schema validation and the v1→v2 migration shim. |
| `evidence_extractor.py` | Reads a stored (masked) episode and computes `episode.evidence` — the only place in the evidence path that touches disk. |
| `group_evidence_extractor.py` | Cross-episode ("group") evidence extraction — claim persistence, timer-reset detection, paired-flow comparison across revisits of the same `(site_id, goal)`. |
| `attribute_runner.py` | Runs the registered attribute agents against a stored episode and writes `episode.attributes`. |
| `baselines.py` | Honest-site baseline distributions — `baselines.json` holds a median/p25/p75/n distribution per named signal. |
| `ground_truth.py` | Compares an episode's actual attribute verdicts against `ground_truth.yaml`'s expected findings (the Auralis known-answer test). |
| `mechanism_verdict_ingest.py` | Ingests a manually-produced LLM `response.json` (Stage 2) back into `episode.mechanism_verdict` — replaces any existing `(role, attribute)` entry on re-ingest. |
| `verdict_output_builder.py` | Shared verdict-assembly helpers — authoritative-verdict selection, coverage computation, ≥2-attribute region co-occurrence grouping. |
| `verdict_reconciliation.py` | Reconciles code-agent verdicts against manually-ingested LLM verdicts, one row per attribute — the disagreement set is a first-class output. |
| `episode_output_builder.py` | Builds the final `{overall, regions, verdicts}` output document for one episode, derived wholesale from stored verdicts. |
| `report_builder.py` / `report_html.py` | Assembles + renders the single-episode technical HTML report (screenshot filmstrip, evidence tables, bounding boxes). |
| `report_site_builder.py` | Rolls up every recorded episode for one `site_id` into a single overview page. |
| `report_summary_builder.py` / `report_summary_html.py` | Plain-language SUMMARY report view (and side-by-side compare view) over the same frozen episode data the technical report renders — computes nothing new. |
| `annotation_export.py` | Flat one-row-per-(episode, attribute) export for human annotation (CSV/JSON). |
| `demo_suite.py` | Orchestration for `run_demo_suite.py` — which Auralis known-answer-test sessions are needed, resumable progress tracking. |
| `revisit.py` | **Empty file (0 bytes)** — tracked but unimplemented; auto-revisit scheduling is referenced in `CLAUDE.md` but this module carries no code. |
| `vendor/pets_schema.py` | The PETs research artifact's own pydantic schema (`DarkPatternRunResult`/`DarkPatternMatch`/`EvidenceItem`/`SubmissionMethod`/`FormField`/`VerificationIssue`), vendored **unedited**. |
| `episode_copy.py` | **NEW.** Copies a stored episode into a labelled, fully independent sibling — lets `judge.py` run Stage-2 twice (two models) against the same recording without either run clobbering the other. |
| `pets_mapping_builder.py` | **NEW.** PETs pattern-judge support: loads the routing config + taxonomy definitions, computes the mechanical-OR ablation, validates and ingests the judge's real LLM response. |
| `pets_scorer.py` | **NEW.** Ground-truth scorer — loads both tools' output + a hand-labelled CSV, computes TP/FP/FN/TN and precision/recall/F1 per pattern/family/overall. |

### `llm/` (Layer 4)

| File | What it does |
|---|---|
| `api_client.py` | Calls the Anthropic Messages API to produce a Stage-2 judgement from an already-built payload — the one module that makes a live network call to an LLM via the default path; houses `call_for_judgement()`, the per-episode call budget, and backend dispatch. |
| `payload_builder.py` | Assembles exactly what an LLM would receive for one `(episode, role)` and writes it to disk for manual or automated use. **Never** calls an API itself. |
| `cost_aggregate.py` | Aggregates per-call `usage.json` files into per-episode token/cost totals (`dpa.py cost-report`). |
| `image_tiling.py` | Splits a tall full-page screenshot into overlapping tiles before sending to GPT-4o (GPT-4o downscales aggressively; Claude doesn't need this). |
| `backends/base.py` | The backend-agnostic `LLMBackend` interface every transport implements. |
| `backends/factory.py` | Picks which backend `call_for_judgement()` dispatches to, via the `LLM_BACKEND` env var (default `tcs_gpt4o`). |
| `backends/anthropic_backend.py` | Adapter exposing `api_client.py`'s existing Anthropic call path through the generic interface — no reimplementation. |
| `backends/tcs_gpt4o_backend.py` | Posts to the TCS-hosted GPT-4o relay (`server/app.py`) through a code-server proxy. |
| `backends/openai_backend.py` | **NEW.** Direct OpenAI API backend (`requests`, not the `openai` SDK) — see §8/§9 for the full writeup including today's bug fix. |
| `judge.py`, `output_parser.py`, `prompt_builder.py` | **Empty files (0 bytes)** — tracked placeholders, not implemented; the real equivalents are `payload_builder.py` (prompt assembly), `api_client.py` (the call + response parsing), and root `judge.py` (the CLI, unrelated name collision). |

### `signals/` (Layer 3 — pure functions)

| File | What it does |
|---|---|
| `cart.py` | Cart item extraction and diffing. |
| `price.py` / `price_drift.py` | Price extraction, and price drift across an episode's steps. |
| `urgency.py` / `claims.py` | Urgency/scarcity/social-proof claim and countdown-timer extraction via typed regex over text candidates. |
| `claim_persistence.py` | Cross-episode claim persistence — joins claims by identity across revisits, measures whether observed change/non-change is plausible. |
| `complexity.py` | Decision complexity metrics: option counts, reading level (Flesch-Kincaid implemented directly), negation density, time on step, total actions. |
| `dom_text.py` | Shared per-element text/structure extraction from DOM HTML, reused by 5+ other signal files. |
| `friction.py` | Friction metrics — literal structural counts over a stored episode's steps. |
| `path_deviation.py` | Forced interstitials, redirects, and dead-ends between a user's action and the resulting captured state. |
| `paired_flow.py` | Side-by-side comparison of a linked episode pair (e.g. signup vs. cancel), presenting each episode's own friction metrics pairwise. |
| `stated_vs_actual.py` | Stated action vs. actual network activity — did a claimed action (unsubscribe/cancel/etc.) actually produce a request or route change. |
| `timer_reset.py` | Countdown-timer reset detection across revisits — does remaining time track real elapsed time, or fake-countdown. |
| `ui_regions.py` | Assigns every interactive element a stable `ui_region` id from structural DOM cues. |
| `visual_asymmetry.py` | Visual asymmetry between opposing choice pairs — pairs each "positive" element with its nearest "negative" one, measures contrast/area/position imbalance. |
| `visual_claims.py` | Hallucination guard — does a piece of reasoning text claim to have visually inspected a screenshot it was never given. |
| `forms.py` | **NEW.** Form field extraction from a masked DOM snapshot — fields, `account_required`, verification-demand phrases. |
| `dead_links.py` | **NEW.** Dead-link detection from captured network events (4xx/5xx on a page's own main-frame navigation). |
| `submission_methods.py` | **NEW.** Submission-method detection (email/phone/webform) via placeholder tokens and `mailto:`/`tel:` href schemes. |
| `link_affordance.py` | **NEW.** Disguised-link detection — no underline **and** non-blue-dominant color, over the same computed-styles capture `visual_asymmetry.py` reads. |
| `confidence.py`, `popups.py`, `state_diff.py`, `ui_measurements.py` | **Empty files (0 bytes)** — tracked placeholders, not implemented. Popup detection in practice lives in the recorded `extracted_signals.popups` field/other extractors; no module here currently computes it as a standalone Layer-3 signal. |

### `recorder/` (Layer 1)

| File | What it does |
|---|---|
| `browser.py` | Playwright session manager — captures and masks step state before anything is written to disk. |
| `dom.py` | Raw DOM and visible-text extraction from a live Playwright page. |
| `screenshot.py` | Full-page screenshot capture from a live Playwright page. |
| `network_capture.py` | CDP Network-domain request capture (headers only, never bodies). |
| `evidence_probe.py` | Captures computed CSS + geometry for interactive elements, feeding `visual_asymmetry.py`/`link_affordance.py`. |
| `exclusion.py` | URL-pattern page-skip checks (payment pages excluded by default). |
| `redaction.py` | Masks sensitive form field values and URLs before they're written to storage — must run before any capture is persisted. |
| `interactive_v2.py` | Interactive recording, Stage 1 — a human drives a headed browser; this module only observes and persists. See §5. |
| `overlay.py` | Builds the init-script injected into every document of an interactive-v2 session — the overlay UI, click/input/submit/scroll listeners, command queue. |
| `ocr.py` | **Empty file (0 bytes)** — tracked placeholder; OCR (`pytesseract`, marked optional in `CLAUDE.md`) is not actually wired up anywhere in this module. |
| `masking/masker.py` | Orchestrates DOM + screenshot masking for one step capture — the only entry point `interactive_v2.py` calls into this package through. |
| `masking/browser_probe.py` | The only masking-adjacent code that touches the live page — reads form-field metadata, never values. |
| `masking/dom_masker.py` | Redacts a captured DOM snapshot — pure Python, three redaction passes, allowlist checked before denylist. |
| `masking/network_masker.py` | Redacts one CDP network event — header/cookie *names* only, never values. |
| `masking/patterns.py` | PII detection (denylist) and preserved-category detection (allowlist), reusing `signals/price.py`/`signals/urgency.py` patterns as the allowlist source. |
| `masking/placeholders.py` | Typed placeholders substituted for redacted content (e.g. `[EMAIL]` vs `[CARD]`), never a bare deletion. |
| `masking/screenshot_masker.py` | Black-boxes document-relative pixel regions of a screenshot. |

### `server/` (FastAPI relay for TCS-hosted GPT-4o — not part of the 4-layer pipeline)

| File | What it does |
|---|---|
| `app.py` | FastAPI relay deployed inside the TCS workspace on port 8000 — turns a multipart request into one GPT-4o chat completion and relays the result back; stores nothing. |
| `openai_client.py` | The only module in `server/` that talks to an LLM vendor SDK directly — chooses Azure OpenAI vs. a generic OpenAI-compatible endpoint from which env vars are set. |
| `models.py` | Request/response shapes for `/execute` and `/health`, kept separate from `app.py` so the wire contract is easy to read. |

### Top-level CLIs (every one of these is also reachable via `dpa.py <command>`)

| File | What it does |
|---|---|
| `dpa.py` | The single entry point for every command — each subcommand is a thin dispatch to the standalone script's own `main(argv)`; every script remains directly runnable on its own too. |
| `record.py` | Interactive (human-driven) recording sessions — `record`, `list-goals`, `list-episodes`, `recover`. |
| `audit.py` | Older main entry point — records a browsing journey off a fixed URL list (Phase 1, `open_page` actions only). |
| `extract_evidence.py` / `extract_group_evidence.py` | Compute `episode.evidence` for one episode, or cross-episode group evidence for `(site_id, goal)`. |
| `run_attributes.py` | Run the registered attribute agents against a stored episode, write `episode.attributes`. |
| `build_payload.py` | Assemble exactly what an LLM would receive for one `(episode, role)`, write to disk — never calls an API. |
| `ingest_response.py` | Ingest a manually-pasted LLM `response.json` back into `episode.mechanism_verdict`. |
| `build_output.py` | Compute the unified `{overall, regions, verdicts}` output for a stored episode. |
| `compare_verdicts.py` | Reconcile code-agent verdicts against manually-ingested LLM verdicts for one episode. |
| `auto_audit.py` | Fully automated post-recording pipeline: evidence → attributes → real Stage-2 LLM pass (7 attributes + coordinator) → output doc → HTML report, in one command. |
| `report.py` / `report_site.py` | Build the single-episode or site-rollup HTML report. |
| `export_for_annotation.py` | Flat one-row-per-(episode, attribute) CSV/JSON export for human annotation. |
| `validate_episode.py` | Validate (and optionally migrate v1→v2) an episode JSON file against the canonical schema. |
| `validate_against_truth.py` | Compare one episode's attribute verdicts against `ground_truth.yaml` (the Auralis known-answer test). |
| `update_baselines.py` | Recompute `baselines.json` from a labelled-clean episode set. |
| `verify_masking.py` | Independently re-scan a stored episode's artifacts for PII, regardless of what the recorder believed at capture time. |
| `run_demo_suite.py` | Guides the operator through recording every session the Auralis known-answer test needs, then runs the full pipeline across all of them. |
| `server.py` / `serve.py` | FastAPI dashboard backend for a human auditor's UI, and its uvicorn launcher. |
| `logging_setup.py` | Structured JSON-Lines + human-readable logging shared by every command invoked through `dpa.py`. |
| `orchestrator.py` | **Empty file (0 bytes)** — tracked placeholder; no orchestration logic lives here (`dpa.py` fills that role in practice). |
| `judge.py` | **NEW CLI.** The PETs-comparison pilot's main entry point — see §8. |
| `build_pets_output.py` / `ingest_pets_response.py` / `pets_scorer.py` | **NEW CLIs** — see §8. |

### `tests/`

~90 files, 1059 tests total, one file per module under test plus
integration/e2e tests (`test_evidence_extractor_e2e.py`,
`test_interactive_v2_e2e.py`, `test_group_evidence_e2e.py`,
`test_attribute_runner_e2e.py`, `test_dpa_cli.py`). No real network
call is made anywhere in the suite — every backend test injects a fake
`session`/HTTP client.

---

## 8. The PETs-comparison pilot

### 8.1 Why this exists

A side-by-side comparison is being built between this repo's own
auditing tool and an external research artifact — the **PETs tool**
from Sun, Vekaria, Nithyanand, *"On the Suitability of LLM-Driven Agents
for Dark Pattern Audits,"* PoPETs 2026 (cloned separately at `/Users/
siddharthkumbharkar/Pets Tool/agentic-dark-pattern-audits`, not in this
repo). Both tools run the same CCPA Right-to-Access flow against the
same data-broker sites; both get judged by `gpt-5-2025-08-07` and
`gpt-5.6-luna`; both get scored against hand-labelled ground truth.
`PLAN_PETS_COMPARISON.md` is the living design/decision doc for this
work (~980 lines) — this section is a condensed, self-contained version
of it.

### 8.2 Binding decisions (made 2026-11-18, all resolved)

1. `gpt-5.6-luna` is a real OpenAI model (confirmed via the user's own
   API key against the real `GET /v1/models`, free). No separate dated
   Luna snapshot exists — `gpt-5.6-luna` itself is the only id. One
   `OpenAIBackend`, model id always an explicit argument, `requests` not
   the `openai` SDK.
2. Per-model episode copy (`storage/<id>__<label>/`) is the fix for the
   replace-on-reingest collision; `mechanism_verdict_ingest.py`'s
   replace semantics are untouched.
3. `covertness`/`information_hiding` stay `not_assessable` code-agent
   stubs; the real judgement path is payload → judge → ingest, automated
   by `judge.py`.
4. `pydantic` dependency and an unedited vendored `pets_schema.py` both
   accepted.
5. `restriction` dropped from every PETs pattern mapping — it's
   `not_assessable` on an unpaired single-episode task by design and
   would contribute nothing.
6. `matching_confidence` combination rule: **max** confidence among
   contributors that fired when `status: "found"`; **min** confidence
   among contributors actually assessed when `status: "not found"`.
7. `signals/visual_asymmetry.py` gets three new pair patterns for Visual
   Prominence on a privacy-rights flow: `submit_request`/`cancel`,
   `create_account`/`continue_as_guest`, `opt_out`/`keep_sharing`.
8. Correction accepted mid-plan: re-extracting evidence can't recover a
   CSS property that was never captured — the `evidence_probe.py`
   capture change (`text_decoration_line`) had to move into step 1,
   before any site is recorded.
9. Two items added to step 1: (a) a `ccpa_right_to_access` goal in
   `config.yaml` plus a masking check for privacy-request form fields
   (name, email, phone, address, DOB); (b) a scorer comparing both
   tools' output against a hand-labelled ground-truth CSV.
10. `ground_truth/annotation_guide.pdf` read in full (31 pages) before
    finalizing `verification_issue` rules. Key finding: the guide tells
    annotators to **ignore** the `verification_issue`-adjacent fields
    entirely — it's a model self-report the real ground-truth process
    never independently scores. The mechanical ablation's existing
    simple rule was already sufficient for that reason.

Plus two architecture additions decided alongside the above:

- **Item A — pattern judge.** A new 4th LLM role, `pets_family`,
  replaces a purely mechanical mapping as the *primary* path for
  deciding whether a PETs pattern is present — not the literal
  `coordinator` role, a new one. The mechanical-OR mapping
  (`compute_mechanical_pattern_result()`) is kept only as a free,
  always-computed ablation baseline to demonstrate the LLM judge's
  value (confirmed empirically to over-fire: one coarse signal can trip
  two unrelated patterns simultaneously).
- **Item B — journey context.** A compact per-step `{url, title,
  text_excerpts, links, forms}` summary attached to every LLM call
  (triage/attribute/coordinator/pets_family), computed at payload-build
  time from data already on disk — no new schema field, no new capture.

### 8.3 PETs taxonomy — 10 patterns across 3 families

| Family | Patterns |
|---|---|
| `sneaking` | Conflicting Information, Information Without Context, Forced Registration |
| `interface_interference` | Hidden Information, Visual Prominence, Feedforward Ambiguity |
| `obstruction` | Dead Ends, Creating Barriers, Adding Steps, Privacy Mazes |

Vendored unedited at `journey/vendor/pets_schema.py` as pydantic
`DarkPatternRunResult` / `DarkPatternMatch` / `EvidenceItem` /
`SubmissionMethod` / `FormField` / `VerificationIssue`.

### 8.4 Pattern → evidence routing table (`config/pets_attribute_mapping.v1.yaml`)

A routing table — which attributes/signals the pattern judge (and the
mechanical ablation) get shown for each pattern — **not** a decision
rule:

| Pattern | Routed evidence | Note |
|---|---|---|
| Hidden Information | `information_hiding`, `covertness`, `link_affordance` | both attributes' evidence routing complete — ready to fire meaningfully |
| Visual Prominence | `asymmetry` | needs the 3 new pair patterns (Decision 7) |
| Feedforward Ambiguity | `deception`, `information_hiding` | weak code fit — expected to be mostly LLM-driven |
| Conflicting Information | `deception`, `submission_methods` (same-type-different-value across pages) | the `submission_methods` routing is this pilot's own improvement over the original draft |
| Information Without Context | `information_hiding`, `complexity` | weak code fit — semantic label-matching isn't something `complexity.py` measures |
| Forced Registration | `forms` | `restriction` dropped (Decision 5) |
| Dead Ends | `dead_links`, `path_deviation` | `restriction` dropped |
| Creating Barriers | `forms`, `submission_methods` | `restriction` dropped |
| Adding Steps | `complexity`, `friction_metrics` (raw, not via `restriction`) | |
| Privacy Mazes | `complexity`, `information_hiding` | weakest code-grounded pattern of the 10 |

### 8.5 New files added for this pilot (cross-referenced to §6/§7)

`llm/backends/openai_backend.py`, `journey/episode_copy.py`,
`journey/pets_mapping_builder.py`, `journey/pets_scorer.py`,
`journey/vendor/pets_schema.py`, `signals/forms.py`,
`signals/dead_links.py`, `signals/submission_methods.py`,
`signals/link_affordance.py`, `config/pets_attribute_mapping.v1.yaml`,
`prompts/attribute_definitions.v2.json`,
`prompts/pets_family_definitions.v1.json`,
`prompts/pets_family_prompt.v1.txt`, `judge.py`,
`build_pets_output.py`, `ingest_pets_response.py`, `pets_scorer.py`,
`ground_truth_pets_comparison.template.csv`.

### 8.6 CLI commands added

```bash
python3 dpa.py judge <episode_id> --model <m> --label <l> --backend openai [--dry-run]
python3 dpa.py build-pets-output <episode_id> --family {sneaking|interface_interference|obstruction}
python3 dpa.py ingest-pets-response <episode_id> --family <family> --file response.json --model <m> --operator <you>
python3 dpa.py pets-scorer ground_truth.csv --tool {ours|ours-mechanical|theirs} [--model <m>] [--agent-output <path>] --out report.json
```

### 8.7 Runbook — exact commands, per site

```bash
# 1. Record the site (a human drives the browser):
python3 dpa.py record --site https://<site> --goal ccpa_right_to_access --operator "<you>"
#    -> prints episode_id

# 2. Free, local, model-independent -- once per site, not per model:
python3 dpa.py extract-evidence <episode_id>
python3 dpa.py run-attributes <episode_id>

# 3. Judge with each model -- the ONLY step that spends money. Each call
#    copies the episode, runs Stage 2 (7 attributes + coordinator + all
#    3 pets_family families), and writes the mechanical-OR ablation.
python3 dpa.py judge <episode_id> --model gpt-5-2025-08-07 --label gpt5 --backend openai
python3 dpa.py judge <episode_id> --model gpt-5.6-luna      --label luna --backend openai
#    (--dry-run first on each, to preview token/image counts and cost)

# 4. Their tool runs separately against the same site/goal -- produces
#    agent_output/<domain>/<family>_few_shot_role_prompting_with_CoT/<model>/<ts>/final_result.json
```

Repeat 1–3 for all 5 sites. Per site, this leaves
`storage/<episode_id>__gpt5/pets_comparison/{sneaking,
interface_interference,obstruction}.json` (and the same for `__luna`),
each with its own `pets_comparison_mechanical/` ablation alongside it.

### 8.8 Ground-truth CSV format + scoring

One row per `(site, pattern)` — 10 patterns × N sites:

```
site,family,pattern,label,confidence,evidence_notes,annotator,date
rocketreach.co,sneaking,Conflicting Information,found,0.9,"policy says webform covers all rights; webform itself is opt-out only",jdoe,2026-11-20
```

- `pattern`: the exact string from the vendored taxonomy's own `name`
  field, never abbreviated.
- `label`: `found` | `not_found`.
- Metrics (standard): per `(tool, model, pattern)`, TP = ground truth
  `found` ∧ tool `found`; FP = ground truth `not_found` ∧ tool `found`;
  FN = ground truth `found` ∧ tool `not_found`; TN = both `not_found`.
  `precision = TP/(TP+FP)`, `recall = TP/(TP+FN)`, `F1 = 2PR/(P+R)`,
  `accuracy = (TP+TN)/total` — `None` (not `0.0`) when a denominator is
  genuinely zero. A ground-truth row with no matching prediction is
  excluded entirely, never scored as wrong.
- A real PETs-artifact run already exists for `rocketreach.co`
  (`agent_output/rocketreach.co/<family>_..._CoT/gpt-5/<ts>/
  final_result.json`, dated 2026-11-18) — confirms the scorer's loader
  path pattern against real, not synthetic, data. No equivalent episode
  exists yet in this tool's own `storage/` for that site.

---

## 9. Changelog, by commit (branch `feature/pets-comparison-step1`)

**`a85fddc` — step 1:** OpenAI backend, `judge` command, episode copy,
`evidence_probe.py` capture change, `ccpa_right_to_access` goal config,
masking check for privacy-request form fields.

**`b0cebf0` — step 2:** `forms.py`, `dead_links.py`,
`submission_methods.py`; `config/pets_attribute_mapping.v1.yaml`
routing table; 3 new `visual_asymmetry.py` pair patterns.

**`ef897a1` — step 3:** `ATTRIBUTE_EVIDENCE_MAP` extension for
`information_hiding`; `journey_context` (item B) wired into all 3
existing roles; found-while-building fix — `mailto:`/`tel:` href
*values* weren't being masked (`dom_masker.py`'s 3rd redaction pass,
`redaction.py`'s `"phone"`/`"mobile"` patterns).

**`55c6549` — step 4:** item A — the `pets_family` role, the
mechanical-OR ablation (`journey/pets_mapping_builder.py`), the vendored
`pets_schema.py`, 2 new CLIs (`build-pets-output`,
`ingest-pets-response`).

**`e4e628a` — step 5:** `journey/pets_scorer.py`, `pets_scorer.py` CLI,
starter ground-truth CSV template.

**`5429ced` — step 6:** `signals/link_affordance.py` (closes
`covertness`'s deferred `ATTRIBUTE_EVIDENCE_MAP` gap);
`parse_rgb_color()` made public on `visual_asymmetry.py`; **unplanned
addition** — `judge.py` now also automates the `pets_family` role (all
3 families) and writes the mechanical ablation alongside it, so one
`judge.py` call per model/site covers everything short of scoring; read
`ground_truth/annotation_guide.pdf` in full, resolving Decision 10.

**`fa3a841` — today, unplanned bug fix:** discovered live, during the
user-approved "confirm structured-output support" test calls against
both real models:

1. **`temperature` rejection.** Both `gpt-5-2025-08-07` and
   `gpt-5.6-luna` reject any `temperature` other than their own default
   (`1`) with a hard HTTP 400. `OpenAIBackend.generate()` was
   unconditionally sending `temperature=0.0` — every real `judge.py`
   call against either pilot model would have failed outright. **Fix:**
   `temperature` now defaults to `None`, omitted from the request body
   unless a caller explicitly passes one.
2. **Hidden reasoning-token budget burn.** `gpt-5-2025-08-07` consumes
   hidden "reasoning tokens" from the same `max_completion_tokens`
   budget before emitting visible output. At 2000 tokens it silently
   returned no output at all (`ok: False`); it needed 8000 tokens (1364
   consumed) for a trivial one-field answer — meaning this pipeline's
   real 4096-token default was at genuine risk of the same silent
   failure on actual judging calls. **Fix:**
   `generate_from_payload()` now defaults `reasoning_effort="minimal"`,
   which eliminated the hidden-reasoning burn entirely in testing (0
   reasoning tokens, 17 completion tokens total for the same call).
   Confirmed for `gpt-5-2025-08-07`; **not yet verified for
   `gpt-5.6-luna`** specifically (believed safe, Luna's usage was
   already low without it, but flagged as unconfirmed rather than
   silently assumed).
- 5 new tests in `tests/test_openai_backend.py`. Full suite: **1059
  passed.**

---

## 10. Git history (this feature branch, off `main`)

```
fa3a841 Fix OpenAIBackend: GPT-5-family rejects temperature=0, needs reasoning_effort to avoid silent output truncation
5429ced Add PETs-comparison step 6: link_affordance signal + automate pets_family in judge.py
e4e628a Add PETs-comparison step 5: ground-truth scorer
55c6549 Add PETs-comparison step 4: pattern judge role (item A) + mechanical-OR ablation
ef897a1 Add PETs-comparison step 3: information_hiding evidence routing, journey_context, mailto/tel masking fix
b0cebf0 Add PETs-comparison step 2: forms/dead_links/submission_methods signals + mapping routing table
a85fddc Add PETs-comparison pilot step 1: OpenAI backend, judge command, episode copy
8e2ec57 Remove committed real-site HTML reports and a stale episode payload dump
3b5c44d Add llm/backends/ and rewire api_client.py onto a backend interface (Part 2)
508eb54 Add server/: FastAPI relay for TCS-hosted GPT-4o (Part 1)
d721e5a Add remaining HTML reports: bewakoof, dripdropattire (early run), theguardian, nytimes, flightradar24, tcs.com
fbccaa5 Add build_and_download_document goal
fe2fe47 Add HTML reports: EaseMyTrip hotels + Auralis purchase_cheapest/cancel_subscription (patterns ON)
89da03a Real Stage-2 API integration hardening, dismiss-claim deception check, plain-language summary report, and a recorder-overlay contamination fix
714b1b1 Add HTML reports: dripdropattire.com manual run + demo-site cancel_on/off_v2
24f10ac Add real Stage-2 LLM pipeline (auto_audit.py), fix ui_region grounding gaps, freeze information_hiding
cc812cf Fix recording overlay panel clipping; update covertness re-assessment
6446265 Add ui_region tagging, visual-claim grounding, and the {overall, regions, verdicts} output builder
64b812f Add LLM assessment results for episode_auralis_cancel_on
7bf9e9a Add generated LLM payload from the demo-site pipeline run
1e07378 Fix v1 raw-artifact leak and restriction agent's vacuous-zero bug
ff10168 Document the full manual command sequence for auditing any site
b68585e Add the mechanism-attribute auditing pipeline (Stage 1)
```

---

## 11. Outstanding / known limitations

- The 5 pilot sites haven't been chosen or recorded yet — recording
  requires a human (`interactive_v2.py` never drives a browser itself).
- `ground_truth_pets_comparison.template.csv` needs real teammate labels
  before `pets-scorer` produces a real comparison.
- `reasoning_effort="minimal"` is confirmed safe/effective for
  `gpt-5-2025-08-07` but **not yet tested** specifically against
  `gpt-5.6-luna`.
- GPT-5 leaves the OpenAI API 2026-12-11 — roughly 3 weeks left (as of
  2026-11-20) to record and judge all 5 sites with `gpt-5-2025-08-07`
  before it becomes unreachable.
- Ten tracked files are genuinely empty placeholders (0 bytes), not
  partial implementations: `journey/revisit.py`, `llm/judge.py`,
  `llm/output_parser.py`, `llm/prompt_builder.py`, `recorder/ocr.py`,
  `orchestrator.py`, `signals/confidence.py`, `signals/popups.py`,
  `signals/state_diff.py`, `signals/ui_measurements.py`. Their
  functionality, where it exists at all, has been absorbed into other
  modules named differently (see §7's notes on each).
- Two untriaged leftover directories from an earlier cleanup pass are
  still untracked: `docs/` (a TCS-GPT4o architecture HTML/PDF) and
  `test_package/` (a stray `journey`/`payload`/`README.md` scratch
  dir).
- `server/openai_client.py` has one pre-existing uncommitted,
  unrelated change (a trailing blank line / missing final newline) from
  before this session started — not touched or committed as part of
  any work described here.
