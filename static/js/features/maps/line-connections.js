const MAP_LINE_CONNECT_HOVER_MS = 300;
const MAP_LINE_CONNECT_HIDE_GRACE_MS = 450;
const MAP_LINE_CONNECT_MIN_SEGMENT_STATION_WIDTHS = 5;
let mapLineConnectionListeners;

function mapLineConnectSegments(plan, zoom) {
  const minScreenLength = mapStationOuterRadius() * 2 * MAP_LINE_CONNECT_MIN_SEGMENT_STATION_WIDTHS;
  const segments = [];
  for (const run of plan.runs || []) {
    const stations = (run.entries || [])
      .filter(entry => entry.item.item_type === 'stop' &&
        entry.renderStartAxis > run.startAxis + .01 && entry.renderStartAxis < run.endAxis - .01)
      .map(entry => entry.renderStartAxis).sort(compareEntityIds);
    const boundaries = [run.startAxis, ...stations, run.endAxis];
    for (let i = 1; i < boundaries.length; i++) {
      const startAxis = boundaries[i - 1], endAxis = boundaries[i];
      if ((endAxis - startAxis) * Math.max(.01, zoom) < minScreenLength) continue;
      segments.push({index:segments.length, startAxis, endAxis, centerAxis:(startAxis + endAxis) / 2});
    }
  }
  return segments;
}

function bindMapLineConnections(svg, layout) {
  mapLineConnectionListeners?.abort();
  const binding = new AbortController();
  mapLineConnectionListeners = binding;
  const {signal} = binding;
  const entries = new Map();
  const horizontal = layout.orientation === 'horizontal';
  let hovered = null, visible = null, showTimer, hideTimer;

  function hide() {
    clearTimeout(showTimer);
    clearTimeout(hideTimer);
    hideTimer = undefined;
    visible?.affordance.classList.remove('visible');
    visible = null;
    hovered = null;
  }

  function placeHandle() {
    if (!hovered || visible !== hovered.entry || visible.dragging) return;
    const {entry, axis, shift} = hovered;
    const anchor = shift ? entry.centerAxis : metroClamp(axis, entry.startAxis, entry.endAxis);
    if (entry.axis === anchor) return;
    entry.axis = anchor;
    const main = layout.axisMargin + anchor;
    const center = horizontal ? 'cx' : 'cy';
    entry.handle.setAttribute(center, main);
    entry.hit.setAttribute(center, main);
    entry.stem.setAttribute(horizontal ? 'x1' : 'y1', main);
    entry.stem.setAttribute(horizontal ? 'x2' : 'y2', main);
  }

  function leaveTrack() {
    clearTimeout(showTimer);
    hovered = null;
    if (visible && hideTimer === undefined) {
      hideTimer = setTimeout(hide, MAP_LINE_CONNECT_HIDE_GRACE_MS);
    }
  }

  function updateHover(event) {
    if (event.buttons || event.pointerType === 'touch' || visible?.dragging) return;
    if (event.target.closest('.map-item,.map-line-handle,.map-span-handle')) {
      hide();
      return;
    }
    const point = mapLocalPoint(event, svg);
    const axis = (horizontal ? point.x : point.y) - layout.axisMargin;
    const cross = horizontal ? point.y : point.x;
    const route = event.target.closest('.map-route');
    // Keep the grip fixed while the pointer crosses the stem or reaches the knob.
    if (visible && (event.target.closest('.map-line-connect-affordance') === visible.affordance ||
        (!route && Math.abs(axis - visible.axis) <= visible.hitRadius &&
          cross >= visible.lane && cross <= visible.lane + visible.distance + visible.hitRadius))) {
      clearTimeout(hideTimer);
      hideTimer = undefined;
      hovered = null;
      return;
    }
    const entry = entries.get(route?.parentNode)?.find(segment => axis >= segment.startAxis && axis <= segment.endAxis);
    if (!entry) {
      if (route) hide();
      else leaveTrack();
      return;
    }
    if (visible === entry || hovered?.entry === entry) {
      clearTimeout(hideTimer);
      hideTimer = undefined;
      hovered = {entry, axis, shift:event.shiftKey};
      placeHandle();
      return;
    }
    hide();
    hovered = {entry, axis, shift:event.shiftKey};
    showTimer = setTimeout(() => {
      visible = entry;
      placeHandle();
      entry.affordance.classList.add('visible');
    }, MAP_LINE_CONNECT_HOVER_MS);
  }

  function updateShift(event) {
    if (event.key !== 'Shift' || !hovered || !svg.getClientRects().length) return;
    hovered.shift = event.shiftKey;
    placeHandle();
  }

  svg.addEventListener('pointerover', updateHover, {signal});
  svg.addEventListener('pointermove', updateHover, {signal});
  svg.addEventListener('pointerleave', leaveTrack, {signal});
  document.addEventListener('keydown', updateShift, {signal});
  document.addEventListener('keyup', updateShift, {signal});
  window.addEventListener('blur', hide, {signal});
  signal.addEventListener('abort', hide, {once:true});
  return {entries, signal};
}

