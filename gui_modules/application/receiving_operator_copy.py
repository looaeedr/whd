"""Operator-only Traditional Chinese text for existing Receiving source reasons.

The Engine remains the source/qualification authority. Never parse these codes
to construct a plate or change a manufacturing decision.
"""

_BASE_SOURCE_MESSAGES = {
    "RECEIVING_BASE_PLATE_CONFIG_INCOMPLETE": "底板配置不完整，請核對底板高度、縮邊與折彎設定。",
    "RECEIVING_BASE_PLATE_CONFIG_INVALID": "底板配置含無效資料，請核對底板尺寸及折彎設定。",
    "RECEIVING_BASE_PLATE_PATTERN_INVALID": "底板型式無效，請重新選擇正確的底板配置。",
    "RECEIVING_CENTER_SOURCE_DIMENSIONS_INVALID": "中央型底板來源尺寸無效，請核對原板尺寸。",
    "RECEIVING_CENTER_SOURCE_REQUIRES_T2": "中央型底板的來源板厚不符合既有加工條件，請核對原板厚度。",
    "RECEIVING_CENTER_SOURCE_FIXING_DATUM_CONFLICT": "中央型底板固定片基準不一致，請核對原板及固定片來源。",
    "RECEIVING_LEFT_SOURCE_DIMENSIONS_INVALID": "平板底板來源尺寸無效，請核對原板尺寸。",
    "RECEIVING_LEFT_SOURCE_BLANK_TOO_NARROW": "平板底板來源料寬不足，請核對原板及固定片尺寸。",
    "RECEIVING_TIER_LEFT_SOURCE_BAY_IDENTITY_DRIFT": "底板所屬欄位的實體來源已變更，請重新確認來源。",
    "RECEIVING_TIER_FLAT_PAD_SOURCE_INCOMPLETE": "分層平板底板或墊高片來源不完整，請核對已提交層別。",
    "RECEIVING_TIER_LEFT_SOURCE_REQUIRES_T2": "分層平板底板來源板厚不符合既有加工條件，請核對原板厚度。",
    "RECEIVING_TIER_LEFT_SOURCE_BLANK_TOO_NARROW": "分層平板底板來源料寬不足，請核對原板尺寸。",
    "RECEIVING_FLAT_NFB_DIFFERENT_MODELS_NEED_PAD_OR_CENTER": "不同深度的開關需要相符的墊高片或中央型底板，請核對已提交配置。",
    "RECEIVING_MIXED_TIER_PAD_FLAT_SOURCE_UNVERIFIED": "混合層別的平板與墊高片來源尚未驗證，請核對已提交配置。",
}


def receiving_base_source_error_text(reason):
    """Return known operator text; leave unknown technical errors to callers."""
    return _BASE_SOURCE_MESSAGES.get(str(reason).partition(":")[0])
