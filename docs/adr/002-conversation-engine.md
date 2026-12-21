# ADR-002: Single grounded turn conversation engine

- **Status:** accepted (2026-12-21)
- **Context:** the FYP flow was a three-phase state machine (plan → government question → collect → refine), with client-side flags and the whole conversation re-sent each turn. Live probing of `v0.1-prototype` found these logic errors:
  - **Generic first line as the title:** "A pottery workshop" became the title, because the merged conversation was re-extracted.
  - **Details dropped:** plan mode discarded details given in the first message.
  - **Style ignored:** style requests made during collect were ignored, and refine only understood a narrow regex vocabulary ("show/move/hide" hijacked content messages such as "comedy show" and "we had to move it").
  - **Government question:** it was forced, and it looped on answers that weren't yes or no.
  - **Unresolved dates:** "next Friday" was stored literally.
  - **No removals:** fields could not be removed.

## Decision
One `POST /chat` call per user message, implemented in `app/assistant.py`.

1. **The prompt carries only what is needed:**
   - `TODAY` (Europe/London), for relative dates;
   - the current poster JSON;
   - the assistant's previous message, so short answers like "yes" or "the 21st" resolve;
   - the new user message.
2. **The model returns one JSON object** `{intent, content, style, template_reason, answer}`:
   - `content` holds only the fields that changed, and `null` removes a field;
   - `style` is a closed vocabulary: template, theme, accent/background/foreground hex, title size, font, align.
3. **The server decides, not the model:**
   - Dates and times are validated as ISO `YYYY-MM-DD` and `HH:MM`.
   - Text is length-capped and unknown fields are dropped.
   - URLs are normalised.
   - **Grounding:** a URL, email or phone number is accepted only if it appears in the user's own text.
   - Style values are bounded (the title scale stays within 0.6–1.6).
   - Removing the button text removes its link too.
4. **The server writes the reply,** built from the actual diff ("Updated the venue", "Still needed: date"). So the assistant never claims a change it didn't make (TC-07), and the model's free text is limited to one template reason or an answer to a question.
5. **The renderer formats for humans** ("Sat 14 March 2027", "7.30pm"). The poster state stays machine-readable.

## Consequences
- **Behaviour:** refine works by construction (TC-08/09/16). Corrections, removals, relative dates and mixed content plus style messages all work in a single turn.
- **Measurement:**
  - `tests/eval/conversations.json` holds 20 regression scenarios taken from the live failures, run against real models (`tests/eval/run_eval.py`). The result is 58/58 on the gpt-oss / Qwen chain.
  - `tests/e2e/fake_llm.py` emulates the protocol, so the browser E2E runs deterministically in CI.
- **Compatibility:** the legacy `/generate` endpoint was kept for the FYP Appendix B API tests until the public release (2026-12-21). It was then removed along with the unused PNG store; the original lives on in `legacy/` and the `v0.1-prototype` tag.
- **Next step:** this is the bridge to M2. The same contract becomes typed ops on the Design Document, and `style` and `content` become `update` ops on element ids.
