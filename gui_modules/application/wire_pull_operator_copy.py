"""Traditional Chinese operator messages for wire-pull workflows."""
import logging
import os
from json import JSONDecodeError

_LOG = logging.getLogger(__name__)

DUAL_FASTENER_CHECK_GUIDANCE = (
    '封頭與封尾雙蓋配對孔目前只供檢查。請在 3D 組合體按「確認雙蓋正式配對孔」，'
    '確認後另存專案，再輸出單一合圖 DXF。'
)


_SIDE_ANCHOR_ERRORS = {
    'WIRE_PULL_PROJECT_SOURCE_CHANGED': '專案來源已變更，請重新開啟專案。',
    'WIRE_PULL_FIXED_GROUP_SOURCE_STALE': '專案來源已變更，請重新開啟專案。',
    'WIRE_PULL_SIDE_ANCHOR_PROJECT_VERSION_UNSUPPORTED': '此功能目前只支援標準型原有板件，請先確認或撤除其他蓋板。',
    'WIRE_PULL_SIDE_ANCHOR_SOURCE_UNSUPPORTED': '此來源不支援實體板面的壁虎孔，請核對啟用設定及實際板件。',
    'WIRE_PULL_SIDE_ANCHOR_FACE_REQUIRED': '請選左側或右側。',
    'WIRE_PULL_ANCHOR_FACE_REQUIRED': '請重新選取支援的實體板面。',
    'WIRE_PULL_REAR_ANCHOR_FACE_REQUIRED': '請選取原箱身後側壁虎孔的實體板面。',
    'WIRE_PULL_HOLE_ADDITION_OWNER_UNSUPPORTED': '壁虎孔的實體板件來源不符，請核對板件及選面。',
    'WIRE_PULL_HOLE_ADDITION_FACE_UNSUPPORTED': '所選板面不支援此壁虎孔，請重新選面。',
    'WIRE_PULL_PROJECT_SOURCE_INVALID': '壁虎孔保存來源無效，請重新開啟有效專案。',
    'WIRE_PULL_SIDE_ANCHOR_SOURCE_CHANGED': '壁虎孔來源已變更，請重新選取孔組。',
    'WIRE_PULL_HOLE_ADDITION_POSITION_INVALID': '孔位格式無效，請輸入所選板面的有效 U/V 座標。',
    'WIRE_PULL_HOLE_ADDITION_DUPLICATE': '孔組識別已存在，請重新預覽。',
    'WIRE_PULL_HOLE_DIRECTION_UNSUPPORTED': '所選板面方向不支援此孔組，請重新選面。',
}


def source_family_error_text(error: Exception) -> str:
    """Translate a refused new wire-pull source without changing its validation."""
    detail = str(error)
    _LOG.warning('Wire-pull family selection rejected: %s', detail)
    if detail == 'WIRE_PULL_OPENING_BLOCKED_BY_RETURNS':
        return '箱體寬度不足，兩側折邊擋住前方開口；請增加寬度或核對板厚後再選擇拉線箱。'
    if detail == 'WIRE_PULL_ENDCAPS_OVERLAP':
        return '箱體高度不足，封頭與封尾相互重疊；請調整高度後再選擇拉線箱。'
    if detail == 'WIRE_PULL_INVALID_DIMENSION' or detail.startswith('WIRE_PULL_INVALID_DIMENSION: '):
        return '原板件尺寸或板厚不適用於拉線箱，請核對寬度、高度、深度及板厚後再試。'
    for field, label in (('W', '寬度'), ('H', '高度'), ('D', '深度'), ('T', '板厚')):
        if detail == f'{field} 包外尺寸必須是大於 0 的有限數值':
            return f'{label}必須輸入大於零的有效數值，請修正設定後再選擇拉線箱。'
    return '無法建立拉線箱來源，請核對原箱體尺寸與板厚後再選擇；原箱型不變。'


def side_anchor_error_text(error: Exception, *, coordinate_space='UV') -> str:
    detail = str(error)
    _LOG.warning('Wire-pull wall anchor rejected: %s', detail)
    if detail in ('請先確認或取消目前的尺寸／蓋板變更。', '請先確認或取消其他預覽。', '請選左側或右側。'):
        return detail
    coordinate_label = '世界 X/Y' if coordinate_space == 'XY' else 'U/V'
    if detail == 'WIRE_PULL_HOLE_ADDITION_POSITION_INVALID':
        return f'孔位格式無效，請輸入所選板面的有效 {coordinate_label} 座標。'
    if detail in _SIDE_ANCHOR_ERRORS:
        return _SIDE_ANCHOR_ERRORS[detail]
    if 'FACE_MATERIAL_INSUFFICIENT' in detail:
        return f'壁虎孔超出所選板面可用材料，請調整 {coordinate_label} 座標。'
    if 'EXISTING_CUTTING_OR_MATERIAL' in detail or 'EXISTING_MARKING_OR_BLIND_HOLE' in detail or 'OVERLAP' in detail:
        return '孔位與既有開口、孔或打標衝突，請調整孔位。'
    if detail.startswith('could not convert string to float:'):
        return f'請輸入所選板面的有效 {coordinate_label} 數字。'
    return f'壁虎孔預覽未完成，請核對來源、孔組及 {coordinate_label} 座標。'


