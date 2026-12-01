// -------------------- tasks --------------------
async function manuscriptLinkDraftFromSelection(items){
  await ensureSavedSelection(items);const first=items[0],last=items.at(-1);
  return {chapter_id:first?.chapter_id||null,start_block_id:first?.block_id||null,end_block_id:last?.block_id||first?.block_id||null,start_offset:first?.start_offset||0,end_offset:last?.end_offset||0,excerpt:items.map(item=>item.selected_text).filter(Boolean).join(' … ').slice(0,1200)};
}
async function taskFromSelection(items){const manuscriptLink=await manuscriptLinkDraftFromSelection(items);if(!manuscriptLink.start_block_id)return toast('Selected manuscript text could not be linked.');return openTaskDetails(null,{manuscriptLink})}
async function taskFromChapter(chapterId){const chapter=visibleChapterById(entityId(chapterId));if(!chapter)return toast('Chapter no longer exists.');return openTaskDetails(null,{entityLink:{type:'chapter',id:String(chapter.id),label:chapter.title||'Chapter',chapter_id:entityId(chapter.id)}})}
function taskCreateStatusForFilter(filter=state.taskFilter){return filter==='later'?'later':'open'}
let taskDescriptionHoverTimer=null,taskDescriptionHoverSourceId=null;
function hideTaskDescriptionHover(){
  clearTimeout(taskDescriptionHoverTimer);taskDescriptionHoverTimer=null;taskDescriptionHoverSourceId=null;
  document.querySelector('#taskDescriptionHover')?.remove();
}
function positionTaskDescriptionHover(card,row){
  const rect=row.getBoundingClientRect(),gap=7,edge=8;
  card.style.visibility='hidden';document.body.appendChild(card);
  const width=card.offsetWidth,height=card.offsetHeight;
  let left=Math.max(edge,Math.min(window.innerWidth-width-edge,rect.left));
  let top=rect.bottom+gap;
  if(top+height>window.innerHeight-edge)top=rect.top-height-gap;
  top=Math.max(edge,Math.min(window.innerHeight-height-edge,top));
  card.style.left=`${Math.round(left)}px`;card.style.top=`${Math.round(top)}px`;card.style.visibility='visible';
}
function queueTaskDescriptionHover(task,row){
  hideTaskDescriptionHover();const description=String(task?.description||'').trim();if(!description)return;
  const id=entityId(task.id);taskDescriptionHoverSourceId=id;
  taskDescriptionHoverTimer=setTimeout(()=>{
    if(taskDescriptionHoverSourceId!==id||!row.isConnected||!row.matches(':hover'))return;
    const card=document.createElement('div');card.id='taskDescriptionHover';card.className='task-description-hover-card';card.setAttribute('role','tooltip');
    card.innerHTML=escapeHtml(description).replace(/\n/g,'<br>');positionTaskDescriptionHover(card,row);
  },300);
}
let taskListRenderEpoch=0;
const pendingTaskStatuses=new Map();
function taskStatusKey(id){return `${currentProjectIdentity()}|${id}`}
let taskCacheEpoch=0,taskRead=null;
function invalidateTaskCache(){state.taskCache=null;taskCacheEpoch++;taskRead=null}
async function getTasks({force=false}={}){
  if(force)invalidateTaskCache();
  if(Array.isArray(state.taskCache))return state.taskCache;
  const projectId=currentProjectIdentity(),epoch=taskCacheEpoch;
  if(taskRead&&taskRead.projectId===projectId&&taskRead.epoch===epoch)return taskRead.promise;
  // Workspace entry and structural Undo can request the same list together.
  // Share only the current read; never let a pre-mutation response refill cache.
  const pending={projectId,epoch,promise:null};
  pending.promise=(async()=>{
    const tasks=await apiList('/api/tasks','tasks');
    if(currentProjectIdentity()===projectId&&taskCacheEpoch===epoch)state.taskCache=tasks;
    return tasks;
  })().finally(()=>{if(taskRead===pending)taskRead=null});
  taskRead=pending;return pending.promise;
}
function milestoneQuickEntries(task){return String(task?.milestone_quick_data||'').split('\x1f').filter(Boolean).map(entry=>{const [idAndTitle='',description='']=entry.split('\x1e'),split=idAndTitle.indexOf('\x1d');return{id:entityId(idAndTitle.slice(0,split))||0,title:split>=0?idAndTitle.slice(split+1):idAndTitle,description}})}
function taskMilestoneMatch(task,query){if(!query)return null;const q=query.toLocaleLowerCase(i18nLocale());return milestoneQuickEntries(task).find(m=>`${m.title} ${m.description}`.toLocaleLowerCase(i18nLocale()).includes(q))||null}
function taskEmptyState(filter){
  const copy={open:['No open tasks.','Create Task'],later:['Nothing saved for later.','Create Task'],all:['No tasks yet.','Create Task'],done:['No completed tasks.',null],archived:['No archived tasks.',null]}[filter]||['Nothing here.',null];
  const button=copy[1]?`<button type="button" data-empty-task-add>${escapeHtml(i18nSource(copy[1]))}</button>`:'';
  return `<div class="workspace-empty task-workspace-empty" style="position:relative;min-height:260px"><b>${escapeHtml(i18nSource(copy[0]))}</b>${button}</div>`;
}

