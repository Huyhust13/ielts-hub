"""Tests for tools/collocations_enhancer/enhance_collocations.py."""
import importlib.util
import os
import sys
import time

import anki.lang
from anki.collection import Collection

SCRIPT_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "tools", "collocations_enhancer", "enhance_collocations.py")
)
SPEC = importlib.util.spec_from_file_location("enhance_collocations", SCRIPT_PATH)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules["enhance_collocations"] = MOD
SPEC.loader.exec_module(MOD)


def test_extract_missing_single_and_multi_blank():
    assert MOD.extract_missing_deterministic("a q…. meal", "a quick meal") == ["quick"]
    assert MOD.extract_missing_deterministic(
        "It was …. cold and …. dark.",
        "It was bitterly cold and pitch dark.",
    ) == ["bitterly", "pitch"]
    assert MOD.extract_missing_deterministic(
        "a sharp b…. /t….",
        "a sharp bend/turn",
    ) == ["bend", "turn"]
    assert MOD.extract_missing_deterministic(
        "get/become+<br>a…/ b…/ e…",
        "get/become+<br>angry, bored, excited",
    ) == ["angry", "bored", "excited"]


def test_extract_missing_preserves_i_and_acronyms():
    res = MOD.extract_missing_deterministic("…. went to the ….", "I went to the UK")
    assert res == ["I", "UK"]


def test_normalize_missing_string():
    assert MOD.normalize_missing_string("Quick, / meal…  I'm  UK.") == "quick meal I'm UK"
    assert MOD.normalize_missing_string("<b>deep-rooted</b> hatred") == "deep-rooted hatred"
    assert MOD.normalize_missing_string("crime rate ;  juvenile crime") == "crime rate; juvenile crime"
    assert MOD.normalize_missing_string("SPENDING; ROCKET", all_caps_ctx=True) == "spending; rocket"


def test_extract_missing_groups_deterministic():
    _, g1 = MOD.extract_missing_groups_deterministic("a q…. meal", "a quick meal")
    assert g1 == ["quick"]

    _, g2 = MOD.extract_missing_groups_deterministic(
        "The c... r... has come down and focused on j... c...",
        "The crime rate has come down and focused on juvenile crime",
    )
    assert g2 == ["crime rate", "juvenile crime"]

    _, g3 = MOD.extract_missing_groups_deterministic(
        "It was …. cold and …. dark.",
        "It was bitterly cold and pitch dark.",
    )
    assert g3 == ["bitterly", "pitch"]

    _, g4 = MOD.extract_missing_groups_deterministic(
        "I'll do … if you do ….",
        "I'll do the washing if you do the ironing.",
    )
    assert g4 == ["the washing", "the ironing"]

    _, g5 = MOD.extract_missing_groups_deterministic("a sharp b…. /t….", "a sharp bend/turn")
    assert g5 == ["bend", "turn"]

    _, g6 = MOD.extract_missing_groups_deterministic(
        "GOVERNMENT …. WILL …. THIS YEAR",
        "GOVERNMENT SPENDING WILL ROCKET THIS YEAR",
    )
    assert g6 == ["spending", "rocket"]

    _, g7 = MOD.extract_missing_groups_deterministic(
        "When you look up a new word …. in several different collocations",
        "When you look up a new word make a point of noting it down in several different collocations",
    )
    assert g7 == ["make a point of noting it down"]

    _, g8 = MOD.extract_missing_groups_deterministic(
        "A person's e...-h.../e...-w... is a man/woman",
        "A person's ex-husband/ex-wife is a man/woman",
    )
    assert g8 == ["ex-husband", "ex-wife"]


def test_anki_service_reveal_tolerates_semicolon_spacing(tmp_path):
    from hub.anki_service import AnkiService

    class _DummyStore:
        def load(self): return None
        def save(self, *a, **kw): pass
        def clear(self): pass

    svc = AnkiService(str(tmp_path / "anki"), _DummyStore())
    try:
        model = svc.col.models.new("Basic+")
        for fname in ("Front", "Back", "Missing"):
            svc.col.models.add_field(model, svc.col.models.new_field(fname))
        tmpl = svc.col.models.new_template("Card 1")
        tmpl["qfmt"] = "{{Front}} {{type:Missing}}"
        tmpl["afmt"] = "{{type:Missing}}<hr id=answer>{{Back}}"
        svc.col.models.add_template(model, tmpl)
        svc.col.models.add(model)
        model = svc.col.models.by_name("Basic+")

        note = svc.col.new_note(model)
        note["Front"] = "The c... r... and j... c..."
        note["Back"] = "The crime rate and juvenile crime"
        note["Missing"] = "crime rate; juvenile crime"
        svc.col.add_note(note, 1)
        cid = note.cards()[0].id

        for typed in ("crime rate;juvenile crime", "crime rate; juvenile crime", "crime rate ;  juvenile crime"):
            html_out = svc.reveal(cid, typed)
            assert "typeGood" in html_out
            assert "typeBad" not in html_out
            assert "typeMissed" not in html_out
    finally:
        svc.close()