def saved_export_error_text(error: Exception, *, project_path=None) -> str:
    """Keep saved-export diagnostics in logs and show only operator guidance."""
    detail = str(error)
    _LOG.warning("Wire-pull saved export rejected: %s", detail)
    if (isinstance(error, FileNotFoundError) and error.filename is not None
            and project_path is not None
            and os.path.normcase(os.path.abspath(os.fsdecode(error.filename)))
                == os.path.normcase(os.path.abspath(os.fsdecode(project_path)))):
        return "找不到已儲存的專案檔案，不可正式出圖；請確認檔案位置，重新開啟原專案後再出圖。"
    if isinstance(error, (JSONDecodeError, UnicodeDecodeError)):
        return "已儲存的專案檔格式或內容無法讀取，不可正式出圖；請核對原檔或備份，再重新開啟專案。"
    messages = {
        "WIRE_PULL_SAVED_PROJECT_REQUIRED": "專案檔格式不符，不可正式出圖；請重新開啟有效的拉線箱專案。",
        "WIRE_PULL_PRIMARY_SAVED_SOURCE_REQUIRED": "缺少已確認的拉線箱專案來源，請重新開啟專案。",
        "WIRE_PULL_PRIMARY_SAVED_PROJECT_REQUIRED": "請先儲存拉線箱專案，再執行正式出圖。",
        "WIRE_PULL_FIXED_GROUP_SOURCE_STALE": "板件與孔組來源已變更，請重新開啟原專案並確認後再出圖。",
        "WIRE_PULL_PRIMARY_UNSAVED_EDIT": "請先確認或取消目前預覽或變更，儲存專案後再出圖。",
        "WIRE_PULL_PRIMARY_PROJECT_SWITCHED": "目前專案已切換，請回到要出圖的專案，重新確認後再出圖。",
        "WIRE_PULL_SAVED_SOURCE_CHANGED": "專案來源已變更，請重新開啟專案並核對板件後再出圖。",
        "WIRE_PULL_INDEPENDENT_COVER_SOURCE_CHANGED": "獨立蓋板的已存來源已變更，請重新開啟原專案，核對並重新確認蓋板後再出圖。",
        "WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED": "左蓋與原箱身的配對孔或接合條件尚未確認，不可正式出圖；請核對原板孔位及左蓋配對後再出圖。",
        "WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED": "後蓋配對孔已確認，但獨立左側開口尚未取得正式出圖資格，不可正式出圖；請核對左側開口，保留原專案或撤除未確認的開口後再出圖。",
        "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED": "後蓋與箱身的配對孔尚未確認，請先確認後蓋配對孔並儲存專案，再輸出正式 DXF。",
        "WIRE_PULL_LEFT_PAIR_CHECK_ONLY": "左蓋圓孔配對僅供檢查，不可正式出圖；請保留檢查專案，或撤除原配對後再出圖。",
        "WIRE_PULL_LEFT_PAIR_FORMAL_SLOT_REQUIRED": "左蓋配對孔尚未符合正式長條孔出圖條件；請核對配對孔型、位置及已存來源。",
        "WIRE_PULL_FOLDED_COVER_PAIR_CHECK_ONLY": "折邊蓋配對孔僅供檢查，不可正式出圖。",
        "WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY": "封尾後側兩角截角 CHECK 僅供檢查，不可正式出圖。",
        "WIRE_PULL_FOLDED_COVER_CHECK_ONLY": "折邊蓋目前只供檢查，不可正式出圖；請確認符合正式配對條件，或先撤除檢查蓋板。",
        "WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY": "封頭截角目前只供檢查，不可正式出圖；請先撤除截角試算後再出圖。",
        "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY": "封頭／封尾固定帶配對目前只供檢查，不可正式出圖；請完成該面正式配對驗證並儲存專案。",
        "WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY": "共開口固定條目前只供檢查，不可正式出圖；請核對固定條與配對孔是否符合正式出圖條件。",
        "WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY": "這種共開口固定條形狀目前只供檢查，不可正式出圖；請保留檢查專案或先撤除固定條。",
        "WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY": "左側獨立開口目前只供檢查，不可正式出圖；請保留檢查專案，或撤除獨立開口後再出圖。",
        "WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY": "左側獨立蓋板目前只供檢查，不可正式出圖；請核對蓋板及其配對孔的正式出圖條件。",
        "WIRE_PULL_LEFT_THREE_INDEPENDENT_COVERS_CHECK_ONLY": "左側三片獨立蓋板目前只供檢查，不可正式出圖；請保留檢查專案，或撤除蓋板後核對原開口。",
        "WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY": "三片獨立蓋板的配對孔目前只供檢查，不可正式出圖；請保留檢查專案，勿將試配當成正式加工。",
        "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY": "封頭／封尾外貼平蓋目前只供檢查，不可正式出圖；請核對蓋板及配對孔的正式出圖條件。",
    }
    if detail in messages:
        return messages[detail]
    if isinstance(error, OSError):
        return "無法讀寫專案或正式圖檔，請核對檔案位置、存取權限及輸出資料夾後再試。"
    return "無法完成正式出圖，請核對已儲存專案、板件來源及輸出位置；必要時查看診斷紀錄。"



def left_pair_error_text(error: Exception) -> str:
    """Translate left-cover pair operation refusals, never the Engine decision."""
    detail = str(error)
    _LOG.warning("Wire-pull left cover pair rejected: %s", detail)
    if detail in (
        '請先確認或取消目前變更。',
        '請先保存左蓋專案。',
        '請先預覽配對變更。',
        '配對輸入已變更；請重新預覽。',
        '請明示兩側孔型、尺寸、各自 U/V 與配對識別；長條孔須選方向。',
    ):
        return detail
    messages = {
        'WIRE_PULL_LEFT_PAIR_MATERIAL_OR_MARKING_CONFLICT': '配對孔與既有孔、板料邊界或打標衝突，請調整兩側孔位後重新預覽。',
        'WIRE_PULL_LEFT_PAIR_GROUP_CONFLICT': '配對孔識別與既有孔組衝突，請輸入其他識別後重新預覽。',
        'WIRE_PULL_LEFT_PAIR_NOT_COAXIAL': '箱身與左蓋的配對孔未對準，請核對兩側 U/V 位置後重新預覽。',
        'WIRE_PULL_LEFT_PAIR_CONTACT_INSUFFICIENT': '箱身與左蓋的配對孔接觸面不足，請調整孔位後重新預覽。',
        'WIRE_PULL_LEFT_PAIR_SINGLE_COVER_SOURCE_REQUIRED': '目前專案不適用單一左蓋配對孔，請確認左蓋來源。',
        'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW': '孔位距離仍在預覽，請先確認或取消。',
    }
    if detail in (
        'WIRE_PULL_SAVED_SOURCE_CHANGED',
        'WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED',
        'WIRE_PULL_FIXED_GROUP_SOURCE_STALE',
        'WIRE_PULL_LEFT_PAIR_RECORD_CHANGED',
        'WIRE_PULL_LEFT_PAIR_WORLD_CHANGED',
    ):
        return '左蓋配對孔的專案來源已變更，請重新開啟原專案並重新預覽。'
    if isinstance(error, FileNotFoundError):
        return '找不到左蓋專案，請重新開啟原專案後再預覽。'
    return messages.get(detail, '左蓋配對孔操作未完成，請核對專案來源、孔型及位置後重新預覽。')


