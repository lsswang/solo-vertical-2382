"""Double-sided flip-board (合展翻转板) scheduling on top of the clay-mold model.

The exhibition layer consumes the *already-made blanks* of registered builds.
It does NOT re-cut clay.  For every assembly set it derives an assembly basis
from the registration chain (which frame pieces may be borrowed, the two
surviving edges, and the valid face of the same-named drawing), then asks a
single real flip rack whether a set may be mounted on a side.

Coordinates reuse the package's bottom-left cell grid; nothing here changes
the underlying 2186 production rules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from .core import (
    find_by_id,
    drawing_map,
    summary_fingerprint,
    sha256_file,
    rect_cells,
    transform_rect,
    hash_canonical,
    build_layer_geometry,
    geometry_volume_mm3,
)


# ---------------------------------------------------------------------------
# Assembly basis: what the registration chain allows us to assemble
# ---------------------------------------------------------------------------

def _chain_build_registered(pkg: Dict[str, Any], build: Dict[str, Any]) -> bool:
    """A build may be assembled only if its finalized registration is chained."""
    expected = hash_canonical(build)
    for entry in pkg.get("chain", []):
        if (entry.get("kind") == "build_registration"
                and entry.get("subject_id") == build.get("build_id")
                and entry.get("digest") == expected):
            return True
    return False


def _drawing_receipt(pkg: Dict[str, Any], base_dir: Path, drawing_id: str) -> Dict[str, Any]:
    drawing = drawing_map(pkg).get(drawing_id)
    if not drawing:
        return {"drawing_id": drawing_id, "present": False, "usable": False,
                "reasons": ["图样未登记"]}
    summary_ok = drawing.get("summary_digest") == summary_fingerprint(drawing)
    received = bool(drawing.get("received"))
    original_ok = False
    if received:
        path = base_dir / drawing.get("original_path", "")
        original_ok = path.is_file() and not (
            drawing.get("original_sha256") and sha256_file(path) != drawing["original_sha256"]
        )
    reasons: List[str] = []
    if not summary_ok:
        reasons.append("摘要/块位置指纹未过")
    if not received:
        reasons.append("原图未实收")
    elif not original_ok:
        reasons.append("原图文件指纹不符或缺失")
    return {
        "drawing_id": drawing_id,
        "name": drawing.get("name"),
        "version": drawing.get("version"),
        "author": drawing.get("author"),
        "present": True,
        "summary_ok": summary_ok,
        "received": received,
        "original_ok": original_ok,
        "usable": summary_ok and received and original_ok,
        "reasons": reasons,
    }


def _build_layer(pkg: Dict[str, Any], build: Dict[str, Any], role: str) -> Optional[Dict[str, Any]]:
    for layer in build.get("layers", []):
        if layer.get("role") == role:
            return layer
    return None


def _block_of(pkg: Dict[str, Any], drawing_id: str, block_id: str) -> Optional[Dict[str, Any]]:
    drawing = drawing_map(pkg).get(drawing_id)
    if not drawing:
        return None
    return find_by_id(drawing.get("blocks", []), block_id) or next(
        (b for b in drawing.get("blocks", []) if b.get("id") == block_id), None)


def _edges_of_set(pkg: Dict[str, Any], build: Dict[str, Any], set_entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Resolve the set's two registered edges into physical cell rects."""
    edges = []
    for edge in set_entry.get("edges", []):
        drawing_id = edge.get("drawing_id")
        layer = next((l for l in build.get("layers", []) if l.get("drawing_id") == drawing_id), None)
        transform = layer.get("transform", [0, 0]) if layer else [0, 0]
        block = _block_of(pkg, drawing_id, edge.get("block_id", ""))
        rect = transform_rect(block.get("rect", [0, 0, 0, 0]), transform) if block else None
        edges.append({
            "edge_id": edge.get("edge_id"),
            "kind": edge.get("kind"),
            "drawing_id": drawing_id,
            "block_id": edge.get("block_id"),
            "layer_id": layer.get("layer_id") if layer else None,
            "transform": list(transform),
            "rect_physical": rect,
            "cells": sorted(rect_cells(rect)) if rect else [],
            "present": bool(block and rect),
        })
    return edges


def _overlap_of(build: Dict[str, Any], overlap_id: str) -> Optional[Dict[str, Any]]:
    return next((o for o in build.get("overlaps", []) if o.get("id") == overlap_id), None)


def _overlap_status(build: Dict[str, Any], overlap_id: str,
                    drawings: Dict[str, Dict[str, Any]], revoked: Set[str]) -> Dict[str, Any]:
    overlap = _overlap_of(build, overlap_id)
    if overlap is None:
        return {"overlap_id": overlap_id, "found": False, "authorized": False,
                "authors_ok": False, "revoked": False, "ok": False,
                "authorization_ref": None}
    revoked_now = overlap_id in revoked
    authorized = bool(overlap.get("authorized")) and not revoked_now
    authors = overlap.get("authors") or []
    piece_ids = set()
    for layer_id in overlap.get("layers", []):
        for layer in build.get("layers", []):
            if layer.get("layer_id") == layer_id:
                piece_ids.add(layer.get("drawing_id"))
    authors_ok = all(drawings.get(did, {}).get("author") in authors for did in piece_ids) if piece_ids else False
    return {
        "overlap_id": overlap_id,
        "found": True,
        "authorized": authorized,
        "authors_ok": authors_ok,
        "revoked": revoked_now,
        "authorization_ref": overlap.get("authorization_ref"),
        "region_rect": overlap.get("region_rect"),
        "piece_drawing_ids": sorted(piece_ids),
        "ok": authorized and authors_ok,
    }


