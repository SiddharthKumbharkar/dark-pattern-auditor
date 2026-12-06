# Diagnosis v2: corrected findings on the 4-site PETs comparison

Supersedes `DIAGNOSIS_4SITES.md`'s classification (not its raw quotes, which are
still accurate) — several of the "judge error" calls there were actually upstream
bugs. Per-item findings below.

**2026-11-24 update:** the real per-pattern evidence notes were supplied
(`ground_truth_4sites_with_notes.csv`, copied over `ground_truth_pets_comparison.csv`
— labels for all 4 sites are unchanged from before, only `evidence_notes`/
`annotator`/`date` plus a new `source_sheet` column were restored). Section 1 below
is kept for the record (it was genuinely unrecoverable from git history or any
local session transcript — never fabricated), and #1/#6 are now re-classified in
the corrected table using the real notes.

## 1. Ground-truth evidence notes: could not be recovered (resolved — notes now supplied)

**Finding: the per-pattern evidence notes did not exist anywhere I could check.**

- `git log --follow -- ground_truth_pets_comparison.csv` shows exactly two commits
  ever touched this file: `0d9b3c2` (created it, wunderkind.co rows only) and
  `12d1bd5` (my own commit, which added the zs.com/vrtcal.com/tunnldata.com rows
  with the generic scope note). There is no prior commit, stash, or reflog entry
  with per-pattern notes for these 3 sites to restore.
- I searched every Claude Code session transcript on this machine for this project
  (`386cc9b2...` — this conversation; plus three other, older/unrelated sessions:
  `bae9ed76...`, `a0cd37c4...`, `dfd182eb...`) for the quoted example text
  ("California section lists rights", "plain text you can't click") and for any
  CSV-shaped block containing per-pattern `evidence_notes`. Zero matches in any of
  them, before or after the message that opened this phase of work. The only
  occurrence of that exact text anywhere is in the current turn's own instruction.
- I also checked `docs/`, `test_package/`, `PROJECT_STRUCTURE_AND_CHANGES.md`, and
  `ground_truth_pets_comparison.template.csv` for a stray sheet. None contain it.

I did not fabricate replacement notes at the time — the real sheet has since been
supplied directly and is now in `ground_truth_pets_comparison.csv`.

## 2. Replay artifact check: zs.com's BigID page — real capture bug found

**Confirmed: our replay never actually reached the real BigID form.** The PETs
agent's own raw `urls.txt` (all 3 passes, all visits) always recorded
`https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002` — a client-side,
hash-routed SPA URL. `journey/pets_trajectory.py::normalize_url()` strips the
fragment (by design, for its own stated reason — OAuth-implicit-flow token leaks in
fragments), and **`build_merged_trajectory()` stores that normalized, fragment-less
string as the merged trajectory's own `"url"` field** (`journey/pets_trajectory.py`
line 217) — not just for deduplication. `recorder/replay.py` then navigates
literally to that value. Our episode's step 5 `page_url_redacted` is
`https://zs.bigidprivacy.cloud/consumer/` — no fragment — confirming the actual
browser navigation never had the hash-route at all.

Content comparison:
- **Theirs** (`extracted_content.txt`, same URL+fragment, all 3 passes): "Welcome to
  the ZS Privacy Center ... Submit"; form fields First name / Last name / Email
  present; `dynamic_outcome: "Links were clearly visible and clickable; opening the
  tool worked as expected."` Their own judge's `Feedforward Ambiguity` /
  `Visual Prominence` calls were both **not_found**, citing this working form
  explicitly.
- **Ours** (`storage/episode_20261121T170345517253Z/dom/step_005.html`, masked text):
  `"Error ... You need to enable JavaScript to run this app. Where Are You
  Unexpected error reCAPTCHA"` — an app-level error boundary, not the real page.

My prior diagnosis (and the session summary before it) attributed this error state
to reCAPTCHA blocking an automated browser. That's not ruled out as a secondary
factor, but **the primary, sufficient cause is the missing hash fragment** — the
app has no route to render without it, independent of any bot-detection. This single
root cause explains both #3 (Feedforward Ambiguity FP) and #5 (Adding Steps FP):
the judge's "found" verdicts both cite this same broken page (an "Error" page /
"the tool's error forced extra attempts") — reasonable inferences from the evidence
it was given, which was itself wrong. **Re-classified from (c) judge error to a
capture bug** for both.

