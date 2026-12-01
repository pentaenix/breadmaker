"""Task marker creation follows the existing in-picker creation workflow."""
from playwright.sync_api import expect

from tests.test_v10569_narration_browser import browser


def task_marker_picker(home, local):
    with browser(home, local=local) as (_, page, _):
        task = page.evaluate("""async()=>{
            const marker=await api('/api/labels',{method:'POST',body:JSON.stringify({
                name:'Existing marker',color:'#779977'})});
            const task=await api('/api/tasks',{method:'POST',body:JSON.stringify({
                title:'Marker picker task',marker_id:marker.id,status:'open'})});
            await refresh(false);setView('tasks');await loadTasks();return task;
        }""")
        page.locator('#taskList .task-row').filter(has_text='Marker picker task').click()
        picker = page.locator('#taskMarker')
        expect(picker).to_have_value(str(task['marker_id']))
        expect(page.locator('#taskCreateMarker')).to_have_count(0)
        expect(picker.locator('option').last).to_have_text('+ New marker…')
        page.locator('#taskName').fill('Keep this task draft')
        page.locator('#taskDescription').fill('Keep the unsaved description too.')

        # Cancelling creation restores the most recent choice, including No marker.
        for value in ('', str(task['marker_id'])):
            picker.select_option(value)
            picker.select_option('new')
            expect(page.locator('#markerName')).to_be_visible()
            page.locator('#modalClose').click()
            expect(picker).to_have_value(value)
            expect(page.locator('#taskName')).to_have_value('Keep this task draft')
            expect(page.locator('#taskDescription')).to_have_value('Keep the unsaved description too.')

        picker.select_option('new')
        page.locator('#markerName').fill('New task marker')
        page.locator('#createMarkerConfirm').click()
        expect(page.locator('#markerName')).to_have_count(0)
        expect(picker.locator('option:checked')).to_have_text('New task marker')
        expect(picker.locator('option').last).to_have_attribute('value', 'new')
        created_id = picker.input_value()
        assert created_id and created_id != 'new'
        expect(page.locator('#taskName')).to_have_value('Keep this task draft')
        page.locator('#saveTask').click()
        expect(page.locator('#modal')).to_be_hidden()
        saved = page.evaluate("async id=>(await apiList('/api/tasks','tasks')).find(task=>task.id===id)", task['id'])
        assert str(saved['marker_id']) == created_id
        assert saved['description'] == 'Keep the unsaved description too.'


def test_local_task_marker_creation_and_cancel_preserve_draft(tmp_path):
    task_marker_picker(tmp_path, True)


def test_hosted_task_marker_creation_and_cancel_preserve_draft(tmp_path):
    task_marker_picker(tmp_path, False)
