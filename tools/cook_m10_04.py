import glob
import math
import os
import struct
import numpy as np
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

def msb_rot_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    mx = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=np.float64)
    my = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float64)
    mz = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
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
                if any(abs(v) < 1e-4 or abs(v) > 50.0 for v in (sx, sy, sz)):
                    continue
                mkey = models[midx].split(".")[0] if 0 <= midx < len(models) else nm.split("_")[0]
                if mkey.startswith("m") and mkey != "m0100":
                    parts.append((mkey, (px, py, pz), (rx, ry, rz), (sx, sy, sz)))
        if ptrs[-1] <= pos or ptrs[-1] >= len(d):
            break
        pos = ptrs[-1]
    return parts, points

def cook_majula(zone_dir: str, tex_dir: str, out_path: str, max_tris: int = 75000, tex_size: int = 128):
    parts, points = parse_msb(os.path.join(zone_dir, "m10_04_00_00.msb"))
    flvs = {
        os.path.basename(p).lower().split(".")[0]: p
        for ext in ("*.flv", "*.flv.dcx")
        for p in glob.glob(os.path.join(zone_dir, "**", ext), recursive=True)
    }
    dds_files = [
        p for p in sorted(glob.glob(os.path.join(tex_dir, "**", "*.dds"), recursive=True))
        if not os.path.basename(p).lower().endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds"))
    ]
    dds_map = {os.path.splitext(os.path.basename(p).lower())[0]: p for p in dds_files}

    cache, placed = {}, []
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
                faces = [
                    (a, b, c)
                    for fs in mesh.face_sets
                    for a, b, c in fs.triangulate(True)
                    if a != b and b != c and a != c and max(a, b, c) < len(pos)
                ]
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

    map_pts = []
    for submeshes, tpos, trot, tscale in placed:
        rot = msb_rot_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tp = np.asarray(tpos, dtype=np.float64)
        for pos, _, _, _ in submeshes:
            map_pts.append((pos * sc) @ rot.T + tp)
    pts = np.vstack(map_pts)
    lo, hi = np.percentile(pts, 20, axis=0), np.percentile(pts, 80, axis=0)
    center = 0.5 * (lo + hi)
    scale = 188.1 / float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0))
    offset = np.array([0.0, 0.0, -24.0], dtype=np.float64)

    for nm, pt in points[:5]:
        q = (np.asarray(pt, dtype=np.float64) - center) * scale + offset
        print(f"MAJULA_PT {nm}: ({-q[0]:.2f}, {q[1]:.2f}, {q[2]:.2f})")

    fallback_tex = dds_files[0] if dds_files else None
    tex_order, tex_idx_map = [], {}

    def get_tid(tp):
        k = tp or fallback_tex or "__default__"
        if k not in tex_idx_map:
            if len(tex_order) < 15:
                tex_idx_map[k] = len(tex_order)
                tex_order.append(k)
            else:
                return 0
        return tex_idx_map[k]

    all_tv, all_tuv, all_cross, all_area, all_tid = [], [], [], [], []
    for submeshes, tpos, trot, tscale in placed:
        rot = msb_rot_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tp = np.asarray(tpos, dtype=np.float64)
        for pos, uv, faces, t_hit in submeshes:
            wpos = (pos * sc) @ rot.T + tp
            qpos = (wpos - center) * scale + offset
            qpos[:, 0] = -qpos[:, 0]
            tid = get_tid(t_hit)
            tv = qpos[faces]
            tuv = uv[faces]
            e0 = np.linalg.norm(tv[:, 1] - tv[:, 0], axis=1)
            e1 = np.linalg.norm(tv[:, 2] - tv[:, 1], axis=1)
            e2 = np.linalg.norm(tv[:, 0] - tv[:, 2], axis=1)
            max_e = np.maximum(np.maximum(e0, e1), e2)
            cr = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
            area = 0.5 * np.linalg.norm(cr, axis=1)
            valid = (area > 1e-3) & (max_e <= 48.0)
            if not np.any(valid):
                continue
            all_tv.append(tv[valid].astype(np.float32))
            all_tuv.append(tuv[valid].astype(np.float32))
            all_cross.append(cr[valid].astype(np.float32))
            all_area.append(area[valid].astype(np.float32))
            all_tid.append(np.full(int(np.sum(valid)), tid, dtype=np.int32))

    tv_arr = np.concatenate(all_tv, axis=0)
    tuv_arr = np.concatenate(all_tuv, axis=0)
    cr_arr = np.concatenate(all_cross, axis=0)
    area_arr = np.concatenate(all_area, axis=0)
    tid_arr = np.concatenate(all_tid, axis=0)

    cen = tv_arr.mean(axis=1)
    x0, x1 = np.percentile(cen[:, 0], 1), np.percentile(cen[:, 0], 99)
    z0, z1 = np.percentile(cen[:, 2], 1), np.percentile(cen[:, 2], 99)
    gx = np.clip(((cen[:, 0] - x0) / max(float(x1 - x0), 1e-3) * 4).astype(np.int32), 0, 3)
    gz = np.clip(((cen[:, 2] - z0) / max(float(z1 - z0), 1e-3) * 4).astype(np.int32), 0, 3)
    cell_id = gx * 4 + gz

    chosen_parts, leftover_parts = [], []
    quota = max_tris // 16
    for cid in range(16):
        idxs = np.nonzero(cell_id == cid)[0]
        if len(idxs) == 0:
            continue
        ranked = idxs[np.argsort(-area_arr[idxs])]
        chosen_parts.append(ranked[:quota])
        if len(ranked) > quota:
            leftover_parts.append(ranked[quota:])

    chosen = np.concatenate(chosen_parts)
    if len(chosen) < max_tris and leftover_parts:
        rem = np.concatenate(leftover_parts)
        chosen = np.concatenate([chosen, rem[np.argsort(-area_arr[rem])][:max_tris - len(chosen)]])

    sun = np.array([0.45, 0.72, 0.52], dtype=np.float32)
    sun /= np.linalg.norm(sun)
    buckets = {i: [] for i in range(len(tex_order))}
    cbuf = bytearray()
    col_count = 0
    for idx in chosen:
        cr = cr_arr[idx]
        nlen = float(np.linalg.norm(cr))
        if nlen < 1e-6:
            continue
        nu = cr / nlen
        shade = 0.44 + 0.56 * abs(float(np.dot(nu, sun)))
        col = pack_abgr(shade, shade * 0.94, shade * 0.84)
        tri, utri, tid = tv_arr[idx], tuv_arr[idx], int(tid_arr[idx])
        for k in (0, 2, 1):
            p, u = tri[k], utri[k]
            buckets[tid].append(struct.pack("<ffIfff", float(u[0]), float(1.0 - u[1]), col, float(p[0]), float(p[1]), float(p[2])))
        if abs(float(nu[1])) > 0.38:
            cbuf += struct.pack("<9f", *tri[[0, 2, 1]].reshape(-1))
            col_count += 1

    vbuf, bbuf, cursor = bytearray(), bytearray(), 0
    for tid in range(len(tex_order)):
        items = buckets[tid]
        pos = 0
        while pos < len(items):
            n = min(12000, len(items) - pos)
            n -= n % 3
            if n <= 0:
                break
            vbuf += b"".join(items[pos:pos + n])
            bbuf += struct.pack("<IIII", tid, cursor, n, 0)
            cursor += n
            pos += n

    tbuf = bytearray()
    for tp in tex_order:
        if tp != "__default__" and os.path.exists(tp):
            im = Image.open(tp).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
        else:
            im = Image.new("RGBA", (tex_size, tex_size), (148, 128, 102, 255))
        tbuf += im.tobytes()

    v_al, c_al, b_al = align16(bytes(vbuf)), align16(bytes(cbuf)), align16(bytes(bbuf))
    v_off = 64
    c_off = v_off + len(v_al)
    b_off = c_off + len(c_al)
    t_off = b_off + len(b_al)
    hdr = struct.pack(
        "<IIIffIIIIIIIIIII",
        PMAP_MAGIC, PMAP_VERSION, 0xFF567EA8,
        65.0, 290.0,
        cursor, col_count, len(bbuf) // 16, len(tex_order), tex_size,
        v_off, c_off, b_off, t_off,
        0, 0,
    )
    with open(out_path, "wb") as f:
        f.write(hdr)
        f.write(v_al)
        f.write(c_al)
        f.write(b_al)
        f.write(tbuf)
    print(f"Majula m10_04.pmap: {cursor // 3} tris, {col_count} floor tris, {len(bbuf) // 16} batches, {len(tex_order)} textures ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    cook_majula(r"C:\ds2_raw\m10_04", r"C:\ds2_raw\m10_04_tex", r"C:\dev\ds2psp\assets\m10_04.pmap")
