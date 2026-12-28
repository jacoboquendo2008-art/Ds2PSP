import glob
import math
import os
import struct
import numpy as np
import pyfqmr
from PIL import Image
from soulstruct.flver.core import FLVER

PMAP_MAGIC = 0x50414D50
PMAP_VERSION = 2

def align16(b: bytes) -> bytes:
    r = len(b) % 16
    return b if r == 0 else b + b"\x00" * (16 - r)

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

def euler_deg_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float64)
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float64)
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float64)
    return my @ mx @ mz

def parse_msb_all_visuals(msb_path: str):
    d = open(msb_path, "rb").read()
    pos = 0x10
    models, parts = [], []
    while pos + 24 < len(d):
        _, count, name_off = struct.unpack_from("<IIQ", d, pos)
        if count <= 0 or name_off <= 0 or name_off >= len(d):
            break
        sec = read_u16z(d, name_off)
        ptrs = struct.unpack_from(f"<{count}Q", d, pos + 16)
        if sec == "MODEL_PARAM_ST" and count > 1:
            for e in ptrs[:-1]:
                nr = struct.unpack_from("<Q", d, e)[0]
                models.append(read_u16z(d, e + nr).lower())
        elif sec == "PARTS_PARAM_ST" and count > 1:
            for e in ptrs[:-1]:
                nr = struct.unpack_from("<Q", d, e)[0]
                nm = read_u16z(d, e + nr).lower()
                midx = struct.unpack_from("<i", d, e + 0x0C)[0]
                px, py, pz = struct.unpack_from("<3f", d, e + 0x10)
                rx, ry, rz = struct.unpack_from("<3f", d, e + 0x1C)
                sx, sy, sz = struct.unpack_from("<3f", d, e + 0x28)
                if not all(math.isfinite(v) for v in (px, py, pz, rx, ry, rz, sx, sy, sz)):
                    continue
                mkey = models[midx].split(".")[0] if 0 <= midx < len(models) else nm.split("_")[0]
                if mkey.startswith(("m", "s")):
                    parts.append((mkey, (px, py, pz), (rx, ry, rz), (sx, sy, sz)))
        if ptrs[-1] <= pos or ptrs[-1] >= len(d):
            break
        pos = ptrs[-1]
    return parts

