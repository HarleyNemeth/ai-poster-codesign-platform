"""Design operations: the assistant controls layout, typography, effects, extras, backgrounds, menus and
imports through validated operations (no toolbar). Each test pins one guarantee."""
import datetime as dt
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import assistant  # noqa: E402
import design_ops as D  # noqa: E402
import main  # noqa: E402

TODAY = dt.date(2026, 12, 21)
BASE = {"template": "minimal", "event_title": "Clay Basics", "date": "2027-03-14", "time": "10:00",
        "location": "Digbeth Arts Hub", "cta_url": "https://clay.example.com", "call_to_action": "Book"}
MENU = {"template": "menu_classic", "kind": "menu", "event_title": "Dinner",
        "menu": {"sections": [{"name": "Starters", "items": [{"name": "Soup of the day", "price": "6.50"},
                                                             {"name": "Burrata", "price": "9"}]},
                              {"name": "Mains", "items": [{"name": "Hake", "price": "21"}]}]}}


def turn(reply, message="msg", poster=None, selected=None, pending=False):
    return assistant.run_turn(lambda s, u: reply, message, poster if poster is not None else dict(BASE), "", TODAY,
                              selected=selected, pending_import=pending)


def els(out):
    return out["poster"].get("elements", {})


# ---------- moving, aligning, sizing ----------
def test_move_title_to_top_and_centre_it():
    out = turn({"intent": "style", "elements": [{"target": "title", "place": "top", "align": "center"}]},
               "move the title to the top and centre it")
    assert els(out)["title"] == {"place": "top", "align": "center"}
    assert "moved the title to the top" in out["reply"].lower() and "centred the title" in out["reply"]


def test_place_synonyms_and_reset():
    out = turn({"elements": [{"target": "heading", "place": "middle"}]}, "title in the middle")
    assert els(out)["title"]["place"] == "center"
    out = turn({"elements": [{"target": "title", "place": "reset"}]}, "put it back", out["poster"])
    assert "title" not in els(out)


def test_nudges_accumulate_and_are_bounded():
    p = dict(BASE)
    for _ in range(3):
        p = turn({"elements": [{"target": "logo", "move": "left", "amount": "small"}]}, "nudge left", p)["poster"]
    assert p["elements"]["logo"]["dx"] == -0.06
    for _ in range(12):
        p = turn({"elements": [{"target": "logo", "move": "up", "amount": "large"}]}, "up", p)["poster"]
    assert p["elements"]["logo"]["dy"] == -1


def test_size_steps_bounded_and_percent():
    p = dict(BASE)
    for _ in range(10):
        p = turn({"elements": [{"target": "tagline", "size": "much larger"}]}, "bigger", p)["poster"]
    assert p["elements"]["tagline"]["scale"] == D.SCALE_MAX
    out = turn({"elements": [{"target": "tagline", "size": "80%"}]}, "80%", p)
    assert els(out)["tagline"]["scale"] == 0.8


def test_selected_element_is_the_target():
    out = turn({"elements": [{"target": "selected", "size": "larger", "colour": "#C0392B"}]}, "make this bigger and red",
               selected="venue")
    assert els(out)["venue"] == {"scale": 1.2, "colour": "#c0392b"}


def test_selected_missing_is_explained_not_guessed():
    out = turn({"elements": [{"target": "selected", "size": "larger"}]}, "make this bigger")
    assert "elements" not in out["poster"] and "click an element" in out["reply"]


def test_typography_effects_and_layers():
    out = turn({"elements": [{"target": "title", "font": "playfair display", "weight": "black", "case": "uppercase",
                              "spacing": "wide", "effect": "shadow", "rotate": -5, "opacity": 90, "layer": "front"}]}, "x")
    t = els(out)["title"]
    assert t == {"font": "Playfair Display", "weight": "black", "case": "upper", "spacing": "wide", "effect": "shadow",
                 "rotate": -5, "opacity": 0.9, "layer": "front"}


