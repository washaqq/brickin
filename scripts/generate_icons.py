#!/usr/bin/env python3
"""Generate Inventory PWA icons (PNG + SVG) using only the Python standard library."""

from pathlib import Path
import struct
import zlib


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_rgba_png(width: int, height: int, rgba: bytearray) -> bytes:
    """Encode an RGBA bytearray into a valid PNG byte stream."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    raw = bytearray((stride + 1) * height)
    for y in range(height):
        src_start = y * stride
        dst_start = y * (stride + 1)
        raw[dst_start] = 0  # Filter type 0 (None)
        raw[dst_start + 1 : dst_start + 1 + stride] = rgba[src_start : src_start + stride]
    compressed = zlib.compress(bytes(raw), level=9)
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def _blend_pixel(buf: bytearray, idx: int, r: int, g: int, b: int, a: int) -> None:
    if a <= 0:
        return
    if a >= 255 or buf[idx + 3] == 0:
        buf[idx] = r
        buf[idx + 1] = g
        buf[idx + 2] = b
        buf[idx + 3] = a
        return
    inv_a = 255 - a
    da = buf[idx + 3]
    out_a = a + (da * inv_a + 127) // 255
    if out_a == 0:
        return
    buf[idx] = (r * a + buf[idx] * da * inv_a // 255 + out_a // 2) // out_a
    buf[idx + 1] = (g * a + buf[idx + 1] * da * inv_a // 255 + out_a // 2) // out_a
    buf[idx + 2] = (b * a + buf[idx + 2] * da * inv_a // 255 + out_a // 2) // out_a
    buf[idx + 3] = out_a


def fill_rect(
    buf: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: tuple[int, int, int, int],
) -> None:
    x0 = max(0, x0)
    y0 = max(0, y0)
    x1 = min(width, x1)
    y1 = min(height, y1)
    if x0 >= x1 or y0 >= y1:
        return
    r, g, b, a = color
    span = x1 - x0
    if a == 255:
        row_bytes = bytes((r, g, b, 255)) * span
        for y in range(y0, y1):
            start = (y * width + x0) * 4
            buf[start : start + span * 4] = row_bytes
    else:
        for y in range(y0, y1):
            row_base = y * width
            for x in range(x0, x1):
                _blend_pixel(buf, (row_base + x) * 4, r, g, b, a)


def fill_rounded_rect(
    buf: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    radius: int,
    color: tuple[int, int, int, int],
) -> None:
    if radius <= 0:
        fill_rect(buf, width, height, x0, y0, x1, y1, color)
        return
    radius = min(radius, (x1 - x0) // 2, (y1 - y0) // 2)
    # Center band
    fill_rect(buf, width, height, x0, y0 + radius, x1, y1 - radius, color)
    # Top and bottom rounded bands using scanline spans
    r_sq = radius * radius
    for dy in range(radius):
        dist_y = radius - dy - 0.5
        dx = int((r_sq - dist_y * dist_y) ** 0.5 + 0.5)
        inset = radius - dx
        # Top row
        fill_rect(buf, width, height, x0 + inset, y0 + dy, x1 - inset, y0 + dy + 1, color)
        # Bottom row
        fill_rect(buf, width, height, x0 + inset, y1 - dy - 1, x1 - inset, y1 - dy, color)


def render_icon(size: int, maskable: bool = False) -> bytearray:
    """Render the 2-stud red brick icon at the given square size."""
    buf = bytearray(size * size * 4)

    bg_color = (244, 246, 249, 255)      # #f4f6f9
    border_color = (211, 219, 229, 255)  # #d3dbe5
    shadow_color = (20, 28, 45, 38)      # subtle drop shadow
    outline_red = (140, 18, 18, 255)     # #8c1212
    brick_red = (217, 35, 35, 255)       # #d92323 (primary)
    stud_red = (229, 43, 43, 255)        # #e52b2b
    highlight_red = (249, 98, 98, 255)   # #f96262
    gloss_red = (238, 66, 66, 255)       # #ee4242
    shade_red = (176, 22, 22, 255)       # #b01616

    if maskable:
        # Full-bleed solid background for maskable icons
        fill_rect(buf, size, size, 0, 0, size, size, bg_color)
        scale = 0.80  # Keeps the entire brick safely inside the 80% safe-zone circle
    else:
        bg_radius = round(size * 0.19)
        pad = round(size * 0.03)
        stroke = max(2, round(size * 0.012))
        fill_rounded_rect(buf, size, size, pad, pad, size - pad, size - pad, bg_radius, border_color)
        fill_rounded_rect(
            buf,
            size,
            size,
            pad + stroke,
            pad + stroke,
            size - pad - stroke,
            size - pad - stroke,
            max(1, bg_radius - stroke),
            bg_color,
        )
        scale = 1.0

    # Brick dimensions (in pixels)
    body_w = round(size * 0.68 * scale)
    body_h = round(size * 0.36 * scale)
    stud_w = round(size * 0.20 * scale)
    stud_h = round(size * 0.11 * scale)
    total_h = body_h + stud_h

    cx = size // 2
    cy = size // 2
    body_x0 = cx - body_w // 2
    body_x1 = body_x0 + body_w
    top_y = cy - total_h // 2 + round(size * 0.01 * scale)
    body_y0 = top_y + stud_h
    body_y1 = body_y0 + body_h

    outline = max(2, round(size * 0.018 * scale))
    body_r = max(3, round(size * 0.035 * scale))
    stud_r = max(2, round(size * 0.025 * scale))

    # Drop shadow under the brick
    shadow_pad_x = round(size * 0.025 * scale)
    shadow_y0 = body_y1 - round(size * 0.015 * scale)
    shadow_y1 = body_y1 + round(size * 0.055 * scale)
    fill_rounded_rect(
        buf,
        size,
        size,
        body_x0 + shadow_pad_x,
        shadow_y0,
        body_x1 - shadow_pad_x,
        shadow_y1,
        max(2, round(size * 0.03 * scale)),
        shadow_color,
    )

    # Two studs positioned symmetrically on top of the brick
    stud_offset = round(body_w * 0.25)
    stud_centers = (cx - stud_offset, cx + stud_offset)
    for scx in stud_centers:
        sx0 = scx - stud_w // 2
        sx1 = sx0 + stud_w
        sy0 = top_y
        sy1 = body_y0 + outline  # Slight overlap into body outline

        # Stud outer border
        fill_rounded_rect(buf, size, size, sx0, sy0, sx1, sy1, stud_r, outline_red)
        # Stud inner fill
        fill_rounded_rect(
            buf,
            size,
            size,
            sx0 + outline,
            sy0 + outline,
            sx1 - outline,
            sy1,
            max(1, stud_r - outline // 2),
            stud_red,
        )
        # Stud top highlight
        hl_h = max(2, round(stud_h * 0.24))
        fill_rect(
            buf,
            size,
            size,
            sx0 + outline + max(1, outline // 2),
            sy0 + outline,
            sx1 - outline - max(1, outline // 2),
            sy0 + outline + hl_h,
            highlight_red,
        )
        # Stud right-edge shade
        sh_w = max(2, round(stud_w * 0.16))
        fill_rect(
            buf,
            size,
            size,
            sx1 - outline - sh_w,
            sy0 + outline + hl_h,
            sx1 - outline,
            body_y0,
            shade_red,
        )

    # Main brick body outer border
    fill_rounded_rect(buf, size, size, body_x0, body_y0, body_x1, body_y1, body_r, outline_red)

    # Main brick body fill
    ix0 = body_x0 + outline
    iy0 = body_y0 + outline
    ix1 = body_x1 - outline
    iy1 = body_y1 - outline
    inner_r = max(1, body_r - outline // 2)
    fill_rounded_rect(buf, size, size, ix0, iy0, ix1, iy1, inner_r, brick_red)

    # Top bevel highlight strip
    bevel_h = max(3, round(body_h * 0.12))
    fill_rect(buf, size, size, ix0 + inner_r, iy0, ix1 - inner_r, iy0 + bevel_h, highlight_red)

    # Upper-left gloss block for crisp depth
    gloss_y0 = iy0 + bevel_h + max(2, round(body_h * 0.08))
    gloss_y1 = gloss_y0 + max(3, round(body_h * 0.18))
    gloss_x0 = ix0 + round(body_w * 0.07)
    gloss_x1 = ix0 + round(body_w * 0.44)
    fill_rounded_rect(
        buf,
        size,
        size,
        gloss_x0,
        gloss_y0,
        gloss_x1,
        gloss_y1,
        max(2, round(size * 0.015 * scale)),
        gloss_red,
    )

    # Bottom shade band
    shade_h = max(4, round(body_h * 0.18))
    fill_rounded_rect(buf, size, size, ix0, iy1 - shade_h, ix1, iy1, inner_r, shade_red)
    # Square off the top of the bottom shade band so it blends cleanly
    fill_rect(buf, size, size, ix0, iy1 - shade_h, ix1, iy1 - max(1, shade_h // 2), shade_red)

    return buf


def generate_svg() -> str:
    """Return a clean SVG matching the rendered 2-stud red LEGO brick icon."""
    return """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="Inventory">
  <rect x="16" y="16" width="480" height="480" rx="96" fill="#f4f6f9" stroke="#d3dbe5" stroke-width="6"/>
  <rect x="96" y="346" width="320" height="36" rx="16" fill="#141c2d" fill-opacity="0.15"/>
  <!-- Left stud -->
  <g>
    <rect x="118" y="140" width="102" height="66" rx="13" fill="#e52b2b" stroke="#8c1212" stroke-width="9"/>
    <rect x="130" y="149" width="78" height="13" rx="5" fill="#f96262"/>
    <rect x="196" y="162" width="16" height="34" fill="#b01616"/>
  </g>
  <!-- Right stud -->
  <g>
    <rect x="292" y="140" width="102" height="66" rx="13" fill="#e52b2b" stroke="#8c1212" stroke-width="9"/>
    <rect x="304" y="149" width="78" height="13" rx="5" fill="#f96262"/>
    <rect x="370" y="162" width="16" height="34" fill="#b01616"/>
  </g>
  <!-- Main brick body -->
  <g>
    <rect x="82" y="196" width="348" height="184" rx="18" fill="#d92323" stroke="#8c1212" stroke-width="9"/>
    <rect x="104" y="205" width="304" height="20" rx="6" fill="#f96262"/>
    <rect x="114" y="240" width="128" height="30" rx="8" fill="#ee4242"/>
    <path d="M91 338 h330 v24 a9 9 0 0 1 -9 9 h-312 a9 9 0 0 1 -9 -9 z" fill="#b01616"/>
  </g>
