import glob
import math
import os
import struct
import sys
import numpy as np
from soulstruct.flver.core import FLVER

PMAP_MAGIC = 0x50414D50
PMAP_VERSION = 2

def align16(data: bytes) -> bytes:
    rem = len(data) % 16
    return data if rem == 0 else data + b"\x00" * (16 - rem)

def read_u16z(d: bytes, off: int) -> str:
    end = off
    while end + 1 < len(d) and d[end:end + 2] != b"\x00\x00":
        end += 2
    return d[off:end].decode("utf-16le", errors="replace")

def parse_msb2_parts(msb_path: str):
    d = open(msb_path, "rb").read()
    pos = 0x10
    models, parts = [], []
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
                mkey = models[model_idx].split(".")[0] if 0 <= model_idx < len(models) else pname.split("_")[0].lower()
                if mkey.startswith("m"):
                    parts.append((mkey, (px, py, pz), (rx, ry, rz), (sx, sy, sz)))
        if next_off <= pos or next_off >= len(d):
            break
        pos = next_off
    return parts

def euler_deg_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float64)
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float64)
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float64)
    return my @ mx @ mz

def compute_zone_transform(zone_dir: str, msb_name: str):
    parts = parse_msb2_parts(os.path.join(zone_dir, msb_name))
    flvs = {}
    for ext in ("*.flv", "*.flv.dcx"):
        for p in glob.glob(os.path.join(zone_dir, "**", ext), recursive=True):
            k = os.path.basename(p).lower().split(".")[0]
            flvs.setdefault(k, p)
    cache = {}
    all_pts = []
    for key, tpos, trot, tscale in parts:
        if key not in flvs:
            continue
        if key not in cache:
            flv = FLVER.from_path(flvs[key])
            arrs = [np.asarray(m.vertices["position"], dtype=np.float64)[:, :3] for m in flv.meshes if len(m.vertices) > 0]
            cache[key] = np.vstack(arrs) if arrs else None
        pts = cache[key]
        if pts is None:
            continue
        pts = np.nan_to_num(pts, nan=0.0, posinf=0.0, neginf=0.0)
        rot_m = euler_deg_matrix(*trot)
        all_pts.append((pts * np.asarray(tscale)) @ rot_m.T + np.asarray(tpos))
    pts = np.vstack(all_pts)
    lo = np.percentile(pts, 20, axis=0)
    hi = np.percentile(pts, 80, axis=0)
    center = 0.5 * (lo + hi)
    span = float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0))
    return center, 188.1 / span

def extract_hkx_triangles(hkx_path: str):
    d = open(hkx_path, "rb").read()
    if d[:4] != b"W\xe0\xe0W":
        return []
    base = d.index(b"__classnames__")
    cn_abs = struct.unpack_from("<I", d, base + 20)[0]
    cn_end = cn_abs + struct.unpack_from("<I", d, base + 24)[0]
    data_sec = base + 0x80
    d_abs, loc_rel, glo_rel, vir_rel, exp_rel = struct.unpack_from("<5I", d, data_sec + 20)
    data = d[d_abs:d_abs + loc_rel]

    local_fix = {}
    for off in range(d_abs + loc_rel, d_abs + glo_rel, 8):
        src, dst = struct.unpack_from("<II", d, off)
        if src != 0xFFFFFFFF:
            local_fix[src] = dst

    subparts = []
    for off in range(d_abs + vir_rel, d_abs + exp_rel - 11, 12):
        obj_off, sec_idx, name_off = struct.unpack_from("<III", d, off)
        if obj_off == 0xFFFFFFFF:
            continue
        cname_raw = d[cn_abs + name_off:cn_end].split(b"\x00", 1)[0]
        if b"MeshSubpartStorage" in cname_raw:
            subparts.append(obj_off)

    tris = []
    for obj in subparts:
        arrays = []
        for field in range(obj, min(obj + 0x80, len(data) - 16), 8):
            if field in local_fix:
                dst = local_fix[field]
                sz, cap = struct.unpack_from("<II", data, field + 8)
                if 0 < sz < 200000 and (cap & 0x3FFFFFFF) >= sz:
                    arrays.append((dst, sz))
        verts = None
        idx16 = None
        idx32 = None
        for dst, sz in arrays:
            if verts is None and sz >= 3 and dst + sz * 16 <= len(data):
                arr = np.frombuffer(data, dtype=np.float32, count=sz * 4, offset=dst).reshape(sz, 4)
                if np.all(np.isfinite(arr[:, :3])) and np.max(np.abs(arr[:, :3])) < 1e5:
                    verts = arr[:, :3].astype(np.float64)
                    continue
            if verts is not None and sz >= 3 and sz % 3 == 0:
                if idx16 is None and dst + sz * 2 <= len(data):
                    cand16 = np.frombuffer(data, dtype=np.uint16, count=sz, offset=dst)
                    if int(cand16.max()) < len(verts):
                        idx16 = cand16.astype(np.int32).reshape(-1, 3)
                        continue
                if idx32 is None and dst + sz * 4 <= len(data):
                    cand32 = np.frombuffer(data, dtype=np.uint32, count=sz, offset=dst)
                    if int(cand32.max()) < len(verts):
                        idx32 = cand32.astype(np.int32).reshape(-1, 3)
        faces = idx16 if idx16 is not None else idx32
        if verts is not None and faces is not None and len(faces) > 0:
            tris.append(verts[faces])
    return tris

