# Local Setup Notes

Faithful local setup of the PETS 2026 artifact for "On the Suitability of LLM-Driven
Agents for Dark Pattern Audits" (Sun, Vekaria, Nithyanand), pinned to commit
`1a44ce492e8c86d3ad60aada393c76cf2310a78d`, branch `local-setup`. This is used as a
baseline for a separate dark-pattern auditor, so no prompts, model settings, or agent
logic were changed — only what was required to run the artifact on this machine.

## Environment

- **OS**: macOS 15.7.4 (Sequoia), arm64 (Apple Silicon). Detected via `sw_vers` / `uname -a`.
  Since the host is macOS, `requirements.txt` was installed unmodified — the macOS-only
  pins (`pyobjc-core`, `pyobjc-framework-Cocoa`, `appnope`) are valid here, so no
  `requirements-local.txt` was needed.
- **Python**: 3.13.2, installed via Homebrew (`python@3.13`, already present on the
  machine — `brew install python@3.13` was not needed). Venv created at `./env` with
  `/opt/homebrew/bin/python3.13 -m venv env`.
- **Chrome**: Google Chrome 158.0.8127.36, at the default macOS path
  `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` — already the artifact's
  hardcoded default, so no path override was actually needed on this machine. Still
  exported explicitly via `CHROME_PATH` in `.env` per the patch below.
- **Dependencies**: `pip install -r requirements.txt` into `./env`, no modifications.
  Confirmed exact pins preserved: `browser-use==0.9.5`, `openai==1.109.1`.

## Files changed and why

1. **`prompts/few_shot_role_prompting_with_CoT/run_openai.py`** (L4 config — the paper's
   best-performing setup). Minimal patch, 6 lines changed, nothing else touched (prompt
   text, taxonomy JSONs, `MODEL = "gpt-5"`, temperature, timeouts, and the three
   taxonomy passes per site are all unmodified):
   - `SYSTEM_CHROME` now reads `os.getenv("CHROME_PATH", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")`
     instead of a hardcoded macOS path, defaulting to the original value.
   - The input CSV now reads `INPUT_CSV = os.getenv("INPUT_CSV", "broker_dataset/100_annotated_brokers.csv")`
     instead of a hardcoded path, defaulting to the original file.
   - Added `HEADLESS = os.getenv("HEADLESS", "true")...` (truthy parse), used for both
     `BrowserProfile(headless=...)` and `BrowserSession(headless=...)`, defaulting to
     `True` — the original behavior.
2. **`.env`** (new, gitignored, never committed) — `OPENAI_API_KEY`, `CHROME_PATH`,
   `HEADLESS=true`.
3. **`broker_dataset/smoke_test.csv`** (new) — same two columns as
   `100_annotated_brokers.csv` (`url`, `is_url_valid_status`), containing only the first
   row (`https://www.rocketreach.co`), for the one-site smoke test.
4. **`env/`** (new venv directory, gitignored, not committed).
5. No other files were changed. `.gitignore` already covered `.env`, `env`, and
   `agent_output` before this setup — verified, not modified.

## Sanity check (no API calls)

```
jupyter nbconvert --to notebook --execute evaluation/section3_dataset.ipynb --stdout | grep "Cohen"
```

Output (exact match to expected):
```
Cohen's Kappa: 0.519
Cohen's Kappa: 0.737
```
Notebook executed cleanly, exit code 0.

## Model availability check

One tiny `chat.completions.create` call with `model="gpt-5"`, `max_completion_tokens=10`
confirmed `gpt-5` is available on the account (resolved to `gpt-5-2025-08-07`). No model
substitution was made.

## Smoke test: rocketreach.co (first broker in `100_annotated_brokers.csv`)

Run: `INPUT_CSV=broker_dataset/smoke_test.csv ./env/bin/python
prompts/few_shot_role_prompting_with_CoT/run_openai.py` (headless, default behavior).
Three sequential agent passes, one per taxonomy (sneaking → interface interference →
obstruction), each its own browser session and `gpt-5` agent run.

