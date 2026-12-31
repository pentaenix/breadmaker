from playwright.sync_api import expect
from tests.test_v10569_narration_browser import browser


def test_selection_and_narration_visit_only_the_selected_paragraphs(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        result = page.evaluate("""()=>{
            const editor=document.querySelector('#editor'), original=[...editor.childNodes];
            const make=(id,html)=>makeBlockWrap({id,content_html:html,block_type:'paragraph'},state.bookData.chapters[0].id);
            const first=make('first','Alpha <strong>bold</strong> tail'), last=make('last','Omega finish');
            const prose=first.querySelector('.manuscript-block'), tail=last.querySelector('.manuscript-block');
            const heading=document.createElement('div');heading.className='book-chapter-heading';heading.textContent='Chapter';
            const imageRow=document.createElement('div');imageRow.className='manuscript-image-row';
            const image=document.createElement('div');image.className='manuscript-block-wrap manuscript-image-wrap';imageRow.append(image);
            const fragment=document.createDocumentFragment();
            for(let i=0;i<4000;i++)fragment.append(make('synthetic_'+i,'Synthetic paragraph'));
            fragment.append(first,heading,imageRow,last);
            for(let i=4000;i<8000;i++)fragment.append(make('synthetic_'+i,'Synthetic paragraph'));
            editor.replaceChildren(fragment);
            const originalIntersects=Range.prototype.intersectsNode;
            let probes=0;
            Range.prototype.intersectsNode=function(node){probes++;return originalIntersects.call(this,node)};
            try{
                const selection=getSelection(), bold=prose.querySelector('strong').firstChild;
                selection.setBaseAndExtent(bold,3,bold,1);
                const summary=items=>items.map(item=>[item.block_id,item.start_offset,item.end_offset,item.selected_text]);
                const inline=summary(selectionItems()), inlineProbes=probes;
                probes=0;captureNarrationSelection();
                const narrated=narration.selection.map(source=>[source.block_id,source.start,source.end,source.text]);
                const narrationProbes=probes;
                probes=0;selection.setBaseAndExtent(tail.firstChild,5,prose.firstChild,6);
                const across=summary(selectionItems()), acrossProbes=probes;
                // Element offsets at the editor boundary can be produced by native Select All.
                const range=document.createRange(), offset=[...editor.childNodes].indexOf(first);
                range.setStart(editor,offset);range.setEnd(editor,offset+1);
                const elementRange=summary(selectionItems(range));
                const headingRange=document.createRange();headingRange.selectNodeContents(heading);
                return {inline,inlineProbes,narrated,narrationProbes,across,acrossProbes,elementRange,
                    headingItems:selectionItems(headingRange).length,dirty:state.dirty};
            }finally{
                Range.prototype.intersectsNode=originalIntersects;
                getSelection().removeAllRanges();editor.replaceChildren(...original);
            }
        }""")
        assert result['inline'] == result['narrated'] == [['first', 7, 9, 'ol']]
        assert result['across'] == [['first', 6, 15, 'bold tail'], ['last', 0, 5, 'Omega']]
        assert result['elementRange'] == [['first', 0, 15, 'Alpha bold tail']]
        assert result['headingItems'] == 0 and not result['dirty']
        assert max(result['inlineProbes'], result['narrationProbes'], result['acrossProbes']) < 10


def test_selected_text_replacement_and_undo_persist(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        # The fixture's initial write must be outside the undo group under test.
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
        block=page.locator('.manuscript-block').first
        original=block.inner_text()
        block.click()
        block.evaluate("""el=>{
            const text=el.firstChild;
            getSelection().setBaseAndExtent(text,9,text,0);
        }""")
        page.keyboard.insert_text('Updated')
        expected='Updated'+original[9:]
        expect(block).to_have_text(expected)
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        page.evaluate("()=>requestHistory('undo','button')")
        expect(block).to_have_text(original)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
        expect(block).to_have_text(original)