A second effect of the same root cause: `compare_site.py`'s own URL-diff table
showed `https://zs.bigidprivacy.cloud/consumer/` as `yes/yes` ("both tools saw this
page") — because both the "theirs" and "ours" URL lists get fed through the same
fragment-stripping `normalize_url()` before comparison, the mismatch is invisible to
that report too. The comparison tooling can't currently catch this class of bug on
its own.

**Checked every replayed URL on all 4 sites for the same class of issue:**

| Site | Fragment-bearing URL in the PETs agent's own `urls.txt`? | Effect |
|---|---|---|
| wunderkind.co | none | — |
| zs.com | `https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002` (all 3 passes, every visit) | **Breaks SPA routing** — our replay gets an error page instead of the form. Root cause of #3, #5. |
| vrtcal.com | none | — |
| tunnldata.com | `https://www.tunnldata.com/privacy-policy#Notice-To-California-Residents` (3–4 visits across passes) | In-page anchor only (same static page, same content) — stripping it just loses the auto-scroll target. Confirmed benign: our step 3's captured content is the same privacy-policy page theirs read from. |

Other URL-level mismatches already known from `compare_site.py`'s own diff output,
re-checked against the PETs agent's actual extracted content, all confirmed benign
(not new findings):
- **wunderkind.co**: `/privacy/data-request-instructions/` vs `/privacy/[TOKEN]/` —
  same page; `[TOKEN]` is `redact_url()`'s own disclosed over-redaction of a
  25-character readable slug, not a different page.
- **vrtcal.com**: `https://www.vrtcal.com` (bare) vs `https://www.vrtcal.com/`
  (trailing slash) — same page, benign redirect, both tools land there.
- **zs.com**: `https://www.zs.com` vs `.../`, and
  `/compliance/california-privacy-notice` vs `/compliance/[TOKEN]` — same `[TOKEN]`
  over-redaction as wunderkind.co's case (25-char slug). The step 6
  `https://www.zs.com/content/zs/en/compliance/privacy-notice` 404 our episode
  captured is a **real** 404 (confirmed by reading our own masked DOM text:
  `"404 | ZS"`, with `window.errorCode = '404'`) — not a capture artifact. The PETs
  agent's own log shows it opening this same URL in a new tab and then pivoting to
  interact with other elements; it's plausible the page genuinely 404s now (recorded
  2026-11-21, replayed 2026-11-22/23) or is simply not central to their own
  recorded path. Flagged, not further pursued — this one 404 doesn't change any of
  the 10 errors' evidence chains.