def test_font_categories_map_to_free_fonts_and_unknown_fonts_are_refused():
    out = turn({"elements": [{"target": "title", "font": "script"}]}, "script font")
    assert els(out)["title"]["font"] == "Pacifico"
    out = turn({"elements": [{"target": "title", "font": "Helvetica Neue"}]}, "helvetica")
    assert "elements" not in out["poster"] and "isn't available" in out["reply"]


def test_locked_elements_refuse_changes_until_unlocked():
    p = turn({"elements": [{"target": "title", "locked": True}]}, "lock the title")["poster"]
    out = turn({"elements": [{"target": "title", "place": "bottom"}]}, "move title", p)
    assert "place" not in out["poster"]["elements"]["title"] and "locked" in out["reply"]
    p = turn({"elements": [{"target": "title", "locked": False}]}, "unlock", p)["poster"]
    assert turn({"elements": [{"target": "title", "place": "bottom"}]}, "move", p)["poster"]["elements"]["title"]["place"] == "bottom"


def test_date_targets_map_to_combined_line_on_menus_and_freeform():
    out = turn({"elements": [{"target": "date", "colour": "#111111"}]}, "x", dict(MENU))
    assert "when" in els(out)


def test_reset_keeps_custom_element_identity():
    p = turn({"add": [{"type": "badge", "text": "Free"}]}, "add a free badge")["poster"]
    p = turn({"elements": [{"target": "badge-1", "rotate": 15, "size": "larger"}]}, "tilt", p)["poster"]
    out = turn({"elements": [{"target": "badge-1", "reset": True}]}, "reset the badge", p)
    assert els(out)["badge-1"] == {"type": "badge", "text": "Free"}


def test_hidden_and_unknown_targets():
    out = turn({"elements": [{"target": "description", "hidden": True}, {"target": "sparkles", "size": "larger"}]}, "x")
    assert els(out)["description"] == {"hidden": True} and "no “sparkles”" in out["reply"]


# ---------- additions / removals ----------
def test_add_badge_qr_shape_text():
    out = turn({"add": [{"type": "badge", "text": "FREE ENTRY", "rotate": 10}, {"type": "qr"},
                        {"type": "shape", "shape": "band", "fill": "#2456c8"}, {"type": "text", "text": "Doors 6.30pm", "size": "large"}]},
               "add a free entry badge, a qr code and a blue band")
    e = els(out)
    assert e["badge-1"] == {"type": "badge", "text": "FREE ENTRY", "place": "top-right", "rotate": 10}
    assert e["qr-1"]["text"] == "https://clay.example.com"       # defaults to the button link
    assert e["shape-1"]["shape"] == "band" and e["text-1"]["scale"] == 1.5
    assert "added a QR code" in out["reply"]


def test_qr_link_must_come_from_user():
    out = turn({"add": [{"type": "qr", "text": "https://invented.example.org"}]}, "add a qr code", dict(BASE, cta_url=None))
    assert "elements" not in out["poster"] and "link you gave" in out["reply"]
    p = {k: v for k, v in BASE.items() if k != "cta_url"}
    out = turn({"add": [{"type": "qr"}]}, "add a qr code", p)
    assert "elements" not in out["poster"] and "tell me the link" in out["reply"]


def test_remove_added_element_and_hide_role():
    p = turn({"add": [{"type": "badge", "text": "New"}]}, "badge")["poster"]
    out = turn({"remove": ["badge"]}, "remove the badge", p)
    assert "badge-1" not in els(out) and "removed the" in out["reply"].lower()
    out = turn({"remove": ["logo"]}, "remove logo")
    assert els(out)["logo"] == {"hidden": True}


def test_image_needs_upload_or_link():
    out = turn({"add": [{"type": "image", "text": "https://stock.example.com/cat.jpg"}]}, "add a cat picture")
    assert "elements" not in out["poster"] and "paperclip" in out["reply"]