def left_pair_saved_warning_text(warnings) -> str | None:
    """Display the existing Engine diagnostics; do not qualify manufacturing here."""
    if not warnings:
        return None
    for code in ('WIRE_PULL_LEFT_PAIR_FORMAL_SLOT_REQUIRED', 'WIRE_PULL_LEFT_PAIR_CHECK_ONLY'):
        if code in warnings:
            return saved_export_error_text(ValueError(code))
    _LOG.warning("Wire-pull left cover pair diagnostics: %s", warnings)
    return '左蓋配對孔尚有待核對的出圖條件，請重新確認專案及配對孔。'


def head_tail_cover_preview_text(warning_code: str) -> str:
    """Render a valid, unconfirmed cover CHECK without exposing the Engine token."""
    _LOG.warning("Wire-pull head/tail cover preview: %s", warning_code)
    return '封頭／封尾外貼平蓋預覽僅供檢查；尚未確認或存檔，未授權正式出圖。'


def head_tail_cover_error_text(error: Exception) -> str:
    """Keep original refusal diagnostics, with actionable operator guidance."""
    detail = str(error)
    _LOG.warning("Wire-pull head/tail cover operation rejected: %s", detail)
    if detail in ('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED',
                  'WIRE_PULL_FIXED_GROUP_SOURCE_STALE',
                  'WIRE_PULL_HEAD_TAIL_FLAT_COVER_RECORD_CHANGED'):
        return '封頭／封尾蓋的專案來源已變更，請重新開啟原專案並重新預覽。'
    if detail in ('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE',
                  'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW'):
        return '目前有未確認的設定或預覽，請先確認或取消，再預覽封頭／封尾蓋。'
    if detail == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED':
        return '請先儲存專案，再預覽封頭／封尾蓋。'
    if detail in ('WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED',
                  'WIRE_PULL_HEAD_TAIL_FLAT_COVER_IDENTITY_CHANGED'):
        return '所選蓋板面不符，請重新選取封頭或封尾的實體外皮。'
    if detail == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_BASE_REQUIRED':
        return '目前專案來源不適用於這項外貼平蓋操作，請核對原板件及已確認的蓋板。'
    if isinstance(error, OSError):
        return '無法讀取原專案，請核對檔案位置並重新開啟後再預覽。'
    return '封頭／封尾蓋變更未完成，請核對原專案、所選外皮與蓋板條件後重新預覽。'



def three_cover_preview_text(warning_code: str) -> str:
    """Present the detached physical receipt, leaving its token in diagnostics."""
    _LOG.warning("Wire-pull three-cover preview: %s", warning_code)
    return '三片獨立蓋板預覽僅供檢查；確認後可保存專案，不可正式出圖。'


def three_cover_preview_error_text(error: Exception) -> str:
    return independent_cover_error_text(error, three=True)


def independent_cover_error_text(error: Exception, *, three=False) -> str:
    """Present both two-cover and three-cover refusals without changing the solver."""
    detail = str(error)
    if detail in ('WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
                  'WIRE_PULL_FIXED_GROUP_SOURCE_STALE'):
        if three:
            return three_cover_source_error_text(error)
        _LOG.warning("Wire-pull independent cover source rejected: %s", detail)
        return '專案來源已變更，請重新開啟專案後再預覽獨立蓋板。'
    _LOG.warning("Wire-pull independent cover operation rejected: %s", detail)
    if detail in (
        '請先取消三片 CHECK，再重新預覽。',
        '請到 3D 組合體並先確認或取消目前變更。',
        '請使用套蓋選面，在 3D 組合體選擇箱身左側。',
        '請先確認獨立蓋板，再預覽所選蓋的普通配對孔。',
        '三片 CHECK 必須對應已儲存的三個開口 ID。',
        '請先重新預覽獨立蓋板。',
        '專案、所選面或蓋板輸入已變更，請重新預覽。',
        '請在 3D 逐一選取並記錄三個已裝蓋板。',
        '孔位欄位已變更；請先按「記錄此蓋」。',
        '請先點選實體蓋板。',
        '請輸入一列未安裝蓋板：開口 ID,U0,V0,U1,V1,板厚。',
        '請輸入兩或三列：開口 ID,U0,V0,U1,V1,板厚。',
        '請選已裝開口 ID，輸入 U0,V0,U1,V1 與起始槽向 0/90°。',
    ):
        return detail
    if detail.startswith('could not convert string to float:'):
        return '蓋板尺寸或配對孔座標格式無效，請輸入有效數值後重新預覽。'
    if detail == 'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW':
        return '請先確認或取消壁虎孔預設變更，再重新預覽獨立蓋板。'
    if detail == 'WIRE_PULL_INDEPENDENT_COVER_SOURCE_CHANGED':
        return '蓋板的保存來源已變更，請重新開啟原專案並重新預覽。'
    prefix = 'WIRE_PULL_INDEPENDENT_COVER_'
    if detail.startswith(prefix + 'PAIR_PENETRATION:'):
        import re
        volume = detail.partition(':')[2].strip()
        if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)? mm³', volume):
            return f'蓋板實體重疊（{volume}），請調整蓋板範圍或位置，再重新預覽。'
        return '蓋板實體重疊，請調整蓋板範圍或位置，再重新預覽。'
    if detail == prefix + 'PAIR_CLEARANCE_UNVERIFIED':
        return '蓋板之間沒有確認可用間隙，請調整範圍或位置，再重新預覽。'
    if detail in (prefix + 'OPENING_IDS_CHANGED', prefix + 'OPENING_MISMATCH',
                  prefix + 'OTHER_OPENING_INTERSECTION'):
        return '蓋板與原開口不相符，請核對開口及各蓋板範圍後重新預覽。'
    if detail == prefix + 'FIXED_OPENING_IDS_CHANGED':
        return '所選配對孔開口已不存在或不相符，請重新選取已安裝蓋板的開口。'
    if detail == prefix + 'FIXED_CONTACT_INSUFFICIENT':
        return '配對孔所在位置的接觸面不足，請核對蓋板範圍與孔位後重新預覽。'
    if detail == prefix + 'FIXED_MATERIAL_OR_MARKING_CONFLICT':
        return '配對孔與板料範圍或既有打標有衝突，請核對板料及孔位後重新預覽。'
    if detail == prefix + 'SEAT_CONTACT_UNVERIFIED':
        return '蓋板接觸面未通過檢查，請核對蓋板範圍和板厚後重新預覽。'
    if isinstance(error, OSError):
        return '無法讀取原專案，請核對檔案位置並重新開啟。'
    return ('三片獨立蓋板未能完成操作，請核對原開口、所選面、蓋板範圍及板厚後重新預覽。' if three
            else '獨立蓋板未能完成操作，請核對原開口、所選面、蓋板範圍及板厚後重新預覽。')