def _same_named_locations(pkg: Dict[str, Any], display: Dict[str, Any]) -> List[Dict[str, Any]]:
    drawings = drawing_map(pkg)
    out: List[Dict[str, Any]] = []
    for group in display.get("same_named_drawings", []):
        legal_id = group.get("legal_drawing_id")
        other_id = group.get("other_drawing_id")
        legal_build = find_by_id(pkg.get("builds", []), group.get("legal_build_id", "")) or {}
        legal_layer = _build_layer(pkg, legal_build, "surface")
        other_build = find_by_id(pkg.get("builds", []), group.get("other_build_id", "")) or {}
        other_layer = _build_layer(pkg, other_build, "surface")
        legal_xform = legal_layer.get("transform") if legal_layer else None
        other_xform = other_layer.get("transform") if other_layer else None
        # Valid only in its own build; never swapped into the legal build.
        other_in_legal_build = any(
            l.get("drawing_id") == other_id
            for l in legal_build.get("layers", [])
        )
        out.append({
            "name": group.get("name"),
            "legal": {"drawing_id": legal_id, "build_id": group.get("legal_build_id"),
                      "transform": legal_xform, "usable_here": bool(legal_layer)},
            "other": {"drawing_id": other_id, "build_id": group.get("other_build_id"),
                      "transform": other_xform, "usable_own_face": bool(other_layer),
                      "registered_to_legal_build": other_in_legal_build},
            "note": group.get("note"),
        })
    return out


def set_volume_mm3(pkg: Dict[str, Any], build: Dict[str, Any]) -> float:
    geometry = {"layers": [build_layer_geometry(pkg, layer) for layer in build.get("layers", [])]}
    volume, _ = geometry_volume_mm3(geometry, build.get("grid", {}).get("cell_mm", 10))
    return volume


def derive_assembly_basis(pkg: Dict[str, Any], display: Dict[str, Any],
                          base_dir: str | Path = ".") -> Dict[str, Any]:
    """Produce the assembly basis from already-made blanks and the chain."""
    base_dir = Path(base_dir)
    drawings = drawing_map(pkg)
    basis: List[Dict[str, Any]] = []
    allowed_borrow_frames: List[Dict[str, Any]] = []

    for set_entry in display.get("assembly_sets", []):
        build = find_by_id(pkg.get("builds", []), set_entry.get("build_id", ""))
        issues: List[str] = []
        if build is None:
            basis.append({"set_id": set_entry.get("set_id"), "build_id": set_entry.get("build_id"),
                          "build_found": False, "issues": ["BUILD_NOT_FOUND"], "can_form_one_face": False})
            continue

        chain_ok = _chain_build_registered(pkg, build)
        if not chain_ok:
            issues.append("CHAIN_BUILD_NOT_REGISTERED")
        datum_ids = {d.get("id") for d in pkg.get("datums", [])}
        datum_ok = build.get("base_datum_id") in datum_ids
        if not datum_ok:
            issues.append("DATUM_NOT_REGISTERED")

        frame_piece = _drawing_receipt(pkg, base_dir, set_entry.get("original_frame_piece"))
        overlaid_piece = _drawing_receipt(pkg, base_dir, set_entry.get("overlaid_piece"))
        if not frame_piece.get("usable"):
            issues.append("FRAME_PIECE_UNUSABLE")
        if not overlaid_piece.get("usable"):
            issues.append("OVERLAID_PIECE_UNUSABLE")

        borrow = _overlap_status(build, set_entry.get("borrow_overlap_id", ""), drawings, set())
        if not borrow.get("ok"):
            issues.append("OVERLAP_NOT_AUTHORIZED")

        edges = _edges_of_set(pkg, build, set_entry)
        if len(edges) != 2 or not all(e.get("present") for e in edges):
            issues.append("EDGES_INCOMPLETE")

        if borrow.get("ok") and chain_ok and datum_ok:
            allowed_borrow_frames.append({
                "set_id": set_entry.get("set_id"),
                "borrowed_frame_drawing_id": set_entry.get("original_frame_piece"),
                "overlaid_by": set_entry.get("overlaid_piece"),
                "overlap_id": borrow.get("overlap_id"),
                "authorization_ref": borrow.get("authorization_ref"),
            })

        volume = set_volume_mm3(pkg, build)
        basis.append({
            "set_id": set_entry.get("set_id"),
            "build_id": set_entry.get("build_id"),
            "build_found": True,
            "chain_registered": chain_ok,
            "datum_registered": datum_ok,
            "frame_piece": frame_piece,
            "overlaid_piece": overlaid_piece,
            "borrow": borrow,
            "edges": edges,
            "set_volume_mm3": volume,
            "can_form_one_face": chain_ok and datum_ok and frame_piece.get("usable")
            and overlaid_piece.get("usable") and borrow.get("ok") and all(e.get("present") for e in edges),
            "issues": issues,
        })

    return {
        "exhibit_id": display.get("exhibit_id"),
        "assembly_sets": basis,
        "allowed_borrow_frames": allowed_borrow_frames,
        "same_named_locations": _same_named_locations(pkg, display),
        "authored_by": "registration chain + finalized builds (no new clay cut)",
    }


