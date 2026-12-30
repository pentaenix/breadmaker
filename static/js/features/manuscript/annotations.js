// -------------------- markers / annotations --------------------
function markupSelectionItems(){
  let range=null,items=selectionItems();
  try{const selection=getSelection();if(selection?.rangeCount&&!selection.isCollapsed)range=selection.getRangeAt(0)}catch{}
  if(items.length)return items;
  if(range){const header=selectedChapterHeader(range,items),item=chapterHeaderSelectionItem(range,header);if(item)return [item]}
  if(state.lastManuscriptRange){try{items=selectionItems(state.lastManuscriptRange);if(items.length)return items;const header=selectedChapterHeader(state.lastManuscriptRange,items),item=chapterHeaderSelectionItem(state.lastManuscriptRange,header);if(item)return [item]}catch{}}
  return [];
}
function markerCreatedSortValue(marker){const parsed=Date.parse(marker?.created_at||'');return Number.isFinite(parsed)?parsed:0}
let markerVisibilityKey=null,hiddenMarkerIds=new Set();
function markerIsHidden(id){
  const key=`breadmaker-hidden-markers:${currentUserIdentity()||'user'}:${currentProjectIdentity()||'project'}`;
  if(key!==markerVisibilityKey){
    markerVisibilityKey=key;hiddenMarkerIds=new Set();
    try{const ids=JSON.parse(localStorage.getItem(key)||'[]');if(Array.isArray(ids))hiddenMarkerIds=new Set(ids.filter(id=>typeof id==='string'))}catch{}
  }
  return hiddenMarkerIds.has(String(id));
}
function toggleMarkerVisibility(id){
  const hidden=markerIsHidden(id);if(hidden)hiddenMarkerIds.delete(String(id));else hiddenMarkerIds.add(String(id));
  try{localStorage.setItem(markerVisibilityKey,JSON.stringify([...hiddenMarkerIds]))}catch{}
  hideMarkupHover();
  $$('.markup-gutter-swatch[data-marker-id]').forEach(swatch=>swatch.classList.toggle('hidden',markerIsHidden(swatch.dataset.markerId)));
  renderMarkers();paintMarkerHighlights();paintFindHighlights();
}
let markerPanelHoverTimer=null,markerPanelHoverSourceId=null;
const MARKER_PANEL_HOVER_DELAY_MS=300;
function hideMarkerPanelHover(){
  clearTimeout(markerPanelHoverTimer);markerPanelHoverTimer=null;markerPanelHoverSourceId=null;
  const card=$('#markerPanelHoverCard');if(card)card.classList.add('hidden');
}
function positionMarkerPanelHover(card,row){
  const rect=row.getBoundingClientRect();
  card.style.visibility='hidden';card.classList.remove('hidden');
  const width=card.offsetWidth,height=card.offsetHeight,gap=8,edge=8;
  let left=rect.left-width-gap;
  if(left<edge)left=Math.min(window.innerWidth-width-edge,rect.right+gap);
  const top=Math.max(edge,Math.min(window.innerHeight-height-edge,rect.top+(rect.height-height)/2));
  card.style.left=`${Math.round(left)}px`;card.style.top=`${Math.round(top)}px`;card.style.visibility='visible';
}
function queueMarkerPanelHover(marker,row){
  hideMarkerPanelHover();
  const description=String(marker?.description||'').trim();if(!description)return;
  const id=entityId(marker.id);markerPanelHoverSourceId=id;
  markerPanelHoverTimer=setTimeout(()=>{
    if(markerPanelHoverSourceId!==id||!row.isConnected)return;
    const card=$('#markerPanelHoverCard');if(!card)return;
    card.innerHTML=`<div class="marker-panel-hover-description">${escapeHtml(description).replace(/\n/g,'<br>')}</div>`;
    positionMarkerPanelHover(card,row);
  },MARKER_PANEL_HOVER_DELAY_MS);
}
function renderMarkers(){
  hideMarkerPanelHover();
  const list=$('#labelList');if(!list)return;const add=$('#newLabelBtn'),search=$('#markerSearch');
  const allMarkers=[...state.markers].sort((a,b)=>markerCreatedSortValue(b)-markerCreatedSortValue(a)||(entityId(b.id))-(entityId(a.id)));
  const query=String(search?.value||'').trim().toLowerCase();
  const markers=allMarkers.filter(marker=>!query||`${marker.name||''} ${marker.description||''}`.toLowerCase().includes(query));
  if(search)search.disabled=!allMarkers.length;
  if(!allMarkers.length){
    state.activeMarkupClear=false;list.classList.add('empty');if(add)add.classList.add('hidden');
    list.innerHTML='<div class="manuscript-panel-empty marker-empty-state"><b>{{i18n:dynamic.html.text.b.921cbf9f}}</b><span>{{i18n:dynamic.html.text.span.29955221}}</span><button id="markerEmptyNew" data-testid="marker-empty-new" type="button">{{i18n:dynamic.html.text.button.4f7db75b}}</button></div>';
    $('#markerEmptyNew')?.addEventListener('click',()=>newMarkerDialog({items:markupSelectionItems()}));return;
  }
  list.classList.remove('empty');if(add)add.classList.remove('hidden');
  const clearRow=`<div class="marker-row marker-clear-row ${state.activeMarkupClear?'active':''}"><button type="button" class="marker-use marker-clear-use" data-marker-clear title="${escapeHtml(i18nSource(state.activeMarkupClear?'Clear markers active — click to turn off':'Clear Markers from selected prose'))}"><span class="marker-clear-chip" aria-hidden="true"></span><span class="marker-name">{{i18n:dynamic.html.text.span.2fc3f42d}}</span></button></div>`;
  list.innerHTML=clearRow+(markers.length?markers.map(marker=>`<div class="marker-row ${entityId(state.activeMarkupMarkerId)===entityId(marker.id)?'active':''}" data-marker-row="${marker.id}"><button type="button" class="marker-use" data-marker-use="${marker.id}" title="${escapeHtml(entityId(state.activeMarkupMarkerId)===entityId(marker.id)?i18nSource('Highlighter active — click to turn off'):i18nText('markup.apply_named',{name:marker.name}))}"><span class="color-chip" style="background:${marker.color}"></span><span class="marker-name">${escapeHtml(marker.name)}</span></button><button type="button" class="marker-more manuscript-item-more" data-marker-edit="${marker.id}" aria-label="${escapeHtml(i18nText('marker.configure_named',{name:marker.name}))}"><span aria-hidden="true">⋮</span></button></div>`).join(''):'<div class="marker-search-empty">{{i18n:dynamic.html.text.div.574428af}}</div>');
  $('[data-marker-clear]')?.addEventListener('click',useClearMarkers);
  $$('[data-marker-use]').forEach(button=>button.onclick=()=>useMarker(entityId(button.dataset.markerUse)));
  $$('[data-marker-edit]').forEach(button=>button.onclick=e=>{e.stopPropagation();openMarkerMenu(e,entityId(button.dataset.markerEdit))});
  $$('[data-marker-row]').forEach(row=>{
    const marker=state.markers.find(item=>entityId(item.id)===entityId(row.dataset.markerRow));
    row.classList.toggle('highlights-hidden',markerIsHidden(marker.id));
    row.onmouseenter=()=>queueMarkerPanelHover(marker,row);
    row.onmouseleave=hideMarkerPanelHover;
    row.oncontextmenu=e=>{e.preventDefault();openMarkerMenu(e,entityId(row.dataset.markerRow))};
  });
}

