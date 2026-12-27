"""Exact legacy split-body marking receipt replay for two verified circle buffers.

The two tables encode the existing 128-point GEOS circle tessellation
(angle step pi/64, exact cardinal points) from the verified Windows R5
and Linux reference runtimes. They are independent of cabinet dimensions.
Only an already-resolved, exact full circular interior ring can be replayed.
This is a legacy source-hash witness, never a render or manufacturing
geometry; the existing manufacturing-equivalence contract is unchanged.
"""
from dataclasses import replace

from shapely import normalize
from shapely.geometry import Point, Polygon

from .sheetmetal_drawing import CirclePrimitive

_WINDOWS_R5_UNIT = tuple(tuple(float.fromhex(v) for v in pair) for pair in (
    ('0x1.0000000000000p+0', '0x0.0p+0'),
    ('0x1.ff621e3796d7ep-1', '-0x1.91f65f10dd814p-5'),
    ('0x1.fd88da3d12526p-1', '-0x1.917a6bc29b42cp-4'),
    ('0x1.fa7557f08a517p-1', '-0x1.2c8106e8e613ap-3'),
    ('0x1.f6297cff75cb0p-1', '-0x1.8f8b83c69a60ap-3'),
    ('0x1.f0a7efb9230d7p-1', '-0x1.f19f97b215f1ap-3'),
    ('0x1.e9f4156c62ddap-1', '-0x1.294062ed59f05p-2'),
    ('0x1.e212104f686e5p-1', '-0x1.58f9a75ab1fddp-2'),
    ('0x1.d906bcf328d46p-1', '-0x1.87de2a6aea963p-2'),
    ('0x1.ced7af43cc773p-1', '-0x1.b5d1009e15cc0p-2'),
    ('0x1.c38b2f180bdb1p-1', '-0x1.e2b5d3806f63bp-2'),
    ('0x1.b728345196e3ep-1', '-0x1.073879922ffedp-1'),
    ('0x1.a9b66290ea1a3p-1', '-0x1.1c73b39ae68c8p-1'),
    ('0x1.9b3e047f38741p-1', '-0x1.30ff7fce17035p-1'),
    ('0x1.8bc806b151741p-1', '-0x1.44cf325091dd6p-1'),
    ('0x1.7b5df226aafb0p-1', '-0x1.57d69348cec9fp-1'),
    ('0x1.6a09e667f3bcdp-1', '-0x1.6a09e667f3bcdp-1'),
    ('0x1.57d69348cec9fp-1', '-0x1.7b5df226aafafp-1'),
    ('0x1.44cf325091dd6p-1', '-0x1.8bc806b151740p-1'),
    ('0x1.30ff7fce17036p-1', '-0x1.9b3e047f38740p-1'),
    ('0x1.1c73b39ae68c9p-1', '-0x1.a9b66290ea1a3p-1'),
    ('0x1.073879922ffedp-1', '-0x1.b728345196e3ep-1'),
    ('0x1.e2b5d3806f63ep-2', '-0x1.c38b2f180bdb0p-1'),
    ('0x1.b5d1009e15cc2p-2', '-0x1.ced7af43cc773p-1'),
    ('0x1.87de2a6aea964p-2', '-0x1.d906bcf328d46p-1'),
    ('0x1.58f9a75ab1fddp-2', '-0x1.e212104f686e5p-1'),
    ('0x1.294062ed59f05p-2', '-0x1.e9f4156c62ddbp-1'),
    ('0x1.f19f97b215f1ep-3', '-0x1.f0a7efb9230d7p-1'),
    ('0x1.8f8b83c69a60dp-3', '-0x1.f6297cff75cb0p-1'),
    ('0x1.2c8106e8e613ap-3', '-0x1.fa7557f08a517p-1'),
    ('0x1.917a6bc29b438p-4', '-0x1.fd88da3d12525p-1'),
    ('0x1.91f65f10dd824p-5', '-0x1.ff621e3796d7ep-1'),
    ('0x0.0p+0', '-0x1.0000000000000p+0'),
    ('-0x1.91f65f10dd813p-5', '-0x1.ff621e3796d7ep-1'),
    ('-0x1.917a6bc29b42fp-4', '-0x1.fd88da3d12526p-1'),
    ('-0x1.2c8106e8e6136p-3', '-0x1.fa7557f08a517p-1'),
    ('-0x1.8f8b83c69a608p-3', '-0x1.f6297cff75cb0p-1'),
    ('-0x1.f19f97b215f1ap-3', '-0x1.f0a7efb9230d7p-1'),
    ('-0x1.294062ed59f02p-2', '-0x1.e9f4156c62ddbp-1'),
    ('-0x1.58f9a75ab1fdbp-2', '-0x1.e212104f686e5p-1'),
    ('-0x1.87de2a6aea962p-2', '-0x1.d906bcf328d46p-1'),
    ('-0x1.b5d1009e15cbcp-2', '-0x1.ced7af43cc774p-1'),
    ('-0x1.e2b5d3806f63cp-2', '-0x1.c38b2f180bdb1p-1'),
    ('-0x1.073879922ffecp-1', '-0x1.b728345196e3ep-1'),
    ('-0x1.1c73b39ae68c6p-1', '-0x1.a9b66290ea1a4p-1'),
    ('-0x1.30ff7fce17035p-1', '-0x1.9b3e047f38741p-1'),
    ('-0x1.44cf325091dd5p-1', '-0x1.8bc806b151742p-1'),
    ('-0x1.57d69348ceca0p-1', '-0x1.7b5df226aafaep-1'),
    ('-0x1.6a09e667f3bccp-1', '-0x1.6a09e667f3bcdp-1'),
    ('-0x1.7b5df226aafadp-1', '-0x1.57d69348ceca1p-1'),
    ('-0x1.8bc806b151741p-1', '-0x1.44cf325091dd6p-1'),
    ('-0x1.9b3e047f38740p-1', '-0x1.30ff7fce17036p-1'),
    ('-0x1.a9b66290ea1a4p-1', '-0x1.1c73b39ae68c8p-1'),
    ('-0x1.b728345196e3dp-1', '-0x1.073879922ffeep-1'),
    ('-0x1.c38b2f180bdb0p-1', '-0x1.e2b5d3806f63ep-2'),
    ('-0x1.ced7af43cc773p-1', '-0x1.b5d1009e15cbfp-2'),
    ('-0x1.d906bcf328d46p-1', '-0x1.87de2a6aea965p-2'),
    ('-0x1.e212104f686e4p-1', '-0x1.58f9a75ab1fe2p-2'),
    ('-0x1.e9f4156c62ddap-1', '-0x1.294062ed59f06p-2'),
    ('-0x1.f0a7efb9230d7p-1', '-0x1.f19f97b215f21p-3'),
    ('-0x1.f6297cff75cb0p-1', '-0x1.8f8b83c69a617p-3'),
    ('-0x1.fa7557f08a517p-1', '-0x1.2c8106e8e613cp-3'),
    ('-0x1.fd88da3d12525p-1', '-0x1.917a6bc29b43cp-4'),
    ('-0x1.ff621e3796d7ep-1', '-0x1.91f65f10dd80dp-5'),
    ('-0x1.0000000000000p+0', '0x0.0p+0'),
    ('-0x1.ff621e3796d7ep-1', '0x1.91f65f10dd7eap-5'),
    ('-0x1.fd88da3d12526p-1', '0x1.917a6bc29b42bp-4'),
    ('-0x1.fa7557f08a517p-1', '0x1.2c8106e8e6134p-3'),
    ('-0x1.f6297cff75cb0p-1', '0x1.8f8b83c69a60ep-3'),
    ('-0x1.f0a7efb9230d7p-1', '0x1.f19f97b215f18p-3'),
    ('-0x1.e9f4156c62ddbp-1', '0x1.294062ed59f01p-2'),
    ('-0x1.e212104f686e5p-1', '0x1.58f9a75ab1fdep-2'),
    ('-0x1.d906bcf328d47p-1', '0x1.87de2a6aea961p-2'),
    ('-0x1.ced7af43cc774p-1', '0x1.b5d1009e15cbbp-2'),
    ('-0x1.c38b2f180bdb1p-1', '0x1.e2b5d3806f63bp-2'),
    ('-0x1.b728345196e3ep-1', '0x1.073879922ffecp-1'),
    ('-0x1.a9b66290ea1a5p-1', '0x1.1c73b39ae68c6p-1'),
    ('-0x1.9b3e047f38741p-1', '0x1.30ff7fce17034p-1'),
    ('-0x1.8bc806b151742p-1', '0x1.44cf325091dd4p-1'),
    ('-0x1.7b5df226aafafp-1', '0x1.57d69348ceca0p-1'),
    ('-0x1.6a09e667f3bcep-1', '0x1.6a09e667f3bccp-1'),
    ('-0x1.57d69348ceca2p-1', '0x1.7b5df226aafadp-1'),
    ('-0x1.44cf325091ddap-1', '0x1.8bc806b15173ep-1'),
    ('-0x1.30ff7fce17033p-1', '0x1.9b3e047f38742p-1'),
    ('-0x1.1c73b39ae68c8p-1', '0x1.a9b66290ea1a3p-1'),
    ('-0x1.073879922ffeep-1', '0x1.b728345196e3dp-1'),
    ('-0x1.e2b5d3806f63fp-2', '0x1.c38b2f180bdb0p-1'),
    ('-0x1.b5d1009e15cc7p-2', '0x1.ced7af43cc771p-1'),
    ('-0x1.87de2a6aea96dp-2', '0x1.d906bcf328d44p-1'),
    ('-0x1.58f9a75ab1fdbp-2', '0x1.e212104f686e5p-1'),
    ('-0x1.294062ed59f07p-2', '0x1.e9f4156c62ddap-1'),
    ('-0x1.f19f97b215f23p-3', '0x1.f0a7efb9230d7p-1'),
    ('-0x1.8f8b83c69a619p-3', '0x1.f6297cff75cafp-1'),
    ('-0x1.2c8106e8e614ep-3', '0x1.fa7557f08a516p-1'),
    ('-0x1.917a6bc29b421p-4', '0x1.fd88da3d12526p-1'),
    ('-0x1.91f65f10dd816p-5', '0x1.ff621e3796d7ep-1'),
    ('0x0.0p+0', '0x1.0000000000000p+0'),
    ('0x1.91f65f10dd7e1p-5', '0x1.ff621e3796d7ep-1'),
    ('0x1.917a6bc29b407p-4', '0x1.fd88da3d12526p-1'),
    ('0x1.2c8106e8e6141p-3', '0x1.fa7557f08a516p-1'),
    ('0x1.8f8b83c69a60cp-3', '0x1.f6297cff75cb0p-1'),
    ('0x1.f19f97b215f16p-3', '0x1.f0a7efb9230d7p-1'),
    ('0x1.294062ed59f00p-2', '0x1.e9f4156c62ddbp-1'),
    ('0x1.58f9a75ab1fd5p-2', '0x1.e212104f686e6p-1'),
    ('0x1.87de2a6aea967p-2', '0x1.d906bcf328d45p-1'),
    ('0x1.b5d1009e15cc1p-2', '0x1.ced7af43cc773p-1'),
    ('0x1.e2b5d3806f63ap-2', '0x1.c38b2f180bdb1p-1'),
    ('0x1.073879922ffecp-1', '0x1.b728345196e3fp-1'),
    ('0x1.1c73b39ae68c5p-1', '0x1.a9b66290ea1a5p-1'),
    ('0x1.30ff7fce17030p-1', '0x1.9b3e047f38744p-1'),
    ('0x1.44cf325091dd7p-1', '0x1.8bc806b151740p-1'),
    ('0x1.57d69348cec9fp-1', '0x1.7b5df226aafafp-1'),
    ('0x1.6a09e667f3bcbp-1', '0x1.6a09e667f3bcep-1'),
    ('0x1.7b5df226aafadp-1', '0x1.57d69348ceca2p-1'),
    ('0x1.8bc806b15173dp-1', '0x1.44cf325091ddap-1'),
    ('0x1.9b3e047f38742p-1', '0x1.30ff7fce17034p-1'),
    ('0x1.a9b66290ea1a3p-1', '0x1.1c73b39ae68c8p-1'),
    ('0x1.b728345196e3dp-1', '0x1.073879922ffefp-1'),
    ('0x1.c38b2f180bdafp-1', '0x1.e2b5d3806f640p-2'),
    ('0x1.ced7af43cc771p-1', '0x1.b5d1009e15cc8p-2'),
    ('0x1.d906bcf328d44p-1', '0x1.87de2a6aea96ep-2'),
    ('0x1.e212104f686e5p-1', '0x1.58f9a75ab1fdcp-2'),
    ('0x1.e9f4156c62ddap-1', '0x1.294062ed59f08p-2'),
    ('0x1.f0a7efb9230d7p-1', '0x1.f19f97b215f25p-3'),
    ('0x1.f6297cff75cafp-1', '0x1.8f8b83c69a61bp-3'),
    ('0x1.fa7557f08a516p-1', '0x1.2c8106e8e6151p-3'),
    ('0x1.fd88da3d12526p-1', '0x1.917a6bc29b425p-4'),
    ('0x1.ff621e3796d7ep-1', '0x1.91f65f10dd81fp-5'),
))