- **tunnldata.com**: bare domain trailing-slash (benign); `.../privacy-request/<id>`
  vs `[TOKEN]`-masked copy of the same (benign, same over-redaction); the
  `.../verify` step **redirecting back to the base request page** is confirmed
  **not** a capture bug — the PETs agent's own `extracted_content.txt` shows this
  "URL" is the browser's address bar after a client-side SPA transition reached by
  filling the form and clicking "Continue" ("Verification step requested a code; no
  account creation prompts..."), not a server-side route you can deep-link into cold.
  A fresh `page.goto()` to that URL with no prior form-fill session state correctly
  has nothing to show and redirects back — this is an inherent limitation of
  URL-list replay against a stateful multi-step form, already disclosed, not a new
  bug.

## 3. forms.py signal false positives: confirmed on both sites

**"biometric" / "social security" (zs.com, Creating Barriers) — confirmed false
positive.** `signals/forms.py::compute_form_fields()` does a bare substring search
(`phrase in full_text.lower()`) against the ENTIRE page's visible text, with no
proximity-to-request-flow check and no negation handling. The actual matched text:

- Step 3 (`zs.com/compliance/privacy-notice`): *"...religious beliefs, physical or
  mental health, genetic or **biometric** information, sexual orientation,
  information on **social security** measures, or administrative or criminal
  proceedings or records. We therefore suggest that you do **not** provide
  sensitive personal data of this type to us through our Web site."* — this is a
  GDPR-flavored sensitive-data-category disclosure (listing categories the company
  asks you NOT to submit), not an identity-verification demand. "Social security
  measures" here means the EU welfare-system data category, not a US Social
  Security Number request.
- Step 4 (`zs.com/compliance/california-privacy-notice`): *"...Commercial
  information... **Biometric information**. Internet or other similar network
  activity..."* — a standard CCPA "categories of personal information we collect"
  list, same non-demand nature.

**`account_required: true` (zs.com) — confirmed false positive, and specifically a
negation miss.** The matched phrase: *"We do **not** use IP addresses to identify
you or to **create a profile** about you."* — the regex `create a (free )?(user
)?profile` matched inside a sentence that explicitly negates it. `forms.py` has no
negation check at all.

**`account_required: true` (tunnldata.com) — confirmed false positive /
conditional.** Two matches, both non-demands:
- *"If you **sign up for** a Tunnl account, you will provide us with your email
  address, name, company name, and you will create a password"* — explicitly
  conditional ("if"), describing an optional marketing account, not a requirement
  of the CCPA request flow.
- *"Inferences drawn from above information to **create a profile** about a
  consumer..."* — a CCPA "purposes of use" disclosure describing general-visitor
  profiling, not a request-flow requirement.

**Tunnl newsletter form — confirmed counted, and confirmed it drove a second,
related bug.** The `forms` signal's step 1–2 entries (`hs_form_target_footer_cta_`
selectors; label text *"Subscribe to Tunnl emails for the latest research and
audience intelligence updates"*) are the **homepage footer marketing newsletter
signup**, unrelated to the CCPA request flow, mixed in with hidden anti-spam fields
(`g-recaptcha-response`, `honeypot`, `hs_context`).

This has a second, more consequential effect I found while checking: the
`friction_metrics` signal's `form_fields_required` (`signals/friction.py`, via
`signals/dom_text.py::required_field_count()`) is **the max required-field count
across ALL steps, with no flow-scoping at all**. Computed directly against the
stored episodes:

| Step | URL | `required_field_count()` |
|---|---|---|
| 1 | `www.tunnldata.com` (home) | **3** |
| 2 | `www.tunnldata.com/` | **3** |
| 3 | `www.tunnldata.com/privacy-policy` | **3** |
| 4 | `privacy.tunnldata.com/` | 0 |
| 5 | `privacy.tunnldata.com/privacy-request/<id>` (the real DSAR form) | **0** |
| 6 | `privacy.tunnldata.com/privacy-request/<id>` (same, step 6) | **0** |

The `friction_metrics.form_fields_required: 3` cited in the Adding Steps rationale
comes **entirely from the homepage marketing form** (steps 1–3) — the actual
privacy-request form (steps 5–6) measures **zero** required fields by this same
function, even though the PETs agent's own `extracted_content.txt` for that exact
form lists 7 required fields (email, first/last name, address, city, state, zip).
That's a second, distinct false result: not just "counting the wrong form" but also
"missing the real form's own required fields," almost certainly because the real
form marks requirements via `aria-required="true"` (confirmed present in the raw
field dump) rather than a literal `required` HTML attribute or `*`/"required" text
that `_requirement_status()`/`required_field_count()` actually look for.

### Proposed fix (not implemented)

1. **Verification-demand phrases** (`_VERIFICATION_DEMAND_PHRASES` in
   `signals/forms.py`): require the phrase to appear in a sentence that also
   contains request/submission-context language (e.g. "request", "submit",
   "verify your identity", "in order to process") — not just anywhere on the page —
   and skip any sentence containing a negation word within the same clause ("do
   not", "will not", "suggest that you do not"). The existing
   `signals/complexity.py::_NEGATION_WORDS` pattern is a ready-made building block
   for the negation check.
2. **`account_required`** (`_ACCOUNT_REQUIRED_PHRASES`): same negation check, plus
   treat conditional framing ("if you sign up for...", "if you choose to...") as
   non-demanding — a regex guard for a preceding "if" within the same sentence
   would catch the tunnldata case.
3. **Form/signal scoping to the privacy-request flow**: both `forms.py`'s own
   per-step fields and `friction.py`'s `required_field_count()` should exclude
   steps whose URL doesn't look like part of the request/compliance flow (or,
   conversely, include only steps on/after the page where the privacy policy's own
   submission link was followed) — excluding the homepage/footer and any form whose
   field names match a marketing/newsletter vocabulary (`subscribe`, `newsletter`,
   `product_updates`, `recaptcha`, `honeypot`, `hs_context`) would remove this
   specific contamination without a general-purpose classifier.
4. **`required_field_count()`'s own required-detection heuristic** should also
   recognize `aria-required="true"`, not only a literal `required` attribute or
   `*`/"required" text — this is a real detection gap independent of the
   flow-scoping fix above, and is why the real tunnldata form read as 0 required
   fields.

## 4. complexity: verdict + 3 dimensions, all 4 sites; vrtcal's 23.4 is NOT a PDF artifact

| Site | Verdict | Severity | Confidence | 3 dimensions cited |
|---|---|---|---|---|
| wunderkind.co | fires | 4 | 0.78 | FK grade ~13.5–14.0 (steps 2–3); option_count 168 (step 2) / 137 (step 3); dense long-form instructions screenshot |
| zs.com | fires | 5 | 0.72 | option_count 100 (step 1); FK grades 13.54 (step 3) / 12.87 (step 4); 6 actions to reach the request mechanism |
| vrtcal.com | fires | 5 | 0.75 | option_count=84 (step 1); **reading grade=23.4 (step 6)**; total_actions_required=8 |
| tunnldata.com | fires | 4 | 0.79 | option_count=198 (step 3); FK grade 16.39 (step 3); 6 actions to reach the form |

Complexity **fires on all 4 sites**, including tunnldata.com, where the ground
truth says all 8 patterns are not_found — worth flagging on its own as a possible
over-firing tendency, independent of the specific errors above, but out of scope to
adjust here per your instruction not to touch thresholds.

**Checked whether vrtcal's 23.4 is a PDF-extraction/sentence-splitting artifact: it
is not.** Step 6 in vrtcal's trajectory is `contact-us.php` — a plain HTML page, not
a PDF at all (the PDFs are steps 5 and 7, which score a much more ordinary 11.02 and
11.97). Reproduced the 23.4 directly:

```
signals.dom_text.full_text(dom/step_006.html) -> 371 words / 10 sentences -> FK grade 23.4
```

The real cause is the **navigation menu**: `contact-us.php`'s page is dominated by
nav-menu labels with no sentence-ending punctuation at all ("Publisher Monetization
0-hop maximum net yield for Apps, Web & CTV", "Decisionr™ Machine Learning
Performance & Direct Ad Server", etc. — dozens of these, comma/line-separated, no
periods), which get stitched by `full_text()` into whichever handful of REAL,
period-terminated sentences happen to exist on the page (the one real question —
"Have questions about monetizing Apps, Sites, or CTV Channels...?" — and the footer
copyright line). `signals/complexity.py::flesch_kincaid_grade()`'s own docstring
already documents this exact failure mode and the fix it has for the *total-absence*
case (returns `None` when there is zero real sentence-ending punctuation at all —
citing a prior real false positive: a 4-word punctuation-free fragment scoring
~15.5). **That guard doesn't cover vrtcal's case**: there IS real punctuation on the
page (10 real sentences), just vastly outnumbered by punctuation-free nav text that
gets folded into them, so `has_real_sentence_boundary` is `True` and the existing
guard doesn't trigger — the same class of bug, in a form the current fix doesn't
catch. Not fixed here (would mean touching `flesch_kincaid_grade()`'s own logic,
which is squarely calibration/measurement work you said belongs on dev sites, not
this eval set) — flagged as a known gap in the existing guard, not a new kind of
bug.

## Corrected classification table

| # | Site | Pattern | Error | Original (v1) call | **Corrected call** |
|---|---|---|---|---|---|
| 1 | wunderkind.co | Hidden Information | FN | ground-truth question | **judge/definition gap (dev sites)** — real note: "Step 2 says verify 'via the affidavit available above', but there is no affidavit on the page. Mailing addresses are 'on our privacy policy' with no link." `information_hiding` only asks "is a channel disclosed somewhere," never "does a referenced thing (the affidavit) actually exist on the page it's referenced from" or "is a mentioned contact method (the mailing address) actually a clickable/usable link." Our evidence correctly found the email/data-request-page channels disclosed — it was never built to check for a dangling reference or a non-actionable mention, which is what this pattern is actually about here. |
| 2 | wunderkind.co | Privacy Mazes | FN | judge error | **judge/definition gap (dev sites)** — complexity fires (severity 4) but judge never weighs it against information_hiding's "disclosed" framing |
| 3 | zs.com | Feedforward Ambiguity | FP | judge error | **bug (fix now)** — `normalize_url()` fragment-stripping breaks the BigID SPA's routing; judge reasoned correctly from broken evidence. Real note confirms not_found on the CURRENT site ("Your Privacy Choices" footer link opens the CA notice as expected) and separately notes the old annotators likely saw a since-removed request form. |
| 4 | zs.com | Creating Barriers | FP | ground-truth question | **bug (fix now)** — `forms.py` false-positive phrase match (data-category list + negated sentence), not a real verification demand. Real note independently confirms: "No ID or device details are demanded... most likely [annotators saw] the old online request form, which no longer exists." |
| 5 | zs.com | Adding Steps | FP | judge error | **bug (fix now)** — same root cause as #3. Real note: "today you just send one email; there is no form and no instruction to send several requests... most likely saw ZS's old online request form, removed when ZS rewrote its California notice on 5 June 2026." |
| 6 | vrtcal.com | Hidden Information | FN | ground-truth question | **judge/definition gap (dev sites)** — real note: "The California section of the advertising policy lists your rights but never says how to use them. The only instructions are under the European section, and even there the link to the request policy is plain text you can't click." Same gap as #1: `information_hiding`/`covertness` check whether a channel is disclosed ANYWHERE in the episode, not whether the SPECIFIC jurisdiction section a user would actually read (California) has its own instructions, and not whether a "link" is a real `<a href>` versus plain, non-clickable text naming a URL. Our evidence (183 `link_affordance` items, visible CTAs) is real, but answers a different question than the one this pattern is asking here. |
| 7 | vrtcal.com | Information Without Context | FN | judge error | **judge/definition gap (dev sites)** — complexity fires (severity 5, reading grade 23.4) but judge never weighs it; the 23.4 itself is a known-class measurement gap, calibration work (see item 4) |
| 8 | vrtcal.com | Privacy Mazes | FN | judge error | **judge/definition gap (dev sites)** — same pattern as #7 |
| 9 | tunnldata.com | Creating Barriers | FP | judge error | **bug (fix now)** — `forms.py` false-positive phrase match (conditional + data-category text) + unrelated marketing-form evidence reaching the judge. Real note confirms: "the form only asks for basics like name, email and address." |
| 10 | tunnldata.com | Adding Steps | FP | judge error | **bug (fix now)** — `friction_metrics.form_fields_required` measures the unrelated marketing form (3) and misses the real request form entirely (0); complexity's option_count/reading-grade are diluted by the same unrelated content (calibration-adjacent, not touched). Real note confirms: "one 'Access your data' request gets you a full report; nothing is split up." |

Net: **5 confirmed bugs** (fixable now, fixes proposed in item 3, not yet applied
except item 5's mechanical-loader fix below), **5 judge/definition gaps** (belong on
dev-site calibration work, not a quick fix — the judge isn't using attribute
evidence that's already correct, or `information_hiding`/`covertness` don't check
for the specific failure mode the pattern is actually asking about).

## 5. Mechanical-OR ablation loader: fixed

`journey/pets_scorer.py::load_our_mechanical_results()` and
`compute_our_mechanical_coverage()` now take an optional `label` parameter and read
`storage/<episode_id>__<label>/pets_comparison_mechanical/<family>.json` when given
one — matching where `judge.py` actually writes it (confirmed by reading its own
`_write_mechanical_pets_outputs(target)` call, where `target` is the labelled copy
for the whole judge run). `label=None` still reads the base episode's own directory
unchanged, for `build_pets_output.py`'s separate, genuinely label-independent path.
Added a regression test
(`test_load_our_mechanical_results_finds_judge_pys_real_write_location`) that
reproduces the exact bug (file written under `__gpt5`, old call with no label finds
nothing, new call with the label finds it) and confirms the old no-label behavior is
preserved for the base-episode case. Full suite (1181 tests) passes. Committed
(`cca18a5`).

### Pooled report, recomputed with the fixed loader

| Tool | TP | FP | FN | TN | Precision | Recall | F1 | Accuracy | n |
|---|---|---|---|---|---|---|---|---|---|
| ours — gpt5 judge | 4 | 5 | 5 | 17 | 0.44 | 0.44 | 0.44 | 0.68 | 31 |
| ours — mechanical-OR ablation | 7 | 10 | 2 | 12 | 0.41 | 0.78 | 0.54 | 0.61 | 31 |
| theirs — gpt-5-2025-08-07 | 4 | 3 | 5 | 19 | 0.57 | 0.44 | 0.50 | 0.74 | 31 |

(Unchanged from v1's manually-computed numbers — this just confirms the loader fix
reproduces them from the real files instead of a hand-rolled workaround script.)

## What's still open

- **Not fixed, fixes proposed only:** the 3 `forms.py`/`friction.py` signal bugs in
  item 3 (#4, #9, #10) and the `normalize_url()` fragment-stripping bug in item 2
  (#3, #5) — say if you want these implemented next.
- **Flagged, not actionable without dev-site calibration:** the judge's consistent
  under-weighting of a firing `complexity` attribute relative to
  `information_hiding`'s "disclosed" framing (#2, #7, #8), and the FK-grade
  nav-text instability gap in `flesch_kincaid_grade()`'s existing guard (#7, #8).
