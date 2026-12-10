"""Exercise Main callbacks with real Engine, saved source and Project controller (no Tk)."""
from types import SimpleNamespace

from ae_engine import manufacturing_api as api
from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
from phase6_project_controller import Phase6ProjectController
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_project import PAIRS, source


class Text:
    value = ''

    def set(self, text):
        self.value = text

    def get(self):
        return self.value

    def state(self, _value):
        pass

    def configure(self, **kwargs):
        self.value = kwargs.get('text', self.value)

    def grid(self, **_kwargs):
        pass

    def cget(self, _key):
        return self.value


def test_three_cover_collect_preview_cancel_source_drift_and_commit(tmp_path, source):
    v19, path = source
    raw = path.read_bytes()
    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                           schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    proposal, result, _ = api.project_wire_pull_three_independent_covers_workspace(v19)
    ctl.designer = SimpleNamespace(_phase6_3d_display_mode='assembly',
                                   _phase6_input_snapshot=dict(v19),
                                   _phase6_committed_source_result=result)
    ctl._source_snapshot, ctl.proposal, ctl._committed_result = v19, proposal, result
    ctl._dirty_fields = set()
    ctl._dirty = False
    ctl._preview = ctl._independent_pending = ctl._independent_detached_pending = None
    ctl._pending_part_fold_edit = ctl._mesh_selected_face = ctl._three_selected_cover = None
    ctl._three_pair_rows, ctl._three_pair_receipt = {}, None
    ctl._source_epoch = ctl.controller.project_load_epoch
    ctl.host = SimpleNamespace(fold_designer_app=ctl.designer)
    ctl.designer._wire_pull_source_controls = ctl
    for key in ('_assembly_face_mode', 'independent_fixed_id', 'independent_fixed_bounds',
                'independent_fixed_rotation', 'status', '_check_banner',
                'independent_cover_confirm_button', 'independent_cover_cancel_button'):
        setattr(ctl, key, Text())
    ctl._assembly_face_mode.set('cover')

    def display(proposal, current, **_kwargs):
        ctl.designer._phase6_committed_source_result = current

    def restore(snapshot):
        ctl._source_snapshot = snapshot
        ctl._preview = ctl._independent_pending = ctl._three_pair_receipt = None
        ctl._three_pair_rows.clear()

    ctl._display, ctl.restore = display, restore

    def enter(key, bounds, rotation):
        ctl.independent_fixed_id.set(key)
        ctl.independent_fixed_bounds.set(','.join(map(str, bounds)))
        ctl.independent_fixed_rotation.set(str(rotation))

    enter(*PAIRS[0])
    assert not ctl.record_three_independent_pair_row()  # no 3D hit
    assert not ctl.preview_independent_covers(fixed_pairs=True)

    def collect():
        for key, bounds, rotation in PAIRS:
            ctl._three_selected_cover = key  # native ray/pick wiring separately tested
            enter(key, bounds, rotation)
            assert ctl.record_three_independent_pair_row(), ctl.status.get()

    collect()
    assert ctl.preview_independent_covers(fixed_pairs=True), ctl.status.get()
    assert ctl.controller.committed_snapshot() == v19
    assert ctl.cancel_independent_covers()
    assert ctl.controller.committed_snapshot() == v19
    collect()
    assert ctl.preview_independent_covers(fixed_pairs=True), ctl.status.get()
    path.write_bytes(raw + b'\n')
    try:
        assert not ctl.confirm_independent_covers()
        assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' in ctl.status.get()
        assert ctl.controller.committed_snapshot() == v19
    finally:
        path.write_bytes(raw)
    assert ctl.cancel_independent_covers()
    collect()
    assert ctl.preview_independent_covers(fixed_pairs=True), ctl.status.get()
    assert ctl.confirm_independent_covers(), ctl.status.get()
    new = ctl.controller.committed_snapshot()
    saved = write_project(tmp_path/'checked.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':new})
    reopened = read_project(saved)['snapshot']
    assert len(api.project_wire_pull_three_independent_cover_fixed_pairs_check(reopened).fixed_pairs) == 12
    assert reopened['wire_pull_standard']['version'] == 21
    assert path.read_bytes() == raw
