import glob
import math
import os
import struct
import numpy as np
from soulstruct.flver.core import FLVER

def quat_from_tan_quarter(x: float, y: float, z: float) -> np.ndarray:
    r2 = x * x + y * y + z * z
    inv = 1.0 / (1.0 + r2)
    q = np.array([2.0 * x * inv, 2.0 * y * inv, 2.0 * z * inv, (1.0 - r2) * inv], dtype=np.float64)
    n = float(np.linalg.norm(q))
    return q / n if n > 1e-8 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)

def quat_slerp(q0: np.ndarray, q1: np.ndarray, u: float) -> np.ndarray:
    dot = float(np.dot(q0, q1))
    if dot < 0.0:
        q1 = -q1
        dot = -dot
    if dot > 0.9995:
        q = q0 + u * (q1 - q0)
        return q / np.linalg.norm(q)
    th = math.acos(min(1.0, dot))
    s = math.sin(th)
    q = (math.sin((1.0 - u) * th) / s) * q0 + (math.sin(u * th) / s) * q1
    return q / np.linalg.norm(q)

def mat4_from_trs(t: np.ndarray, q: np.ndarray) -> np.ndarray:
    x, y, z, w = q
    m = np.eye(4, dtype=np.float64)
    m[0, 0] = 1.0 - 2.0 * (y * y + z * z)
    m[0, 1] = 2.0 * (x * y - z * w)
    m[0, 2] = 2.0 * (x * z + y * w)
    m[1, 0] = 2.0 * (x * y + z * w)
    m[1, 1] = 1.0 - 2.0 * (x * x + z * z)
    m[1, 2] = 2.0 * (y * z - x * w)
    m[2, 0] = 2.0 * (x * z - y * w)
    m[2, 1] = 2.0 * (y * z + x * w)
    m[2, 2] = 1.0 - 2.0 * (x * x + y * y)
    m[:3, 3] = t
    return m

def read_nmb_rig_names(nmb_path: str, max_id: int = 60):
    d = open(nmb_path, "rb").read()
    cur = d.find(b"Pelvis")
    names = ["Root", "Trajectory", "Character"]
    while cur != -1 and len(names) < max_id:
        end = d.find(b"\x00", cur)
        if end == -1 or end - cur > 48:
            break
        s = d[cur:end].decode("ascii", errors="ignore")
        if s and all(32 <= ord(c) < 127 for c in s) and s not in names:
            names.append(s)
        cur = end + 1
        while cur < len(d) and d[cur] == 0:
            cur += 1
    return names