def split_opening_error_text(error: Exception) -> str:
    """Translate split-opening status only; source and physical validation stay in Engine."""
    detail = str(error)
    _LOG.warning('Wire-pull split opening operation rejected: %s', detail)
    prefix = 'WIRE_PULL_LEFT_SPLIT_OPENING_'
    messages = {
        prefix + 'PREVIEW_REQUIRED': '請先預覽分割開口，再確認變更。',
        prefix + 'PREVIEW_ALREADY_ACTIVE': '已有分割開口預覽，請先確認或取消。',
        prefix + 'DRAFT_CHANGED': '開口輸入已變更，請取消目前預覽並重新預覽後確認。',
        prefix + 'SOURCE_CHANGED': '專案來源已變更，請重新開啟原專案並重新預覽。',
        'WIRE_PULL_PROJECT_SOURCE_CHANGED': '專案來源已變更，請重新開啟原專案並重新預覽。',
        prefix + 'EXPECTED_SOURCE_REQUIRED': '缺少已確認的專案來源，請重新開啟專案後再預覽。',
        prefix + 'OTHER_EDIT_ACTIVE': '有其他未確認的操作，請先確認或取消，再編輯分割開口。',
        prefix + 'PROJECT_VERSION_UNSUPPORTED': '目前保存的蓋板或專案狀態不支援分割開口編輯，請核對原板件來源。',
        prefix + 'FACE_REQUIRED': '請選取箱身左側實體板面，再重新預覽。',
        prefix + 'FACE_SOURCE_INVALID': '左側開口的實體板面來源不符，請重新開啟專案並核對選面。',
        prefix + 'OWNER_INVALID': '開口所屬實體板件不符，請重新選取箱身左側。',
        prefix + 'SELECT_ONE_ID': '請先在清單選取一個要撤除的開口。',
        prefix + 'ID_INVALID': '開口識別碼不合法，請重新輸入。',
        prefix + 'ID_DUPLICATE': '開口識別碼重複，請為兩個開口輸入不同識別碼。',
        prefix + 'NOT_FOUND': '所選開口已不存在，請重新選取。',
        prefix + 'PROFILE_INVALID': '開口範圍不合法，請核對 U/V 起訖座標。',
        prefix + 'SOURCE_INVALID': '開口來源不合法，請核對識別碼及 U/V 座標。',
        prefix + 'MATERIAL_CONFLICT': '開口超出可用板料或與既有開口、孔位或打標重疊，請調整 U/V 範圍。',
        'WIRE_PULL_LEFT_SPLIT_OPENINGS_REQUIRED': '請至少輸入一個開口及完整 U/V 座標。',
    }
    if detail in messages:
        return messages[detail]
    for row in (1, 2):
        if detail == f'{prefix}ROW_{row}_INCOMPLETE':
            return f'第{row}列開口資料不完整，請輸入識別碼與全部 U/V 座標。'
        if detail == f'{prefix}ROW_{row}_NUMBER_INVALID':
            return f'第{row}列開口的 U/V 座標必須是有效數字，請修正後重新預覽。'
    if detail.startswith(prefix + 'PREVIEW_FAILED:'):
        return '分割開口預覽失敗；已還原原確認來源，請重新預覽。'
    return '分割開口操作未完成，請核對目前專案、開口識別碼及 U/V 座標後重新預覽。'




def rear_corner_error_text(error: Exception, *, part: str) -> str:
    """One operator-facing translation for the existing head and tail CHECKs."""
    label = {'head': '封頭', 'tail': '封尾'}[part]
    detail = str(error)
    _LOG.warning("Wire-pull %s rear corner operation rejected: %s", part, detail)
    prefix = 'WIRE_PULL_' + part.upper() + '_REAR_CORNER_'
    if detail in (
        f'請先選取{label}。',
        '請先確認或取消目前變更。',
        f'請先對目前{label}重新預覽截角。',
        '截角尺寸已變更，請先重新預覽。',
    ):
        return detail
    if detail == prefix + 'CHECK_ADDS_MATERIAL':
        return f'{label}尺寸不能小於目前截角；這個值會補回材料，請調整尺寸後重新預覽。'
    if detail == prefix + 'CHECK_PART_REQUIRED':
        return f'請選取有折邊的{label}；平板{label}不適用此項檢查。'
    if detail in (prefix + 'CHECK_SOURCE_CHANGED', 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE',
                  'WIRE_PULL_PROJECT_SOURCE_CHANGED', 'WIRE_PULL_SAVED_SOURCE_CHANGED'):
        return f'{label}截角的專案來源已變更，請重新開啟原專案並重新預覽。'
    if detail == prefix + 'CHECK_SOURCE_REQUIRED':
        return f'目前專案缺少可驗證的{label}截角來源，請核對保存專案後重新預覽。'
    if detail == 'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW':
        return f'請先確認或取消壁虎孔預設變更，再預覽{label}截角。'
    if detail in (prefix + 'AMOUNT_REQUIRED', 'WIRE_PULL_INVALID_DIMENSION: rear_corner_amount_t',
                  'WIRE_PULL_SOURCE_REQUIRED: rear_corner_amount_t') or detail.startswith('could not convert string to float:'):
        return f'請輸入有效的{label}截角尺寸，再重新預覽。'
    if detail == f'feature outside feature surface: {part}':
        return f'這個尺寸會碰到{label}現有孔位或超出板材範圍，請調整截角後重新預覽。'
    if detail in ('corner reliefs consume blank height', 'corner reliefs consume blank width'):
        return f'這個截角尺寸超出{label}可用板材範圍，請調整尺寸後重新預覽。'
    return f'{label}截角操作未完成；請核對目前專案及截角尺寸，必要時重新開啟已存專案。'




def head_tail_fastener_band_preview_text(warning_code: str) -> str:
    _LOG.warning('Wire-pull head/tail fastener band preview: %s', warning_code)
    return '固定帶僅供檢查；兩張 2D 與 × 標記僅供核對，未新增孔或修改專案。'


