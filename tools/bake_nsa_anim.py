import glob
import math
import os
import struct
import numpy as np
from soulstruct.flver.core import FLVER

def quat_from_tan_quarter(x: float, y: float, z: float) -> np.ndarray:
    # Morpheme AnimSourceNSA packs unit quaternions as (qx, qy, qz) / (1 + qw)
    r2 = x * x + y * y + z * z
    inv = 1.0 / (1.0 + r2)
    qx = 2.0 * x * inv
    qy = 2.0 * y * inv
    qz = 2.0 * z * inv
    qw = (1.0 - r2) * inv
    q = np.array([qx, qy, qz, qw], dtype=np.float64)
    n = float(np.linalg.norm(q))
    return q / n if n > 1e-8 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)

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

def quat_slerp(q0: np.ndarray, q1: np.ndarray, u: float) -> np.ndarray:
    dot = float(np.dot(q0, q1))
    if dot < 0.0:
        q1 = -q1
        dot = -dot
    if dot > 0.9995:
        q = q0 + u * (q1 - q0)
        return q / np.linalg.norm(q)
    th0 = math.acos(min(1.0, dot))
    s0 = math.sin((1.0 - u) * th0) / math.sin(th0)
    s1 = math.sin(u * th0) / math.sin(th0)
    q = s0 * q0 + s1 * q1
    return q / np.linalg.norm(q)

def read_nmb_rig_names(nmb_path: str, count: int = 58):
    d = open(nmb_path, "rb").read()
    cur = d.find(b"Pelvis")
    names = ["Root", "Trajectory", "Character"]
    while cur != -1 and len(names) < count:
        end = d.find(b"\x00", cur)
        if end == -1 or end - cur > 48:
            break
        s = d[cur:end].decode("ascii", errors="ignore")
        if s and all(32 <= ord(c) < 127 for c in s):
            if s not in names:
                names.append(s)
        cur = end + 1
        while cur < len(d) and d[cur] == 0:
            cur += 1
    return names[:count]