let manuscriptImageHoverTimer=null,manuscriptImageHoverTip=null;
function manuscriptImageWrapById(id){return id?$(`.manuscript-image-wrap[data-block-id="${CSS.escape(String(id))}"]`):null}
function manuscriptImageRowById(id){return id?$(`.manuscript-image-row[data-image-row-id="${CSS.escape(String(id))}"]`):null}
function selectedManuscriptImageRow(){return manuscriptImageRowById(state.selectedManuscriptImageRowId)}
function imageRowWraps(row){return row?[...row.querySelectorAll(':scope > .manuscript-image-wrap')]:[]}
function imageRowForWrap(wrap){return wrap?.dataset.imageRowId?manuscriptImageRowById(wrap.dataset.imageRowId):null}
function syncManuscriptImageRowWidth(row,width){if(!row)return;width=Math.max(5,Math.min(100,Number(width)||100));row.dataset.imageWidth=String(width);row.style.width=`${width}%`;for(const wrap of imageRowWraps(row)){wrap.dataset.imageWidth=String(width);const img=wrap.querySelector('.manuscript-image');if(img)img.style.width='100%'}}
function selectManuscriptImageRow(row,{openPanel=true}={}){if(!row?.classList.contains('manuscript-image-row'))return;$$('.manuscript-image-wrap.image-selected').forEach(item=>item.classList.remove('image-selected'));$$('.manuscript-image-row.image-row-selected').forEach(item=>item.classList.remove('image-row-selected'));row.classList.add('image-row-selected');state.selectedManuscriptImageId=null;state.selectedManuscriptImageRowId=row.dataset.imageRowId;try{getSelection()?.removeAllRanges()}catch{}hideSelectionToolbar();if(openPanel){const panel=$('#manuscriptImagePanel'),button=$('#manuscriptImageBtn');closeCheckpointPanel();closeCutsPanel();closeCommentsPanel();closeMarkupPanel();closeManuscriptReviewsPanel();panel?.classList.remove('hidden');button?.classList.add('active');button?.setAttribute('aria-pressed','true')}renderManuscriptImageInspector()}
function bindManuscriptImageRow(row){if(!row||row.dataset.rowBound==='1')return;row.dataset.rowBound='1';row.tabIndex=0;row.setAttribute('role','group');row.setAttribute('aria-label','Image row');row.addEventListener('pointerdown',event=>{if(event.target.closest('.manuscript-image-figure'))return;event.stopPropagation();selectManuscriptImageRow(row)});row.addEventListener('focus',()=>selectManuscriptImageRow(row));}
function layoutManuscriptImageRows(editor=$('#editor')){
  if(!editor||!editor.querySelector('.manuscript-image-wrap[data-image-row-id]:not([data-image-row-id=""]),:scope > .manuscript-image-row'))return;
  for(const row of [...editor.querySelectorAll(':scope > .manuscript-image-row')]){for(const wrap of [...row.children])row.before(wrap);row.remove()}
  const children=[...editor.children];let index=0;
  while(index<children.length){const first=children[index],rid=first?.classList?.contains('manuscript-image-wrap')?String(first.dataset.imageRowId||''):'';if(!rid){index+=1;continue}const group=[];let j=index;while(j<children.length&&children[j]?.classList?.contains('manuscript-image-wrap')&&String(children[j].dataset.imageRowId||'')===rid){group.push(children[j]);j+=1}if(group.length<2){for(const wrap of group)wrap.dataset.imageRowId='';index=j;continue}const row=document.createElement('div');row.className='manuscript-image-row';row.dataset.imageRowId=rid;const width=Math.max(5,Math.min(100,Number(group[0].dataset.imageWidth)||100));row.dataset.imageWidth=String(width);row.style.width=`${width}%`;group[0].before(row);for(const wrap of group){row.appendChild(wrap);const img=wrap.querySelector('.manuscript-image');if(img)img.style.width='100%'}bindManuscriptImageRow(row);index=j}
}
function selectedManuscriptImageWrap(){return manuscriptImageWrapById(state.selectedManuscriptImageId)}
function hideManuscriptImageDescription(){clearTimeout(manuscriptImageHoverTimer);manuscriptImageHoverTimer=null;manuscriptImageHoverTip?.remove();manuscriptImageHoverTip=null}
function imageDescriptionText(image,fallback=''){return String(fallback||image?.dataset?.imageDescription||image?.getAttribute?.('alt')||'').trim()}
function showImageDescriptionFor(image,text=''){hideManuscriptImageDescription();text=imageDescriptionText(image,text);if(!text||!image?.isConnected)return;const tip=document.createElement('div');tip.className='manuscript-image-description-tooltip';tip.textContent=text;document.body.appendChild(tip);const rect=image.getBoundingClientRect(),box=tip.getBoundingClientRect(),gap=8;const left=Math.min(window.innerWidth-box.width-8,Math.max(8,rect.left+(rect.width-box.width)/2)),top=Math.max(8,rect.top-box.height-gap);tip.style.left=`${left}px`;tip.style.top=`${top}px`;manuscriptImageHoverTip=tip}
function queueImageDescriptionFor(image,text=''){hideManuscriptImageDescription();text=imageDescriptionText(image,text);if(!text)return;manuscriptImageHoverTimer=setTimeout(()=>showImageDescriptionFor(image,text),500)}
function showManuscriptImageDescription(wrap){const image=wrap?.querySelector('.manuscript-image');showImageDescriptionFor(image,wrap?.dataset.imageDescription||'')}
function queueManuscriptImageDescription(wrap){const image=wrap?.querySelector('.manuscript-image');queueImageDescriptionFor(image,wrap?.dataset.imageDescription||'')}
function layoutReadOnlyImageRows(root=document){
  if(!root?.querySelectorAll)return;
  const figures=[...root.querySelectorAll('figure[data-image-row-id],figure[data-row]')];
  for(const first of figures){
    if(!first.isConnected||first.closest('.readonly-image-row'))continue;
    const rowId=String(first.dataset.imageRowId||first.dataset.row||'').trim();if(!rowId)continue;
    const group=[first];let next=first.nextElementSibling;
    while(next?.matches?.('figure[data-image-row-id],figure[data-row]')&&String(next.dataset.imageRowId||next.dataset.row||'').trim()===rowId){group.push(next);next=next.nextElementSibling}
    if(group.length<2||group.length>4)continue;
    const width=Math.max(5,Math.min(100,entityId(first.dataset.imageRowWidth||first.dataset.width)||100)),row=document.createElement('div');row.className='readonly-image-row';row.dataset.imageRowId=rowId;row.style.width=`${width}%`;first.before(row);
    for(const figure of group){row.appendChild(figure);figure.style.width='100%';const image=figure.querySelector('img');if(image)image.style.width='100%'}
  }
}
function bindReadOnlyImageDescriptions(root=document){layoutReadOnlyImageRows(root);root?.querySelectorAll?.('.reviewer-image,.split-image,.checkpoint-image,.cut-information-content img').forEach(image=>{if(image.dataset.descriptionHoverBound==='1')return;image.dataset.descriptionHoverBound='1';image.addEventListener('mouseenter',()=>queueImageDescriptionFor(image));image.addEventListener('mouseleave',hideManuscriptImageDescription)})}
function manuscriptImageClipboardPayload(wrap){if(!wrap)return null;let width=Math.max(5,Math.min(100,Number(wrap.dataset.imageWidth)||100)),footer=wrap.dataset.imageFooter||'',description=wrap.dataset.imageDescription||'';if(String(state.selectedManuscriptImageId||'')===String(wrap.dataset.blockId||'')){const sizeField=$('#manuscriptImageSize'),footerField=$('#manuscriptImageFooter'),descriptionField=$('#manuscriptImageDescription');if(sizeField)width=Math.max(5,Math.min(100,entityId(sizeField.value)||width));if(footerField)footer=footerField.value;if(descriptionField)description=descriptionField.value}return{version:1,project_id:String(state.project?.id||''),image_path:wrap.dataset.imagePath||'',image_width:width,image_footer:String(footer||''),image_description:String(description||'')}}
function writeManuscriptImageClipboard(event,wrap){const payload=manuscriptImageClipboardPayload(wrap);if(!payload||!event.clipboardData)return false;const raw=JSON.stringify(payload);state.manuscriptImageClipboard=payload;event.clipboardData.setData('application/x-breadmaker-image-block',raw);event.clipboardData.setData('text/plain',String(payload.image_footer||'[Image]'));event.clipboardData.setData('text/html',`<figure data-breadmaker-image-block="${escapeHtml(encodeURIComponent(raw))}"><img src="${escapeHtml(payload.image_path)}" alt="${escapeHtml(payload.image_description)}">${payload.image_footer?`<figcaption>${escapeHtml(payload.image_footer)}</figcaption>`:''}</figure>`);return true}
function manuscriptImageBlockFromClipboard(dt){if(!dt)return null;const parse=raw=>{try{const data=JSON.parse(raw);return data?.image_path?data:null}catch{return null}};const direct=parse(dt.getData?.('application/x-breadmaker-image-block')||'');if(direct)return direct;const html=dt.getData?.('text/html')||'';if(!html)return null;try{const doc=new DOMParser().parseFromString(html,'text/html'),node=doc.querySelector('[data-breadmaker-image-block]'),encoded=node?.getAttribute('data-breadmaker-image-block');return encoded?parse(decodeURIComponent(encoded)):null}catch{return null}}
function manuscriptImageClipboardEditingTarget(target){return !!target?.closest?.('input,textarea,select,[contenteditable="true"]')}
function renderManuscriptImageInspector(){const wrap=selectedManuscriptImageWrap(),row=selectedManuscriptImageRow()||imageRowForWrap(wrap),empty=$('#manuscriptImageEmpty'),inspector=$('#manuscriptImageInspector');if(!empty||!inspector)return;const has=!!(wrap||row);empty.classList.toggle('hidden',has);inspector.classList.toggle('hidden',!has);if(!has)return;const width=Math.max(5,Math.min(100,Number(row?.dataset.imageWidth||wrap?.dataset.imageWidth)||100));$('#manuscriptImageSize').value=String(width);$('#manuscriptImageSizeValue').textContent=`${width}%`;const occurrence=$('#manuscriptImageOccurrenceControls');occurrence?.classList.toggle('hidden',!wrap);if(wrap){$('#manuscriptImageFooter').value=wrap.dataset.imageFooter||'';$('#manuscriptImageDescription').value=wrap.dataset.imageDescription||''}}
function clearManuscriptImageSelection(){hideManuscriptImageDescription();$$('.manuscript-image-wrap.image-selected').forEach(wrap=>wrap.classList.remove('image-selected'));$$('.manuscript-image-row.image-row-selected').forEach(row=>row.classList.remove('image-row-selected'));state.selectedManuscriptImageId=null;state.selectedManuscriptImageRowId=null;renderManuscriptImageInspector()}
function selectManuscriptImage(wrap,{openPanel=true}={}){if(!wrap?.classList.contains('manuscript-image-wrap'))return;$$('.manuscript-image-wrap.image-selected').forEach(row=>row.classList.remove('image-selected'));$$('.manuscript-image-row.image-row-selected').forEach(row=>row.classList.remove('image-row-selected'));wrap.classList.add('image-selected');state.selectedManuscriptImageId=wrap.dataset.blockId;state.selectedManuscriptImageRowId=null;try{getSelection()?.removeAllRanges()}catch{}hideSelectionToolbar();if(openPanel){const panel=$('#manuscriptImagePanel'),button=$('#manuscriptImageBtn');closeCheckpointPanel();closeCutsPanel();closeCommentsPanel();closeMarkupPanel();closeManuscriptReviewsPanel();panel?.classList.remove('hidden');button?.classList.add('active');button?.setAttribute('aria-pressed','true')}renderManuscriptImageInspector()}
function bindManuscriptImageWrap(wrap){const figure=wrap.querySelector('.manuscript-image-figure');if(!figure)return;figure.onclick=event=>{event.stopPropagation();selectManuscriptImage(wrap)};figure.onfocus=()=>selectManuscriptImage(wrap);figure.onmouseenter=()=>queueManuscriptImageDescription(wrap);figure.onmouseleave=hideManuscriptImageDescription;figure.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();selectManuscriptImage(wrap);return}if((event.key==='Backspace'||event.key==='Delete')&&!event.metaKey&&!event.ctrlKey&&!event.altKey){event.preventDefault();event.stopPropagation();removeManuscriptImageWrap(wrap)}};figure.ondragstart=event=>{hideManuscriptImageDescription();selectManuscriptImage(wrap);event.dataTransfer?.setData('application/x-breadmaker-manuscript-image',String(wrap.dataset.blockId));if(event.dataTransfer)event.dataTransfer.effectAllowed='move'};figure.ondragend=hideManuscriptImageDropIndicator}
function manuscriptImageFileAllowed(file){const type=String(file?.type||'').toLowerCase(),name=String(file?.name||'');if(runtimeSupports('hosted_projects'))return type?['image/png','image/jpeg','image/webp'].includes(type):/\.(png|jpe?g|webp)$/i.test(name);return type.startsWith('image/')||/\.(png|jpe?g|webp|gif|avif|bmp)$/i.test(name)}
function manuscriptImageFileFromTransfer(dt){const files=[...(dt?.files||[])];for(const item of [...(dt?.items||[])]){if(item.kind==='file'){const file=item.getAsFile?.();if(file&&!files.includes(file))files.push(file)}}return files.find(manuscriptImageFileAllowed)||null}
function manuscriptTransferHasImage(dt){if(manuscriptImageFileFromTransfer(dt))return true;return [...(dt?.items||[])].some(item=>{if(item.kind!=='file')return false;const type=String(item.type||'').toLowerCase();if(!type)return true;return runtimeSupports('hosted_projects')?['image/png','image/jpeg','image/webp'].includes(type):type.startsWith('image/')})}
function imageDropPlacement(wrap,event){const rect=wrap.getBoundingClientRect();return event.clientY<rect.top+rect.height/2?'before':'after'}
function manuscriptImageRowBoundaryAnchor(wrap,placement){const row=imageRowForWrap(wrap);if(!row)return{target_block_id:wrap.dataset.blockId,target_wrap:wrap,placement,offset:0};const members=imageRowWraps(row),target=placement==='before'?members[0]:members.at(-1);return{target_block_id:target.dataset.blockId,target_wrap:target,placement,offset:0,row_wrap:row}}
function manuscriptImageDropAnchor(event,wrap,movingId=''){
  if(!wrap)return null;
  if(wrap.classList.contains('manuscript-image-wrap')){
    const rect=wrap.getBoundingClientRect(),row=imageRowForWrap(wrap),members=row?imageRowWraps(row):[wrap],topEdge=rect.top+rect.height*.22,bottomEdge=rect.bottom-rect.height*.22;
    if(event.clientY<=topEdge)return manuscriptImageRowBoundaryAnchor(wrap,'before');
    if(event.clientY>=bottomEdge)return manuscriptImageRowBoundaryAnchor(wrap,'after');
    const sameRow=!!(row&&members.some(member=>String(member.dataset.blockId)===String(movingId))),canJoin=sameRow||members.length<4;
    if(canJoin){const placement=event.clientX<rect.left+rect.width/2?'row_before':'row_after';return{target_block_id:wrap.dataset.blockId,target_wrap:wrap,placement,offset:0,row_wrap:row}}
    return manuscriptImageRowBoundaryAnchor(wrap,event.clientY<rect.top+rect.height/2?'before':'after');
  }
  const placement=imageDropPlacement(wrap,event);return{target_block_id:wrap.dataset.blockId,target_wrap:wrap,placement,offset:0};
}
let manuscriptImageDropIndicator=null;
function hideManuscriptImageDropIndicator(){manuscriptImageDropIndicator?.remove();manuscriptImageDropIndicator=null}
function showManuscriptImageDropIndicator(event,wrap,anchor){hideManuscriptImageDropIndicator();if(!wrap||!anchor)return;if(anchor.placement==='row_before'||anchor.placement==='row_after'){const rect=wrap.querySelector('.manuscript-image-figure')?.getBoundingClientRect()||wrap.getBoundingClientRect(),line=document.createElement('div');line.className='manuscript-image-row-drop-indicator';line.style.left=`${Math.round((anchor.placement==='row_before'?rect.left:rect.right)-1)}px`;line.style.top=`${Math.round(rect.top)}px`;line.style.height=`${Math.max(24,Math.round(rect.height))}px`;document.body.appendChild(line);manuscriptImageDropIndicator=line;return}const target=anchor.row_wrap||anchor.target_wrap||wrap,rect=target.getBoundingClientRect(),line=document.createElement('div');line.className='manuscript-image-drop-indicator';line.style.left=`${Math.round(rect.left)}px`;line.style.width=`${Math.max(20,Math.round(rect.width))}px`;line.style.top=`${Math.round((anchor.placement==='before'?rect.top:rect.bottom)-1)}px`;document.body.appendChild(line);manuscriptImageDropIndicator=line}
async function applyManuscriptImageDrop(movingId,file,anchor,contextWrap=null){
  if(!anchor||(!movingId&&!file))return;
  try{
    if(movingId){
      if(String(movingId)===String(anchor.target_block_id)&&!anchor.placement.startsWith('row_'))return;
      await flushSave();if(anchor.target_wrap?.isConnected)anchor.target_block_id=anchor.target_wrap.dataset.blockId;
      const movingWrap=manuscriptImageWrapById(movingId),chapterId=entityId(movingWrap?.dataset.chapterId)||entityId(contextWrap?.dataset.chapterId)||0;
      const moved=await withStructuralUndo('Move manuscript image',()=>api(`/api/manuscript/images/${encodeURIComponent(movingId)}/move`,{method:'POST',body:JSON.stringify({target_block_id:anchor.target_block_id,placement:anchor.placement,offset:0})}),{view:'manuscript',chapterId,documentId:state.activeDocumentId,manuscriptViewMode:state.viewMode});
      for(const[cid,revision]of Object.entries(moved.chapter_revisions||{}))state.chapterRevisions.set(entityId(cid),revision);await reloadManuscriptView();const selected=manuscriptImageWrapById(movingId);if(selected)selectManuscriptImage(selected);
    }else await addManuscriptImageFile(file,anchor);
  }catch(error){toast(error.message||i18nText('manuscript.image_move_failed'),5000)}
}
function manuscriptImageDragOver(event,wrap){
  const moving=event.dataTransfer?.types?.includes?.('application/x-breadmaker-manuscript-image'),hasFile=manuscriptTransferHasImage(event.dataTransfer);if(!moving&&!hasFile)return;
  const movingId=event.dataTransfer?.getData('application/x-breadmaker-manuscript-image')||(moving?String(state.selectedManuscriptImageId||''):'');event.preventDefault();if(event.dataTransfer)event.dataTransfer.dropEffect=moving?'move':'copy';
  const anchor=manuscriptImageDropAnchor(event,wrap,movingId);showManuscriptImageDropIndicator(event,wrap,anchor)
}
function manuscriptImageDragLeave(event,wrap){if(event.relatedTarget&&wrap.contains(event.relatedTarget))return;hideManuscriptImageDropIndicator()}
async function manuscriptImageDrop(event,wrap){
  const movingId=event.dataTransfer?.getData('application/x-breadmaker-manuscript-image'),file=manuscriptImageFileFromTransfer(event.dataTransfer);if(!movingId&&!file)return;
  event.preventDefault();event.stopPropagation();const anchor=manuscriptImageDropAnchor(event,wrap,movingId||'');hideManuscriptImageDropIndicator();await applyManuscriptImageDrop(movingId,file,anchor,wrap)
}
function manuscriptImageEndAnchor(){const wraps=$$('#editor .manuscript-block-wrap').filter(row=>!row.classList.contains('scene-gap-hidden'));const wrap=wraps.at(-1);return wrap?{target_block_id:wrap.dataset.blockId,target_wrap:wrap,placement:'after',offset:0}:null}
function showManuscriptImageEndDropIndicator(anchor){hideManuscriptImageDropIndicator();if(!anchor?.target_wrap)return;const editor=$('#editor'),editorRect=editor?.getBoundingClientRect(),targetRect=anchor.target_wrap.getBoundingClientRect(),line=document.createElement('div');line.className='manuscript-image-drop-indicator manuscript-image-end-drop-indicator';line.style.left=`${Math.round(editorRect?.left??targetRect.left)}px`;line.style.width=`${Math.max(20,Math.round(editorRect?.width??targetRect.width))}px`;line.style.top=`${Math.round(targetRect.bottom+3)}px`;document.body.appendChild(line);manuscriptImageDropIndicator=line}
function wireManuscriptImageEndDropTarget(){
  const paper=$('#manuscriptPaper');if(!paper||paper.dataset.imageEndDropBound==='1')return;
  paper.dataset.imageEndDropBound='1';
  // A single delegate covers every existing and newly inserted block, including
  // the members of image rows, without adding listeners to thousands of paragraphs.
  paper.addEventListener('dragover',event=>{
    const wrap=event.target.closest?.('.manuscript-block-wrap');
    if(wrap){manuscriptImageDragOver(event,wrap);return}
    const moving=event.dataTransfer?.types?.includes?.('application/x-breadmaker-manuscript-image'),hasFile=manuscriptTransferHasImage(event.dataTransfer);
    if(!moving&&!hasFile)return;
    const anchor=manuscriptImageEndAnchor();if(!anchor)return;
    const rect=anchor.target_wrap.getBoundingClientRect();if(event.clientY<rect.bottom)return;
    event.preventDefault();if(event.dataTransfer)event.dataTransfer.dropEffect=moving?'move':'copy';
    showManuscriptImageEndDropIndicator(anchor)
  });
  paper.addEventListener('dragleave',event=>{
    const wrap=event.target.closest?.('.manuscript-block-wrap');
    if(wrap)manuscriptImageDragLeave(event,wrap);
    else if(!event.relatedTarget||!paper.contains(event.relatedTarget))hideManuscriptImageDropIndicator()
  });
  paper.addEventListener('drop',async event=>{
    const wrap=event.target.closest?.('.manuscript-block-wrap');
    if(wrap){await manuscriptImageDrop(event,wrap);return}
    const movingId=event.dataTransfer?.getData('application/x-breadmaker-manuscript-image'),file=manuscriptImageFileFromTransfer(event.dataTransfer);
    if(!movingId&&!file)return;
    const anchor=manuscriptImageEndAnchor();if(!anchor)return;
    const rect=anchor.target_wrap.getBoundingClientRect();if(event.clientY<rect.bottom)return;
    event.preventDefault();event.stopPropagation();hideManuscriptImageDropIndicator();
    await applyManuscriptImageDrop(movingId,file,anchor,anchor.target_wrap)
  })
}
wireManuscriptImageEndDropTarget();
function manuscriptImageAnchorFromRange(range){try{if(!range?.collapsed||!range.startContainer?.isConnected)return null;const node=range.startContainer.nodeType===Node.ELEMENT_NODE?range.startContainer:range.startContainer.parentElement,prose=node?.closest?.('.manuscript-block');if(!prose||!$('#editor')?.contains(prose))return null;const wrap=prose.closest('.manuscript-block-wrap');return{target_block_id:wrap.dataset.blockId,target_wrap:wrap,placement:'at_offset',offset:offsetIn(prose,range.startContainer,range.startOffset)}}catch{return null}}
function manuscriptImageInsertAnchor(){
  try{const selection=getSelection();if(selection?.rangeCount){const current=manuscriptImageAnchorFromRange(selection.getRangeAt(0));if(current)return current}}catch{}
  const remembered=manuscriptImageAnchorFromRange(state.lastManuscriptRange);if(remembered)return remembered;
  const selectedImage=selectedManuscriptImageWrap(),selectedRow=selectedManuscriptImageRow()||imageRowForWrap(selectedImage);if(selectedRow){const last=imageRowWraps(selectedRow).at(-1);if(last)return{target_block_id:last.dataset.blockId,target_wrap:last,placement:'after',offset:0}}if(selectedImage)return{target_block_id:selectedImage.dataset.blockId,target_wrap:selectedImage,placement:'after',offset:0};
  const wrap=activeManuscriptWrap()||$('.manuscript-block-wrap');return wrap?{target_block_id:wrap.dataset.blockId,target_wrap:wrap,placement:'after',offset:0}:null;
}
async function uploadManuscriptImageAsset(file){if(!file)throw new Error(i18nText('manuscript.image_upload_failed'));const fd=new FormData();fd.append('file',file,file.name||'pasted-image');return api('/api/assets',{method:'POST',body:fd})}
async function insertManuscriptImageReference(image,anchor=null,label='Paste manuscript image'){anchor=anchor||manuscriptImageInsertAnchor();if(!anchor){toast('Place the cursor in the manuscript first.');return}if(image.project_id&&state.project?.id&&String(image.project_id)!==String(state.project.id)){toast('Copy images within the same project.');return}await flushSave();if(anchor.target_wrap?.isConnected)anchor.target_block_id=anchor.target_wrap.dataset.blockId;const payload={image_path:image.image_path,target_block_id:anchor.target_block_id,placement:anchor.placement||'at_offset',offset:anchor.offset||0,image_width:Math.max(5,Math.min(100,Number(image.image_width)||100)),image_footer:String(image.image_footer||''),image_description:String(image.image_description||'')};const inserted=await withStructuralUndo(label,()=>api('/api/manuscript/images/insert',{method:'POST',body:JSON.stringify(payload)}),{view:'manuscript',chapterId:entityId(manuscriptImageWrapById(anchor.target_block_id)?.dataset.chapterId)||entityId(activeManuscriptWrap()?.dataset.chapterId)||null,documentId:state.activeDocumentId,manuscriptViewMode:state.viewMode});if(inserted.revision)state.chapterRevisions.set(entityId(inserted.chapter_id),inserted.revision);await reloadManuscriptView();const wrap=manuscriptImageWrapById(inserted.block_id);if(wrap)selectManuscriptImage(wrap)}
async function addManuscriptImageFile(file,anchor=null){const uploaded=await uploadManuscriptImageAsset(file);return insertManuscriptImageReference({image_path:uploaded.path,image_width:100,image_footer:'',image_description:''},anchor,'Add manuscript image')}
function chooseManuscriptImage(mode='add'){state.manuscriptImageFileMode=mode;const input=$('#manuscriptImageFileInput');if(input){input.value='';input.click()}}
function updateSelectedManuscriptImage(mutator){const wrap=selectedManuscriptImageWrap();if(!wrap)return;mutator(wrap);markDirty(entityId(wrap.dataset.chapterId));renderManuscriptImageInspector()}
function closeManuscriptImagePanel(){const panel=$('#manuscriptImagePanel'),button=$('#manuscriptImageBtn');panel?.classList.add('hidden');button?.classList.remove('active');button?.setAttribute('aria-pressed','false');clearManuscriptImageSelection()}
const manuscriptReviewsWorkspace={filter:'open',view:'list',reviewId:null,snapshotId:null,snapshot:null,feedback:null,selectedKey:null,completedOpen:false,panelOpen:false,restored:false};
const manuscriptReviewPayloadCache=new Map();
let manuscriptReviewHighlightNames=[];
let manuscriptReviewHoverTimer=null,manuscriptReviewHoverCard=null,manuscriptReviewHoverSource=null,manuscriptReviewHoverBlock=null,manuscriptReviewHoverKey=null;
let manuscriptReviewHitZones=[];
let manuscriptReviewRangeCache=new Map(),manuscriptReviewDirtyBlocks=new Set(),manuscriptReviewFullInvalidation=true,manuscriptReviewRepaintTextCache=new Map();
let manuscriptReviewSnapshotMapCache={snapshotId:null,blocks:null,map:new Map()};
function manuscriptReviewsPanelOpen(){return !$('#manuscriptReviewsPanel')?.classList.contains('hidden')}
function manuscriptReviewRoundRows(){
  const rows=[];
  for(const review of state.reviews||[])for(const round of review.rounds||[])rows.push({review,round});
  const rank=status=>status==='open'?0:status==='paused'?1:2;
  return rows.sort((a,b)=>rank(a.round.status)-rank(b.round.status)||String(b.round.created_at||'').localeCompare(String(a.round.created_at||''))||(+b.round.round_number||0)-(+a.round.round_number||0));
}
function manuscriptReviewFilteredRows(){const filter=manuscriptReviewsWorkspace.filter||'open';return manuscriptReviewRoundRows().filter(({round})=>filter==='all'||(filter==='open'&&['open','paused'].includes(String(round.status||'')))||(filter==='closed'&&String(round.status||'')==='closed'))}
function manuscriptReviewStatusLabel(status){return i18nText(status==='paused'?'reviews.status_paused':status==='closed'?'reviews.status_closed':'reviews.status_open')}
function manuscriptReviewCountText(round){const parts=[],comments=+round.comment_count||0,suggestions=+round.suggestion_count||0,highlights=+round.highlight_count||0;if(comments)parts.push(i18nText(comments===1?'reviews.manuscript_comment_count_one':'reviews.manuscript_comments_count',{count:i18nNumber(comments)}));if(suggestions)parts.push(i18nText(suggestions===1?'reviews.manuscript_suggestion_count_one':'reviews.manuscript_suggestions_count',{count:i18nNumber(suggestions)}));if(highlights)parts.push(i18nText(highlights===1?'reviews.manuscript_highlight_count_one':'reviews.manuscript_highlights_count',{count:i18nNumber(highlights)}));return parts.join(' · ')||i18nText('reviews.manuscript_no_inline_feedback')}
function manuscriptReviewParticipantSummary(review){const participants=(review?.participants||[]).filter(p=>p.status!=='revoked');if(!participants.length)return'';if(participants.length===1)return participants[0].display_name||'';return `${participants[0].display_name||''} +${i18nNumber(participants.length-1)}`}
function manuscriptReviewsLocalStateKey(){return `breadmaker-manuscript-reviews-ui:${currentUserIdentity()||'user'}:${currentProjectIdentity()||'project'}`}
function manuscriptReviewsUIValue(){return{filter:manuscriptReviewsWorkspace.filter,view:manuscriptReviewsWorkspace.view,review_id:manuscriptReviewsWorkspace.reviewId,snapshot_id:manuscriptReviewsWorkspace.snapshotId,panel_open:!!manuscriptReviewsWorkspace.panelOpen}}
function persistManuscriptReviewsUI(){const value=manuscriptReviewsUIValue();try{localStorage.setItem(manuscriptReviewsLocalStateKey(),JSON.stringify(value))}catch{}api('/api/ui-state/manuscript-reviews',{method:'PUT',body:JSON.stringify({value})}).catch(console.warn)}
async function restoreManuscriptReviewsUI(preloaded=null){if(manuscriptReviewsWorkspace.restored)return;manuscriptReviewsWorkspace.restored=true;try{const server=(preloaded&&Object.prototype.hasOwnProperty.call(preloaded,'manuscript-reviews')?preloaded['manuscript-reviews']:(await api('/api/ui-state/manuscript-reviews')).value)||{};let local={};try{local=JSON.parse(localStorage.getItem(manuscriptReviewsLocalStateKey())||'{}')||{}}catch{}const value={...server,...local};if(['open','all','closed'].includes(value.filter))manuscriptReviewsWorkspace.filter=value.filter;manuscriptReviewsWorkspace.panelOpen=value.panel_open===true;const review=reviewById(value.review_id),round=(review?.rounds||[]).find(row=>String(row.id)===String(value.snapshot_id));if(value.view==='detail'&&review&&round){manuscriptReviewsWorkspace.view='detail';manuscriptReviewsWorkspace.reviewId=review.id;manuscriptReviewsWorkspace.snapshotId=round.id}else if(value.view==='detail'){manuscriptReviewsWorkspace.view='list';manuscriptReviewsWorkspace.reviewId=null;manuscriptReviewsWorkspace.snapshotId=null}}catch(error){console.warn('Could not restore Manuscript Reviews UI state',error)}}
function clearManuscriptReviewHover(){clearTimeout(manuscriptReviewHoverTimer);manuscriptReviewHoverTimer=null;manuscriptReviewHoverCard?.remove();manuscriptReviewHoverCard=null;manuscriptReviewHoverSource=null;manuscriptReviewHoverBlock=null;manuscriptReviewHoverKey=null}
function clearManuscriptReviewAnnotations({invalidateCache=true}={}){
  clearManuscriptReviewHover();manuscriptReviewHitZones=[];if(invalidateCache){manuscriptReviewRangeCache.clear();manuscriptReviewDirtyBlocks.clear();manuscriptReviewFullInvalidation=true}
  if(globalThis.CSS?.highlights){for(const name of ['manuscript-review-comments','manuscript-review-suggestion-delete','manuscript-review-suggestion-replace','manuscript-review-focus'])CSS.highlights.delete(name);for(const name of manuscriptReviewHighlightNames)CSS.highlights.delete(name);manuscriptReviewHighlightNames=[]}
  $('#manuscriptReviewHighlightStyles')?.remove();$$('.manuscript-review-gutter-marker,.manuscript-review-proposal-decoration').forEach(node=>node.remove())
}
function closeManuscriptReviewsPanel({persist=true}={}){const panel=$('#manuscriptReviewsPanel'),button=$('#manuscriptReviewsBtn');panel?.classList.add('hidden');button?.classList.remove('active');button?.setAttribute('aria-pressed','false');manuscriptReviewsWorkspace.panelOpen=false;clearManuscriptReviewAnnotations();if(persist&&manuscriptReviewsWorkspace.restored)persistManuscriptReviewsUI()}
function renderManuscriptReviewsList(){
  const body=$('#manuscriptReviewsPanelBody'),title=$('#manuscriptReviewsPanelTitle');if(!body)return;if(title)title.textContent=i18nText('reviews.title');manuscriptReviewsWorkspace.view='list';manuscriptReviewsWorkspace.snapshot=null;manuscriptReviewsWorkspace.feedback=null;manuscriptReviewsWorkspace.selectedKey=null;clearManuscriptReviewAnnotations();
  const rows=manuscriptReviewFilteredRows(),filter=manuscriptReviewsWorkspace.filter;
  const filters=['open','all','closed'].map(value=>`<button type="button" class="manuscript-review-filter ${filter===value?'active':''}" data-manuscript-review-filter="${value}">${escapeHtml(i18nText(`reviews.manuscript_filter_${value}`))}</button>`).join('');
  const list=rows.map(({review,round})=>`<button type="button" class="manuscript-review-row" data-manuscript-review-open="${escapeHtml(review.id)}" data-manuscript-review-round="${escapeHtml(round.id)}"><span class="manuscript-review-row-main"><b>${escapeHtml(review.name||i18nText('reviews.title'))}</b><span>${escapeHtml(i18nText('reviews.round_number',{number:i18nNumber(round.round_number||1)}))} · ${escapeHtml(manuscriptReviewStatusLabel(round.status))}</span><small>${escapeHtml(manuscriptReviewCountText(round))}</small></span>${manuscriptReviewParticipantSummary(review)?`<small class="manuscript-review-row-people">${escapeHtml(manuscriptReviewParticipantSummary(review))}</small>`:''}</button>`).join('');
  const empty=filter==='open'?i18nText('reviews.manuscript_no_open_reviews'):filter==='closed'?i18nText('reviews.manuscript_no_closed_reviews'):i18nText('reviews.manuscript_no_reviews');
  body.innerHTML=`<div class="manuscript-review-list-tools"><div class="manuscript-review-filter-group">${filters}</div></div><div class="manuscript-review-list">${list||`<div class="manuscript-panel-empty"><b>${escapeHtml(empty)}</b></div>`}</div>`;
  $$('[data-manuscript-review-filter]',body).forEach(button=>button.onclick=()=>{manuscriptReviewsWorkspace.filter=button.dataset.manuscriptReviewFilter;persistManuscriptReviewsUI();renderManuscriptReviewsList()});
  $$('[data-manuscript-review-open]',body).forEach(button=>button.onclick=()=>openManuscriptReviewRound(button.dataset.manuscriptReviewOpen,button.dataset.manuscriptReviewRound).catch(error=>toast(error.message,6000)))
}
function manuscriptReviewRoundFeedback(){const sid=String(manuscriptReviewsWorkspace.snapshotId||''),payload=manuscriptReviewsWorkspace.feedback||{},take=rows=>(rows||[]).filter(item=>String(item.snapshot_id||'')===sid);return{highlights:take(payload.highlights),comments:take(payload.comments),suggestions:take(payload.suggestions),forms:take(payload.feedback_forms)}}
function manuscriptReviewSnapshotBlockMap(){const snapshot=manuscriptReviewsWorkspace.snapshot,blocks=snapshot?.blocks||[],snapshotId=String(snapshot?.id||'');if(manuscriptReviewSnapshotMapCache.snapshotId===snapshotId&&manuscriptReviewSnapshotMapCache.blocks===blocks)return manuscriptReviewSnapshotMapCache.map;const map=new Map(blocks.map((block,index)=>[String(block.source_block_id),{...block,index}]));manuscriptReviewSnapshotMapCache={snapshotId,blocks,map};return map}
function manuscriptReviewLocation(item){const snapshot=manuscriptReviewsWorkspace.snapshot,blockMap=manuscriptReviewSnapshotBlockMap(),block=blockMap.get(String(item.start_block_id||''));if(!block)return i18nText('reviews.manuscript_location_unknown');const chapter=(snapshot?.chapters||[]).find(row=>entityId(row.source_chapter_id)===entityId(block.source_chapter_id)),scene=(snapshot?.scenes||[]).find(row=>entityId(row.source_scene_id)===entityId(block.source_scene_id));return [chapter?.title,scene?.title].filter(Boolean).join(' · ')||i18nText('reviews.manuscript_location_manuscript')}
function manuscriptReviewEntryKey(kind,item){return `${kind}:${item.id}`}
function manuscriptReviewEntries(scope='open'){
  const feedback=manuscriptReviewRoundFeedback(),blockMap=manuscriptReviewSnapshotBlockMap(),rows=[...feedback.highlights.map(item=>({kind:'highlight',item})),...feedback.comments.map(item=>({kind:'comment',item})),...feedback.suggestions.map(item=>({kind:'suggestion',item}))];
  const filtered=rows.filter(({item})=>scope==='all'||(scope==='open'?String(item.status||'open')==='open':String(item.status||'open')!=='open'));
  return filtered.sort((a,b)=>{const aa=blockMap.get(String(a.item.start_block_id||'')),bb=blockMap.get(String(b.item.start_block_id||''));return (aa?.index??999999)-(bb?.index??999999)||(+a.item.start_offset||0)-(+b.item.start_offset||0)||String(a.item.created_at||'').localeCompare(String(b.item.created_at||''))})
}
function manuscriptReviewItemLabel(kind,item){if(kind==='highlight')return item.marker_name||i18nText('reviews.highlight');if(kind==='comment')return i18nText('reviews.comment');return i18nText('reviews.suggestion')}
function manuscriptReviewItemBody(kind,item){if(kind==='comment')return String(item.body||'');if(kind==='suggestion')return item.operation==='delete'?i18nText('reviews.suggestion_delete'):String(item.proposed_text||'');return String(item.selected_text||'')}
function manuscriptReviewFeedbackCardHtml(kind,item,{completed=false}={}){const key=manuscriptReviewEntryKey(kind,item),selected=!completed&&key===manuscriptReviewsWorkspace.selectedKey,status=String(item.status||'open'),statusText=status==='open'?'':` · ${i18nText(status==='resolved'?'reviews.status_resolved':`reviews.suggestion_status_${status}`)}`,mainTag=completed?'div':'button',mainAttrs=completed?'':` type="button" data-manuscript-review-navigate="${escapeHtml(key)}"`;return `<div class="manuscript-review-feedback-card ${completed?'completed':''} ${selected?'active':''}" data-manuscript-review-feedback="${escapeHtml(key)}"><${mainTag} class="manuscript-review-feedback-main"${mainAttrs}><span class="manuscript-review-feedback-head"><b>${escapeHtml(manuscriptReviewItemLabel(kind,item))}</b><small>${escapeHtml(item.participant_name||'')}${escapeHtml(statusText)}</small></span><span class="manuscript-review-feedback-location">${escapeHtml(manuscriptReviewLocation(item))}</span>${item.selected_text?`<span class="manuscript-review-feedback-selection">${escapeHtml(item.selected_text)}</span>`:''}${manuscriptReviewItemBody(kind,item)&&manuscriptReviewItemBody(kind,item)!==item.selected_text?`<span class="manuscript-review-feedback-body">${escapeHtml(manuscriptReviewItemBody(kind,item))}</span>`:''}</${mainTag}><button type="button" class="manuscript-item-more manuscript-review-feedback-more" data-manuscript-review-more="${escapeHtml(key)}" aria-label="${escapeHtml(i18nText('reviews.more_actions'))}">⋮</button></div>`}
function openManuscriptReviewWorkspace(review){closeManuscriptReviewsPanel();setView('reviews');state.currentReviewId=review.id;persistActiveReview(review.id);renderReviews()}
function manuscriptReviewDetailMenuItems(review,round){return[{label:i18nText(String(round.status||'')==='closed'?'reviews.reopen_round':'reviews.close_round'),action:()=>manuscriptReviewTransitionRound(review,round).catch(error=>toast(error.message,6000))},{separator:true},{label:i18nText('reviews.manuscript_open_in_reviews'),action:()=>openManuscriptReviewWorkspace(review)}]}
function openManuscriptReviewDetailMenu(event,review,round){event.preventDefault();event.stopPropagation();const rect=event.currentTarget.getBoundingClientRect();openContextMenu(rect.left,rect.bottom+4,manuscriptReviewDetailMenuItems(review,round),{anchorRect:rect})}
function renderManuscriptReviewDetailShell(review,round){
  const body=$('#manuscriptReviewsPanelBody'),title=$('#manuscriptReviewsPanelTitle');if(!body||!review||!round)return;if(title)title.textContent=i18nText('reviews.title');
  body.innerHTML=`<div class="manuscript-review-detail-head"><button id="manuscriptReviewBack" type="button" class="bare-button manuscript-review-back">‹ ${escapeHtml(i18nText('reviews.manuscript_back_to_reviews'))}</button><div class="manuscript-review-detail-heading-row"><div class="manuscript-review-detail-title"><b>${escapeHtml(review.name)}</b><span>${escapeHtml(i18nText('reviews.round_number',{number:i18nNumber(round.round_number||1)}))} · ${escapeHtml(manuscriptReviewStatusLabel(round.status))}</span></div><button id="manuscriptReviewDetailMore" type="button" class="manuscript-item-more manuscript-review-detail-more" aria-label="${escapeHtml(i18nText('reviews.more_actions'))}">⋮</button></div></div><div class="manuscript-review-feedback-list manuscript-review-feedback-pending" aria-busy="true"></div>`;
  $('#manuscriptReviewBack').onclick=()=>{renderManuscriptReviewsList();persistManuscriptReviewsUI()};$('#manuscriptReviewDetailMore').onclick=event=>openManuscriptReviewDetailMenu(event,review,round)
}
function manuscriptReviewPayloadCacheKey(reviewId,snapshotId){return `${String(reviewId)}:${String(snapshotId)}`}