# The independently measured Linux reference differs from the Windows
# reference at only eight coordinate positions. Keep the two whole reference
# tables exact without duplicating the identical 120 point pairs.
_LINUX_OVERRIDES = {
    15: ('0x1.7b5df226aafafp-1', '-0x1.57d69348cec9fp-1'),
    16: ('0x1.6a09e667f3bcdp-1', '-0x1.6a09e667f3bccp-1'),
    18: ('0x1.44cf325091dd6p-1', '-0x1.8bc806b151741p-1'),
    43: ('-0x1.073879922ffedp-1', '-0x1.b728345196e3ep-1'),
    44: ('-0x1.1c73b39ae68c6p-1', '-0x1.a9b66290ea1a5p-1'),
    54: ('-0x1.c38b2f180bdb0p-1', '-0x1.e2b5d3806f63fp-2'),
    109: ('0x1.30ff7fce17031p-1', '0x1.9b3e047f38744p-1'),
    114: ('0x1.8bc806b15173ep-1', '0x1.44cf325091ddap-1'),
}
_LINUX_UNIT = tuple(
    tuple(float.fromhex(value) for value in _LINUX_OVERRIDES[index])
    if index in _LINUX_OVERRIDES else point
    for index, point in enumerate(_WINDOWS_R5_UNIT)
)