def decode_nsa_clip(nsa_path: str, rig_names: list[str], out_frames: int):
    d = open(nsa_path, "rb").read()
    num_bones = struct.unpack_from("<I", d, 48)[0]
    sec_off = struct.unpack_from("<Q", d, 16)[0]
    p_min = np.array(struct.unpack_from("<3f", d, 96), dtype=np.float64)
    p_rng = np.array(struct.unpack_from("<3f", d, 108), dtype=np.float64)
    n_const_pos, n_const_quat = struct.unpack_from("<II", d, 120)
    cpos_off, cquat_off = struct.unpack_from("<QQ", d, 128)
    s_frames, s_pos_ch, s_quat_ch = struct.unpack_from("<III", d, sec_off)
    s_frames = max(1, min(int(s_frames), 240))

    # Decode unchanging (constant) bone channels stored once per clip
    poses = [{nm: None for nm in rig_names} for _ in range(out_frames)]
    for i in range(min(n_const_pos, len(rig_names))):
        off = cpos_off + i * 6
        if off + 6 <= len(d):
            u = struct.unpack_from("<3H", d, off)
            t = p_min + (np.asarray(u, dtype=np.float64) / 65535.0) * p_rng
            for f in range(out_frames):
                poses[f][rig_names[i]] = [t, np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)]

    for i in range(min(n_const_quat, len(rig_names))):
        off = cquat_off + i * 6
        if off + 6 <= len(d):
            u = struct.unpack_from("<3H", d, off)
            v = (np.asarray(u, dtype=np.float64) / 32767.5) - 1.0
            q = quat_from_tan_quarter(float(v[0]), float(v[1]), float(v[2]))
            for f in range(out_frames):
                entry = poses[f].get(rig_names[i])
                if entry is None:
                    poses[f][rig_names[i]] = [None, q]
                else:
                    entry[1] = q

    # Decode sampled per-frame quaternion channels from the section payload
    data_off = sec_off + 64
    q_stride = max(1, int(s_quat_ch)) * 6
    avail_frames = max(1, min(s_frames, (len(d) - data_off) // max(q_stride, 1)))
    raw_quats = []
    for sf in range(avail_frames):
        row = []
        base = data_off + sf * q_stride
        for ch in range(min(int(s_quat_ch), len(rig_names))):
            off = base + ch * 6
            if off + 6 <= len(d):
                u = struct.unpack_from("<3H", d, off)
                v = (np.asarray(u, dtype=np.float64) / 32767.5) - 1.0
                row.append(quat_from_tan_quarter(float(v[0]), float(v[1]), float(v[2])))
            else:
                row.append(np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64))
        raw_quats.append(row)

    for f in range(out_frames):
        ft = (f / float(out_frames)) * max(0, avail_frames - 1)
        i0 = int(math.floor(ft))
        i1 = min(avail_frames - 1, i0 + 1)
        alpha = ft - i0
        for ch in range(len(raw_quats[0]) if raw_quats else 0):
            q = quat_slerp(raw_quats[i0][ch], raw_quats[i1][ch], alpha)
            nm = rig_names[min(len(rig_names) - 1, ch + 3)]
            entry = poses[f].get(nm)
            if entry is None:
                poses[f][nm] = [None, q]
            else:
                entry[1] = q
    return poses

def build_bind_world(rig_bones):
    world = [np.eye(4, dtype=np.float64) for _ in rig_bones]
    idx_map = {b.name: i for i, b in enumerate(rig_bones)}
    for i, b in enumerate(rig_bones):
        rx, ry, rz = [float(x) for x in b.rotate]
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        m = np.eye(4, dtype=np.float64)
        rot = (
            np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
            @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
            @ np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
        )
        m[:3, :3] = rot
        m[:3, 3] = np.asarray(b.translate, dtype=np.float64)
        p = idx_map.get(b.parent_bone.name, -1) if b.parent_bone else -1
        world[i] = world[p] @ m if p >= 0 else m
    return world

def main():
    pmsh_path = r"C:\dev\ds2psp\assets\player_f.pmsh"
    raw = open(pmsh_path, "rb").read()
    magic, ver, vcnt, _ = struct.unpack_from("<IIII", raw, 0)
    assert magic == 0x48534D50 and ver == 2
    pmsh_pos = np.array(
        [struct.unpack_from("<fff", raw, 16 + i * 24 + 12) for i in range(vcnt)],
        dtype=np.float64,
    )

    rig = FLVER.from_path(r"C:\ds2_raw\anim\c0001-bnd\c0001.flv")
    rig_bones = rig.bones
    rig_idx = {b.name: i for i, b in enumerate(rig_bones)}
    bind_world = build_bind_world(rig_bones)
    inv_bind = [np.linalg.inv(m) for m in bind_world]

    # Collect 4-bone skin weights from the unpacked female armor/body FLVER parts
    src_pts, src_bi, src_bw = [], [], []
    for fp in sorted(glob.glob(r"C:\ds2_raw\player_f\**\*.flv", recursive=True)):
        if "hd_" in os.path.basename(fp).lower():
            continue
        flv = FLVER.from_path(fp)
        remap = [rig_idx.get(b.name, 0) for b in flv.bones]
        for mesh in flv.meshes:
            verts = mesh.vertices
            if len(verts) == 0:
                continue
            pos = np.asarray(verts["position"], dtype=np.float64)[:, :3]
            bi = np.asarray(verts["bone_indices"], dtype=np.int32)
            bw = np.asarray(verts["bone_weights"], dtype=np.float64)
            for k in range(len(pos)):
                ids = [remap[int(x)] if 0 <= int(x) < len(remap) else 0 for x in bi[k][:4]]
                ws = bw[k][:4].copy()
                s = float(ws.sum())
                ws = ws / s if s > 1e-6 else np.array([1.0, 0.0, 0.0, 0.0])
                src_pts.append(pos[k])
                src_bi.append(ids)
                src_bw.append(ws)

    src_pts = np.asarray(src_pts, dtype=np.float64)
    src_bi = np.asarray(src_bi, dtype=np.int32)
    src_bw = np.asarray(src_bw, dtype=np.float64)

    p_lo, p_hi = pmsh_pos.min(0), pmsh_pos.max(0)
    s_lo, s_hi = src_pts.min(0), src_pts.max(0)
    p_norm = (pmsh_pos - p_lo) / np.maximum(p_hi - p_lo, 1e-5)
    s_norm = (src_pts - s_lo) / np.maximum(s_hi - s_lo, 1e-5)

    v_bi = np.zeros((vcnt, 4), dtype=np.int32)
    v_bw = np.zeros((vcnt, 4), dtype=np.float64)
    for i in range(0, vcnt, 512):
        chunk = p_norm[i:i + 512]
        d2 = np.sum((chunk[:, None, :] - s_norm[None, :, :]) ** 2, axis=2)
        nn = np.argmin(d2, axis=1)
        v_bi[i:i + 512] = src_bi[nn]
        v_bw[i:i + 512] = src_bw[nn]

    nsa_dir = r"C:\ds2_raw\anim\c0001-anibnd-dcx-wanibnd"
    rig_names = read_nmb_rig_names(os.path.join(nsa_dir, "c0001.nmb"), 58)
    clips = (
        decode_nsa_clip(os.path.join(nsa_dir, "a00_00_5000_Idle_Female_untit_dc20b4b2.nsa"), rig_names, 4)
        + decode_nsa_clip(os.path.join(nsa_dir, "a00_01_0010_WalkStay_untitled_d60029d7.nsa"), rig_names, 8)
        + decode_nsa_clip(os.path.join(nsa_dir, "a20_01_0010_FistAttack1HandLi_12296213.nsa"), rig_names, 4)
    )

    hom = np.ones((vcnt, 4), dtype=np.float64)
    hom[:, :3] = pmsh_pos

    frames = []
    for pose in clips:
        anim_world = [m.copy() for m in bind_world]
        for i, b in enumerate(rig_bones):
            entry = pose.get(b.name)
            p = rig_idx.get(b.parent_bone.name, -1) if b.parent_bone else -1
            if entry is not None and entry[1] is not None:
                t = entry[0] if entry[0] is not None else np.asarray(b.translate, dtype=np.float64)
                local = mat4_from_trs(t, entry[1])
                anim_world[i] = anim_world[p] @ local if p >= 0 else local
            elif p >= 0:
                anim_world[i] = anim_world[p] @ (inv_bind[p] @ bind_world[i])

        skin = [anim_world[i] @ inv_bind[i] for i in range(len(rig_bones))]
        out = np.zeros((vcnt, 3), dtype=np.float32)
        for vi in range(vcnt):
            acc = np.zeros(3, dtype=np.float64)
            pt = hom[vi]
            for k in range(4):
                w = v_bw[vi, k]
                if w > 1e-5:
                    acc += w * (skin[int(v_bi[vi, k])] @ pt)[:3]
