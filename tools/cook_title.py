import os
import struct
from PIL import Image

PTTL_MAGIC = 0x4C545450  # "PTTL"
PTTL_VERSION = 1

def crop_nonempty_alpha(im: Image.Image) -> Image.Image:
    im = im.convert("RGBA")
    bbox = im.getchannel("A").getbbox()
    return im.crop(bbox) if bbox else im

def fit_into_pow2(im: Image.Image, tex_w: int, tex_h: int, max_w: int, max_h: int):
    canvas = Image.new("RGBA", (tex_w, tex_h), (0, 0, 0, 0))
    sw, sh = im.size
    scale = min(max_w / max(sw, 1), max_h / max(sh, 1))
    dw = max(1, min(max_w, int(round(sw * scale))))
    dh = max(1, min(max_h, int(round(sh * scale))))
    resized = im.resize((dw, dh), Image.Resampling.LANCZOS)
    canvas.paste(resized, (0, 0))
    return canvas, dw, dh

def cook_title(tdir: str, out_path: str):
    logo_src = crop_nonempty_alpha(Image.open(os.path.join(tdir, r"FHD_Title-tpf\FHD_Title.dds")))
    bg_src = Image.open(os.path.join(tdir, r"Title-tpf\Title.dds")).convert("RGBA")

    # Fit original wide SOTFS logo cleanly inside 420x60 on a 512x64 libGU texture
    logo_tex, logo_dw, logo_dh = fit_into_pow2(logo_src, 512, 64, 420, 60)

    # Fit original Title.dds into top-left 480x272 of a 512x512 libGU texture
    bg_tex = Image.new("RGBA", (512, 512), (0, 0, 0, 255))
    bg_fit = bg_src.resize((480, 272), Image.Resampling.BILINEAR)
    bg_tex.paste(bg_fit, (0, 0))

    header = struct.pack(
        "<IIIIIIII",
        PTTL_MAGIC,
        PTTL_VERSION,
        512,
        512,
        512,
        64,
        logo_dw,
        logo_dh,
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(header)
        f.write(bg_tex.tobytes())
        f.write(logo_tex.tobytes())
    print(f"Wrote {out_path}: bg=512x512 (480x272 active), logo=512x64 ({logo_dw}x{logo_dh} active), bytes={os.path.getsize(out_path)}")

if __name__ == "__main__":
    cook_title(r"C:\ds2_raw\title\17-febnd-dcx", r"C:\dev\ds2psp\assets\title.pttl")
