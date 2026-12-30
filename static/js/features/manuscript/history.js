// Manuscript edit-history snapshots consumed by core/history.js.

function recordUndo(chapterIds,force=false){if(state.viewMode==='scene'&&state.scene){const key=`scene:${state.scene.id}`,time=Date.now();if(!force&&state.undoGroup.key===key&&time-state.undoGroup.at<850){state.undoGroup.at=time;return}const snapshot=localSceneSnapshot();if(!snapshot)return;historyPush('undo',{kind:'scene_edit',scene:snapshot});historyClear('redo');state.undoGroup={key,at:time};return}chapterIds=[...new Set((chapterIds||[]).filter(Boolean).map(entityId))].sort(compareEntityIds);if(!chapterIds.length)return;const key=chapterIds.join(','),time=Date.now();if(!force&&state.undoGroup.key===key&&time-state.undoGroup.at<850){state.undoGroup.at=time;return}const chapters=chapterIds.map(localChapterSnapshot).filter(Boolean);if(!chapters.length)return;historyPush('undo',{kind:'manuscript',chapters});historyClear('redo');state.undoGroup={key,at:time};}
async function currentSnapshotForIds(ids){const chapters=[];for(const id of ids){const local=localChapterSnapshot(id);if(local){chapters.push(local);continue}const data=await api(`/api/chapters/${id}`);chapters.push({id,title:data.chapter.title,blocks:data.blocks.map(b=>({id:b.id,block_type:b.block_type,semantic_style:b.semantic_style,content_html:b.content_html,text_content:b.text_content,image_path:b.image_path,image_width:b.image_width||100,image_footer:b.image_footer||'',image_description:b.image_description||'',image_row_id:b.image_row_id||'',scene_id:b.scene_id}))})}return{kind:'manuscript',chapters};}
async function currentSceneEditSnapshot(sceneId){
  if(state.viewMode==='scene'&&entityId(state.scene?.id)===entityId(sceneId)){const local=localSceneSnapshot();return{kind:'scene_edit',scene:local}}
  const data=await api(`/api/scenes/${sceneId}/manuscript`);return{kind:'scene_edit',scene:{id:sceneId,title:data.scene.title,blocks:data.blocks.map(b=>({id:b.id,chapter_id:b.chapter_id,block_type:b.block_type,semantic_style:b.semantic_style,content_html:b.content_html,text_content:b.text_content,image_path:b.image_path,image_width:b.image_width||100,image_footer:b.image_footer||'',image_description:b.image_description||'',image_row_id:b.image_row_id||'',scene_id:b.scene_id}))}}
}
async function restoreSceneEditSnapshot(snapshot){
  const chapterIds=[...new Set((snapshot.scene.blocks||[]).map(block=>entityId(block.chapter_id)).filter(Boolean))];
  const expected_revisions=Object.fromEntries(chapterIds.map(id=>[String(id),state.chapterRevisions.get(id)||'']));
  const result=await api(`/api/scenes/${snapshot.scene.id}/blocks`,{method:'PUT',body:JSON.stringify({blocks:snapshot.scene.blocks,expected_revisions})});
  for(const [cid,revision] of Object.entries(result.chapter_revisions||{}))state.chapterRevisions.set(entityId(cid),revision);
  resetDirtyState();setSaveState('Saved');await refresh(false);await selectScene(snapshot.scene.id,false)
}
// The local writer confirms identical row order, plain canonical text and
// absence of anchors. Preserve native nodes in every untouched chapter.
function restorePlainBookEdit(chapter,saved){
  if(!saved?.plain_edit||state.viewMode!=='book'||!runtimeSupports('native_filesystem')||
     state.bookmark||findIsOpen()||state.split?.type||manuscriptReviewsPanelOpen())return false;
  const id=entityId(chapter.id),book=state.bookData;
  const current=book?.chapters.find(row=>entityId(row.id)===id);
  if(!current||current.title!==chapter.title||visibleChapterTitleText(id)!==chapter.title)return false;
  const rows=book.blocks.filter(row=>entityId(row.chapter_id)===id);
  const wraps=wrapsForChapter(id);
  if(rows.length!==chapter.blocks.length||wraps.length!==rows.length)return false;
  const prose=[];
  for(const [index,block] of chapter.blocks.entries()){
    const wrap=wraps[index],text=wrap.querySelector('.manuscript-block');
    if(!text||text.childElementCount||wrap.childElementCount!==1||
       wrap.dataset.style!=='body'||wrap.dataset.sceneId||block.id!==saved.ids[index]||
       rows[index].id!==block.id||wrap.dataset.blockId!==block.id)return false;
    prose.push(text);
  }
  const active=activeManuscriptProse(),selection=getSelection();
  const caret=selection?.isCollapsed&&active?offsetIn(active,selection.anchorNode,selection.anchorOffset):null;
  for(const [index,block] of chapter.blocks.entries()){
    const text=prose[index];
    if(text.textContent!==block.text_content){
      text.textContent=block.text_content;
      if(text===active&&caret!==null)placeCaret(text,Math.min(caret,text.textContent.length));
    }
    Object.assign(rows[index],block);
  }
  current.revision=saved.revision;
  state.bookCache.clear();state.chapterCache?.delete(id);
  state.bookDOMActive=null;state.bookDOMCache=null;
  invalidateTaskCache();invalidateQuickOpenDetailIndex();
  manuscriptWordCounts.set(id,tallyManuscriptWraps(wraps));
  paintManuscriptWordCount();
  scheduleManuscriptReviewAnnotations();
  return true;
}
async function restoreEditSnapshot(snapshot){
  let restored=false;
  for(const ch of snapshot.chapters){
    const known=storageChapterById(ch.id);let revision=state.chapterRevisions.get(entityId(ch.id))||known?.revision||'';
    const titleChanged=known&&!known.is_implicit&&known.title!==ch.title;
    if(titleChanged){const titled=await api(`/api/chapters/${ch.id}/title`,{method:'PATCH',body:JSON.stringify({title:ch.title,expected_revision:revision})});revision=titled.revision||revision;state.chapterRevisions.set(entityId(ch.id),revision);known.title=ch.title}
    const saved=await api(`/api/chapters/${ch.id}/blocks`,{method:'PUT',body:JSON.stringify({blocks:ch.blocks,expected_revision:revision})});revision=saved.revision||revision;state.chapterRevisions.set(entityId(ch.id),revision);if(known)known.revision=revision;await clearCrashDraft(entityId(ch.id));
    if(!titleChanged&&snapshot.chapters.length===1)restored=restorePlainBookEdit(ch,saved);
  }
  resetDirtyState();setSaveState('Saved');
  if(!restored){await refresh(false);await reloadManuscriptView()}
}
