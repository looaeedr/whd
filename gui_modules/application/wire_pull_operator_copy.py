"""Traditional Chinese operator messages for the shared-strip workflow."""
import logging

_LOG = logging.getLogger(__name__)
_STRIP_ERRORS = {
    'WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY': '混合固定條目前只供檢查，不能輸出正式 DXF。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED': '固定條的專案來源已變更，請重新開啟專案後再預覽。',
    'WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED': '固定條的專案來源已變更，請重新開啟專案後再預覽。',
    'WIRE_PULL_FIXED_GROUP_SOURCE_STALE': '目前視窗的專案來源已變更，請重新開啟專案後再預覽。',
    'WIRE_PULL_MIXED_U_STRIP_TOO_NARROW': '固定條可用板料太窄，請檢查開口與分割位置。',
    'WIRE_PULL_MIXED_U_STRIP_SCREW_MATERIAL_OR_OVERLAP': '配對孔超出可用板料或互相重疊，請調整孔位。',
    'WIRE_PULL_MIXED_U_STRIP_MATERIAL_OR_MARKING_CONFLICT': '孔位與開口、板料邊界或既有打標衝突，請調整孔位。',
}
_AUTHORED_STRIP_INSTRUCTIONS = frozenset({
    '請先選擇分割方向。',
    '請先儲存左側開口來源，再使用混合固定條。',
    '請先確認或取消目前變更。',
    '請先在組合體確認已保存的左側開口面。',
    '請先重新預覽固定條。',
    '固定條輸入或所選面已變更，請重新預覽。',
})


def strip_error_text(error: Exception) -> str:
    """Keep the original rejection in diagnostics without exposing it as text."""
    detail = str(error)
    if detail in _AUTHORED_STRIP_INSTRUCTIONS:
        return detail
    _LOG.warning('Wire-pull strip operation rejected: %s', detail)
    if detail in _STRIP_ERRORS:
        return _STRIP_ERRORS[detail]
    if isinstance(error, OSError):
        return '無法讀取固定條的專案檔，請確認檔案位置和存取權限。'
    if isinstance(error, KeyError):
        return '固定條或蓋板編號無效，請檢查配對孔資料。'
    if isinstance(error, OverflowError) or detail.startswith((
        'could not convert string to float:', 'invalid literal for int()',
    )):
        return '固定條或孔位的數字格式無效，請檢查輸入後重試。'
    if detail.startswith(('not enough values to unpack', 'too many values to unpack')):
        return '配對孔資料的欄位數不正確，請依欄位提示修正後重試。'
    return '固定條操作未完成，請檢查來源及輸入後重試。'
