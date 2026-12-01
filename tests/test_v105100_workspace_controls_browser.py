from playwright.sync_api import expect

from tests.test_v10569_narration_browser import browser


def test_collection_sidebar_keyboard_selection_keeps_focus(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        page.set_default_timeout(2000)
        page.evaluate("""async()=>{
          const create=(path,name,extra={})=>api(path,{method:'POST',body:JSON.stringify({name,...extra})});
          for(const name of ['First','Second']){
            await create('/api/canvases',name+' canvas',{canvas_type:'blank'});
            const map=await create('/api/maps',name+' map');
            for(const line of ['First line','Second line'])await create(`/api/maps/${map.id}/lines`,line,{color:'#557788'});
            await create('/api/reviews',name+' review');
          }
          await refresh(false);
        }""")
        for view, rail, item, toggle, heading in [
            ('canvas', '#canvasRail', 'Second canvas', '#toggleRail', '#canvasName'),
            ('maps', '#mapRail', 'Second map', '#toggleMapRail', '#mapCurrentName'),
            ('reviews', '#reviewRail', 'Second review', '#toggleReviewRail', '#reviewCurrentName'),
        ]:
            page.locator(f'.main-tab[data-view="{view}"]').click()
            sidebar = page.locator(rail)
            button = sidebar.get_by_role('button', name=item, exact=True)
            expect(button).to_be_visible()
            page.locator(toggle).focus()
            for _ in range(16):
                if button.evaluate('(el)=>el===document.activeElement'):
                    break
                page.keyboard.press('Tab')
            expect(button).to_be_focused()
            page.keyboard.press('Enter')
            expect(button).to_have_attribute('aria-current', 'true')
            expect(button).to_be_focused()
            if view == 'canvas':
                expect(page.locator(heading)).to_have_value(item)
            else:
                expect(page.locator(heading)).to_have_text(item)
            if view == 'maps':
                map_row = sidebar.locator('.map-tree-map-wrap').filter(
                    has=page.get_by_role('button', name=item, exact=True),
                )
                line = map_row.get_by_role('button', name='Second line', exact=True)
                line.press('Space')
                expect(line).to_have_attribute('aria-current', 'true')
                expect(line).to_be_focused()
            # Compact rails still expose the full accessible name.
            page.locator(toggle).click()
            expect(button).to_be_visible()
            button.press('Space')
            expect(button).to_be_focused()


def test_workspace_menu_dismissal_and_task_accessible_state(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        page.set_default_timeout(2000)
        page.evaluate("""async()=>{
          await api('/api/canvases',{method:'POST',body:JSON.stringify({name:'Canvas menus',canvas_type:'blank'})});
          const review=await api('/api/reviews',{method:'POST',body:JSON.stringify({name:'Review filters'})});
          await api(`/api/reviews/${review.id}/start`,{method:'POST'});
          await refresh(false);
        }""")
        page.locator('.main-tab[data-view="canvas"]').click()
        expect(page.locator('#canvasName')).to_have_value('Canvas menus')
        for trigger_id, palette_id in [('addNodePanelBtn', 'canvasCardPalette'), ('addFigureBtn', 'canvasFigurePalette')]:
            button = page.locator(f'#{trigger_id}')
            palette = page.locator(f'#{palette_id}')
            button.press('Enter')
            expect(palette).to_be_visible()
            palette.get_by_role('menuitem').first.focus()
            page.keyboard.press('Escape')
            expect(palette).to_be_hidden()
            expect(button).to_have_attribute('aria-expanded', 'false')
            expect(button).to_be_focused()

        page.locator('.main-tab[data-view="reviews"]').click()
        participant = page.locator('[data-review-feedback-filter-button="participant"]')
        status = page.locator('[data-review-feedback-filter-button="status"]')
        menu = page.locator('#contextMenu')
        participant.click()
        expect(menu).to_be_visible()
        participant.locator('svg').click()
        expect(menu).to_be_hidden()
        expect(participant).to_have_attribute('aria-expanded', 'false')
        participant.press('Enter')
        status.click()
        expect(participant).to_have_attribute('aria-expanded', 'false')
        expect(status).to_have_attribute('aria-expanded', 'true')
        status.press('Space')
        expect(menu).to_be_hidden()
        expect(status).to_have_attribute('aria-expanded', 'false')

        page.locator('.main-tab[data-view="tasks"]').click()
        later = page.get_by_role('button', name='Later', exact=True)
        expect(page.get_by_role('button', name='Open', exact=True, pressed=True)).to_be_visible()
        with page.expect_response(lambda response: '/api/ui-state/task-filter' in response.url and response.request.method == 'PUT'):
            later.press('Enter')
        expect(later).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('[data-task-filter][aria-pressed="true"]')).to_have_count(1)
        page.reload(wait_until='domcontentloaded')
        expect(later).to_have_attribute('aria-pressed', 'true')
        page.locator('#newTaskBtn').click()
        for label, control in [('Name', 'taskName'), ('Description', 'taskDescription'), ('Status', 'taskStatus')]:
            expect(page.locator('#modal').get_by_label(label, exact=True)).to_have_attribute('id', control)
