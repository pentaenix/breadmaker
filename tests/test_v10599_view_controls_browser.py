"""View controls keep native interaction, immediate disclosure and shared spacing."""
from playwright.sync_api import expect

from tests.test_v10569_narration_browser import browser


def narration_disclosure(tmp_path, local):
    with browser(tmp_path, local=local) as (_, page, _):
        page.set_default_timeout(1500)
        pending = []
        page.route('**/api/ui-state/narration-preferences',
                   lambda route: pending.append(route) if route.request.method == 'GET' else route.continue_())
        page.locator('#viewBtn').click()
        button = page.locator('#viewNarrationBtn')
        menu = page.locator('#viewNarrationMenu')
        # Clicking the label must disclose immediately, even with a slow network.
        with page.expect_request('**/api/ui-state/narration-preferences'):
            button.locator('span').first.click()
        expect(menu).to_be_visible(timeout=800)
        expect(button).to_have_attribute('aria-expanded', 'true')
        expect(page.locator('#viewNarrationWord')).to_be_disabled()
        page.wait_for_function("""()=>getComputedStyle(document.querySelector(
            '#viewNarrationBtn .view-menu-chevron')).transform==='matrix(-1, 0, 0, -1, 0, 0)'""")
        assert len(pending) == 1
        button.locator('svg').click()
        expect(menu).to_be_hidden()
        expect(button).to_have_attribute('aria-expanded', 'false')
        pending.pop().fulfill(json={'value': {'passage': True, 'word': True}})
        page.evaluate('async()=>await narrationPreferences.loading')
        expect(menu).to_be_hidden()
        expect(page.locator('#viewNarrationWord')).to_be_enabled()
        # Keyboard activation and the row's padding share the same action.
        button.press('Enter')
        expect(menu).to_be_visible()
        button.press('Space')
        expect(menu).to_be_hidden()
        button.click(position={'x': 4, 'y': 4})
        expect(menu).to_be_visible()
        assert menu.evaluate('(el)=>parseFloat(getComputedStyle(el).borderInlineStartWidth)') == 0
        word = page.locator('#viewNarrationWord')
        with page.expect_response(lambda response: '/api/ui-state/narration-preferences' in response.url
                                  and response.request.method == 'PUT') as saved:
            word.click()
        assert saved.value.ok
        expect(word).to_have_attribute('aria-checked', 'false')
        page.locator('#viewBtn').click()
        page.locator('#viewBtn').click()
        expect(menu).to_be_hidden()
        expect(button).to_have_attribute('aria-expanded', 'false')


def font_select(tmp_path, local):
    with browser(tmp_path, local=local) as (_, page, _):
        page.set_default_timeout(1500)
        for width, theme in [(1280, 'light'), (900, 'dusk'), (390, 'dark')]:
            page.set_viewport_size({'width': width, 'height': 900})
            page.evaluate('(theme)=>document.documentElement.dataset.theme=theme', theme)
            page.locator('#viewBtn').click()
            select = page.locator('#manuscriptFont')
            expect(select).to_be_visible()
            arrow = page.locator('#manuscriptFont + .view-menu-chevron')
            expect(arrow).to_be_visible()
            field, caret = select.bounding_box(), arrow.bounding_box()
            assert 10 <= field['x'] + field['width'] - caret['x'] - caret['width'] <= 14
            assert abs(field['y'] + field['height']/2 - caret['y'] - caret['height']/2) < 1
            popover = page.locator('#viewPopover').bounding_box()
            assert popover['x'] >= 0 and popover['x'] + popover['width'] <= width
            select.select_option('verdana')
            assert select.input_value() == 'verdana'
            assert page.evaluate('()=>state.manuscriptFont') == 'verdana'
            select.focus()
            select.press('c')
            assert select.input_value() == 'courier'
            assert page.evaluate('()=>state.manuscriptFont') == 'courier'
            page.locator('#viewBtn').click()
        page.locator('#viewBtn').click()
        page.emulate_media(forced_colors='active')
        expect(page.locator('#manuscriptFont + .view-menu-chevron')).to_be_hidden()
        assert page.locator('#manuscriptFont').evaluate('(el)=>getComputedStyle(el).appearance') == 'auto'


def test_local_narration_disclosure_with_slow_preferences(tmp_path):
    narration_disclosure(tmp_path, True)


def test_hosted_narration_disclosure_with_slow_preferences(tmp_path):
    narration_disclosure(tmp_path, False)


def test_local_font_select_spacing_and_native_selection(tmp_path):
    font_select(tmp_path, True)


def test_hosted_font_select_spacing_and_native_selection(tmp_path):
    font_select(tmp_path, False)