# ---------- design-wide ----------
def test_presets_by_label_and_preset_resets_axes():
    p = dict(BASE, palette="ocean", fonts="retro")
    out = turn({"style": {"template": "Gallery"}}, "use the gallery style", p)
    assert out["poster"]["template"] == "gallery" and "palette" not in out["poster"] and "fonts" not in out["poster"]


def test_layout_palette_fonts_individually():
    out = turn({"style": {"layout": "Big date", "palette": "forest", "fonts": "Elegant"}}, "x")
    p = out["poster"]
    assert (p["layout"], p["palette"], p["fonts"]) == ("big-date", "forest", "elegant")
    assert "Big date layout" in out["reply"] and "Forest colour palette" in out["reply"]
    out = turn({"style": {"palette": "neon rainbow"}}, "x")
    assert "no palette called" in out["reply"]


def test_new_palette_replaces_custom_colours():
    p = dict(BASE, colour_scheme={"accent": "#ff0000"})
    assert "colour_scheme" not in turn({"style": {"palette": "lilac"}}, "lilac", p)["poster"]


def test_named_heading_and_body_fonts():
    out = turn({"style": {"font": "Bebas Neue", "body_font": "Lora"}}, "x")
    assert out["poster"]["font"] == "Bebas Neue" and out["poster"]["body_font"] == "Lora"


def test_background_gradient_overlay_blur_and_removal():
    out = turn({"background": {"gradient": ["#FF7A3D", "#c2185b"], "angle": 160, "overlay": 40, "blur": 8}}, "x")
    assert out["poster"]["background"] == {"gradient": ["#ff7a3d", "#c2185b"], "angle": 160, "overlay": 0.4, "blur": 8}
    p = dict(BASE, background={"image": "asset:abc", "overlay": 0.3})
    out = turn({"background": {"image": "remove"}}, "remove the background picture", p)
    assert out["poster"]["background"] == {"overlay": 0.3} and "removed the background picture" in out["reply"].lower()
    out = turn({"background": {"reset": True}}, "plain background", p)
    assert "background" not in out["poster"]


def test_background_image_link_must_be_given():
    out = turn({"background": {"image": "https://unsplash.example.com/x.jpg"}}, "use a beach photo")
    assert "background" not in out["poster"]


def test_switching_to_menu_kind():
    out = turn({"style": {"kind": "menu"}}, "turn this into a menu")
    assert out["poster"]["template"] == "menu_classic" and out["poster"]["kind"] == "menu"
    assert out["missing"] == ["menu"] and "Still needed: menu items" in out["reply"]


def test_dark_theme_on_menu_uses_chalk_palette():
    out = turn({"style": {"theme": "dark"}}, "make it dark", dict(MENU))
    assert out["poster"]["palette"] == "chalk" and out["poster"]["template"] == "menu_classic"


# ---------- menus ----------
def test_first_menu_message_builds_sections_with_grounded_prices():
    msg = "Brunch menu for Cafe Fika: Eggs royale £9.50, Avocado toast 8 (vegan), Pancakes"
    out = turn({"intent": "both", "content": {"event_title": "Brunch", "organisation_name": "Cafe Fika"}, "style": {"kind": "menu"},
                "menu": [{"op": "add_section", "section": "Brunch", "items": [
                    {"name": "Eggs royale", "price": "9.50"}, {"name": "Avocado toast", "price": "8", "tags": ["vg"]},
                    {"name": "Pancakes", "price": "7.50"}]}]}, msg, {})
    p = out["poster"]
    assert p["template"] == "menu_classic" and p["kind"] == "menu" and p["currency"] == "£"
    items = p["menu"]["sections"][0]["items"]
    assert items[0]["price"] == "9.50" and items[1] == {"name": "Avocado toast", "price": "8", "tags": ["vg"]}
    assert "price" not in items[2] and "left the price blank for Pancakes" in out["reply"]


