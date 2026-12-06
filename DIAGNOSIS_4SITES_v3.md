# Diagnosis v3: before/after the 5 bug fixes, real judge re-run

Supersedes v2's classification table with real, measured outcomes. All 5 fixes from
`DIAGNOSIS_4SITES_v2.md` were implemented, tested, and committed (`c0152df`,
`8b159a5`, `67db33c` — the last is a correction to the `replay_mismatch` heuristic
itself, found live-testing). zs.com was re-replayed (its capture changed); all 4
sites were re-extracted, re-attributed, and re-judged for real
(`gpt-5-2025-08-07`, label `gpt5_v2`). The old `gpt5` results are kept untouched for
this comparison.

## Headline result

Of the 10 original errors: **2 fixed, 7 unchanged, 1 new regression** introduced
elsewhere (not one of the original 10). Net pooled effect: small but real —
precision 0.44→0.50, F1 0.44→0.47, accuracy 0.68→0.71 (table at the bottom).

The 2 real fixes landed exactly where expected. Most of the 7 "unchanged" cases
turned out to have a different, more interesting explanation than my v2 diagnosis
gave credit for: fixing the bug removed the FALSE evidence, but the judge found
REAL evidence for the same (wrong, relative to ground truth) verdict anyway — so
the underlying code bug is genuinely fixed, while the pattern-level verdict itself
turns out to hinge on a real definitional/judgment question I hadn't surfaced in
v2. Detail below.

## Before/after, error by error

