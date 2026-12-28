import glob
import os
import re
import struct
import numpy as np
from PIL import Image
from soulstruct.flver.core import FLVER

def is_clean_diffuse_dds(path: str) -> bool:
    low = os.path.basename(path).lower()
    if not low.endswith("_d.dds"):
        return False
    try:
        arr = np.asarray(Image.open(path).convert("RGB").resize((32, 32)), dtype=np.float32)
        # Reject solid black/white placeholders and neon RGB channel masks
        if float(arr.std()) < 3.0:
            return False
        if float(arr.std(axis=2).mean()) > 34.0:
            return False
        return True
    except Exception:
        return False

def patch_cookers():
    zone_py = r"C:\dev\ds2psp\tools\cook_ds2_zone.py"
    zs = open(zone_py, "r").read()
    zs = zs.replace(
        'if low.endswith(("_n.dds", "_s.dds", "_r.dds", "_m.dds")):',
        'if not low.endswith("_d.dds"):',
    )
    open(zone_py, "w").write(zs)

    col_py = r"C:\dev\ds2psp\tools\cook_hkx_col.py"
    cs = open(col_py, "r").read()
    old_flip = (
        "    if abs(mean_pos) > 0.5 and (mean_pos * mean_ren) < 0.0:\n"
        "        q[:, :, 0] = -q[:, :, 0]\n"
        '        print("Matched negated X sign to test_a.pmap")'
    )
    new_flip = (
        "    # Match cook_ds2_zone.py exact X negation, then fine-align Y inside core playable bounds\n"
        "    q[:, :, 0] = -q[:, :, 0]\n"
        "    v_all = np.array(\n"
        '        [struct.unpack_from("<fff", verts_aligned, i * 24 + 12) for i in range(0, v_cnt, max(1, v_cnt // 4000))],\n'
        "        dtype=np.float64,\n"
        "    )\n"
        "    core = np.all(np.abs(v_all[:, [0, 2]]) < 240.0, axis=1)\n"
        "    if np.any(core):\n"
        "        v_core = v_all[core]\n"
        "        c_pts = q.reshape(-1, 3)\n"
        "        dy = float(np.median(v_core[:, 1]) - np.median(c_pts[:, 1]))\n"
        "        if 0.05 < abs(dy) < 25.0:\n"
        "            q[:, :, 1] += dy\n"
        '            print(f"Aligned OG Havok collision to loaded models (X=-X, dy={dy:+.2f})")\n'
        "        else:\n"
        '            print("Aligned OG Havok collision to loaded models (X=-X, dy=0.00)")'
    )
    if old_flip in cs:
        cs = cs.replace(old_flip, new_flip)
    open(col_py, "w").write(cs)

def rebake_player_textures(raw_dir: str, pmsh_path: str):
    if not os.path.exists(pmsh_path):
        print("Skipping player_f.pmsh (not found)")
        return
    raw = bytearray(open(pmsh_path, "rb").read())
    magic, ver, vcnt, tsz = struct.unpack_from("<IIII", raw, 0)
    if magic != 0x48534D50 or ver != 2:
        print("Unexpected player_f.pmsh version:", ver)
        return

    slot_prefixes = {0: "bd_", 1: "lg_", 2: "am_", 3: "fc_"}
    slot_fallbacks = {
        0: (102, 92, 82, 255),
        1: (76, 72, 70, 255),
        2: (116, 104, 92, 255),
        3: (198, 160, 138, 255),
    }

    all_dds = glob.glob(os.path.join(raw_dir, "**", "*.dds"), recursive=True)
    clean_dds = [p for p in all_dds if is_clean_diffuse_dds(p)]
    tile = tsz // 2
    atlas = Image.new("RGBA", (tsz, tsz), (120, 112, 104, 255))

    for sl in range(4):
        pref = slot_prefixes[sl]
        candidates = [p for p in clean_dds if pref in p.lower()]
        if not candidates and sl == 3:
            candidates = [p for p in clean_dds if "hd_" in p.lower()]
        if candidates:
            im = Image.open(candidates[0]).convert("RGBA").resize((tile, tile), Image.Resampling.BILINEAR)
            print(f"Player slot {sl} ({pref}): {os.path.basename(candidates[0])}")
        else:
            im = Image.new("RGBA", (tile, tile), slot_fallbacks[sl])
            print(f"Player slot {sl} ({pref}): clean fallback tone (no clean _d.dds found)")
        atlas.paste(im, ((sl % 2) * tile, (sl // 2) * tile))

    vbytes = vcnt * 24
    open(pmsh_path, "wb").write(bytes(raw[:16 + vbytes]) + atlas.tobytes())
    print(f"Updated {pmsh_path} ({vcnt // 3} tris, {tsz}x{tsz} atlas)")

if __name__ == "__main__":
    patch_cookers()
    rebake_player_textures(r"C:\ds2_raw\player_f", r"C:\dev\ds2psp\assets\player_f.pmsh")