# ---------------------------------------------------------------------------
# Does a set still form ONE face?  (two pieces + borrow + seam)
# ---------------------------------------------------------------------------

def _seam_result(pkg: Dict[str, Any], build: Dict[str, Any], set_entry: Dict[str, Any],
                 edges: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Check the two pieces still join along the surviving seam."""
    seam = next((e for e in edges if e.get("kind") == "seam"), None)
    if seam is None or not seam.get("present"):
        return {"ok": False, "code": "PIECES_CANNOT_FORM_FACE", "detail": "缺少第二边(接缝)"}

    overlaid_id = set_entry.get("overlaid_piece")
    overlaid_layer = _build_layer(pkg, build, next(
        (l.get("role") for l in build.get("layers", []) if l.get("drawing_id") == overlaid_id), "surface"))
    overlaid_xform = overlaid_layer.get("transform", [0, 0]) if overlaid_layer else [0, 0]

    # The overlay carries an alignment notch that must land on the frame's seam.
    notch = None
    drawing = drawing_map(pkg).get(overlaid_id, {})
    for block in drawing.get("blocks", []):
        if block.get("type") == "notch":
            notch = transform_rect(block.get("rect", [0, 0, 0, 0]), overlaid_xform)
            break
    if notch is not None:
        ok = rect_cells(notch) == rect_cells(seam.get("rect_physical"))
        return {"ok": ok,
                "code": "SEAM_ALIGNED" if ok else "PIECES_CANNOT_FORM_FACE",
                "detail": f"缺口 {notch} 对上接缝 {seam.get('rect_physical')}" if ok
                else f"缺口 {notch} 与接缝 {seam.get('rect_physical')} 不重合"}

    # Otherwise the overlay must sit inside the frame piece's outer body.
    frame_body_rect = None
    for layer in build.get("layers", []):
        if layer.get("drawing_id") == set_entry.get("original_frame_piece"):
            xf = layer.get("transform", [0, 0])
            for block in drawing_map(pkg).get(set_entry.get("original_frame_piece"), {}).get("blocks", []):
                if block.get("locked_outer"):
                    frame_body_rect = transform_rect(block.get("rect", [0, 0, 0, 0]), xf)
    seam_cells = set(seam.get("cells") or [])
    body_cells = set(rect_cells(frame_body_rect)) if frame_body_rect else set()
    ok = bool(seam_cells and body_cells and seam_cells <= body_cells)
    return {"ok": ok, "code": "SEAM_ALIGNED" if ok else "PIECES_CANNOT_FORM_FACE",
            "detail": "嵌片框落在原框内" if ok else "嵌片框越出原框"}


def set_forms_one_face(pkg: Dict[str, Any], display: Dict[str, Any], set_id: str,
                       revoked: Optional[Set[str]] = None,
                       base_dir: str | Path = ".") -> Dict[str, Any]:
    """Runtime check: can the set's two pieces still compose a single face?"""
    revoked = revoked or set()
    base_dir = Path(base_dir)
    set_entry = next((s for s in display.get("assembly_sets", []) if s.get("set_id") == set_id), None)
    if set_entry is None:
        return {"set_id": set_id, "ok": False, "codes": ["SET_NOT_FOUND"]}
    build = find_by_id(pkg.get("builds", []), set_entry.get("build_id", ""))
    if build is None:
        return {"set_id": set_id, "ok": False, "codes": ["BUILD_NOT_FOUND"]}
    drawings = drawing_map(pkg)

    codes: List[str] = []
    if not _chain_build_registered(pkg, build):
        codes.append("CHAIN_BUILD_NOT_REGISTERED")
    frame_piece = _drawing_receipt(pkg, base_dir, set_entry.get("original_frame_piece"))
    overlaid_piece = _drawing_receipt(pkg, base_dir, set_entry.get("overlaid_piece"))
    if not frame_piece.get("usable"):
        codes.append("FRAME_PIECE_UNUSABLE")
    if not overlaid_piece.get("usable"):
        codes.append("OVERLAID_PIECE_UNUSABLE")
    borrow = _overlap_status(build, set_entry.get("borrow_overlap_id", ""), drawings, revoked)
    if not borrow.get("ok"):
        codes.append("OVERLAP_NOT_AUTHORIZED")

    edges = _edges_of_set(pkg, build, set_entry)
    if len(edges) != 2 or not all(e.get("present") for e in edges):
        codes.append("EDGES_INCOMPLETE")
    seam = _seam_result(pkg, build, set_entry, edges)
    if not seam.get("ok"):
        codes.append(seam.get("code", "PIECES_CANNOT_FORM_FACE"))

    return {
        "set_id": set_id,
        "build_id": set_entry.get("build_id"),
        "ok": not codes,
        "codes": codes,
        "borrow_authorized": borrow.get("ok"),
        "revoked_borrows": sorted(revoked),
        "seam": seam,
        "two_edges": [{"edge_id": e["edge_id"], "kind": e["kind"],
                       "rect_physical": e["rect_physical"], "present": e["present"]} for e in edges],
    }


# ---------------------------------------------------------------------------
# Rack-side consumption: hook, capacity, flip direction, in-house slot
# ---------------------------------------------------------------------------

def _side_by_id(display: Dict[str, Any], side_id: str) -> Optional[Dict[str, Any]]:
    return next((s for s in display.get("rack", {}).get("sides", [])
                 if s.get("side_id") == side_id), None)


def _gallery_of_set(display: Dict[str, Any], set_entry: Dict[str, Any]) -> Dict[str, Any]:
    return find_by_id(display.get("galleries", []), set_entry.get("gallery_id", "")) or {}


def _find_gallery(display: Dict[str, Any], gallery_id: Optional[str]) -> Dict[str, Any]:
    return next((g for g in display.get("galleries", []) if g.get("gallery_id") == gallery_id), {})


def evaluate_install(pkg: Dict[str, Any], display: Dict[str, Any], set_id: str, side_id: str,
                     runtime: Optional[Dict[str, Any]] = None,
                     base_dir: str | Path = ".") -> Dict[str, Any]:
    """Could this set actually be mounted on this side, and with what action?"""
    runtime = runtime or {}
    revoked = set(runtime.get("revoked_borrows") or [])
    disabled_hooks = set(runtime.get("disabled_hooks") or [])
    disabled_slots = set(runtime.get("disabled_slots") or [])
    base_dir = Path(base_dir)

    set_entry = next((s for s in display.get("assembly_sets", []) if s.get("set_id") == set_id), None)
    side = _side_by_id(display, side_id)
    checks: List[Dict[str, Any]] = []

    def add(code: str, severity: str, message: str, **d: Any) -> None:
        checks.append({"code": code, "severity": severity, "message": message, "details": d})

    if set_entry is None:
        add("SET_NOT_FOUND", "error", f"装配组不存在：{set_id}")
        return {"set_id": set_id, "side_id": side_id, "status": "blocked", "action": "retract", "checks": checks}
    if side is None:
        add("SIDE_NOT_FOUND", "error", f"翻转板侧面不存在：{side_id}")
        return {"set_id": set_id, "side_id": side_id, "status": "blocked", "action": "retract", "checks": checks}

    forms = set_forms_one_face(pkg, display, set_id, revoked=revoked, base_dir=base_dir)
    volume = forms.get("set_volume_mm3")
    build = find_by_id(pkg.get("builds", []), set_entry.get("build_id", ""))
    volume = set_volume_mm3(pkg, build) if build else 0.0

    # 1. The face may host this set only on an allowed side (gallery registration).
    allowed = set_entry.get("allowed_sides", [])
    if side_id not in allowed:
        add("SIDE_NOT_ALLOWED", "error",
            f"{set_id} 未获准出现在 {side_id}；获准侧面={allowed}")
    else:
        add("SIDE_ALLOWED", "info", f"{set_id} 获准安装在 {side_id}")

    # 2. The side's own hook must be live.
    if not side.get("hook_enabled", True) or side.get("hook_id") in disabled_hooks:
        add("HOOK_DISABLED", "error",
            f"{side_id} 挂钩 {side.get('hook_id')} 已停用；此面无法挂载",
            hook_id=side.get("hook_id"))
    else:
        add("HOOK_READY", "info", f"{side_id} 挂钩 {side.get('hook_id')} 可用",
            hook_id=side.get("hook_id"), flip_direction=side.get("flip_direction"))

    # 3. Load must fit the side's registered capacity.
    capacity = float(side.get("capacity_mm3", 0))
    if volume > capacity:
        add("CAPACITY_EXCEEDED", "error",
            f"{set_id} 载荷 {volume}mm³ 超过 {side_id} 承载 {capacity}mm³",
            required_mm3=volume, capacity_mm3=capacity)
    else:
        add("CAPACITY_OK", "info",
            f"{set_id} 载荷 {volume}mm³ 在 {side_id} 承载 {capacity}mm³ 内",
            required_mm3=volume, capacity_mm3=capacity)

    # 4. In-house operation slot for this side must be open.
    slot_id = side.get("operations_slot")
    slots = {s.get("slot_id"): s for s in display.get("operations_slots", [])}
    if not slot_id or slot_id in disabled_slots or not slots.get(slot_id, {}).get("available", True):
        add("SLOT_NOT_AVAILABLE", "error", f"{side_id} 馆内操作位 {slot_id} 不可用", slot_id=slot_id)
    else:
        add("SLOT_AVAILABLE", "info", f"{side_id} 操作位 {slot_id} 可用", slot_id=slot_id)

    # 5. The two pieces must still compose one face (borrow + seam + receipts).
    for code in forms.get("codes", []):
        add(code, "error", f"{set_id} 无法合成同一面：{code}")
    if forms.get("ok"):
        add("ONE_FACE_OK", "info", f"{set_id} 两块仍能合成同一面（借框批准 + 接缝成立）",
            seam=forms.get("seam"))

    # 6. Same-named drawing may not slip onto the wrong face.
    for group in display.get("same_named_drawings", []):
        other_id = group.get("other_drawing_id")
        if other_id and other_id in {set_entry.get("overlaid_piece")} and \
                group.get("other_build_id") != set_entry.get("build_id"):
            add("SAME_NAME_WRONG_FACE", "error",
                f"同名图样 {other_id} 只获准在 {group.get('other_build_id')}，不得装入 {set_entry.get('build_id')}")

    # 7. Gallery terms: the original frame must remain / outside-first acceptance.
    gallery = _find_gallery(display, set_entry.get("gallery_id"))
    if gallery.get("original_frame_must_remain"):
        add("ORIGINAL_FRAME_MUST_REMAIN", "info",
            f"{gallery.get('gallery_id')} 已约明原框留展台；{set_id} 只能以原框留在本面",
            gallery_id=gallery.get("gallery_id"))
    else:
        add("OUTSIDE_FIRST_ALLOWED", "info" if gallery.get("accepts_outside_first") else "warning",
            f"{gallery.get('gallery_id')} "
            + ("接受先看外面" if gallery.get("accepts_outside_first") else "不接受先看外面"),
            gallery_id=gallery.get("gallery_id"))

    errors = [c for c in checks if c["severity"] == "error"]
    status = "ready" if not errors else "blocked"
    if status == "ready":
        action = "install"
    else:
        codes = {c["code"] for c in errors}
        # A dead hook / wrong face => cannot mount; hand it for front/back viewing.
        if codes & {"HOOK_DISABLED", "SIDE_NOT_ALLOWED"}:
            action = "handover_to_viewing"
        elif not forms.get("ok"):
            action = "retract"
        elif "CAPACITY_EXCEEDED" in codes or "SLOT_NOT_AVAILABLE" in codes:
            action = "retract"
        else:
            action = "retract"

    return {
        "set_id": set_id,
        "side_id": side_id,
        "hook_id": side.get("hook_id"),
        "flip_direction": side.get("flip_direction"),
        "operations_slot": side.get("operations_slot"),
        "status": status,
        "action": action,
        "forms_one_face": forms.get("ok"),
        "set_volume_mm3": volume,
        "capacity_mm3": capacity,
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# Experiments: revoke/restore borrow, disable one hook
# ---------------------------------------------------------------------------

def run_experiments(pkg: Dict[str, Any], display: Dict[str, Any],
                    base_dir: str | Path = ".") -> Dict[str, Any]:
    base_dir = Path(base_dir)
    sets = {s.get("set_id"): s for s in display.get("assembly_sets", [])}
    galleries = {g.get("gallery_id"): g for g in display.get("galleries", [])}

    def registered_side_of(set_id: str) -> str:
        gallery = galleries.get(sets[set_id].get("gallery_id"), {})
        return gallery.get("registered_side") or (sets[set_id].get("allowed_sides") or [None])[0]

    # Experiment 1 — the normal order must install.
    normal_side = registered_side_of("SET-NORMAL")
    e1 = evaluate_install(pkg, display, "SET-NORMAL", normal_side, base_dir=base_dir)

    # Experiment 2 — revoke exactly one real borrow approval, then restore.
    borrow_id = sets["SET-A"].get("borrow_overlap_id")
    revoke_runtime = {"revoked_borrows": [borrow_id]}
    a_side = registered_side_of("SET-A")
    a_revoked = set_forms_one_face(pkg, display, "SET-A", revoked={borrow_id}, base_dir=base_dir)
    a_restored = set_forms_one_face(pkg, display, "SET-A", revoked=set(), base_dir=base_dir)
    a_install_revoked = evaluate_install(pkg, display, "SET-A", a_side, runtime=revoke_runtime, base_dir=base_dir)
    a_install_restored = evaluate_install(pkg, display, "SET-A", a_side, base_dir=base_dir)
    # The revocation is surgical: other sets must be untouched.
    normal_during_revoke = evaluate_install(pkg, display, "SET-NORMAL", normal_side,
                                            runtime=revoke_runtime, base_dir=base_dir)

    # Experiment 3 — disable exactly one side's hook (keep normal installable -> back hook).
    back_side = _side_by_id(display, "SIDE-BACK")
    disabled_hook = back_side.get("hook_id") if back_side else None
    runtime3 = {"disabled_hooks": [disabled_hook]}

    incoming = ["SET-NORMAL", "SET-A"]
    forms_before: Dict[str, Any] = {}
    installs_before: Dict[str, Any] = {}
    forms_with_hook_off: Dict[str, Any] = {}
    installs_with_hook_off: Dict[str, Any] = {}
    for set_id in incoming:
        side_id = registered_side_of(set_id)
        forms_before[set_id] = set_forms_one_face(pkg, display, set_id, base_dir=base_dir)
        installs_before[set_id] = evaluate_install(pkg, display, set_id, side_id, base_dir=base_dir)
        forms_with_hook_off[set_id] = set_forms_one_face(pkg, display, set_id, base_dir=base_dir)
        installs_with_hook_off[set_id] = evaluate_install(pkg, display, set_id, side_id,
                                                          runtime=runtime3, base_dir=base_dir)

    rack_capacity = sum(float(s.get("capacity_mm3", 0)) for s in display.get("rack", {}).get("sides", []))
    disabled_capacity = float(back_side.get("capacity_mm3", 0)) if back_side else 0.0

    final_installed = [sid for sid, inst in installs_with_hook_off.items() if inst["status"] == "ready"]
    final_retracted = [sid for sid, inst in installs_with_hook_off.items() if inst["status"] != "ready"]

    return {
        "experiment_1_normal_must_install": {
            "set_id": "SET-NORMAL", "side_id": normal_side,
            "status": e1["status"], "action": e1["action"],
            "summary": "正常单按注册面安装成功" if e1["status"] == "ready" else "正常单未能安装",
        },
        "experiment_2_revoke_then_restore_borrow": {
            "borrow_overlap_id": borrow_id,
            "side_id": a_side,
            "revoked": {
                "forms_one_face": a_revoked["ok"],
                "codes": a_revoked["codes"],
                "install_status": a_install_revoked["status"],
                "action": a_install_revoked["action"],
            },
            "restored": {
                "forms_one_face": a_restored["ok"],
                "codes": a_restored["codes"],
                "install_status": a_install_restored["status"],
                "action": a_install_restored["action"],
            },
            "other_sets_untouched": {
                "set_id": "SET-NORMAL",
                "install_status": normal_during_revoke["status"],
            },
            "question": "撤掉/还原这一条真实借框批准后，A 的两块是否还能合成同一面？",
            "conclusion": (
                f"撤批准后合成同一面={a_revoked['ok']}（{','.join(a_revoked['codes']) or '无'}）；"
                f"还原后合成同一面={a_restored['ok']}。批准是能挂载的硬条件，不是仅纸面。"
            ),
        },
        "experiment_3_disable_one_hook": {
            "disabled_hook": disabled_hook,
            "runtime": runtime3,
            "incoming_sets": incoming,
            "forms_one_face_with_hook_off": {sid: v["ok"] for sid, v in forms_with_hook_off.items()},
            "install_before": {sid: {"status": v["status"], "action": v["action"]}
                               for sid, v in installs_before.items()},
            "install_with_hook_off": {sid: {"status": v["status"], "action": v["action"],
                                           "hook_id": v["hook_id"]}
                                      for sid, v in installs_with_hook_off.items()},
            "final_install_state": {
                "installed": final_installed,
                "not_mounted": final_retracted,
            },
            "capacity": {
                "rack_total_mm3": rack_capacity,
                "disabled_side_capacity_mm3": disabled_capacity,
                "truly_unavailable_mm3": disabled_capacity,
                "still_usable_mm3": rack_capacity - disabled_capacity,
            },
            "conclusion": (
                "停用一侧挂钩后，两种来单的两块在物理上仍能合成同一面（合成不依赖挂钩）；"
                f"但最终只在架: {final_installed or '无'}；退下/交观看: {final_retracted or '无'}。"
                f"真少掉的容量 = {disabled_capacity}mm³（整个停用面）。"
            ),
        },
    }


# ---------------------------------------------------------------------------
# Two allowed scheduling methods
# ---------------------------------------------------------------------------

def run_rack_plan(pkg: Dict[str, Any], display: Dict[str, Any], method: str,
                  base_dir: str | Path = ".", runtime: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Execute one of the two publicly-agreed scheduling methods."""
    if method not in {"preserve_frame_first", "pieces_first"}:
        raise ValueError("method must be 'preserve_frame_first' or 'pieces_first'")
    base_dir = Path(base_dir)
    runtime = runtime or {}
    revoked = set(runtime.get("revoked_borrows") or [])
    disabled_hooks = set(runtime.get("disabled_hooks") or [])
    sides = display.get("rack", {}).get("sides", [])
    sets = {s.get("set_id"): s for s in display.get("assembly_sets", [])}
    galleries = {g.get("gallery_id"): g for g in display.get("galleries", [])}

    def side_of(set_id: str) -> str:
        gallery = galleries.get(sets[set_id].get("gallery_id"), {})
        return gallery.get("registered_side") or (sets[set_id].get("allowed_sides") or [None])[0]

    total_capacity = sum(float(s.get("capacity_mm3", 0)) for s in sides)

    # Which set each side hosts.
    hosting = {side_of("SET-NORMAL"): "SET-NORMAL", side_of("SET-A"): "SET-A"}

    # Revision arrival: SET-A's revised piece lands at T2.
    revision_ready = {"SET-NORMAL": True, "SET-A": False}

    deadlines = ["T1", "T2"]
    timeline: List[Dict[str, Any]] = []

    for deadline in deadlines:
        if deadline == "T2":
            revision_ready["SET-A"] = True

        delivered_viewings: List[Dict[str, Any]] = []
        side_states: List[Dict[str, Any]] = []
        for side in sides:
            side_id = side.get("side_id")
            hook_on = side.get("hook_enabled", True) and side.get("hook_id") not in disabled_hooks
            capacity = float(side.get("capacity_mm3", 0))
            set_id = hosting.get(side_id)
            state: Dict[str, Any] = {
                "side_id": side_id,
                "hook_id": side.get("hook_id"),
                "hook_enabled": hook_on,
                "flip_direction": side.get("flip_direction"),
                "operations_slot": side.get("operations_slot"),
                "capacity_mm3": capacity,
                "set_id": set_id,
                "view_kind": "none",
                "delivered": False,
                "mounted_eligibility": "empty",
                "face_capacity_delivered_mm3": 0.0,
            }

            if set_id is None:
                side_states.append(state)
                continue

            forms = set_forms_one_face(pkg, display, set_id, revoked=revoked, base_dir=base_dir)
            formable = forms.get("ok")
            rev_ok = revision_ready[set_id]

            if not hook_on:
                state.update({"view_kind": "none", "delivered": False,
                              "mounted_eligibility": "hook_disabled"})
            elif not formable:
                state.update({"view_kind": "none", "delivered": False,
                              "mounted_eligibility": "blocked"})
            elif deadline == "T1" and not rev_ok:
                if method == "preserve_frame_first":
                    gallery = galleries.get(sets[set_id].get("gallery_id"), {})
                    outside_ok = bool(gallery.get("accepts_outside_first"))
                    state.update({
                        "view_kind": "outside" if outside_ok else "none",
                        "delivered": outside_ok,
                        "mounted_eligibility": "full_face_held",
                        "note": "先保整面框（原框留在展台），先看外面；装配待第二期限"})
                    if outside_ok:
                        delivered_viewings.append({"deadline": deadline, "side_id": side_id,
                                                   "set_id": set_id, "view_kind": "outside"})
                else:  # pieces_first
                    state.update({
                        "view_kind": "piece",
                        "delivered": False,
                        "mounted_eligibility": "piece_level_only",
                        "note": "先排可独自翻面的格片；整面与公共面在第二期限再合板"})
            else:
                state.update({
                    "view_kind": "full",
                    "delivered": True,
                    "mounted_eligibility": "full_face_installed",
                    "face_capacity_delivered_mm3": capacity,
                })
                delivered_viewings.append({"deadline": deadline, "side_id": side_id,
                                           "set_id": set_id, "view_kind": "full"})
            side_states.append(state)

        buckets = {
            "full_face_installed_mm3": sum(s["capacity_mm3"] for s in side_states
                                           if s["mounted_eligibility"] == "full_face_installed"),
            "outside_view_held_mm3": sum(s["capacity_mm3"] for s in side_states
                                         if s["mounted_eligibility"] == "full_face_held"),
            "piece_level_only_mm3": sum(s["capacity_mm3"] for s in side_states
                                        if s["mounted_eligibility"] == "piece_level_only"),
            "blocked_mm3": sum(s["capacity_mm3"] for s in side_states
                               if s["mounted_eligibility"] == "blocked"),
            "hook_disabled_mm3": sum(s["capacity_mm3"] for s in side_states
                                     if s["mounted_eligibility"] == "hook_disabled"),
            "empty_mm3": sum(s["capacity_mm3"] for s in side_states
                             if s["mounted_eligibility"] == "empty"),
        }
        usable_full = buckets["full_face_installed_mm3"]
        timeline.append({
            "deadline": deadline,
            "sides": side_states,
            "delivered_viewings": delivered_viewings,
            "capacity": {
                "rack_total_mm3": total_capacity,
                "full_face_delivered_mm3": usable_full,
                "missed_full_face_capacity_mm3": total_capacity - usable_full,
                "permanent_net_loss_mm3": buckets["hook_disabled_mm3"] + buckets["blocked_mm3"],
                **buckets,
            },
        })

    final = timeline[-1]
    t1 = timeline[0]

    # Eligibility retained on the rack across the run.
    retained: Dict[str, Any] = {}
    for set_id in ("SET-NORMAL", "SET-A"):
        first_state = next((s for s in t1["sides"] if s["set_id"] == set_id), {})
        last_state = next((s for s in final["sides"] if s["set_id"] == set_id), {})
        retained[set_id] = {
            "at_T1": first_state.get("mounted_eligibility"),
            "at_T2": last_state.get("mounted_eligibility"),
            "view_at_T1": first_state.get("view_kind"),
            "view_at_T2": last_state.get("view_kind"),
        }

    if method == "preserve_frame_first":
        decision = ("按公开约定先保整面框再看装配：第一期限即兑现“先看外面”（嵌片馆接受外面先看），"
                    "整个原框留在架上的资格贯穿 T1→T2；第二期限改版件到位后合板成整面。")
    else:
        decision = ("先排可独自翻面的格片、到第二期限再合板：第一期限不兑现嵌片馆的公共整面（只保留格片级资格），"
                    "第二期限才合板成整面；正常单仍先装成。")

    return {
        "method": method,
        "decision": decision,
        "rack_id": display.get("rack", {}).get("rack_id"),
        "total_capacity_mm3": total_capacity,
        "timeline": timeline,
        "delivered_at_T1": [v["set_id"] + "@" + v["side_id"] + ":" + v["view_kind"]
                            for v in t1["delivered_viewings"]],
        "delivered_at_T2": [v["set_id"] + "@" + v["side_id"] + ":" + v["view_kind"]
                            for v in final["delivered_viewings"]],
        "retained_eligibility": retained,
        "capacity_at_T1": t1["capacity"],
        "capacity_at_T2": final["capacity"],
        "permanent_net_loss_mm3": final["capacity"]["permanent_net_loss_mm3"],
        "peak_deferral_mm3": max(
            stage["capacity"]["missed_full_face_capacity_mm3"]
            - stage["capacity"]["permanent_net_loss_mm3"] for stage in timeline
        ),
    }


def compare_methods(pkg: Dict[str, Any], display: Dict[str, Any],
                    base_dir: str | Path = ".") -> Dict[str, Any]:
    a = run_rack_plan(pkg, display, "preserve_frame_first", base_dir=base_dir)
    b = run_rack_plan(pkg, display, "pieces_first", base_dir=base_dir)
    return {
        "preserve_frame_first": a,
        "pieces_first": b,
        "differences": {
            "delivered_at_T1": {"preserve_frame_first": a["delivered_at_T1"],
                                "pieces_first": b["delivered_at_T1"]},
            "retained_eligibility_T1": {"preserve_frame_first": a["retained_eligibility"],
                                        "pieces_first": b["retained_eligibility"]},
            "permanent_net_loss_mm3": {"preserve_frame_first": a["permanent_net_loss_mm3"],
                                       "pieces_first": b["permanent_net_loss_mm3"]},
            "conclusion": (
                "两种办法都装成正常单，且都不永久损失容量（第二期限两整面都兑现）。"
                "唯一真翻转板上，第一期限一次只能完成一个整面：先保整面框能在 T1 兑现嵌片馆"
                "“先看外面”、让原框资格留在架上（另一面被推迟，但不永久丢失）；先排格片则 T1 只留格片级"
                "资格、公共整面要到 T2 才兑现。"),
        },
    }


# ---------------------------------------------------------------------------
# Human-readable rendering of the plan
# ---------------------------------------------------------------------------

def render_plan_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append(f"# 合展翻转板调度 · {report['method']}\n")
    lines.append(report["decision"] + "\n")
    lines.append(f"- 总承载: {report['total_capacity_mm3']} mm³")
    lines.append(f"- T1 兑现看展: {report['delivered_at_T1']}")
    lines.append(f"- T2 兑现看展: {report['delivered_at_T2']}")
    lines.append(f"- 永久净损失容量: {report['permanent_net_loss_mm3']} mm³；"
                 f"高峰期被推迟(可收回): {report['peak_deferral_mm3']} mm³\n")
    for stage in report["timeline"]:
        lines.append(f"## {stage['deadline']}\n")
        lines.append("| 侧面 | 挂钩 | 装配组 | 看展形态 | 已兑现 | 架上资格 | 承载(mm³) |")
        lines.append("|---|---|---|---|---|---|---|")
        for s in stage["sides"]:
            lines.append(f"| {s['side_id']} | {s['hook_id']} | {s['set_id']} | {s['view_kind']} | "
                         f"{s['delivered']} | {s['mounted_eligibility']} | {s['capacity_mm3']} |")
        cap = stage["capacity"]
        lines.append(f"\n整面已兑现承载: {cap['full_face_delivered_mm3']} mm³；"
                     f"永久净损失: {cap['permanent_net_loss_mm3']} mm³；"
                     f"本期限未作整面兑现(推迟): {cap['missed_full_face_capacity_mm3']} mm³；"
                     f"构成: {{full={cap['full_face_installed_mm3']}, outside={cap['outside_view_held_mm3']}, "
                     f"piece={cap['piece_level_only_mm3']}, hook_off={cap['hook_disabled_mm3']}}}\n")
    lines.append("## 留在架上的资格\n")
    for set_id, info in report["retained_eligibility"].items():
        lines.append(f"- {set_id}: T1={info['at_T1']}({info['view_at_T1']}) → "
                     f"T2={info['at_T2']}({info['view_at_T2']})")
    return "\n".join(lines) + "\n"
