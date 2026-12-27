import glob
import math
import os
import struct
import sys
import numpy as np
import pyfqmr
from PIL import Image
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
                models.append(read_u16z(d, eoff + n_rel).lower())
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

def index_diffuse_dds(tex_root: str):
    found = {}
    for path in glob.glob(os.path.join(tex_root, "**", "*.dds"), recursive=True):
        low = os.path.basename(path).lower()
        if low.endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds")):
            continue
        stem = os.path.splitext(low)[0]
        if stem not in found:
            found[stem] = path
    return found

def pick_mesh_diffuse_stem(mesh, dds_map):
    mat = getattr(mesh, "material", None)
    textures = getattr(mat, "textures", None) or []
    for tex in textures:
        tpath = str(getattr(tex, "path", "") or "")
        stem = os.path.splitext(os.path.basename(tpath.replace("\\", "/")))[0].lower()
        if stem in dds_map:
            return stem
    for tex in textures:
        tpath = str(getattr(tex, "path", "") or "")
        stem = os.path.splitext(os.path.basename(tpath.replace("\\", "/")))[0].lower()
        if stem and not stem.endswith(("_n", "_s", "_r", "_m")):
            return stem
    return "default"

def load_flver_submeshes(flv_path: str, dds_map):
    flver = FLVER.from_path(flv_path)
    subs = []
    for mesh in flver.meshes:
        verts = mesh.vertices
        pos = np.asarray(verts["position"], dtype=np.float64)
        if pos.ndim != 2 or pos.shape[1] < 3 or len(pos) == 0:
            continue
        pos = np.nan_to_num(pos[:, :3], nan=0.0, posinf=0.0, neginf=0.0)
        if "uv_0" in (verts.dtype.names or ()):
            uvs = np.nan_to_num(np.asarray(verts["uv_0"], dtype=np.float64)[:, :2], nan=0.0, posinf=0.0, neginf=0.0)
        else:
            uvs = np.zeros((len(pos), 2), dtype=np.float64)
        faces = []
        for fs in mesh.face_sets:
            for a, b, c in fs.triangulate(True):
                if a != b and b != c and a != c and max(a, b, c) < len(pos):
                    faces.append((a, b, c))
        if not faces:
            continue
        stem = pick_mesh_diffuse_stem(mesh, dds_map)
        subs.append((stem, pos, uvs, np.asarray(faces, dtype=np.int32)))
    return subs

def simplify_with_uvs(verts: np.ndarray, uvs: np.ndarray, faces: np.ndarray, target_tris: int):
    if len(faces) <= target_tris:
        return verts[faces], uvs[faces]
    simp = pyfqmr.Simplify()
    simp.setMesh(verts, faces)
    simp.simplify_mesh(target_count=target_tris, aggressiveness=5, preserve_border=False, verbose=0)
    sv, sf, _ = simp.getMesh()
    if len(sf) == 0:
        return verts[faces[:target_tris]], uvs[faces[:target_tris]]
    d2 = np.sum((sv[:, None, :] - verts[None, :, :]) ** 2, axis=2)
    nearest = np.argmin(d2, axis=1)
    su = uvs[nearest]
    return sv[sf], su[sf]

def build_atlas(top_stems, dds_map, tile: int = 64, grid: int = 4):
    atlas = Image.new("RGBA", (tile * grid, tile * grid), (205, 190, 165, 255))
    slot_map = {}
    fallback = next(iter(dds_map.values()), None)
    for idx, stem in enumerate(top_stems[: grid * grid]):
        slot_map[stem] = idx
        img_path = dds_map.get(stem, fallback)
        if not img_path:
            continue
        try:
            im = Image.open(img_path).convert("RGBA").resize((tile, tile), Image.Resampling.BILINEAR)
            atlas.paste(im, ((idx % grid) * tile, (idx // grid) * tile))
        except Exception:
            pass
    return tile * grid, atlas.tobytes(), slot_map

def cook_zone(zone_dir: str, msb_name: str, tex_dir: str, out_path: str, total_budget: int = 24000):
    msb_path = os.path.join(zone_dir, msb_name)
    _, parts = parse_msb2_models_and_parts(msb_path)
    flv_map = index_flv_files(zone_dir)
    dds_map = index_diffuse_dds(tex_dir)
    matched = [p for p in parts if p[0] in flv_map]
    if not matched:
        raise RuntimeError("No MSB map pieces matched unpacked FLVER files.")

    raw_cache = {}
    stem_area = {}
    part_weights = []
    for key, _, _, tscale in matched:
        if key not in raw_cache:
            raw_cache[key] = load_flver_submeshes(flv_map[key], dds_map)
        subs = raw_cache[key]
        w_total = 0.0
        for stem, verts, _, faces in subs:
            tris = verts[faces]
            area = float(0.5 * np.sum(np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)))
            w = max(1.0, area * abs(tscale[0] * tscale[1]))
            w_total += w
            stem_area[stem] = stem_area.get(stem, 0.0) + w
        part_weights.append(max(1.0, w_total))

    top_stems = [s for s, _ in sorted(stem_area.items(), key=lambda kv: kv[1], reverse=True)[:16]]
    atlas_size, tex_bytes, slot_map = build_atlas(top_stems, dds_map, tile=64, grid=4)
    print(f"Packed {len(slot_map)} matched diffuse textures into {atlas_size}x{atlas_size} atlas:", list(slot_map.keys())[:8])

    weight_sum = sum(part_weights) or 1.0
    world_items = []
    for (key, tpos, trot, tscale), pw in zip(matched, part_weights):
        subs = raw_cache[key]
        if not subs:
            continue
        part_quota = max(48, min(3000, int(total_budget * (pw / weight_sum))))
        sub_quota = max(24, part_quota // len(subs))
        rot_m = euler_deg_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tr = np.asarray(tpos, dtype=np.float64)
        for stem, verts, uvs, faces in subs:
            tris_v, tris_uv = simplify_with_uvs(verts, uvs, faces, sub_quota)
            world_items.append((slot_map.get(stem, 0), (tris_v * sc) @ rot_m.T + tr, tris_uv))

    all_tris = np.concatenate([it[1] for it in world_items], axis=0)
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
    cbuf = bytearray()
    col_count = 0
    pad = 0.5 / atlas_size
    cell = 1.0 / 4.0

    for slot, tris_v, tris_uv in world_items:
        gx, gy = slot % 4, slot // 4
        for tri, uv_tri in zip(tris_v, tris_uv):
            q = (tri - center) * scale + offset
            q[:, 0] = -q[:, 0]
            q[:, 0] = -q[:, 0]
            n = np.cross(q[1] - q[0], q[2] - q[0])
            nlen = float(np.linalg.norm(n))
            if nlen < 1e-8:
                continue
            n_unit = n / nlen
            shade = 0.24 + 0.76 * abs(float(np.dot(n_unit, sun)))
            col = pack_abgr(shade, shade * 0.86, shade * 0.68)
            for p, uv in zip(q, uv_tri):
                fu = float(uv[0]) % 1.0
                fv = (1.0 - float(uv[1])) % 1.0
                au = gx * cell + pad + fu * (cell - 2.0 * pad)
                av = gy * cell + pad + fv * (cell - 2.0 * pad)
