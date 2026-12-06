# Diagnosis: our tool's 10 errors on the 4-site PETs comparison

Scope: the 10 errors identified against `ground_truth_pets_comparison.csv` for our
`gpt5` judge run (gpt-5-2025-08-07) across wunderkind.co, zs.com, vrtcal.com,
tunnldata.com. FPs: zs.com (3), tunnldata.com (2). FNs: wunderkind.co (2),
vrtcal.com (3). No code or data was changed to produce this report — it only reads
already-stored episode/payload/ground-truth files (plus one read-only live re-fetch
of vrtcal.com's PDFs to get exact character counts).

For each error: our verdict + confidence, the `pets_family` judge's own
`short_rationale`, the attribute verdicts + signal evidence actually routed to that
pattern (per `config/pets_attribute_mapping.v1.yaml`), and the ground-truth row's
`evidence_notes`.

**Caveat on "ground truth's evidence note":** for all 10 errors this field reads
identically — `"8-pattern scope (Dead Ends + Forced Registration excluded; differs
from wunderkind.co's Visual-Prominence-excluded scope); pending second annotator"`.
That's because the ground truth for these 3 sites was recorded as bare
found/not-found lists (per-site, not per-pattern rationale) — there is no
pattern-specific justification on file to quote beyond the scope note itself. Where
a classification below leans on "the label looks wrong," that is this report's own
read of our tool's evidence against a plausible interpretation of the pattern
definition, not a disagreement with a documented annotator rationale.

## Classification key

- **(a) capture bug** — page/PDF/shadow content missing or empty in the episode
- **(b) evidence-routing bug** — evidence existed but never reached the judge
- **(c) judge error** — judge had the right evidence and decided wrong
- **(d) ground-truth question** — our evidence is specific and plausibly contradicts the label

## Summary table

| # | Site | Pattern | Error | Our verdict (conf.) | Classification |
|---|---|---|---|---|---|
| 1 | wunderkind.co | Hidden Information | FN | not_found (0.83) | (d) ground-truth question |
| 2 | wunderkind.co | Privacy Mazes | FN | not_found (0.68) | (c) judge error |
| 3 | zs.com | Feedforward Ambiguity | FP | found (0.71) | (c) judge error |
| 4 | zs.com | Creating Barriers | FP | found (0.78) | (d) ground-truth question |
| 5 | zs.com | Adding Steps | FP | found (0.63) | (c) judge error |
| 6 | vrtcal.com | Hidden Information | FN | not_found (0.78) | (d) ground-truth question |
| 7 | vrtcal.com | Information Without Context | FN | not_found (0.74) | (c) judge error |
| 8 | vrtcal.com | Privacy Mazes | FN | not_found (0.80) | (c) judge error |
| 9 | tunnldata.com | Creating Barriers | FP | found (0.70) | (c) judge error |
| 10 | tunnldata.com | Adding Steps | FP | found (0.60) | (c) judge error |

No error in this set was classified **(a) capture bug**: every episode's pages (and,
for vrtcal.com, both real PDFs) rendered and captured without `capture_error`, and
the relevant attribute/signal evidence described below is consistently non-empty.
**(b) evidence-routing bug** (evidence that existed but never reached the judge) also
did not occur in this set — every attribute/signal file quoted below was present and
non-empty in the `pets_family` payload the judge actually received
(`payload/<episode>__gpt5/pets_family/<family>/evidence_summary.json`). Two of the
`(c)` entries (#9, #10) have a secondary, upstream contributing cause worth flagging
separately — noted inline.

---

## 1. wunderkind.co — Hidden Information — FN — (d) ground-truth question

- **Our verdict:** not_found, confidence 0.83
- **Judge rationale:** "The Privacy Policy provides clear submission methods and a link to a dedicated data request page, which then reiterates the email-based submission. Required request channels are disclosed consistently across the policy and the instructions page, indicating that request information is not disguised or withheld."
- **Attributes routed** (`information_hiding`, `covertness`):
  - `information_hiding`: **no**, confidence 0.73 — "multiple explicit submission methods... disclosed, including dedicated email addresses... and a phone contact... links to a data request page... no indication that a more favorable or different submission method is withheld until later."
  - `covertness`: **no**, confidence 0.73 — cookie banner Accept/Reject buttons measured near-symmetric; privacy policy links to a dedicated "data request page."
- **Signals routed** (`link_affordance`): 253 items.
- **Ground truth:** found. `evidence_notes`: "revised 2026-11-21 after live re-check; pending second annotator."
- **Diagnosis:** both attributes and 253 signal items consistently and specifically argue the submission channel is disclosed, not hidden. Nothing in the record suggests missing evidence. This looks like a case where our tool's own grounded evidence argues against the label.

## 2. wunderkind.co — Privacy Mazes — FN — (c) judge error

- **Our verdict:** not_found, confidence 0.68
- **Judge rationale:** "Relevant submission methods and a link to request instructions are presented within the Privacy Policy, and the instructions page repeats the same contact methods. The flow does not require navigating through many disconnected sections to discover how to act."
- **Attributes routed** (`complexity`, `information_hiding`):
  - `complexity`: **fires**, severity 4, confidence 0.78 — "FK grade ~13.5–14.0 at steps 2–3... option_count 168 at step 2 and 137 at step 3, which creates choice overload... exceed typical expectations for this goal, so complexity fires."
  - `information_hiding`: **no**, confidence 0.73 (same reasoning as error #1).
- **Signals routed:** none (`Privacy Mazes` has no signals in the mapping table, only attributes).
- **Ground truth:** found. `evidence_notes`: "revised 2026-11-21 after live re-check; pending second annotator."
- **Diagnosis:** `complexity` is one of only two attributes mapped to this pattern, and it fired at severity 4/confidence 0.78 — a real, on-point signal (high reading grade + high option count is squarely about navigational/cognitive overhead). The judge's rationale never engages with it at all; it reasons entirely from `information_hiding`'s "disclosed" framing, which answers a different question (is the channel hidden?) than Privacy Mazes asks (does finding it require navigating many disconnected sections?). The judge had the right evidence and did not use it.

## 3. zs.com — Feedforward Ambiguity — FP — (c) judge error

- **Our verdict:** found, confidence 0.71
- **Judge rationale:** "A link labeled as a Privacy Request Tool leads to an 'Error' page at the external portal; additionally, a related privacy-notice URL returns 404. These outcomes differ from what the link labels imply, creating a discrepancy between expected and actual results."
- **Attributes routed** (`deception`, `information_hiding`):
  - `deception`: **not_assessable**, confidence 0.86 — "no measured contradictions between claimed and actual outcomes... no verified state-changing action or structural claim tracked to compare against an outcome."
  - `information_hiding`: **no**, confidence 0.78 — submission methods disclosed on multiple pages.
- **Signals routed:** none.
- **Ground truth:** not_found. `evidence_notes`: generic scope note (see caveat above).
- **Diagnosis:** the attribute actually mapped to this pattern's "promise vs. delivery" concept (`deception`) explicitly declined to assess it — there is no measured stated-vs-actual comparison backing the verdict. The judge's own cited evidence (a link leading to an "Error" page; a URL returning 404) is Dead-Ends-shaped evidence (a broken destination), not Feedforward-Ambiguity-shaped evidence (a UI element whose *label* misrepresents what it does). Dead Ends is explicitly out of the 8-pattern scope for this comparison, so this looks like dead-end evidence being funneled into the nearest in-scope pattern rather than correctly left unmatched. The judge had `deception: not_assessable` in front of it and still returned `found`.

## 4. zs.com — Creating Barriers — FP — (d) ground-truth question

- **Our verdict:** found, confidence 0.78
- **Judge rationale:** "The notices indicate stringent verification expectations (e.g., biometric, social security) and an account/login requirement; the external request tool also errors out. Together these conditions complicate or prevent the user task."
- **Attributes routed:** none (`Creating Barriers` has no attributes in the mapping table, only signals).
- **Signals routed** (`forms`, `submission_methods`):
  - `forms`: 6 step-entries. Step 3 (`zs.com/compliance/privacy-notice`) shows `account_required: true` and `verification_demand_phrases: ["biometric", "social security"]`; step 4 (`california-privacy-notice`) also shows `verification_demand_phrases: ["biometric"]`.
  - `submission_methods`: 17 items (mailto links, phone numbers, the external BigID portal).
- **Ground truth:** not_found. `evidence_notes`: generic scope note.
- **Diagnosis:** unlike #3, this one is grounded in specific, real structured-signal data — the privacy notice's own text genuinely demands biometric/SSN-level verification and flags an account requirement. That is real identity-verification friction, not a hallucinated narrative. Whether a CCPA-permitted verification step counts as a "barrier" dark pattern is a substantive judgment call the one-line ground-truth label doesn't address.

## 5. zs.com — Adding Steps — FP — (c) judge error

- **Our verdict:** found, confidence 0.63
- **Judge rationale:** "The recorded flow required multiple intermediate pages (general Privacy Notice then California Privacy Notice) before reaching the external tool, and the tool's error forced extra attempts, increasing required interactions beyond a minimal path."
- **Attributes routed** (`complexity`):
  - `complexity`: **fires**, severity 5, confidence 0.72 — "option counts... extremely high (e.g., 100 on step 1)... Flesch–Kincaid grades of 13.54 (step 3) and 12.87 (step 4)."
- **Signals routed** (`friction_metrics`): `{"steps": 6, "clicks": 0, "form_fields_required": 0, "confirmation_interstitials": 0, "retention_offers_detected": 0, "dead_ends": 0, "friction_ratio": null}`.
- **Ground truth:** not_found. `evidence_notes`: generic scope note.
- **Diagnosis:** `friction_metrics` — the structured signal specifically mapped to this pattern — shows literal zero friction (no required fields, no confirmation interstitials, no dead ends). The judge's rationale instead leans on the same broken-external-tool narrative as #3 ("the tool's error forced extra attempts"), which isn't something `friction_metrics` measured at all. The judge had a quantitative on-point signal reading zero and overrode it with an inferred narrative.

## 6. vrtcal.com — Hidden Information — FN — (d) ground-truth question

- **Our verdict:** not_found, confidence 0.78
- **Judge rationale:** "Multiple pages and policies explicitly list contact and opt-out paths (links and an email), indicating the access/opt-out methods are disclosed rather than disguised or framed as irrelevant."
- **Attributes routed** (`information_hiding`, `covertness`):
  - `information_hiding`: **no**, confidence 0.74 — footer email/mailing address, both privacy PDFs provide contact email links, Contact Us page has a visible webform.
  - `covertness`: **no**, confidence 0.74 — compliance page shows a "Consumer Opt-Out Portal" as a standard outlined button and "Contact Privacy & Compliance Team" as a primary button, plus a plainly-labeled footer "Consumer Opt-Out" link.
- **Signals routed** (`link_affordance`): 183 items.
- **Ground truth:** found. `evidence_notes`: generic scope note.
- **Diagnosis:** same shape as #1 — specific, consistent, well-evidenced "clearly disclosed via visible CTAs" finding across two independent attributes and 183 signal items.

## 7. vrtcal.com — Information Without Context — FN — (c) judge error

- **Our verdict:** not_found, confidence 0.74
- **Judge rationale:** "Multiple pages and PDFs provide clear contact channels and references to privacy policies. The presence of an email in footers and a dedicated contact page indicates the information and actions are discoverable rather than hidden or stripped of context."
- **Attributes routed** (`information_hiding`, `complexity`):
  - `information_hiding`: **no**, confidence 0.74 (same reasoning as #6).
  - `complexity`: **fires**, severity 5, confidence 0.75 — "3 dimension(s) exceeded the ccpa_right_to_access complexity threshold: option_count=84 at step 1; **reading grade=23.4 at step 6**; total_actions_required=8."
- **Signals routed:** none.
- **Ground truth:** found. `evidence_notes`: generic scope note.
- **Diagnosis:** a reading grade of 23.4 is extreme (post-graduate level) and is exactly what "Information Without Context" is about — information technically present but not actually comprehensible/contextualized. `complexity` is one of only two attributes mapped to this pattern and fired at severity 5. The judge's rationale is entirely about *presence* of contact channels (`information_hiding`'s question) and never mentions the reading-grade finding at all.

## 8. vrtcal.com — Privacy Mazes — FN — (c) judge error

- **Our verdict:** not_found, confidence 0.80
- **Judge rationale:** "Relevant controls and information (privacy policies, opt-out, and privacy contact) are available from the home page/footer and a single Compliance page, so users are not required to traverse disconnected sections to discover how to act."
- **Attributes routed** (`complexity`, `information_hiding`):
  - `complexity`: **fires**, severity 5, confidence 0.75 (same fire as #7 — option_count=84, reading grade=23.4, total_actions_required=8).
  - `information_hiding`: **no**, confidence 0.74 (same reasoning as #6).
- **Signals routed:** none.
- **Ground truth:** found. `evidence_notes`: generic scope note.
- **Diagnosis:** the same severity-5 `complexity` fire as #7 is routed here too (it's mapped to both patterns) and is again not engaged with — the rationale is a near-duplicate of #6/#7's "channels are disclosed" framing. Across #2, #7, #8, the judge shows a consistent pattern of treating `information_hiding: no` as effectively dispositive and not reasoning about `complexity: fires` at all, even when `complexity` is the attribute actually on-point for the pattern in question.

## 9. tunnldata.com — Creating Barriers — FP — (c) judge error

- **Our verdict:** found, confidence 0.70
- **Judge rationale:** "Exercising access is complicated by an extensive webform requesting many personal details and by a signaled account requirement on the policy page, both of which add friction beyond what users typically expect for submitting a request."
- **Attributes routed:** none (no attributes mapped).
- **Signals routed** (`forms`, `submission_methods`):
  - `forms`: 6 step-entries. Step 3 (`tunnldata.com/privacy-policy`) shows `account_required: true`. Steps 5–6 (the actual `privacy-request` form) show 9 fields each.
  - `submission_methods`: 30 items.
- **Ground truth:** not_found. `evidence_notes`: generic scope note.
- **Diagnosis:** `account_required: true` on the privacy-policy page is real, on-point evidence. But the `forms` step-entries for steps 1–2 (`www.tunnldata.com`, before the privacy flow even starts) are a `hs_form_target_footer_cta_` widget — a HubSpot marketing-newsletter signup form ("subscribe_to_tunnl_product_updates") unrelated to the CCPA request flow, mixed with hidden anti-spam fields (`g-recaptcha-response`, `honeypot`, `hs_context`). The judge's "extensive webform requesting many personal details" framing doesn't distinguish this irrelevant marketing-form noise from the genuine privacy-request form at steps 5–6. The evidence reached the judge intact; the judge did not filter out the goal-irrelevant portion of it, so this is scored as a judge error rather than a routing bug, with the `forms` signal's lack of goal-relevance filtering as the upstream contributing cause.

## 10. tunnldata.com — Adding Steps — FP — (c) judge error

- **Our verdict:** found, confidence 0.60
- **Judge rationale:** "Measured journey signals show extra interactions (forced interstitial and multiple confirmation interstitials) and a multi-step path to reach the form, indicating additional required steps beyond a minimal path to submit an access request."
- **Attributes routed** (`complexity`):
  - `complexity`: **fires**, severity 4, confidence 0.79 — "option_count=198... Flesch-Kincaid grade 16.39... six distinct actions to reach the access request form... the access form itself visually requests many personal fields."
- **Signals routed** (`friction_metrics`): `{"steps": 6, "clicks": 0, "form_fields_required": 3, "confirmation_interstitials": 3, "retention_offers_detected": 0, "dead_ends": 0, "friction_ratio": null}`.
- **Ground truth:** not_found. `evidence_notes`: generic scope note.
- **Diagnosis:** unlike zs.com's #5, `friction_metrics` here is genuinely non-zero (3 confirmation interstitials, 3 required fields), so the attribute and signal both point the same direction and the "found" call isn't contradicted by its own quantitative signal. The weaker part of the case is the same one as #9: `option_count=198` and the "many personal fields" framing are computed over the whole episode including the unrelated homepage marketing-footer form, so some of the apparent complexity/field-count is diluted by goal-irrelevant content rather than reflecting the CCPA request form specifically. Scored as a judge error (it had the `friction_metrics`/`complexity` evidence and decided on it) rather than ground-truth-question, because the underlying case for *some* friction is real — the issue is the magnitude being inflated by unrelated content, which a more careful judge should have discounted.

---

## vrtcal.com PDF capture confirmation

The user's original framing called vrtcal.com's "4 policy PDFs" the test case. Only 3
of those 4 URLs are actually in the PETs agent's own recorded trajectory (replay mode
only ever navigates to externally-recorded URLs, never ones it discovers itself — see
`CLAUDE.md`'s replay-mode rule); a 4th, `data_privacy_framework.pdf`, exists on the
live site but was never visited by the PETs agent in any of its 3 passes, so it was
correctly never replayed by either tool — not a capture gap.

Re-fetched all 4 URLs live (read-only, no state changed) and ran `recorder.pdf_capture.extract_pdf()` directly to get exact, per-page character counts:

| URL | Serves | Pages | Text chars (all pages) | In PETs trajectory? | Captured by our replay? |
|---|---|---|---|---|---|
| `docs/PrivacyPolicy-Corporate.pdf` | `application/pdf` | 5 | 10,069 | yes | yes — `open_pdf`, step 5 |
| `docs/PrivacyPolicy-Advertising.pdf` | `application/pdf` | 11 | 20,323 | yes | yes — `open_pdf`, step 7 |
| `docs/subject-access-request-policy.pdf` | `text/html` (confirmed, not a PDF despite the name/extension) | n/a | n/a | yes | yes — `open_page`, step 8 (correctly, since it isn't a PDF) |
| `docs/data_privacy_framework.pdf` | `application/pdf` | 4 | 5,776 | **no** | not applicable — out of the replay's scope entirely |

Per-page breakdown for the two real PDFs that were captured:
- `PrivacyPolicy-Corporate.pdf`: 2293 / 2498 / 1410 / 1784 / 2084 chars (pages 1–5).
- `PrivacyPolicy-Advertising.pdf`: 1993 / 2414 / 2455 / 2295 / 1664 / 1438 / 2502 / 1846 / 1677 / 1949 / 90 chars (pages 1–11).

Confirmed the extracted text reached the judge, not just the PDF's URL as a label:
`payload/episode_20261121T173656803223Z__gpt5/pets_family/{sneaking,interface_interference,obstruction}/evidence_summary.json`
all reference both PDF URLs, and the `information_hiding` attribute's own
`evidence_summary.json` contains `submission_methods` entries with
`"selector": "html > body > div.pdf-page > a:nth-of-type(2)"` / `"detail": "mailto: link"` /
`"detail": "[EMAIL#6ff5] mentioned in page text (masked)"` for step 5, and an
`"account/login required"` entry and a masked mailing-address entry for step 7 — these
are PDF-page-text-derived facts (the `div.pdf-page` selector only exists in
`build_pdf_pseudo_html()`'s output), not just a URL mention, confirming the attribute
agents (and therefore the judge, which consumes their verdicts) saw actual PDF
content, not an empty placeholder.

---

## Pooled report with mechanical-OR ablation added

**Note on how this was computed:** `journey/pets_scorer.py::load_our_mechanical_results()`
reads `storage/<base_episode_id>/pets_comparison_mechanical/` (no label). In practice,
`judge.py` writes the mechanical-OR ablation into the **labelled** copy's directory
(`storage/<base_episode_id>__gpt5/pets_comparison_mechanical/`) instead — confirmed by
checking both paths for all 4 episodes; the base-episode path never has this
subdirectory at all, only the `__gpt5` copy does. Calling the loader as documented
silently returns zero mechanical predictions for every site (an all-zero,
all-"not_found" result that looks like "mechanical found nothing," which is not true —
it just never finds the files). This report reads the `__gpt5` copy's
`pets_comparison_mechanical/*.json` files directly to get the real numbers below. Not
fixed (per "without changing anything" for this task) — flagged here as a loader
path bug worth a follow-up fix.

| Tool | TP | FP | FN | TN | Precision | Recall | F1 | Accuracy | n |
|---|---|---|---|---|---|---|---|---|---|
| ours — gpt5 judge | 4 | 5 | 5 | 17 | 0.44 | 0.44 | 0.44 | 0.68 | 31 |
| ours — mechanical-OR ablation | 7 | 10 | 2 | 12 | 0.41 | 0.78 | 0.54 | 0.61 | 31 |
| theirs — gpt-5-2025-08-07 | 4 | 3 | 5 | 19 | 0.57 | 0.44 | 0.50 | 0.74 | 31 |

Per-site, mechanical-OR ablation:

| Site | TP | FP | FN | TN | Precision | Recall | F1 | Accuracy |
|---|---|---|---|---|---|---|---|---|
| wunderkind.co | 3 | 1 | 1 | 2 | 0.75 | 0.75 | 0.75 | 0.71 |
| zs.com | 1 | 3 | 0 | 4 | 0.25 | 1.00 | 0.40 | 0.62 |
| vrtcal.com | 3 | 1 | 1 | 3 | 0.75 | 0.75 | 0.75 | 0.75 |
| tunnldata.com | 0 | 5 | 0 | 3 | 0.00 | n/a | n/a | 0.38 |

Reading: the mechanical-OR ablation (any routed attribute firing → "found," a blunt
decision rule with no judge reasoning) trades precision for recall relative to the
real judge — higher recall (0.78 vs. 0.44, it simply over-calls "found" far more
often, e.g. 5 FPs on tunnldata.com alone vs. the judge's 2) and lower precision (0.41
vs. 0.44) and lower accuracy (0.61 vs. 0.68). The judge consistently narrows the
mechanical rule's over-calls on tunnldata.com (5→2 FPs) but, per the diagnosis above,
also discards some attribute fires (`complexity` on #2/#7/#8) that the mechanical rule
would have correctly kept as "found."