def test_menu_edits_fuzzy_match_items_and_sections():
    p = dict(MENU)
    out = turn({"menu": [{"op": "update_item", "item": "soup", "changes": {"price": "7"}}]}, "soup is now 7", p)
    assert out["poster"]["menu"]["sections"][0]["items"][0]["price"] == "7"
    out = turn({"menu": [{"op": "remove_item", "item": "Buratta"}, {"op": "rename_section", "section": "mains", "name": "Large plates"},
                         {"op": "move_item", "item": "Hake", "to_section": "Starters"}]}, "x", p)
    secs = out["poster"]["menu"]["sections"]
    assert [i["name"] for i in secs[0]["items"]] == ["Soup of the day", "Hake"] and secs[1]["name"] == "Large plates"
    out = turn({"menu": [{"op": "update_item", "item": "Lobster", "changes": {"price": "40"}}]}, "lobster 40", p)
    assert "couldn't find “Lobster”" in out["reply"]


def test_menu_price_change_must_be_stated():
    out = turn({"menu": [{"op": "update_item", "item": "Hake", "changes": {"price": "25"}}]}, "make the hake pricier", dict(MENU))
    assert out["poster"]["menu"]["sections"][1]["items"][0]["price"] == "21"


def test_menu_dietary_tags_and_reorder():
    out = turn({"menu": [{"op": "update_item", "item": "Burrata", "changes": {"tags": ["v", "bogus"]}},
                         {"op": "reorder_sections", "order": ["Mains", "Starters"]}]}, "x", dict(MENU))
    secs = out["poster"]["menu"]["sections"]
    assert secs[0]["name"] == "Mains" and secs[1]["items"][1]["tags"] == ["v"]


def test_menu_section_notes_and_clear():
    out = turn({"menu": [{"op": "add_items", "section": "Desserts", "note": "Served with ice cream",
                          "items": [{"name": "Brownie", "price": "6"}]}]}, "desserts: brownie 6", dict(MENU))
    assert out["poster"]["menu"]["sections"][2] == {"name": "Desserts", "items": [{"name": "Brownie", "price": "6"}],
                                                    "note": "Served with ice cream"}
    assert turn({"menu": [{"op": "clear"}]}, "clear it", dict(MENU))["poster"]["menu"]["sections"] == []


# ---------- intents ----------
def test_help_lists_capabilities():
    out = turn({"intent": "help"}, "what can you do?")
    assert "Layout" in out["reply"] and "QR" in out["reply"] and "Import" in out["reply"]


def test_undo_redo_are_actions():
    assert turn({"intent": "undo"}, "undo that")["action"] == "undo"
    assert turn({"intent": "redo"}, "redo")["action"] == "redo"


def test_pending_upload_decision():
    out = turn({"intent": "import", "import": "rebuild"}, "make it editable", pending=True)
    assert out["action"] == "import:rebuild"
    out = turn({"intent": "other"}, "hmm", pending=True)
    assert "rebuild it as an editable design" in out["reply"]
    assert turn({"intent": "import", "import": "rebuild"}, "x")["action"] is None   # no upload: ignored


def test_feature_chips_rotate_and_fit_context():
    a = assistant.suggestions_for(dict(BASE), 0)
    b = assistant.suggestions_for(dict(BASE), 1)
    assert a != b and len(a) == 3
    assert any("menu" in s.lower() or "column" in s.lower() or "prices" in s.lower() for s in assistant.suggestions_for(dict(MENU), 0))


def test_prompt_lists_catalogue_and_operations():
    p = assistant.turn_prompt()
    for word in ("menu_bistro", "big-date", "charcoal-gold", "Playfair Display", "add_section", "\"place\"", "badge", "qr"):
        assert word in p