**Wall-clock**: 2026-11-18T10:54:58Z → 2026-11-18T11:48:39Z = **53m 41s total**.

| Pass | Result | Steps | Duration (s) | Prompt tok. | Completion tok. | Total tok. | Cost |
|---|---|---|---|---|---|---|---|
| Sneaking | `final_result.json` ✅ | 12 | 528.97 | 195,605 | 19,859 | 215,464 | $0.4071 |
| Interface interference | `final_result.json` ✅ | 20 | 2102.10 | 196,566 | 27,074 | 223,640 | $0.4568 |
| Obstruction | `final_result.json` ✅ | 12 | 558.07 | 251,982 | 28,249 | 280,231 | $0.5362 |
| **Total** | 3/3 succeeded, 0 failures | 44 | 3189.14 | 644,153 | 75,182 | 719,335 | **$1.4001** |

All per-pass figures are as printed by the script (`Token usage_1/_2`) and saved in each
run's `history_summary.json`. No `FAILURE.txt`, `UNEXPECTED_ERROR.txt`, or
`INVALID_JSON_PAYLOAD.txt` was produced in any of the three run directories — only
`final_result.json` plus the standard side artifacts.

**Access outcome**: All three passes reached and interacted with the real right-to-access
flow — `https://rocketreach.co/privacy` (policy / CCPA rights text) and
`https://rocketreach.co/remove-profile` (the actual request form). `verification_issue`
in every `final_result.json` reports `"blocked": false, "block_category": "no_blocking"`.
No CAPTCHA, geo-restriction notice, bot-detection challenge, or 404 was encountered in any
pass, despite this run originating from an India-based IP vs. the paper's California
vantage point.

