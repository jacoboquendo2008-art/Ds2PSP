import glob
import math
import os
import struct
import numpy as np
from soulstruct.flver.core import FLVER

def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)

def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)

def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)

def main():
    pmsh_path = r"C:\dev\ds2psp\assets\player_f.pmsh"
    raw = open(pmsh_path, "rb").read()
    magic, ver, vcnt, _ = struct.unpack_from("<IIII", raw, 0)
    assert magic == 0x48534D50 and ver == 2, f"Unexpected pmsh header: {magic:#x} v{ver}"
    pmsh_pos = np.array(
        [struct.unpack_from("<fff", raw, 16 + i * 24 + 12) for i in range(vcnt)],
        dtype=np.float64,
    )

    parts_root = r"C:\ds2_raw\player_f"
    flv_paths = sorted(
        p for p in glob.glob(os.path.join(parts_root, "**", "*.flv"), recursive=True)
        if "hd_" not in os.path.basename(p).lower()
    )
    src_pts, src_group = [], []
    for fp in flv_paths:
        flv = FLVER.from_path(fp)
        bnames = [b.name.lower() for b in flv.bones]
        for mesh in flv.meshes:
            verts = mesh.vertices
            if len(verts) == 0:
                continue
            pos = np.asarray(verts["position"], dtype=np.float64)[:, :3]
            bi = np.asarray(verts["bone_indices"], dtype=np.int32)
            bw = np.asarray(verts["bone_weights"], dtype=np.float64)
            dom = bi[np.arange(len(pos)), np.argmax(bw, axis=1)]
            for k in range(len(pos)):
                bidx = int(dom[k])
                nm = bnames[bidx] if 0 <= bidx < len(bnames) else ""
                if "l_thigh" in nm or "l_calf" in nm or "l_foot" in nm or "lcalf" in nm:
                    grp = 1
                elif "r_thigh" in nm or "r_calf" in nm or "r_foot" in nm or "rcalf" in nm:
                    grp = 2
                elif "l_upperarm" in nm or "l_forearm" in nm or "l_hand" in nm:
                    grp = 3
                elif "r_upperarm" in nm or "r_forearm" in nm or "r_hand" in nm:
                    grp = 4
                elif "spine" in nm or "neck" in nm or "head" in nm or "clav" in nm:
                    grp = 5
                else:
                    grp = 0
                src_pts.append(pos[k])
                src_group.append(grp)

    src_pts = np.asarray(src_pts, dtype=np.float64)
    src_group = np.asarray(src_group, dtype=np.int32)

    # Match each pmsh vertex to its closest FLVER rest vertex in normalized height/width space
    p_lo, p_hi = pmsh_pos.min(0), pmsh_pos.max(0)
    s_lo, s_hi = src_pts.min(0), src_pts.max(0)
    p_norm = (pmsh_pos - p_lo) / np.maximum(p_hi - p_lo, 1e-5)
    s_norm = (src_pts - s_lo) / np.maximum(s_hi - s_lo, 1e-5)

    groups = np.zeros(vcnt, dtype=np.int32)
    step = 512
    for i in range(0, vcnt, step):
        chunk = p_norm[i:i + step]
        d2 = np.sum((chunk[:, None, :] - s_norm[None, :, :]) ** 2, axis=2)
        groups[i:i + step] = src_group[np.argmin(d2, axis=1)]

    h = float(p_hi[1] - p_lo[1])
    hip_y = float(p_lo[1] + h * 0.50)
    sh_y = float(p_lo[1] + h * 0.80)
    cx = float(0.5 * (p_lo[0] + p_hi[0]))
    cz = float(0.5 * (p_lo[2] + p_hi[2]))

    def build_pose(leg_l, leg_r, arm_l, arm_r, swing_y, bob_y, torso_pitch):
        out = pmsh_pos.copy()
        for i in range(vcnt):
            g = int(groups[i])
            v = out[i].copy()
            if g == 1:
                piv = np.array([cx, hip_y, cz])
                v = piv + rot_x(leg_l) @ (v - piv)
            elif g == 2:
                piv = np.array([cx, hip_y, cz])
                v = piv + rot_x(leg_r) @ (v - piv)
            elif g == 3:
                piv = np.array([cx, sh_y, cz])
                v = piv + rot_x(arm_l) @ (v - piv)
            elif g == 4:
                piv = np.array([cx, sh_y, cz])
                v = piv + (rot_y(swing_y) @ rot_x(arm_r)) @ (v - piv)
            elif g == 5:
                piv = np.array([cx, hip_y, cz])
                v = piv + rot_x(torso_pitch) @ (v - piv)
            v[1] += bob_y
            out[i] = v
        return out.astype(np.float32)

    frames = []
    # 0..3: Idle (4 frames)
    for k in range(4):
        ph = 2.0 * math.pi * (k / 4.0)
        frames.append(build_pose(0.0, 0.0, 0.05 * math.sin(ph), -0.05 * math.sin(ph), 0.0, 0.008 * math.sin(ph), 0.015 * math.sin(ph)))
    # 4..11: Walk (8 frames)
    for k in range(8):
        ph = 2.0 * math.pi * (k / 8.0)
        sw = math.sin(ph)
        frames.append(build_pose(0.42 * sw, -0.42 * sw, -0.32 * sw, 0.32 * sw, 0.0, 0.022 * abs(sw), 0.05))
    # 12..15: Right-hand weapon swing (4 frames)
    swing_keys = [
        (-0.95, -0.65, 0.00, -0.04),
        (-0.35,  0.15, 0.01,  0.09),
        ( 0.55,  0.78, 0.00,  0.12),
        ( 0.15,  0.25, 0.00,  0.04),
    ]
    for ar, sy, by, tp in swing_keys:
        frames.append(build_pose(0.14, -0.14, -0.18, ar, sy, by, tp))

    out_path = r"C:\dev\ds2psp\assets\player_anim.panm"
    with open(out_path, "wb") as f:
        f.write(struct.pack("<IIII", 0x4D4E4150, 1, len(frames), vcnt))  # "PANM"
        for fr in frames:
            f.write(fr.tobytes())
    print(f"Wrote {out_path}: {len(frames)} frames x {vcnt} verts ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    main()