def test_model_sees_selection_menu_and_elements():
    seen = []
    p = dict(MENU, elements={"title": {"scale": 1.2}})
    assistant.run_turn(lambda s, u: seen.append(u) or {}, "x", p, "", TODAY, selected="title", pending_import=True)
    assert "SELECTED ELEMENT: title (title)" in seen[0] and "PENDING UPLOAD: yes" in seen[0]
    assert "Soup of the day" in seen[0] and '"scale": 1.2' in seen[0]


def test_asset_data_never_sent_to_model():
    seen = []
    p = dict(BASE, background={"image": "asset:abc"}, elements={"image-1": {"type": "image", "src": "asset:xyz", "x": 0.1}})
    assistant.run_turn(lambda s, u: seen.append(u) or {}, "x", p, "", TODAY)
    assert "asset:" not in seen[0]


# ---------- import (OCR blocks -> editable design) ----------
BLOCKS = [
    {"text": "THE OLD MILL KITCHEN", "x": 0.08, "y": 0.07, "w": 0.4, "h": 0.02, "size": 0.022, "colour": "#f3e9d2"},
    {"text": "Summer Supper Club", "x": 0.08, "y": 0.18, "w": 0.7, "h": 0.17, "size": 0.085, "colour": "#f3e9d2"},
    {"text": "Friday 9 July 2027 - 7pm", "x": 0.08, "y": 0.43, "w": 0.5, "h": 0.03, "size": 0.03},
    {"text": "12 Bradford Street, Digbeth", "x": 0.08, "y": 0.49, "w": 0.55, "h": 0.03, "size": 0.03},
    {"text": "Book at oldmill.example.com", "x": 0.1, "y": 0.84, "w": 0.6, "h": 0.03, "size": 0.026, "plate": "#e9b44c"},
    {"text": "Live jazz from 9pm", "x": 0.6, "y": 0.6, "w": 0.3, "h": 0.03, "size": 0.025},
]
IMPORT_REPLY = {"kind": "poster", "roles": [{"i": 0, "role": "org"}, {"i": 1, "role": "title"}, {"i": 2, "role": "when"},
                                            {"i": 3, "role": "venue"}, {"i": 4, "role": "cta"}, {"i": 5, "role": "other"}],
                "content": {"organisation_name": "The Old Mill Kitchen", "event_title": "Summer Supper Club", "date": "2027-07-09",
                            "time": "19:00", "location": "12 Bradford Street, Digbeth", "call_to_action": "Book",
                            "cta_url": "oldmill.example.com", "cta_phone": "0121 000 0000"}}


def test_import_builds_positioned_editable_elements():
    out = assistant.run_import(lambda s, u: IMPORT_REPLY, [dict(b) for b in BLOCKS], TODAY,
                               background={"image": "asset:plate"}, colours={"background": "#1D3B2A", "foreground": "#f3e9d2"},
                               objects=[{"src": "asset:obj1", "x": 0.7, "y": 0.7, "w": 0.2, "h": 0.15}])
    d = out["poster"]
    assert d["layout"] == "free" and d["details_style"] == "lines" and d["background"] == {"image": "asset:plate", "fit": "cover"}
    assert d["event_title"] == "Summer Supper Club" and d["date"] == "2027-07-09" and d["cta_url"] == "https://oldmill.example.com"
    assert "cta_phone" not in d                                     # not in the image: rejected
    e = d["elements"]
    assert e["title"]["x"] == 0.08 and e["title"]["fs"] == 0.085 and e["title"]["colour"] == "#f3e9d2"
    assert e["cta"]["fill"] == "#e9b44c" and e["when"]["y"] == 0.43
    assert e["text-1"]["text"] == "Live jazz from 9pm" and e["image-1"]["src"] == "asset:obj1"
    assert d["colour_scheme"] == {"background": "#1d3b2a", "foreground": "#f3e9d2"}
    assert "editable design" in out["reply"] and "phone number" in out["reply"]