def matches_legacy_box_body_piece_seal(snapshot, selected, saved_sha256):
    """Require a full original SHA match from exact analytic circle variants."""
    from .operator_selected_marking_receipt import _source_sha256

    render = selected._render
    material = render.material
    if material.geom_type != "Polygon" or not material.is_valid:
        return False
    circles = {}
    for primitive in render.scene.primitives:
        if primitive.layer != "CUTTING" or not isinstance(primitive, CirclePrimitive):
            continue
        shape = normalize(Point(primitive.center.x, primitive.center.y).buffer(
            primitive.radius, quad_segs=32,
        )).wkb_hex
        circles.setdefault(shape, []).append(primitive)

    rings = [tuple(ring.coords) for ring in material.interiors]
    matches = {}
    for index, ring in enumerate(rings):
        owners = circles.get(normalize(Polygon(ring)).wkb_hex, ())
        if len(owners) == 1:
            matches[index] = owners[0]
    if not matches or len({id(circle) for circle in matches.values()}) != len(matches):
        return False

    for table in (_WINDOWS_R5_UNIT, _LINUX_UNIT):
        alternative = list(rings)
        for index, circle in matches.items():
            alternative[index] = tuple(
                (circle.center.x + circle.radius * x, circle.center.y + circle.radius * y)
                for x, y in table
            )
        witness_material = Polygon(material.exterior.coords, alternative)
        if not witness_material.is_valid:
            continue
        # Exact ring provenance was established above. Reconstruct the legacy
        # serialization only; never return the altered discretization to any
        # production, preview, editor or DXF path.
        witness_render = replace(render, material=witness_material)
        witness = replace(selected, _render=witness_render)
        if _source_sha256(snapshot, witness) == saved_sha256:
            return True
    return False
