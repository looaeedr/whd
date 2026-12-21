"""Traditional Chinese operator messages for wire-pull workflows."""
import logging

_LOG = logging.getLogger(__name__)

DUAL_FASTENER_CHECK_GUIDANCE = (
    '封頭與封尾雙蓋配對孔目前只供檢查。請在 3D 組合體按「確認雙蓋正式配對孔」，'
    '確認後另存專案，再輸出單一合圖 DXF。'
)


def dual_fastener_check_export_text(error: Exception) -> str | None:
    """Describe the next operator action only for the saved dual-pair CHECK."""
    if error.args != ('WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY',):
        return None
    _LOG.warning('Wire-pull dual fastener export rejected: %s', error)
    return DUAL_FASTENER_CHECK_GUIDANCE

_STRIP_ERRORS = {
    'WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED': '請先選取已存檔的右側開口面。',
    'WIRE_PULL_SHARED_OPENING_STRIP_COMMON_CUT_REQUIRED': '右側必須有單一已存檔開口。',
    'WIRE_PULL_SHARED_OPENING_STRIP_TOO_NARROW': '分割位置或開口太窄，請調整後重試。',
    'WIRE_PULL_SHARED_OPENING_STRIP_OBSTRUCTED': '固定條與其他板件干涉，請調整輸入。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_SEAM_AXIS_INVALID': '請選擇要調整的 U 或 V 分割座標。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_SEAM_POSITION_INVALID': '請輸入有效的分割座標。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_PAIRS_REQUIRE_WITHDRAWAL': '已有配對孔，無法直接變更方向；請先處理原配對孔。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_DIRECTION_REQUIRED': '請明確選擇 U 或 V 連續方向。',
    'WIRE_PULL_MIXED_FLAT_PRIMARY_CHECK_ONLY': '平板主固定條只供檢查，請確認配對孔並另存後再輸出正式 DXF。',
    'WIRE_PULL_MIXED_L_PRIMARY_CHECK_ONLY': 'L 型主固定條只供檢查，不能輸出正式 DXF。',
    'WIRE_PULL_MIXED_L_SIDE_REQUIRED': '請選擇左折或右折，再預覽主固定條。',
    'WIRE_PULL_MIXED_L_PRIMARY_PAIRS_REQUIRED': '請先為四片蓋板各設定主條配對孔，再試配 L 型主條。',
    'WIRE_PULL_SHARED_OPENING_STRIP_PLACEMENT_CHANGED': '座板與原支段不相合，請檢查座板料長。',
    'WIRE_PULL_SHARED_STRIP_APERTURE_CLEARANCE_UNPROVEN': '無法確認固定條與箱身的間隙，請檢查折邊料長。',
    'WIRE_PULL_MIXED_FORMAL_PITCH_EXCEEDED': '蓋板配對孔的孔距不符設定上限。請核對孔位與最大孔距，再重新確認。',
    'WIRE_PULL_MIXED_FORMAL_PITCH_REQUIRED': '固定條配對孔缺少有效的最大孔距，請核對專案設定。',
    'WIRE_PULL_SAVED_SOURCE_CHANGED': '專案來源已變更，請重新開啟專案後再出圖。',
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
    '請先選取並確認已存檔的右側單一開口面。',
    '請先儲存右側開口來源。',
    '右側預覽板件來源不符。',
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


_FOLD_CHECK_ERRORS = {
    'WIRE_PULL_FOLD_CHECK_EXPLICIT_SELECTION_UNSUPPORTED':
        '目前只支援左面、U 起點邊、沿 X 軸折負 90 度且貼外的折邊蓋，請重新選擇。',
    'WIRE_PULL_FOLD_CHECK_DIMENSION_INVALID': '折料、主料、跨度及厚度須為有效的正數。',
    'WIRE_PULL_FOLD_CHECK_OPENING_NOT_COVERED': '折邊蓋未完全覆蓋開口，請檢查折料、主料與跨度。',
    'WIRE_PULL_FOLD_CHECK_SOLID_PENETRATION': '折邊蓋與箱身有實體干涉，請調整後重新預覽。',
    'WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED': '專案來源已變更，請重新開啟專案後再預覽。',
    'WIRE_PULL_SAVED_SOURCE_CHANGED': '專案來源已變更，請重新開啟專案後再預覽。',
    'WIRE_PULL_PRIMARY_PROJECT_SWITCHED': '目前專案已切換，請在新專案重新預覽。',
    'WIRE_PULL_PRIMARY_UNSAVED_EDIT': '請先儲存專案，再預覽折邊蓋變更。',
    'WIRE_PULL_FOLD_CHECK_EDGE_SUPPORT_INSUFFICIENT': '選定邊的可接觸板料不足，請檢查開口與折邊尺寸。',
    'WIRE_PULL_FOLD_CHECK_BASE_REQUIRED': '目前專案不適用這組折邊蓋變更，請檢查已儲存的來源。',
}
_FOLD_CHECK_INSTRUCTIONS = frozenset({
    '請先確認或取消目前變更。',
    '請先預覽折邊蓋變更。',
    '折蓋輸入已變更；請重新預覽。',
    '請選擇蓋板面、折邊、折軸與接合方式。',
    '請明示折料、主料、跨度、厚度及角度。',
})


def folded_cover_error_text(error: Exception) -> str:
    """Show operator guidance without leaking stable technical diagnostics."""
    detail = str(error)
    if detail in _FOLD_CHECK_INSTRUCTIONS:
        return detail
    _LOG.warning('Wire-pull folded cover operation rejected: %s', detail)
    return _FOLD_CHECK_ERRORS.get(detail, '無法變更折邊蓋，請檢查開口、接合與尺寸後重新預覽。')


def folded_pair_withdrawal_error_text(error: Exception) -> str:
    detail = str(error)
    if detail in ('請先確認或取消目前變更。', '請先預覽配對變更。'):
        return detail
    _LOG.warning('Wire-pull folded pair withdrawal rejected: %s', detail)
    if detail.endswith(('SOURCE_CHANGED', 'PROJECT_SWITCHED')):
        return '專案來源已變更，請重新開啟專案，再預覽撤回。'
    if detail.endswith(('SOURCE_STALE', 'UNSAVED_EDIT')):
        return '請先確認或取消目前變更，再儲存專案並預覽撤回。'
    if detail.endswith('SAVED_PROJECT_REQUIRED'):
        return '請先儲存專案，再預覽撤回。'
    if isinstance(error, OSError):
        return '無法讀取專案檔，請檢查檔案位置及存取權限。'
    return '無法撤回左折邊蓋配對孔，請重新開啟專案後再試。'


def withdrawal_error_text(error: Exception) -> str:
    detail = str(error)
    _LOG.warning('Wire-pull selective cover withdrawal rejected: %s', detail)
    if detail == 'WIRE_PULL_PRIMARY_UNSAVED_EDIT':
        return '請先確認或取消撤除預覽，再儲存專案後出圖。'
    if detail in ('WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
                  'WIRE_PULL_PRIMARY_PROJECT_SWITCHED', 'WIRE_PULL_INDEPENDENT_COVER_WITHDRAWAL_SOURCE_CHANGED'):
        return '專案來源已變更，請重新開啟專案並預覽撤除。'
    if detail in ('請先點選實體蓋板。', 'WIRE_PULL_INDEPENDENT_COVER_OPENING_IDS_CHANGED'):
        return '請先在組合體選取要撤除的蓋板外皮。'
    if isinstance(error, OSError):
        return '無法讀取專案檔，請檢查位置和存取權限。'
    return '無法撤除所選蓋板，請檢查專案後重新預覽。'



def opposed_seal_error_text(error: Exception) -> str:
    detail = str(error)
    if detail in ('請先確認或取消目前變更。', '請先預覽側蓋封印變更。',
                  '封印孔輸入已變更；請重新預覽。', '封印孔距角端請輸入毫米數。',
                  '請依右側開口留邊設定封印。'):
        return detail
    _LOG.warning('Wire-pull opposed right seal rejected: %s', detail)
    if detail == 'WIRE_PULL_PRIMARY_UNSAVED_EDIT':
        return '請先取消封印預覽，或按「確認封印」並存檔後再出圖。'
    if detail == 'WIRE_PULL_OPPOSED_RIGHT_SEAL_CHECK_ONLY':
        return '雙蓋右側封印僅供檢查，不能輸出正式 DXF。若右側封印已啟用，按「確認封印」並存檔即可出圖。'
    if detail == 'WIRE_PULL_OPPOSED_RIGHT_SEAL_SETTINGS_REQUIRED':
        return '請輸入沿邊距角端的毫米數，再預覽封印。'
    if detail.endswith('SOURCE_CHANGED'):
        return '封印孔專案來源已變更，請重新開啟後再預覽。'
    if detail.endswith(('CONTACT_INSUFFICIENT', 'MATERIAL_OR_MARKING_CONFLICT')):
        return '封印孔碰到開口、打標或板料邊界，請調整後再預覽。'
    if detail.endswith('RETAINED_RIM_REQUIRED'):
        return '找不到合法的右側開口留邊，不能排封印孔。'
    return '右側封印未變更，請檢查來源與留邊設定。'
