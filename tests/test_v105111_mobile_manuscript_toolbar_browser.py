"""Check the primary Manuscript toolbar across phone and desktop breakpoints."""
from playwright.sync_api import expect

from tests.test_v10569_narration_browser import browser


def _check_toolbar(tmp_path, *, local):
    options = {'viewport': {'width': 640, 'height': 800}, 'is_mobile': True, 'has_touch': True}
    with browser(tmp_path, local=local, page_options=options) as (_, page, _):
        title = page.locator('#activeDocumentTitle')
        view = page.locator('#viewBtn')
        tools = page.locator('#phoneManuscriptToolsBtn')
        tools_menu = page.get_by_role('menu', name='Manuscript tools', exact=True)
        for width in (640, 500, 430, 390, 375, 346, 320):
            page.set_viewport_size({'width': width, 'height': 800})
            for text in ('Draft', 'The Voyage of the Hispaniola ' * 6):
                title.evaluate('(el, text) => el.textContent = text', text)
                right = tools.bounding_box()
                left = view.bounding_box()
                assert abs(width - right['x'] - right['width'] - 6) <= 1, (width, right)
                assert abs(right['x'] - left['x'] - left['width'] - 4) <= 1, (left, right)
                assert right['width'] >= 40 and right['height'] >= 36
                assert left['width'] >= 40 and left['height'] >= 36
            assert title.evaluate("""el => el.clientWidth > 0 && el.scrollWidth > el.clientWidth
                && getComputedStyle(el).textOverflow === 'ellipsis'""")
            for trigger, menu in ((view, page.locator('#viewPopover')), (tools, tools_menu)):
                trigger.tap()
                expect(menu).to_be_visible()
                expect(trigger).to_have_attribute('aria-expanded', 'true')
                box = menu.bounding_box()
                assert 0 <= box['x'] <= width - box['width'] + 1, (width, box)
                assert 0 <= box['y'] <= 801 - box['height'], (width, box)
                page.keyboard.press('Escape')
                expect(menu).to_be_hidden()

        page.set_viewport_size({'width': 641, 'height': 800})
        expect(tools).to_be_hidden()
        expect(page.locator('#manuscriptPrimaryPane .toolbar-title-group')).to_have_css('max-width', '180px')
        page.set_viewport_size({'width': 1200, 'height': 800})
        expect(page.locator('#commentsBtn')).to_be_visible()


def test_hosted_mobile_manuscript_toolbar_chromium(tmp_path):
    _check_toolbar(tmp_path, local=False)


def test_local_mobile_manuscript_toolbar_chromium(tmp_path):
    _check_toolbar(tmp_path, local=True)