</svg>
"""


def verify_png(path: Path, expected_w: int, expected_h: int) -> None:
    """Verify PNG signature, IHDR dimensions, color type, and IEND chunk."""
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError(f"{path}: invalid PNG signature")
    chunk_len, chunk_type = struct.unpack(">I4s", data[8:16])
    if chunk_type != b"IHDR" or chunk_len != 13:
        raise ValueError(f"{path}: missing or invalid IHDR chunk")
    w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", data[16:29])
    if (w, h) != (expected_w, expected_h):
        raise ValueError(f"{path}: expected {expected_w}x{expected_h}, got {w}x{h}")
    if bit_depth != 8 or color_type != 6:
        raise ValueError(f"{path}: expected 8-bit RGBA (6), got bit_depth={bit_depth}, color_type={color_type}")
    if b"IEND" not in data[-16:]:
        raise ValueError(f"{path}: missing IEND chunk")


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    icons_dir = repo_root / "public" / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)

    targets = [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("icon-maskable-512.png", 512, True),
    ]

    for filename, size, maskable in targets:
        out_path = icons_dir / filename
        pixels = render_icon(size, maskable=maskable)
        out_path.write_bytes(encode_rgba_png(size, size, pixels))
        verify_png(out_path, size, size)
        print(f"OK {out_path.relative_to(repo_root)} ({size}x{size} RGBA PNG, {out_path.stat().st_size} bytes)")

    svg_path = icons_dir / "icon.svg"
    svg_path.write_text(generate_svg(), encoding="utf-8")
    print(f"OK {svg_path.relative_to(repo_root)} ({svg_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
