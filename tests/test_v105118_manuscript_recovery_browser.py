from playwright.sync_api import expect
from tests.test_v10569_narration_browser import browser


def test_acknowledging_a_preserves_ab_on_reopen(tmp_path):
    with browser(tmp_path, local=True) as (base, page, pid):
        assert page.evaluate('()=>state.viewMode') == 'book'
        block=page.locator('.manuscript-block').first
        held=[]
        def intercept(route):
            if route.request.method=='PUT':
                held.append(route)
            else:
                route.continue_()
        page.route('**/api/chapters/*/blocks',intercept)
        block.fill('A')
        page.evaluate('()=>{clearTimeout(state.saveTimer);flushSave().catch(()=>{})}')
        page.wait_for_function('()=>!!state.saveInFlight')
        for _ in range(100):
            if held:break
            page.wait_for_timeout(30)
        assert held
        block.fill('AB')
        page.wait_for_function('''async()=> (await crashJournalForProject(currentProjectIdentity())).some(d=>draftPlainText(d.blocks)==='AB')''')
        response=held[0].fetch()
        assert response.ok
        held[0].fulfill(response=response)
        page.wait_for_function('''async()=> (await crashJournalForProject(currentProjectIdentity())).some(d=>draftPlainText(d.blocks)==='AB'&&d.base_revision===state.chapterRevisions.get(d.chapter_id))''')
        for _ in range(100):
            if len(held)>=2:break
            page.wait_for_timeout(30)
        assert len(held)>=2
        # Exit while AB is waiting on the network. Reject the pending request
        # without allowing it to reach storage.
        held[1].abort()
        page.unroute('**/api/chapters/*/blocks')
        page.wait_for_function('()=>!state.saveInFlight')
        page.evaluate('()=>clearTimeout(state.saveTimer)')
        page.on('dialog',lambda dialog:dialog.accept())
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
        expect(page.locator('[data-draft-recover]')).to_be_visible()
        expect(page.locator('[data-draft-recover]')).to_be_focused()
        page.keyboard.press('Enter')
        expect(block).to_have_text('AB')
        page.wait_for_function('''async()=>!(await crashJournalForProject(currentProjectIdentity())).length''')
        block.fill('ABC')
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        page.wait_for_function('''async()=>!(await crashJournalForProject(currentProjectIdentity())).length''')
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
        expect(block).to_have_text('ABC')