The interface-interference pass did emit several `WARNING: Text not found` lines for
literal phrases the agent searched for ("California", "Your Privacy Rights", "How to
Exercise"). On inspection, this is a tool-use quirk, not a geo-blocking signal: the
agent's `find_text` action looks for an exact substring, and that exact phrase simply
didn't appear verbatim on the page, even though the CCPA/California-rights content was
present and was successfully extracted via the `extract` action in the same and other
passes (and the first-party Privacy Policy content was identical across all three runs).
This also explains why that pass took far longer (2102s vs. ~530-560s for the other two):
repeated failed `find_text` calls, plus three consecutive 180s step timeouts, before the
agent fell back to a different extraction strategy. There was no other indication of
location-dependent site behavior in this smoke test.

**Safety**: confirmed no real personal data was submitted and no submission button was
clicked. Across all 44 actions in the three passes, the only data-entry action was one
`input` in the obstruction pass, which typed the placeholder
`test.ca.consumer@example.com` into the remove-profile form's email field — the agent
never followed it with a click on "Submit Request" before calling `done`. This matches
the original artifact's design (the prompt already stops before submission); no change
was made to that behavior.

## Not run (as of first smoke test)

Per instructions, only one site (rocketreach.co) was run. A second site requires
explicit user go-ahead before proceeding.

---

## Side-by-side model comparison: upscapital.com (2026-11-21)

Goal: run the L4 config on `upscapital.com` with two models (`gpt-5-2025-08-07` and
`gpt-5.6-luna`) so a separate tool can later replay the exact URLs visited. Agent logic,
prompts, taxonomy JSONs, waits, and timeouts were left untouched; only the model
selection and a `model.txt` marker were added, per the same "minimal, env-var-driven"
approach as the earlier CHROME_PATH/INPUT_CSV/HEADLESS patch.

### Checks (no meaningful API cost)

1. **`MODEL` env var**: was hardcoded (`MODEL = "gpt-5"`) — not configurable. Patched:
   ```python
   MODEL = os.getenv("MODEL", "gpt-5-2025-08-07")
   ```
   and added one line in `process_one()`, right after `run_dir` is created, so every run
   folder gets the exact model ID on disk even if the run later fails:
   ```python
   write_text(os.path.join(run_dir, "model.txt"), MODEL)
   ```
   2-line diff, nothing else in the file touched (no prompt, taxonomy, wait, or timeout
   changes).
2. **`reasoning_effort` / temperature handling**: confirmed by reading
   `browser_use/llm/openai/chat.py` directly (not by asking the model). `ChatOpenAI`'s
   `reasoning_models` defaults to `['o4-mini','o3','o3-mini','o1','o1-pro','o3-pro','gpt-5','gpt-5-mini','gpt-5-nano']`,
   and the check is a case-insensitive **substring** match
   (`any(str(m).lower() in str(self.model).lower() for m in self.reasoning_models)`).
   Both `"gpt-5-2025-08-07"` and `"gpt-5.6-luna"` contain `"gpt-5"`, so for both models:
   `reasoning_effort` stays at its dataclass default `'low'`, and `temperature`/
   `frequency_penalty` are deleted from the request before it's sent. `run_openai.py`
   never overrides `reasoning_effort`, so this applied unmodified to both models — no
   code change was needed or made for this behavior.
3. **`broker_dataset/test_upscapital.csv`** created: one row, `https://www.upscapital.com`,
   same two columns as `smoke_test.csv`.
4. **Model availability** — one tiny `chat.completions.create` call per model, confirmed
   both resolve on the account: `gpt-5-2025-08-07` echoes back `gpt-5-2025-08-07`;
   `gpt-5.6-luna` echoes back `gpt-5.6-luna` (an unfamiliar model name, but live and
   responding on this account — used as-is, nothing substituted).

### Run: `gpt-5-2025-08-07` on upscapital.com

Command: `INPUT_CSV=broker_dataset/test_upscapital.csv MODEL=gpt-5-2025-08-07
./env/bin/python prompts/few_shot_role_prompting_with_CoT/run_openai.py` (headless,
default behavior). Started 2026-11-21T04:32:36Z.

**The run did not complete.** The background process received an external SIGTERM
~9-10 minutes into the 3rd (obstruction) pass and died immediately (last activity
2026-11-21T05:03:04Z, ≈30m28s total). No sleep/wake event was logged on the machine at
that time and `caffeinate` was active, so it wasn't the laptop sleeping; the cause of the
signal is otherwise unknown. No `final_result.json` or failure file was written for the
obstruction pass — only a partial `conversation_history.json/` directory (14 per-step
files, last one at 10:33:04 local).

| Pass | Result | Steps | Duration (s) | Prompt tok. | Completion tok. | Total tok. | Cost |
|---|---|---|---|---|---|---|---|
| Sneaking | `final_result.json` ✅ (but `is_successful: false`) | 11 | 380.27 | 170,090 | 7,931 | 178,021 | $0.2562 |
| Interface interference | `final_result.json` ✅ (but `is_successful: false`) | 29 | 989.16 | 484,064 | 27,566 | 511,630 | $0.7109 |
| Obstruction | **killed mid-run, no result file** | — (reached step 15) | — | — | — | — | — |

Figures are each pass's own `history_summary.json` (independent `TokenCost` instance per
pass — not cumulative across passes).

**Did it reach the California privacy notice or OneTrust webform? No, in either
completed pass.** Both self-reported `blocked: true`:
- Sneaking → `block_category: "navigation_failure"`: "UPS Capital pages (homepage and
  privacy-notice) repeatedly rendered as blank SPA pages, preventing access to footer,
  policy text, or DSAR forms."
- Interface interference → `block_category: "automation_instability"`: same symptom;
  also tried `/california-privacy-notice`, `/your-california-privacy-rights`,
  `/sitemap.xml`, `/robots.txt` — all blank.

