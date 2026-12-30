"""Large-book tests use actual local chapter writes and a disposable home."""

from playwright.sync_api import expect

from tests.test_v10569_narration_browser import browser


def open_long_chapter(page):
    page.evaluate("""async()=>{
        const chapter=state.bookData.chapters[0];
        const blocks=Array.from({length:1080},(_,index)=>{
            const text='Paragraph '+index;
            return {content_html:text,text_content:text};
        });
        await api('/api/chapters/'+chapter.id+'/blocks',{method:'PUT',body:JSON.stringify({
            blocks,expected_revision:state.chapterRevisions.get(chapter.id)
        })});
    }""")
    page.reload(wait_until='domcontentloaded')
    page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
    assert page.locator('.manuscript-paragraph-group').count() > 1
    return page.locator('#editor .manuscript-block')


def test_group_boundary_edits_and_offscreen_selection(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        blocks = open_long_chapter(page)
        assert page.evaluate("""()=>{
            const prose=document.querySelectorAll('#editor .manuscript-block');
            const range=document.createRange();
            range.setStart(prose[799].firstChild,10);
            range.setEnd(prose[801].firstChild,9);
            return selectionItems(range).map(item=>item.selected_text);
        }""") == ['799', 'Paragraph 800', 'Paragraph']
        blocks.nth(80).click()
        blocks.nth(80).evaluate("el=>placeCaret(el,0)")
        page.keyboard.press('Backspace')
        expect(blocks).to_have_count(1079)
        expect(blocks.nth(79)).to_have_text('Paragraph 79Paragraph 80')
        page.keyboard.press('Enter')
        expect(blocks).to_have_count(1080)
        expect(blocks.nth(80)).to_have_text('Paragraph 80')
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        page.reload(wait_until='domcontentloaded')
        expect(blocks).to_have_count(1080)
        expect(blocks.nth(79)).to_have_text('Paragraph 79')
        expect(blocks.nth(80)).to_have_text('Paragraph 80')


def test_cached_drafts_and_plain_undo_redo(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        blocks = open_long_chapter(page)
        page.evaluate("()=>{window.unaffected=document.querySelector('#editor .manuscript-block')}")
        blocks.nth(800).click()
        blocks.nth(800).evaluate("el=>placeCaret(el,13)")
        page.keyboard.insert_text(' edited')
        page.wait_for_function("""async()=>{
            const drafts=await crashJournalForProject(currentProjectIdentity());
            return drafts.some(d=>d.blocks[800].text_content==='Paragraph 800 edited');
        }""")
        page.keyboard.insert_text(' again')
        page.wait_for_function("""async()=>{
            const drafts=await crashJournalForProject(currentProjectIdentity());
            return drafts.some(d=>d.blocks[800].text_content==='Paragraph 800 edited again');
        }""")
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        page.evaluate("()=>requestHistory('undo','button')")
        expect(blocks.nth(800)).to_have_text('Paragraph 800')
        assert page.evaluate('()=>unaffected.isConnected')
        page.evaluate("()=>requestHistory('redo','button')")
        expect(blocks.nth(800)).to_have_text('Paragraph 800 edited again')
        assert page.evaluate("async()=>!(await crashJournalForProject(currentProjectIdentity())).length")
        page.reload(wait_until='domcontentloaded')
        expect(blocks.nth(800)).to_have_text('Paragraph 800 edited again')
        expect(blocks).to_have_count(1080)


def test_forward_delete_and_cross_group_replace_survive_reopen(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        blocks = open_long_chapter(page)
        blocks.nth(79).click()
        blocks.nth(79).evaluate("el=>placeCaret(el,el.textContent.length)")
        page.keyboard.press('Delete')
        expect(blocks).to_have_count(1079)
        expect(blocks.nth(79)).to_have_text('Paragraph 79Paragraph 80')
        expect(blocks.nth(80)).to_have_text('Paragraph 81')
        blocks.nth(158).click()
        page.evaluate('''()=>{
            const all=document.querySelectorAll('#editor .manuscript-block');
            getSelection().setBaseAndExtent(all[158].firstChild,9,all[161].firstChild,9);
        }''')
        page.keyboard.insert_text(' changed')
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        page.reload(wait_until='domcontentloaded')
        expect(blocks).to_have_count(1076)
        expect(blocks.nth(79)).to_have_text('Paragraph 79Paragraph 80')
        expect(blocks.nth(158)).to_have_text('Paragraph changed 162')
        expect(blocks.nth(159)).to_have_text('Paragraph 163')
        expect(blocks.last).to_have_text('Paragraph 1079')
