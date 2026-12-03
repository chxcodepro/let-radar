"""把 Noto Serif SC 粗体裁成 GB2312 常用字 + 拉丁字母 + 常用符号，输出 woff2 到 letradar/web/fonts/。

用法：python tools/subset_font.py <NotoSerifSC-Bold.otf 的路径>
字体来源：https://github.com/notofonts/noto-cjk （SIL Open Font License 1.1）
"""
import pathlib
import sys

from fontTools import subset

OUT = pathlib.Path(__file__).resolve().parent.parent / "letradar" / "web" / "fonts"


def gb2312_chars() -> str:
    chars = []
    for hi in range(0xA1, 0xF8):
        for lo in range(0xA1, 0xFF):
            try:
                chars.append(bytes([hi, lo]).decode("gb2312"))
            except UnicodeDecodeError:
                pass
    return "".join(chars)


def main() -> None:
    src = sys.argv[1]
    OUT.mkdir(parents=True, exist_ok=True)
    text = gb2312_chars() + "".join(chr(c) for c in range(0x20, 0x7F)) + "€£¥￥→←↑↓·•–—…‘’“”「」『』《》〈〉【】（）！？：；，。、％＋－×÷≈≤≥°™®©"
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["kern", "liga", "palt", "halt", "vert", "locl"]
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.hinting = False
    font = subset.load_font(src, opts)
    sub = subset.Subsetter(opts)
    sub.populate(text=text)
    sub.subset(font)
    out = OUT / "NotoSerifSC-Bold.subset.woff2"
    subset.save_font(font, str(out), opts)
    (OUT / "OFL.txt").write_text(
        "Noto Serif SC (subset) — Copyright 2017-2022 Adobe (http://www.adobe.com/), with Reserved Font Name 'Source'.\n"
        "Licensed under the SIL Open Font License, Version 1.1: https://openfontlicense.org\n"
        "Source: https://github.com/notofonts/noto-cjk ; subset to GB2312 + Latin by tools/subset_font.py\n", encoding="utf-8")
    print("ok", out, out.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
