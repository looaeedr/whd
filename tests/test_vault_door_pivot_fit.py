import math
import pytest
from ae_engine.manufacturing_api import project_vault_door_pivot_candidate,require_vault_door_pivot_manufacturing_qualification


def example(**updates):
    args=dict(cabinet_width=500,cabinet_height=550,cabinet_depth=150,sheet_thickness=2,
        frame_width=25,gap_left=3.5,gap_right=3.5,gap_top=3.5,gap_bottom=3.5,
        door_fold_left=19,door_fold_right=15,door_fold_top=15,door_fold_bottom=15,
        head_hole_world=(210.5,249,66),tail_hole_world=(210.5,-249,66))
    args.update(updates)
    return project_vault_door_pivot_candidate(**args)


def test_world_and_flat_real_vault_case():
    c=example()
    assert c.finished_door_width==435
    assert c.finished_door_height==485
    assert c.door_front_world_z==75
    assert c.door_mid_world_z==74
    assert (c.upper_door_hole_world.x,c.upper_door_hole_world.y,c.upper_door_hole_world.z)==(210.5,240.5,65)
    assert (c.lower_door_hole_world.x,c.lower_door_hole_world.y,c.lower_door_hole_world.z)==(210.5,-240.5,66)
    assert c.upper_door_hole_flat==(445,505)
    assert c.lower_door_hole_flat==(445,7)
    assert c.upper_effective_diameter==6.5
    assert c.upper_pin_radial_clearance==0.25
    assert c.lower_pin_radial_clearance==pytest.approx(0.2)
    assert c.status=="UNVERIFIED_ASSEMBLY_CANDIDATE"
    assert c.manufacturing_authorized is False
    with pytest.raises(ValueError,match="QUALIFICATION_UNVERIFIED"):
        require_vault_door_pivot_manufacturing_qualification(c)

@pytest.mark.parametrize('changes,code',[ 
    (dict(gap_right=4),"FOUR_3P5_MM_GAPS_REQUIRED"),
    (dict(hinge_plate_side="outer"),"INNER_PLATE_REQUIRED"),
    (dict(head_hole_world=(210.5,249,65)),"AXIS_NOT_COAXIAL"),
    (dict(head_hole_world=(210.5,400,66),tail_hole_world=(210.5,-400,66)),"ENDCAP_HOLE_OUTSIDE_CABINET"),
    (dict(head_hole_world=(210.5,249,100),tail_hole_world=(210.5,-249,100)),"ENDCAP_HOLE_OUTSIDE_CABINET"),
    (dict(upper_hole_diameter=6.4),"UNSUPPORTED_HARDWARE"),
    (dict(hinge_plate_thickness=3),"UNSUPPORTED_HARDWARE"),
    (dict(head_hole_world=None),"WORLD_HOLE_REQUIRED"),
    (dict(front_world_z=74),"FRONT_NOT_FLUSH"),
    (dict(door_fold_top=10),"UPPER_FLANGE_HOLE_OUTSIDE_MATERIAL"),
    (dict(door_fold_bottom=9),"LOWER_FLANGE_HOLE_OUTSIDE_MATERIAL"),
    (dict(head_hole_world=(250,249,66),tail_hole_world=(250,-249,66)),"AXIS_OUTSIDE_DOOR"),
    (dict(actual_upper_hole_world=(210.5,240.5,66)),"UPPER_WORLD_HOLE_MISMATCH"),
    (dict(actual_lower_hole_world=(210.5,-240.5,65)),"LOWER_WORLD_HOLE_MISMATCH"),
    (dict(head_hole_world=(212,249,66),tail_hole_world=(212,-249,66)),"SIDE_EDGE_HOLE_OUTSIDE_MATERIAL"),
    (dict(cabinet_depth=float('nan')),"INVALID_CABINET_DEPTH"),
    (dict(sheet_thickness=True),"INVALID_SHEET_THICKNESS"),
])
def test_guards(changes,code):
    with pytest.raises(ValueError,match=code):
        example(**changes)


def test_upper_8p4_is_supported_with_radial_clearance_0p2():
    c=example(upper_hole_diameter=8.4)
    assert c.upper_effective_diameter==pytest.approx(6.4)
    assert c.upper_pin_radial_clearance==pytest.approx(0.2)
    assert c.upper_door_hole_world.z==65