function renderMapLineConnectHandles(group, line, plan, lane, svg, layout, zoom, connections) {
  const segments = mapLineConnectSegments(plan, zoom);
  if (!segments.length) return;
  const horizontal = layout.orientation === 'horizontal';
  const distance = 30;
  const routeEdge = MAP_ROUTE_WIDTH / 2 - 1;
  const hitRadius = metroClamp(10 / zoom, 8, distance - MAP_ROUTE_WIDTH / 2 - 1);
  const entries = segments.map(segment => {
    const origin = mapAxisCoordinate(layout, segment.centerAxis, lane);
    const center = {cx:origin.x + (horizontal ? 0 : distance), cy:origin.y + (horizontal ? distance : 0)};
    const affordance = svgNode('g', {class:'map-line-connect-affordance',
      'data-map-line-connect-affordance':line.id, 'data-map-line-connect-segment':segment.index});
    const stem = svgNode('line', {x1:origin.x + (horizontal ? 0 : routeEdge),
      y1:origin.y + (horizontal ? routeEdge : 0), x2:center.cx, y2:center.cy,
      class:'map-line-connect-stem', stroke:line.color, 'stroke-width':2});
    const hit = svgNode('circle', {...center, r:hitRadius, class:'map-line-connect-hit', fill:'transparent'});
    const handle = svgNode('circle', {...center, r:6, class:'map-line-connect-handle',
      fill:'var(--map-background,#f3f3f1)', stroke:line.color, 'stroke-width':2.5,
      'data-map-line-connect':line.id, 'data-map-line-connect-segment':segment.index,
      'aria-label':i18nSource('Connect to Another Line…')});
    affordance.append(stem, hit, handle);
    group.appendChild(affordance);
    const entry = {...segment, affordance, stem, handle, hit, hitRadius, lane, distance, axis:segment.centerAxis, dragging:false};
    wireMapLineConnectionDrag(entry, line, plan, svg, layout, connections.signal);
    return entry;
  });
  connections.entries.set(group, entries);
}

function wireMapLineConnectionDrag(entry, line, plan, svg, layout, session) {
  const {affordance, handle, stem, lane} = entry;
  affordance.onpointerdown = event => {
    if (event.button !== 0 || entry.dragging) return;
    event.preventDefault();
    event.stopPropagation();
    const {pointerId} = event;
    const axis = entry.axis;
    const origin = mapAxisCoordinate(layout, axis, lane);
    const position = mapLinePositionAtDisplayAxis(plan, axis);
    const stage = svg.closest('.map-stage');
    const initial = mapLocalPoint(event, svg);
    const drag = new AbortController();
    const {signal} = drag;
    let preview;
    entry.dragging = true;
    stage?.classList.add('connecting-direct');
    affordance.setPointerCapture(pointerId);

    function cleanup() {
      drag.abort();
      entry.dragging = false;
      stage?.classList.remove('connecting-direct');
      clearMapConnectTarget();
      preview?.remove();
      if (affordance.hasPointerCapture(pointerId)) affordance.releasePointerCapture(pointerId);
    }

    function move(event) {
      if (event.pointerId !== pointerId) return;
      const local = mapLocalPoint(event, svg);
      if (!preview) {
        if (Math.hypot(local.x - initial.x, local.y - initial.y) < 2) return;
        preview = svgNode('path', {class:'map-connection-preview', stroke:line.color,
          'stroke-width':4, fill:'none', 'stroke-linecap':'round'});
        svg.appendChild(preview);
      }
      handle.setAttribute('cx', local.x);
      handle.setAttribute('cy', local.y);
      stem.setAttribute('x2', local.x);
      stem.setAttribute('y2', local.y);
      preview.setAttribute('d', mapJunctionPath(origin, local, layout));
      mapConnectionTargetAt(event.clientX, event.clientY, line.id, svg, layout);
    }

    async function finish(event) {
      if (event.pointerId !== pointerId) return;
      const moved = !!preview;
      const target = moved ? mapConnectionTargetAt(event.clientX, event.clientY, line.id, svg, layout) : null;
      cleanup();
      if (!target) {
        renderMapVisual();
        if (moved) toast(mapConnectionDropProblemAt(event.clientX, event.clientY, line.id), 4200);
        return;
      }
      try {
        await createMapLinePointConnection(line, position, target);
      } catch (error) {
        renderMapVisual();
        toast(error.message, 4200);
      }
    }

    function cancel(event) {
      if (event.pointerId !== pointerId) return;
      cleanup();
      renderMapVisual();
    }

    affordance.addEventListener('pointermove', move, {signal});
    affordance.addEventListener('pointerup', finish, {signal});
    affordance.addEventListener('pointercancel', cancel, {signal});
    affordance.addEventListener('lostpointercapture', cancel, {signal});
    session.addEventListener('abort', cleanup, {once:true, signal});
  };
}

async function createMapLinePointConnection(line, position, target) {
  const targetPayload = target.kind === 'item'
    ? {to_item_id:target.itemId, to_edge:target.edge || 'point'}
    : {to_line_id:target.lineId, to_edge:'point', to_planned_position:target.position,
      to_schematic_position:target.position};
  const mapId = state.currentMap.id;
  let created;
  await withStructuralUndo(`Connect Map line: ${line.name}`, async () => {
    created = await api(`/api/maps/${mapId}/junctions`, {
      method:'POST',
      body:JSON.stringify({kind:'merge', from_line_id:line.id, from_edge:'point',
        from_planned_position:position, from_schematic_position:position, ...targetPayload})
    });
  }, {view:'maps', mapId});
  if (state.currentMap?.id !== mapId) return;
  state.selectedMapJunctionId = created.id;
  state.selectedMapItemId = null;
  state.currentMapLineId = line.id;
  await reloadCurrentMap();
  closeMapInspector();
  toast('Lines connected');
}
