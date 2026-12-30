"""Production delivery, cross-tab activation and lossless reading contracts."""
from tests.test_v10548_browser import hosted_browser


def test_cold_shell_and_activation_use_one_workspace_read(tmp_path):
    with hosted_browser(tmp_path) as (base, page):
        def create():
            result = page.request.post(base + '/api/projects', headers={'Origin':base},
                                       data={'name':'Disposable startup test'})
            assert result.ok
            return result.json()['project']['id']

        first, second = create(), create()
        assert first != second
        requests = []
        page.on('request', lambda r: requests.append(r.url))
        page.goto(base + '/p/' + first, wait_until='domcontentloaded')
        page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
        assert page.evaluate('()=>currentProjectIdentity()') == first
        assert page.evaluate('()=>state.workspace.active_project_id') == first
        assert requests.count(base + '/api/workspace') == 1
        assert sum('/static/editor-startup.js?' in url for url in requests) == 1
        assert sum('/static/editor-startup.css?' in url for url in requests) == 1
        assert len([url for url in requests if '/static/' in url]) < 20
        assert page.locator('#editor .manuscript-block').first.is_editable()


def test_compressed_manuscript_preserves_paragraphs_and_revisions(tmp_path):
    with hosted_browser(tmp_path) as (base, page):
        project = page.request.post(base + '/api/projects', data={'name':'Disposable prose'},
                                    headers={'Origin':base}).json()['project']['id']
        page.goto(base + '/p/' + project, wait_until='domcontentloaded')
        page.wait_for_function('()=>document.documentElement.dataset.breadmakerBootReady==="true"')
        result = page.evaluate("""async()=>{
          const ch=state.chapters[0];
          const blocks=Array.from({length:32},(_,i)=>({text_content:'Words '+i,content_html:'Words '+i}));
          blocks[2]={text_content:'Bold',content_html:'<strong>Bold</strong>'};
          blocks[3]={text_content:'A & B',content_html:'A &amp; B'};
          await api('/api/chapters/'+ch.id+'/blocks',{method:'PUT',body:JSON.stringify({
            blocks,expected_revision:state.chapterRevisions.get(ch.id)
          })});
          const results=[];
          for(const url of ['/api/chapters/'+ch.id,'/api/book?tab_id='+ch.tab_id]){
            const original=await api(url,{headers:{'X-Breadmaker-Client':''}});
            const raw=await api(url,{rawResponse:true});
            const current=await raw.json();
            results.push({original,current,encoding:raw.headers.get('content-encoding'),
                          private:raw.headers.get('cache-control').includes('no-store'),
                          smaller:Number(raw.headers.get('content-length'))<JSON.stringify(original).length});
          }
          return results;
        }""")
        for read in result:
            assert read['encoding'] == 'gzip' and read['smaller'] and read['private']
            assert read['original'] == read['current']


def test_editor_and_catalog_compression_preserves_no_store_and_content(tmp_path):
    with hosted_browser(tmp_path) as (base, page):
        catalogs = page.request.get(base + '/api/locales').json()['locales']
        assert len(catalogs) >= 7
        for path in ['/'] + ['/locales/' + item['code'] + '.json' for item in catalogs]:
            compressed = page.request.get(base + path, headers={'Accept-Encoding': 'gzip'})
            identity = page.request.get(base + path, headers={'Accept-Encoding': 'gzip;q=0, identity'})
            assert compressed.ok and identity.ok
            assert compressed.headers['content-encoding'] == 'gzip'
            assert 'content-encoding' not in identity.headers
            assert 'no-store' in compressed.headers['cache-control']
            assert 'no-store' in identity.headers['cache-control']
            assert compressed.body() == identity.body()
            assert int(compressed.headers['content-length']) < len(identity.body())
