import glob
import math
import os
import struct
import numpy as np
import pyfqmr
from soulstruct.flver.core import FLVER

PMSH_MAGIC = 0x48534D50  # "PMSH"
PMSH_VERSION = 1

def pack_abgr(r: float, g: float, b: float) -> int:
    ri = max(0, min(255, int(r * 255.0)))
    gi = max(0, min(255, int(g * 255.0)))
    bi = max(0, min(255, int(b * 255.0)))
    return (0xFF << 24) | (bi << 16) | (gi << 8) | ri

def load_part(flv_path: str):
    flver = FLVER.from_path(flv_path)
    all_pos, all_nrm, all_faces = [], [], []
    voff = 0
    for mesh in flver.meshes:
        verts = mesh.vertices
        names = verts.dtype.names or ()
        pos = np.asarray(verts["position"], dtype=np.float64)
        if pos.ndim != 2 or pos.shape[1] < 3 or len(pos) == 0:
            continue
        pos = np.nan_to_num(pos[:, :3], nan=0.0, posinf=0.0, neginf=0.0)
        if "normal" in names:
            nrm = np.nan_to_num(np.asarray(verts["normal"], dtype=np.float64)[:, :3], nan=0.0, posinf=0.0, neginf=0.0)
        else:
            nrm = np.tile(np.array([[0.0, 1.0, 0.0]], dtype=np.float64), (len(pos), 1))
        faces = []
        for fs in mesh.face_sets:
            for a, b, c in fs.triangulate(True):
                if a != b and b != c and a != c and max(a, b, c) < len(pos):
                    faces.append((a + voff, b + voff, c + voff))
        if faces:
            all_pos.append(pos)
            all_nrm.append(nrm)
            all_faces.extend(faces)
            voff += len(pos)
    if not all_faces:
        return None
    return np.vstack(all_pos), np.vstack(all_nrm), np.asarray(all_faces, dtype=np.int32)

def bake_player(raw_dir: str, out_path: str, total_tris: int = 1800, target_height: float = 1.10):
    flvs = sorted(glob.glob(os.path.join(raw_dir, "**", "*.flv"), recursive=True))
    if not flvs:
        raise RuntimeError(f"No .flv files under {raw_dir}")

    parts = []
    for path in flvs:
        loaded = load_part(path)
        if loaded is not None:
            parts.append((os.path.basename(path).upper(), loaded))

    per_part = max(180, total_tris // len(parts))
    combined_v, combined_n = [], []
    for name, (verts, nrms, faces) in parts:
        if len(faces) > per_part:
            simp = pyfqmr.Simplify()
            simp.setMesh(verts, faces)
            simp.simplify_mesh(target_count=per_part, aggressiveness=5, preserve_border=False, verbose=0)
            sv, sf, _ = simp.getMesh()
            if len(sf) > 0:
                d2 = np.sum((sv[:, None, :] - verts[None, :, :]) ** 2, axis=2)
                nearest = np.argmin(d2, axis=1)
                tv, tn = sv[sf], nrms[nearest][sf]
            else:
                tv, tn = verts[faces[:per_part]], nrms[faces[:per_part]]
        else:
            tv, tn = verts[faces], nrms[faces]
        tint = (0.94, 0.80, 0.72) if name.startswith("FC_") else (0.76, 0.78, 0.84)
        combined_v.append(tv)
        combined_n.append((tn, tint))
        print(f"Loaded {name}: {len(tv)} tris")

    all_v = np.concatenate(combined_v, axis=0)
    pts = all_v.reshape(-1, 3)
    lo = pts.min(axis=0)
    hi = pts.max(axis=0)
    cx = 0.5 * (lo[0] + hi[0])
    cz = 0.5 * (lo[2] + hi[2])
    height = max(float(hi[1] - lo[1]), 0.001)
    scale = target_height / height

    sun = np.array([0.45, 0.72, 0.52], dtype=np.float64)
    sun /= np.linalg.norm(sun)

    vbuf = bytearray()
    vert_count = 0
    for tv, (tn, tint) in zip(combined_v, combined_n):
        for tri, n_tri in zip(tv, tn):
            for p, vn in zip(tri, n_tri):
                x = -float((p[0] - cx) * scale)
                y = float((p[1] - lo[1]) * scale)
                z = float((p[2] - cz) * scale)
                nlen = float(np.linalg.norm(vn))
                nu = np.array([-vn[0], vn[1], vn[2]]) / nlen if nlen > 1e-6 else np.array([0.0, 1.0, 0.0])
                ndotl = max(0.0, float(np.dot(nu, sun)))
                shade = 0.34 + 0.66 * ndotl
                col = pack_abgr(shade * tint[0], shade * tint[1], shade * tint[2])
                # Matches ColorVert layout: uint32_t color; float x, y, z;
                vbuf += struct.pack("<Ifff", col, x, y, z)
                vert_count += 1

    header = struct.pack("<IIII", PMSH_MAGIC, PMSH_VERSION, vert_count, 0)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(header)
        f.write(vbuf)
    print(f"Wrote {out_path}: {vert_count // 3} tris ({os.path.getsize(out_path)} bytes)")

if __name__ == "__main__":
    bake_player(r"C:\ds2_raw\player_f", r"C:\dev\ds2psp\assets\player_f.pmsh")