def test_import_menu_reflows_into_menu_layout_with_grounded_prices():
    blocks = [{"text": "STARTERS", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.03, "size": 0.03},
              {"text": "Soup of the day 6.50", "x": 0.1, "y": 0.25, "w": 0.6, "h": 0.02, "size": 0.02},
              {"text": "Dinner", "x": 0.3, "y": 0.05, "w": 0.4, "h": 0.06, "size": 0.06}]
    reply = {"kind": "menu", "roles": [{"i": 0, "role": "menu"}, {"i": 1, "role": "menu"}, {"i": 2, "role": "title"}],
             "content": {"event_title": "Dinner"},
             "menu": [{"op": "add_section", "section": "Starters", "items": [{"name": "Soup of the day", "price": "6.50"},
                                                                            {"name": "Bread", "price": "3"}]}]}
    d = assistant.run_import(lambda s, u: reply, blocks, TODAY)["poster"]
    assert d["template"] == "menu_classic" and "layout" not in d
    items = d["menu"]["sections"][0]["items"]
    assert items[0]["price"] == "6.50" and "price" not in items[1]
    assert "x" not in d.get("elements", {}).get("title", {})


def test_import_endpoint(monkeypatch):
    from test_api import FakeLLM
    client = TestClient(main.app)
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM(IMPORT_REPLY))
    r = client.post("/import/analyse", json={"blocks": BLOCKS, "background": {"image": "asset:p"}})
    assert r.status_code == 200 and r.json()["poster"]["event_title"] == "Summer Supper Club"
    assert client.post("/import/analyse", json={"blocks": [{"text": "x" * 500}]}).status_code == 422


def test_chat_endpoint_passes_selection(monkeypatch):
    from test_api import FakeLLM
    client = TestClient(main.app)
    monkeypatch.setenv("LLM_API_KEY", "k")
    fake = FakeLLM({"intent": "style", "elements": [{"target": "selected", "size": "larger"}]})
    monkeypatch.setattr(main, "get_llm", lambda: fake)
    r = client.post("/chat", json={"message": "bigger", "poster": BASE, "selected": "tagline", "turn": 3})
    assert r.status_code == 200 and r.json()["poster"]["elements"]["tagline"]["scale"] == 1.2
    assert "SELECTED ELEMENT: tagline" in json.dumps(fake.payloads[0])


def test_quick_commands_skip_the_model():
    import assistant as A

    def boom(system, user):
        raise AssertionError("model should not be called")
    for msg, action in [("undo", "undo"), ("Undo that", "undo"), ("go back", "undo"), ("redo", "redo")]:
        assert A.run_turn(boom, msg, {"event_title": "X"})["action"] == action
    r = A.run_turn(boom, "What can you do?", {"event_title": "X"})
    assert r["intent"] == "help" and "QR" in r["reply"]
    # longer messages still go to the model
    called = []
    A.run_turn(lambda s, u: called.append(1) or {"intent": "other"}, "undo the colour change but keep the font", {})
    assert called


def test_import_rebuild_uses_rotation_plates_and_lettering():
    import assistant as A
    blocks = [{"text": "EARLY BIRD", "x": 0.7, "y": 0.1, "w": 0.2, "h": 0.2, "size": 0.04, "colour": "#ffd84d",
               "plate": "#111111", "shape": "circle", "rotate": 11, "conf": 91},
              {"text": "Moseley Folk Fest", "x": 0.05, "y": 0.3, "w": 0.6, "h": 0.2, "size": 0.1, "colour": "#111111", "conf": 90},
              {"text": "Members £5", "x": 0.05, "y": 0.8, "w": 0.3, "h": 0.05, "size": 0.03, "colour": "#ffffff",
               "plate": "#ff4fd8", "shape": "rounded", "conf": 60}]
    call = lambda s, u: {"kind": "poster", "roles": [{"i": 0, "role": "other"}, {"i": 1, "role": "title"},
                                                     {"i": 2, "role": "other"}], "content": {"event_title": "Moseley Folk Fest"}}
    r = A.run_import(call, blocks, background={"image": "asset:plate1", "original": "asset:orig1"},
                     objects=[{"src": "asset:let1", "x": 0.1, "y": 0.05, "w": 0.5, "h": 0.1, "lettering": True, "guess": "Midnght"}])
    els = r["poster"]["elements"]
    badge = els["badge-1"]
    assert badge["type"] == "badge" and badge["fill"] == "#111111" and badge["rotate"] == 11 and badge["text"] == "EARLY BIRD"
    label = els["text-1"]
    assert label["fill"] == "#ff4fd8" and label["h"] == 0.05 and label["radius"] > 0
    assert els["lettering-1"]["src"] == "asset:let1"
    assert r["poster"]["import"] == {"cleaned": "asset:plate1", "original": "asset:orig1"}
    assert "stylised lettering" in r["reply"] and "Midnght" in r["reply"] and "Members" in r["reply"]   # low confidence flagged