function renderManuscriptReviewDetail(){
  const body=$('#manuscriptReviewsPanelBody'),title=$('#manuscriptReviewsPanelTitle'),review=reviewById(manuscriptReviewsWorkspace.reviewId),snapshot=manuscriptReviewsWorkspace.snapshot;if(!body||!review||!snapshot)return renderManuscriptReviewsList();if(title)title.textContent=i18nText('reviews.title');manuscriptReviewsWorkspace.view='detail';
  const entries=manuscriptReviewEntries('open'),completedEntries=manuscriptReviewEntries('completed'),selectedIndex=entries.findIndex(entry=>manuscriptReviewEntryKey(entry.kind,entry.item)===manuscriptReviewsWorkspace.selectedKey),round=(review.rounds||[]).find(row=>String(row.id)===String(snapshot.id))||snapshot,forms=manuscriptReviewRoundFeedback().forms||[];
  if(manuscriptReviewsWorkspace.selectedKey&&!entries.some(entry=>manuscriptReviewEntryKey(entry.kind,entry.item)===manuscriptReviewsWorkspace.selectedKey))manuscriptReviewsWorkspace.selectedKey=null;
  const cards=entries.map(({kind,item})=>manuscriptReviewFeedbackCardHtml(kind,item)).join(''),completedCards=completedEntries.map(({kind,item})=>manuscriptReviewFeedbackCardHtml(kind,item,{completed:true})).join('');
  const completedSection=completedEntries.length?`<div class="manuscript-review-completed-section"><button id="manuscriptReviewCompletedToggle" type="button" class="manuscript-review-completed-toggle" aria-expanded="${manuscriptReviewsWorkspace.completedOpen?'true':'false'}"><span>${escapeHtml(i18nText('reviews.participant_status_completed'))}</span><span>${i18nNumber(completedEntries.length)}</span><svg class="view-menu-chevron" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4"/></svg></button>${manuscriptReviewsWorkspace.completedOpen?`<div class="manuscript-review-completed-list">${completedCards}</div>`:''}</div>`:'';
  body.innerHTML=`<div class="manuscript-review-detail-head"><button id="manuscriptReviewBack" type="button" class="bare-button manuscript-review-back">‹ ${escapeHtml(i18nText('reviews.manuscript_back_to_reviews'))}</button><div class="manuscript-review-detail-heading-row"><div class="manuscript-review-detail-title"><b>${escapeHtml(review.name)}</b><span>${escapeHtml(i18nText('reviews.round_number',{number:i18nNumber(snapshot.round_number||1)}))} · ${escapeHtml(manuscriptReviewStatusLabel(round.status))}</span></div><button id="manuscriptReviewDetailMore" type="button" class="manuscript-item-more manuscript-review-detail-more" aria-label="${escapeHtml(i18nText('reviews.more_actions'))}">⋮</button></div></div>${forms.length?`<button id="manuscriptReviewQuestions" class="full-soft manuscript-review-questions" type="button">${escapeHtml(i18nText('reviews.manuscript_questions_feedback'))} <span>${i18nNumber(forms.length)}</span></button>`:''}<div class="manuscript-review-navigation"><span>${escapeHtml(i18nText('reviews.feedback'))}</span><div><button id="manuscriptReviewPrev" class="bare-button" type="button" aria-label="${escapeHtml(i18nText('reviews.response_previous'))}">↑</button><span id="manuscriptReviewCounter">${entries.length&&selectedIndex>=0?`${i18nNumber(selectedIndex+1)} / ${i18nNumber(entries.length)}`:`0 / ${i18nNumber(entries.length)}`}</span><button id="manuscriptReviewNext" class="bare-button" type="button" aria-label="${escapeHtml(i18nText('reviews.response_next'))}">↓</button></div></div><div class="manuscript-review-feedback-list">${cards||`<div class="manuscript-panel-empty manuscript-review-active-empty"><b>${escapeHtml(i18nText('reviews.manuscript_no_feedback_for_filter'))}</b></div>`}${completedSection}</div>`;
  $('#manuscriptReviewBack').onclick=()=>{renderManuscriptReviewsList();persistManuscriptReviewsUI()};
  $('#manuscriptReviewDetailMore').onclick=event=>openManuscriptReviewDetailMenu(event,review,round);
  $('#manuscriptReviewQuestions')?.addEventListener('click',openManuscriptReviewQuestionsModal);
  $$('[data-manuscript-review-navigate]',body).forEach(button=>button.onclick=()=>selectManuscriptReviewFeedback(button.dataset.manuscriptReviewNavigate,true).catch(error=>toast(error.message,6000)));
  $$('[data-manuscript-review-more]',body).forEach(button=>button.onclick=event=>openManuscriptReviewItemMenu(event,button.dataset.manuscriptReviewMore));
  $('#manuscriptReviewCompletedToggle')?.addEventListener('click',()=>{manuscriptReviewsWorkspace.completedOpen=!manuscriptReviewsWorkspace.completedOpen;renderManuscriptReviewDetail()});
  $('#manuscriptReviewPrev').disabled=!entries.length;$('#manuscriptReviewNext').disabled=!entries.length;$('#manuscriptReviewPrev').onclick=()=>navigateManuscriptReviewFeedback(-1);$('#manuscriptReviewNext').onclick=()=>navigateManuscriptReviewFeedback(1);
  if(manuscriptReviewsWorkspace.selectedKey)requestAnimationFrame(()=>body.querySelector('.manuscript-review-feedback-card.active')?.scrollIntoView({block:'nearest'}));
  applyManuscriptReviewAnnotations()
}
async function openManuscriptReviewRound(reviewId,snapshotId,{preserveContext=false,forceRefresh=false}={}){
  const review=reviewById(reviewId);if(!review)return;const round=(review.rounds||[]).find(row=>String(row.id)===String(snapshotId));if(!round)return;const same=String(manuscriptReviewsWorkspace.reviewId||'')===String(reviewId)&&String(manuscriptReviewsWorkspace.snapshotId||'')===String(snapshotId),selected=preserveContext&&same?manuscriptReviewsWorkspace.selectedKey:null,key=manuscriptReviewPayloadCacheKey(reviewId,snapshotId),cached=manuscriptReviewPayloadCache.get(key);manuscriptReviewsWorkspace.view='detail';manuscriptReviewsWorkspace.reviewId=reviewId;manuscriptReviewsWorkspace.snapshotId=snapshotId;manuscriptReviewsWorkspace.selectedKey=selected;clearManuscriptReviewAnnotations();
  if(cached){manuscriptReviewsWorkspace.snapshot=cached.snapshot;manuscriptReviewsWorkspace.feedback=cached.feedback;renderManuscriptReviewDetail()}else{manuscriptReviewsWorkspace.snapshot=null;manuscriptReviewsWorkspace.feedback=null;renderManuscriptReviewDetailShell(review,round)}
  if(cached&&!forceRefresh&&Date.now()-cached.cachedAt<2000){persistManuscriptReviewsUI();return}
  const payload=await api(`/api/reviews/${encodeURIComponent(reviewId)}/manuscript-round?snapshot_id=${encodeURIComponent(snapshotId)}`);if(String(manuscriptReviewsWorkspace.reviewId)!==String(reviewId)||String(manuscriptReviewsWorkspace.snapshotId)!==String(snapshotId))return;const next={snapshot:payload.snapshot,feedback:payload.feedback,cachedAt:Date.now()};manuscriptReviewPayloadCache.set(key,next);manuscriptReviewsWorkspace.snapshot=next.snapshot;manuscriptReviewsWorkspace.feedback=next.feedback;renderManuscriptReviewDetail();persistManuscriptReviewsUI()
}
async function reloadManuscriptReviewDetail(){if(manuscriptReviewsWorkspace.view!=='detail'||!manuscriptReviewsWorkspace.reviewId||!manuscriptReviewsWorkspace.snapshotId)return;await openManuscriptReviewRound(manuscriptReviewsWorkspace.reviewId,manuscriptReviewsWorkspace.snapshotId,{preserveContext:true,forceRefresh:true})}
async function manuscriptReviewTransitionRound(review,round){const status=String(round.status||'');if(status==='closed'){if(!await confirmDialog(i18nText('reviews.reopen_round_title',{number:i18nNumber(round.round_number||1)}),i18nText('reviews.reopen_round_body'),{confirmLabel:i18nText('reviews.reopen_round')}))return;await api(`/api/reviews/${encodeURIComponent(review.id)}/rounds/${encodeURIComponent(round.id)}/reopen`,{method:'POST'})}else{if(!await confirmDialog(i18nText('reviews.close_round_title',{number:i18nNumber(round.round_number||1)}),i18nText('reviews.close_round_body'),{confirmLabel:i18nText('reviews.close_round')}))return;await api(`/api/reviews/${encodeURIComponent(review.id)}/rounds/${encodeURIComponent(round.id)}/close`,{method:'POST'})}await refresh(true);if(manuscriptReviewsPanelOpen())await openManuscriptReviewRound(review.id,round.id,{preserveContext:true,forceRefresh:true})}
function manuscriptReviewItemFromKey(key){const[kind,id]=String(key||'').split(':');const feedback=manuscriptReviewRoundFeedback(),rows=kind==='highlight'?feedback.highlights:kind==='comment'?feedback.comments:feedback.suggestions;const item=(rows||[]).find(row=>String(row.id)===String(id));return item?{kind,item}:null}
async function finishManuscriptReviewSuggestion(item,action){const key=manuscriptReviewEntryKey('suggestion',item);const applied=await api(`/api/reviews/${encodeURIComponent(manuscriptReviewsWorkspace.reviewId)}/suggestions/${encodeURIComponent(item.id)}/${action}`,{method:'POST'});clearManuscriptReviewHover();if(manuscriptReviewsWorkspace.selectedKey===key)manuscriptReviewsWorkspace.selectedKey=null;if(action==='accept'){await refresh(false);await reloadManuscriptView()}await reloadManuscriptReviewDetail();return applied}
function manuscriptReviewItemMenuItems(kind,item){const items=[],status=String(item.status||'open');if(kind==='suggestion'){if(status==='open'){items.push({label:i18nText('reviews.accept'),action:()=>finishManuscriptReviewSuggestion(item,'accept').catch(error=>toast(error.message,7000))},{label:i18nText('reviews.reject'),action:()=>finishManuscriptReviewSuggestion(item,'reject').catch(error=>toast(error.message,7000))})}if(items.length)items.push({separator:true});items.push({label:i18nText('reviews.create_task'),action:()=>openReviewFeedbackTask(manuscriptReviewsWorkspace.reviewId,kind,item,{onSaved:()=>{if(manuscriptReviewsWorkspace.selectedKey===manuscriptReviewEntryKey(kind,item))manuscriptReviewsWorkspace.selectedKey=null;reloadManuscriptReviewDetail()}})});return items}if(['open','resolved'].includes(status))items.push({label:i18nText(status==='resolved'?'reviews.reopen_item':'reviews.resolve'),action:async()=>{await api(`/api/reviews/${encodeURIComponent(manuscriptReviewsWorkspace.reviewId)}/feedback/${encodeURIComponent(kind)}/${encodeURIComponent(item.id)}/status`,{method:'PATCH',body:JSON.stringify({status:status==='resolved'?'open':'resolved'})});if(manuscriptReviewsWorkspace.selectedKey===manuscriptReviewEntryKey(kind,item))manuscriptReviewsWorkspace.selectedKey=null;await reloadManuscriptReviewDetail()}});if(items.length)items.push({separator:true});items.push({label:i18nText('reviews.create_task'),action:()=>openReviewFeedbackTask(manuscriptReviewsWorkspace.reviewId,kind,item,{onSaved:()=>reloadManuscriptReviewDetail()})});return items}
function openManuscriptReviewItemMenu(event,key){const found=manuscriptReviewItemFromKey(key);if(!found)return;event.preventDefault();event.stopPropagation();const rect=event.currentTarget.getBoundingClientRect();openContextMenu(rect.left,rect.bottom+4,manuscriptReviewItemMenuItems(found.kind,found.item),{anchorRect:rect})}
async function selectManuscriptReviewFeedback(key,navigate=false){const found=manuscriptReviewItemFromKey(key);if(!found)return;manuscriptReviewsWorkspace.selectedKey=key;renderManuscriptReviewDetail();if(navigate)await navigateToManuscriptReviewItem(found.kind,found.item)}
async function navigateManuscriptReviewFeedback(delta){const entries=manuscriptReviewEntries();if(!entries.length)return;let index=entries.findIndex(entry=>manuscriptReviewEntryKey(entry.kind,entry.item)===manuscriptReviewsWorkspace.selectedKey);if(index<0)index=delta<0?0:-1;index=(index+delta+entries.length)%entries.length;await selectManuscriptReviewFeedback(manuscriptReviewEntryKey(entries[index].kind,entries[index].item),true)}
async function navigateToManuscriptReviewItem(kind,item){let context=null;try{context=await api(`/api/review-items/${encodeURIComponent(kind)}/${encodeURIComponent(item.id)}`)}catch{}const ref=context?.manuscript_reference;if(!ref){toast(i18nText('reviews.manuscript_link_stale'),5000);applyManuscriptReviewAnnotations();return}const chapterId=entityId(ref.target_start_chapter_id)||0;if(chapterId&&!(state.viewMode==='chapter'&&entityId(state.chapter?.id)===chapterId))await selectChapter(chapterId,false,false);await new Promise(resolve=>requestAnimationFrame(resolve));clearManuscriptReviewAnnotations();const wrap=$(`.manuscript-block-wrap[data-block-id="${CSS.escape(String(item.start_block_id||''))}"]`),range=manuscriptReviewRangeForItem(item,kind);if(!wrap||!range){toast(i18nText('reviews.manuscript_link_stale'),5000);applyManuscriptReviewAnnotations();return}applyManuscriptReviewAnnotations();wrap.scrollIntoView({behavior:'smooth',block:'center'})}
function manuscriptReviewTextUnits(root){
  const units=[];if(!root)return units;
  const visit=node=>{for(const child of [...node.childNodes]){if(child.nodeType===Node.TEXT_NODE){units.push({type:'text',node:child,value:child.nodeValue||''});continue}if(child.nodeType!==Node.ELEMENT_NODE)continue;if(child.matches?.('[data-manuscript-review-ghost]'))continue;if(child.tagName==='BR'){units.push({type:'break',node:child,value:'\n'});continue}visit(child)}};visit(root);return units
}
function manuscriptReviewBaseText(root){return manuscriptReviewTextUnits(root).map(unit=>unit.value).join('')}
function manuscriptReviewTextPoint(root,offset){
  if(!root)return null;const target=Math.max(0,Number(offset)||0),units=manuscriptReviewTextUnits(root);let at=0,lastText=null;
  for(const unit of units){if(unit.type==='text'){lastText=unit.node;const next=at+unit.value.length;if(target<=next)return{node:unit.node,offset:Math.max(0,target-at)};at=next;continue}const parent=unit.node.parentNode,index=parent?[...parent.childNodes].indexOf(unit.node):-1;if(target<=at+1&&parent&&index>=0)return{node:parent,offset:target<=at?index:index+1};at+=1}
  return lastText?{node:lastText,offset:lastText.nodeValue?.length||0}:{node:root,offset:root.childNodes.length}
}
function manuscriptReviewCommonPrefixLength(a,b){const limit=Math.min(a.length,b.length);let index=0;while(index<limit&&a[index]===b[index])index+=1;return index}
function manuscriptReviewCommonSuffixLength(a,b,prefix=0){const limit=Math.min(a.length,b.length)-prefix;let index=0;while(index<limit&&a[a.length-1-index]===b[b.length-1-index])index+=1;return index}
function manuscriptReviewContextMatches(text,needle){const out=[];if(!needle)return out;let at=0;while(at<=text.length){const found=text.indexOf(needle,at);if(found<0)break;out.push(found);at=found+Math.max(1,needle.length)}return out}
function manuscriptReviewContextBoundary(snapshotText,currentText,offset,edge,storedContext=''){
  const source=String(snapshotText||''),current=String(currentText||''),original=Math.max(0,Math.min(source.length,Number(offset)||0));
  if(source===current)return original;
  if(original===0)return 0;
  if(original===source.length)return current.length;
  const prefix=manuscriptReviewCommonPrefixLength(source,current),suffix=manuscriptReviewCommonSuffixLength(source,current,prefix);
  if(original<=prefix)return original;
  if(original>=source.length-suffix)return Math.max(0,current.length-(source.length-original));
  const raw=String(storedContext||'');
  if(raw){
    const max=Math.min(45,raw.length);
    for(let size=max;size>=Math.min(8,max);size--){
      const needle=edge==='start'?raw.slice(raw.length-size):raw.slice(0,size),matches=manuscriptReviewContextMatches(current,needle);if(!matches.length)continue;
      const candidates=matches.map(index=>edge==='start'?index+needle.length:index),expected=Math.max(0,Math.min(current.length,original+(current.length-source.length)));
      return candidates.sort((a,b)=>Math.abs(a-expected)-Math.abs(b-expected))[0]
    }
  }
  // The boundary itself falls inside edited text and its immediate context also changed.
  // Keep the comment/highlight around the edited region instead of declaring it stale:
  // the start follows the beginning of the changed run, the end follows its end.
  return edge==='start'?prefix:Math.max(prefix,current.length-suffix)
}
function manuscriptReviewSegmentsForItem(item,kind='suggestion'){
  const snapshot=manuscriptReviewsWorkspace.snapshot,blocks=snapshot?.blocks||[],map=manuscriptReviewSnapshotBlockMap(),start=map.get(String(item.start_block_id||'')),end=map.get(String(item.end_block_id||''));if(!start||!end||start.index>end.index)return null;const segments=[],pieces=[],resilient=kind==='comment'||kind==='highlight';
  for(let index=start.index;index<=end.index;index++){
    const block=blocks[index],root=$(`.manuscript-block-wrap[data-block-id="${CSS.escape(String(block.source_block_id))}"] .manuscript-block`);if(!root)return null;
    const blockId=String(block.source_block_id),currentText=manuscriptReviewRepaintTextCache.has(blockId)?manuscriptReviewRepaintTextCache.get(blockId):manuscriptReviewBaseText(root),snapshotText=String(block.text_content||''),snapshotLeft=index===start.index?+item.start_offset||0:0,snapshotRight=index===end.index?+item.end_offset||0:snapshotText.length;if(!manuscriptReviewRepaintTextCache.has(blockId))manuscriptReviewRepaintTextCache.set(blockId,currentText);
    if(snapshotLeft<0||snapshotRight<snapshotLeft||snapshotRight>snapshotText.length)return null;
    let left=snapshotLeft,right=snapshotRight;
    if(resilient){
      left=index===start.index?manuscriptReviewContextBoundary(snapshotText,currentText,snapshotLeft,'start',item.prefix_context):0;
      right=index===end.index?manuscriptReviewContextBoundary(snapshotText,currentText,snapshotRight,'end',item.suffix_context):currentText.length;
      left=Math.max(0,Math.min(currentText.length,left));right=Math.max(left,Math.min(currentText.length,right));
    }else{
      if(right>currentText.length)return null;
      pieces.push(currentText.slice(left,right));
    }
    segments.push({root,left,right,blockId:String(block.source_block_id),isFirst:index===start.index,isLast:index===end.index,snapshotLeft,snapshotRight})
  }
  if(!resilient&&pieces.join('\n')!==String(item.selected_text||''))return null;
  return segments
}
function manuscriptReviewRangeForItem(item,kind='suggestion'){
  const segments=manuscriptReviewSegmentsForItem(item,kind);if(!segments?.length)return null;const first=segments[0],last=segments[segments.length-1],a=manuscriptReviewTextPoint(first.root,first.left),b=manuscriptReviewTextPoint(last.root,last.right);if(!a||!b)return null;const range=document.createRange();try{range.setStart(a.node,a.offset);range.setEnd(b.node,b.offset);return range}catch{return null}}
