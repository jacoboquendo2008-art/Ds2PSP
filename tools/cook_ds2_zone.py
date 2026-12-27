import glob
import math
import os
import struct
import sys
import numpy as np
import pyfqmr
from soulstruct.flver.core import FLVER

PMAP_MAGIC = 0x50414D50
PMAP_VERSION = 1

def align16(data: bytes) -> bytes:
    rem = len(data) % 16
    return data if rem == 0 else data + b"\x00" * (16 - rem)

def pack_abgr(r: float, g: float, b: float) -> int:
    ri = max(0, min(255, int(r * 255.0)))
    gi = max(0, min(255, int(g * 255.0)))
    bi = max(0, min(255, int(b * 255.0)))
    return (0xFF << 24) | (bi << 16) | (gi << 8) | ri

def read_u16z(d: bytes, off: int) -> str:
    end = off
    while end + 1 < len(d) and d[end:end + 2] != b"\x00\x00":
        end += 2
    return d[off:end].decode("utf-16le", errors="replace")

def parse_msb2_models_and_parts(msb_path: str):
    d = open(msb_path, "rb").read()
    pos = 0x10
    models = []
    parts = []
    while pos + 24 < len(d):
        _, count, name_off = struct.unpack_from("<IIQ", d, pos)
        if count <= 0 or name_off <= 0 or name_off >= len(d):
            break
        sec_name = read_u16z(d, name_off)
        ptrs = struct.unpack_from(f"<{count}Q", d, pos + 16)
        next_off = ptrs[-1]
        if sec_name == "MODEL_PARAM_ST" and count > 1:
            for eoff in ptrs[:-1]:
                n_rel = struct.unpack_from("<Q", d, eoff)[0]
                mname = read_u16z(d, eoff + n_rel).lower()
                models.append(mname)
        elif sec_name == "PARTS_PARAM_ST" and count > 1:
            for eoff in ptrs[:-1]:
                n_rel = struct.unpack_from("<Q", d, eoff)[0]
                pname = read_u16z(d, eoff + n_rel)
                model_idx = struct.unpack_from("<i", d, eoff + 0x0C)[0]
                px, py, pz = struct.unpack_from("<3f", d, eoff + 0x10)
                rx, ry, rz = struct.unpack_from("<3f", d, eoff + 0x1C)
                sx, sy, sz = struct.unpack_from("<3f", d, eoff + 0x28)
                if not all(math.isfinite(v) for v in (px, py, pz, rx, ry, rz, sx, sy, sz)):
                    continue
                if 0 <= model_idx < len(models):
                    mkey = models[model_idx].split(".")[0]
                else:
                    mkey = pname.split("_")[0].lower()
                if mkey.startswith("m"):
                    parts.append((mkey, (px, py, pz), (rx, ry, rz), (sx, sy, sz)))
        if next_off <= pos or next_off >= len(d):
            break
        pos = next_off
    return models, parts

def euler_deg_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float64)
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float64)
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float64)
    return my @ mx @ mz

def index_flv_files(root: str):
    found = {}
    for ext in ("*.flv", "*.flv.dcx"):
        for path in glob.glob(os.path.join(root, "**", ext), recursive=True):
            key = os.path.basename(path).lower().split(".")[0]
            if key not in found:
                found[key] = path
    return found

def load_raw_flver(flv_path: str):
    flver = FLVER.from_path(flv_path)
    all_pos = []
    all_faces = []
    voff = 0
    for mesh in flver.meshes:
        pos = np.asarray(mesh.vertices["position"], dtype=np.float64)
        if pos.ndim != 2 or pos.shape[1] < 3 or len(pos) == 0:
            continue
        pos = np.nan_to_num(pos[:, :3], nan=0.0, posinf=0.0, neginf=0.0)
        faces = []
        for fs in mesh.face_sets:
            for a, b, c in fs.triangulate(True):
                if a != b and b != c and a != c and max(a, b, c) < len(pos):
                    faces.append((a + voff, b + voff, c + voff))
        if faces:
            all_pos.append(pos)
            all_faces.extend(faces)
            voff += len(pos)
    if not all_pos or not all_faces:
        return None
    verts = np.vstack(all_pos)
    faces = np.asarray(all_faces, dtype=np.int32)
    q = np.round(verts, 3)
    _, uidx, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    wv = verts[uidx]
    wf = inv[faces]
    keep = (wf[:, 0] != wf[:, 1]) & (wf[:, 1] != wf[:, 2]) & (wf[:, 0] != wf[:, 2])
    wf = wf[keep].astype(np.int32)
    return (wv, wf) if len(wf) > 0 else (verts, faces)