def test_highlight_back_fallback_preserves_html():
    orig = "She felt a pang of nostalgia.<br>[sudden memory]"
    out = MOD.highlight_back_fallback(orig, ["pang", "nostalgia"])
    assert "<br>" in out
    assert '<b class="col-hl">pang</b>' in out
    assert '<b class="col-hl">nostalgia</b>' in out


def test_clean_tts_text_strips_markup_and_notes():
    raw = "strongly, thoroughly+<br>I strongly disapprove of smoking. (NOT very)<br>[formal note]"
    assert MOD.clean_tts_text(raw) == "I strongly disapprove of smoking."
    raw2 = "He has a droopy2 moustache. [very soft]"
    assert MOD.clean_tts_text(raw2) == "He has a droopy moustache."


def test_render_explanation_html_escapes_safely():
    out = MOD.render_explanation_html([
        {
            "collocation": "a <quick> meal",
            "vi": "bữa ăn nhanh",
            "en": "a fast & simple meal",
            "tip": "Dùng trong IELTS Speaking",
        }
    ])
    assert "&lt;quick&gt;" in out
    assert "a fast &amp; simple meal" in out
    assert "bữa ăn nhanh" in out
    assert "col-ex-tip" in out
    assert "<quick>" not in out


def test_apply_to_collection_idempotent_and_preserves_revlog(tmp_path):
    anki.lang.set_lang("en")
    col_path = str(tmp_path / "collection.anki2")
    backup_dir = str(tmp_path / "backups")

    col = Collection(col_path)
    model = col.models.new("Basic+")
    for fname in ("Front", "Back", "Unit Number", "Unit Subject"):
        col.models.add_field(model, col.models.new_field(fname))
    tmpl = col.models.new_template("Card 1")
    tmpl["qfmt"] = "{{Front}}<br>{{Unit Number}}: {{Unit Subject}}"
    tmpl["afmt"] = "{{Front}}<hr id=answer>{{Back}}"
    col.models.add_template(model, tmpl)
    col.models.add(model)
    model = col.models.by_name("Basic+")

    note = col.new_note(model)
    note["Front"] = "a q…. meal"
    note["Back"] = "a quick meal"
    note["Unit Number"] = "1"
    note["Unit Subject"] = "What is a collocation?"
    col.add_note(note, 1)
    nid = note.id
    cid = note.cards()[0].id

    # Seed a fake revlog entry to confirm it stays untouched
    rev_id = int(time.time() * 1000)
    col.db.execute(
        "INSERT INTO revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
        "VALUES (?, ?, -1, 3, 1, 0, 2500, 4200, 0)",
        rev_id,
        cid,
    )
    col.close()

    enriched = [
        {
            "id": nid,
            "missing": "quick",
            "back_html": 'a <b class="col-hl">quick</b> meal',
            "tts": "a quick meal",
            "explanation_html": MOD.render_explanation_html([
                {
                    "collocation": "a quick meal",
                    "vi": "bữa ăn nhanh",
                    "en": "a meal eaten in a short time",
                    "tip": "Không nói 'a fast meal'.",
                }
            ]),
        }
    ]

    # Run apply twice to verify idempotency
    res1 = MOD.apply_to_collection(col_path, enriched, backup_dir=backup_dir)
    assert res1["backup_path"] and os.path.isfile(res1["backup_path"])
    assert res1["added_fields"] == ["Missing", "Explanation", "TTS"]
    assert res1["updated"] == 1
    assert res1["revlog_before"] == 1 and res1["revlog_after"] == 1
    assert res1["cards_before"] == 1 and res1["cards_after"] == 1

    res2 = MOD.apply_to_collection(col_path, enriched, backup_dir=None)
    assert res2["added_fields"] == []
    assert res2["updated"] == 1

    col = Collection(col_path)
    try:
        card = col.get_card(cid)
        q = card.question()
        a = card.answer()
        assert "[[type:Missing]]" in q
        assert "[[type:Missing]]" in a
        assert '<b class="col-hl">quick</b>' in a
        assert "[anki:play:a:0]" in a
        assert "bữa ăn nhanh" in a
        av_a = card.answer_av_tags()
        assert len(av_a) == 1
        assert av_a[0].lang == "en_GB"
        assert av_a[0].field_text == "a quick meal"
        diff = col.compare_answer("quick", "quik", True)
        assert "typeMissed" in diff
        assert col.db.scalar("SELECT count(*) FROM revlog") == 1
    finally:
        col.close()
