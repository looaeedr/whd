# WHD 尺寸硬契約（CURRENT：個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md）：
# 3D 操作輸入為唯一資料來源，輸入的是折後包外尺寸及折彎方向；不可用下游組合體回寫輸入。
# 同一拓樸／板厚 T：料長 = 包外 − 實際相鄰 BEND 數(0/1/2)*T；包外 = 料長 + 同一折彎數*T。
# 展開 BEND = 料長前綴和；由展開邊界與 BEND 差分得料長，再按拓樸/T 可反算包外，正反算須一致。
# 單板3D、組合3D、2D及製造/DXF都由這份輸入推導；角度正負只定折彎方向，WRAP/OVERLAY 是裝配語意.

"""Bounded DXF export sink for canonical manufacturing output."""
from __future__ import annotations

from collections.abc import Mapping

import os
from pathlib import Path
import re
import tempfile
import shutil


def require_dxf_overwrite_boolean(raw: object) -> bool:
    """Only an explicit Python bool can authorize replacing a saved DXF."""
    if type(raw) is not bool:
        raise TypeError("DXF_OVERWRITE_BOOL_REQUIRED")
    return raw


def save_part_render_data_dxf(
    scene,
    output_path,
    *,
    serializer,
    overwrite: bool = False,
) -> str:
    require_dxf_overwrite_boolean(overwrite)
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not overwrite:
        raise FileExistsError(str(destination))

    safe_stem = re.sub(r'[<>:"/\\|?*]', '_', destination.stem)
    fd, temp_name = tempfile.mkstemp(
        prefix=f'.{safe_stem}.tmp-',
        suffix=destination.suffix or '.dxf',
        dir=str(destination.parent),
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        serializer(str(temp_path), scene)
        os.replace(temp_path, destination)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return str(destination)


def safe_dxf_part_stem(part_id: str) -> str:
    value = str(part_id or '').strip()
    if not value:
        raise ValueError('physical part id is empty')
    return re.sub(r'[<>:"/\\\\|?*]', '_', value)


def resolved_physical_dxf_stem(part_id: str, *, box_body_physical_piece_roles) -> str:
    value = str(part_id or '').strip()
    root, sep, role = value.partition(':')
    if (
        sep
        and root == 'box_body'
        and ':' not in role
        and role in box_body_physical_piece_roles
    ):
        return f'box_body__{safe_dxf_part_stem(role)}'
    return safe_dxf_part_stem(value)


def require_standard_cabinet_render_manufacturing(render_data):
    """A standard topology candidate cannot bypass Family admission via scenes."""
    metadata = getattr(render_data, "metadata", None)
    topology = getattr(render_data, "unfolded_topology", None)
    # Preserve the source-owned candidate identity even if a presentation
    # adapter drops optional metadata. Detached P1 previews cannot be exported.
    if getattr(topology, "source", None) == "WIRE_PULL_EXPLICIT_TOPOLOGY":
        raise ValueError("CABINET_FAMILY_NOT_IMPLEMENTED: 拉線箱")
    if isinstance(metadata, Mapping) and "standard_cabinet_family" in metadata:
        from .cabinet_types.policy import require_implemented_manufacturing_family
        require_implemented_manufacturing_family(metadata["standard_cabinet_family"])
        if metadata.get("formed_geometry_verified") is not True:
            raise ValueError("STANDARD_CABINET_RENDER_UNVERIFIED")


def resolved_physical_render_parts(resolved_geometry, *, include_unreleased_source_flats=False):
    """Project ordinary DXF parts or full physical BOM inventory.

    Source-flat fixing plates count as real independent BOM items even when
    their bent/welded form cannot yet enter a production DXF batch.
    Full-cabinet export and verification keep the conservative default.
    """
    rows = []
    physical = tuple(getattr(resolved_geometry, 'parts', ()) or ())
    physical_ids = {str(getattr(p, 'part_key', '') or '') for p in physical}
    for part in physical:
        key = str(getattr(part, 'part_key', '') or '').strip()
        if not key:
            raise ValueError('resolved manufacturing part missing part_key')
        render_data = getattr(part, 'render_data', None)
        if render_data is None:
            raise ValueError(f'resolved manufacturing part missing render_data: {key}')
        # The selected Vault lower V is CHECK only, never CNC.
        from .operator_tail_lower_v import reject_tail_lower_v_preview_for_dxf
        reject_tail_lower_v_preview_for_dxf(render_data)
        require_standard_cabinet_render_manufacturing(render_data)
        # Source-flat fixing plates have real physical PartRenderData for the
        # GUI and a separate source DXF export. Until finished BEND/weld Z is
        # verified, they are NOT part of the full cabinet production DXF set.
        # This exclusion never publishes a forged EAR blank, and the existing
        # PAD/EAR guard still checks all remaining manufacturing rows.
        meta = getattr(render_data, 'metadata', None)
        if (key.startswith('base_plate:fixing_plate:')
                and isinstance(meta, Mapping)
                and meta.get('physical_part_role') == 'BASE_FIXING_PLATE'
                and meta.get('formed_geometry_verified') is False
                and not include_unreleased_source_flats):
            # Standalone source flats are view/BOM only. Installed previews
            # have placement="offset"; exclude these only with real parent
            # ownership and the original source fingerprint. An unrelated
            # offset part with the same key must reach the export guard.
            placement = getattr(part, 'placement', None)
            if placement == 'standalone':
                continue
            if placement == 'offset':
                from .receiving_base_fixing_plate_geometry import SOURCE_DXF_SHA256
                parent = str(meta.get('parent_base_id') or '')
                if (parent.startswith('base_plate')
                        and parent in physical_ids
                        and meta.get('stable_id') == key
                        and meta.get('source_dxf_sha256') == SOURCE_DXF_SHA256
                        and meta.get('source_cutting_verified') is True
                        and meta.get('source_bend_verified') is True):
                    continue
        pieces = tuple(getattr(render_data, 'pieces', ()) or ())
        if pieces:
            for index, piece in enumerate(pieces, start=1):
                piece_render = getattr(piece, 'render_data', None)
                if piece_render is None:
                    raise ValueError(f'resolved piece missing render_data: {key}#{index}')
                piece_key = str(
                    getattr(piece, 'key', '')
                    or getattr(piece, 'piece_key', '')
                    or f'piece{index}'
                ).strip()
                rows.append((f'{key}:{piece_key}', piece_render))
        else:
            rows.append((key, render_data))
    return tuple(rows)


def safe_dxf_instance_namespace(instance_namespace: str) -> str:
    value = str(instance_namespace or '').strip()
    if not value:
        raise ValueError('manufacturing instance namespace is empty')
    return safe_dxf_part_stem(value)


def receiving_instance_namespace(*, set_id: str, bay_id: str) -> str:
    """Return stable Set/Bay inventory namespace without engraving it into geometry."""
    return f'{safe_dxf_part_stem(set_id)}__{safe_dxf_part_stem(bay_id)}'


def resolved_physical_dxf_filename(
    part_id: str,
    *,
    box_body_physical_piece_roles,
    instance_namespace: str | None = None,
) -> str:
    stem = resolved_physical_dxf_stem(
        part_id, box_body_physical_piece_roles=box_body_physical_piece_roles
    )
    if instance_namespace is not None:
        stem = f'{safe_dxf_instance_namespace(instance_namespace)}__{stem}'
    return f'{stem}.dxf'


def verified_dxf_content_digest(path):
    """Exact bytes of the real unlinked staged/read-back document."""
    from hashlib import sha256
    candidate = Path(path)
    if candidate.is_symlink() or not candidate.is_file():
        raise ValueError("WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED")
    with candidate.open("rb") as source:
        digest = sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_verified_dxf_bytes(path, expected):
    if verified_dxf_content_digest(path) != expected:
        raise ValueError("WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED: " + Path(path).name)


def reconcile_verified_project_dxf_seals(stage_folder, partitions):
    """Verify disjoint writer seals against the entire current staging directory."""
    stage = Path(stage_folder)
    if stage.is_symlink() or not stage.is_dir():
        raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
    combined = {}
    for partition in partitions:
        for name, digest in partition:
            if (not isinstance(name, str) or Path(name).name != name
                    or not name or name in combined
                    or not isinstance(digest, str)
                    or re.fullmatch(r"[0-9a-f]{64}", digest) is None):
                raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
            combined[name] = digest
    if not combined or set(combined) != {path.name for path in stage.iterdir()}:
        raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
    for name, digest in combined.items():
        _assert_verified_dxf_bytes(stage / name, digest)
    return tuple(sorted(combined.items()))


def _existing_destination_seal(path):
    from hashlib import file_digest
    import stat

    def identity(row):
        if not stat.S_ISREG(row.st_mode):
            raise ValueError("WHD_DXF_DESTINATION_NOT_REGULAR: " + path.name)
        return (row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns)

    before = identity(path.lstat())
    with path.open("rb") as stream:
        if before != identity(os.fstat(stream.fileno())):
            raise ValueError("WHD_DXF_DESTINATION_CHANGED: " + path.name)
        digest = file_digest(stream, "sha256").hexdigest()
        if before != identity(os.fstat(stream.fileno())):
            raise ValueError("WHD_DXF_DESTINATION_CHANGED: " + path.name)
    if before != identity(path.lstat()):
        raise ValueError("WHD_DXF_DESTINATION_CHANGED: " + path.name)
    return before + (digest,)


def snapshot_existing_staged_project_dxf_destinations(output_folder, names):
    """Capture exact regular files before showing the operator's overwrite dialog."""
    output = Path(output_folder)
    names = tuple(names)
    if len(set(names)) != len(names) or any(
        not isinstance(name, str) or Path(name).name != name or not name
        or "/" in name or chr(92) in name or ":" in name or name in (".", "..")
        for name in names
    ):
        raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
    existing = {}
    for name in names:
        try:
            existing[name] = _existing_destination_seal(output / name)
        except FileNotFoundError:
            continue
    return existing


def _atomic_commit_staged_dxfs(
    staged: dict[str, Path],
    root: Path,
    *,
    overwrite: bool,
    pre_commit_guard=None,
    verified_byte_seals=None,
    backup_prefix=".whd-dxf-backup-",
    verify_moved_bytes=True,
    no_replace_race_safe=False,
    approved_destination_seals=None,
) -> dict[str, str]:
    """Commit verified DXFs; roll back if original source or sealed bytes change."""
    if pre_commit_guard is not None and not callable(pre_commit_guard):
        raise TypeError("WHD_PRECOMMIT_SOURCE_GUARD_INVALID")
    if verified_byte_seals is not None and set(verified_byte_seals) != set(staged):
        raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
    verify_destination = verify_moved_bytes and verified_byte_seals is not None
    root.mkdir(parents=True, exist_ok=True)
    destinations = {key: root / path.name for key, path in staged.items()}
    names = [path.name for path in destinations.values()]
    if len(names) != len(set(names)):
        raise ValueError('duplicate DXF filename in requested manufacturing batch')
    if not overwrite and approved_destination_seals is None:
        existing = [str(path) for path in destinations.values() if path.exists()]
        if existing:
            raise FileExistsError(existing[0])

    backup_dir = Path(tempfile.mkdtemp(prefix=backup_prefix, dir=str(root)))
    moved: list[Path] = []
    linked_sources: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    cleanup_backups = False
    try:
        if approved_destination_seals:
            # Check that this actual output volume supports no-clobber links
            # before moving any confirmed original out of its visible path.
            with tempfile.TemporaryDirectory(dir=backup_dir, prefix=".link-check-") as folder:
                os.link(next(iter(staged.values())), Path(folder) / "probe")
        if pre_commit_guard is not None:
            pre_commit_guard()
        for destination in destinations.values():
            if approved_destination_seals is not None:
                expected = approved_destination_seals.get(destination.name)
                if expected is None:
                    if os.path.lexists(destination):
                        raise FileExistsError(str(destination))
                    continue
                if _existing_destination_seal(destination) != expected:
                    raise ValueError("WHD_DXF_DESTINATION_CHANGED: " + destination.name)
                backup = backup_dir / destination.name
                os.replace(destination, backup)
                backups[destination] = backup
                # The move claims the actual file; recheck what moved before
                # publishing anything under its former name.
                if _existing_destination_seal(backup) != expected:
                    raise ValueError("WHD_DXF_DESTINATION_CHANGED: " + destination.name)
            elif not no_replace_race_safe and destination.exists():
                backup = backup_dir / destination.name
                os.replace(destination, backup)
                backups[destination] = backup
        if pre_commit_guard is not None:
            pre_commit_guard()
        for key, stage_path in staged.items():
            destination = destinations[key]
            if verified_byte_seals is not None:
                _assert_verified_dxf_bytes(stage_path, verified_byte_seals[key])
            if not no_replace_race_safe:
                os.replace(stage_path, destination)
            else:
                # Both paths are on the same volume. Linking fails atomically
                # if another writer has claimed the final name.
                os.link(stage_path, destination)
                linked_sources[destination] = stage_path
            moved.append(destination)
            if verify_destination:
                _assert_verified_dxf_bytes(destination, verified_byte_seals[key])
        if pre_commit_guard is not None:
            pre_commit_guard()
        if verify_destination:
            for key, destination in destinations.items():
                _assert_verified_dxf_bytes(destination, verified_byte_seals[key])
        cleanup_backups = True
        return {key: str(destinations[key]) for key in staged}
    except Exception as export_error:
        failed = []
        for destination in reversed(moved):
            if destination in backups and approved_destination_seals is None:
                continue  # Restore by replace; avoid deleting a good copy first.
            try:
                if destination in linked_sources:
                    # If a concurrent writer replaced our name, do not remove it.
                    try:
                        if not destination.samefile(linked_sources[destination]):
                            continue
                    except FileNotFoundError:
                        continue
                destination.unlink(missing_ok=True)
            except OSError:
                failed.append(destination.name)
        for destination, backup in backups.items():
            try:
                if approved_destination_seals is not None:
                    # Never clobber a different process's result during recovery.
                    # Retain the original backup if the name cannot be restored.
                    os.link(backup, destination, follow_symlinks=False)
                else:
                    os.replace(backup, destination)
            except OSError:
                # Continue recovering unrelated outputs, but never discard the
                # still-unrestored originals if a target is locked or denied.
                failed.append(destination.name)
        if failed:
            raise OSError(
                "WHD_DXF_ROLLBACK_INCOMPLETE: "
                + ", ".join(failed)
                + f"; original backup directory: {backup_dir}; export error: {export_error}"
            ) from export_error
        cleanup_backups = True
        raise
    finally:
        if cleanup_backups:
            shutil.rmtree(backup_dir, ignore_errors=True)


def publish_staged_project_dxf_files(
    stage_folder, output_folder, names, *, pre_commit_guard=None, verified_byte_seals=None,
    verify_moved_bytes=True, allow_nfb_partial_manifest=False, overwrite=True,
    approved_destination_seals=None,
):
    """Transport verified DXFs and the confirmed partial-export receipt atomically."""
    from .receiving_nfb_export_manifest import NFB_PARTIAL_MANIFEST_FILENAME
    require_dxf_overwrite_boolean(overwrite)
    if type(allow_nfb_partial_manifest) is not bool:
        raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
    stage, output = Path(stage_folder), Path(output_folder)
    names = tuple(names)
    if (not names or len(set(names)) != len(names)
            or any(not isinstance(name, str) or Path(name).name != name
                   or "/" in name or chr(92) in name or ":" in name
                   or (Path(name).suffix.lower() != ".dxf"
                       and not (allow_nfb_partial_manifest and name == NFB_PARTIAL_MANIFEST_FILENAME))
                   for name in names)
            or (allow_nfb_partial_manifest and (
                NFB_PARTIAL_MANIFEST_FILENAME not in names or len(names) < 2
                or verified_byte_seals is None or verify_moved_bytes is not True))
            or stage.resolve() == output.resolve()):
        raise ValueError("WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")
    staged = {name: stage / name for name in names}
    if any(path.is_symlink() or not path.is_file() for path in staged.values()):
        raise ValueError("WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED")
    if approved_destination_seals is not None:
        if (not isinstance(approved_destination_seals, Mapping)
                or not set(approved_destination_seals) <= set(names)
                or any(not isinstance(seal, tuple) or len(seal) != 5
                       or any(type(item) is not int for item in seal[:4])
                       or not isinstance(seal[4], str)
                       or re.fullmatch(r"[0-9a-f]{64}", seal[4]) is None
                       for seal in approved_destination_seals.values())):
            raise ValueError("WHD_STAGED_DXF_DESTINATION_APPROVAL_INVALID")
        approved_destination_seals = dict(approved_destination_seals)
    published = _atomic_commit_staged_dxfs(
        staged, output, overwrite=overwrite, pre_commit_guard=pre_commit_guard,
        verified_byte_seals=verified_byte_seals, backup_prefix=".whd-export-backup-",
        verify_moved_bytes=verify_moved_bytes,
        no_replace_race_safe=not overwrite or approved_destination_seals is not None,
        approved_destination_seals=approved_destination_seals,
    )
    return tuple(published)


def _reject_unapproved_nfb_pad_ear_manufacturing(rows) -> None:
    """#1503: deferred PAD/EAR source data is NOT a manufacturing blank.

    An NFB-specific PAD/EAR cannot be made from DXF lower-picture geometry,
    model depth or a caller approval flag without physical Z/contact proof.
    Reject before any temporary/output file is created. This does not ban
    the already valid ear-mount HOLES in the ordinary Base Plate FinalScene.
    """
    for output_key, _, render_data in rows:
        meta = getattr(render_data, 'metadata', None)
        metadata = meta if isinstance(meta, Mapping) else {}
        role = str(metadata.get('nfb_deferred_manufacturing_role') or '').upper()
        ids = (str(output_key), str(metadata.get('stable_id') or ''))
        nfb_part = any(
            token.startswith(('nfb_pad', 'nfb_ear', 'nfb-pad', 'nfb-ear'))
            for value in ids
            for token in re.split(r'[:/\\]', value.casefold())
        )
        nfb_markers = any(
            str(key).startswith(('nfb_pad_', 'nfb_ear_'))
            for key in metadata
        )
        # Preview part identities are not certified formed blanks. Deny
        # direct DXF even when a caller provides a fake ready metadata flag.
        if any(value.casefold().startswith((
                'base_plate:fixing_plate:', 'base_fixing_plate:',
                'bottom_fixing_plate:')) for value in ids) or role == 'BASE_FIXING_PLATE':
            raise ValueError(
                'BASE_FIXING_PLATE_MANUFACTURING_UNVERIFIED: '
                + str(output_key) + ' / ' + str(metadata.get('stable_id') or '')
            )
        if role in {'PAD', 'EAR'} or nfb_part or nfb_markers:
            raise ValueError('NFB_PAD_EAR_PHYSICAL_EVIDENCE_UNAPPROVED')


def _validate_nfb_base_part_scope(rows, *, part_only: bool,
                                  quantity_group: bool = False) -> set[str]:
    """Separately admit verified physical plate CUTTING; never whole assembly.

    A part-only DXF is independently checked after serialization before the
    atomic batch commit. Source metadata/boolean flags alone are insufficient.
    """
    approved = set()
    for output_key, _, render_data in rows:
        metadata = getattr(render_data, 'metadata', None)
        if not isinstance(metadata, Mapping) or 'nfb_base_process_status' not in metadata:
            continue
        if not part_only:
            raise ValueError('NFB_BASE_MFG2_NOT_RELEASED_FOR_BATCH_EXPORT')
        from .receiving_nfb_base_process_projection import validate_nfb_base_part_cutting
        physical_id = str(metadata.get('stable_id') or '')
        raw_key = str(output_key)
        ordinary_owner = (raw_key == physical_id or raw_key.endswith(':' + physical_id))
        group_owner = quantity_group and bool(re.fullmatch(r'[0-9a-f]{64}', raw_key))
        if not (ordinary_owner or group_owner):
            raise ValueError('NFB_BASE_PART_OUTPUT_OWNER_MISMATCH')
        validate_nfb_base_part_cutting(render_data, physical_part_id=physical_id)
        approved.add(str(output_key))
    return approved


def reject_unverified_receiving_nfb_tier_base(
    render_data, *, output_key: str = "",
) -> None:
    """Deny unapproved physical NFB tier bases at the DXF boundary.

    Neither a forged manufacturing_ready value nor a renamed output key can
    certify real EAR contact, source BEND and NFB screw CUTTING. Future
    release requires an explicit part-scoped CSV verification adapter.
    """
    # Shared single-part and batch export boundary: one PAD/EAR draft
    # must never escape by calling save_part_render_data_dxf directly.
    _reject_unapproved_nfb_pad_ear_manufacturing(
        ((str(output_key), None, render_data),)
    )
    meta = getattr(render_data, "metadata", None)
    metadata = meta if isinstance(meta, Mapping) else {}
    tier_id = "base_plate:nfb_layer:"
    identity = str(metadata.get("stable_id") or "")
    if (str(output_key).startswith(tier_id)
            or identity.startswith(tier_id)
            or "nfb_layer_manufacturing_status" in metadata):
        raise ValueError("RECEIVING_NFB_TIER_BASE_MANUFACTURING_UNVERIFIED")


def _save_resolved_rows_atomic(
    rows,
    output_dir,
    *,
    save_part_render_data_dxf,
    overwrite: bool,
    part_only: bool = False,
    quantity_group: bool = False,
    verify_all_staged: bool = False,
    pre_commit_guard=None,
    durable_stage_commit=None,
    guard_during_atomic_move: bool = False,
    _selected_owner_witness=None,
    _verified_byte_seals_sink=None,
    _wire_pull_saved_source=None,
) -> dict[str, str]:
    if _verified_byte_seals_sink is not None and (
        _selected_owner_witness is None or not callable(_verified_byte_seals_sink)
    ):
        raise ValueError("WHD_STAGED_DXF_VERIFIED_SEAL_SINK_INVALID")
    # Only the independent EAR SIDE export opts into late move-time checks.
    # Existing W-03 verified batch callers retain exactly the two historical
    # pre_commit_guard invocations (before stage and after Save→Reload).
    if type(guard_during_atomic_move) is not bool:
        raise TypeError("WHD_ATOMIC_MOVE_GUARD_FLAG_INVALID")
    # Reject source flag coercion before creating a stage or replacing a DXF.
    require_dxf_overwrite_boolean(overwrite)
    # Check all physical-part evidence before any output path is created.
    rows = tuple(rows)
    if _wire_pull_saved_source is not None:
        from .cabinet_types.wire_pull_saved_export import _SavedProjectRows
        if (type(_wire_pull_saved_source) is not _SavedProjectRows
                or verify_all_staged is not True or part_only or quantity_group
                or durable_stage_commit is not None or _selected_owner_witness is not None
                or guard_during_atomic_move is not True
                or pre_commit_guard != _wire_pull_saved_source.assert_current):
            raise ValueError("WIRE_PULL_SAVED_EXPORT_SCOPE_REQUIRED")
        _wire_pull_saved_source.assert_rows(rows)
    # #3414: selected-only saved marking source before any stage is created.
    from .operator_manual_marking_batch import (
        _has_saved_manual_intent, witness_selected_manual_marking_rows,
    )
    if _selected_owner_witness is None:
        marking_witness = witness_selected_manual_marking_rows(
            (str(key), render) for key, _filename, render in rows
        )
    else:
        from .operator_persisted_marking_candidate import (
            _SingleSelectedOwnerMarkingWitness, _SelectedOwnerMarkingBatchWitness,
        )
        if (not isinstance(_selected_owner_witness, (_SingleSelectedOwnerMarkingWitness, _SelectedOwnerMarkingBatchWitness))
                or verify_all_staged is not True or part_only or quantity_group
                or durable_stage_commit is not None):
            raise ValueError("OWNER_MARKING_SINGLE_NORMAL_SCOPE_REQUIRED")
        marking_witness = _selected_owner_witness
        marking_witness.assert_verified_rows(rows)
        marking_witness.assert_current()
    _reject_unapproved_nfb_pad_ear_manufacturing(rows)
    for output_key, _, render_data in rows:
        # The private saved-source transaction has already re-resolved and
        # checked ALL four canonical rows. Detached previews still fail closed.
        if _wire_pull_saved_source is None:
            require_standard_cabinet_render_manufacturing(render_data)
        reject_unverified_receiving_nfb_tier_base(
            render_data, output_key=str(output_key),
        )
        metadata = getattr(render_data, "metadata", None)
        if (isinstance(metadata, Mapping)
                and metadata.get("receiving_base_plate_unconfigured") is True):
            raise ValueError(
                "RECEIVING_BASE_PLATE_PATTERN_REQUIRED_FOR_MANUFACTURING: "
                + str(output_key)
            )
    verified_nfb_parts = _validate_nfb_base_part_scope(
        rows, part_only=part_only, quantity_group=quantity_group,
    )
    if durable_stage_commit is not None and (
        not callable(durable_stage_commit) or not verify_all_staged
        or pre_commit_guard is None
    ):
        raise ValueError("WHD_DURABLE_COMMIT_REQUIRES_VERIFIED_STAGE_AND_GUARD")
    if pre_commit_guard is not None:
        if not callable(pre_commit_guard):
            raise TypeError("WHD_PRECOMMIT_SOURCE_GUARD_INVALID")
        pre_commit_guard()  # W-03 trusted snapshot before staging
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix='.whd-dxf-stage-', dir=str(root)))
    staged: dict[str, Path] = {}
    verified_byte_seals = {} if (_selected_owner_witness is not None or _wire_pull_saved_source is not None) else None
    try:
        filenames: set[str] = set()
        for output_key, filename, render_data in rows:
            if filename in filenames:
                raise ValueError(f'duplicate DXF filename in requested manufacturing batch: {filename}')
            filenames.add(filename)
            stage_path = stage_dir / filename
            save_part_render_data_dxf(render_data, stage_path, overwrite=True)
            metadata = getattr(render_data, "metadata", None)
            paired_door = (isinstance(metadata, Mapping)
                           and metadata.get("nfb_pair_roundtrip_required") is True
                           and metadata.get("nfb_trial_export_approved") is True)
            # Saved operator MARKING is manufacturing ink: mandatory staged
            # reopen even when the legacy public batch verify flag is off.
            if (verify_all_staged or str(output_key) in verified_nfb_parts
                    or paired_door or _has_saved_manual_intent(render_data)):
                from .manufacturing_verification import verify_saved_part_render_data_dxf
                if verified_byte_seals is not None:
                    # Anchor the bytes the independent reader is about to
                    # verify; never rehash potentially changed bytes as new proof.
                    verified_byte_seals[str(output_key)] = verified_dxf_content_digest(stage_path)
                verified = verify_saved_part_render_data_dxf(render_data, stage_path,
                    **({"verify_all_marking_circles": True} if _wire_pull_saved_source is not None else {}))
                if not verified.ok:
                    raise ValueError(
                        "NFB_PAIR_DOOR_STAGED_DXF_ROUNDTRIP_FAILED"
                        if paired_door else (
                            "WHD_STAGED_DXF_ROUNDTRIP_FAILED: " + str(output_key)
                            if verify_all_staged else "NFB_BASE_PART_STAGED_DXF_ROUNDTRIP_FAILED"
                        )
                    )
                if verified_byte_seals is not None:
                    _assert_verified_dxf_bytes(stage_path, verified_byte_seals[str(output_key)])
            staged[str(output_key)] = stage_path
        marking_witness.assert_current()
        if pre_commit_guard is not None:
            pre_commit_guard()  # fail closed after Save→Reload, before replace
        marking_witness.assert_current()
        if durable_stage_commit is not None:
            # Explicit private W-06 hook ONLY, after WHD owned Save->Reload
            # verification of ALL 1..20 staged physical DXFs. This path does
            # not use the in-process-only commit/rollback owner.
            return durable_stage_commit(dict(staged), root)
        outputs = _atomic_commit_staged_dxfs(
            staged, root, overwrite=overwrite,
            **({"verified_byte_seals": verified_byte_seals} if verified_byte_seals is not None else {}),
            pre_commit_guard=(
                (lambda: (marking_witness.assert_current(),
                          pre_commit_guard() if guard_during_atomic_move
                          and pre_commit_guard is not None else None))
                if marking_witness.selected else (
                    pre_commit_guard if guard_during_atomic_move else None
                )
            ),
        )
        if _verified_byte_seals_sink is not None:
            _verified_byte_seals_sink(tuple((staged[key].name, value) for key, value in verified_byte_seals.items()))
        return outputs
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def save_verified_final_scene_batch_dxf(
    parts,
    output_dir,
    *,
    save_part_render_data_dxf,
    pre_commit_guard,
    overwrite: bool = False,
    durable_stage_commit=None,
) -> dict[str, str]:
    """Internal W-04 real FinalScene batch: stage, independently reload, commit.

    W-06 must own the trusted job/immutable request and output-path lock.
    No public CADSplit CLI/export capability is enabled by this entry.
    """
    if not callable(pre_commit_guard):
        raise ValueError("WHD_PRECOMMIT_GUARD_REQUIRED")
    records = tuple(parts)
    if not 1 <= len(records) <= 20:
        raise ValueError("WHD_VERIFIED_BATCH_SIZE_INVALID")
    rows = []
    identities = set()
    for physical_id, render_data in records:
        if (not isinstance(physical_id, str) or
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", physical_id) is None or
                physical_id.casefold() in identities or
                physical_id.split(".", 1)[0].casefold() in {"con", "prn", "aux", "nul"} or
                re.fullmatch(r"(com|lpt)[1-9]", physical_id.split(".", 1)[0], re.IGNORECASE) is not None or
                render_data is None or getattr(render_data, "scene", None) is None):
            raise ValueError("WHD_VERIFIED_PHYSICAL_PART_INVALID")
        identities.add(physical_id.casefold())
        rows.append((physical_id, f"{physical_id}.dxf", render_data))
    return _save_resolved_rows_atomic(
        rows, output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        overwrite=overwrite, verify_all_staged=True,
        pre_commit_guard=pre_commit_guard,
        durable_stage_commit=durable_stage_commit,
    )