function manuscriptReviewEntryTouchesBlock(entry,blockId){const id=String(blockId||'');if(!id)return true;const map=manuscriptReviewSnapshotBlockMap(),start=map.get(String(entry.item.start_block_id||'')),end=map.get(String(entry.item.end_block_id||'')),target=map.get(id);return !!(start&&end&&target&&target.index>=start.index&&target.index<=end.index)}
function manuscriptReviewCachedRange(entry){const key=manuscriptReviewEntryKey(entry.kind,entry.item);if(manuscriptReviewFullInvalidation||!manuscriptReviewRangeCache.has(key)||[...manuscriptReviewDirtyBlocks].some(blockId=>manuscriptReviewEntryTouchesBlock(entry,blockId))){const range=manuscriptReviewRangeForItem(entry.item,entry.kind);manuscriptReviewRangeCache.set(key,range||null)}return manuscriptReviewRangeCache.get(key)||null}
function manuscriptReviewMarkerGroups(prepared){const groups=new Map();for(const {entry,range} of prepared){if(!range)continue;const wrap=$(`.manuscript-block-wrap[data-block-id="${CSS.escape(String(entry.item.start_block_id||''))}"]`);if(!wrap)continue;const rect=range.getBoundingClientRect(),wrapRect=wrap.getBoundingClientRect(),top=Math.max(0,Math.round(rect.top-wrapRect.top)),key=`${entry.item.start_block_id}:${Math.round(top/6)*6}`;if(!groups.has(key))groups.set(key,{wrap,top,entries:[]});groups.get(key).entries.push(entry)}return[...groups.values()]}
function manuscriptReviewItemSummary(kind,item){if(kind==='comment')return String(item.body||'');if(kind==='suggestion'){const operation=item.operation||'replace';if(operation==='delete')return String(item.selected_text||'');return String(item.proposed_text||'')}return String(item.selected_text||'')}
function manuscriptReviewStatusInlineText(kind,item){const status=String(item.status||'open');if(status==='open')return '';return kind==='suggestion'?i18nText(`reviews.suggestion_status_${status}`):i18nText(status==='resolved'?'reviews.status_resolved':'reviews.status_open')}
function manuscriptReviewHoverHtml(entries){return entries.map(entry=>{const key=manuscriptReviewEntryKey(entry.kind,entry.item),kindLabel=manuscriptReviewItemLabel(entry.kind,entry.item),status=manuscriptReviewStatusInlineText(entry.kind,entry.item),suggestion=entry.kind==='suggestion',comment=entry.kind==='comment',operation=suggestion?(entry.item.operation||'replace'):'',detail=suggestion?`${escapeHtml(i18nText(`reviews.suggestion_${operation}`))}${status?` · ${escapeHtml(status)}`:''}`:status?escapeHtml(status):'',body=comment?String(entry.item.body||''):'';let directActions='';if(suggestion&&String(entry.item.status||'open')==='open')directActions=`<div class="manuscript-review-hover-actions"><button type="button" class="review-command-button manuscript-review-hover-accept" data-manuscript-review-hover-accept="${escapeHtml(key)}">${escapeHtml(i18nText('reviews.accept'))}</button><button type="button" class="review-command-button manuscript-review-hover-reject" data-manuscript-review-hover-reject="${escapeHtml(key)}">${escapeHtml(i18nText('reviews.reject'))}</button></div>`;else if(comment&&['open','resolved'].includes(String(entry.item.status||'open')))directActions=`<div class="manuscript-review-hover-actions"><button type="button" class="review-command-button manuscript-review-hover-resolve" data-manuscript-review-hover-resolve="${escapeHtml(key)}">${escapeHtml(i18nText(String(entry.item.status||'open')==='resolved'?'reviews.reopen_item':'reviews.resolve'))}</button></div>`;const openAttr=comment?'':` data-manuscript-review-hover-open="${escapeHtml(key)}"`;return `<div class="manuscript-review-hover-item"${openAttr}><div class="manuscript-review-hover-head"><div><b>${escapeHtml(entry.item.participant_name||i18nText('reviews.participant'))}</b><small>${escapeHtml(kindLabel)}${detail?` · ${detail}`:''}</small></div><button type="button" class="manuscript-item-more manuscript-review-hover-more" data-manuscript-review-hover-more="${escapeHtml(key)}" aria-label="${escapeHtml(i18nText('reviews.more_actions'))}">⋮</button></div>${body?`<div class="manuscript-review-hover-body">${escapeHtml(body)}</div>`:''}${directActions}</div>`}).join('')}
function positionManuscriptReviewHover(card,source){const rect=source.getBoundingClientRect(),box=card.getBoundingClientRect(),gap=7;const left=Math.max(8,Math.min(window.innerWidth-box.width-8,rect.left));let top=rect.bottom+gap;if(top+box.height>window.innerHeight-8)top=Math.max(8,rect.top-box.height-gap);card.style.left=`${left}px`;card.style.top=`${top}px`}
function manuscriptReviewPointNear(element,x,y,margin=12){if(!element?.isConnected)return false;const rect=element.getBoundingClientRect();return x>=rect.left-margin&&x<=rect.right+margin&&y>=rect.top-margin&&y<=rect.bottom+margin}
function manuscriptReviewZoneAt(x,y){for(const zone of manuscriptReviewHitZones){for(const rect of [...zone.range.getClientRects()])if(rect.width>0&&rect.height>0&&x>=rect.left&&x<=rect.right&&y>=rect.top&&y<=rect.bottom)return zone}return null}
function manuscriptReviewVirtualSource(zone){return{isConnected:true,getBoundingClientRect:()=>zone.range.getBoundingClientRect(),closest:selector=>selector==='.manuscript-block-wrap'?zone.wrap:null}}
function manuscriptReviewHoverPointerMove(event){
  const zone=manuscriptReviewZoneAt(event.clientX,event.clientY),menu=$('#contextMenu.review-hover-context');
  if(zone){const key=manuscriptReviewEntryKey(zone.entry.kind,zone.entry.item);if(manuscriptReviewHoverKey!==key){clearManuscriptReviewHover();queueManuscriptReviewHover(manuscriptReviewVirtualSource(zone),[zone.entry],key)}return}
  if(manuscriptReviewHoverCard){if(manuscriptReviewHoverCard.contains(event.target)||menu?.contains(event.target)||manuscriptReviewPointNear(manuscriptReviewHoverCard,event.clientX,event.clientY,12)||manuscriptReviewPointNear(manuscriptReviewHoverSource,event.clientX,event.clientY,12))return;clearManuscriptReviewHover();return}
  if(manuscriptReviewHoverTimer&&!manuscriptReviewPointNear(manuscriptReviewHoverSource,event.clientX,event.clientY,3))clearManuscriptReviewHover()
}
document.addEventListener('pointermove',manuscriptReviewHoverPointerMove,true)
function openManuscriptReviewItemMenuAt(anchor,key){const found=manuscriptReviewItemFromKey(key);if(!found)return;const rect=anchor.getBoundingClientRect(),items=manuscriptReviewItemMenuItems(found.kind,found.item);if(found.kind==='suggestion'||found.kind==='comment'){const task=items.find(item=>item.label===i18nText('reviews.create_task'));openContextMenu(rect.left,rect.bottom+4,task?[task]:items,{anchorRect:rect})}else openContextMenu(rect.left,rect.bottom+4,items,{anchorRect:rect});$('#contextMenu')?.classList.add('review-hover-context')}
async function toggleManuscriptReviewCommentStatus(item){const status=String(item.status||'open');if(!['open','resolved'].includes(status))return;await api(`/api/reviews/${encodeURIComponent(manuscriptReviewsWorkspace.reviewId)}/feedback/comment/${encodeURIComponent(item.id)}/status`,{method:'PATCH',body:JSON.stringify({status:status==='resolved'?'open':'resolved'})});clearManuscriptReviewHover();await reloadManuscriptReviewDetail()}
function showManuscriptReviewHover(source,entries,key=''){clearManuscriptReviewHover();if(!entries?.length||!source?.isConnected)return;const card=document.createElement('div');card.className='manuscript-review-hover-card';card.innerHTML=manuscriptReviewHoverHtml(entries);document.body.appendChild(card);positionManuscriptReviewHover(card,source);manuscriptReviewHoverCard=card;manuscriptReviewHoverSource=source;manuscriptReviewHoverBlock=source.closest?.('.manuscript-block-wrap')||null;manuscriptReviewHoverKey=key||manuscriptReviewEntryKey(entries[0].kind,entries[0].item);$$('[data-manuscript-review-hover-open]',card).forEach(node=>node.addEventListener('click',event=>{if(event.target.closest('[data-manuscript-review-hover-more],[data-manuscript-review-hover-accept],[data-manuscript-review-hover-reject],[data-manuscript-review-hover-resolve]'))return;selectManuscriptReviewFeedback(node.dataset.manuscriptReviewHoverOpen,true).catch(error=>toast(error.message,6000));clearManuscriptReviewHover()}));$$('[data-manuscript-review-hover-more]',card).forEach(button=>button.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();openManuscriptReviewItemMenuAt(button,button.dataset.manuscriptReviewHoverMore)}));$$('[data-manuscript-review-hover-accept]',card).forEach(button=>button.addEventListener('click',async event=>{event.preventDefault();event.stopPropagation();const found=manuscriptReviewItemFromKey(button.dataset.manuscriptReviewHoverAccept);if(!found||found.kind!=='suggestion')return;try{await finishManuscriptReviewSuggestion(found.item,'accept')}catch(error){toast(error.message,7000)}}));$$('[data-manuscript-review-hover-reject]',card).forEach(button=>button.addEventListener('click',async event=>{event.preventDefault();event.stopPropagation();const found=manuscriptReviewItemFromKey(button.dataset.manuscriptReviewHoverReject);if(!found||found.kind!=='suggestion')return;try{await finishManuscriptReviewSuggestion(found.item,'reject')}catch(error){toast(error.message,7000)}}));$$('[data-manuscript-review-hover-resolve]',card).forEach(button=>button.addEventListener('click',async event=>{event.preventDefault();event.stopPropagation();const found=manuscriptReviewItemFromKey(button.dataset.manuscriptReviewHoverResolve);if(!found||found.kind!=='comment')return;try{await toggleManuscriptReviewCommentStatus(found.item)}catch(error){toast(error.message,7000)}}))}
function queueManuscriptReviewHover(source,entries,key=''){clearTimeout(manuscriptReviewHoverTimer);const nextKey=key||manuscriptReviewEntryKey(entries?.[0]?.kind,entries?.[0]?.item||{});if(manuscriptReviewHoverCard&&manuscriptReviewHoverKey!==nextKey)clearManuscriptReviewHover();manuscriptReviewHoverSource=source;manuscriptReviewHoverBlock=source.closest?.('.manuscript-block-wrap')||null;manuscriptReviewHoverKey=nextKey;manuscriptReviewHoverTimer=setTimeout(()=>{if(source.isConnected)showManuscriptReviewHover(source,entries,nextKey)},500)}
function bindManuscriptReviewHover(node,entries){if(!node)return;const key=manuscriptReviewEntryKey(entries?.[0]?.kind,entries?.[0]?.item||{});node.addEventListener('mouseenter',()=>queueManuscriptReviewHover(node,entries,key));node.addEventListener('mouseleave',()=>{if(!manuscriptReviewHoverCard){clearTimeout(manuscriptReviewHoverTimer);manuscriptReviewHoverTimer=null}})}
function manuscriptReviewRecordHitZones(entry,range){const wrap=$(`.manuscript-block-wrap[data-block-id="${CSS.escape(String(entry.item.start_block_id||''))}"]`);if(!wrap)return;manuscriptReviewHitZones.push({entry,wrap,range})}
function manuscriptReviewAddProposalDecoration(entry,range){if(entry.kind!=='suggestion'||(entry.item.operation||'replace')==='delete'||!String(entry.item.proposed_text||''))return;const wrap=$(`.manuscript-block-wrap[data-block-id="${CSS.escape(String(entry.item.end_block_id||entry.item.start_block_id||''))}"]`);if(!wrap)return;const rect=range.getBoundingClientRect(),wrapRect=wrap.getBoundingClientRect();if(!rect.height)return;const node=document.createElement('span'),key=manuscriptReviewEntryKey(entry.kind,entry.item);node.className=`manuscript-review-proposal-decoration operation-${escapeHtml(entry.item.operation||'replace')}${manuscriptReviewsWorkspace.selectedKey===key?' is-selected':''}`;node.dataset.manuscriptReviewProposal=key;node.contentEditable='false';node.textContent=entry.item.proposed_text||'';node.style.top=`${Math.max(0,rect.bottom-wrapRect.top+3)}px`;node.style.left=`${Math.max(0,Math.min(wrapRect.width-24,rect.left-wrapRect.left))}px`;node.style.maxWidth=`${Math.max(120,wrapRect.width-Math.max(0,rect.left-wrapRect.left))}px`;bindManuscriptReviewHover(node,[entry]);wrap.appendChild(node)}
function applyManuscriptReviewAnnotations(){
  clearManuscriptReviewAnnotations({invalidateCache:false});if(!manuscriptReviewsPanelOpen()||manuscriptReviewsWorkspace.view!=='detail'||!manuscriptReviewsWorkspace.snapshot)return;manuscriptReviewRepaintTextCache=new Map();const entries=manuscriptReviewEntries(),prepared=entries.map(entry=>({entry,range:manuscriptReviewCachedRange(entry)})),commentRanges=[],deleteRanges=[],replaceRanges=[];
  const liveKeys=new Set(entries.map(entry=>manuscriptReviewEntryKey(entry.kind,entry.item)));for(const key of [...manuscriptReviewRangeCache.keys()])if(!liveKeys.has(key))manuscriptReviewRangeCache.delete(key);
  manuscriptReviewFullInvalidation=false;manuscriptReviewDirtyBlocks.clear();
  if(globalThis.CSS?.highlights){const markerGroups=new Map();for(const {entry,range} of prepared){if(!range)continue;manuscriptReviewRecordHitZones(entry,range);if(entry.kind==='highlight'){const key=`${entry.item.marker_name||''}|${entry.item.marker_color||''}`;if(!markerGroups.has(key))markerGroups.set(key,{color:reviewerHighlightCssColor(entry.item.marker_color),ranges:[]});markerGroups.get(key).ranges.push(range)}else if(entry.kind==='comment')commentRanges.push(range);else if(entry.kind==='suggestion'){const operation=entry.item.operation||'replace';if(operation==='delete')deleteRanges.push(range);else if(operation==='replace')replaceRanges.push(range);manuscriptReviewAddProposalDecoration(entry,range)}if(manuscriptReviewEntryKey(entry.kind,entry.item)===manuscriptReviewsWorkspace.selectedKey)CSS.highlights.set('manuscript-review-focus',new Highlight(range))}const style=document.createElement('style');style.id='manuscriptReviewHighlightStyles';const rules=[];let index=0;for(const group of markerGroups.values()){const name=`manuscript-review-marker-${index++}`;manuscriptReviewHighlightNames.push(name);CSS.highlights.set(name,new Highlight(...group.ranges));rules.push(`::highlight(${name}){background:color-mix(in srgb,${group.color} 42%,transparent)}`)}style.textContent=rules.join('\n');document.head.appendChild(style);if(commentRanges.length)CSS.highlights.set('manuscript-review-comments',new Highlight(...commentRanges));if(deleteRanges.length)CSS.highlights.set('manuscript-review-suggestion-delete',new Highlight(...deleteRanges));if(replaceRanges.length)CSS.highlights.set('manuscript-review-suggestion-replace',new Highlight(...replaceRanges))}
  for(const group of manuscriptReviewMarkerGroups(prepared)){const kinds=new Set(group.entries.map(entry=>entry.kind)),commentOnly=kinds.size===1&&kinds.has('comment'),marker=document.createElement(commentOnly?'span':'button');if(!commentOnly)marker.type='button';marker.className='manuscript-review-gutter-marker';marker.contentEditable='false';marker.style.top=`${group.top}px`;marker.setAttribute('aria-label',i18nText(group.entries.length===1?'reviews.manuscript_feedback_count_one':'reviews.manuscript_feedback_count',{count:i18nNumber(group.entries.length)}));marker.classList.toggle('kind-mixed',kinds.size>1);marker.classList.toggle('kind-highlight',kinds.size===1&&kinds.has('highlight'));marker.classList.toggle('kind-comment',commentOnly);marker.classList.toggle('kind-suggestion',kinds.size===1&&kinds.has('suggestion'));const count=group.entries.length>1?`<span class="manuscript-review-gutter-count" aria-hidden="true">${group.entries.length}</span>`:'';if(kinds.size>1)marker.innerHTML=`<span class="manuscript-review-gutter-mixed" aria-hidden="true">•</span>${count}`;else if(kinds.has('highlight'))marker.innerHTML=`<span class="manuscript-review-gutter-swatch" style="--review-marker-color:${escapeHtml(group.entries[0].item.marker_color||'#f2c94c')}"></span>${count}`;else if(commentOnly)marker.innerHTML=`<span class="manuscript-review-gutter-comment" aria-hidden="true">✎</span>${count}`;else marker.innerHTML=`<span class="manuscript-review-gutter-change" aria-hidden="true"></span>${count}`;if(!commentOnly){marker.onpointerdown=event=>{event.preventDefault();event.stopPropagation()};marker.onclick=event=>{event.stopPropagation();if(group.entries.length===1){const entry=group.entries[0];selectManuscriptReviewFeedback(manuscriptReviewEntryKey(entry.kind,entry.item),false)}else{const rect=marker.getBoundingClientRect(),items=group.entries.map(entry=>({label:`${entry.item.participant_name||i18nText('reviews.participant')} — ${manuscriptReviewItemLabel(entry.kind,entry.item)}`,action:()=>selectManuscriptReviewFeedback(manuscriptReviewEntryKey(entry.kind,entry.item),false)}));openContextMenu(rect.left,rect.bottom+4,items,{anchorRect:rect})}}}bindManuscriptReviewHover(marker,group.entries);group.wrap.appendChild(marker)}
}
let manuscriptReviewAnnotationTimer=null;
function scheduleManuscriptReviewAnnotations(blockId=null){if(!manuscriptReviewsPanelOpen()||manuscriptReviewsWorkspace.view!=='detail')return;if(blockId)manuscriptReviewDirtyBlocks.add(String(blockId));else manuscriptReviewFullInvalidation=true;clearTimeout(manuscriptReviewAnnotationTimer);manuscriptReviewAnnotationTimer=setTimeout(applyManuscriptReviewAnnotations,140)}
function openManuscriptReviewQuestionsModal(){
  const review=reviewById(manuscriptReviewsWorkspace.reviewId),forms=manuscriptReviewRoundFeedback().forms||[],questions=manuscriptReviewsWorkspace.snapshot?.questions||[];if(!review||!forms.length)return;
  const rows=forms.map((form,index)=>{const answers=new Map((form.answers||[]).map(answer=>[String(answer.question_id),answer])),questionRows=questions.map(question=>{const answer=answers.get(String(question.id)),text=String(answer?.answer_text||'');return `<div class="manuscript-review-form-answer"><div><b>${escapeHtml(question.prompt||'')}</b><p>${escapeHtml(text||'—')}</p></div>${answer?.id&&text.trim()?`<button type="button" class="quiet-button" data-manuscript-review-task-answer="${escapeHtml(answer.id)}" data-manuscript-review-form-index="${index}">${escapeHtml(i18nText('reviews.create_task'))}</button>`:''}</div>`}).join('');return `<section class="manuscript-review-form-section"><h3>${escapeHtml(form.participant_name||i18nText('reviews.participant'))}</h3>${questionRows}${String(form.general_feedback||'').trim()?`<div class="manuscript-review-form-answer"><div><b>${escapeHtml(i18nText('reviews.general_feedback'))}</b><p>${escapeHtml(form.general_feedback)}</p></div><button type="button" class="quiet-button" data-manuscript-review-task-general="${escapeHtml(form.general_feedback_id||'')}" data-manuscript-review-form-index="${index}">${escapeHtml(i18nText('reviews.create_task'))}</button></div>`:''}</section>`}).join('');
  showModal(i18nText('reviews.manuscript_questions_feedback'),`<div class="manuscript-review-feedback-modal">${rows}</div>`,`<button id="manuscriptReviewFeedbackClose">${escapeHtml(i18nText('ui.close'))}</button>`);$('#manuscriptReviewFeedbackClose').onclick=()=>closeModal();$$('[data-manuscript-review-task-answer]').forEach(button=>button.onclick=()=>{const form=forms[+button.dataset.manuscriptReviewFormIndex],answer=(form.answers||[]).find(row=>String(row.id)===String(button.dataset.manuscriptReviewTaskAnswer));if(!answer)return;answer.participant_name=form.participant_name;answer.participant_id=form.participant_id;openReviewFeedbackTask(review.id,'answer',answer,{onSaved:()=>reloadManuscriptReviewDetail()})});$$('[data-manuscript-review-task-general]').forEach(button=>button.onclick=()=>{const form=forms[+button.dataset.manuscriptReviewFormIndex],item={id:form.general_feedback_id,general_feedback:form.general_feedback,participant_name:form.participant_name,participant_id:form.participant_id};openReviewFeedbackTask(review.id,'general',item,{onSaved:()=>reloadManuscriptReviewDetail()})})
}
async function openManuscriptReviewsPanel(){const panel=$('#manuscriptReviewsPanel'),button=$('#manuscriptReviewsBtn');if(!panel||!button)return;if(!panel.classList.contains('hidden')){closeManuscriptReviewsPanel();return}await flushSave();await restoreManuscriptReviewsUI();closeCheckpointPanel();closeCutsPanel();closeCommentsPanel();closeMarkupPanel();closeManuscriptImagePanel();panel.classList.remove('hidden');button.classList.add('active');button.setAttribute('aria-pressed','true');manuscriptReviewsWorkspace.panelOpen=true;if(manuscriptReviewsWorkspace.view==='detail'&&manuscriptReviewsWorkspace.reviewId&&manuscriptReviewsWorkspace.snapshotId&&(reviewById(manuscriptReviewsWorkspace.reviewId)?.rounds||[]).some(row=>String(row.id)===String(manuscriptReviewsWorkspace.snapshotId)))await openManuscriptReviewRound(manuscriptReviewsWorkspace.reviewId,manuscriptReviewsWorkspace.snapshotId,{preserveContext:true});else{renderManuscriptReviewsList();persistManuscriptReviewsUI()}}

