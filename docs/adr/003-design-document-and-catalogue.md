# ADR-003: Design document, design catalogue and AI-controlled tools

- **Status:** accepted (2026-12-21)
- **Context:** after ADR-002 the poster was about 15 content fields, 6 CSS templates, a title scale and an alignment. User feedback asked for three things:
  - "more control … to move it as well or centre it";
  - "a much larger variety of templates and colours … and layout of everything";
  - menus as well as posters.
  - The user also wanted design-tool features to be controlled by asking the assistant, not by a toolbar.
- **Research:** designers adopt AI quickly but keep the final say. AI in Design Report 2026: 91% use AI weekly, and about 80% rely on their own judgement for the final look. The plan's "AI as a co-creator, not a one-shot generator" principle (Tang et al. 2024) points the same way. So every AI action must be visible, scoped and reversible, and direct manipulation must stay available.

## Decision
1. **A flat, JSON-serialisable design document is the only state.** It's stored in the browser and sent with each `/chat` call. It holds:
   - the content fields (+ `footer_note`);
   - design keys: `kind` (poster|menu), `template`, the axis overrides `layout`/`palette`/`fonts`, `font`/`body_font`, `colour_scheme`, `title_scale` (0.5–2.5), `align`, `details_style`, `currency`;
   - `background` {gradient, angle, image, fit, opacity, overlay, blur};
   - `elements`: per-element overrides keyed by role (title, tagline, venue, cta, …) or by custom element id;
   - `menu` {sections[{name, note, items[{name, description, price, tags}]}]}.
   - **Element overrides:** `place` (a 9-point grid plus top/bottom bands), `dx`/`dy`/`x`/`y`/`w`/`h` (fractions of the trim, so they work at any page size), `fs`, `scale`, `align`, `colour`, `fill`, `font`, `weight`, `case`, `spacing`, `effect`, `rotate`, `opacity`, `hidden`, `layer`, `locked`.
   - **Custom elements:** `text`, `badge`, `shape`, `line`, `qr`, `image`.
2. **`app/static/catalog.json` is the single design catalogue,** read by both the renderer and the server validator. It has:
   - 12 layouts;
   - 20 palettes (token sets: bg/fg/muted/accent/cta/panel/rule);
   - 25 OFL/Apache Google Fonts in 20 type pairings;
   - 16 presets (posters and menus), each a combination of layout, palette and pairing.
   - The original six template ids are kept as aliases.
   - Designers can switch one axis at a time ("try the forest palette" keeps the layout and type).
3. **The model emits typed operations, and `app/design_ops.py` validates and applies them:**
   - `elements[]` (move/place/size/style/lock…);
   - `add[]` (badge, QR, shape, line, text, image);
   - `remove[]`;
   - `menu[]` (add_section, add_items, update_item, move_item, rename, reorder, clear…);
   - `background`;
   - `import`.
   - **The validator enforces:**
     - Ids and fonts are matched to the catalogue (fuzzy by label).
     - Sizes, offsets and rotation are bounded.
     - Locked elements refuse changes until they are unlocked.
     - Prices, links and image URLs are **grounded**: they must appear in the user's text, otherwise the price is left blank and the user is told.
     - QR codes default to the button link.
   - The reply is composed from the applied diff (ADR-002), and rejected operations are explained.
4. **Tools are conversational, but discoverable.**
   - "What can you do?" returns a capabilities list.
   - Rotating, context-aware suggestion chips advertise features ("Add a QR code to the booking link", "Try a different palette").
5. **Direct manipulation edits the same document.**
   - Click selects (the selection is sent to the model as SELECTED ELEMENT, so "make this bigger" resolves).
   - Drag stores `dx`/`dy`, double-click edits text in place, and the arrow keys nudge.
   - Undo/redo is a client-side snapshot history, reachable through Ctrl+Z, buttons, or by asking.
6. **The renderer stays deterministic.** `poster.js` applies the preset, axes and overrides, then:
   - fits content (shrink to fit; menus grow to fill);
   - places elements, with collision avoidance for named placements;
   - enforces WCAG contrast against the *actual* backdrop (colour, gradient, image or shape, sampled on a canvas), adding a halo when recolouring is not possible.

## Consequences
- \+ Layout, palette, type and per-element control without new UI chrome. Everything is explainable and undoable.
- \+ The catalogue is data. Adding presets or palettes needs no code, and `check_designs.py` renders every preset (poster and menu, A4 and banner) in CI.
- \+ The design document is the seam for the planned JSON Schema and vector PDF renderer (M3). Positions are already trim-relative.
- − It isn't yet a full scene graph: role elements are a fixed set, and there's no grouping or multi-page support.
- − Free-form `x`/`y` placement opts out of flow layout. Overflow checks ignore placed elements, so imported designs rely on the designer's eye.
