// -------------------- crash journal --------------------
const CRASH_DB='breadmaker-crash-journal-v1',CRASH_STORE='drafts';
const crashJournalWriter=crypto.randomUUID();
let crashJournalWrites=Promise.resolve();
const crashJournalAcknowledged=new Map();
function queueCrashJournalWrite(operation){
  const result=crashJournalWrites.then(operation);
  crashJournalWrites=result.catch(error=>console.warn('Crash journal unavailable',error));
  return result;
}
function crashDb(){return new Promise((resolve,reject)=>{const req=indexedDB.open(CRASH_DB,1);req.onupgradeneeded=()=>{if(!req.result.objectStoreNames.contains(CRASH_STORE))req.result.createObjectStore(CRASH_STORE,{keyPath:'key'})};req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error)})}
async function writeCrashJournalEntry(entry){try{const db=await crashDb();await new Promise((resolve,reject)=>{const tx=db.transaction(CRASH_STORE,'readwrite');tx.objectStore(CRASH_STORE).put(entry);tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error)});db.close()}catch(error){console.warn('Crash journal unavailable',error)}}
async function deleteCrashJournalEntry(key){try{const db=await crashDb();await new Promise((resolve,reject)=>{const tx=db.transaction(CRASH_STORE,'readwrite');tx.objectStore(CRASH_STORE).delete(key);tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error)});db.close()}catch{}}
function crashJournalPut(entry){
  if(entry.writer===crashJournalWriter&&entry.generation<=(crashJournalAcknowledged.get(entry.key)||0))return Promise.resolve();
  return queueCrashJournalWrite(()=>writeCrashJournalEntry(entry));
}
function crashJournalDelete(key){return queueCrashJournalWrite(()=>deleteCrashJournalEntry(key))}
function acknowledgeCrashDraft(chapterId,generation,{rebase=true}={}){
  const key=`${currentUserIdentity()}:${currentProjectIdentity()}:${chapterId}`;
  crashJournalAcknowledged.set(key,Math.max(generation,crashJournalAcknowledged.get(key)||0));
  const newer=(state.chapterDirtyGeneration.get(entityId(chapterId))||0)>generation;
  // Capture newer edits immediately, even before their debounce has fired.
  if(newer&&rebase){
    const entry=crashDraftEntry(chapterId);
    if(entry)return crashJournalPut(entry);
  }
  return queueCrashJournalWrite(async()=>{
    const db=await crashDb();
    try{
      await new Promise((resolve,reject)=>{
        const tx=db.transaction(CRASH_STORE,'readwrite'), store=tx.objectStore(CRASH_STORE);
        const request=store.get(key);
        request.onsuccess=()=>{
          const entry=request.result;
          if(entry?.writer===crashJournalWriter&&entry.generation<=generation)store.delete(key);
        };
        tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error);
      });
    }finally{db.close()}
  }).catch(error=>console.warn('Crash journal acknowledgement unavailable',error));
}
async function crashJournalForProject(projectId){try{const userId=currentUserIdentity();const db=await crashDb(),rows=await new Promise((resolve,reject)=>{const tx=db.transaction(CRASH_STORE,'readonly'),req=tx.objectStore(CRASH_STORE).getAll();req.onsuccess=()=>resolve(req.result||[]);req.onerror=()=>reject(req.error)});db.close();return rows.filter(x=>String(x.project_id)===String(projectId)&&String(x.user_id||'')===String(userId))}catch{return[]}}
function currentProjectIdentity(){return state.workspace?.active_project_id||state.workspace?.projects?.find(p=>p.id===state.workspace?.active_project_id)?.id||''}
function currentUserIdentity(){return state.profile?.id||state.profile?.user_id||''}
function projectScopedUrl(url){const raw=String(url||'');const pid=currentProjectIdentity(),uid=runtimeSupports('account_sessions')?'':currentUserIdentity();if(!raw.startsWith('/api/')||(!pid&&!uid))return raw;const params=[];if(pid)params.push(`project_id=${encodeURIComponent(pid)}`);if(uid)params.push(`user_id=${encodeURIComponent(uid)}`);const join=raw.includes('?')?'&':'?';return `${raw}${join}${params.join('&')}`}
function projectScopedHeaders(extra={}){const pid=currentProjectIdentity(),uid=runtimeSupports('account_sessions')?'':currentUserIdentity();return{...(pid?{'X-Breadmaker-Project':pid}:{}),...(uid?{'X-Breadmaker-User':uid}:{}),...extra}}
function projectAssetDisplayUrl(path){const raw=String(path||'');if(raw.startsWith('/api/assets/'))return projectScopedUrl(raw);if(raw.startsWith('/api/portable-review/assets/'))return raw;if(/^\/api\/history\/v2\/revisions\/[^/?#]+\/assets\/[^?#]+$/.test(raw))return projectScopedUrl(raw);return ''}
function crashDraftEntry(chapterId){const {blocks}=chapterRowsForStorage(chapterId);if(!blocks.length)return null;const ch=storageChapterById(chapterId),userId=currentUserIdentity(),projectId=currentProjectIdentity();return{key:`${userId}:${projectId}:${chapterId}`,user_id:userId,project_id:projectId,chapter_id:entityId(chapterId),chapter_title:visibleChapterTitleText(chapterId),writer:crashJournalWriter,generation:state.chapterDirtyGeneration.get(entityId(chapterId))||state.editGeneration,base_revision:state.chapterRevisions.get(entityId(chapterId))||ch?.revision||'',blocks,saved_at:new Date().toISOString()}}
function scheduleCrashJournal(){clearTimeout(state.crashJournalTimer);state.crashJournalTimer=setTimeout(()=>{for(const id of state.dirtyChapters){const entry=crashDraftEntry(entityId(id));if(entry)crashJournalPut(entry)}},50)}
async function clearCrashDraft(chapterId){await crashJournalDelete(`${currentUserIdentity()}:${currentProjectIdentity()}:${chapterId}`)}
async function ensureEditBaseline(){if(state.editBaselineReady)return;if(!state.editBaselinePromise)state.editBaselinePromise=api('/api/history/edit-baseline',{method:'POST'}).then(()=>{state.editBaselineReady=true}).catch(error=>{state.editBaselinePromise=null;throw error});return state.editBaselinePromise}
function draftPlainText(blocks){return(blocks||[]).map(b=>b.text_content||'').join('\n\n')}
async function ensureChapterRevision(chapterId){chapterId=entityId(chapterId);const known=state.chapterRevisions.get(chapterId)||state.chapters.find(ch=>entityId(ch.id)===chapterId)?.revision||'';if(known)return known;const data=await api(`/api/chapters/${chapterId}`);const revision=data?.revision||data?.chapter?.revision||'';if(revision){state.chapterRevisions.set(chapterId,revision);const ch=state.chapters.find(row=>entityId(row.id)===chapterId);if(ch)ch.revision=revision}return revision}
async function recoverCrashDraft(draft){const ch=state.chapters.find(x=>entityId(x.id)===entityId(draft.chapter_id));if(!ch)return;const current=await ensureChapterRevision(entityId(draft.chapter_id));if(current!==draft.base_revision){showModal(i18nText('recovery.draft_conflict_title'),`<p>${escapeHtml(i18nText('recovery.draft_conflict_body',{chapter:ch.title}))}</p><textarea class="recovery-draft-copy" rows="12" readonly>${escapeHtml(draftPlainText(draft.blocks))}</textarea>`,`<button id="draftConflictClose">${escapeHtml(i18nText('ui.close'))}</button><button id="draftConflictDiscard" class="danger">${escapeHtml(i18nText('recovery.discard_draft'))}</button>`);$('#draftConflictClose').onclick=()=>closeModal();$('#draftConflictDiscard').onclick=async()=>{await crashJournalDelete(draft.key);closeModal()};return}
  try{let revision=current;if(draft.chapter_title&&draft.chapter_title!==ch.title){const titled=await api(`/api/chapters/${draft.chapter_id}/title`,{method:'PATCH',body:JSON.stringify({title:draft.chapter_title,expected_revision:revision})});revision=titled.revision||revision}await api(`/api/chapters/${draft.chapter_id}/blocks`,{method:'PUT',body:JSON.stringify({blocks:draft.blocks,expected_revision:revision})});await crashJournalDelete(draft.key);await refresh(false);state.activeDocumentId=entityId(ch.tab_id);await openWholeBook(false,false,{force:true});scrollBookChapter(entityId(draft.chapter_id));dismissModalTree();toast(i18nText('recovery.draft_restored'))}catch(error){toast(error.message||i18nText('recovery.draft_restore_failed'),5000)}}
async function checkCrashJournal(bootDrafts=null){const pid=currentProjectIdentity();if(!pid)return;const drafts=bootDrafts??await crashJournalForProject(pid);if(!drafts.length)return;const valid=drafts.filter(d=>state.chapters.some(ch=>entityId(ch.id)===entityId(d.chapter_id)));if(!valid.length)return;await Promise.all([...new Set(valid.map(d=>entityId(d.chapter_id)))].map(ensureChapterRevision));const body=`<p>${escapeHtml(i18nText('recovery.drafts_found'))}</p><div class="recovery-draft-list">${valid.map(d=>{const ch=state.chapters.find(x=>entityId(x.id)===entityId(d.chapter_id));const safe=(state.chapterRevisions.get(entityId(d.chapter_id))||ch?.revision||'')===d.base_revision;return `<div class="recovery-draft-row"><div><b>${escapeHtml(ch?.title||d.chapter_title||'')}</b><small>${escapeHtml(i18nDateTime(d.saved_at))} · ${escapeHtml(safe?i18nText('recovery.safe_to_restore'):i18nText('recovery.newer_copy_exists'))}</small></div><button type="button" class="soft-button" data-draft-recover="${d.chapter_id}">${escapeHtml(safe?i18nText('recovery.restore_draft'):i18nText('recovery.compare_draft'))}</button></div>`}).join('')}</div>`;showModal(i18nText('recovery.drafts_title'),body,`<button id="draftsClose">${escapeHtml(i18nText('ui.close'))}</button>`);$('#draftsClose').onclick=()=>closeModal();$$('[data-draft-recover]').forEach(button=>button.onclick=()=>{const draft=valid.find(d=>entityId(d.chapter_id)===entityId(button.dataset.draftRecover));if(draft)recoverCrashDraft(draft)})}

