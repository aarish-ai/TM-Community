"""Generate Truth Mirror OpenGraph 1200x630 social preview image."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def get_font(font_name: str, size: int):
    try:
        return ImageFont.truetype(font_name, size)
    except OSError:
        try:
            return ImageFont.truetype("arial.ttf", size)
        except OSError:
            return ImageFont.load_default()


def generate_og_image(output_path: Path):
    width, height = 1200, 630
    bg_color = (11, 15, 23)  # #0b0f17
    cyan_accent = (0, 229, 255)  # #00e5ff
    text_color = (255, 255, 255)  # white
    subtext_color = (156, 163, 175)  # #9ca3af
    border_color = (31, 41, 55)  # #1f2937
    badge_bg = (13, 37, 56)  # subtle dark cyan
    badge_border = (0, 180, 216)

    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    # Outer border
    draw.rectangle([(20, 20), (width - 20, height - 20)], outline=border_color, width=2)
    # Accent top border bar
    draw.rectangle([(20, 20), (width - 20, 26)], fill=cyan_accent)

    # Fonts
    title_font = get_font("arialbd.ttf", 64)
    subtitle_font = get_font("arial.ttf", 32)
    badge_font = get_font("arialbd.ttf", 20)

    # Badge: "One Claim · Three Perspectives"
    badge_text = "One Claim · Three Perspectives"
    badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    badge_w = badge_bbox[2] - badge_bbox[0]
    badge_h = badge_bbox[3] - badge_bbox[1]

    badge_x = (width - badge_w) // 2
    badge_y = 190
    pad_x = 24
    pad_y = 10

    draw.rounded_rectangle(
        [(badge_x - pad_x, badge_y - pad_y), (badge_x + badge_w + pad_x, badge_y + badge_h + pad_y)],
        radius=16,
        fill=badge_bg,
        outline=badge_border,
        width=1,
    )
    draw.text((badge_x, badge_y - 2), badge_text, fill=cyan_accent, font=badge_font)

    # Title: "TRUTH MIRROR"
    title_text = "TRUTH MIRROR"
    title_bbox = draw.textbbox((0, 0), title_text, font=title_font)
    title_w = title_bbox[2] - title_bbox[0]
    title_x = (width - title_w) // 2
    title_y = 270
    draw.text((title_x, title_y), title_text, fill=text_color, font=title_font)

    # Decorative underline for title
    line_w = 120
    draw.line([((width - line_w) // 2, 360), ((width + line_w) // 2, 360)], fill=cyan_accent, width=3)

    # Subtitle: "Geopolitical Intelligence Engine"
    sub_text = "Geopolitical Intelligence Engine"
    sub_bbox = draw.textbbox((0, 0), sub_text, font=subtitle_font)
    sub_w = sub_bbox[2] - sub_bbox[0]
    sub_x = (width - sub_w) // 2
    sub_y = 395
    draw.text((sub_x, sub_y), sub_text, fill=subtext_color, font=subtitle_font)

    # Bottom footer / domain
    domain_font = get_font("arial.ttf", 22)
    domain_text = "truth-mirror.net"
    domain_bbox = draw.textbbox((0, 0), domain_text, font=domain_font)
    domain_w = domain_bbox[2] - domain_bbox[0]
    domain_x = (width - domain_w) // 2
    draw.text((domain_x, 540), domain_text, fill=(107, 114, 128), font=domain_font)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, "PNG", optimize=True)
    print(f"Generated OG image at {output_path} ({width}x{height})")


if __name__ == "__main__":
    target = Path("static/og/truth-mirror-og.png")
    generate_og_image(target)
