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
    out_path = r"C:\dev\ds2psp\assets\m10_02_corridor.pmap"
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

    g_pt = np.array([119.93, -7.97, -83.66], dtype=np.float64)
    h_pt = np.array([-55.22, 4.54, -4.61], dtype=np.float64)
    seg = h_pt - g_pt
    seg_len = float(np.linalg.norm(seg[[0, 2]]))
    fwd = np.array([seg[0] / seg_len, 0.0, seg[2] / seg_len], dtype=np.float64)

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
    sun = np.array([0.45, 0.72, 0.52], dtype=np.float32)
    sun /= np.linalg.norm(sun)
    buckets = {i: [] for i in range(16)}
    col_chunks = []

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
            rel = cen - g_pt.astype(np.float32)
            along = rel[:, 0] * float(fwd[0]) + rel[:, 2] * float(fwd[2])
            side = np.abs(rel[:, 0] * float(-fwd[2]) + rel[:, 2] * float(fwd[0]))
            e0 = np.linalg.norm(tv[:, 1] - tv[:, 0], axis=1)
            e1 = np.linalg.norm(tv[:, 2] - tv[:, 1], axis=1)
            e2 = np.linalg.norm(tv[:, 0] - tv[:, 2], axis=1)
            keep = (
                (along >= -45.0)
                & (along <= seg_len + 65.0)
                & (side <= 65.0)
                & (np.maximum(np.maximum(e0, e1), e2) <= 48.0)
            )
            if not np.any(keep):
                continue
            tv = tv[keep][:, [0, 2, 1], :]
            tuv = tuv[keep][:, [0, 2, 1], :]
            cr = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
            nlen = np.linalg.norm(cr, axis=1)
            ok = nlen > 1e-5
            if not np.any(ok):
                continue
            tv, tuv, cr, nlen = tv[ok], tuv[ok], cr[ok], nlen[ok]
            nu = cr / nlen[:, None]
            sh = 0.40 + 0.60 * np.abs(nu @ sun)
            ri = np.clip((sh * 255.0).astype(np.uint32), 0, 255)
            gi = np.clip((sh * 0.96 * 255.0).astype(np.uint32), 0, 255)
            bi = np.clip((sh * 0.90 * 255.0).astype(np.uint32), 0, 255)
            abgr = (0xFF000000 | (bi << 16) | (gi << 8) | ri).astype(np.uint32)

            arr = np.empty((len(tv), 3), dtype=v_dtype)
            arr["u"] = tuv[:, :, 0]
            arr["v"] = 1.0 - tuv[:, :, 1]
            arr["c"] = abgr[:, None]
            arr["x"] = tv[:, :, 0]
            arr["y"] = tv[:, :, 1]
            arr["z"] = tv[:, :, 2]
            buckets[get_tid(t_hit)].append(arr.reshape(-1))

            floor_mask = np.abs(nu[:, 1]) > 0.38
            if np.any(floor_mask):
                col_chunks.append(tv[floor_mask].reshape(-1).astype("<f4").tobytes())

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
            im = Image.new("RGBA", (tex_size, tex_size), (112, 106, 94, 255))
        tbuf += im.tobytes()

    v_al, c_al, b_al = base.align16(bytes(vbuf)), base.align16(cbuf), base.align16(bytes(bbuf))
    v_off = 64
    c_off = v_off + len(v_al)
    b_off = c_off + len(c_al)
    t_off = b_off + len(b_al)
    hdr = struct.pack(
        "<IIIffIIIIIIIIIII",
        base.PMAP_MAGIC, base.PMAP_VERSION, 0xFF3A2C24,
        55.0, 260.0,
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
    print(f"Corridor {out_path}: {cursor // 3} tris, {col_count} floor tris, {len(bbuf) // 16} batches, {len(tex_order)} textures ({os.path.getsize(out_path) // 1024} KiB)")

if __name__ == "__main__":
    main()
