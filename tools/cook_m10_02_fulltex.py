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
    out_path = r"C:\dev\ds2psp\assets\m10_02_fulltex.pmap"
    tex_size = 128
    max_tris = 260000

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

    # Put dark mossy ground first as slot 0 fallback so nothing ever turns bone/peach
    fallback_path = (
        dds_map.get("ground_01_d")
        or dds_map.get("ground_11_d")
        or dds_map.get("grass_00_d")
        or dds_files[0]
    )
    tex_order = [fallback_path]
    tex_idx_map = {fallback_path: 0}

    def get_tid(path):
        if not path:
            return 0
        if path not in tex_idx_map:
            tex_idx_map[path] = len(tex_order)
            tex_order.append(path)
        return tex_idx_map[path]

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
                stem = None
                mat = getattr(mesh, "material", None)
                for tx in (getattr(mat, "textures", None) or []):
                    st = os.path.splitext(os.path.basename(str(getattr(tx, "path", "")).replace("\\", "/")))[0].lower()
                    if st and not st.endswith(("_n", "_s", "_r", "_m")):
                        stem = st
                        break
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
                t_hit = dds_map.get(stem) if stem else None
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
    h_pt = np.array([-44.65, 3.08, -5.87], dtype=np.float32)
    seg = h_pt - g_pt
    seg_l2 = float(np.dot(seg, seg))

    chunks_tv, chunks_uv, chunks_tid, chunks_dist = [], [], [], []
    for subs, tpos, trot, tscale in placed:
        rot = base.msb_rot_matrix(*trot)
        sc = np.asarray(tscale, dtype=np.float64)
        tp = np.asarray(tpos, dtype=np.float64)
        for pos, uv, faces, t_hit in subs:
            qpos = ((pos * sc) @ rot.T + tp - center) * scale + offset
            qpos[:, 0] = -qpos[:, 0]
            tv = qpos[faces].astype(np.float32)
            tuv = uv[faces].astype(np.float32)
            e0 = np.linalg.norm(tv[:, 1] - tv[:, 0], axis=1)
            e1 = np.linalg.norm(tv[:, 2] - tv[:, 1], axis=1)
            e2 = np.linalg.norm(tv[:, 0] - tv[:, 2], axis=1)
            ok = np.maximum(np.maximum(e0, e1), e2) <= 46.0
            if not np.any(ok):
                continue
            tv, tuv = tv[ok], tuv[ok]
            cen = tv.mean(axis=1)
            t_proj = np.clip(((cen - g_pt) @ seg) / seg_l2, 0.0, 1.0)[:, None]
            d_path = np.linalg.norm(cen - (g_pt + t_proj * seg), axis=1)
            keep = d_path <= 88.0
            if not np.any(keep):
                continue
            tv, tuv, d_path = tv[keep], tuv[keep], d_path[keep]
            tid = get_tid(t_hit)
            chunks_tv.append(tv)
            chunks_uv.append(tuv)
            chunks_tid.append(np.full(len(tv), tid, dtype=np.int32))
            chunks_dist.append(d_path)

    all_tv = np.concatenate(chunks_tv, axis=0)
    all_uv = np.concatenate(chunks_uv, axis=0)
    all_tid = np.concatenate(chunks_tid)
    all_dist = np.concatenate(chunks_dist)

    all_cen = all_tv.mean(axis=1)
    gz_exact = np.nonzero(np.linalg.norm(all_cen - g_pt, axis=1) <= 15.0)[0]
    outside = np.nonzero(np.linalg.norm(all_cen - g_pt, axis=1) > 15.0)[0]
    out_key = np.round(all_cen[outside] * 8.0).astype(np.int64)
    _, u_rel = np.unique(out_key, axis=0, return_index=True)
    out_uniq = outside[u_rel]
    rest_cap = max(0, max_tris - len(gz_exact))
    rest_pick = out_uniq[np.argsort(all_dist[out_uniq])[:rest_cap]]
    sel = np.concatenate([gz_exact, rest_pick])
    print(f'Gazebo exact verbatim tris (r<=15): {len(gz_exact)} | corridor tris: {len(rest_pick)}')

    v_dtype = np.dtype([("u", "<f4"), ("v", "<f4"), ("c", "<u4"), ("x", "<f4"), ("y", "<f4"), ("z", "<f4")])
    sun = np.array([0.35, 0.82, 0.45], dtype=np.float32)
    sun /= np.linalg.norm(sun)

    vbuf, bbuf, col_chunks, cursor = bytearray(), bytearray(), [], 0
    for tid in range(len(tex_order)):
        m = sel[all_tid[sel] == tid]
        if len(m) == 0:
            continue
        tv = all_tv[m][:, [0, 2, 1], :]
        tuv = all_uv[m][:, [0, 2, 1], :]
        cr = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
        nlen = np.linalg.norm(cr, axis=1)
        ok = nlen > 1e-5
        if not np.any(ok):
            continue
        tv, tuv, cr, nlen = tv[ok], tuv[ok], cr[ok], nlen[ok]
        nu = cr / nlen[:, None]
        sh = 0.30 + 0.65 * np.abs(nu @ sun)
        ri = np.clip((sh * 0.86 * 255.0).astype(np.uint32), 0, 255)
        gi = np.clip((sh * 0.96 * 255.0).astype(np.uint32), 0, 255)
        bi = np.clip((sh * 0.88 * 255.0).astype(np.uint32), 0, 255)
        abgr = (0xFF000000 | (bi << 16) | (gi << 8) | ri).astype(np.uint32)
        arr = np.empty((len(tv), 3), dtype=v_dtype)
        arr["u"] = tuv[:, :, 0]
        arr["v"] = 1.0 - tuv[:, :, 1]
        arr["c"] = abgr[:, None]
        arr["x"] = tv[:, :, 0]
        arr["y"] = tv[:, :, 1]
        arr["z"] = tv[:, :, 2]
        flat = arr.reshape(-1)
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
        fm = np.abs(nu[:, 1]) > 0.38
        if np.any(fm):
            col_chunks.append(tv[fm].reshape(-1).astype("<f4").tobytes())

    # Append front entrance door o02_0300_0000 at (-44.65, 3.08, -5.87) on its wood texture slot
    door_path = r"C:\ds2_raw\hut_door\o02_0300-bnd\o02_0300.flv"
    if os.path.exists(door_path):
        wood_tid = get_tid(dds_map.get("wood03_d") or dds_map.get("wood04_d"))
        dflv = FLVER.from_path(door_path)
        drot = base.msb_rot_matrix(0.0, 42.0, 0.0)
        dtp = np.array([-44.65, 3.08, -5.87], dtype=np.float64)
        dv = bytearray()
        for mesh in dflv.meshes:
            mv = mesh.vertices
            if len(mv) == 0:
                continue
            mp = np.nan_to_num(np.asarray(mv["position"], dtype=np.float64)[:, :3], nan=0.0)
            muv = (
                np.nan_to_num(np.asarray(mv["uv_0"], dtype=np.float64)[:, :2], nan=0.0)
                if "uv_0" in (mv.dtype.names or ())
                else np.zeros((len(mp), 2), dtype=np.float64)
            )
            wp = (mp * 1.3309) @ drot.T
            wp[:, 0] = -wp[:, 0]
            wp += dtp
            for fs in mesh.face_sets:
                for a, b, c in fs.triangulate(True):
                    if a == b or b == c or a == c or max(a, b, c) >= len(wp):
                        continue
                    for k in (a, c, b):
                        dv += struct.pack("<ffIfff", float(muv[k, 0]), float(1.0 - muv[k, 1]), 0xFFC0B6A8, float(wp[k, 0]), float(wp[k, 1]), float(wp[k, 2]))
        d_vcnt = len(dv) // 24
        d_vcnt -= d_vcnt % 3
        if d_vcnt > 0:
            vbuf += dv[:d_vcnt * 24]
            bbuf += struct.pack("<IIII", wood_tid, cursor, d_vcnt, 0)
            cursor += d_vcnt

    tbuf = bytearray()
    for tp in tex_order:
        if tp and os.path.exists(tp):
            im = Image.open(tp).convert("RGBA").resize((tex_size, tex_size), Image.Resampling.BILINEAR)
        else:
            im = Image.new("RGBA", (tex_size, tex_size), (52, 66, 48, 255))
        tbuf += im.tobytes()

    cbuf = b"".join(col_chunks)
    v_al, c_al, b_al = base.align16(bytes(vbuf)), base.align16(cbuf), base.align16(bytes(bbuf))
    v_off = 64
    c_off = v_off + len(v_al)
    b_off = c_off + len(c_al)
    t_off = b_off + len(b_al)
    hdr = struct.pack(
        "<IIIffIIIIIIIIIII",
        base.PMAP_MAGIC, base.PMAP_VERSION, 0xFF1A1810,
        14.0, 52.0,
        cursor, len(cbuf) // 36, len(bbuf) // 16, len(tex_order), tex_size,
        v_off, c_off, b_off, t_off,
        0, 0,
    )
    with open(out_path, "wb") as f:
        f.write(hdr)
        f.write(v_al)
        f.write(c_al)
        f.write(b_al)
        f.write(tbuf)
    print(f"Wrote {out_path}: {cursor // 3} tris, {len(tex_order)} separate material textures, {len(bbuf) // 16} batches ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    main()
