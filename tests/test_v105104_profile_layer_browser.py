"""The profile menu stays usable where it overlaps Manuscript Find."""

from playwright.sync_api import expect

from tests.test_v10569_narration_browser import browser


def test_profile_menu_takes_pointer_priority_over_find(tmp_path):
    with browser(tmp_path, local=True, page_options={'viewport': {'width': 850, 'height': 760}}) as (_base, page, _pid):
        avatar = page.locator('#userAvatarButton')
        profile = page.locator('#userProfilePopover')
        find = page.locator('#findPopover')

        page.keyboard.press('Control+f')
        expect(find).to_be_visible()
        avatar.click()
        expect(profile).to_be_visible()

        hit = profile.evaluate("""menu => {
            const a = menu.getBoundingClientRect();
            const b = document.querySelector('#findPopover').getBoundingClientRect();
            const left = Math.max(a.left, b.left), right = Math.min(a.right, b.right);
            const top = Math.max(a.top, b.top), bottom = Math.min(a.bottom, b.bottom);
            return {
                overlaps: left < right && top < bottom,
                menuReceivesPointer: menu.contains(document.elementFromPoint(
                    (left + right) / 2, (top + bottom) / 2
                ))
            };
        }""")
        assert hit == {'overlaps': True, 'menuReceivesPointer': True}

        avatar.click()
        expect(profile).to_be_hidden()
        expect(find).to_be_visible()
        page.locator('#findClose').click()
        expect(find).to_be_hidden()