def cook(zone_dir: str, tex_dir: str, out_path: str, total_budget: int = 34000, tex_size: int = 128):
    parts = parse_msb_all_visuals(os.path.join(zone_dir, "m10_02_00_00.msb"))
    flvs = {
        os.path.basename(p).lower().split(".")[0]: p
        for ext in ("*.flv", "*.flv.dcx")
        for p in glob.glob(os.path.join(zone_dir, "**", ext), recursive=True)
    }

    all_dds = sorted(glob.glob(os.path.join(tex_dir, "**", "*.dds"), recursive=True))
    cands = [
        (0 if os.path.basename(p).lower().endswith("_d.dds") else 1, p)
        for p in all_dds
        if not os.path.basename(p).lower().endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds"))
    ]
    cands.sort(key=lambda x: x[0])
    dds_files = [p for _, p in cands]
    dds_map = {os.path.splitext(os.path.basename(p).lower())[0]: p for p in dds_files}

    cache = {}
    placed = []
    sky_keys = set()
    for key, tpos, trot, tscale in parts:
        if key not in flvs:
            continue
        if key not in cache:
            flv = FLVER.from_path(flvs[key])
            submeshes = []
            for mesh in flv.meshes:
                verts = mesh.vertices
                names = verts.dtype.names or ()
                pos = np.nan_to_num(np.asarray(verts["position"], dtype=np.float64)[:, :3], nan=0.0)
                if len(pos) == 0:
                    continue
                uv = (
                    np.nan_to_num(np.asarray(verts["uv_0"], dtype=np.float64)[:, :2], nan=0.0)
                    if "uv_0" in names
                    else np.zeros((len(pos), 2), dtype=np.float64)
                )
                faces = []
                for fs in mesh.face_sets:
                    for a, b, c in fs.triangulate(True):
                        if a != b and b != c and a != c and max(a, b, c) < len(pos):
                            faces.append((a, b, c))
                if not faces:
                    continue
                t_hit = None
                mat = getattr(mesh, "material", None)
                for tex in (getattr(mat, "textures", None) or []):
                    stem = os.path.splitext(os.path.basename(str(getattr(tex, "path", "")).replace("\\", "/")))[0].lower()
                    if stem in dds_map:
                        t_hit = dds_map[stem]
                        break
                submeshes.append((pos, uv, np.asarray(faces, dtype=np.int32), t_hit))
            cache[key] = submeshes
            if key.startswith("s") or (submeshes and max(float(np.ptp(sm[0], axis=0).max()) for sm in submeshes) > 450.0):
                sky_keys.add(key)
        if cache[key]:
            placed.append((key, cache[key], tpos, trot, tscale))

    # Keep the exact m10_02 world-to-PMAP transform so gazebo spawn (119.93, -6.50, -83.66) stays locked
    map_pts = []
    for key, submeshes, tpos, trot, tscale in placed:
        if key in sky_keys:
            continue
        rot = euler_deg_matrix(*trot)
        for pos, _, _, _ in submeshes:
            map_pts.append((pos * np.asarray(tscale)) @ rot.T + np.asarray(tpos))
    pts = np.vstack(map_pts)
    lo, hi = np.percentile(pts, 20, axis=0), np.percentile(pts, 80, axis=0)
    center = 0.5 * (lo + hi)
    scale = 188.1 / float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0))
    offset = np.array([0.0, 0.0, -24.0], dtype=np.float64)

    total_src = sum(len(f) for _, sm, _, _, _ in placed for _, _, f, _ in sm)
    ratio = min(1.0, total_budget / max(total_src, 1))

    fallback_tex = dds_files[0] if dds_files else None
    tex_order = []
    tex_idx_map = {}

    def get_tid(tp):
        k = tp or fallback_tex or "__default__"
        if k not in tex_idx_map:
            if len(tex_order) < 16:
                tex_idx_map[k] = len(tex_order)
                tex_order.append(k)
            else:
                return abs(hash(k)) % 16
        return tex_idx_map[k]

    buckets = {i: [] for i in range(16)}
    cbuf = bytearray()
    col_count = 0
    sun = np.array([0.45, 0.72, 0.52], dtype=np.float64)
    sun /= np.linalg.norm(sun)

    for key, submeshes, tpos, trot, tscale in placed:
        is_sky = key in sky_keys
        rot = euler_deg_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tp = np.asarray(tpos, dtype=np.float64)
        for pos, uv, faces, t_hit in submeshes:
            wpos = (pos * sc) @ rot.T + tp
            qpos = (wpos - center) * scale + offset
            qpos[:, 0] = -qpos[:, 0]

            target = max(12, int(round(len(faces) * ratio)))
            if len(faces) > target:
                simp = pyfqmr.Simplify()
                simp.setMesh(qpos, faces)
                simp.simplify_mesh(target_count=target, aggressiveness=6, preserve_border=True, verbose=0)
                sv, sf, _ = simp.getMesh()
                if len(sf) > 0:
                    # Fast nearest-vertex UV lookup in small chunks (no giant matrix)
                    nn = np.empty(len(sv), dtype=np.int32)
                    for i in range(0, len(sv), 256):
                        chunk = sv[i:i + 256]
                        d2 = np.sum((chunk[:, None, :] - qpos[None, :, :]) ** 2, axis=2)
                        nn[i:i + 256] = np.argmin(d2, axis=1)
                    tv, tuv = sv[sf], uv[nn][sf]
                else:
                    tv, tuv = qpos[faces], uv[faces]
            else:
                tv, tuv = qpos[faces], uv[faces]

            tid = get_tid(t_hit)
            for tri, utri in zip(tv, tuv):
                n = np.cross(tri[1] - tri[0], tri[2] - tri[0])
                nlen = float(np.linalg.norm(n))
                if nlen < 1e-6:
                    continue
                nu = n / nlen
                if is_sky:
                    col = pack_abgr(0.82, 0.86, 0.94)
                else:
                    shade = 0.36 + 0.64 * abs(float(np.dot(nu, sun)))
                    col = pack_abgr(shade, shade * 0.96, shade * 0.90)
                for p, u in zip(tri, utri):
                    buckets[tid].append(struct.pack("<ffIfff", float(u[0]), float(1.0 - u[1]), col, float(p[0]), float(p[1]), float(p[2])))
                if not is_sky and abs(float(nu[1])) > 0.38:
                    cbuf += struct.pack("<9f", *tri.reshape(-1).astype(np.float32))
                    col_count += 1

    # Pack GE-safe batches (<= 18,000 verts each, PmapBatch = tex_index, start_vertex, vertex_count, pad)
    vbuf = bytearray()
    bbuf = bytearray()
    cursor = 0
    for tid in range(len(tex_order)):
        items = buckets[tid]
        if not items:
            continue
        pos = 0
        while pos < len(items):
            n = min(18000, len(items) - pos)
            n -= n % 3
            if n <= 0:
                break
            vbuf += b"".join(items[pos:pos + n])
            bbuf += struct.pack("<IIII", tid, cursor, n, 0)
            cursor += n
            pos += n

    batch_count = len(bbuf) // 16
    tbuf = bytearray()
    for tp in tex_order:
        if tp != "__default__" and os.path.exists(tp):
            im = Image.open(tp).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
        else:
            im = Image.new("RGBA", (tex_size, tex_size), (82, 92, 114, 255))
        tbuf += im.tobytes()