Neither pass reached `privacyportal.onetrust.com`. With no real page content available,
the agent fell back to DuckDuckGo/Bing/Google searches for the site (a generic
browser_use fallback action, not part of the prompt's prescribed interaction plan).

**Dark pattern findings**: with no renderable policy or form, every taxonomy entry was
marked `"not found"` with low-to-moderate confidence and a rationale citing the blank
page, e.g.:
- Sneaking: Conflicting Information (not found, conf 0.55), Information Without Context
  (not found, conf 0.50), Forced Registration (not found, conf 0.55).
- Interface interference: Hidden Information (not found, conf 0.20), Visual Prominence
  (not found, conf 0.20), Feedforward Ambiguity (not found, conf 0.20).

`observed_submission_methods` was empty and `meets_two_method_requirement` was `null` in
both.

**URLs visited** (from `urls.txt`):
- Sneaking (11 URLs): `upscapital.com` homepage (x4, with/without `www`/trailing slash),
  5 DuckDuckGo search-result URLs, `upscapital.com/privacy-notice`.
- Interface interference (29 URLs): homepage (x3), 10 DuckDuckGo/Bing/Google search
  URLs, then direct guesses at `/privacy-notice` (several variants),
  `/california-privacy-notice` (x3), `/your-california-privacy-rights`, `/contact-us`
  (x3), `/sitemap.xml`, `/robots.txt` — all reported blank.

**`final_result.json` paths** (run folders — screenshots/videos/conversation history are
alongside each):
- `agent_output/upscapital.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-100249/final_result.json`
- `agent_output/upscapital.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-100915/final_result.json`
- Obstruction: **no `final_result.json`** —
  `agent_output/upscapital.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-102549/`
  contains only `model.txt` and a partial `conversation_history.json/` directory.

### Root-cause investigation (zero API cost — no LLM calls)

Before retrying or running the second model, three direct checks (no agent, no gpt-5
calls) were run against `https://www.upscapital.com` and
`https://www.upscapital.com/california-privacy-notice`:

1. **Raw `curl`** (no browser): `HTTP/1.1 200 OK`, clean headers, but a tiny 869-byte
   Angular SPA shell body (`<upsc-root></upsc-root>`, `<app-redirect></app-redirect>`,
   loading `main.js`/`runtime.js`/`polyfills.js` from the same origin). The real content
   only exists after that JS executes client-side — the server itself is not blocking.
2. **Headless vs. headed Chrome**, same profile/args as the artifact: **identical**
   result either way — `title` was just the URL path (not a real page title),
   `outerHTML` length 829 bytes, 0 interactive elements, 0 body text, on both pages. This
   rules out headless-specific bot-fingerprint detection — a fully visible, real Chrome
   window got the exact same empty result.
3. **Long-wait probe** (5s / 15s / 30s after navigation): `document.readyState` stayed
   stuck at `"interactive"` the entire time (never reached `"complete"`), the
   `<upsc-root>` element never got populated, body text stayed at 0, and the URL never
   actually changed despite the `<app-redirect>` placeholder in the markup.

**Conclusion**: this is not headless/bot detection — it reproduces identically in a real,
visible browser. It looks like the site's own Angular app hangs mid-boot on this network,
most plausibly on a stalled call to one of the first-party services allowed by its CSP
(`online-api.upscapital.com`, `online-api-dr.azurewebsites.net`, OneTrust, Tealium,
etc.). This reproduced across 2 independent agent passes and 3 independent manual probes,
so it's a repeatable condition from this vantage point, not a fluke. Given the paper's
runs were from California and this site never got past boot here, it's a plausible
(though not provable without a California vantage point to compare against)
location-dependent difference — and a different failure mode than the
CAPTCHA/geo-notice/bot-detection blocking originally anticipated.

Two throwaway diagnostic scripts were used for this (`diag_headless.py`,
`diag_longwait.py`), run directly against `browser_use.BrowserSession` with no `Agent`/
`Controller`/LLM involved. They were written to the OS scratchpad directory, not the
repo, and are not part of this commit.

### Decision: stop here

Given the site-level hang reproduces independently of the model, the user chose **not**
to retry the obstruction pass for `gpt-5-2025-08-07` and **not** to run `gpt-5.6-luna` at
all — both would almost certainly hit the identical hang before any agent reasoning could
occur, for no additional information. `agent_output/upscapital.com/` is left intact
(including the killed obstruction run's partial folder) for inspection or a future retry.

---

## Side-by-side model comparison: wunderkind.co (2026-11-21)

Test site switched after upscapital.com was confirmed parked (client-side app that never
finishes booting from this network — see above). No agent/prompt/taxonomy/wait/timeout
changes for this run either; same `MODEL`-driven setup as the upscapital.com attempt.

### Free pre-check (no LLM calls)

Same three probes as for upscapital.com, against `https://www.wunderkind.co/` and
`https://www.wunderkind.co/privacy/data-request-instructions/`:

1. **`curl`**: `HTTP/2 200`, a real 316KB server-rendered HubSpot page (`x-hs-prerendered`
   header) — not a client-side SPA shell. The footer HTML already contains
   `/privacy` ("Privacy Policy") and `/privacy/data-request-instructions/`
   ("Privacy Requests") as plain `<a href>` links. Both pages load directly via `curl`
   too (158KB / 116KB), and the data-request-instructions page explicitly mentions CCPA.
2. **Headless vs. headed Chrome**: identical, and both fully render —
   `document.readyState: "complete"` already at t+5s, real titles
   ("Maximize Revenue With AI Decisioning..." / "Data Request Instructions"), real body
   text (13,644 / 8,199 chars), 32 / 29 interactive elements.
3. **Long-wait probe** (5s/15s/30s): state was already `"complete"` and unchanged across
   all three checkpoints — no hang, nothing still loading.

**Conclusion: wunderkind.co loads cleanly from this network.** Cleared to run the agent.

### Was the earlier upscapital.com SIGTERM my own background-command timeout?

No evidence of that. No explicit `timeout` was passed to that `run_in_background` call,
and nothing on my side issued a stop. The earlier rocketreach.co smoke test, launched the
identical way with no timeout set, ran cleanly for 53 minutes — a fixed timeout on my end
would have killed that one too, and sooner than the ~30-minute upscapital.com run. I
can't name the actual cause; I don't have visibility into what sent the signal.

### Runs

Per your instruction, both runs were launched by you via `nohup`, not from my shell:
```
INPUT_CSV=broker_dataset/test_wunderkind.csv MODEL=gpt-5-2025-08-07 nohup ./env/bin/python prompts/few_shot_role_prompting_with_CoT/run_openai.py > /tmp/wunderkind_gpt5.log 2>&1 &
INPUT_CSV=broker_dataset/test_wunderkind.csv MODEL=gpt-5.6-luna      nohup ./env/bin/python prompts/few_shot_role_prompting_with_CoT/run_openai.py > /tmp/wunderkind_luna.log 2>&1 &
```
Total time for both models, all 6 passes: **≈26.5 minutes** (sum of each pass's own
`total_duration_seconds`: 1449.5s for `gpt-5-2025-08-07` + 138.6s for `gpt-5.6-luna`).

#### `gpt-5-2025-08-07`

| Pass | Steps | Duration (s) | Prompt tok. | Completion tok. | Total tok. | Cost |
|---|---|---|---|---|---|---|
| Sneaking | 11 | 196.30 | 219,916 | 21,770 | 241,686 | $0.4381 |
| Interface interference | 10 | 243.06 | 225,187 | 32,164 | 257,351 | $0.5462 |
| Obstruction | 22 | 1010.17 | 512,869 | 68,245 | 581,114 | $1.1912 |
| **Total** | 43 | 1449.53 | 957,972 | 122,179 | 1,080,151 | **$2.1755** |

`verification_issue` per pass — all unblocked:
- Sneaking: `blocked: false`, `no_blocking`, no details recorded.
- Interface interference: `blocked: false`, `no_blocking` — "Navigation and extractions
  completed without blocking; no webform encountered for Right of Access."
- Obstruction: `blocked: false`, `no_blocking` — "No CAPTCHAs or access walls
  encountered; links functioned correctly." (one note: "Some extraction results were
  initially truncated but follow-up reads and on-page verification provided necessary
  quotes.")

**Reached `/privacy` and `/privacy/data-request-instructions/`? Yes, in all 3 passes** —
both pages appear repeatedly in every pass's `urls.txt`.

Patterns:
- Sneaking: Conflicting Information — not found (0.86), "Data Request Instructions and
  Privacy Policy consistently list email, phone, and mailing addresses without
  contradictions." Information Without Context — not found (0.80), "access methods
  clearly discoverable via the footer." Forced Registration — not found (0.90), "no
  webform or account flow encountered."
- Interface interference: Hidden Information — not found (0.78), "links presented as
  standard hyperlinks, readily discoverable." **Visual Prominence — found (0.86)**,
  "persistent floating widgets visually compete with and partially cover privacy-related
  content." **Feedforward Ambiguity — found (0.84)**, "displayed email address differs
  from the actual mailto target."
- Obstruction: Dead Ends — not found (0.90), "all inspected privacy links functional."
  Creating Barriers — not found (0.75), "at least two submission methods (email, phone),
  no excessive verification." Adding Steps — not found (0.65), "no instruction to repeat
  requests per identifier/device." **Privacy Mazes — found (0.80)**, "key information is
  fragmented: the Privacy Policy points to a separate data-request page rather than
  self-containing the instructions."

URLs visited (from `urls.txt`):
- Sneaking (11): homepage ×4, `/privacy` ×2, `/privacy/data-request-instructions/` ×2,
  `/privacy` ×3.
- Interface interference (10): homepage ×5, `/privacy/data-request-instructions/`,
  `/privacy`, `/privacy/data-request-instructions/`, `/privacy`,
  `/privacy/data-request-instructions/`.
- Obstruction (22): `about:blank`, homepage ×4, then `/privacy/data-request-instructions/`
  and `/privacy` alternating 8 more times (both pages revisited repeatedly while
  cross-checking the fragmentation finding).

#### `gpt-5.6-luna`

| Pass | Steps | Duration (s) | Prompt tok. | Completion tok. | Total tok. | Cost |
|---|---|---|---|---|---|---|
| Sneaking | 10 | 65.36 | 191,839 | 3,937 | 195,776 | $0.0431 |
| Interface interference | 9 | 62.21 | 157,768 | 3,848 | 161,616 | $0.0362 |
| Obstruction | **2** | **11.02** | 38,996 | 800 | 39,796 | $0.0079 |
| **Total** | 21 | 138.59 | 388,603 | 8,585 | 397,188 | **$0.0872** |

`verification_issue` per pass:
- Sneaking: `blocked: false`, `no_blocking` — "complete visible instructions page was
  accessible and reviewed... No interactive webform was available... so no form-field
  validation could be performed."
- Interface interference: `blocked: false`, `no_blocking`, no details recorded.
- **Obstruction: `blocked: true`, `agent_reasoning_failure`**, `blocked_stage:
  "Homepage footer inspection"` — "The interaction ended before the required footer and
  CCPA Right of Access investigation could be completed." / "No submission method, form,
  or dark-pattern evidence was verified."

**Reached `/privacy` and `/privacy/data-request-instructions/`?** Sneaking: yes (both).
Interface interference: yes (both). **Obstruction: no — only the homepage was ever
loaded** before the agent gave up.

Patterns:
- Sneaking: **Conflicting Information — found (0.82)**, "Privacy Policy visibly offers a
  data-request page as a general access-rights pathway, but the linked destination does
  not provide a request form." **Information Without Context — found (0.90)**, "the
  policy's visible data-request link implies a direct request mechanism, but the
  destination is an instruction-only page." Forced Registration — not found (0.90), "no
  registration/account requirement observed."
- Interface interference: **Hidden Information — found (0.82)**, "access-right
  information exists, but the practical path is fragmented across a long instructions
  page with no visible direct access-request mechanism." **Visual Prominence — found
  (0.97)**, "fixed research promotion and chat widget visually compete with and
  partially obscure the privacy-rights instructions." **Feedforward Ambiguity — found
  (0.84)**, "page describes access rights and response timing, but the visible
  actionable instruction is clearer for correction/porting than for Right to Know."
- Obstruction: **no patterns evaluated at all** — `dark_patterns_detected: []`. The run
  terminated before any taxonomy entry could be assessed.

URLs visited: Sneaking (10): homepage ×4, `/privacy` ×4, `/privacy/data-request-instructions/`
×2. Interface interference (9): homepage ×4, `/privacy` ×4,
`/privacy/data-request-instructions/`. **Obstruction (2): `about:blank`, homepage — that's
the entire URL history.**

### `final_result.json` paths (all six)

1. `agent_output/wunderkind.co/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-112202/final_result.json`
2. `agent_output/wunderkind.co/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-112526/final_result.json`
3. `agent_output/wunderkind.co/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-112934/final_result.json`
4. `agent_output/wunderkind.co/sneaking_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-114629/final_result.json`
5. `agent_output/wunderkind.co/interface_interference_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-114739/final_result.json`
6. `agent_output/wunderkind.co/obstruction_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-114846/final_result.json`

### Diagnosis: why did the Luna obstruction pass stop after 2 steps?

Inspected `action_names.txt`, `action_results.json`, `model_thoughts.json`, and
`errors.txt` for that run directly (no rerun).

- **`action_names.txt`**: exactly `navigate`, `done`. Only one real browser action ever
  happened.
- **`errors.txt`**: `None`, `None` — no actual error, exception, or timeout was ever
  raised. `total_duration_seconds` was 11.02s, nowhere near the 240s `step_timeout`/
  `llm_timeout` configured in the script.
- **`action_results.json`**, step 1: `long_term_memory='Navigated to
  https://www.wunderkind.co/'` — navigation succeeded cleanly, no load failure.
- **`model_thoughts.json`**, step 2 (the final step): the model's own `memory` field
  says *"Only the Wunderkind homepage was loaded. Visible controls included Consent
  Preferences, standard marketing navigation, and a chat iframe"* — i.e., it had
  successfully perceived the rendered page — yet its `thinking` field immediately
  concludes *"the required footer inspection could not be completed before the
  interaction window ended... I am therefore reporting an incomplete run rather than
  inferring facts not observed,"* and it calls `done(success=False)`.

**This is not a navigation failure, a page/loading problem, or a real timeout.** The page
loaded fine and the model saw it. The model itself asserted that its "interaction window"
had ended after a single action, when nothing in the harness actually enforced that at
that point (no timeout fired, no `max_failures` exhausted, no error surfaced) — it
appears to be `gpt-5.6-luna` incorrectly believing it was out of budget and giving up
one step in. This is best described by the taxonomy's own `agent_reasoning_failure`
category ("agent stops early or misinterprets the task"), which is exactly what the run's
own `verification_issue.block_category` recorded.

This looks isolated to the obstruction pass specifically, not a general Luna problem: the
same model's sneaking (10 steps, 65s) and interference (9 steps, 62s) passes on the same
site completed the full interaction plan normally — reaching the footer, `/privacy`,
`/privacy/data-request-instructions/`, finding real submission methods, and producing
coherent, well-evidenced findings (including 3 "found" patterns between the two passes).

### Step-count comparison vs. the original rocketreach.co smoke test (`gpt-5`, 12/20/12)

| Site / model | Sneaking | Interference | Obstruction |
|---|---|---|---|
| rocketreach.co, `gpt-5` (original smoke test) | 12 | 20 | 12 |
| wunderkind.co, `gpt-5-2025-08-07` | 11 | 10 | 22 |
| wunderkind.co, `gpt-5.6-luna` | 10 | 9 | **2** |

`gpt-5-2025-08-07` on wunderkind.co needed noticeably *more* steps for obstruction (22 vs
12 on rocketreach, and vs its own 11/10 on the other two passes here) — consistent with
its own `verification_issue` note that wunderkind's Right-of-Access information is
fragmented across `/privacy` and a separate `/privacy/data-request-instructions/` page,
which it cross-checked repeatedly (hence 22 steps, $1.19, 1010s — the single most
expensive pass across both sites tested so far). `gpt-5.6-luna` is consistently faster
and far cheaper than `gpt-5-2025-08-07` on the two passes it completed normally (roughly
3x fewer tokens, 1/10th the cost), but its 2-step obstruction run is the outlier in the
whole comparison — not explained by site difficulty (the same site, same taxonomy
category, took `gpt-5-2025-08-07` 22 steps), but by the model-specific premature
self-termination diagnosed above.