function openManuscriptImagePanel(){const panel=$('#manuscriptImagePanel'),button=$('#manuscriptImageBtn');if(!panel||!button)return;if(!panel.classList.contains('hidden')){closeManuscriptImagePanel();return}closeCheckpointPanel();closeCutsPanel();closeCommentsPanel();closeMarkupPanel();closeManuscriptReviewsPanel();panel.classList.remove('hidden');button.classList.add('active');button.setAttribute('aria-pressed','true');renderManuscriptImageInspector()}
$('#manuscriptImageBtn')?.addEventListener('click',openManuscriptImagePanel);
$('#manuscriptReviewsBtn')?.addEventListener('click',openManuscriptReviewsPanel);
$('#closeManuscriptImagePanel')?.addEventListener('click',closeManuscriptImagePanel);
$('#closeManuscriptReviewsPanel')?.addEventListener('click',closeManuscriptReviewsPanel);
$('#manuscriptAddImage')?.addEventListener('click',()=>chooseManuscriptImage('add'));
$('#manuscriptReplaceImage')?.addEventListener('click',()=>chooseManuscriptImage('replace'));
$('#manuscriptImageFileInput')?.addEventListener('change',async event=>{const file=event.target.files?.[0];if(!file)return;try{if(state.manuscriptImageFileMode==='replace'){const wrap=selectedManuscriptImageWrap();if(!wrap)return;recordUndo([entityId(wrap.dataset.chapterId)],true);const uploaded=await uploadManuscriptImageAsset(file);wrap.dataset.imagePath=uploaded.path;const img=wrap.querySelector('.manuscript-image');if(img)img.src=uploaded.path;markDirty(entityId(wrap.dataset.chapterId));await flushSave();selectManuscriptImage(wrap)}else await addManuscriptImageFile(file)}catch(error){toast(error.message||i18nText('manuscript.image_upload_failed'),5000)}finally{event.target.value='';state.manuscriptImageFileMode='add'}});
let manuscriptImageInspectorEditing=false,manuscriptImageSizePending=false;
function beginManuscriptImageInspectorEdit(){if(manuscriptImageInspectorEditing)return;const wrap=selectedManuscriptImageWrap(),row=selectedManuscriptImageRow()||imageRowForWrap(wrap),chapterId=entityId(wrap?.dataset.chapterId||imageRowWraps(row)[0]?.dataset.chapterId||0);if(!chapterId)return;recordUndo([chapterId],true);manuscriptImageInspectorEditing=true}
function endManuscriptImageInspectorEdit(){manuscriptImageInspectorEditing=false}
function previewManuscriptImageSize(width){width=Math.max(5,Math.min(100,Number(width)||100));const wrap=selectedManuscriptImageWrap(),row=selectedManuscriptImageRow()||imageRowForWrap(wrap);if(row)syncManuscriptImageRowWidth(row,width);else if(wrap){wrap.dataset.imageWidth=String(width);const image=wrap.querySelector('.manuscript-image');if(image)image.style.width=`${width}%`}$('#manuscriptImageSizeValue').textContent=`${width}%`;manuscriptImageSizePending=!!(row||wrap)}
function commitManuscriptImageSize(){if(!manuscriptImageSizePending){endManuscriptImageInspectorEdit();return}const wrap=selectedManuscriptImageWrap(),row=selectedManuscriptImageRow()||imageRowForWrap(wrap),chapterId=entityId(wrap?.dataset.chapterId||imageRowWraps(row)[0]?.dataset.chapterId||0);manuscriptImageSizePending=false;if(chapterId)markDirty(chapterId);endManuscriptImageInspectorEdit()}
$('#manuscriptImageSize')?.addEventListener('pointerdown',beginManuscriptImageInspectorEdit);$('#manuscriptImageSize')?.addEventListener('keydown',beginManuscriptImageInspectorEdit);$('#manuscriptImageSize')?.addEventListener('input',event=>previewManuscriptImageSize(event.target.value));$('#manuscriptImageSize')?.addEventListener('change',commitManuscriptImageSize);$('#manuscriptImageSize')?.addEventListener('blur',commitManuscriptImageSize);
for(const[id,key]of[['manuscriptImageFooter','footer'],['manuscriptImageDescription','description']]){const field=$('#'+id);field?.addEventListener('beforeinput',beginManuscriptImageInspectorEdit);field?.addEventListener('input',()=>updateSelectedManuscriptImage(wrap=>{if(key==='footer'){wrap.dataset.imageFooter=field.value;const caption=wrap.querySelector('.manuscript-image-footer');if(caption)caption.textContent=field.value}else{wrap.dataset.imageDescription=field.value;const img=wrap.querySelector('.manuscript-image');if(img)img.alt=field.value}}));field?.addEventListener('blur',endManuscriptImageInspectorEdit)}
function removeManuscriptImageWrap(wrap,{caretProse=null,caretOffset=0}={}){if(!wrap?.classList.contains('manuscript-image-wrap'))return false;hideManuscriptImageDescription();hideManuscriptImageDropIndicator();const cid=entityId(wrap.dataset.chapterId),row=imageRowForWrap(wrap);recordUndo([cid],true);const remaining=wrapsForChapter(cid).filter(item=>item!==wrap);if(!remaining.length){const blank=makeBlockWrap({id:newTempId(),block_type:'paragraph',semantic_style:'body',content_html:'',text_content:'',scene_id:null},cid);if(row){row.replaceWith(blank)}else wrap.replaceWith(blank);placeCaret(blank.querySelector('.manuscript-block'),0)}else{wrap.remove();if(row){const members=imageRowWraps(row);if(members.length===1){const lone=members[0];lone.dataset.imageRowId='';const img=lone.querySelector('.manuscript-image');if(img)img.style.width=`${lone.dataset.imageWidth}%`;row.replaceWith(lone)}else if(!members.length)row.remove()}if(caretProse?.isConnected)placeCaret(caretProse,Math.max(0,Math.min(Number(caretOffset)||0,caretProse.innerText.length)))}if(String(state.selectedManuscriptImageId||'')===String(wrap.dataset.blockId||''))state.selectedManuscriptImageId=null;if(row&&String(state.selectedManuscriptImageRowId||'')===String(row.dataset.imageRowId||''))state.selectedManuscriptImageRowId=null;renderManuscriptImageInspector();markDirty(cid);return true}
function removeSelectedManuscriptImage(){return removeManuscriptImageWrap(selectedManuscriptImageWrap())}
$('#manuscriptRemoveImage')?.addEventListener('click',removeSelectedManuscriptImage);
document.addEventListener('copy',event=>{if(!$('#manuscriptView')?.classList.contains('active'))return;const wrap=selectedManuscriptImageWrap();if(manuscriptImageClipboardEditingTarget(event.target)){state.manuscriptImageClipboard=null;return}if(!wrap){if(event.target?.closest?.('#manuscriptPaper'))state.manuscriptImageClipboard=null;return}if(writeManuscriptImageClipboard(event,wrap))event.preventDefault()});
document.addEventListener('cut',event=>{if(!$('#manuscriptView')?.classList.contains('active'))return;const wrap=selectedManuscriptImageWrap();if(manuscriptImageClipboardEditingTarget(event.target)){state.manuscriptImageClipboard=null;return}if(!wrap){if(event.target?.closest?.('#manuscriptPaper'))state.manuscriptImageClipboard=null;return}if(writeManuscriptImageClipboard(event,wrap)){event.preventDefault();removeSelectedManuscriptImage()}});
document.addEventListener('keydown',event=>{if(!$('#manuscriptView')?.classList.contains('active'))return;const mod=event.metaKey||event.ctrlKey,key=String(event.key||'').toLowerCase();if(!mod||event.altKey||event.shiftKey||event.repeat||!['c','x','v'].includes(key))return;const target=event.target,insideManuscript=!!target?.closest?.('#manuscriptPaper'),outsideEditor=!!target?.closest?.('input,textarea,select')||!!(target?.isContentEditable&&!insideManuscript);if(outsideEditor)return;if((key==='c'||key==='x')){const wrap=selectedManuscriptImageWrap();if(!wrap)return;state.manuscriptImageClipboard=manuscriptImageClipboardPayload(wrap);event.preventDefault();event.stopPropagation();if(key==='x')removeSelectedManuscriptImage();return}if(key==='v'&&state.manuscriptImageClipboard){let hasAnchor=insideManuscript||!!selectedManuscriptImageWrap();try{hasAnchor=hasAnchor||!!(state.lastManuscriptRange?.collapsed&&state.lastManuscriptRange.startContainer?.isConnected&&$('#editor')?.contains(state.lastManuscriptRange.startContainer.nodeType===Node.ELEMENT_NODE?state.lastManuscriptRange.startContainer:state.lastManuscriptRange.startContainer.parentElement))}catch{}if(!hasAnchor)return;event.preventDefault();event.stopPropagation();insertManuscriptImageReference(state.manuscriptImageClipboard,manuscriptImageInsertAnchor()).catch(error=>toast(error.message||i18nText('manuscript.image_upload_failed'),5000))}},true);
$('#manuscriptPaper')?.addEventListener('pointerdown',event=>{if(!event.target.closest?.('.manuscript-image-figure,.manuscript-image-row')&&(state.selectedManuscriptImageId||state.selectedManuscriptImageRowId))clearManuscriptImageSelection()});

