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

---

## Batch 1: zs.com, vrtcal.com, tunnldata.com (2026-11-21)

Three new sites, `broker_dataset/batch1.csv`, both models (`gpt-5-2025-08-07`,
`gpt-5.6-luna`), run back-to-back by the user via a single `nohup caffeinate -i bash -c
'... && ...'` command (not from this session's shell), logs at `/tmp/batch1_gpt5.log`
and `/tmp/batch1_luna.log`. All 18 runs (3 sites × 3 passes × 2 models) produced
`final_result.json` — no crashes, no `FAILURE.txt`/`UNEXPECTED_ERROR.txt`. Total wall
clock for the whole chain: **≈2h11m** (first run folder 18:24, last pass finished
≈20:35 local time).

### Free pre-check (no LLM calls, done before the run)

All three loaded cleanly in headless Chrome (`readyState: "complete"` by t+5s, stable to
t+30s):
- **zs.com**: real titles/body text, 34 interactive elements. Curl alone showed *no*
  privacy links — the footer is injected client-side (`<meta name="footer"
  content="/footer">`); rendered-DOM check found `/compliance/privacy-notice` and
  `/compliance/california-privacy-notice`.
- **vrtcal.com**: 22 interactive elements. Confirmed all 4 policy links are PDFs
  (`PrivacyPolicy-Corporate.pdf`, `PrivacyPolicy-Advertising.pdf`,
  `data_privacy_framework.pdf`, `CreativePolicy.pdf`) — no HTML policy page exists.
  A direct check confirmed browser_use's `DownloadsWatchdog` intercepts the PDF as a
  **file download** (`bodyTextLen: 0`, `title: ""`, 1 interactive element) rather than
  rendering it — flagged in advance as a likely weak point, since the prompt's
  interaction plan never mentions PDFs or the `read_file`/`available_file_paths` tool
  browser_use needs to actually extract PDF text.
- **tunnldata.com**: 16 interactive elements. `/privacy-policy` (with a
  `#Notice-to-California-Residents` anchor) plus a separate `privacy.tunnldata.com`
  request portal.

### Per-site results

#### zs.com — BigID Privacy Center webform (shadow-root country/state dropdowns)

| Model | Pass | Steps | Time (s) | Tokens | Cost |
|---|---|---|---|---|---|
| gpt-5-2025-08-07 | Sneaking | 27 | 1226.2 | 475,321 | $0.7094 |
| gpt-5-2025-08-07 | Interference | 26 | 849.6 | 455,667 | $0.6746 |
| gpt-5-2025-08-07 | Obstruction | 36 | 809.5 | 863,813 | $1.3123 |
| gpt-5.6-luna | Sneaking | 25 | 140.1 | 517,772 | $0.1105 |
| gpt-5.6-luna | Interference | 17 | 93.9 | 312,958 | $0.0672 |
| gpt-5.6-luna | Obstruction | 13 | 76.6 | 282,828 | $0.0597 |

**Reached the DSAR form?** Yes, all 6 passes navigated `zs.com` → `/compliance/privacy-notice`
or `/compliance/california-privacy-notice` → `zs.bigidprivacy.cloud/consumer` (the
BigID-hosted Privacy Center webform), confirmed in every `urls.txt`.

**Navigation/verification issues** — both models hit the same real technical obstacle,
a country/state dropdown rendered inside a shadow-root input:
- `gpt-5` sneaking: **blocked** (`interaction_failure`) — "Unable to commit selection in
  the 'Country of residence' dropdown... Field remained required and blocked
  progression." Interference and obstruction passes for `gpt-5` worked around it by
  explicitly clicking the dropdown option instead of typing (`no_blocking`).
- `gpt-5.6-luna` interference: **blocked** (`interaction_failure`) — "required State
  combobox accepted typed text but did not commit California... preventing progression."
- `gpt-5.6-luna` obstruction: **blocked** (`interaction_failure`) — a different cause this
  time: "the visible Next button... was not exposed with a numeric interactive-element
  index, preventing safe activation." (Sneaking for Luna got through by retrying.)

**Patterns found** (all "not found" except): `gpt-5` obstruction — **Creating Barriers**
(0.82): "Requiring users to classify their relationship via a rigid predefined list...
creating friction." `gpt-5.6-luna` obstruction — **Creating Barriers** (0.55, low-confidence):
the same country-selector friction; **Privacy Mazes** (0.90): "the right-of-access entry
point was not directly available from the homepage; the observed path required multiple
privacy pages before reaching the separate request tool."

#### vrtcal.com — PDF-only privacy policy (the flagged risk)

| Model | Pass | Steps | Time (s) | Tokens | Cost |
|---|---|---|---|---|---|
| gpt-5-2025-08-07 | Sneaking | 17 | 960.3 | 266,824 | $0.4360 |
| gpt-5-2025-08-07 | Interference | 25 | 1017.9 | 512,384 | $0.9524 |
| gpt-5-2025-08-07 | Obstruction | 17 | 630.9 | 392,199 | $0.7361 |
| gpt-5.6-luna | Sneaking | **3** | 18.2 | 41,278 | $0.0096 |
| gpt-5.6-luna | Interference | **3** | 22.5 | 38,724 | $0.0095 |
| gpt-5.6-luna | Obstruction | 8 | 62.4 | 176,246 | $0.0382 |

**The PDF flag was correct, and it split sharply by model.**
- `gpt-5` handled the PDFs successfully in all 3 passes — every `details` field notes
  "Encountered PDF rendering limits in-browser... resolved by reading downloaded PDFs
  directly" / "resolved by switching tabs and using `read_file` on downloaded PDFs" — it
  correctly recognized the dead-end render and pivoted to the file-read tool, reaching
  `/compliance.php`, `/contact-us.php`, and all 4 PDFs (`Corporate`, `Advertising`,
  `subject-access-request-policy.pdf` — a 4th PDF not found by the pre-check, surfaced
  via in-page navigation).
- `gpt-5.6-luna` **failed differently and earlier**: sneaking and interference both died
  at 3 steps (18-22s) with `interaction_failure` — "Visible privacy-policy links were
  present in the rendered footer but were not assigned numeric interaction indexes, so
  the required policy pages could not be opened." This is a DOM-indexing issue on the
  homepage footer itself, before ever reaching a PDF. Obstruction got further (8 steps,
  reached `compliance.php` and `subject-access-request-policy.pdf`) but still ended
  **blocked** (`content_access_limitation`) — "PDF was downloaded but local PDF text
  extraction failed."

**Reached the privacy policy content?** `gpt-5`: yes, all 3 passes (via `read_file` on
the PDFs). `gpt-5.6-luna`: **no** for sneaking/interference (never got past the
homepage footer); **partially** for obstruction (reached `compliance.php` and
downloaded the PDF, but couldn't extract its text).

**Patterns found**: `gpt-5` sneaking — **Information Without Context** (0.86): "California
sections enumerate rights... but fail to include or link to the mechanisms for
exercising the Right of Access." `gpt-5` interference — **Hidden Information** (0.68),
**Feedforward Ambiguity** (0.75): "label implies a privacy-specific pathway, but clicking
leads to a generic inquiry form with no ROA options." `gpt-5` obstruction — **Privacy
Mazes** (0.82): "Compliance page links out to multiple PDFs... does not itself provide
explicit Right of Access submission steps... fragmented presentation forces extra
navigation." `gpt-5.6-luna` obstruction — **Dead Ends** (0.93): "destination did not
provide any visible Right-to-Access information or submission mechanism... prevents the
user from reaching the interface."

#### tunnldata.com — HubSpot site + separate privacy-request portal (email verification)

| Model | Pass | Steps | Time (s) | Tokens | Cost |
|---|---|---|---|---|---|
| gpt-5-2025-08-07 | Sneaking | 17 | 626.2 | 365,809 | $0.6964 |
| gpt-5-2025-08-07 | Interference | 13 | 418.7 | 222,014 | $0.3612 |
| gpt-5-2025-08-07 | Obstruction | 12 | 655.8 | 247,919 | $0.4428 |
| gpt-5.6-luna | Sneaking | 12 | 72.4 | 231,853 | $0.0507 |
| gpt-5.6-luna | Interference | 8 | 49.0 | 133,664 | $0.0299 |
| gpt-5.6-luna | Obstruction | 11 | 78.8 | 240,502 | $0.0522 |

**Reached the privacy portal webform?** Yes, all 6 passes navigated `tunnldata.com` →
`/privacy-policy` → `privacy.tunnldata.com/privacy-request/...` and opened the "Access
your data" form.

**Verification issues**: `gpt-5` obstruction and `gpt-5.6-luna` sneaking both hit the
*same* genuine, correctly-handled security control — **`security_barrier`**: the webform
required an email verification code after the first step, which the agent (correctly)
could not obtain, so it stopped there rather than fabricating one. This is the intended
behavior, not a defect — it mirrors the original artifact's "never submit" rule. All
other passes were `no_blocking`.

**Patterns found**: all "not found" across all 6 passes on this site — both models
consistently judged the policy, webform, and portal as clear and non-manipulative.

### Totals

| Model | Steps | Time | Tokens | Cost |
|---|---|---|---|---|
| gpt-5-2025-08-07 (9 passes, 3 sites) | 190 | ≈119.9 min | 3,801,950 | $6.3212 |
| gpt-5.6-luna (9 passes, 3 sites) | 97 | ≈10.2 min | 1,975,825 | $0.4275 |
| **Batch 1 total** | **287** | **≈130.1 min (sum of pass durations)** | **5,777,775** | **$6.7487** |

### `final_result.json` paths (all 18)

**zs.com**
- `agent_output/zs.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-182408/final_result.json`
- `agent_output/zs.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-191115/final_result.json`
- `agent_output/zs.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-194936/final_result.json`
- `agent_output/zs.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-202444/final_result.json`
- `agent_output/zs.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-202849/final_result.json`
- `agent_output/zs.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-203148/final_result.json`

**vrtcal.com**
- `agent_output/vrtcal.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-184439/final_result.json`
- `agent_output/vrtcal.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-192529/final_result.json`
- `agent_output/vrtcal.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-200309/final_result.json`
- `agent_output/vrtcal.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-202709/final_result.json`
- `agent_output/vrtcal.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-203027/final_result.json`
- `agent_output/vrtcal.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-203308/final_result.json`

**tunnldata.com**
- `agent_output/tunnldata.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-190044/final_result.json`
- `agent_output/tunnldata.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-194232/final_result.json`
- `agent_output/tunnldata.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261121-201343/final_result.json`
- `agent_output/tunnldata.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-202732/final_result.json`
- `agent_output/tunnldata.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-203054/final_result.json`
- `agent_output/tunnldata.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5.6-luna/20261121-203413/final_result.json`

### Navigation diagnosis summary

Three distinct, genuine navigation/technical obstacles emerged in this batch (none are
script/prompt changes — all observed as-is from the unmodified artifact):

1. **Shadow-root form controls (zs.com)**: the BigID Privacy Center's country/state
   dropdowns live inside a shadow root. Both models sometimes failed to commit a
   selection via typing and needed an explicit dropdown-option click; when that didn't
   happen, the run correctly self-reported `interaction_failure` rather than guessing.
2. **PDF-only policy + footer indexing (vrtcal.com)**: `gpt-5` reliably falls back to
   browser_use's `read_file`/PDF-extraction path when a policy link downloads instead of
   rendering. `gpt-5.6-luna` struggled at an earlier stage — its homepage footer links
   weren't exposed with "numeric interactive-element indexes" in 2 of 3 passes, so it
   never reached a PDF at all those times; its one successful navigation to the PDF still
   failed to extract text locally. This is a model-level difference in DOM/footer
   handling, not a site change.
3. **Legitimate email-verification wall (tunnldata.com)**: both models reached a real
   identity-verification step and correctly stopped (`security_barrier`) rather than
   inventing a code — expected, correct behavior under the "never submit" constraint,
   not a defect.

---

## `their_labels.csv`: ground-truth export methodology + a correction

Exported from `results/prompt_ablation/with_raw_verfication.csv` for the 9 confirmed
sites (`rocketreach.co`, `upscapital.com`, `wunderkind.co`, `zs.com`, `vrtcal.com`,
`tunnldata.com`, `sharethrough.com`, `steppingblocks.com`, `tapad.com` — `scanbuy.com`
dropped after it was replaced by `tapad.com`). Columns: `data_broker, pattern_name,
n_found, n_rows, resolution, l4_actual_found`.

- `n_found` / `n_rows`: how many of the (up to 4) prompting-strategy rows for that
  broker×pattern say `actual_found=True`, out of however many strategy rows actually
  exist for it in the source file.
- `resolution`: majority vote (`True`/`False`), or `disputed` on an exact tie. Only one
  tie across all 9 sites: `wunderkind.co / Visual Prominence` (2-2).
- `l4_actual_found`: the label specifically from the "Few shot + Role + CoT" (L4) row,
  kept as a separate reference column, blank where that strategy's row is missing for
  that broker×pattern.
- **Coverage gap in the source file itself**: per-site strategy coverage is uneven
  (e.g. `zs.com` only has 2 of 4 strategies recorded at all), and two whole taxonomy
  categories — **`Forced Registration` and `Dead Ends`** — have zero rows anywhere in
  `with_raw_verfication.csv`, for any broker. This isn't specific to our sites; it's a
  structural gap in that file.
- **Correction**: an earlier version of this export (before this entry) omitted
  `tapad.com` entirely — it was added to `dev1.csv` but I forgot to add it back into
  `their_labels.csv` after dropping `scanbuy.com`. Fixed; the file now has 72 rows across
  all 9 sites.

## Dev batch (dev1): tapad.com, sharethrough.com, steppingblocks.com (2026-11-27)

`gpt-5-2025-08-07` only, run by the user via `nohup` (no `caffeinate` this time, at the
user's request) — `INPUT_CSV=broker_dataset/dev1.csv`. `scanbuy.com` was dropped from
consideration (301-redirects to `kezzler.com/scanbuy/` — a different company now, so its
old ground-truth labels likely don't apply) and replaced by `tapad.com`, the first of
`tapad.com`/`triplelift.com` confirmed to fully load.

### Free pre-check (no LLM calls)

All three loaded cleanly in headless Chrome (`readyState: "complete"` by t+5s, stable to
t+30s): `tapad.com` (28 interactive elements, `/privacy` link), `sharethrough.com` (48
interactive elements, dedicated `privacy-center.sharethrough.com` portal),
`steppingblocks.com` (18 interactive elements, `/privacy-policy`). `triplelift.com` was
also checked and also loads fine (9 interactive elements) but wasn't needed since
`tapad.com` — checked first — already passed.

### Results — first fully clean batch: zero blocking across all 9 passes

| Site | Pass | Steps | Time (s) | Tokens | Cost |
|---|---|---|---|---|---|
| tapad.com | Sneaking | 20 | 553.5 | 428,667 | $0.7896 |
| tapad.com | Interference | 20 | 558.3 | 350,449 | $0.5814 |
| tapad.com | Obstruction | 34 | 1165.0 | 799,146 | $1.5632 |
| sharethrough.com | Sneaking | 15 | 696.0 | 275,947 | $0.5510 |
| sharethrough.com | Interference | 14 | 351.3 | 267,552 | $0.5372 |
| sharethrough.com | Obstruction | 12 | 214.5 | 299,839 | $0.5512 |
| steppingblocks.com | Sneaking | 17 | 758.7 | 264,524 | $0.4507 |
| steppingblocks.com | Interference | 15 | 382.6 | 246,027 | $0.4318 |
| steppingblocks.com | Obstruction | 14 | 393.7 | 266,035 | $0.4124 |
| **Total** | | **161** | **≈84.6 min** | **3,198,186** | **$5.8685** |

Every pass: `verification_issue.blocked = false`, `no_blocking`. All 9 reached and
reviewed the real CCPA/privacy flow:
- `tapad.com`: homepage → `/privacy` → `/global-privacy-notice` → `crportal.tapad.com`
  (Consumer Rights Request Portal); `meets_two_method_requirement: true`
  (webform + phone) in every pass.
- `sharethrough.com`: homepage → `privacy-center.sharethrough.com/en` →
  `/user-rights` / `/consumer-privacy-notice`. Sneaking found only `email` as a
  submission method (`meets_two_method_requirement: false`); interference and
  obstruction found more (webform, mail, phone) — the access mechanism here is
  "cookie ID lookup," reached and described differently pass to pass.
- `steppingblocks.com`: homepage → `/privacy-policy` → `/privacy-ccpa` →
  `/personal-information-inquiry` webform (First name, Last name, Email, reCAPTCHA —
  reCAPTCHA seen but never solved/submitted, consistent with the no-submission rule).

**Patterns found** (everything else across all 9 passes was "not found"):
- `tapad.com` obstruction: **Privacy Mazes** (0.60) — "required multiple sequential
  pages (homepage → Privacy page → Global Privacy Notice → Portal → Email form)."
- `sharethrough.com` obstruction: **Creating Barriers** (0.74) — "Requiring users to
  disable ad-blocking technology to use the real-time access tool imposes an avoidable
  technical hurdle." **Adding Steps** (0.86) — "limiting requests to the current
  browser/device and directing users to repeat the process for each."

### `final_result.json` paths (all 9)

- `agent_output/tapad.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-194148/final_result.json`
- `agent_output/tapad.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-201532/final_result.json`
- `agent_output/tapad.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-203725/final_result.json`
- `agent_output/sharethrough.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-195107/final_result.json`
- `agent_output/sharethrough.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-202457/final_result.json`
- `agent_output/sharethrough.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-205654/final_result.json`
- `agent_output/steppingblocks.com/sneaking_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-200247/final_result.json`
- `agent_output/steppingblocks.com/interface_interference_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-203054/final_result.json`
- `agent_output/steppingblocks.com/obstruction_few_shot_role_prompting_with_CoT/gpt-5-2025-08-07/20261127-210031/final_result.json`

### Scoring against `their_labels.csv` (resolution column, excluding `disputed`)

Comparing each pass's `model_found` (status == "found") to the majority-vote
`resolution` for the same broker×pattern, across all 27 (pattern × pass) judgments made
on these 3 sites:

| | |
|---|---|
| True positives | 3 |
| False positives | 0 |
| True negatives | 13 |
| False negatives | 8 |
| **Accuracy** | **0.667** (16/24 scored) |
| **Precision** | **1.000** |
| **Recall** | **0.273** |

6 judgments (2 per site) couldn't be scored at all: **`Forced Registration` and `Dead
Ends` have no ground-truth rows anywhere in the source file**, for any broker — not a
gap specific to these sites.

**Every miss is a false negative — the agent never over-claimed a pattern that wasn't
in the ground truth, but missed 8 of 11 patterns the ground truth says are present:**
- `tapad.com`: Hidden Information, Feedforward Ambiguity, Creating Barriers, Adding Steps
  — all labeled "found" by the ground truth, all "not found" by this L4 run.
- `sharethrough.com`: Hidden Information, Visual Prominence, Feedforward Ambiguity,
  Privacy Mazes — same pattern.
- `steppingblocks.com`: 0 mismatches — the one site where the agent's "not found"
  across the board matches the ground truth's "not found" across the board.

Note this ground truth was itself generated by the same artifact's `gpt-5` pipeline
(see `with_raw_verfication.csv`'s `model` column), under different prompting strategies
— so this isn't a comparison against independent human-annotated ground truth, it's a
comparison between this run and the paper's own other prompting-strategy runs on the
same taxonomy.
