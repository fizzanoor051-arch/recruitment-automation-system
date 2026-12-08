from dashboard import theme


def test_css_is_balanced_and_has_core_selectors():
    css = theme.CSS
    assert css.count("{") == css.count("}")
    for sel in (".kcard", ".stButton>button", '[data-testid="stSidebar"]', 'button[role="tab"]', ".att"):
        assert sel in css


def test_helpers_render_html():
    assert "TEST MODE" in theme.sidebar_brand_html(True) and "LIVE MODE" in theme.sidebar_brand_html(False)
    assert "not connected" in theme.sidebar_footer_html(False, [])
    assert "gemini" in theme.sidebar_footer_html(True, ["gemini"])
    assert theme.PAGE_ICONS["Analytics"] in theme.page_header_html("Analytics", "x")
    assert "--ac:" in theme.kcard_html("A", 1, 2)