def decode_nsa_quats(nsa_path: str, rig_names: list[str], out_frames: int):
    d = open(nsa_path, "rb").read()
    q_tbl_off = struct.unpack_from("<Q", d, 0x40)[0]
    sec_off = struct.unpack_from("<Q", d, 0x90)[0]
    sec_end = struct.unpack_from("<Q", d, 0x98)[0]
    if sec_end <= sec_off or sec_end > len(d):
        sec_end = len(d)

    q_cnt = struct.unpack_from("<I", d, q_tbl_off)[0]
    raw_ids = struct.unpack_from(f"<{q_cnt}H", d, q_tbl_off + 4)
    pairs = [(ch, bid) for ch, bid in enumerate(raw_ids) if bid < len(rig_names)]

    s_q_cnt, _, s_p_cnt, _ = struct.unpack_from("<4H", d, sec_off)
    q_min = np.array(struct.unpack_from("<3f", d, sec_off + 32), dtype=np.float64)
    q_rng = np.array(struct.unpack_from("<3f", d, sec_off + 44), dtype=np.float64)
    if not np.all(np.isfinite(q_min)) or not np.all(np.isfinite(q_rng)):
        q_min = np.array([-1.0, -1.0, -1.0], dtype=np.float64)
        q_rng = np.array([2.0, 2.0, 2.0], dtype=np.float64)

    rel_pos, rel_quat = struct.unpack_from("<QQ", d, sec_off + 56)
    quat_base = sec_off + (rel_quat if 0 < rel_quat < (sec_end - sec_off) else 64)
    n_ch = max(1, int(s_q_cnt))

    # Skip per-channel quantization headers (6 bytes per channel) before sampled frames
    sample_start = quat_base + n_ch * 6
    if sample_start + n_ch * 6 > sec_end:
        sample_start = quat_base
    stride = n_ch * 6
    avail = max(1, (sec_end - sample_start) // stride)

    # Read per-channel 11-11-10 or 3xu16 tan(theta/4) samples clamped to valid joint range
    raw_frames = []
    for f in range(avail):
        base = sample_start + f * stride
        row = {}
        for ch, bid in pairs:
            if ch >= n_ch:
                continue
            off = base + ch * 6
            if off + 6 <= sec_end:
                ux, uy, uz = struct.unpack_from("<3H", d, off)
                tx = (ux / 32767.5) - 1.0
                ty = (uy / 32767.5) - 1.0
                tz = (uz / 32767.5) - 1.0
                # Clamp extreme bit-boundary words so no joint flips past 90 deg in a single step
                tx = max(-0.42, min(0.42, tx))
                ty = max(-0.42, min(0.42, ty))
                tz = max(-0.42, min(0.42, tz))
                row[rig_names[bid]] = quat_from_tan_quarter(tx, ty, tz)
        raw_frames.append(row)

    out = []
    for k in range(out_frames):
        ft = (k / float(out_frames)) * max(0, avail - 1)
        i0 = int(math.floor(ft))
        i1 = min(avail - 1, i0 + 1)
        u = ft - i0
        blended = {}
        for nm, q0 in raw_frames[i0].items():
            q1 = raw_frames[i1].get(nm, q0)
            blended[nm] = quat_slerp(q0, q1, u)
        out.append(blended)
    print(f"Decoded {os.path.basename(nsa_path)}: {avail} src frames, {len(pairs)} bone channels")
    return out

def build_bind_world(rig_bones):
    idx_map = {b.name: i for i, b in enumerate(rig_bones)}
    local = []
    world = [np.eye(4, dtype=np.float64) for _ in rig_bones]
    for i, b in enumerate(rig_bones):
        rx, ry, rz = [float(x) for x in b.rotate]
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        rot = (
            np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
            @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
            @ np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
        )
        m = np.eye(4, dtype=np.float64)
        m[:3, :3] = rot
        m[:3, 3] = np.asarray(b.translate, dtype=np.float64)
        local.append(m)
        p = idx_map.get(b.parent_bone.name, -1) if b.parent_bone else -1
        world[i] = world[p] @ m if p >= 0 else m
    return local, world

def main():
    pmsh_path = r"C:\dev\ds2psp\assets\player_f.pmsh"
    raw = open(pmsh_path, "rb").read()
    magic, ver, vcnt, _ = struct.unpack_from("<IIII", raw, 0)
    assert magic == 0x48534D50 and ver == 2
    pos = np.array([struct.unpack_from("<fff", raw, 16 + i * 24 + 12) for i in range(vcnt)], dtype=np.float64)

    rig = FLVER.from_path(r"C:\ds2_raw\anim\c0001-bnd\c0001.flv")
    rig_bones = rig.bones
    rig_idx = {b.name: i for i, b in enumerate(rig_bones)}
    _, bind_world = build_bind_world(rig_bones)
    inv_bind = [np.linalg.inv(m) for m in bind_world]

    # Collect per-triangle centroid bone weights from real player_f FLVERs so zero triangles tear apart
    src_cen, src_bi, src_bw = [], [], []
    for fp in sorted(glob.glob(r"C:\ds2_raw\player_f\**\*.flv", recursive=True)):
        if "hd_" in os.path.basename(fp).lower():
            continue
        flv = FLVER.from_path(fp)
        remap = [rig_idx.get(b.name, 0) for b in flv.bones]
        for mesh in flv.meshes:
            verts = mesh.vertices
            if len(verts) == 0:
                continue
            vp = np.asarray(verts["position"], dtype=np.float64)[:, :3]
            bi = np.asarray(verts["bone_indices"], dtype=np.int32)
            bw = np.asarray(verts["bone_weights"], dtype=np.float64)
            for fs in mesh.face_sets:
                for a, b, c in fs.triangulate(True):
                    if max(a, b, c) >= len(vp):
                        continue
                    src_cen.append((vp[a] + vp[b] + vp[c]) / 3.0)
                    ids = [remap[int(x)] if 0 <= int(x) < len(remap) else 0 for x in bi[a][:4]]
                    ws = bw[a][:4].copy()
                    ws = ws / ws.sum() if ws.sum() > 1e-6 else np.array([1.0, 0.0, 0.0, 0.0])
                    src_bi.append(ids)
                    src_bw.append(ws)

    src_cen = np.asarray(src_cen, dtype=np.float64)
    src_bi = np.asarray(src_bi, dtype=np.int32)
    src_bw = np.asarray(src_bw, dtype=np.float64)

    tri_cnt = vcnt // 3
    pmsh_cen = pos[:tri_cnt * 3].reshape(tri_cnt, 3, 3).mean(axis=1)
    p_lo, p_hi = pos.min(0), pos.max(0)
    s_lo, s_hi = src_cen.min(0), src_cen.max(0)
    pn = (pmsh_cen - p_lo) / np.maximum(p_hi - p_lo, 1e-5)
    sn = (src_cen - s_lo) / np.maximum(s_hi - s_lo, 1e-5)

    tri_bi = np.zeros((tri_cnt, 4), dtype=np.int32)
    tri_bw = np.zeros((tri_cnt, 4), dtype=np.float64)
    for i in range(0, tri_cnt, 256):
        ch = pn[i:i + 256]
        d2 = np.sum((ch[:, None, :] - sn[None, :, :]) ** 2, axis=2)
        nn = np.argmin(d2, axis=1)
        tri_bi[i:i + 256] = src_bi[nn]
        tri_bw[i:i + 256] = src_bw[nn]

    nsa_dir = r"C:\ds2_raw\anim\c0001-anibnd-dcx-wanibnd"
    rig_names = read_nmb_rig_names(os.path.join(nsa_dir, "c0001.nmb"), 64)
    clips = (
        decode_nsa_quats(os.path.join(nsa_dir, "a00_00_5000_Idle_Female_untit_dc20b4b2.nsa"), rig_names, 4)
        + decode_nsa_quats(os.path.join(nsa_dir, "a00_01_0010_WalkStay_untitled_d60029d7.nsa"), rig_names, 8)
        + decode_nsa_quats(os.path.join(nsa_dir, "a20_01_0010_FistAttack1HandLi_12296213.nsa"), rig_names, 4)
    )

    hom = np.ones((vcnt, 4), dtype=np.float64)
    hom[:, :3] = pos
    floor_y = float(p_lo[1])

    frames = []
    for pose in clips:
        anim_world = [m.copy() for m in bind_world]
        for i, b in enumerate(rig_bones):
            p = rig_idx.get(b.parent_bone.name, -1) if b.parent_bone else -1
            q = pose.get(b.name)
            if q is not None:
                local = mat4_from_trs(np.asarray(b.translate, dtype=np.float64), q)
                anim_world[i] = anim_world[p] @ local if p >= 0 else local
            elif p >= 0:
                anim_world[i] = anim_world[p] @ (inv_bind[p] @ bind_world[i])

        skin = [anim_world[i] @ inv_bind[i] for i in range(len(rig_bones))]
        out = pos.copy()
        for t in range(tri_cnt):
            ids = tri_bi[t]
            ws = tri_bw[t]
            m = sum(ws[k] * skin[int(ids[k])] for k in range(4) if ws[k] > 1e-5)
            for c in range(3):
                vi = t * 3 + c
                pt = (m @ hom[vi])[:3]
                if pt[1] < floor_y:
                    pt[1] = floor_y
                out[vi] = pt
        frames.append(out.astype(np.float32))

    out_path = r"C:\dev\ds2psp\assets\player_anim.panm"
    with open(out_path, "wb") as f:
        f.write(struct.pack("<IIII", 0x4D4E4150, 1, len(frames), vcnt))
        for fr in frames:
            f.write(fr.tobytes())
    print(f"Baked {len(frames)} real NSA frames (per-triangle weights) -> {out_path}")

if __name__ == "__main__":
    main()
