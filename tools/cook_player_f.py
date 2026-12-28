import glob
import os
import struct
import numpy as np
import pyfqmr
from PIL import Image
from soulstruct.flver.core import FLVER

PMSH_MAGIC = 0x48534D50  # "PMSH"
PMSH_VERSION = 2

def pack_abgr(r: float, g: float, b: float) -> int:
    ri = max(0, min(255, int(r * 255.0)))
    gi = max(0, min(255, int(g * 255.0)))
    bi = max(0, min(255, int(b * 255.0)))
    return (0xFF << 24) | (bi << 16) | (gi << 8) | ri

def index_diffuse_dds(root: str):
    out = {}
    for p in glob.glob(os.path.join(root, "**", "*.dds"), recursive=True):
        low = os.path.basename(p).lower()
        if low.endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds")):
            continue
        out[os.path.splitext(low)[0]] = p
    return out

def pick_slot(flv_name: str) -> int:
    up = flv_name.upper()
    if up.startswith("BD_"):
        return 0
    if up.startswith("LG_"):
        return 1
    if up.startswith("AM_"):
        return 2
    return 3  # FC_ and HD_

def load_part(flv_path: str, dds_map: dict):
    flver = FLVER.from_path(flv_path)
    all_pos, all_nrm, all_uv, all_faces = [], [], [], []
    matched_dds = None
    voff = 0
    for mesh in flver.meshes:
        mat = getattr(mesh, "material", None)
        for tex in (getattr(mat, "textures", None) or []):
            tpath = str(getattr(tex, "path", "") or "")
            stem = os.path.splitext(os.path.basename(tpath.replace("\\", "/")))[0].lower()
            if stem in dds_map and matched_dds is None:
                matched_dds = dds_map[stem]
        verts = mesh.vertices
        names = verts.dtype.names or ()
        pos = np.nan_to_num(np.asarray(verts["position"], dtype=np.float64)[:, :3], nan=0.0)
        nrm = (
            np.nan_to_num(np.asarray(verts["normal"], dtype=np.float64)[:, :3], nan=0.0)
            if "normal" in names
            else np.tile(np.array([[0.0, 1.0, 0.0]]), (len(pos), 1))
        )
        uv = (
            np.nan_to_num(np.asarray(verts["uv_0"], dtype=np.float64)[:, :2], nan=0.0)
            if "uv_0" in names
            else np.zeros((len(pos), 2), dtype=np.float64)
        )
        faces = []
        for fs in mesh.face_sets:
            for a, b, c in fs.triangulate(True):
                if a != b and b != c and a != c and max(a, b, c) < len(pos):
                    faces.append((a + voff, b + voff, c + voff))
        if faces:
            all_pos.append(pos)
            all_nrm.append(nrm)
            all_uv.append(uv)
            all_faces.extend(faces)
            voff += len(pos)
    if not all_faces:
        return None
    return np.vstack(all_pos), np.vstack(all_nrm), np.vstack(all_uv), np.asarray(all_faces, dtype=np.int32), matched_dds

def bake_player(raw_dir: str, out_path: str, total_tris: int = 1800, target_height: float = 1.10, tex_size: int = 256):
    dds_map = index_diffuse_dds(raw_dir)
    flvs = sorted(glob.glob(os.path.join(raw_dir, "**", "*.flv"), recursive=True))
    parts = []
    for path in flvs:
        loaded = load_part(path, dds_map)
        if loaded is not None:
            parts.append((os.path.basename(path), loaded))

    tile = tex_size // 2
    atlas = Image.new("RGBA", (tex_size, tex_size), (195, 185, 175, 255))
    fallback = next(iter(dds_map.values()), None)
    slot_img = {}
    for name, (_, _, _, _, m_dds) in parts:
        sl = pick_slot(name)
        if sl not in slot_img and (m_dds or fallback):
            slot_img[sl] = m_dds or fallback
    for sl, ipath in slot_img.items():
        im = Image.open(ipath).convert("RGBA").resize((tile, tile), Image.Resampling.BILINEAR)
        atlas.paste(im, ((sl % 2) * tile, (sl // 2) * tile))

    per_part = max(180, total_tris // len(parts))
    baked = []
    for name, (verts, nrms, uvs, faces, _) in parts:
        if len(faces) > per_part:
            simp = pyfqmr.Simplify()
            simp.setMesh(verts, faces)
            simp.simplify_mesh(target_count=per_part, aggressiveness=5, preserve_border=False, verbose=0)
            sv, sf, _ = simp.getMesh()
            if len(sf) > 0:
                d2 = np.sum((sv[:, None, :] - verts[None, :, :]) ** 2, axis=2)
                nearest = np.argmin(d2, axis=1)
                tv, tn, tuv = sv[sf], nrms[nearest][sf], uvs[nearest][sf]
            else:
                tv, tn, tuv = verts[faces[:per_part]], nrms[faces[:per_part]], uvs[faces[:per_part]]
        else:
            tv, tn, tuv = verts[faces], nrms[faces], uvs[faces]
        baked.append((pick_slot(name), tv, tn, tuv))

    all_v = np.concatenate([b[1] for b in baked], axis=0)
    pts = all_v.reshape(-1, 3)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    cx, cz = 0.5 * (lo[0] + hi[0]), 0.5 * (lo[2] + hi[2])
    scale = target_height / max(float(hi[1] - lo[1]), 0.001)

    sun = np.array([0.45, 0.72, 0.52], dtype=np.float64)
    sun /= np.linalg.norm(sun)
    pad = 0.5 / tex_size
    vbuf = bytearray()
    vert_count = 0

    for sl, tv, tn, tuv in baked:
        gx, gy = sl % 2, sl // 2
        for tri, n_tri, uv_tri in zip(tv, tn, tuv):
            for p, vn, uv in zip(tri, n_tri, uv_tri):
                x = -float((p[0] - cx) * scale)
                y = float((p[1] - lo[1]) * scale)
                z = float((p[2] - cz) * scale)
                nlen = float(np.linalg.norm(vn))
                nu = np.array([-vn[0], vn[1], vn[2]]) / nlen if nlen > 1e-6 else np.array([0.0, 1.0, 0.0])
                shade = 0.36 + 0.64 * max(0.0, float(np.dot(nu, sun)))
                col = pack_abgr(shade, shade, shade)
                fu = float(uv[0]) % 1.0
                fv = (1.0 - float(uv[1])) % 1.0
                au = gx * 0.5 + pad + fu * (0.5 - 2.0 * pad)
                av = gy * 0.5 + pad + fv * (0.5 - 2.0 * pad)
                vbuf += struct.pack("<ffIfff", au, av, col, x, y, z)
                vert_count += 1

    header = struct.pack("<IIII", PMSH_MAGIC, PMSH_VERSION, vert_count, tex_size)
    with open(out_path, "wb") as f:
        f.write(header)
        f.write(vbuf)
        f.write(atlas.tobytes())
    print(f"Wrote textured PMSH v2 {out_path}: {vert_count // 3} tris, {tex_size}x{tex_size} atlas")

if __name__ == "__main__":
    bake_player(r"C:\ds2_raw\player_f", r"C:\dev\ds2psp\assets\player_f.pmsh")
