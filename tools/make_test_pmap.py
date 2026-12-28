import os
import struct

PMAP_MAGIC = 0x50414D50
PMAP_VERSION = 1

def align16(data: bytes) -> bytes:
    rem = len(data) % 16
    return data if rem == 0 else data + b"\x00" * (16 - rem)

def pack_quad(p0, p1, p2, p3, color, u_scale=1.0, v_scale=1.0):
    verts = [
        (0.0, 0.0, color, *p0),
        (u_scale, 0.0, color, *p1),
        (u_scale, v_scale, color, *p2),
        (0.0, 0.0, color, *p0),
        (u_scale, v_scale, color, *p2),
        (0.0, v_scale, color, *p3),
    ]
    return b"".join(struct.pack("<ffIfff", *v) for v in verts)

def make_checker(size: int, c1: int, c2: int) -> bytes:
    out = bytearray()
    for y in range(size):
        for x in range(size):
            c = c1 if ((x // 8 + y // 8) % 2 == 0) else c2
            out += struct.pack("<I", c)
    return bytes(out)

def write_pmap(path: str, fog_color: int, floor_c1: int, floor_c2: int,
               gate_color: int, target_map: str, spawn_xyz, spawn_yaw: float):
    verts = bytearray()
    # Floor: -10..10 in X and Z, Y = 0
    verts += pack_quad((-10, 0, -10), (10, 0, -10), (10, 0, 10), (-10, 0, 10),
                       0xFFFFFFFF, 6.0, 6.0)
    # Glowing doorway panel at Z = -9.5
    verts += pack_quad((-1.8, 0.0, -9.5), (1.8, 0.0, -9.5),
                       (1.8, 3.2, -9.5), (-1.8, 3.2, -9.5),
                       gate_color, 1.0, 1.0)
    # Side marker pillars
    verts += pack_quad((-2.3, 0.0, -9.4), (-1.8, 0.0, -9.4),
                       (-1.8, 3.5, -9.4), (-2.3, 3.5, -9.4),
                       0xFFCCCCCC, 1.0, 2.0)
    verts += pack_quad((1.8, 0.0, -9.4), (2.3, 0.0, -9.4),
                       (2.3, 3.5, -9.4), (1.8, 3.5, -9.4),
                       0xFFCCCCCC, 1.0, 2.0)

    vertex_count = len(verts) // 24
    col_bytes = b""
    trigger_bytes = struct.pack(
        "<3f3f32s3ff",
        -1.8, -0.5, -10.2,
        1.8, 3.2, -8.2,
        target_map.encode("ascii"),
        spawn_xyz[0], spawn_xyz[1], spawn_xyz[2],
        spawn_yaw,
    )
    tex_size = 64
    tex_bytes = make_checker(tex_size, floor_c1, floor_c2)

    header_size = 64  # 56-byte header padded to 16-byte boundary
    vertex_offset = header_size
    verts_aligned = align16(bytes(verts))
    col_offset = vertex_offset + len(verts_aligned)
    trigger_offset = col_offset + len(col_bytes)
    trig_aligned = align16(trigger_bytes)
    tex_offset = trigger_offset + len(trig_aligned)

    header = struct.pack(
        "<IIIffIIIIIIIII",
        PMAP_MAGIC,
        PMAP_VERSION,
        fog_color,
        8.0,
        28.0,
        vertex_count,
        0,
        1,
        tex_size,
        tex_size,
        vertex_offset,
        col_offset,
        trigger_offset,
        tex_offset,
    )
    header_aligned = align16(header)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(header_aligned)
        f.write(verts_aligned)
        f.write(col_bytes)
        f.write(trig_aligned)
        f.write(tex_bytes)

# Colors are ABGR (0xAABBGGRR) for PSP GU_COLOR_8888 / GU_PSM_8888
write_pmap(
    "assets/test_a.pmap",
    fog_color=0xFF426A8C,       # Warm dusk tint (Majula vibe)
    floor_c1=0xFF7A94A8,
    floor_c2=0xFF4F6475,
    gate_color=0xFFFFB040,      # Blue doorway -> Room B
    target_map="assets/test_b.pmap",
    spawn_xyz=(0.0, 1.6, 5.0),
    spawn_yaw=0.0,
)
write_pmap(
    "assets/test_b.pmap",
    fog_color=0xFF7A5636,       # Cool coastal blue (Heide vibe)
    floor_c1=0xFFC7BDAF,
    floor_c2=0xFF8A7E70,
    gate_color=0xFF40B8FF,      # Gold doorway -> Room A
    target_map="assets/test_a.pmap",
    spawn_xyz=(0.0, 1.6, 5.0),
    spawn_yaw=0.0,
)
print("Wrote assets/test_a.pmap and assets/test_b.pmap")