def simplify_to(verts: np.ndarray, faces: np.ndarray, target_tris: int):
    if len(faces) <= target_tris:
        return verts[faces]
    simp = pyfqmr.Simplify()
    simp.setMesh(verts, faces)
    simp.simplify_mesh(target_count=target_tris, aggressiveness=5, preserve_border=False, verbose=0)
    sv, sf, _ = simp.getMesh()
    return sv[sf] if len(sf) > 0 else verts[faces[:target_tris]]

def cook_zone(zone_dir: str, msb_name: str, out_path: str, total_budget: int = 36000):
    msb_path = os.path.join(zone_dir, msb_name)
    models, parts = parse_msb2_models_and_parts(msb_path)
    flv_map = index_flv_files(zone_dir)
    matched = [p for p in parts if p[0] in flv_map]
    missing = sorted({p[0] for p in parts if p[0] not in flv_map})
    print(f"MSB models={len(models)}, map parts={len(parts)}, matched={len(matched)}, missing={len(missing)}")
    if missing:
        print("Sample missing keys:", missing[:10])
    if not matched:
        raise RuntimeError("No MSB map pieces matched unpacked FLVER files.")

    raw_cache = {}
    weights = []
    for key, _, _, tscale in matched:
        if key not in raw_cache:
            raw_cache[key] = load_raw_flver(flv_map[key])
        entry = raw_cache[key]
        if entry is None:
            weights.append(0.0)
            continue
        wv, wf = entry
        tris = wv[wf]
        area = float(0.5 * np.sum(np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)))
        weights.append(max(1.0, area * abs(tscale[0] * tscale[1])))

    weight_sum = sum(weights) or 1.0
    simp_cache = {}
    world_tris = []
    for (key, tpos, trot, tscale), w in zip(matched, weights):
        entry = raw_cache[key]
        if entry is None:
            continue
        quota = max(48, min(3500, int(total_budget * (w / weight_sum))))
        cache_id = (key, quota // 32)
        if cache_id not in simp_cache:
            simp_cache[cache_id] = simplify_to(entry[0], entry[1], quota)
        piece = simp_cache[cache_id]
        rot_m = euler_deg_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tr = np.asarray(tpos, dtype=np.float64)
        world_tris.append((piece * sc) @ rot_m.T + tr)

    all_tris = np.concatenate(world_tris, axis=0)
    pts = all_tris.reshape(-1, 3)
    lo = np.percentile(pts, 20, axis=0)
    hi = np.percentile(pts, 80, axis=0)
    center = 0.5 * (lo + hi)
    span = float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0))
    scale = 188.1 / span

    sun = np.array([0.55, 0.72, 0.42], dtype=np.float64)
    sun /= np.linalg.norm(sun)
    offset = np.array([0.0, 0.0, -24.0], dtype=np.float64)

    vbuf = bytearray()
    for tri in all_tris:
        q = (tri - center) * scale + offset
        n = np.cross(q[1] - q[0], q[2] - q[0])
        nlen = float(np.linalg.norm(n))
        shade = 0.75 if nlen < 1e-8 else (0.35 + 0.45 * abs(float(np.dot(n / nlen, sun))))
        col = pack_abgr(shade, shade * 0.94, shade * 0.84)
        for p in q:
            vbuf += struct.pack("<ffIfff", 0.0, 0.0, col, float(p[0]), float(p[1]), float(p[2]))

    vertex_count = len(vbuf) // 24
    verts_aligned = align16(bytes(vbuf))
    tex_bytes = b"\xFF\xFF\xFF\xFF" * 16

    header = struct.pack(
        "<IIIffIIIIIIIII",
        PMAP_MAGIC,
        PMAP_VERSION,
        0xFF8C623E,
        45.0,
        220.0,
        vertex_count,
        0,
        0,
        4,
        4,
        64,
        64 + len(verts_aligned),
        64 + len(verts_aligned),
        64 + len(verts_aligned),
    )
    with open(out_path, "wb") as f:
        f.write(align16(header))
        f.write(verts_aligned)
        f.write(tex_bytes)
    print(f"Wrote {out_path} ({vertex_count // 3} area-weighted tris across {len(world_tris)} instances)")

if __name__ == "__main__":
    zdir = sys.argv[1] if len(sys.argv) > 1 else r"C:\ds2_raw\m10_31"
    mname = sys.argv[2] if len(sys.argv) > 2 else "m10_31_00_00.msb"
    out = sys.argv[3] if len(sys.argv) > 3 else r"C:\dev\ds2psp\assets\test_a.pmap"
    cook_zone(zdir, mname, out)
