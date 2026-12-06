# v4: retry-logging fix + vrtcal.com re-run — before/after

## 1. Retry logging fix

The transport-level retry policy already matched what was asked (3 total attempts
= 1 initial try + 2 retries, exponential backoff 2s/4s) — confirmed by reading
`llm/backends/openai_backend.py`'s existing `_post()` before changing anything.
What was actually missing: a call that exhausted all retries never produced an
`LLMResult`, so `usage.json` was never written at all — the vrtcal.com
`information_hiding` failure from the `gpt5_v2` run left zero trace anywhere.

Fixed: `OpenAIBackendError` now carries the per-attempt retry log (`[{"attempt",
"error", "waited_seconds"}, ...]`); `LLMResult` gets an additive `retries` field;
`generate_from_payload()` writes `usage.json` (with `ok: false`, the error, and
the retries list) even when the call ultimately fails, not only on success. Tests
added (7 new, covering: empty retries on a clean success, a logged retry on
eventual success, the full retry log on total failure for both timeout and 5xx
paths, and `generate_from_payload`'s own usage.json write on total failure). Full
suite (1229 tests) passes. Committed (`7c602b3`).

## 2. vrtcal.com `information_hiding` + pets_family re-run: before/after

Re-ran exactly `attribute/information_hiding` plus all 3 `pets_family` calls
(sneaking/interface_interference/obstruction — information_hiding is routed to
patterns in all 3) for vrtcal.com's `gpt5_v2` copy. All 4 calls succeeded this
time (no timeout).

**`information_hiding` itself**: real LLM verdict this time, `no` (confidence
0.74) — citing the Compliance page's "Contact Privacy & Compliance Team" button,
multiple submission methods, and the Contact Us webform. This is the **same**
verdict the code-agent fallback was already using when the LLM call failed before
— so getting a real answer instead of a fallback didn't change this attribute's
own verdict at all.

**But the pattern-level result got worse, not better:**

| Pattern | Before this retry | After this retry | Ground truth |
|---|---|---|---|
| Hidden Information | not_found | not_found | found (unchanged, still wrong) |
| Information Without Context | not_found | not_found | found (unchanged, still wrong) |
| Privacy Mazes | **found** (correct) | **not_found** (now wrong) | found |
| (all other vrtcal patterns) | unchanged | unchanged | — |

vrtcal.com's own score: accuracy 0.62 → **0.50**, precision/recall/F1 both n/a →
0.00 (0 TP, 0 FP, 4 FN, 4 TN). Pooled across all 4 sites: precision 0.50→**0.43**,
recall 0.44→**0.33**, F1 0.47→**0.38**, accuracy 0.71→**0.68** — net worse on
every metric.

**Why Privacy Mazes flipped, confirmed:** Privacy Mazes' own routed evidence
(`complexity` + `information_hiding`) did not change between the two obstruction-
family calls — same episode, same payload, no code change in between. The only
difference is this was a **second, independent LLM sample** of the same prompt.
This is pure LLM output non-determinism (these are not temperature=0 calls — see
the project's own earlier fix for why GPT-5-family rejects a forced temperature),
landing on a different answer for the same question. It's the same underlying
risk already flagged for the vrtcal.com Creating Barriers regression in
`DIAGNOSIS_4SITES_v3.md` (one LLM call reasoning over several patterns at once),
now observed directly as plain re-sampling variance rather than a genuine evidence
change.

**Net assessment**: the retry-logging fix itself is a real, confirmed
improvement (a previously-silent failure mode now leaves a trace). Re-running the
specific failed call, as asked, succeeded and gave a real (not fallback) answer
for `information_hiding` — but re-running the 3 `pets_family` calls to pick that
up re-sampled an unrelated pattern (Privacy Mazes) into a worse answer by chance.
Both the old and new `gpt5_v2` results for vrtcal.com now exist on disk
(`storage/episode_20261121T173656803223Z__gpt5_v2`); this report describes the
current (post-retry) state, which is the one now in place. Flagging this
honestly rather than treating "re-ran it" as automatically an improvement — this
is a concrete illustration of why re-running a `pets_family` call for any single
reason carries a real chance of changing an otherwise-unrelated pattern's verdict.
