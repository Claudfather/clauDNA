# PR visual evidence

One protocol for QA capture, review, verification, build deliverables and shipping.
Choose evidence from the changed behavior, its risk and the claim to prove.
Touching UI code does not by itself require media.

## 1. Choose evidence before capture

Before starting an app/browser or allocating evidence scratch, select the least
costly evidence that adequately proves the change:

| Change | Default evidence |
|---|---|
| Formatting, renaming, mechanical refactoring, straightforward copy fixes | Diff review and relevant existing checks; no media |
| Meaningful appearance or layout changes | Targeted screenshot(s) |
| Interaction, motion or state transitions that screenshots cannot adequately demonstrate | A short video of that behavior |

Backend/data-only work uses command, request or test evidence without media.
Judge concrete failure risk and what needs proving, not line count or perceived
complexity. Higher risk strengthens behavioral verification; it does not by itself
require video. Honor explicit user or repository evidence requirements.

Record the choice (`none`, `screenshots` or `video`) and a brief reason in the
existing result/PR verification note. QA, review, build, completion verification
and shipping reuse that same decision and current evidence; revise it only when
changed scope, risk, claims or requirements justify it. No separate score, approval
step or decision file is needed.

For `none`, skip the media protocol below: do not launch an app/browser or create
a packet just to produce media. Capture, upload and media-verification states are
not applicable, not blocked. Required checks and necessary behavioral verification
still apply; observing behavior does not require recording.
Explicitly requested browser QA remains in scope. For screenshots, skip video
recording, conversion and playback checks. Add screenshots to video only where
they help prove the claim. Scale states, viewports and clip length to the change,
without a fixed screenshot count or duration. Finalize any already-owned resources
even if the decision changes to `none`.

### Establish capabilities for the selected media

- Use the actual application, its canonical startup/authentication flow and seeded
  fictional data or isolated test services. A generated mockup or transport fixture
  is not evidence of the implemented UI. Label capability probes as such.
- Identify the available capture, local validation, native GitHub attachment and
  authenticated browser tools. A restricted browser facade may lack recording
  even when a full Playwright library is available. Use documented capabilities;
  do not invent recorder APIs, infer support from the model name or copy browser
  profiles/cookies to obtain authentication.
- Reuse authorization for the stated repository and artifact scope. Ask only for
  genuinely missing authorization. Missing dependencies or native upload support
  have an explicit unsupported outcome; no upload endpoint reverse engineering,
  permission changes, automatic retries or replacement hosting services. On a
  Chrome extension host, missing local-file access is a user-managed prerequisite.
  An unavailable upload does not prevent authorized capture and local validation.

## 2. Own the packet before capture

Once screenshots or a video are chosen, go on with §2 to §6 in [visual-evidence-capture.md](visual-evidence-capture.md): own the packet, capture, publish, verify, finalize. `none` needs none of it.