def test_background_switches_between_original_and_cleaned():
    import assistant as A
    doc = {"template": "minimal", "event_title": "X", "background": {"image": "asset:plate1"},
           "import": {"cleaned": "asset:plate1", "original": "asset:orig1"}}
    r = A.run_turn(lambda s, u: {"intent": "style", "background": {"image": "original"}}, "show the original", doc)
    assert r["poster"]["background"]["image"] == "asset:orig1" and "original" in r["reply"]
    r = A.run_turn(lambda s, u: {"intent": "style", "background": {"image": "cleaned"}}, "use the cleaned one", r["poster"])
    assert r["poster"]["background"]["image"] == "asset:plate1"
    r = A.run_turn(lambda s, u: {"intent": "style", "background": {"image": "original"}}, "show the original", {"event_title": "X"})
    assert "no imported image" in r["reply"]


def test_retyped_lettering_takes_its_place():
    import assistant as A
    doc = {"template": "minimal", "layout": "free", "elements": {"lettering-1": {"type": "image", "src": "asset:l", "x": 0.06,
                                                                                  "y": 0.12, "w": 0.7, "h": 0.15}}}
    r = A.run_turn(lambda s, u: {"intent": "content", "content": {"event_title": "Midnight Jazz"}, "remove": ["lettering-1"]},
                   "the script says Midnight Jazz, that's the title", doc)
    els = r["poster"]["elements"]
    assert "lettering-1" not in els and r["poster"]["event_title"] == "Midnight Jazz"
    assert els["title"]["x"] == 0.06 and els["title"]["y"] == 0.12 and els["title"]["fs"] == 0.105


def test_preflight_is_a_quick_intent_without_a_model_call():
    import assistant as A

    def boom(s, u):
        raise AssertionError("no model call expected")
    for msg in ("Is it ready to print?", "check it for print", "preflight", "can I print this now?", "is the menu ok to print"):
        r = A.run_turn(boom, msg, {"template": "minimal", "event_title": "X"})
        assert r["action"] == "preflight" and r["intent"] == "preflight", msg


def test_selection_colour_is_applied_without_a_model_call():
    import assistant as A

    def boom(s, u):
        raise AssertionError("no model call expected")
    doc = {"template": "minimal", "event_title": "X", "location": "Digbeth Arts Hub"}
    r = A.run_turn(boom, "make this red", doc, selected="venue")
    assert r["poster"]["elements"]["venue"]["colour"] == "#c0392b" and "palette" not in r["poster"]
    r = A.run_turn(boom, "Turn it to navy.", doc, selected="title")
    assert r["poster"]["elements"]["title"]["colour"] == "#1b2a4a"
    # no selection, or an unknown word: the model decides
    called = []
    A.run_turn(lambda s, u: called.append(1) or {"intent": "other"}, "make this red", doc)
    A.run_turn(lambda s, u: called.append(1) or {"intent": "other"}, "make this vermilion-ish", doc, selected="venue")
    assert len(called) == 2
