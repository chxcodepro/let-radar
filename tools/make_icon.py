"""生成程序图标（按 Claude 风格效果图 B 里的样子）：暖黑圆角底 + 金色雷达（三道同心圆、指向右上的指针、圆头）。
输出 letradar/assets/icon.ico、icon.png、icon-256.png，以及界面用的 letradar/web/img/icon.png。"""
import pathlib

from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "letradar" / "assets"
WEB = ROOT / "letradar" / "web" / "img"
BG = (24, 23, 21, 255)
GOLD = (236, 190, 72, 255)
GOLD_HI = (248, 226, 140, 255)


def draw(size: int) -> Image.Image:
    S = size * 4  # 放大画再缩小，边缘更平滑
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad = S * 0.03
    d.rounded_rectangle([pad, pad, S - pad, S - pad], radius=S * 0.2, fill=BG)
    c = S / 2
    small = size <= 24
    rings = (0.33, 0.21) if small else (0.34, 0.245, 0.15)
    w = S * (0.07 if small else 0.042)
    for k in rings:
        r = S * k
        d.ellipse([c - r, c - r, c + r, c + r], outline=GOLD, width=int(w))
    # 指针：中心指向右上，末端一个圆头
    tip = (c + S * 0.21, c - S * 0.21)
    d.line([c, c, *tip], fill=GOLD, width=int(w * 1.5))
    br = S * (0.07 if small else 0.06)
    d.ellipse([tip[0] - br, tip[1] - br, tip[0] + br, tip[1] + br], fill=GOLD_HI)
    cr = S * (0.065 if small else 0.05)
    d.ellipse([c - cr, c - cr, c + cr, c + cr], fill=GOLD_HI)
    return im.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    WEB.mkdir(parents=True, exist_ok=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = [draw(s) for s in sizes]
    imgs[-1].save(OUT / "icon.ico", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    draw(64).save(OUT / "icon.png")
    draw(256).save(OUT / "icon-256.png")
    draw(128).save(WEB / "icon.png")
    print("ok", OUT, WEB)


if __name__ == "__main__":
    main()