async function loadTasks(){
  hideTaskDescriptionHover();
  const epoch=++taskListRenderEpoch,projectId=currentProjectIdentity(),saved=await getTasks();
  if(epoch!==taskListRenderEpoch||projectId!==currentProjectIdentity())return;
  const tasks=saved.map(task=>pendingTaskStatuses.has(taskStatusKey(task.id))?{...task,status:pendingTaskStatuses.get(taskStatusKey(task.id))}:task),query=String(state.taskSearch||'').trim().toLocaleLowerCase(i18nLocale()),list=$('#taskList');
  let filtered=state.taskFilter==='all'?tasks:tasks.filter(t=>t.status===state.taskFilter);
  if(query)filtered=filtered.filter(t=>[t.title,t.description,t.marker_name,t.milestone_search_text].some(value=>String(value||'').toLocaleLowerCase(i18nLocale()).includes(query)));
  list.innerHTML='';const search=$('#taskSearch');if(search&&search.value!==state.taskSearch)search.value=state.taskSearch;
  if(!filtered.length){if(query){list.innerHTML=`<div class="workspace-empty task-workspace-empty" style="position:relative;min-height:260px"><b>${escapeHtml(i18nText('tasks.search_empty'))}</b><button type="button" data-search-task-add>${escapeHtml(i18nText('tasks.create_from_search',{title:state.taskSearch.trim()}))}</button></div>`;list.querySelector('[data-search-task-add]').onclick=()=>openTaskDetails(null,{defaultStatus:taskCreateStatusForFilter(),initialTitle:state.taskSearch.trim()});return}list.innerHTML=taskEmptyState(state.taskFilter);const add=list.querySelector('[data-empty-task-add]');if(add)add.onclick=()=>openTaskDetails(null,{defaultStatus:taskCreateStatusForFilter()});return}
  for(const task of filtered){
    const row=document.createElement('div'),status=task.status,isArchived=status==='archived',milestoneCount=+task.milestone_count||0,milestoneDone=+task.milestone_completed_count||0,meta=[task.marker_name,task.reference_count?i18nCount(task.reference_count,'tasks.links.one','tasks.links.many'):'',milestoneCount?i18nText('tasks.milestones.summary',{done:i18nNumber(milestoneDone),total:i18nNumber(milestoneCount)}):''].filter(Boolean).join(' · '),ownSearchMatch=query?[task.title,task.description,task.marker_name].some(value=>String(value||'').toLocaleLowerCase(i18nLocale()).includes(query)):false,milestoneMatch=query&&!ownSearchMatch?taskMilestoneMatch(task,query):null;
    row.className='task-row'+(isArchived?' archived':'');row.tabIndex=0;const pending=pendingTaskStatuses.has(taskStatusKey(task.id));if(pending)row.setAttribute('aria-busy','true');
    const progress=milestoneCount?`<div class="task-milestone-progress" title="${escapeHtml(i18nText('tasks.milestones.progress_title',{done:i18nNumber(milestoneDone),total:i18nNumber(milestoneCount)}))}"><span style="width:${Math.round(milestoneDone/milestoneCount*100)}%"></span></div>`:'';
    const markerName=task.marker_name||i18nSource('Marker'),markerSwatch=task.marker_color?`<span class="task-marker-swatch" title="${escapeHtml(markerName)}" aria-label="${escapeHtml(i18nText('tasks.marker.aria',{name:markerName}))}" style="background:${escapeHtml(task.marker_color)}"></span>`:'';
    row.innerHTML=`<label class="task-check"><input type="checkbox" ${status==='done'?'checked':''} ${isArchived||pending?'disabled':''} aria-label="{{i18n:dynamic.html.attr.aria.label.f1533346}}"></label><div class="task-title"><div class="task-title-text">${escapeHtml(task.title)}</div>${meta?`<div class="task-meta">${escapeHtml(meta)}</div>`:''}${milestoneMatch?`<div class="task-search-match">${escapeHtml(i18nText('tasks.milestone_match',{title:milestoneMatch.title||i18nSource('Milestone')}))}</div>`:''}${progress}</div><div class="task-actions">${markerSwatch}<button data-link-task title="{{i18n:dynamic.html.attr.title.5bae2c43}}" ${isArchived?'disabled':''}>${LINK_ICON}</button><button class="manuscript-item-more task-more-button" data-task-more title="{{i18n:dynamic.html.attr.title.bcb69dec}}">⋮</button></div>`;
    const open=()=>{hideTaskDescriptionHover();openTaskDetails(task.id)};row.onclick=e=>{if(e.target.closest('button,input,label'))return;open()};row.onkeydown=e=>{if((e.key==='Enter'||e.key===' ')&&!e.target.closest('button,input')){e.preventDefault();open()}};row.onmouseenter=()=>queueTaskDescriptionHover(task,row);row.onmouseleave=hideTaskDescriptionHover;
    if(!isArchived)row.querySelector('.task-check input').onchange=async e=>{const changed=await setTaskStatus(task.id,e.target.checked?'done':'open',task);if(!changed)e.target.checked=status==='done'};
    row.querySelector('[data-link-task]').onclick=e=>{e.stopPropagation();if(!isArchived)openReferenceManager('task',String(task.id),{subtitle:task.title,onChanged:()=>loadTasks()})};
    row.querySelector('[data-task-more]').onclick=e=>{e.stopPropagation();const items=[{label:'Open',action:open},{label:'Duplicate',action:()=>duplicateTask(task)}];if(isArchived){items.push({label:i18nText('tasks.unarchive_to',{status:taskStatusLabel(task.archived_from_status||'open')}),action:()=>unarchiveTask(task)})}else{if(status!=='open')items.push({label:'Move to Open',action:()=>setTaskStatus(task.id,'open',task)});if(status!=='later')items.push({label:'Do later',action:()=>setTaskStatus(task.id,'later',task)});if(status!=='done')items.push({label:'Mark done',action:()=>setTaskStatus(task.id,'done',task)});items.push({label:'Archive',action:()=>setTaskStatus(task.id,'archived',task)})}items.push({separator:true},{label:'Delete',danger:true,action:()=>deleteTask(task.id)});openContextMenu(e.clientX,e.clientY,items)};
    list.appendChild(row);
  }
}
function taskStatusLabel(status){return i18nSource((({open:'Open',later:'Later',done:'Done'})[status]||'Open'))}
function unfinishedMilestoneCount(task){return Math.max(0,(+task?.milestone_count||0)-(+task?.milestone_completed_count||0))}
async function confirmTaskCompletion(task){const unfinished=unfinishedMilestoneCount(task);if(!unfinished)return true;return confirmDialog('Unfinished Milestones',i18nText(unfinished===1?'tasks.unfinished.one':'tasks.unfinished.many',{count:i18nNumber(unfinished)}),{confirmLabel:'Complete task'})}
function persistTaskFilter(){api('/api/ui-state/task-filter',{method:'PUT',body:JSON.stringify({value:state.taskFilter})}).catch(console.warn)}
function syncTaskFilterButtons(){
  for(const button of $$('[data-task-filter]')){
    const active=button.dataset.taskFilter===state.taskFilter;
    button.classList.toggle('active',active);
    button.setAttribute('aria-pressed',String(active));
  }
}
async function restoreTaskUIState(preloaded=null){try{const saved=preloaded&&Object.prototype.hasOwnProperty.call(preloaded,'task-filter')?preloaded['task-filter']:(await api('/api/ui-state/task-filter')).value;if(['open','later','done','archived','all'].includes(saved))state.taskFilter=saved}catch{}syncTaskFilterButtons()}
$$('[data-task-filter]').forEach(button=>button.onclick=()=>{state.taskFilter=button.dataset.taskFilter;syncTaskFilterButtons();persistTaskFilter();loadTasks()});
const taskSearch=$('#taskSearch');if(taskSearch){taskSearch.value=state.taskSearch;taskSearch.oninput=()=>{state.taskSearch=taskSearch.value;loadTasks()}}
$('#newTaskBtn').onclick=()=>openTaskDetails(null,{defaultStatus:taskCreateStatusForFilter()});
$('#tasksView')?.addEventListener('scroll',hideTaskDescriptionHover,{passive:true});
async function setTaskStatus(id,status,knownTask=null){
  const projectId=currentProjectIdentity(),key=taskStatusKey(id);
  if(pendingTaskStatuses.has(key))return false;
  let task=knownTask;
  if(status==='done'){if(!task)task=(await getTasks()).find(row=>row.id===id);if(task?.status!=='done'&&!await confirmTaskCompletion(task))return false}
  if(currentProjectIdentity()!==projectId)return false;
  pendingTaskStatuses.set(key,status);
  try{
    await loadTasks();
    if(currentProjectIdentity()!==projectId)return false;
    await withStructuralUndo('Change task status',()=>{if(currentProjectIdentity()!==projectId)throw new Error(i18nText('tasks.project_changed'));return api(`/api/tasks/${id}`,{method:'PATCH',body:JSON.stringify({status})})},{view:'tasks'});
    return true;
  }catch(error){toast(error.message||i18nText('tasks.status_failed'),4500);return false}
  finally{pendingTaskStatuses.delete(key);if(currentProjectIdentity()===projectId){try{await loadTasks()}catch(error){toast(error.message||i18nText('tasks.refresh_failed'),4500)}}}
}
async function unarchiveTask(task){await setTaskStatus(task.id,task.archived_from_status||'open',task);if($('#modal').classList.contains('hidden')===false)dismissModalTree()}
async function duplicateTask(task){let copy;await withStructuralUndo(i18nText('tasks.undo.duplicate',{title:task.title}),async()=>{copy=await api(`/api/tasks/${task.id}/duplicate`,{method:'POST'})},{view:'tasks'});await loadTasks();toast(i18nText('tasks.duplicated',{title:copy.title}))}
async function deleteTask(id){await withStructuralUndo('Delete task',()=>api(`/api/tasks/${id}`,{method:'DELETE'}),{view:'tasks'});await loadTasks();undoToast(i18nText('tasks.deleted'))}
async function refreshTaskLinks(taskId){const refs=await apiList(`/api/references?source_type=task&source_id=${taskId}`,'references'),box=$('#taskLinks');if(!box)return;box.innerHTML=renderReferenceRows(refs);wireReferenceDeletes(refs,()=>refreshTaskLinks(taskId))}

