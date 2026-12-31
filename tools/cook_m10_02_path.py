import glob
import os
import struct
import sys
import numpy as np
from PIL import Image
from soulstruct.flver.core import FLVER

sys.path.insert(0, r"C:\dev\ds2psp\tools")
import cook_m10_02_entire as base

def main():
    zone_dir = r"C:\ds2_raw\m10_02"
    tex_dir = r"C:\ds2_raw\m10_02_tex"
    out_path = r"C:\dev\ds2psp\assets\m10_02_path.pmap"
    tex_size = 128

    parts = base.parse_msb(os.path.join(zone_dir, "m10_02_00_00.msb"))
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
            subs = []
            for mesh in flv.meshes:
                v = mesh.vertices
                if len(v) == 0:
                    continue
                pos = np.nan_to_num(np.asarray(v["position"], dtype=np.float64)[:, :3], nan=0.0)
                uv = (
                    np.nan_to_num(np.asarray(v["uv_0"], dtype=np.float64)[:, :2], nan=0.0)
                    if "uv_0" in (v.dtype.names or ())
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
                for tx in (getattr(mat, "textures", None) or []):
                    st = os.path.splitext(os.path.basename(str(getattr(tx, "path", "")).replace("\\", "/")))[0].lower()
                    if st in dds_map:
                        t_hit = dds_map[st]
                        break
                subs.append((pos, uv, np.asarray(faces, dtype=np.int32), t_hit))
            cache[key] = subs
        if cache[key]:
            placed.append((cache[key], tpos, trot, tscale))

    pts = np.vstack([
        (pos * np.asarray(tscale)) @ base.msb_rot_matrix(*trot).T + np.asarray(tpos)
        for subs, tpos, trot, tscale in placed
        for pos, _, _, _ in subs
    ])
    lo, hi = np.percentile(pts, 20, axis=0), np.percentile(pts, 80, axis=0)
    center = 0.5 * (lo + hi)
    scale = 188.1 / float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0))
    offset = np.array([0.0, 0.0, -24.0], dtype=np.float64)

    g_pt = np.array([119.93, -7.97, -83.66], dtype=np.float32)
    h_pt = np.array([-55.22, 4.54, -4.61], dtype=np.float32)
    seg = h_pt - g_pt
    seg_len = float(np.linalg.norm(seg[[0, 2]]))
    fwd = np.array([seg[0] / seg_len, 0.0, seg[2] / seg_len], dtype=np.float32)

    tex_order, tex_idx_map = [], {}
    fallback = dds_files[0] if dds_files else "__default__"

    def get_tid(tp):
        k = tp or fallback
        if k not in tex_idx_map:
            if len(tex_order) < 16:
                tex_idx_map[k] = len(tex_order)
                tex_order.append(k)
            else:
                return 0
        return tex_idx_map[k]

    v_dtype = np.dtype([("u", "<f4"), ("v", "<f4"), ("c", "<u4"), ("x", "<f4"), ("y", "<f4"), ("z", "<f4")])
    sun = np.array([0.35, 0.82, 0.45], dtype=np.float32)
    sun /= np.linalg.norm(sun)

    near_tris, far_tris = [], []
    for subs, tpos, trot, tscale in placed:
        rot = base.msb_rot_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tp = np.asarray(tpos, dtype=np.float64)
        for pos, uv, faces, t_hit in subs:
            qpos = ((pos * sc) @ rot.T + tp - center) * scale + offset
            qpos[:, 0] = -qpos[:, 0]
            tv = qpos[faces].astype(np.float32)
            tuv = uv[faces].astype(np.float32)
            cen = tv.mean(axis=1)
            dist_gz = np.linalg.norm(cen - g_pt, axis=1)
            rel = cen - g_pt
            along = rel[:, 0] * float(fwd[0]) + rel[:, 2] * float(fwd[2])
            side = np.abs(rel[:, 0] * float(-fwd[2]) + rel[:, 2] * float(fwd[0]))
            e0 = np.linalg.norm(tv[:, 1] - tv[:, 0], axis=1)
            e1 = np.linalg.norm(tv[:, 2] - tv[:, 1], axis=1)
            e2 = np.linalg.norm(tv[:, 0] - tv[:, 2], axis=1)
            ok_edge = np.maximum(np.maximum(e0, e1), e2) <= 42.0

            m_near = ok_edge & (dist_gz <= 42.0)
            m_far = ok_edge & (~m_near) & (along >= -15.0) & (along <= seg_len + 45.0) & (side <= 55.0)
            tid = get_tid(t_hit)
            if np.any(m_near):
                near_tris.append((tv[m_near], tuv[m_near], tid))
            if np.any(m_far):
                far_tris.append((tv[m_far], tuv[m_far], tid))

    buckets = {i: [] for i in range(16)}
    col_chunks = []

    def push_group(tv, tuv, tid):
        tv = tv[:, [0, 2, 1], :]
        tuv = tuv[:, [0, 2, 1], :]
        cr = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
        nlen = np.linalg.norm(cr, axis=1)
        ok = nlen > 1e-5
        if not np.any(ok):
            return
        tv, tuv, cr, nlen = tv[ok], tuv[ok], cr[ok], nlen[ok]
        nu = cr / nlen[:, None]
        # Cool desaturated moonlit Things Betwixt shading matching the screenshot
        sh = 0.28 + 0.62 * np.abs(nu @ sun)
        ri = np.clip((sh * 0.88 * 255.0).astype(np.uint32), 0, 255)
        gi = np.clip((sh * 0.94 * 255.0).astype(np.uint32), 0, 255)
        bi = np.clip((sh * 0.92 * 255.0).astype(np.uint32), 0, 255)
        abgr = (0xFF000000 | (bi << 16) | (gi << 8) | ri).astype(np.uint32)
        arr = np.empty((len(tv), 3), dtype=v_dtype)
        arr["u"] = tuv[:, :, 0]
        arr["v"] = 1.0 - tuv[:, :, 1]
        arr["c"] = abgr[:, None]
        arr["x"] = tv[:, :, 0]
        arr["y"] = tv[:, :, 1]
        arr["z"] = tv[:, :, 2]
        buckets[tid].append(arr.reshape(-1))
        fm = np.abs(nu[:, 1]) > 0.38
        if np.any(fm):
            col_chunks.append(tv[fm].reshape(-1).astype("<f4").tobytes())

    # 1) Keep gazebo medallion, pillars, and vines (skip tiny distant grass slivers that tank FPS)
    near_total = 0
    near_cap = 26000
    for tv, tuv, tid in near_tris:
        if near_total >= near_cap:
            break
        cr = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
        area = 0.5 * np.linalg.norm(cr, axis=1)
        dist = np.linalg.norm(tv.mean(axis=1) - g_pt, axis=1)
        keep = (dist <= 15.0) | (area >= 0.012)
        if not np.any(keep):
            continue
        tv_k, tuv_k, area_k = tv[keep], tuv[keep], area[keep]
        cen_key = np.round(tv_k.mean(axis=1) * 8.0).astype(np.int64)
        _, u = np.unique(cen_key, axis=0, return_index=True)
        take = u[:near_cap - near_total]
        if len(take) > 0:
            push_group(tv_k[take], tuv_k[take], tid)
            near_total += len(take)

    # 2) Reserve 38,000 tris evenly across 6 slices from gazebo edge -> bridge -> Old Fire Keepers' hut
    path_slices = [[] for _ in range(6)]
    for tv, tuv, tid in far_tris:
        cr = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
        area = 0.5 * np.linalg.norm(cr, axis=1)
        keep = area >= 0.008
        if not np.any(keep):
            continue
        tv_k, tuv_k, area_k = tv[keep], tuv[keep], area[keep]
        cen = tv_k.mean(axis=1)
        rel = cen - g_pt
        along = rel[:, 0] * float(fwd[0]) + rel[:, 2] * float(fwd[2])
        t_norm = np.clip((along - 12.0) / max(seg_len + 25.0, 1.0), 0.0, 0.9999)
        sidx = (t_norm * 6.0).astype(np.int32)
        for k in range(6):
            m = sidx == k
            if np.any(m):
                path_slices[k].append((tv_k[m], tuv_k[m], area_k[m], tid))

    per_slice = 38000 // 6
    far_total = 0
    for k in range(6):
        got = 0
        for tv_k, tuv_k, ar_k, tid in path_slices[k]:
            if got >= per_slice:
                break
            order = np.argsort(-ar_k)[:per_slice - got]
            if len(order) > 0:
                push_group(tv_k[order], tuv_k[order], tid)
                got += len(order)
                far_total += len(order)
    print(f"Path slices packed: gazebo={near_total} tris, walkway_to_hut={far_total} tris")

    vbuf, bbuf, cursor = bytearray(), bytearray(), 0
    for tid in range(len(tex_order)):
        if not buckets[tid]:
            continue
        flat = np.concatenate(buckets[tid])
        pos = 0
        while pos < len(flat):
            n = min(12000, len(flat) - pos)
            n -= n % 3
            if n <= 0:
                break
            vbuf += flat[pos:pos + n].tobytes()
            bbuf += struct.pack("<IIII", tid, cursor, n, 0)
            cursor += n
            pos += n

    cbuf = b"".join(col_chunks)
    col_count = len(cbuf) // 36
    tbuf = bytearray()
    for tp in tex_order:
        if tp != "__default__" and os.path.exists(tp):
            im = Image.open(tp).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
        else:
            im = Image.new("RGBA", (tex_size, tex_size), (82, 90, 88, 255))
        tbuf += im.tobytes()

    v_al, c_al, b_al = base.align16(bytes(vbuf)), base.align16(cbuf), base.align16(bytes(bbuf))
    v_off = 64
    c_off = v_off + len(v_al)
    b_off = c_off + len(c_al)
    t_off = b_off + len(b_al)
    # Dark charcoal-teal fog matching Things Betwixt screenshot (ABGR 0xFF1A1810, near 18, far 88)
    hdr = struct.pack(
        "<IIIffIIIIIIIIIII",
        base.PMAP_MAGIC, base.PMAP_VERSION, 0xFF1A1810,
        18.0, 88.0,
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
    print(f"Wrote {out_path}: {near_total} opening-ring tris, {cursor // 3} total tris, {col_count} floor tris, {len(bbuf) // 16} batches ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    main()
