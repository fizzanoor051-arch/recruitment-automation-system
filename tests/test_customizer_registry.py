import tempfile
from pathlib import Path

from customizers.base_customizer import BaseResumeCustomizer
from customizers.customizer_registry import UnsupportedLayoutError, registry, select_customizer
from customizers.default_customizer import DefaultResumeCustomizer
from document_processing.docx_parser import flatten_paragraphs, load_docx
from document_processing.structure_extractor import extract_sections
from services.ai_validation import AIContent
from tests import helpers as h


def _tmp():
    return Path(tempfile.mkdtemp())


def _doc(builder):
    return load_docx(builder(_tmp() / "r.docx"))


def test_builtin_customizers_registered_and_discovered():
    select_customizer()
    assert {"default", "safi", "tanuja"} <= set(registry.keys())


def test_default_selected_for_linear_resume():
    c, reason = select_customizer(document=_doc(h.build_linear))
    assert c.key == "default" and "default" in reason


def test_auto_selects_safi_for_two_column():
    c, reason = select_customizer(document=_doc(h.build_two_column))
    assert c.key == "safi" and "structure detection" in reason


def test_auto_selects_tanuja_for_banner_headings():
    c, _ = select_customizer(document=_doc(h.build_banner))
    assert c.key == "tanuja"


def test_default_fails_where_specialised_succeeds_two_column():
    d = _doc(h.build_two_column)
    default_secs = DefaultResumeCustomizer().extract_sections(d)
    safi_secs = registry.get("safi").extract_sections(d)
    assert h.SUMMARY in default_secs["Education"].text          # default bleeds across cells
    assert h.SUMMARY in safi_secs["Professional Summary"].text   # safi scopes per cell
    assert h.SUMMARY not in safi_secs["Education"].text


def test_custom_tables_banner_headings_parsed_by_tanuja_only():
    d = _doc(h.build_banner)
    assert "Work Experience" not in DefaultResumeCustomizer().extract_sections(d)
    secs = registry.get("tanuja").extract_sections(d)
    assert h.BULLET1 in secs["Work Experience"].text


def test_explicit_key_candidate_mapping_template_and_fallback():
    doc = _doc(h.build_linear)
    assert select_customizer(customizer_key="tanuja", document=doc)[0].key == "tanuja"
    assert select_customizer(customizer_key="does_not_exist", document=doc)[0].key == "default"   # fallback
    registry.map_candidate("candX", "safi")
    assert select_customizer(candidate_id="candX", document=doc)[0].key == "safi"
    assert select_customizer(template_id="tanuja_banner", document=doc)[0].key == "tanuja"
    registry._entries["safi"].candidate_ids = ()


def test_new_customizer_registers_without_touching_core():
    class JaneCustomizer(DefaultResumeCustomizer):
        key = "jane"
    registry.register("jane", JaneCustomizer, candidate_ids=("jane-id",))
    try:
        c, reason = select_customizer(candidate_id="jane-id", document=_doc(h.build_linear))
        assert c.key == "jane" and "candidate mapping" in reason
    finally:
        registry.unregister("jane")


def test_base_class_is_abstract():
    try:
        BaseResumeCustomizer()
        assert False
    except TypeError:
        pass


def test_nested_tables_rewrite_roundtrip_preserves_structure():
    d = _doc(h.build_nested)
    before = len(flatten_paragraphs(d))
    c = DefaultResumeCustomizer()
    res = c.rewrite_sections(d, AIContent(rewritten_paragraphs=[{"original": h.BULLET1, "rewritten": "Built REST APIs with Python and Django for teams across three departments."}]))
    assert res.changed and len(flatten_paragraphs(d)) == before
    assert "for teams across" in "\n".join(r.text for r in flatten_paragraphs(d))


def test_validate_document_structural_checks():
    c = DefaultResumeCustomizer()
    assert c.validate_document(_doc(h.build_linear)).ok
    assert not c.validate_document(_doc(h.build_no_headings)).ok
