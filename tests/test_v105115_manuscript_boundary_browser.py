import pytest
from tests.test_v10569_narration_browser import browser


@pytest.mark.parametrize('local', [True, False])
def test_visual_boundaries_and_native_navigation(tmp_path, local):
    with browser(tmp_path, local=local, page_options={'viewport': {'width': 950, 'height': 800}}) as (_, page, _):
        block = page.locator('.manuscript-block').first
        text = 'A winding road across the moor. ' * 18
        block.fill(text)
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        before = page.evaluate('()=>({html:document.querySelector(".manuscript-block").innerHTML,dirty:state.dirty})')
        positions = block.evaluate("""el=>{
          const node=el.firstChild, coords=[];
          for(let i=0;i<=node.length;i++){const r=document.createRange();r.setStart(node,i);r.collapse(true);coords.push(r.getBoundingClientRect().top)}
          const first=coords[0],last=coords.at(-1);
          return {first:coords.findIndex((v,i)=>v===first&&i>3),
            last:coords.findIndex((v,i)=>v===last&&i<node.length-3),
            middle:coords.findIndex(v=>v>first&&v<last),length:node.length};
        }""")
        assert positions['middle'] > 0 and positions['last'] > positions['middle']
        def move(offset, key):
            block.evaluate('(el,n)=>placeCaret(el,n)', offset)
            page.keyboard.press(key)
            return block.evaluate('el=>offsetIn(el,getSelection().anchorNode,getSelection().anchorOffset)')
        assert move(positions['first'], 'ArrowUp') == 0
        assert move(positions['last'], 'ArrowDown') == positions['length']
        assert 0 < move(positions['middle'], 'ArrowUp') < positions['middle']
        assert positions['middle'] < move(positions['middle'], 'ArrowDown') < positions['length']
        block.evaluate('(el,n)=>placeCaret(el,n)', positions['last'])
        page.keyboard.press('Shift+ArrowDown')
        assert page.evaluate('()=>!getSelection().isCollapsed')
        assert page.evaluate('()=>({html:document.querySelector(".manuscript-block").innerHTML,dirty:state.dirty})') == before
        block.fill('One short line.')
        page.wait_for_function('()=>!state.dirty&&!state.saveInFlight')
        before = block.inner_html()
        assert move(5, 'ArrowUp') == 0
        assert move(5, 'ArrowDown') == len('One short line.')
        assert block.inner_html() == before
        assert not page.evaluate('()=>state.dirty')


def test_boundary_uses_visible_view_not_each_paragraph(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        result = page.evaluate("""()=>{
            const first=document.querySelector('.manuscript-block');
            const wrap=first.closest('.manuscript-block-wrap'), copy=wrap.cloneNode(true);
            first.textContent='First paragraph.';
            copy.querySelector('.manuscript-block').textContent='Last paragraph.';
            wrap.after(copy);
            const second=copy.querySelector('.manuscript-block');
            placeCaret(first,3);
            const down=new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true,cancelable:true});
            first.dispatchEvent(down);
            placeCaret(second,4);
            const up=new KeyboardEvent('keydown',{key:'ArrowUp',bubbles:true,cancelable:true});
            second.dispatchEvent(up);
            copy.remove();
            return [down.defaultPrevented,up.defaultPrevented];
        }""")
        assert result == [False, False]


def test_interior_arrow_and_delete_do_not_measure_the_whole_book(tmp_path):
    with browser(tmp_path, local=True) as (_, page, _):
        result = page.evaluate("""()=>{
            const editor=document.querySelector('#editor'),first=editor.querySelector('.manuscript-block-wrap');
            const fragment=document.createDocumentFragment();
            for(let i=0;i<500;i++){
                const copy=first.cloneNode(true);
                copy.dataset.blockId='tmp_performance_'+i;
                fragment.appendChild(copy);
            }
            editor.appendChild(fragment);
            const target=editor.querySelectorAll('.manuscript-block')[250];
            placeCaret(target,3);
            const original=Element.prototype.getClientRects;
            let reads=0;
            Element.prototype.getClientRects=function(){reads++;return original.call(this)};
            try{
                const deleting=emptyManuscriptDelete(),event=new KeyboardEvent('keydown',{key:'ArrowDown',cancelable:true});
                const atBoundary=stopCaretAtManuscriptBoundary(event,target);
                return {reads,deleting,atBoundary,dirty:state.dirty};
            }finally{Element.prototype.getClientRects=original}
        }""")
        assert result == {'reads': 1, 'deleting': False, 'atBoundary': False, 'dirty': False}