def head_tail_fastener_band_error_text(error: Exception) -> str:
    """The saved fixed-band receipt keeps its exact diagnostics in the log."""
    detail = str(error)
    _LOG.warning('Wire-pull head/tail fastener band operation rejected: %s', detail)
    prefix = 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_'
    if detail in (prefix + 'SOURCE_CHANGED', prefix + 'CHECK_SOURCE_CHANGED',
                  prefix + 'REPLAY_CHANGED', prefix + 'RECORD_CHANGED',
                  'WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
                  'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED'):
        return '固定帶的專案來源已變更，請重新開啟原專案並重新預覽。'
    if detail == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE':
        return '目前有未確認的設定或預覽，請先確認或取消，再預覽固定帶。'
    if detail in (prefix + 'PROJECT_REQUIRED', 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED'):
        return '請先儲存封頭／封尾蓋板專案，再預覽固定帶。'
    if detail == prefix + 'ASSEMBLY_COVER_MODE_REQUIRED':
        return '請回到 3D 組合體，使用套蓋選面選取封頭或封尾外皮。'
    if detail in (prefix + 'FACE_REQUIRED', prefix + 'SAVED_COVER_REQUIRED', prefix + 'V16_SOURCE_REQUIRED'):
        return '所選外皮與已存封頭／封尾蓋板不符，請重新選取對應的實體外皮。'
    if detail in (prefix + 'OVERLAY_REQUIRED', prefix + 'OVERLAY_JOINT_REQUIRED',
                  prefix + 'OVERLAY_JOINT_CHANGED', prefix + 'FORM_UNSUPPORTED'):
        return '目前蓋板的裝配來源未通過固定帶檢查，請核對已存蓋板及接觸面。'
    if (detail in (prefix + 'INPUT_REQUIRED', prefix + 'INPUT_INVALID', prefix + 'ID_REQUIRED')
            or detail.startswith('could not convert string to float:')):
        return '固定帶識別碼、範圍或中心線座標不合法，請核對輸入後重新預覽。'
    if isinstance(error, OSError):
        return '無法讀取原專案，請核對檔案位置並重新開啟。'
    return '固定帶未能完成檢查，請核對原蓋板、所選外皮與固定帶輸入後重新預覽。'


def dual_fastener_check_export_text(error: Exception) -> str | None:
    """Describe the next operator action only for the saved dual-pair CHECK."""
    if error.args != ('WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY',):
        return None
    _LOG.warning('Wire-pull dual fastener export rejected: %s', error)
    return DUAL_FASTENER_CHECK_GUIDANCE


HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED = (
    '封頭／封尾固定帶加工來源已變更，請重新開啟專案並重新預覽確認。'
)


def head_tail_fastener_manufacturing_source_error_text(error: Exception) -> str:
    """Present the single saved fixed-band confirmation rejection; log raw identity."""
    detail = str(error)
    _LOG.warning('Wire-pull head/tail fastener manufacturing source rejected: %s', detail)
    prefix = 'WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_'
    if detail in (prefix + 'SOURCE_CHANGED', prefix + 'RECORD_CHANGED',
                  'WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
                  'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED',
                  'WIRE_PULL_FIXED_GROUP_SOURCE_STALE'):
        return HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED
    if detail in ('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE',
                  'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW'):
        return '目前有未確認的設定或預覽，請先確認或取消，再重新預覽固定帶加工。'
    if detail in (prefix + 'PROJECT_REQUIRED',
                  'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED'):
        return '請先儲存專案，再預覽封頭／封尾固定帶加工。'
    if detail == prefix + 'HEAD_HIDDEN':
        return '請顯示所選封頭／封尾及其外蓋，再預覽固定帶加工。'
    if detail in (prefix + 'FACE_REQUIRED', prefix + 'HEAD_FACE_REQUIRED',
                  prefix + 'IDENTITY_CHANGED', prefix + 'V17_SOURCE_REQUIRED'):
        return '請在組合體選取已儲存固定帶的封頭或封尾外皮，再重新預覽。'
    if detail in (prefix + 'CHECK_CHANGED', prefix + 'JOINT_CHANGED'):
        return '固定帶或蓋板接觸來源未通過確認，請核對原專案後重新預覽。'
    if detail == prefix + 'CONFIRMATION_REQUIRED':
        return '請先預覽已儲存固定帶，再另行確認正式加工。'
    if isinstance(error, OSError):
        return '無法讀取原專案，請核對檔案位置並重新開啟後再預覽。'
    return '封頭／封尾固定帶加工未能完成，請核對已儲存專案與配對孔來源，再重新預覽。'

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


_PART_FOLD_ERRORS = {
    'WIRE_PULL_ORDINARY_EDIT_SOURCE_REQUIRED': '目前專案已有組合或配對來源，請使用該組合的專用變更操作，不可用一般設定重建原板。',
    'WIRE_PULL_PART_FOLD_ANGLE_UNSUPPORTED': '此板件目前只支援既有直角折彎，請恢復原折彎角度後再預覽。',
    'WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED': '此尺寸無法獨立變更，請核對相連板件尺寸與原折彎資料後再預覽。',
    'WIRE_PULL_PART_FOLD_OPENING_SOURCE_INVALID': '開口來源資料不完整，請核對原開口與所選板件。',
    'WIRE_PULL_PART_FOLD_SOURCE_REQUIRED': '請先選取原板件，再編輯折彎資料。',
    'WIRE_PULL_PART_FOLD_COMPOSED_SOURCE_REQUIRED': '已有組合蓋板或配對資料，請先使用原組合的變更或撤除操作，再編輯原板件。',
    'WIRE_PULL_HEAD_TAIL_FLAT_COVER_FOLD_OPENINGS_CHANGED': '編輯原板尺寸時不能同時變更已儲存的蓋板開口，請恢復原開口後再預覽。',
    'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED': '專案來源或目前編輯已變更，請確認原檔後重新選取板件預覽。',
    'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE': '請先確認或取消其他預覽，再編輯原板尺寸。',
    'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED': '請先儲存專案，再編輯有蓋板的原板尺寸。',
    'WIRE_PULL_SHARED_STRIP_PROJECT_FOLD_OPENINGS_CHANGED': '編輯原板尺寸時不能變更已儲存的固定條開口，請恢復原開口。',
    'WIRE_PULL_SHARED_STRIP_PROJECT_FOLD_PHYSICAL_SOURCE_CHANGED': '固定條接觸或配對來源已變更，不能確認本次折彎尺寸。',
    'WIRE_PULL_SHARED_STRIP_PROJECT_FOLD_ADMISSION_CHANGED': '折彎尺寸變更影響原出圖資格，不能直接確認。',
    'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_FOLD_OPENINGS_CHANGED': '編輯原板尺寸時不能變更已儲存的固定條開口，請恢復原開口。',
    'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_FOLD_PHYSICAL_SOURCE_CHANGED': '固定條接觸或配對來源已變更，不能確認本次折彎尺寸。',
    'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_SOURCE_CHANGED': '固定條專案來源已變更，請重新開啟原檔後再預覽。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_FOLD_OPENINGS_CHANGED': '編輯原板尺寸時不能同時變更已儲存的固定條開口，請恢復原開口。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_FOLD_PHYSICAL_SOURCE_CHANGED': '原固定條接觸或配對來源已變更，不能直接確認本次折彎尺寸。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED': '固定條專案來源已變更，請重新開啟原檔後再預覽。',
    'WIRE_PULL_MIXED_U_STRIP_PROJECT_RECORD_CHANGED': '已儲存的固定條資料已變更，請核對原專案後再預覽。',
    'WIRE_PULL_PART_FOLD_AXIS_INVALID': '折彎方向無效，請重新選取板件與折彎軸。',
    'WIRE_PULL_PART_FOLD_ROWS_INVALID': '折彎欄位格式無效，請逐列核對料長及角度。',
    'WIRE_PULL_PART_FOLD_TOPOLOGY_UNSUPPORTED': '目前不能增加、刪除或改變原折彎分段，請恢復原板件折彎資料。',
    'WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED': '目前已有蓋板來源，請先處理蓋板變更，再編輯原板件。',
    'WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED': '折彎變更會影響已確認的後壁蓋配對來源，請恢復原尺寸或先處理配對孔。',
    'WIRE_PULL_REAR_COVER_FOLD_OPENINGS_CHANGED': '編輯原板尺寸時不得同時變更後壁蓋的已儲存開口，請恢復原開口後再預覽。',
    'WIRE_PULL_LEFT_PAIR_PROJECT_EDIT_REQUIRED': '左折邊蓋已有配對孔來源，請先處理蓋板配對孔。',
}
_PART_FOLD_INSTRUCTIONS = frozenset((
    '請使用組合體 3D「預覽所選面蓋板」執行封頭／封尾 CHECK。',
    '請先取消獨立蓋板預覽或撤除蓋板。',
    '請先確認或取消固定條預覽。',
    '需先撤除已儲存的固定條，再編輯原板件。',
    '請先取消預覽或還原原截角。',
    '請先確認或取消配對預覽。',
))


def part_fold_error_text(error: Exception) -> str:
    """Present only the selected-part Fold input rejection; keep diagnostics."""
    detail = str(error)
    if detail in _PART_FOLD_INSTRUCTIONS:
        return detail
    _LOG.warning('Wire-pull selected-part Fold edit rejected: %s', detail)
    if detail in _PART_FOLD_ERRORS:
        return _PART_FOLD_ERRORS[detail]
    if detail == 'WIRE_PULL_INVALID_DIMENSION' or detail.startswith('WIRE_PULL_INVALID_DIMENSION: '):
        return '折彎尺寸無效，請輸入有效的正數料長，並核對相連板件。'
    return '無法預覽板件折彎變更，請核對原板件、尺寸與角度後再試。'


def ordinary_source_error_text(error: Exception) -> str:
    """Present ordinary opening/dimension/flat-cover refusals, not geometry rules."""
    detail = str(error)
    _LOG.warning('Wire-pull ordinary input rejected: %s', detail)
    if detail in _PART_FOLD_INSTRUCTIONS or detail in (
        '請先確認、取消或撤除蓋板封印設定，再編輯箱體。',
        '請先確認或取消外蓋變更，再調整標準前蓋封印孔。',
    ):
        return detail
    for face, label in (('REAR', '後面'), ('RIGHT', '右側'), ('LEFT', '左側'),
                        ('HEAD', '封頭上面'), ('TAIL', '封尾下面')):
        prefix = f'WIRE_PULL_{face}_OPENING_'
        if detail == prefix + 'BOUNDS_REQUIRED':
            return f'{label}手動開口須完整輸入四個 U/V 起訖座標；或清空四欄使用預設開口。'
        if detail in (prefix + 'BOUNDS_INVALID', prefix + 'PROFILE_INVALID'):
            return f'{label}開口範圍無效，請核對 U/V 起訖座標後重新預覽。'
        if detail == prefix + 'MATERIAL_CONFLICT':
            return f'{label}開口與可用板料或既有加工衝突，請調整範圍後重新預覽。'
        if detail == prefix + 'OWNER_INVALID':
            return f'{label}開口的實體板件來源不符，請重新選取板面。'
    dimension_labels = {
        'width': '箱寬', 'height': '箱高', 'depth': '箱深', 'thickness': '箱身板厚',
        'rear_cover_thickness': '後蓋板厚', 'left_cover_thickness': '左蓋板厚',
        'right_cover_thickness': '右蓋板厚',
    }
    if detail.startswith('WIRE_PULL_INVALID_DIMENSION: '):
        label = dimension_labels.get(detail.partition(': ')[2], '尺寸或板厚')
        return f'{label}無效，請輸入大於零的有效數值並核對原板件。'
    if detail.startswith(('could not convert string to float:', 'invalid literal for int()')):
        return '輸入格式無效，請核對尺寸、板厚及開口座標是否為有效數字。'
    if detail.startswith('WIRE_PULL_HOLE_CONFLICT:'):
        return '所選孔位與板料或既有加工衝突，請核對開口與孔位後重新預覽。'
    messages = {
        'WIRE_PULL_INVALID_DIMENSION': '尺寸或板厚無效，請核對原板件並輸入有效數值。',
        'WIRE_PULL_DEFAULT_OPENING_SOURCE_UNSUPPORTED': '此已確認組合不支援直接套用預設開口，請使用原組合的變更操作。',
        'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW': '孔位距離仍在預覽，請先確認或取消。',
        'WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED': '目前的組合不支援同時安裝所選平蓋，請核對蓋板設定。',
        'WIRE_PULL_SIDE_COVER_PROJECT_SOURCE_REQUIRED': '側蓋僅能從已確認原板件來源變更，請先取消或確認開口與其他變更。',
        'WIRE_PULL_REAR_LEFT_PROJECT_EDIT_REQUIRED': '後蓋與左蓋已有組合來源，請使用原組合變更操作。',
        'WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED': '後蓋已有配對孔來源，請先處理原配對孔後再修改蓋板。',
        'WIRE_PULL_OPENING_BLOCKED_BY_RETURNS': '箱體寬度不足，兩側折邊擋住前方開口；請調整箱寬或板厚。',
        'WIRE_PULL_ENDCAPS_OVERLAP': '箱體高度不足，封頭與封尾相互重疊；請調整箱高。',
    }
    return messages.get(detail, '無法預覽拉線箱設定，請核對原板件、開口範圍、尺寸與蓋板設定後重試。')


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



_FIXED_GROUP_ERRORS = {
    'WIRE_PULL_FIXED_GROUP_SELECTION_REQUIRED': '請先選取要變更的固定孔組。',
    'WIRE_PULL_FIXED_GROUP_BATCH_REQUIRED': '批次變更至少需要選取兩組固定孔。',
    'WIRE_PULL_FIXED_GROUP_STATE_CHANGED': '所選固定孔組的狀態不符；請重新選取可移除或已移除的固定孔組。',
    'WIRE_PULL_FIXED_GROUP_SOURCE_STALE': '目前視窗的專案來源已變更，請重新開啟專案後再預覽。',
    'WIRE_PULL_REAR_FIXED_GROUP_SOURCE_CHANGED': '目前有未確認的板件或孔位變更，請先確認或取消後再選取後蓋配對孔。',
    'WIRE_PULL_REAR_FIXED_GROUP_DRAFT_ACTIVE': '目前已有專案編輯，請先確認或取消編輯後再確認後蓋配對孔。',
    'WIRE_PULL_REAR_FIXED_FACE_REQUIRED': '請先在組合體選取後蓋對應板面，再確認配對固定孔。',
    'WIRE_PULL_REAR_FIXED_HOLES_GROUP_SELECTION_CHANGED': '配對固定孔選取不完整或已變更；請重新選取全部候選孔組。',
    'WIRE_PULL_REAR_FIXED_HOLES_GROUPS_INVALID': '配對固定孔組選取無效，請重新選取候選孔組。',
    'WIRE_PULL_REAR_FIXED_INSTALLED_SOURCE_REQUIRED': '找不到已安裝的後蓋來源，請先確認後蓋。',
    'WIRE_PULL_REAR_FIXED_JOINT_SOURCE_REQUIRED': '無法核對後蓋與箱體的接合面，請重新開啟專案後確認。',
    'WIRE_PULL_REAR_FIXED_CONTACT_SOURCE_REQUIRED': '無法核對後蓋貼合範圍，請檢查後蓋及開口。',
    'WIRE_PULL_REAR_FIXED_RIM_SOURCE_REQUIRED': '找不到可配置配對孔的後蓋留邊，請檢查開口與板料。',
    'WIRE_PULL_REAR_FIXED_ASSEMBLY_SOURCE_CHANGED': '後蓋組合來源已變更，請重新開啟專案後再選取配對孔。',
    'WIRE_PULL_REAR_LEFT_PROJECT_EDIT_REQUIRED': '此專案同時包含左側與後側蓋板，不能直接確認後蓋配對孔。',
    'WIRE_PULL_PROJECT_CONTROLLER_ROUTE_REQUIRED': '目前並非拉線箱操作來源，請重新開啟拉線箱專案。',
    'WIRE_PULL_PROJECT_SOURCE_REQUIRED': '缺少拉線箱專案來源，請重新開啟專案。',
    'WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED': '後蓋已有配對孔，請先處理後蓋配對孔再變更來源。',
    'WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED': '缺少目前操作所需的後蓋專案來源，請重新開啟並確認後蓋。',
    'WIRE_PULL_SIDE_COVER_PROJECT_SOURCE_REQUIRED': '缺少目前操作所需的側蓋專案來源，請重新開啟並確認側蓋。',
    'WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED': '目前的多片平蓋組合不支援此變更，請先確認既有蓋板。',
}
_FIXED_GROUP_INSTRUCTIONS = frozenset({
    '請先確認、取消或撤除蓋板封印設定，再編輯箱體。',
    '請先確認或取消外蓋變更，再調整標準前蓋封印孔。',
})


def rear_cover_transaction_error_text(error: Exception) -> str:
    """Present the existing rear-cover source guard without changing it."""
    _LOG.warning('Wire-pull rear cover source rejected: %s', error)
    return '請先確認或取消目前原板變更，核對已儲存的開口與蓋板來源後再預覽。'


def fixed_group_error_text(error: Exception | str) -> str:
    """Translate fixed-hole refusals at presentation only; keep diagnostic IDs."""
    detail = str(error)
    _LOG.warning('Wire-pull fixed-hole group rejected: %s', detail)
    if detail in _FIXED_GROUP_INSTRUCTIONS:
        return detail
    if detail.startswith('WIRE_PULL_HOLE_CONFLICT:'):
        return '固定孔組與現有孔位、板料或開口衝突，請檢查孔位後再預覽。'
    return _FIXED_GROUP_ERRORS.get(
        detail, '固定孔組操作未完成，請核對專案來源、所選孔組及輸入後重試。',
    )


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


def folded_cover_width_error_text(error: Exception, *, confirm=False) -> str:
    """Keep source/read details in the diagnostic log, never in the status field."""
    detail = str(error)
    _LOG.warning("Wire-pull folded-cover width rejected: %s", detail)
    if isinstance(error, FileNotFoundError):
        return '找不到已儲存的專案檔案；請核對位置，重新開啟原專案後再預覽箱寬。'
    if (isinstance(error, (JSONDecodeError, UnicodeDecodeError, OSError))
            or detail.startswith('不支援的 Phase6 專案格式')
            or detail in ('Phase6 專案必須是 JSON 物件', 'Phase6 專案缺少 snapshot')):
        return '已儲存的專案檔案無法讀取；請核對原檔或備份，重新開啟後再預覽箱寬。'
    if detail in ('WIRE_PULL_FIXED_GROUP_SOURCE_STALE', 'WIRE_PULL_SAVED_SOURCE_CHANGED'):
        return '專案來源已變更，請重新開啟專案，再變更箱寬。'
    if detail in (
        '目前不能編輯箱寬。', '請先存檔，再變更箱寬。',
        '專案來源已變更，請重新開啟專案，再變更箱寬。',
        '請先取消其他設定變更，再編輯箱寬。', '請先預覽箱寬。',
        '箱寬預覽已變更，請重新預覽。', '箱寬設定已變更，請重新預覽。',
    ):
        return detail
    if detail.startswith('WIRE_PULL_'):
        return '箱寬無法變更；請核對開口、孔位及折邊蓋尺寸。'
    if confirm:
        return '無法確認箱寬；請重新預覽。'
    return '無法預覽箱寬；請輸入有效尺寸。'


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


THREE_COVER_SOURCE_CHANGED = '專案來源已變更，請重新開啟專案後再預覽三片蓋板。'


def three_cover_source_error_text(error: Exception) -> str:
    detail = str(error)
    _LOG.warning('Wire-pull three independent cover source rejected: %s', detail)
    if detail in ('WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
                  'WIRE_PULL_FIXED_GROUP_SOURCE_STALE'):
        return THREE_COVER_SOURCE_CHANGED
    return '三片蓋板來源無法確認，請檢查保存專案後再預覽。'


def multiple_cover_operation_error_text(error: Exception, *, three: bool) -> str:
    """Translate existing consent/collection refusals without changing validation."""
    detail = str(error)
    if detail in (
        '請回到 3D 組合體確認雙蓋。',
        '需先儲存封頭／封尾雙蓋配對孔 CHECK。',
        '請回到 3D 組合體確認三蓋。',
        '需先儲存三蓋配對孔 CHECK。',
        '請在已確認的組合體 3D 選取蓋板，並先完成其他預覽。',
        '請在 3D 點選實體蓋板外皮。',
        '請選已裝開口 ID，輸入 U0,V0,U1,V1 與起始槽向 0/90°。',
    ):
        return detail
    if three and detail in (
        'WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
        'WIRE_PULL_FIXED_GROUP_SOURCE_STALE',
    ):
        return three_cover_source_error_text(error)
    _LOG.warning('Wire-pull multiple cover operation rejected: %s', detail)
    if detail in (
        'WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED',
        'WIRE_PULL_FIXED_GROUP_SOURCE_STALE', 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED',
    ):
        return '專案來源已變更，請重新開啟原專案，核對蓋板配對孔後再操作。'
    if detail in ('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE',
                  'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW'):
        return '目前有未確認的變更，請先確認或取消，再操作蓋板配對孔。'
    if detail == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED':
        return '請先儲存專案，再操作蓋板配對孔。'
    if detail.startswith('could not convert string to float:'):
        return '配對孔座標的數字格式無效，請核對 U/V 座標後再記錄。'
    if isinstance(error, OSError):
        return '無法讀取專案檔，請核對檔案位置與存取權限後再試。'
    return '蓋板配對孔操作未完成，請核對已存專案、所選蓋板及配對孔條件。'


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



def single_cover_seal_error_text(error: Exception) -> str:
    '''Display the existing left/right/rear seal rejection; never alter its decision.'''
    detail = str(error)
    if detail in (
        '請先確認或取消目前變更。', '請先確認一片符合條件的平蓋。',
        '請先預覽側蓋封印變更。', '封印孔輸入已變更；請重新預覽。',
        '請選後蓋封印孔的水平或垂直留邊。', '封印孔距角端請輸入毫米數。',
        '封印孔格式：識別,U,V；每列一組。',
    ):
        return detail
    _LOG.warning('Wire-pull single cover seal rejected: %s', detail)
    if detail == 'WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW':
        return '請先確認或取消孔距預設的預覽，再設定封印孔。'
    if detail == 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE' or detail.endswith('SOURCE_CHANGED'):
        return '封印孔專案來源已變更，請重新開啟專案後再預覽。'
    if detail.endswith('RAIL_OFFSET_INVALID'):
        return '封印孔距角端的數值無效，請輸入符合實際留邊的毫米數。'
    if detail.endswith('RAIL_OFFSET_EXCEEDS_SPAN'):
        return '封印孔距角端超出可用留邊長度，請縮短距離再預覽。'
    if detail.endswith('RETAINED_RIM_REQUIRED'):
        return '找不到合法的開口留邊，不能排封印孔。'
    if detail.endswith(('GROUP_DUPLICATE', 'GROUP_CONFLICT')):
        return '封印孔組識別重複或與原孔組衝突，請修改識別後再預覽。'
    if detail.endswith(('CONTACT_INSUFFICIENT', 'MATERIAL_OR_MARKING_CONFLICT',
                        'THROUGH_MATERIAL_UNVERIFIED', 'GROUPS_OVERLAP')):
        return '封印孔與既有孔、開口、打標或可用板料衝突，請調整後再預覽。'
    if detail.endswith(('POSITIONS_REQUIRED', 'POSITIONS_INVALID')):
        return '封印孔位置未指定或格式無效，請輸入識別及有效 U/V 數值。'
    if detail.endswith(('DIAGONAL_INVALID', 'DIRECTION_OR_DIAGONAL_INVALID')):
        return '封印孔留邊或對角方向無效，請重新選擇。'
    if detail.endswith(('PROJECT_REQUIRED', 'FACE_REQUIRED', 'SINGLE_LEFT_COVER_REQUIRED',
                        'SINGLE_RIGHT_COVER_REQUIRED', 'SINGLE_CONFIRMED_REAR_REQUIRED',
                        'JOINT_SOURCE_REQUIRED')):
        return '封印孔缺少已確認的單一平蓋或原實體來源，請重新選取並確認。'
    if isinstance(error, OSError):
        return '無法讀取封印孔專案，請檢查檔案位置及存取權限。'
    return '封印孔未變更，請核對已存來源、封印孔位置與留邊設定。'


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


def manual_hole_error_text(error: Exception) -> str:
    detail = str(error)
    _LOG.warning("Wire-pull manual hole rejected: %s", detail)
    if "STALE" in detail or "SOURCE_CHANGED" in detail or "UNSAVED_PREVIEW" in detail:
        return "人工孔來源或選取板件已變更，請重新選取並確認。"
    if "PROJECT_EDIT_REQUIRED" in detail or "PROJECT_SOURCE_REQUIRED" in detail or "CHECK_ONLY" in detail:
        return "此蓋板來源尚未支援人工孔編輯，原專案不變。"
    if "PART_UNKNOWN" in detail:
        return "請選取可編輯的原實體板件。"
    if "MATERIAL" in detail or "CUTTING" in detail or "OVERLAP" in detail or "CONFLICT" in detail:
        return "人工孔與現有孔位、開口、打標或板料範圍衝突，請調整孔位。"
    return "人工孔編輯未完成，請核對板件、實體來源及孔位。"