def save_resolved_manufacturing_geometry_dxf(
    resolved_geometry,
    output_dir,
    *,
    save_part_render_data_dxf,
    box_body_physical_piece_roles,
    overwrite: bool = False,
    instance_namespace: str | None = None,
    part_only: bool = False,
) -> dict[str, str]:
    rows = []
    for part_id, render_data in resolved_physical_render_parts(resolved_geometry):
        filename = resolved_physical_dxf_filename(
            part_id,
            box_body_physical_piece_roles=box_body_physical_piece_roles,
            instance_namespace=instance_namespace,
        )
        rows.append((part_id, filename, render_data))
    return _save_resolved_rows_atomic(
        rows,
        output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        overwrite=overwrite,
        part_only=part_only,
    )


def save_resolved_manufacturing_geometry_batch_dxf(
    instances,
    output_dir,
    *,
    save_part_render_data_dxf,
    box_body_physical_piece_roles,
    overwrite: bool = False,
    part_only: bool = False,
    verify_all_staged: bool = False,
    pre_commit_guard=None,
    geometry_only_verification: bool = False,
) -> dict[str, str]:
    """Atomically export canonical DXF; geometry-only verification is not source certification."""
    if type(geometry_only_verification) is not bool:
        raise TypeError("geometry_only_verification must be bool")
    if geometry_only_verification and not verify_all_staged:
        raise ValueError("WHD_GEOMETRY_ONLY_REQUIRES_STAGED_VERIFICATION")
    if verify_all_staged and not geometry_only_verification and not callable(pre_commit_guard):
        raise ValueError("WHD_PRECOMMIT_GUARD_REQUIRED")
    rows = []
    seen_namespaces: set[str] = set()
    for instance_namespace, resolved_geometry in tuple(instances or ()):
        namespace = safe_dxf_instance_namespace(instance_namespace)
        if namespace in seen_namespaces:
            raise ValueError(f'duplicate manufacturing instance namespace: {namespace}')
        seen_namespaces.add(namespace)
        for part_id, render_data in resolved_physical_render_parts(resolved_geometry):
            filename = resolved_physical_dxf_filename(
                part_id,
                box_body_physical_piece_roles=box_body_physical_piece_roles,
                instance_namespace=namespace,
            )
            rows.append((f'{namespace}:{part_id}', filename, render_data))
    if verify_all_staged and not 1 <= len(rows) <= 20:
        raise ValueError("WHD_VERIFIED_BATCH_SIZE_INVALID")
    return _save_resolved_rows_atomic(
        rows,
        output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        overwrite=overwrite,
        part_only=part_only,
        verify_all_staged=verify_all_staged,
        pre_commit_guard=pre_commit_guard,
    )


