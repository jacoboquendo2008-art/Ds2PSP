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

def parse_msb(msb_path: str):
    d = open(msb_path, "rb").read()
    pos = 0x10
    models, parts, points = [], [], []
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
        elif sec == "POINT_PARAM_ST" and count > 1:
            for e in ptrs[:-1]:
                nr = struct.unpack_from("<Q", d, e)[0]
                nm = read_u16z(d, e + nr)
                px, py, pz = struct.unpack_from("<3f", d, e + 0x10)
                points.append((nm, (px, py, pz)))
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
                if mkey.startswith("m"):
                    parts.append((mkey, (px, py, pz), (rx, ry, rz), (sx, sy, sz)))
        if ptrs[-1] <= pos or ptrs[-1] >= len(d):
            break
        pos = ptrs[-1]
    return parts, points

def cook(zone_dir: str, tex_dir: str, out_path: str, total_budget: int = 14000, tex_size: int = 256):
    parts, points = parse_msb(os.path.join(zone_dir, "m10_02_00_00.msb"))
    print(f"POINT_PARAM_ST ({len(points)}):")
    for nm, pt in points:
        print(f"  {nm:28s} ({pt[0]:7.1f}, {pt[1]:7.1f}, {pt[2]:7.1f})")

    flvs = {
        os.path.basename(p).lower().split(".")[0]: p
        for ext in ("*.flv", "*.flv.dcx")
        for p in glob.glob(os.path.join(zone_dir, "**", ext), recursive=True)
    }
    dds_files = []
    for p in sorted(glob.glob(os.path.join(tex_dir, "**", "*.dds"), recursive=True)):
        low = os.path.basename(p).lower()
        if low.endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds")):
            continue
        try:
            arr = np.asarray(Image.open(p).convert("RGB").resize((32, 32)), dtype=np.float32)
            if float(arr.std()) >= 3.0 and float(arr.std(axis=2).mean()) <= 34.0:
                dds_files.append(p)
        except Exception:
            pass
    dds_map = {os.path.splitext(os.path.basename(p).lower())[0]: p for p in dds_files}

    cache = {}
    placed = []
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
        if cache[key]:
            placed.append((cache[key], tpos, trot, tscale))

    all_pts = []
    for submeshes, tpos, trot, tscale in placed:
        rot = euler_deg_matrix(*trot)
        for pos, _, _, _ in submeshes:
            all_pts.append((pos * np.asarray(tscale)) @ rot.T + np.asarray(tpos))
    pts = np.vstack(all_pts)
    lo, hi = np.percentile(pts, 20, axis=0), np.percentile(pts, 80, axis=0)
    center = 0.5 * (lo + hi)
    scale = 188.1 / float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0))
    offset = np.array([0.0, 0.0, -24.0], dtype=np.float64)

    total_src_tris = sum(len(f) for sm, _, _, _ in placed for _, _, f, _ in sm)
    ratio = min(1.0, total_budget / max(total_src_tris, 1))

    fallback_tex = dds_files[0] if dds_files else None
    tex_order = []
    tex_idx_map = {}

    def get_tid(tp):
        key = tp or fallback_tex or "__default__"
        if key not in tex_idx_map:
            if len(tex_order) < 16:
                tex_idx_map[key] = len(tex_order)
                tex_order.append(key)
            else:
                return hash(key) % 16
        return tex_idx_map[key]

    buckets = {i: [] for i in range(16)}
    cbuf = bytearray()
    col_count = 0
    sun = np.array([0.45, 0.72, 0.52], dtype=np.float64)
    sun /= np.linalg.norm(sun)

    for submeshes, tpos, trot, tscale in placed:
        rot = euler_deg_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tp = np.asarray(tpos, dtype=np.float64)
        for pos, uv, faces, t_hit in submeshes:
            wpos = (pos * sc) @ rot.T + tp
            qpos = (wpos - center) * scale + offset
            qpos[:, 0] = -qpos[:, 0]
            target = max(4, min(16, int(round(len(faces) * ratio)))) if len(faces) < 250 else max(16, int(round(len(faces) * ratio)))
            if len(faces) > target:
                simp = pyfqmr.Simplify()
                simp.setMesh(qpos, faces)
                simp.simplify_mesh(target_count=target, aggressiveness=7, preserve_border=False, verbose=0)
                sv, sf, _ = simp.getMesh()
                if len(sf) > 0:
                    d2 = np.sum((sv[:, None, :] - qpos[None, :, :]) ** 2, axis=2)
                    nn = np.argmin(d2, axis=1)
                    tv, tuv = sv[sf][:target], uv[nn][sf][:target]
                else:
                    tv, tuv = qpos[faces[:target]], uv[faces[:target]]
            else:
                tv, tuv = qpos[faces], uv[faces]

            tid = get_tid(t_hit)
            for tri, utri in zip(tv, tuv):
                n = np.cross(tri[1] - tri[0], tri[2] - tri[0])
                nlen = float(np.linalg.norm(n))
                if nlen < 1e-6:
                    continue
                nu = n / nlen
                shade = 0.36 + 0.64 * abs(float(np.dot(nu, sun)))
                col = pack_abgr(shade, shade * 0.96, shade * 0.90)
                for p, u in zip(tri, utri):
                    buckets[tid].append(struct.pack("<ffIfff", float(u[0]), float(1.0 - u[1]), col, float(p[0]), float(p[1]), float(p[2])))
                if abs(float(nu[1])) > 0.38:
                    cbuf += struct.pack("<9f", *tri.reshape(-1).astype(np.float32))
                    col_count += 1

    vbuf = bytearray()
    bbuf = bytearray()
    cursor = 0
    for tid in range(len(tex_order)):
        items = buckets[tid]
        if not items:
            continue
        vbuf += b"".join(items)
        bbuf += struct.pack("<IIII", cursor, len(items), tid, 0)
        cursor += len(items)
    batch_count = len(bbuf) // 16

    tbuf = bytearray()
    for tp in tex_order:
        if tp != "__default__" and os.path.exists(tp):
            im = Image.open(tp).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
        else:
            im = Image.new("RGBA", (tex_size, tex_size), (112, 106, 94, 255))
        tbuf += im.tobytes()

    v_al = align16(bytes(vbuf))
    c_al = align16(bytes(cbuf))
    b_al = align16(bytes(bbuf))
    v_off = 64
    c_off = v_off + len(v_al)
    b_off = c_off + len(c_al)
    t_off = b_off + len(b_al)
    hdr = struct.pack(
        "<IIIffIIIIIIIIIII",
        PMAP_MAGIC, PMAP_VERSION, 0,
        0.0, 0.0,
        cursor, col_count, len(tex_order), tex_size, 0,
        v_off, c_off, b_off, t_off,
        batch_count, 0,
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(align16(hdr))
        f.write(v_al)
        f.write(c_al)
        f.write(b_al)
        f.write(tbuf)
    def to_pmap(pt):
        q = (np.asarray(pt, dtype=np.float64) - center) * scale + offset
        return (float(-q[0]), float(q[1]), float(q[2]))
    print("GAZEBO_SPAWN_PMAP:", tuple(round(v, 2) for v in to_pmap((-322.6, 6.2, -213.2))))
    print("HUT_TRIGGER_PMAP: ", tuple(round(v, 2) for v in to_pmap((-191.0, 15.6, -153.8))))
    print(f"Wrote {out_path}: {cursor // 3} tris, {col_count} floor tris, {len(tex_order)} textures ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    cook(r"C:\ds2_raw\m10_02", r"C:\ds2_raw\m10_02_tex", r"C:\dev\ds2psp\assets\m10_02.pmap")