function openMilestoneWebLink(mid,onDone=null){
  showNestedModal('Add Web Link',`<div class="field"><label>{{i18n:dynamic.html.text.label.aa9bd442}} <span class="optional-label">{{i18n:dynamic.html.text.span.196b480c}}</span></label><input id="milestoneWebLabel" placeholder="{{i18n:dynamic.html.attr.placeholder.4dfc8830}}"></div><div class="field"><label>{{i18n:dynamic.html.text.label.ee7f9847}}</label><input id="milestoneWebUrl" type="url" placeholder="{{i18n:dynamic.html.attr.placeholder.31b9a871}}" autofocus></div>`,`<button id="milestoneWebCancel">{{i18n:dynamic.html.text.button.92113f72}}</button><button id="milestoneWebSave">{{i18n:dynamic.html.text.button.d664ea15}}</button>`);
  $('#milestoneWebCancel').onclick=()=>closeModal();$('#milestoneWebSave').onclick=async()=>{const address=$('#milestoneWebUrl').value.trim(),label=$('#milestoneWebLabel').value.trim();let parsed;try{parsed=new URL(address)}catch{return toast('Enter a valid web address.')}if(!['http:','https:'].includes(parsed.protocol))return toast('Web links must use http:// or https://.');await withStructuralUndo('Add milestone web link',()=>api('/api/references',{method:'POST',body:JSON.stringify({source_type:'milestone',source_id:String(mid),target_type:'url',target_id:address,relationship:label})}),{view:'tasks'});closeModal();if(onDone)await onDone();toast('Link added')};
}

