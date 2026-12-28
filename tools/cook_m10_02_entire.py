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
                if any(abs(v) < 1e-4 or abs(v) > 50.0 for v in (sx, sy, sz)):
                    continue
                mkey = models[midx].split(".")[0] if 0 <= midx < len(models) else nm.split("_")[0]
                if mkey.startswith("m") and mkey != "m0100":
                    parts.append((mkey, (px, py, pz), (rx, ry, rz), (sx, sy, sz)))
        if ptrs[-1] <= pos or ptrs[-1] >= len(d):
            break
        pos = ptrs[-1]
    return parts

def cook_entire(zone_dir: str, tex_dir: str, out_path: str, max_tris: int = 90000, tex_size: int = 128):
    parts = parse_msb(os.path.join(zone_dir, "m10_02_00_00.msb"))
    flvs = {
        os.path.basename(p).lower().split(".")[0]: p
        for ext in ("*.flv", "*.flv.dcx")
        for p in glob.glob(os.path.join(zone_dir, "**", ext), recursive=True)
    }

    all_dds = sorted(glob.glob(os.path.join(tex_dir, "**", "*.dds"), recursive=True))
    dds_files = [
        p for p in all_dds
        if not os.path.basename(p).lower().endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds"))
    ]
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

    # Keep the exact world-to-PMAP transform so gazebo (119.93, -7.97, -83.66) and hut (-55.22, 4.54, -4.61) stay locked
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

    fallback_tex = dds_files[0] if dds_files else None
    tex_order = []
    tex_idx_map = {}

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
            n_ok = int(np.sum(valid))
            all_tv.append(tv[valid].astype(np.float32))
            all_tuv.append(tuv[valid].astype(np.float32))
            all_cross.append(cr[valid].astype(np.float32))
            all_area.append(area[valid].astype(np.float32))
            all_tid.append(np.full(n_ok, tid, dtype=np.int32))

    tv_arr = np.concatenate(all_tv, axis=0)
    tuv_arr = np.concatenate(all_tuv, axis=0)
    cr_arr = np.concatenate(all_cross, axis=0)
    area_arr = np.concatenate(all_area, axis=0)
    tid_arr = np.concatenate(all_tid, axis=0)

    # Spread budget evenly across a 4x4 X/Z grid over the entire map (gazebo -> pillars -> bridge -> hut -> Majula exit)
    cen = tv_arr.mean(axis=1)
    x0, x1 = np.percentile(cen[:, 0], 1), np.percentile(cen[:, 0], 99)
    z0, z1 = np.percentile(cen[:, 2], 1), np.percentile(cen[:, 2], 99)
    gx = np.clip(((cen[:, 0] - x0) / max(float(x1 - x0), 1e-3) * 4).astype(np.int32), 0, 3)
    gz = np.clip(((cen[:, 2] - z0) / max(float(z1 - z0), 1e-3) * 4).astype(np.int32), 0, 3)
    cell_id = gx * 4 + gz

    spawn_pt = np.array([119.93, -7.97, -83.66], dtype=np.float32)
    spawn_dist = np.linalg.norm(cen - spawn_pt, axis=1)
    near_spawn = np.nonzero(spawn_dist <= 22.0)[0]
    near_spawn = near_spawn[np.argsort(spawn_dist[near_spawn])][:8000]
    near_mask = np.zeros(len(cen), dtype=bool)
    near_mask[near_spawn] = True
    g_pt = np.array([119.93, -7.97, -83.66], dtype=np.float32)
    h_pt = np.array([-55.22, 4.54, -4.61], dtype=np.float32)
    fwd = h_pt - g_pt
    fwd_xz = np.array([fwd[0], 0.0, fwd[2]], dtype=np.float32)
    fwd_xz /= max(float(np.linalg.norm(fwd_xz)), 1e-4)
    rel = cen - h_pt
    along = rel[:, 0] * fwd_xz[0] + rel[:, 2] * fwd_xz[2]
    side = np.abs(rel[:, 0] * (-fwd_xz[2]) + rel[:, 2] * fwd_xz[0])
    post_hut = np.nonzero((along >= -10.0) & (side <= 32.0) & (~near_mask))[0]
    post_hut = post_hut[np.argsort(-area_arr[post_hut])][:12000]
    near_mask[post_hut] = True
    far_idx = post_hut[int(np.argmax(along[post_hut]))] if len(post_hut) else 0
    print('MAJULA_EXIT_PMAP:', tuple(round(float(v), 2) for v in cen[far_idx]))
    chosen_parts = [near_spawn, post_hut]


    leftover_parts = []
    quota = max(1, (max_tris - len(near_spawn) - len(post_hut)) // 16)
    for cid in range(16):
        idxs = np.nonzero((cell_id == cid) & (~near_mask))[0]
        if len(idxs) == 0:
            continue
        ranked = idxs[np.argsort(-area_arr[idxs])]
        chosen_parts.append(ranked[:quota])
        if len(ranked) > quota:
            leftover_parts.append(ranked[quota:])

    chosen = np.concatenate(chosen_parts) if chosen_parts else np.arange(0, dtype=np.int64)
    if len(chosen) < max_tris and leftover_parts:
        rem = np.concatenate(leftover_parts)
        rem = rem[np.argsort(-area_arr[rem])][:max_tris - len(chosen)]
        chosen = np.concatenate([chosen, rem])

    tv_c = tv_arr[chosen]
    tuv_c = tuv_arr[chosen]
    cr_c = cr_arr[chosen]
    tid_c = tid_arr[chosen]

    sun = np.array([0.45, 0.72, 0.52], dtype=np.float32)
    sun /= np.linalg.norm(sun)

    buckets = {i: [] for i in range(len(tex_order))}
    cbuf = bytearray()
    col_count = 0
    for idx in range(len(chosen)):
        cr = cr_c[idx]
        nlen = float(np.linalg.norm(cr))
        if nlen < 1e-6:
            continue
        nu = cr / nlen
        shade = 0.40 + 0.60 * abs(float(np.dot(nu, sun)))
        col = pack_abgr(shade, shade * 0.96, shade * 0.90)
        tri = tv_c[idx]
        utri = tuv_c[idx]
        tid = int(tid_c[idx])
        for k in (0, 2, 1):
            p, u = tri[k], utri[k]
            buckets[tid].append(struct.pack("<ffIfff", float(u[0]), float(1.0 - u[1]), col, float(p[0]), float(p[1]), float(p[2])))
        if abs(float(nu[1])) > 0.38:
            cbuf += struct.pack("<9f", *tri[[0, 2, 1]].reshape(-1))
            col_count += 1

    vbuf = bytearray()
    bbuf = bytearray()
    cursor = 0
    for tid in range(len(tex_order)):
        items = buckets[tid]
        if not items:
            continue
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

    sky_path = os.path.join(zone_dir, "m10_02_00_00-mapbhd", "m0100.flv.dcx")
    sky_tid = len(tex_order)
    sky_added = 0
    if os.path.exists(sky_path):
        sflv = FLVER.from_path(sky_path)
        map_mid = np.array([0.5 * (x0 + x1), 0.0, 0.5 * (z0 + z1)], dtype=np.float64)
        s_tris, s_uvs = [], []
        for mesh in sflv.meshes:
            mv = mesh.vertices
            if len(mv) == 0:
                continue
            mp = np.nan_to_num(np.asarray(mv["position"], dtype=np.float64)[:, :3], nan=0.0)
            muv = (
                np.nan_to_num(np.asarray(mv["uv_0"], dtype=np.float64)[:, :2], nan=0.0)
                if "uv_0" in (mv.dtype.names or ())
                else np.zeros((len(mp), 2), dtype=np.float64)
            )
            for fs in mesh.face_sets:
                for a, b, c in fs.triangulate(True):
                    if a != b and b != c and a != c and max(a, b, c) < len(mp):
                        s_tris.append(mp[[a, b, c]])
                        s_uvs.append(muv[[a, b, c]])
        if False and s_tris:
            st_arr = np.asarray(s_tris, dtype=np.float64)
            su_arr = np.asarray(s_uvs, dtype=np.float64)
            smid = 0.5 * (st_arr.reshape(-1, 3).min(0) + st_arr.reshape(-1, 3).max(0))
            srad = max(float(np.linalg.norm(st_arr.reshape(-1, 3) - smid, axis=1).max()), 1.0)
            st_arr = ((st_arr - smid) / srad) * 210.0
            st_arr[:, :, 0] = -st_arr[:, :, 0]
            st_arr += map_mid
            sbuf = bytearray()
            for tri, utri in zip(st_arr, su_arr):
                n = np.cross(tri[1] - tri[0], tri[2] - tri[0])
                order = (0, 1, 2) if float(np.dot(n, map_mid - tri.mean(axis=0))) >= 0.0 else (0, 2, 1)
                for k in order:
                    pt, uv = tri[k], utri[k]
                    sbuf += struct.pack("<ffIfff", float(uv[0]), float(1.0 - uv[1]), 0xFFFFFFFF, float(pt[0]), float(pt[1]), float(pt[2]))
            sv_cnt = len(sbuf) // 24
            vbuf += sbuf
            bbuf += struct.pack("<IIII", sky_tid, cursor, sv_cnt, 0)
            cursor += sv_cnt
            sky_added = sv_cnt // 3

    batch_count = len(bbuf) // 16
    tbuf = bytearray()
    for tp in tex_order:
        if tp != "__default__" and os.path.exists(tp):
            im = Image.open(tp).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
        else:
            im = Image.new("RGBA", (tex_size, tex_size), (112, 106, 94, 255))
        tbuf += im.tobytes()

    if sky_added > 0:
        sky_hits = glob.glob(os.path.join(tex_dir, "**", "sky01_d.dds"), recursive=True)
        if sky_hits:
            sky_im = Image.open(sky_hits[0]).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
            print("Bound real sky01_d.dds:", sky_hits[0])
        else:
            grad = np.zeros((tex_size, tex_size, 4), dtype=np.uint8)
            for y in range(tex_size):
                t = y / max(1, tex_size - 1)
                grad[y, :, 0] = int(28 + 38 * t)
                grad[y, :, 1] = int(34 + 34 * t)
                grad[y, :, 2] = int(56 + 26 * t)
                grad[y, :, 3] = 255
            sky_im = Image.fromarray(grad, "RGBA")
        tbuf += sky_im.tobytes()
        tex_count = len(tex_order) + 1
    else:
        tex_count = len(tex_order)

    v_al = align16(bytes(vbuf))
    c_al = align16(bytes(cbuf))
    b_al = align16(bytes(bbuf))
    v_off = 64
    c_off = v_off + len(v_al)
    b_off = c_off + len(c_al)
    t_off = b_off + len(b_al)

    hdr = struct.pack(
        "<IIIffIIIIIIIIIII",
        PMAP_MAGIC, PMAP_VERSION, 0xFF3A2C24,
        65.0, 290.0,
        cursor, col_count, batch_count, tex_count, tex_size,
        v_off, c_off, b_off, t_off,
        0, 0,
    )
    with open(out_path, "wb") as f:
        f.write(hdr)
        f.write(v_al)
        f.write(c_al)
        f.write(b_al)
        f.write(tbuf)
    print(f"Entire m10_02.pmap: {cursor // 3} tris (sky={sky_added}), {col_count} floor tris, {batch_count} batches, {tex_count} textures ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    cook_entire(r"C:\ds2_raw\m10_02", r"C:\ds2_raw\m10_02_tex", r"C:\dev\ds2psp\assets\m10_02.pmap")


