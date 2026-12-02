"""A stock proof is not a CHECK receipt or marking/export permission."""
from copy import deepcopy
import pytest

from ae_engine.manufacturing_api import verify_custom_marking_stock
from tests.test_issue3414_custom_source_owner import _create, _snapshot, _stock


def test_saved_custom_stock_proof_revalidates_owner_and_rejects_swapped_geometry(tmp_path, monkeypatch):
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from ae_engine import operator_selected_marking_receipt as receipts
    workspace, key = _create()
    path = write_project(tmp_path / 'stock.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': _snapshot(workspace)})
    saved = read_project(path)['snapshot']
    _, geometry = _stock(saved, key)
    monkeypatch.setattr(receipts, 'open_selected_owner_receipt', lambda *a, **k: pytest.fail('CHECK receipt must not be used'))
    witness = verify_custom_marking_stock(saved, key, geometry)
    assert witness.owner_id == saved['workspace']['custom_parts']['items'][key]['physical_owner_id']
    witness.assert_current(saved, geometry)
    from ae_engine.operator_custom_marking_stock import CustomMarkingStockWitness
    fabricated = CustomMarkingStockWitness(key, "root-owner:" + "0" * 32, witness.source_sha256)
    with pytest.raises(ValueError, match="CUSTOM_MARKING_STOCK_STALE"):
        fabricated.assert_current(saved, geometry)
    other, same_key = _create()
    other_snapshot = _snapshot(other)
    _, other_geometry = _stock(other_snapshot, same_key)
    with pytest.raises(ValueError):
        witness.assert_current(other_snapshot, other_geometry)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        verify_custom_marking_stock(saved, key, other_geometry)
    missing = deepcopy(saved)
    missing['workspace']['custom_parts']['items'][key].pop('physical_owner_id')
    with pytest.raises(ValueError):
        verify_custom_marking_stock(missing, key, geometry)