def resolved_manufacturing_nc_capability() -> dict[str, object]:
    return {
        'available': False,
        'reason': 'production NC sink is not implemented at the ResolvedManufacturingGeometry boundary',
        'canonical_input': 'ResolvedManufacturingGeometry',
    }



def save_quantity_manufacturing_groups_dxf(
    groups, output_dir, *, save_part_render_data_dxf, verify_part_dxf, overwrite=False,
    render_data_transform=None, part_only: bool = False,
):
    """Serialize one sheet per validated group through the existing atomic sink.

    PART_ONLY remains explicitly opt-in: the base's genuine source/FinalScene
    evidence is still checked by the existing _validate_nfb_base_part_scope.
    It does NOT release full NFB MFG-2 or PAD/EAR assembly.
    """
    if type(part_only) is not bool:
        raise TypeError("CHECK/Q part_only must be an explicit boolean")
    rows = []
    keys = set()
    filenames = set()
    for group in tuple(groups):
        key = str(group.key)
        if not re.fullmatch(r"[0-9a-f]{64}", key) or key in keys:
            raise ValueError("invalid/duplicate manufacturing group key")
        keys.add(key)
        filename = group.filename
        if filename != f"part_{key}.dxf" or filename in filenames:
            raise ValueError("invalid/duplicate manufacturing group filename")
        filenames.add(filename)
        if isinstance(group.quantity, bool) or not isinstance(group.quantity, int) or group.quantity < 1:
            raise ValueError("manufacturing group quantity must be positive")
        render = group.render_data
        if part_only:
            # A PART_ONLY CHECK/Q group key must be derived from the same
            # current physical scene/material/parameters as its DXF. Group
            # names cannot stand in for a signed manufacturing equivalence.
            from hashlib import sha256
            from .manufacturing_equivalence import manufacturing_equivalence_payload
            observed = sha256(
                manufacturing_equivalence_payload(render, group.parameters).encode('utf-8')
            ).hexdigest()
            if observed != key:
                raise ValueError('NFB_PART_ONLY_CHECK_GROUP_GEOMETRY_KEY_MISMATCH')
        if render_data_transform is not None:
            render = render_data_transform(group)
        from .drawing_annotation_layout import annotate_quantity_render_data
        render = annotate_quantity_render_data(render, group.quantity)
        rows.append((key, filename, render))
    if not rows:
        raise ValueError("at least one manufacturing group is required")
    def save_verified(render, path, *, overwrite):
        saved = save_part_render_data_dxf(render, path, overwrite=overwrite)
        result = verify_part_dxf(render, saved)
        if not result.ok:
            raise ValueError(f"staged manufacturing DXF verification failed: {result.issues}")
        from .dxf_serialization import verify_quantity_check_dxf
        verify_quantity_check_dxf(render.scene, saved)
        return saved

    return _save_resolved_rows_atomic(
        rows, output_dir, save_part_render_data_dxf=save_verified,
        overwrite=overwrite, part_only=part_only,
        quantity_group=part_only,
    )