function closeMarkupPanel(){
  hideMarkerPanelHover();
  const panel=$('#markupPanel'),button=$('#markupBtn');
  panel?.classList.add('hidden');
  button?.classList.remove('active');
  button?.setAttribute('aria-pressed','false');
}
function openMarkupPanel(){
  const panel=$('#markupPanel'),button=$('#markupBtn');if(!panel||!button)return;
  if(!panel.classList.contains('hidden')){closeMarkupPanel();return}
  hideMarkerPanelHover();closeCheckpointPanel();closeCutsPanel();closeCommentsPanel();closeManuscriptImagePanel();closeManuscriptReviewsPanel();
  panel.classList.remove('hidden');button.classList.add('active');button.setAttribute('aria-pressed','true');renderMarkers();
}
$('#markupBtn').onclick=openMarkupPanel;
$$('[data-close-panel]').forEach(button=>button.onclick=()=>{const panel=button.closest('.right-panel');if(panel?.id==='markupPanel')closeMarkupPanel();else panel?.classList.add('hidden')});
$('#newLabelBtn').onclick=()=>newMarkerDialog({items:markupSelectionItems()});
$('#markerSearch').oninput=renderMarkers;
function hexRgb(value){const match=String(value||'').trim().match(/^#([0-9a-f]{6})$/i);if(!match)return null;const n=parseInt(match[1],16);return[(n>>16)&255,(n>>8)&255,n&255]}
function relativeLuminance(value){const rgb=hexRgb(value);if(!rgb)return 0;const linear=rgb.map(v=>{const c=v/255;return c<=.04045?c/12.92:Math.pow((c+.055)/1.055,2.4)});return .2126*linear[0]+.7152*linear[1]+.0722*linear[2]}
function contrastRatio(a,b){const x=relativeLuminance(a),y=relativeLuminance(b),hi=Math.max(x,y),lo=Math.min(x,y);return(hi+.05)/(lo+.05)}
function hslToHex(h,s,l){s/=100;l/=100;const c=(1-Math.abs(2*l-1))*s,x=c*(1-Math.abs((h/60)%2-1)),m=l-c/2;let r=0,g=0,b=0;if(h<60)[r,g,b]=[c,x,0];else if(h<120)[r,g,b]=[x,c,0];else if(h<180)[r,g,b]=[0,c,x];else if(h<240)[r,g,b]=[0,x,c];else if(h<300)[r,g,b]=[x,0,c];else[r,g,b]=[c,0,x];return '#'+[r,g,b].map(v=>Math.round((v+m)*255).toString(16).padStart(2,'0')).join('')}
function markerColorDistance(a,b){const x=hexRgb(a),y=hexRgb(b);if(!x||!y)return Infinity;return Math.hypot(x[0]-y[0],x[1]-y[1],x[2]-y[2])}
function markerTextColor(color){return contrastRatio(color,'#202020')>=contrastRatio(color,'#ececea')?'#202020':'#ececea'}
function suggestMarkerColor(){
  const used=state.markers.map(marker=>String(marker.color||'').toLowerCase()).filter(Boolean),usedSet=new Set(used);
  let best=null,bestDistance=-1;
  // Golden-angle hue stepping gives an effectively unbounded sequence instead of a palette.
  // Candidates must remain visible against both manuscript surfaces and sufficiently distinct
  // from colors already used by this project.
  for(let step=0;step<900;step++){
    const n=used.length+step,h=(31+n*137.507764)%360,s=58+((n*13)%23),l=45+((n*7)%20),candidate=hslToHex(h,s,l).toLowerCase();
    if(usedSet.has(candidate))continue;
    if(contrastRatio(candidate,'#ffffff')<1.32||contrastRatio(candidate,'#222322')<1.32)continue;
    if(contrastRatio(candidate,markerTextColor(candidate))<4.5)continue;
    const distance=used.length?Math.min(...used.map(color=>markerColorDistance(candidate,color))):Infinity;
    if(distance>bestDistance){best=candidate;bestDistance=distance}
    if(distance<48)continue;
    return candidate;
  }
  if(best)return best;
  for(let value=0;value<=usedSet.size;value++){const candidate='#'+value.toString(16).padStart(6,'0');if(!usedSet.has(candidate))return candidate}
}
function markerValidation(name,color,excludeId=null){
  if(!name)return i18nSource('Marker needs a name.');
  if(!/^#[0-9a-f]{6}$/i.test(color))return i18nSource('Enter a valid six-digit hex color.');
  const others=state.markers.filter(marker=>entityId(marker.id)!==entityId(excludeId));
  if(others.some(marker=>String(marker.name||'').trim().toLowerCase()===name.toLowerCase()))return i18nText('marker.name_exists',{name});
  if(others.some(marker=>String(marker.color||'').toLowerCase()===color.toLowerCase()))return i18nSource('That color is already used by another marker.');
  return '';
}
function markerForm(marker=null){const color=marker?.color||suggestMarkerColor();return `<div class="field"><label>{{i18n:dynamic.html.text.label.450ca425}}</label><input id="markerName" value="${escapeHtml(marker?.name||'')}" placeholder="{{i18n:dynamic.html.attr.placeholder.3da16415}}"></div><div class="field"><label>{{i18n:dynamic.html.text.label.40a966a4}} <span class="optional-label">{{i18n:dynamic.html.text.span.196b480c}}</span></label><textarea id="markerDescription" rows="4" placeholder="{{i18n:dynamic.html.attr.placeholder.e34cc91a}}">${escapeHtml(marker?.description||'')}</textarea></div><div class="field"><label>{{i18n:dynamic.html.text.label.f277c9a9}}</label><div class="color-input-row"><input id="markerColor" type="color" value="${color}"><input id="markerColorText" value="${color}" maxlength="7"></div></div>`;}
function wireMarkerColor(){const picker=$('#markerColor'),text=$('#markerColorText');const sync=value=>{if(/^#[0-9a-f]{6}$/i.test(value))picker.value=value};picker.oninput=()=>{text.value=picker.value};text.oninput=()=>sync(text.value);}
function newMarkerDialog(arg=null){
  const callback=typeof arg==='function'?arg:null,items=callback?null:(arg?.items||null),selected=items?.length?items:null,confirm=selected?'Create & highlight':'Create';
  showNestedModal('New Marker',markerForm(),`<button id="createMarkerConfirm">${confirm}</button>`);wireMarkerColor();
  const button=$('#createMarkerConfirm'),frame=modalRevision,project=currentProjectIdentity(),user=currentUserIdentity();let pending=false;
  button.onclick=async()=>{
    if(pending||frame!==modalRevision||project!==currentProjectIdentity()||user!==currentUserIdentity())return;
    const name=$('#markerName').value.trim(),description=$('#markerDescription').value.trim(),color=$('#markerColorText').value.trim().toLowerCase(),problem=markerValidation(name,color);
    if(problem){toast(problem);return}
    pending=true;button.disabled=true;
    try{
      let marker;await withStructuralUndo(`Create marker: ${name}`,async()=>{marker=await api('/api/labels',{method:'POST',body:JSON.stringify({name,description,color})})},{view:currentView(),chapterId:state.chapter?.id,canvasId:state.currentCanvas?.id});
      if(project!==currentProjectIdentity()||user!==currentUserIdentity())return;
      // Like icon-marker creation, reconcile the committed row directly. A full
      // bootstrap here can finish after the next action and erase its UI state.
      const existing=state.markers.find(item=>entityId(item.id)===entityId(marker.id));
      if(existing)Object.assign(existing,marker);else state.markers.push(marker);
      state.markers.sort((a,b)=>a.name.localeCompare(b.name));renderMarkers();renderLegendDrawer();
      if(frame!==modalRevision)return;
      closeModal();callback?.(marker);
      if(selected?.length){rememberMarkupMarkerUse(marker.id);await applyAnnotation('highlight',selected,marker.id,'');toast(i18nText('markup.highlighted_with',{name:marker.name}))}
    }catch(error){if(frame===modalRevision)toast(error.message||'Marker could not be created.')}
    finally{pending=false;button.disabled=false}
  };

}
function markerMenuItems(id){return[{label:'Navigate',action:()=>navigateMarker(id)},{label:i18nText(markerIsHidden(id)?'marker.show_highlights':'marker.hide_highlights'),action:()=>toggleMarkerVisibility(id)},{label:'Details',action:()=>editMarker(id)},{label:'Delete',danger:true,action:()=>editMarker(id,true)}]}
function openMarkerMenu(event,id){
  hideMarkerPanelHover();const marker=state.markers.find(m=>entityId(m.id)===entityId(id));if(!marker)return;
  if(event.type==='contextmenu')openContextMenu(event.clientX,event.clientY,markerMenuItems(id));
  else{const rect=event.currentTarget.getBoundingClientRect();openContextMenu(rect.left,rect.bottom+4,markerMenuItems(id),{anchorRect:rect})}
}
function editMarker(id,openDelete=false){const marker=state.markers.find(m=>m.id===id);if(!marker)return;showModal('Marker Details',markerForm(marker),'<button id="deleteMarkerConfirm" class="danger">{{i18n:dynamic.html.text.button.56878b06}}</button><button id="saveMarkerConfirm">{{i18n:dynamic.html.text.button.9faf5fce}}</button>');wireMarkerColor();$('#saveMarkerConfirm').onclick=async()=>{const values={name:$('#markerName').value.trim(),description:$('#markerDescription').value.trim(),color:$('#markerColorText').value.trim().toLowerCase()},problem=markerValidation(values.name,values.color,id);if(problem){toast(problem);return}try{await withStructuralUndo(`Edit marker: ${marker.name}`,()=>api(`/api/labels/${id}`,{method:'PATCH',body:JSON.stringify(values)}),{view:currentView(),chapterId:state.chapter?.id,canvasId:state.currentCanvas?.id})}catch(error){toast(error.message||'Marker could not be updated.');return}for(const node of state.canvasNodes)if(entityId(node.label_id)===id)node.color=values.color;for(const edge of state.canvasEdges)if(entityId(edge.marker_id)===id)edge.color=values.color;closeModal();await refresh(false);renderMarkers();renderNodes();renderLegendDrawer();await reloadManuscriptView();};$('#deleteMarkerConfirm').onclick=async()=>{const usage=await api(`/api/labels/${id}/usage`),detail=usage.total?i18nText(usage.total===1?'marker.delete_usage.one':'marker.delete_usage.many',{count:i18nNumber(usage.total)}):i18nSource('It is not currently in use.');if(!await confirmDialog('Delete Marker',i18nText('confirm.delete_marker',{name:marker.name,detail}),{confirmLabel:'Delete marker',danger:true}))return;dismissModalTree();await withStructuralUndo(`Delete marker: ${marker.name}`,()=>api(`/api/labels/${id}`,{method:'DELETE'}),{view:currentView(),chapterId:state.chapter?.id,canvasId:state.currentCanvas?.id});if(entityId(state.activeMarkupMarkerId)===entityId(id))state.activeMarkupMarkerId=null;for(const node of state.canvasNodes)if(entityId(node.label_id)===id)node.label_id=null;for(const edge of state.canvasEdges)if(entityId(edge.marker_id)===id)edge.marker_id=null;await refresh(false);renderMarkers();renderNodes();renderLegendDrawer();await reloadManuscriptView();toast('Marker deleted')};if(openDelete)setTimeout(()=>$('#deleteMarkerConfirm')?.click(),0)}
async function ensureSavedSelection(items){await flushSave();for(const item of items){if(item.block_id?.startsWith?.('tmp_'))item.block_id=item.wrap.dataset.blockId}}
function annotationPayloadItem(item){return {block_id:item.block_id||null,chapter_id:item.block_id?null:(item.chapter_id||null),start_offset:item.start_offset,end_offset:item.end_offset,selected_text:item.selected_text||'',prefix_context:item.prefix_context||'',suffix_context:item.suffix_context||''}}
async function applyAnnotation(type,items,markerId=null,body=''){await ensureSavedSelection(items);await withStructuralUndo(`Add ${type}`,()=>api('/api/annotations/batch',{method:'POST',body:JSON.stringify({annotation_type:type,label_id:markerId,body,items:items.map(annotationPayloadItem)})}),{view:'manuscript',chapterId:items[0]?.chapter_id});state.lastRevisionLabel='Editorial markup';await reloadManuscriptView();}
async function clearMarkerHighlights(items){await ensureSavedSelection(items);let result;await withStructuralUndo('Clear markers',async()=>{result=await api('/api/annotations/clear-highlights',{method:'POST',body:JSON.stringify({items:items.map(annotationPayloadItem),...(state.runtime?.mode!=='local'?{offset_unit:'utf16'}:{})})})},{view:'manuscript',chapterId:items[0]?.chapter_id});state.lastRevisionLabel='Editorial markup';await reloadManuscriptView();return result||{changed:0}}
async function useClearMarkers(){
  const items=markupSelectionItems();
  if(items.length){state.activeMarkupSelectionKey=null;state.activeMarkupMarkerId=null;const result=await clearMarkerHighlights(items);renderMarkers();toast(result.changed?'Markers cleared':'No markers in selection');return}
  state.activeMarkupClear=!state.activeMarkupClear;state.activeMarkupMarkerId=null;state.activeMarkupSelectionKey=null;renderMarkers();toast(state.activeMarkupClear?'Clear markers active':i18nSource('Marker tool off'));
}
async function useMarker(id){
  const marker=state.markers.find(m=>entityId(m.id)===entityId(id));if(!marker)return;
  const items=markupSelectionItems();
  if(items.length){state.activeMarkupSelectionKey=null;rememberMarkupMarkerUse(id);await applyAnnotation('highlight',items,id,'');renderMarkers();toast(i18nText('markup.highlighted_with',{name:marker.name}));return}
  state.activeMarkupClear=false;state.activeMarkupMarkerId=entityId(state.activeMarkupMarkerId)===entityId(id)?null:id;if(state.activeMarkupMarkerId)rememberMarkupMarkerUse(id);state.activeMarkupSelectionKey=null;renderMarkers();
  toast(state.activeMarkupMarkerId?i18nText('markup.highlighter_active',{name:marker.name}):i18nSource('Highlighter off'));
}
function markerSelectionKey(items){return items.map(x=>`${x.block_id||`chapter:${x.chapter_id}`}:${x.start_offset}:${x.end_offset}`).join('|')}
async function applyActiveMarkupSelection(){
  if((!state.activeMarkupMarkerId&&!state.activeMarkupClear)||state.manuscriptPointerSelecting)return;const items=markupSelectionItems();if(!items.length)return;const key=markerSelectionKey(items);if(key===state.activeMarkupSelectionKey)return;state.activeMarkupSelectionKey=key;hideSelectionToolbar();try{if(state.activeMarkupClear)await clearMarkerHighlights(items);else{rememberMarkupMarkerUse(state.activeMarkupMarkerId);await applyAnnotation('highlight',items,state.activeMarkupMarkerId,'')}}catch(error){state.activeMarkupSelectionKey=null;throw error}
}
async function navigateMarker(id){
  const marker=state.markers.find(m=>entityId(m.id)===entityId(id));if(!marker)return;const params=new URLSearchParams({status:'open',label_id:String(id)});const annotations=(await apiList(`/api/annotations?${params}`,'annotations')).filter(a=>a.annotation_type==='highlight');
  if(!annotations.length)return toast(i18nText('markup.no_highlights',{name:marker.name}));state.find={hits:annotations.map(a=>({block_id:a.block_id,chapter_id:a.chapter_id,chapter_title_anchor:!a.block_id&&!!a.chapter_id,start:a.start_offset,end:a.end_offset,match:a.selected_text,chapter_title:a.chapter_title,marker_body:a.body,marker_id:a.label_id})),index:-1,query:'',navigatingMarkup:true};closeMarkupPanel();showFindNavigatorForExistingHits();return navigateFind(1);
}
async function commentSelection(items){await beginCommentComposer(items)}
function paintMarkerHighlights(){
  const annotations=visibleAnnotations().filter(a=>a.annotation_type==='highlight'&&!a.stale&&a.label_color&&!markerIsHidden(a.label_id));
  // CSS Custom Highlight API keeps markup semantic and leaves manuscript DOM untouched.
  if(!globalThis.CSS?.highlights)return;
  for(const name of [...CSS.highlights.keys()])if(String(name).startsWith('marker-'))CSS.highlights.delete(name);
  $$('style[id^="style-marker-"]').forEach(x=>x.remove());
  const groups=new Map();for(const annotation of annotations){if(!groups.has(annotation.label_color))groups.set(annotation.label_color,[]);groups.get(annotation.label_color).push(annotation)}
  let index=0;for(const [color,items] of groups){const ranges=[];for(const a of items){const prose=a.block_id?$(`.manuscript-block-wrap[data-block-id="${CSS.escape(a.block_id)}"] .manuscript-block`):chapterTitleTextElement(entityId(a.chapter_id));if(!prose)continue;const r=markerRangeFromOffsets(prose,a.start_offset,a.end_offset,a.body);if(r)ranges.push(r)}if(!ranges.length)continue;const name=`marker-${index++}`;CSS.highlights.set(name,new Highlight(...ranges));let style=$(`#style-${name}`);if(!style){style=document.createElement('style');style.id=`style-${name}`;document.head.appendChild(style)}style.textContent=`::highlight(${name}){background:${color};color:${markerTextColor(color)}}`;}
}
const editingMarkerOffsetCache=new WeakMap();
function markerRangeFromOffsets(root,start,end,body=''){
  // New automated ranges use canonical Python/code-point anchors so existing
  // reanchoring remains correct. Translate only those to DOM UTF-16 offsets.
  // Manual/legacy annotations keep their existing interpretation unchanged.
  if(String(body).startsWith('editing-search/v1:')){
    const text=root.textContent;let cached=editingMarkerOffsetCache.get(root);
    if(!cached||cached.text!==text){
      const offsets=new Uint32Array(text.length+1);let point=0,unit=0;
      for(const character of text){offsets[point++]=unit;unit+=character.length}
      offsets[point]=unit;cached={text,offsets,points:point};editingMarkerOffsetCache.set(root,cached);
    }
    start=cached.offsets[Math.min(cached.points,Math.max(0,start))];end=cached.offsets[Math.min(cached.points,Math.max(0,end))];
  }
  return rangeFromOffsets(root,start,end);
}
function rangeFromOffsets(root,start,end){const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let node,at=0,startNode=null,startOff=0,endNode=null,endOff=0;while((node=walker.nextNode())){const next=at+node.nodeValue.length;if(startNode===null&&start>=at&&start<=next){startNode=node;startOff=start-at}if(end>=at&&end<=next){endNode=node;endOff=end-at;break}at=next}if(!startNode||!endNode)return null;const r=document.createRange();r.setStart(startNode,startOff);r.setEnd(endNode,endOff);return r;}