def main():
    hkx_dir = sys.argv[1] if len(sys.argv) > 1 else r"C:\ds2_raw\m10_31_col\l10_31_00_00-hkxbhd"
    pmap_path = sys.argv[2] if len(sys.argv) > 2 else r"C:\dev\ds2psp\assets\test_a.pmap"
    zone_dir = sys.argv[3] if len(sys.argv) > 3 else r"C:\ds2_raw\m10_31"
    msb_name = sys.argv[4] if len(sys.argv) > 4 else "m10_31_00_00.msb"

    center, scale = compute_zone_transform(zone_dir, msb_name)
    offset = np.array([0.0, 0.0, -24.0], dtype=np.float64)

    hkx_files = sorted(p for p in glob.glob(os.path.join(hkx_dir, "*.hkx")) if not p.endswith(".xml"))
    all_tris = []
    for path in hkx_files:
        all_tris.extend(extract_hkx_triangles(path))
    if not all_tris:
        raise SystemExit(f"No collision triangles extracted from {hkx_dir}")
    tris = np.concatenate(all_tris, axis=0)

    raw = open(pmap_path, "rb").read()
    hdr = list(struct.unpack_from("<IIIffIIIIIIIIIII", raw, 0))
    if hdr[0] != PMAP_MAGIC or hdr[1] != PMAP_VERSION:
        raise SystemExit("Expected PMAP v2 file.")
    v_cnt, v_off, b_cnt, b_off, t_off = hdr[5], hdr[10], hdr[12], hdr[13], hdr[13]
    verts_aligned = raw[v_off:hdr[11]]
    batches_aligned = raw[hdr[12]:hdr[13]]
    tex_blob = raw[hdr[13]:]

    # Auto-match current X sign inside test_a.pmap so restored/mirrored state always aligns
    render_xs = np.array([struct.unpack_from("<f", verts_aligned, i * 24 + 12)[0] for i in range(0, v_cnt, max(1, v_cnt // 500))])
    q = (tris - center) * scale + offset
    mean_pos = float(np.mean(q[:, :, 0]))
    mean_ren = float(np.mean(render_xs))
    # Match cook_ds2_zone.py exact X negation, then fine-align Y inside core playable bounds
    q[:, :, 0] = -q[:, :, 0]
    v_all = np.array(
        [struct.unpack_from("<fff", verts_aligned, i * 24 + 12) for i in range(0, v_cnt, max(1, v_cnt // 4000))],
        dtype=np.float64,
    )
    core = np.all(np.abs(v_all[:, [0, 2]]) < 240.0, axis=1)
    if np.any(core):
        v_core = v_all[core]
        c_pts = q.reshape(-1, 3)
        dy = float(np.median(v_core[:, 1]) - np.median(c_pts[:, 1]))
        if 0.05 < abs(dy) < 25.0:
            q[:, :, 1] += dy
            print(f"Aligned OG Havok collision to loaded models (X=-X, dy={dy:+.2f})")
        else:
            print("Aligned OG Havok collision to loaded models (X=-X, dy=0.00)")

    cbuf = bytearray()
    col_count = 0
    for tri in q:
        n = np.cross(tri[1] - tri[0], tri[2] - tri[0])
        nlen = float(np.linalg.norm(n))
        if nlen < 1e-6:
            continue
        if abs(float(n[1]) / nlen) > 0.35:
            cbuf += struct.pack(
                "<9f",
                float(tri[0, 0]), float(tri[0, 1]), float(tri[0, 2]),
                float(tri[1, 0]), float(tri[1, 1]), float(tri[1, 2]),
                float(tri[2, 0]), float(tri[2, 1]), float(tri[2, 2]),
            )
            col_count += 1

    cols_aligned = align16(bytes(cbuf))
    col_offset = v_off + len(verts_aligned)
    batch_offset = col_offset + len(cols_aligned)
    tex_offset = batch_offset + len(batches_aligned)
    hdr[6] = col_count
    hdr[11] = col_offset
    hdr[12] = batch_offset
    hdr[13] = tex_offset
    new_hdr = align16(struct.pack("<IIIffIIIIIIIIIII", *hdr))
    with open(pmap_path, "wb") as f:
        f.write(new_hdr)
        f.write(verts_aligned)
        f.write(cols_aligned)
        f.write(batches_aligned)
        f.write(tex_blob)
    print(f"Injected {col_count} real DS2 floor collision tris from {len(hkx_files)} .hkx files into {pmap_path}")

if __name__ == "__main__":
    main()