| # | Site | Pattern | v2 classification | Result |
|---|---|---|---|---|
| 1 | wunderkind.co | Hidden Information | judge/definition gap | **Unchanged** (expected — not touched by any of the 5 fixes) |
| 2 | wunderkind.co | Privacy Mazes | judge/definition gap | **Unchanged** (expected) |
| 3 | zs.com | Feedforward Ambiguity | bug (fix now) | **Unchanged — re-diagnosed** (see below) |
| 4 | zs.com | Creating Barriers | bug (fix now) | **Unchanged — underlying bug confirmed fixed, verdict still wrong for a different reason** |
| 5 | zs.com | Adding Steps | bug (fix now) | **Unchanged — re-diagnosed** (see below) |
| 6 | vrtcal.com | Hidden Information | judge/definition gap | **Unchanged** (also: its `information_hiding` attribute call failed this run on a network timeout, not a budget/reasoning issue — fell back to the code agent's own verdict, same as before) |
| 7 | vrtcal.com | Information Without Context | judge/definition gap | **Unchanged** (expected) |
| 8 | vrtcal.com | Privacy Mazes | judge/definition gap | **FIXED** |
| 9 | tunnldata.com | Creating Barriers | bug (fix now) | **Unchanged — underlying bug confirmed fixed, verdict still wrong for a different reason** |
| 10 | tunnldata.com | Adding Steps | bug (fix now) | **FIXED** |

Plus one new regression, not among the original 10:

| Site | Pattern | Before | After | What happened |
|---|---|---|---|---|
| vrtcal.com | Creating Barriers | found (correct, TP) | not_found (now wrong, FN) | See "The one regression" below |

### #8 — FIXED: vrtcal.com Privacy Mazes

Exactly as predicted. Fix 5 (reading-grade landmark exclusion) corrected
`complexity`'s own verdict — it still fires, but on accurate numbers instead of the
nav-text-inflated 23.4. With that, the judge now correctly calls this `found`.

### #10 — FIXED: tunnldata.com Adding Steps

Exactly as predicted. Fix 4 (flow-scoping) removed the homepage marketing form's
fields from `friction_metrics.form_fields_required`, and the judge no longer treats
that unrelated noise as part of the request flow's own burden. Now correctly
`not_found`.

### #3, #5 — re-diagnosed: zs.com Feedforward Ambiguity / Adding Steps

**My v2 root-cause attribution was incomplete.** The fragment fix (fix 1) is real
and genuinely fixed what it targeted — confirmed: zs.com's BigID consumer-request
portal now renders the actual working form ("ZS Privacy Center... step 1 of 3...
Welcome to the ZS...") instead of an "Error" page. But that was never the only
thing driving these two verdicts. The judge's NEW rationale for both still cites:

- **Feedforward Ambiguity** (still found, 0.70): *"a related privacy notice URL
  returns a 404 page"* — citing `https://www.zs.com/content/zs/en/compliance/
  privacy-notice`, a URL **genuinely, independently 404s on the live site**
  (confirmed directly in our own captured DOM: `"404 | ZS"`, `window.errorCode =
  '404'`) — this is a real site fact, not a capture artifact, and it's a
  *different* URL than the BigID portal my fix addressed.
- **Adding Steps** (still found, 0.74): now cites the BigID portal correctly
  (fragment fixed), but the specific complaint — *"complete preliminary required
  inputs (country selection) before choosing an action"* — is also a **real,
  accurately observed** step: the PETs agent's own transcript shows it typing
  "United States" and clicking "Next" before reaching the request-type menu.

Both are now grounded in real, confirmed site behavior, not a capture bug or a
fabricated signal. Whether a currently-broken-but-seemingly-orphaned 404 link
constitutes "Feedforward Ambiguity," or whether asking for a country before
determining which privacy regime applies constitutes "Adding Steps," are genuine
definitional questions — **re-classified from bug to judge/definition gap**. The
real note for zs.com's Adding Steps says *"Today you just send one email...
annotators most likely saw ZS's old online request form, which was removed"* —
consistent with there being a real, live discrepancy between what the ground-truth
annotators saw (an old form) and what's live today (BigID portal with a country
step, and one dead link elsewhere on the site) that neither the old nor the new
run resolves on its own.

### #4, #9 — bug confirmed fixed; verdict unchanged for an unrelated reason

**zs.com Creating Barriers**: the false evidence (biometric/social-security data-
category text, the negated "do not create a profile" sentence) is confirmed GONE
from the new rationale — fix 3 worked exactly as intended. But the judge's NEW
rationale pivoted to the SAME real 404 as #3 (*"the broken privacy-notice link
blocks access"*) to justify `found` anyway. The forms.py bug is fixed and verified;
the cell is still wrong because of the same real, orphaned 404 link discussed
above — a judge/definition question, not a remaining code bug.

**tunnldata.com Creating Barriers**: confirmed the marketing-form/anti-spam
contamination is gone from the forms evidence (fix 4 worked). But the judge's NEW
rationale now cites the REAL request form's own field list directly (*"numerous
required personal/address fields... First name, Last name, Address line 1,
City..."*) and still calls it `found`. This is a genuine disagreement about
whether a standard CCPA-request field set (name/address/city/state/zip) counts as
an unreasonable barrier — the real note says *"the form only asks for basics like
name, email and address"* (not_found) — i.e., the ground-truth annotator looked at
the same fields and reached the opposite conclusion from the judge. **Judge/
definition gap, not a code bug** — the bug that WAS there (marketing-form
contamination) is fixed.

### The one regression: vrtcal.com Creating Barriers

Not one of the original 10 — this pattern was **correctly `found` before** (a true
positive) and is now **wrongly `not_found`**. Traced the cause:

- `forms`/`submission_methods` evidence for this pattern is **byte-for-byte
  identical** before and after (confirmed directly) — none of the 5 fixes touched
  the evidence this pattern is actually routed. Ruled out forms.py/friction.py.
- The `complexity` attribute's own verdict for this episode changed significantly:
  **before**, `fires`, severity 5, confidence 0.75, explicitly citing the
  (inflated) `reading grade=23.4 at step 6`; **after**, no longer fires at all
  (severity `None`, confidence 0.55, *"potential complexity but not decisively
  tied to a single rights-request decision point"*) — this is fix 5 working
  correctly (the 23.4 was the exact nav-text artifact it was built to remove).
- `Creating Barriers` has **no attributes of its own routed to it** (confirmed in
  `config/pets_attribute_mapping.v1.yaml` — only `forms`/`submission_methods`
  signals). All 4 obstruction-family patterns (Creating Barriers, Adding Steps,
  Privacy Mazes, Dead Ends) are judged in a **single combined LLM call** sharing
  one prompt, though. The most likely explanation: the LLM's holistic read of
  "how obstructed is this flow" leaned on `complexity`'s own strong, routed-
  elsewhere signal even when reasoning about Creating Barriers specifically: once
  that signal correctly weakened, the model's overall impression of the site
  shifted, and it stopped calling Creating Barriers `found` too — even though the
  evidence actually routed to Creating Barriers itself never changed.

This is a disclosed limitation of the current architecture (one LLM call reasons
over all patterns in a family at once, so a correct change to one pattern's
evidence can shift an unrelated pattern's verdict) rather than a new bug any of
the 5 fixes introduced directly. Not fixed here — would need the pets_family judge
redesigned to isolate per-pattern reasoning, out of scope for this session.

## Pooled report (before vs. after vs. mechanical-OR vs. theirs)

| Tool | TP | FP | FN | TN | Precision | Recall | F1 | Accuracy | n |
|---|---|---|---|---|---|---|---|---|---|
| ours — gpt5 (OLD, pre-fix) | 4 | 5 | 5 | 17 | 0.44 | 0.44 | 0.44 | 0.68 | 31 |
| ours — gpt5_v2 (NEW, post-fix) | 4 | 4 | 5 | 18 | 0.50 | 0.44 | 0.47 | 0.71 | 31 |
| ours — mechanical-OR (recomputed on fixed signals) | 4 | 7 | 5 | 15 | 0.36 | 0.44 | 0.40 | 0.61 | 31 |
| theirs — gpt-5-2025-08-07 | 4 | 3 | 5 | 19 | 0.57 | 0.44 | 0.50 | 0.74 | 31 |

Mechanical-OR's own TP dropped from 7 (pre-fix) to 4 (post-fix) alongside its FP
drop (10→7) — expected, not a new problem: several of its old TPs were "right
verdict, wrong reason," riding the exact same false signal fires (biometric/SSN
phantom matches, marketing-form noise, inflated reading grade) that the 5 fixes
correctly removed. A blunter rule loses some lucky correct answers along with the
wrong ones when the noise it was leaning on gets cleaned up.

Per-site (`gpt5_v2`):

| Site | TP | FP | FN | TN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|---|
| wunderkind.co | 2 | 0 | 2 | 3 | 1.00 | 0.50 | 0.67 |
| zs.com | 1 | 3 | 0 | 4 | 0.25 | 1.00 | 0.40 |
| vrtcal.com | 1 | 0 | 3 | 4 | 1.00 | 0.25 | 0.40 |
| tunnldata.com | 0 | 1 | 0 | 7 | 0.00 | n/a | n/a |

Coverage (`gpt5_v2`): 4/4 sites with output, 0 `verification_issue.blocked` runs.
One attribute call (vrtcal.com's `information_hiding`) failed on a real OpenAI API
network timeout (not budget/reasoning) and fell back to the code agent's own
verdict — disclosed, not re-run (see "what's still open").

## A bug found and fixed mid-re-run (not in the original 5)

Live-testing zs.com's replay after the fragment fix, `replay_mismatch` itself
produced a false positive: the real, fully-rendered BigID form page (5,600+ chars
of real content — "step 1 of 3... Welcome to the ZS...") still contains a leftover
`<noscript>`-style "You need to enable JavaScript to run this app." fallback string
in its raw HTML, common SPA boilerplate present whether or not the app actually
mounted. The marker-phrase check now only applies to pages short enough to
plausibly BE an error boundary (a real one was ~190 chars); fixed, tested
(regression test added), committed (`67db33c`) before the real zs.com replay was
run.

## What's still open

- vrtcal.com's `information_hiding` attribute call failed on a network timeout
  this run — not re-run (consistent with how this project has treated transient
  LLM-call failures throughout: disclosed, falls back to the code agent's own
  verdict, not silently retried at extra cost).
- The cross-pattern "one family, one LLM call" contamination behind the vrtcal.com
  Creating Barriers regression is a real, disclosed architecture limitation, not
  fixed here.
- #1, #2, #6, #7, #9's remaining judge/definition gaps (complexity under-weighted
  relative to information_hiding; a reasonable CCPA field set vs. "Creating
  Barriers"; a real but seemingly orphaned 404 vs. "Feedforward Ambiguity"/
  "Adding Steps") are calibration/prompt-engineering work for dev sites, per your
  own framing — not touched.
