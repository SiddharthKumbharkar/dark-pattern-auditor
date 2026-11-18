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

## Not run

Per instructions, only one site (rocketreach.co) was run. A second site requires
explicit user go-ahead before proceeding.