async function openTaskDetails(taskId,{manuscriptLink=null,entityLink=null,onSaved=null,defaultStatus='open',initialTitle='',initialDescription=''}={}){
  const allTasks=await getTasks(),task=taskId?allTasks.find(t=>t.id===taskId):null,refs=task?await apiList(`/api/references?source_type=task&source_id=${task.id}`,'references'):[],isArchived=task?.status==='archived';
  if(task){manuscriptLink=null;entityLink=null}
  let milestones=task?await apiList(`/api/tasks/${task.id}/milestones`,'milestones'):[],draftCounter=0,draggedMilestoneId=null;const expandedMilestones=new Set(),milestoneRefs=new Map();
  const markerOptions=selected=>'<option value="">{{i18n:dynamic.html.text.option.e348d700}}</option>'+state.markers.map(m=>`<option value="${m.id}" ${String(selected)===String(m.id)?'selected':''}>${escapeHtml(m.name)}</option>`).join('')+(isArchived?'':'<option value="new">{{i18n:dynamic.html.text.option.108bd2d4}}</option>');
  const archivedNote=isArchived?`<div class="archived-task-note"><b>{{i18n:dynamic.html.text.b.b367f9c5}}</b><span>${escapeHtml(i18nText('tasks.archived_note',{status:taskStatusLabel(task.archived_from_status||'open')}))}</span></div>`:'';
  const milestoneSection=`<div class="task-milestone-section"><div class="task-milestone-heading"><span class="section-label">{{i18n:dynamic.html.text.span.5978411d}}</span><span id="taskMilestoneProgress" class="task-milestone-count"></span></div><div id="taskMilestones" class="milestone-list"></div>${isArchived?'':`<div class="task-milestone-add"><input id="taskMilestoneNew" placeholder="{{i18n:dynamic.html.attr.placeholder.800a95fc}}" maxlength="500"><button id="taskMilestoneAdd" class="quiet-button" title="{{i18n:dynamic.html.attr.title.02cf18fa}}">+</button></div>`}</div>`;
  const manuscriptContext=manuscriptLink?`<div class="task-linked-selection"><div class="section-label">{{i18n:dynamic.html.text.div.1970a3e6}}</div><div class="task-linked-selection-text">${escapeHtml(manuscriptLink.excerpt||i18nSource('Selected manuscript text'))}</div></div>`:'';
  const entityContext=entityLink?`<div class="task-linked-selection"><div class="section-label">${escapeHtml(i18nText('tasks.linked_entity',{type:uiEntityType(entityLink.type)}))}</div><div class="task-linked-selection-text">${escapeHtml(entityLink.label||uiEntityType(entityLink.type))}</div></div>`:'';
  showModal(task?i18nSource('Task'):i18nSource('New Task'),`${archivedNote}<div class="field"><label for="taskName">{{i18n:dynamic.html.text.label.450ca425}}</label><input id="taskName" value="${escapeHtml(task?.title||initialTitle||'')}" autofocus></div><div class="field"><label for="taskDescription">{{i18n:dynamic.html.text.label.40a966a4}}</label><textarea id="taskDescription" rows="4">${escapeHtml(task?.description||initialDescription||'')}</textarea></div>${manuscriptContext}${entityContext}${milestoneSection}<div class="field"><label for="taskStatus">{{i18n:dynamic.html.text.label.3b641bed}}</label><span class="select-control"><select id="taskStatus"><option value="open">{{i18n:dynamic.html.text.option.0e1c9351}}</option><option value="later">{{i18n:dynamic.html.text.option.7b2d2c38}}</option><option value="done">{{i18n:dynamic.html.text.option.90a73695}}</option><option value="archived">{{i18n:dynamic.html.text.option.f52e41e1}}</option></select><svg class="view-menu-chevron" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4"/></svg></span></div><div class="field"><label for="taskMarker">{{i18n:dynamic.html.text.label.2468cf60}}</label><span class="select-control"><select id="taskMarker">${markerOptions(task?.marker_id)}</select><svg class="view-menu-chevron" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4"/></svg></span></div>${task?`<div class="section-label">{{i18n:dynamic.html.text.div.2fc984ee}}</div><div id="taskLinks" class="link-list">${renderReferenceRows(refs,{readOnly:isArchived})}</div>${isArchived?'':`<button id="taskAddLink" class="full-soft">${LINK_ICON} {{i18n:dynamic.html.text.button.d45ca59d}}</button>`}`:''}`,isArchived?'<button id="unarchiveTask">{{i18n:dynamic.html.text.button.7c8437c8}}</button>':`<button id="saveTask">${escapeHtml(i18nSource(task?'Save':'Create'))}</button>`);
  $('#taskStatus').value=task?.status||defaultStatus||'open';

  const isDraft=milestone=>String(milestone.id).startsWith('draft_');
  const progress=()=>({done:milestones.filter(m=>!!m.completed).length,total:milestones.length});
  function updateMilestoneProgress(){const label=$('#taskMilestoneProgress');if(!label)return;const {done,total}=progress();label.textContent=total?(done===total?i18nText('task.milestones.all_complete',{done:i18nNumber(done),total:i18nNumber(total)}):`${i18nNumber(done)} / ${i18nNumber(total)}`):'';label.classList.toggle('all-complete',!!total&&done===total)}
  async function refreshMilestoneLinks(mid){if(isDraft({id:mid}))return;const refs=await api(`/api/references?source_type=milestone&source_id=${mid}`);milestoneRefs.set(String(mid),refs);const milestone=milestones.find(m=>String(m.id)===String(mid));if(milestone)milestone.link_count=refs.length;const box=$(`[data-milestone-links="${CSS.escape(String(mid))}"]`);if(box){box.innerHTML=renderReferenceRows(refs,{readOnly:isArchived});wireReferenceDeletes(refs,()=>refreshMilestoneLinks(mid))}const count=$(`[data-milestone-link-count="${CSS.escape(String(mid))}"]`);if(count)count.textContent=refs.length?i18nCount(refs.length,'tasks.links.one','tasks.links.many'):''}
  async function saveMilestoneField(milestone,field,value){if(isDraft(milestone)){milestone[field]=value;return}const current=String(milestone[field]||'');if(current===value)return;await withStructuralUndo(`Edit milestone: ${milestone.title}`,()=>api(`/api/task-milestones/${milestone.id}`,{method:'PATCH',body:JSON.stringify({[field]:value})}),{view:'tasks'});milestone[field]=value}
  function renderMilestones(){
    const box=$('#taskMilestones');if(!box)return;updateMilestoneProgress();
    if(!milestones.length){box.innerHTML='<div class="milestone-empty">{{i18n:dynamic.html.text.div.6e8c2f92}}</div>';return}
    box.innerHTML=milestones.map(m=>{const id=String(m.id),expanded=expandedMilestones.has(id),draft=isDraft(m),links=+m.link_count||0;return `<div class="milestone-card ${m.completed?'complete':''} ${expanded?'expanded':''}" data-milestone-id="${escapeHtml(id)}" draggable="false"><div class="milestone-main"><span class="milestone-drag" data-milestone-drag title="{{i18n:dynamic.html.attr.title.3c54601f}}" aria-hidden="true">⋮⋮</span><label class="milestone-check"><input type="checkbox" data-milestone-check ${m.completed?'checked':''} ${isArchived?'disabled':''} aria-label="{{i18n:dynamic.html.attr.aria.label.283d4a4b}}"></label><button type="button" class="milestone-summary" data-milestone-toggle aria-expanded="${expanded?'true':'false'}"><span>${escapeHtml(m.title)}</span><small data-milestone-link-count="${escapeHtml(id)}">${links?escapeHtml(i18nCount(links,'tasks.links.one','tasks.links.many')):''}</small><svg class="view-menu-chevron" viewBox="0 0 10 6" data-milestone-chevron aria-hidden="true"><path d="M1 1l4 4 4-4"/></svg></button></div><div class="milestone-details ${expanded?'':'hidden'}"><div class="field"><label>{{i18n:dynamic.html.text.label.dcd52b52}}</label><input data-milestone-title value="${escapeHtml(m.title)}" maxlength="500" ${isArchived?'disabled':''}></div><div class="field"><label>{{i18n:dynamic.html.text.label.40a966a4}} <span class="optional-label">{{i18n:dynamic.html.text.span.196b480c}}</span></label><textarea data-milestone-description rows="3" placeholder="{{i18n:dynamic.html.attr.placeholder.6623cf10}}" ${isArchived?'disabled':''}>${escapeHtml(m.description||'')}</textarea></div>${draft?'<div class="milestone-link-note">{{i18n:dynamic.html.text.div.6c44e1d9}}</div>':`<div class="section-label">{{i18n:dynamic.html.text.div.7855b8e0}}</div><div class="link-list milestone-links" data-milestone-links="${escapeHtml(id)}">${milestoneRefs.has(id)?renderReferenceRows(milestoneRefs.get(id),{readOnly:isArchived}):'<span class="small-muted">{{i18n:dynamic.html.text.span.e28f48b0}}</span>'}</div>${isArchived?'':`<div class="milestone-link-actions"><button type="button" class="quiet-button" data-milestone-add-link>${LINK_ICON} ${escapeHtml(i18nSource('Breadmaker'))}</button><button type="button" class="quiet-button" data-milestone-add-web>{{i18n:dynamic.html.text.button.dd38b9f2}}</button></div>`}`}${isArchived?'':`<button type="button" class="bare-button danger milestone-delete" data-milestone-delete>{{i18n:dynamic.html.text.button.407d91c9}}</button>`}</div></div>`}).join('');
    for(const card of box.querySelectorAll('.milestone-card')){
      const id=card.dataset.milestoneId,milestone=milestones.find(m=>String(m.id)===id),draft=isDraft(milestone);if(!milestone)continue;
      card.querySelector('[data-milestone-toggle]').onclick=()=>{if(expandedMilestones.has(id))expandedMilestones.delete(id);else expandedMilestones.add(id);renderMilestones();if(expandedMilestones.has(id)&&!draft)refreshMilestoneLinks(milestone.id)};
      if(!isArchived){
        card.querySelector('[data-milestone-check]').onchange=async e=>{const completed=e.target.checked;if(draft){milestone.completed=completed;renderMilestones();return}await withStructuralUndo(i18nText(completed?'tasks.undo.complete_milestone':'tasks.undo.reopen_milestone',{title:milestone.title}),()=>api(`/api/task-milestones/${milestone.id}`,{method:'PATCH',body:JSON.stringify({completed})}),{view:'tasks'});milestone.completed=completed;renderMilestones();if($('#tasksView').classList.contains('active'))loadTasks()};
        const title=card.querySelector('[data-milestone-title]');if(title)title.onchange=async()=>{const value=title.value.trim();if(!value){title.value=milestone.title;return toast('A milestone needs a name.')}await saveMilestoneField(milestone,'title',value);const summary=card.querySelector('.milestone-summary span');if(summary)summary.textContent=value};
        const description=card.querySelector('[data-milestone-description]');if(description)description.onchange=()=>saveMilestoneField(milestone,'description',description.value);
        const del=card.querySelector('[data-milestone-delete]');if(del)del.onclick=async()=>{if(draft){milestones=milestones.filter(m=>m!==milestone);expandedMilestones.delete(id);renderMilestones();return}await withStructuralUndo(i18nText('tasks.undo.delete_milestone',{title:milestone.title}),()=>api(`/api/task-milestones/${milestone.id}`,{method:'DELETE'}),{view:'tasks'});milestones=milestones.filter(m=>m.id!==milestone.id);expandedMilestones.delete(id);renderMilestones();if($('#tasksView').classList.contains('active'))loadTasks();undoToast('Milestone deleted')};
        const addLink=card.querySelector('[data-milestone-add-link]');if(addLink)addLink.onclick=()=>openEntityLinker('milestone',String(milestone.id),()=>refreshMilestoneLinks(milestone.id));
        const addWeb=card.querySelector('[data-milestone-add-web]');if(addWeb)addWeb.onclick=()=>openMilestoneWebLink(milestone.id,()=>refreshMilestoneLinks(milestone.id));
        const handle=card.querySelector('[data-milestone-drag]');if(handle){handle.onpointerdown=()=>card.draggable=true;handle.onpointerup=()=>card.draggable=false;handle.onpointercancel=()=>card.draggable=false}
        card.ondragstart=e=>{draggedMilestoneId=id;card.classList.add('dragging');e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',id)};card.ondragend=()=>{draggedMilestoneId=null;card.draggable=false;card.classList.remove('dragging')};
      }
      if(expandedMilestones.has(id)&&!draft&&!milestoneRefs.has(id))refreshMilestoneLinks(milestone.id);
    }
    if(!isArchived){
      box.ondragover=e=>{if(!draggedMilestoneId)return;e.preventDefault();const target=e.target.closest('.milestone-card');if(!target||target.dataset.milestoneId===draggedMilestoneId)return;const dragging=box.querySelector(`[data-milestone-id="${CSS.escape(draggedMilestoneId)}"]`),rect=target.getBoundingClientRect();if(dragging)box.insertBefore(dragging,e.clientY<rect.top+rect.height/2?target:target.nextSibling)};
      box.ondrop=async e=>{if(!draggedMilestoneId)return;e.preventDefault();const order=[...box.querySelectorAll('.milestone-card')].map(el=>el.dataset.milestoneId),lookup=new Map(milestones.map(m=>[String(m.id),m]));milestones=order.map(id=>lookup.get(id)).filter(Boolean);const moved=draggedMilestoneId;draggedMilestoneId=null;if(!task){renderMilestones();return}await withStructuralUndo('Reorder task milestones',()=>api(`/api/tasks/${task.id}/milestones/reorder`,{method:'POST',body:JSON.stringify({ids:milestones.map(m=>entityId(m.id))})}),{view:'tasks'});renderMilestones();toast('Milestones reordered')};
    }
  }
  renderMilestones();
  if(task)wireReferenceDeletes(refs,()=>refreshTaskLinks(task.id));
  if(isArchived){
    $$('#modalBody input,#modalBody textarea,#modalBody select,#modalBody button').forEach(el=>{el.disabled=true});
    $('#unarchiveTask').onclick=()=>unarchiveTask(task);return;
  }
  // The description already exists after renderMilestones. Focus it in this
  // interaction, never in a later frame that could steal the next title's focus.
  const focusMilestoneDescriptionIfIdle=(id,input)=>{
    if(!input.isConnected||document.activeElement!==input||input.value.trim())return;
    $(`[data-milestone-id="${CSS.escape(String(id))}"] [data-milestone-description]`)?.focus();
  };
  const addMilestone=async()=>{const input=$('#taskMilestoneNew'),title=input.value.trim();if(!title)return;if(task){let created;await withStructuralUndo(i18nText('tasks.undo.add_milestone',{title}),async()=>{created=await api(`/api/tasks/${task.id}/milestones`,{method:'POST',body:JSON.stringify({title})})},{view:'tasks'});created.link_count=0;milestones.push(created);expandedMilestones.add(String(created.id));input.value='';renderMilestones();if($('#tasksView').classList.contains('active'))loadTasks();focusMilestoneDescriptionIfIdle(created.id,input)}else{const milestone={id:`draft_${++draftCounter}`,title,description:'',completed:false,link_count:0};milestones.push(milestone);expandedMilestones.add(String(milestone.id));input.value='';renderMilestones();focusMilestoneDescriptionIfIdle(milestone.id,input)}};
  $('#taskMilestoneAdd').onclick=addMilestone;$('#taskMilestoneNew').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();addMilestone()}};
  const markerSelect=$('#taskMarker');let selectedMarker=markerSelect.value;
  markerSelect.onchange=()=>{if(markerSelect.value!=='new'){selectedMarker=markerSelect.value;return}markerSelect.value=selectedMarker;newMarkerDialog(marker=>{if(!markerSelect.isConnected)return;markerSelect.innerHTML=markerOptions(marker.id);selectedMarker=markerSelect.value})};
  if(task)$('#taskAddLink').onclick=()=>openEntityLinker('task',String(task.id),()=>refreshTaskLinks(task.id));
  $('#saveTask').onclick=async()=>{const payload={title:$('#taskName').value.trim(),description:$('#taskDescription').value,status:$('#taskStatus').value,marker_id:$('#taskMarker').value?entityId($('#taskMarker').value):null};if(!payload.title)return;const localCounts={milestone_count:milestones.length,milestone_completed_count:milestones.filter(m=>m.completed).length,status:task?.status||'open'};if(payload.status==='done'&&localCounts.status!=='done'&&!await confirmTaskCompletion(localCounts))return;if(manuscriptLink)await flushSave();let createdTask=null;const linkedContext=manuscriptLink||entityLink,undoContext=manuscriptLink?{view:'manuscript',chapterId:manuscriptLink.chapter_id}:entityLink?{view:'manuscript',chapterId:entityLink.chapter_id||null}:{view:'tasks'};await withStructuralUndo(task?i18nText('tasks.undo.edit',{title:task.title}):i18nText('tasks.undo.create',{title:payload.title}),async()=>{if(task)await api(`/api/tasks/${task.id}`,{method:'PATCH',body:JSON.stringify(payload)});else{const createPayload={...payload,status:linkedContext&&payload.status==='archived'?'open':payload.status};createdTask=await api('/api/tasks',{method:'POST',body:JSON.stringify(createPayload)});for(const milestone of milestones){const saved=await api(`/api/tasks/${createdTask.id}/milestones`,{method:'POST',body:JSON.stringify({title:milestone.title,description:milestone.description||''})});if(milestone.completed)await api(`/api/task-milestones/${saved.id}`,{method:'PATCH',body:JSON.stringify({completed:true})})}if(manuscriptLink)await api('/api/references',{method:'POST',body:JSON.stringify({source_type:'task',source_id:String(createdTask.id),target_type:'manuscript_range',target_id:'range',start_block_id:manuscriptLink.start_block_id,end_block_id:manuscriptLink.end_block_id,start_offset:manuscriptLink.start_offset,end_offset:manuscriptLink.end_offset,excerpt:manuscriptLink.excerpt})});if(entityLink)await api('/api/references',{method:'POST',body:JSON.stringify({source_type:'task',source_id:String(createdTask.id),target_type:entityLink.type,target_id:String(entityLink.id)})});if(linkedContext&&payload.status==='archived')await api(`/api/tasks/${createdTask.id}`,{method:'PATCH',body:JSON.stringify({status:'archived'})})}},undoContext);dismissModalTree();if($('#tasksView').classList.contains('active'))await loadTasks();if(state.split?.type==='tasks')await renderTasksSplitBody();await onSaved?.(createdTask||task);toast(task?'Task saved':linkedContext?'Task created and linked':'Task created')};
}

