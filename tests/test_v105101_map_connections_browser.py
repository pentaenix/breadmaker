"""Map line connections follow the rendered route and keep a stable drag origin."""

import pytest
import requests

from test_v41812_browser import _new_project, _page, _shutdown_page, scene_browser, scene_live_server


def _post(base, path, **payload):
    response = requests.post(base + path, json=payload, timeout=10)
    response.raise_for_status()
    return response.json()


def _map(base, orientation):
    _new_project(base, f'{orientation.title()} line connections')
    story = _post(base, '/api/maps', name='Connection placement', orientation=orientation,
                  layout_mode='scaled', label_mode='hidden', ruler='none')
    path = f"/api/maps/{story['id']}/lines"
    source = _post(base, path, name='Source', planned_start=.05, planned_end=.95)
    target = _post(base, path, name='Target', planned_start=.05, planned_end=.95)
    return story, source, target


def _open_map(page, story):
    page.locator('[data-view="maps"]').click()
    page.locator(f".map-tree-map-row[data-map-id='{story['id']}']").click()


def _route(page, line):
    return page.locator(f"#mapSvg [data-map-line-route='{line['id']}']").first


def _point_on_route(route, fraction):
    return route.evaluate("""(line, fraction) => {
        const point = line.ownerSVGElement.createSVGPoint();
        point.x = line.x1.baseVal.value + fraction * (line.x2.baseVal.value - line.x1.baseVal.value);
        point.y = line.y1.baseVal.value + fraction * (line.y2.baseVal.value - line.y1.baseVal.value);
        const {x,y} = point.matrixTransform(line.getScreenCTM());
        return [x,y];
    }""", fraction)


def _connector(page, line):
    return page.locator(f"#mapSvg [data-map-line-connect-affordance='{line['id']}']").first


def _handle_center(connector):
    box = connector.locator('.map-line-connect-handle').bounding_box()
    assert box
    return box['x'] + box['width'] / 2, box['y'] + box['height'] / 2


def _saved_connection(page, base, story):
    page.locator('#mapSvg [data-map-junction]').wait_for(state='attached')
    response = requests.get(base + f"/api/maps/{story['id']}", timeout=10)
    response.raise_for_status()
    junction, = response.json()['junctions']
    return junction


def test_map_line_connection_tracks_hover_and_saves_that_origin(scene_live_server, scene_browser):
    base = scene_live_server
    story, source, target = _map(base, 'horizontal')
    page, errors = _page(base, scene_browser)
    try:
        _open_map(page, story)
        route = _route(page, source)
        connector = _connector(page, source)
        page.mouse.move(*_point_on_route(route, .24))
        connector.locator('xpath=self::*[contains(@class, "visible")]').wait_for(state='attached')

        x, y = _point_on_route(route, .33)
        page.mouse.move(x, y, steps=6)
        handle_x, handle_y = _handle_center(connector)
        assert handle_x == pytest.approx(x, abs=1)

        # Give the pointer time to cross the stem and then grab the larger hit area.
        page.mouse.move(x, (y + handle_y) / 2)
        page.wait_for_timeout(520)
        assert 'visible' in connector.get_attribute('class').split()
        page.mouse.move(handle_x + 8, handle_y)
        page.mouse.down()
        page.mouse.move(*_point_on_route(_route(page, target), .45), steps=8)
        page.mouse.up()

        junction = _saved_connection(page, base, story)
        assert junction['from_line_id'] == source['id']
        assert junction['to_line_id'] == target['id']
        assert junction['from_planned_position'] == pytest.approx(.05 + .90 * .33, abs=.01)
        assert not errors, errors
    finally:
        requests.post(base + '/api/lease/release',
                      headers={'X-Breadmaker-Client':'v41812-browser'}, timeout=5)
        _shutdown_page(page)


def test_map_line_connection_shift_snaps_to_vertical_segment_midpoint(scene_live_server, scene_browser):
    base = scene_live_server
    story, source, target = _map(base, 'vertical')
    _post(base, f"/api/map-lines/{source['id']}/items", item_type='stop', title='Divider',
          planned_start=.5, schematic_start=.5)
    page, errors = _page(base, scene_browser)
    try:
        _open_map(page, story)
        route = _route(page, source)
        connector = _connector(page, source)
        midpoint_y = _handle_center(connector)[1]
        x, y = _point_on_route(route, .15)
        page.keyboard.down('Shift')
        page.mouse.move(x, y)
        connector.locator('xpath=self::*[contains(@class, "visible")]').wait_for(state='attached')
        assert _handle_center(connector)[1] == pytest.approx(midpoint_y, abs=1)
        assert abs(midpoint_y - y) > 10

        # Toggling Shift takes effect even while the pointer is stationary.
        page.keyboard.up('Shift')
        assert _handle_center(connector)[1] == pytest.approx(y, abs=1)
        page.keyboard.down('Shift')
        handle_x, handle_y = _handle_center(connector)
        assert handle_y == pytest.approx(midpoint_y, abs=1)
        page.mouse.move(x, midpoint_y)
        page.mouse.move(handle_x, midpoint_y, steps=6)
        page.mouse.down()
        page.keyboard.up('Shift')
        page.mouse.move(*_point_on_route(_route(page, target), .18), steps=8)
        page.mouse.up()

        junction = _saved_connection(page, base, story)
        assert junction['from_line_id'] == source['id']
        assert junction['to_line_id'] == target['id']
        assert junction['from_planned_position'] == pytest.approx((.05 + .5) / 2, abs=.01)
        assert not errors, errors
    finally:
        requests.post(base + '/api/lease/release',
                      headers={'X-Breadmaker-Client':'v41812-browser'}, timeout=5)
        _shutdown_page(page)
