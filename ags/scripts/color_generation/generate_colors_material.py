#!/usr/bin/env python3
import argparse
import math
import json
from PIL import Image
try:
    from materialyoucolor.quantize import QuantizeCelebi
    from materialyoucolor.score.score import Score
    from materialyoucolor.hct import Hct
    from materialyoucolor.dynamiccolor.material_dynamic_colors import MaterialDynamicColors
    from materialyoucolor.utils.color_utils import (rgba_from_argb, argb_from_rgb, argb_from_rgba)
    from materialyoucolor.utils.math_utils import (sanitize_degrees_double, difference_degrees, rotation_direction)
    HAVE_MATERIAL_YOU = True
except (ImportError, ModuleNotFoundError):
    HAVE_MATERIAL_YOU = False
import colorsys

parser = argparse.ArgumentParser(description='Color generation script')
parser.add_argument('--path', type=str, default=None, help='generate colorscheme from image')
parser.add_argument('--size', type=int , default=128 , help='bitmap image size')
parser.add_argument('--color', type=str, default=None, help='generate colorscheme from color')
parser.add_argument('--mode', type=str, choices=['dark', 'light'], default='dark', help='dark or light mode')
parser.add_argument('--scheme', type=str, default='vibrant', help='material scheme to use')
parser.add_argument('--smart', action='store_true', default=False, help='decide scheme type based on image color')
parser.add_argument('--strategy', type=str, choices=['dominant', 'score'], default='dominant', help='color selection strategy: "dominant" (most repeated colors) or "score" (Google Material Score)')
parser.add_argument('--rank', type=int, default=1, help='pick the N-th most frequent color (default: 1)')
parser.add_argument('--transparency', type=str, choices=['opaque', 'transparent'], default='opaque', help='enable transparency')
parser.add_argument('--termscheme', type=str, default=None, help='JSON file containg the terminal scheme for generating term colors')
parser.add_argument('--harmony', type=float , default=0.8, help='(0-1) Color hue shift towards accent')
parser.add_argument('--harmonize_threshold', type=float , default=100, help='(0-180) Max threshold angle to limit color hue shift')
parser.add_argument('--term_fg_boost', type=float , default=0.35, help='Make terminal foreground more different from the background')
parser.add_argument('--blend_bg_fg', action='store_true', default=False, help='Shift terminal background or foreground towards accent')
parser.add_argument('--cache', type=str, default=None, help='file path to store the generated color')
parser.add_argument('--debug', action='store_true', default=False, help='debug mode')
args = parser.parse_args()

if HAVE_MATERIAL_YOU:
    rgba_to_hex = lambda rgba: "#{:02X}{:02X}{:02X}".format(rgba[0], rgba[1], rgba[2])
    argb_to_hex = lambda argb: "#{:02X}{:02X}{:02X}".format(*map(round, rgba_from_argb(argb)))
    hex_to_argb = lambda hex_code: argb_from_rgb(int(hex_code[1:3], 16), int(hex_code[3:5], 16), int(hex_code[5:], 16))
    display_color = lambda rgba : "\x1B[38;2;{};{};{}m{}\x1B[0m".format(rgba[0], rgba[1], rgba[2], "\x1b[7m   \x1b[7m")

def hex_to_rgb_float(hex_str: str):
    hex_str = hex_str.lstrip('#')
    return tuple(int(hex_str[i:i+2], 16) / 255.0 for i in (0, 2, 4))

def rgb_float_to_hex(r: float, g: float, b: float) -> str:
    return '#{:02X}{:02X}{:02X}'.format(
        max(0, min(255, round(r * 255))),
        max(0, min(255, round(g * 255))),
        max(0, min(255, round(b * 255)))
    )

def hsl_to_hex(h: float, s: float, l: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return rgb_float_to_hex(r, g, b)

def extract_dominant_color_pil(image_path: str, cache_path: str = None) -> str:
    try:
        img = Image.open(image_path)
        if getattr(img, 'format', None) == "GIF":
            img.seek(1)
        img = img.convert('RGB')
        small = img.resize((32, 32), Image.Resampling.BOX)
        colors = small.getcolors(32 * 32)
        if not colors:
            return "#00D9FC"
        sorted_colors = sorted(colors, key=lambda x: x[0], reverse=True)
        for count, (r, g, b) in sorted_colors:
            h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            if 0.08 < l < 0.92 and s >= 0.10:
                hex_color = rgb_float_to_hex(r / 255.0, g / 255.0, b / 255.0)
                if cache_path:
                    try:
                        with open(cache_path, 'w') as f:
                            f.write(hex_color)
                    except OSError:
                        pass
                return hex_color
        top_rgb = sorted_colors[0][1]
        hex_color = rgb_float_to_hex(top_rgb[0] / 255.0, top_rgb[1] / 255.0, top_rgb[2] / 255.0)
        if cache_path:
            try:
                with open(cache_path, 'w') as f:
                    f.write(hex_color)
            except OSError:
                pass
        return hex_color
    except Exception:
        return "#00D9FC"

def build_fallback_material_palette(base_hex: str, darkmode: bool = True):
    r, g, b = hex_to_rgb_float(base_hex)
    h, l, s = colorsys.rgb_to_hls(r, g, b)

    hp = h
    hs = (h + 0.05) % 1.0
    ht = (h + 0.15) % 1.0
    hn = h

    sp = min(s, 0.85)
    ss = s * 0.45
    st = s * 0.55
    sn = min(s * 0.12, 0.08)

    palette = {}
    if darkmode:
        palette['primary'] = hsl_to_hex(hp, sp, 0.75)
        palette['onPrimary'] = hsl_to_hex(hp, sp, 0.15)
        palette['primaryContainer'] = hsl_to_hex(hp, sp, 0.28)
        palette['onPrimaryContainer'] = hsl_to_hex(hp, sp, 0.90)
        palette['inversePrimary'] = hsl_to_hex(hp, sp, 0.40)

        palette['secondary'] = hsl_to_hex(hs, ss, 0.75)
        palette['onSecondary'] = hsl_to_hex(hs, ss, 0.15)
        palette['secondaryContainer'] = hsl_to_hex(hs, ss, 0.28)
        palette['onSecondaryContainer'] = hsl_to_hex(hs, ss, 0.90)

        palette['tertiary'] = hsl_to_hex(ht, st, 0.75)
        palette['onTertiary'] = hsl_to_hex(ht, st, 0.15)
        palette['tertiaryContainer'] = hsl_to_hex(ht, st, 0.28)
        palette['onTertiaryContainer'] = hsl_to_hex(ht, st, 0.90)

        palette['background'] = hsl_to_hex(hn, sn, 0.06)
        palette['onBackground'] = hsl_to_hex(hn, sn, 0.90)
        palette['surface'] = hsl_to_hex(hn, sn, 0.06)
        palette['surfaceDim'] = hsl_to_hex(hn, sn, 0.06)
        palette['surfaceBright'] = hsl_to_hex(hn, sn, 0.24)
        palette['surfaceContainerLowest'] = hsl_to_hex(hn, sn, 0.04)
        palette['surfaceContainerLow'] = hsl_to_hex(hn, sn, 0.10)
        palette['surfaceContainer'] = hsl_to_hex(hn, sn, 0.12)
        palette['surfaceContainerHigh'] = hsl_to_hex(hn, sn, 0.17)
        palette['surfaceContainerHighest'] = hsl_to_hex(hn, sn, 0.22)
        palette['onSurface'] = hsl_to_hex(hn, sn, 0.90)
        palette['surfaceVariant'] = hsl_to_hex(hn, sn * 1.5, 0.27)
        palette['onSurfaceVariant'] = hsl_to_hex(hn, sn * 1.5, 0.78)
        palette['inverseSurface'] = hsl_to_hex(hn, sn, 0.90)
        palette['inverseOnSurface'] = hsl_to_hex(hn, sn, 0.18)
        palette['outline'] = hsl_to_hex(hn, sn * 1.5, 0.55)
        palette['outlineVariant'] = hsl_to_hex(hn, sn * 1.5, 0.27)
        palette['shadow'] = '#000000'
        palette['scrim'] = '#000000'
        palette['surfaceTint'] = palette['primary']

        palette['error'] = '#FFB4AB'
        palette['onError'] = '#690005'
        palette['errorContainer'] = '#93000A'
        palette['onErrorContainer'] = '#FFDAD6'

        palette['primaryFixed'] = hsl_to_hex(hp, sp, 0.90)
        palette['primaryFixedDim'] = hsl_to_hex(hp, sp, 0.75)
        palette['onPrimaryFixed'] = hsl_to_hex(hp, sp, 0.10)
        palette['onPrimaryFixedVariant'] = hsl_to_hex(hp, sp, 0.28)
        palette['secondaryFixed'] = hsl_to_hex(hs, ss, 0.90)
        palette['secondaryFixedDim'] = hsl_to_hex(hs, ss, 0.75)
        palette['onSecondaryFixed'] = hsl_to_hex(hs, ss, 0.10)
        palette['onSecondaryFixedVariant'] = hsl_to_hex(hs, ss, 0.28)
        palette['tertiaryFixed'] = hsl_to_hex(ht, st, 0.90)
        palette['tertiaryFixedDim'] = hsl_to_hex(ht, st, 0.75)
        palette['onTertiaryFixed'] = hsl_to_hex(ht, st, 0.10)
        palette['onTertiaryFixedVariant'] = hsl_to_hex(ht, st, 0.28)

        palette['success'] = '#B5CCBA'
        palette['onSuccess'] = '#213528'
        palette['successContainer'] = '#374B3E'
        palette['onSuccessContainer'] = '#D1E9D6'
    else:
        palette['primary'] = hsl_to_hex(hp, sp, 0.40)
        palette['onPrimary'] = '#FFFFFF'
        palette['primaryContainer'] = hsl_to_hex(hp, sp, 0.90)
        palette['onPrimaryContainer'] = hsl_to_hex(hp, sp, 0.15)
        palette['inversePrimary'] = hsl_to_hex(hp, sp, 0.75)

        palette['secondary'] = hsl_to_hex(hs, ss, 0.40)
        palette['onSecondary'] = '#FFFFFF'
        palette['secondaryContainer'] = hsl_to_hex(hs, ss, 0.90)
        palette['onSecondaryContainer'] = hsl_to_hex(hs, ss, 0.15)

        palette['tertiary'] = hsl_to_hex(ht, st, 0.40)
        palette['onTertiary'] = '#FFFFFF'
        palette['tertiaryContainer'] = hsl_to_hex(ht, st, 0.90)
        palette['onTertiaryContainer'] = hsl_to_hex(ht, st, 0.15)

        palette['background'] = hsl_to_hex(hn, sn, 0.98)
        palette['onBackground'] = hsl_to_hex(hn, sn, 0.10)
        palette['surface'] = hsl_to_hex(hn, sn, 0.98)
        palette['surfaceDim'] = hsl_to_hex(hn, sn, 0.87)
        palette['surfaceBright'] = hsl_to_hex(hn, sn, 0.98)
        palette['surfaceContainerLowest'] = '#FFFFFF'
        palette['surfaceContainerLow'] = hsl_to_hex(hn, sn, 0.96)
        palette['surfaceContainer'] = hsl_to_hex(hn, sn, 0.94)
        palette['surfaceContainerHigh'] = hsl_to_hex(hn, sn, 0.92)
        palette['surfaceContainerHighest'] = hsl_to_hex(hn, sn, 0.90)
        palette['onSurface'] = hsl_to_hex(hn, sn, 0.10)
        palette['surfaceVariant'] = hsl_to_hex(hn, sn * 1.5, 0.90)
        palette['onSurfaceVariant'] = hsl_to_hex(hn, sn * 1.5, 0.30)
        palette['inverseSurface'] = hsl_to_hex(hn, sn, 0.20)
        palette['inverseOnSurface'] = hsl_to_hex(hn, sn, 0.95)
        palette['outline'] = hsl_to_hex(hn, sn * 1.5, 0.50)
        palette['outlineVariant'] = hsl_to_hex(hn, sn * 1.5, 0.80)
        palette['shadow'] = '#000000'
        palette['scrim'] = '#000000'
        palette['surfaceTint'] = palette['primary']

        palette['error'] = '#BA1A1A'
        palette['onError'] = '#FFFFFF'
        palette['errorContainer'] = '#FFDAD6'
        palette['onErrorContainer'] = '#410002'

        palette['primaryFixed'] = hsl_to_hex(hp, sp, 0.90)
        palette['primaryFixedDim'] = hsl_to_hex(hp, sp, 0.75)
        palette['onPrimaryFixed'] = hsl_to_hex(hp, sp, 0.10)
        palette['onPrimaryFixedVariant'] = hsl_to_hex(hp, sp, 0.28)
        palette['secondaryFixed'] = hsl_to_hex(hs, ss, 0.90)
        palette['secondaryFixedDim'] = hsl_to_hex(hs, ss, 0.75)
        palette['onSecondaryFixed'] = hsl_to_hex(hs, ss, 0.10)
        palette['onSecondaryFixedVariant'] = hsl_to_hex(hs, ss, 0.28)
        palette['tertiaryFixed'] = hsl_to_hex(ht, st, 0.90)
        palette['tertiaryFixedDim'] = hsl_to_hex(ht, st, 0.75)
        palette['onTertiaryFixed'] = hsl_to_hex(ht, st, 0.10)
        palette['onTertiaryFixedVariant'] = hsl_to_hex(ht, st, 0.28)

        palette['success'] = '#4F6354'
        palette['onSuccess'] = '#FFFFFF'
        palette['successContainer'] = '#D1E8D5'
        palette['onSuccessContainer'] = '#0C1F13'

    palette['primary_paletteKeyColor'] = hsl_to_hex(hp, sp, 0.5)
    palette['secondary_paletteKeyColor'] = hsl_to_hex(hs, ss, 0.5)
    palette['tertiary_paletteKeyColor'] = hsl_to_hex(ht, st, 0.5)
    palette['neutral_paletteKeyColor'] = hsl_to_hex(hn, sn, 0.5)
    palette['neutral_variant_paletteKeyColor'] = hsl_to_hex(hn, sn * 1.5, 0.5)
    return palette

def calculate_optimal_size (width: int, height: int, bitmap_size: int) -> (int, int):
    image_area = width * height;
    bitmap_area = bitmap_size ** 2
    scale = math.sqrt(bitmap_area/image_area) if image_area > bitmap_area else 1
    new_width = round(width * scale)
    new_height = round(height * scale)
    if new_width == 0:
        new_width = 1
    if new_height == 0:
        new_height = 1
    return new_width, new_height

def harmonize (design_color: int, source_color: int, threshold: float = 35, harmony: float = 0.5) -> int:
    from_hct = Hct.from_int(design_color)
    to_hct = Hct.from_int(source_color)
    difference_degrees_ = difference_degrees(from_hct.hue, to_hct.hue)
    rotation_degrees = min(difference_degrees_ * harmony, threshold)
    output_hue = sanitize_degrees_double(
        from_hct.hue + rotation_degrees * rotation_direction(from_hct.hue, to_hct.hue)
    )
    return Hct.from_hct(output_hue, from_hct.chroma, from_hct.tone).to_int()

def boost_chroma_tone (argb: int, chroma: float = 1, tone: float = 1) -> int:
    hct = Hct.from_int(argb)
    return Hct.from_hct(hct.hue, hct.chroma * chroma, hct.tone * tone).to_int()

darkmode = (args.mode == 'dark')
transparent = (args.transparency == 'transparent')

if not HAVE_MATERIAL_YOU:
    base_hex = None
    if args.color is not None:
        base_hex = args.color if args.color.startswith('#') else f'#{args.color}'
    elif args.path is not None:
        base_hex = extract_dominant_color_pil(args.path, args.cache)
    if not base_hex:
        base_hex = "#00D9FC"

    if args.cache is not None:
        try:
            with open(args.cache, 'w') as file:
                file.write(base_hex)
        except OSError:
            pass

    material_colors = build_fallback_material_palette(base_hex, darkmode)
    term_colors = {}

    termscheme_path = args.termscheme
    if not termscheme_path or not os.path.exists(termscheme_path):
        def_path = os.path.expanduser('~/.config/ags/scripts/templates/terminal/scheme-base.json')
        if os.path.exists(def_path):
            termscheme_path = def_path

    if termscheme_path and os.path.exists(termscheme_path):
        try:
            with open(termscheme_path, 'r') as f:
                ts_data = json.loads(f.read())
            term_source_colors = ts_data['dark' if darkmode else 'light']
            for color, val in term_source_colors.items():
                term_colors[color] = val
        except Exception:
            pass

    if args.blend_bg_fg:
        if 'surfaceContainerLow' in material_colors:
            term_colors['term0'] = material_colors['surfaceContainerLow']
        if 'onSurface' in material_colors:
            term_colors['term15'] = material_colors['onSurface']

    print(f"$darkmode: {'true' if darkmode else 'false'};")
    print(f"$transparent: {'true' if transparent else 'false'};")
    for color, code in material_colors.items():
        print(f"${color}: {code};")
    for color, code in term_colors.items():
        print(f"${color}: {code};")
    sys.exit(0)

if args.path is not None:
    image = Image.open(args.path)

    if image.format == "GIF":
        image.seek(1)

    if image.mode in ["L", "P"]:
        image = image.convert('RGB')
    wsize, hsize = image.size
    wsize_new, hsize_new = calculate_optimal_size(wsize, hsize, args.size)
    if wsize_new < wsize or hsize_new < hsize:
        image = image.resize((wsize_new, hsize_new), Image.Resampling.BICUBIC)
    colors = QuantizeCelebi(list(image.getdata()), 128)
    sorted_colors = sorted(colors.items(), key=lambda item: item[1], reverse=True)
    total_pixels = sum(colors.values())

    if args.strategy == 'score':
        argb = Score.score(colors)[0]
    else:
        # Dominant strategy: read the colors that repeat the most in the image
        def pick_dominant_color(sorted_cols, total_px, smart=True, rank=1):
            if not sorted_cols:
                return 0xFF000000
            if not smart or rank > 1:
                idx = min(max(0, rank - 1), len(sorted_cols) - 1)
                return sorted_cols[idx][0]

            candidates = []
            for c_argb, count in sorted_cols:
                c_hct = Hct.from_int(c_argb)
                pct = (count / total_px) * 100
                candidates.append((c_argb, count, pct, c_hct))

            top_argb, top_count, top_pct, top_hct = candidates[0]
            # If the #1 color has non-extreme tone (between 3 and 97) or visible chroma, use it:
            if (3 < top_hct.tone < 97) or top_hct.chroma >= 3:
                return top_argb

            # If the #1 color is pure black/white (e.g. letterbox void), search for the most
            # frequent color with actual chroma that appears significantly (>= 5% of pixels):
            for c_argb, count, pct, c_hct in candidates[1:10]:
                if pct >= 5.0 and c_hct.chroma >= 4:
                    return c_argb

            return top_argb

        argb = pick_dominant_color(sorted_colors, total_pixels, smart=args.smart, rank=args.rank)

    if args.cache is not None:
        with open(args.cache, 'w') as file:
            file.write(argb_to_hex(argb))
    hct = Hct.from_int(argb)
    if(args.smart):
        if(hct.chroma < 20):
            args.scheme = 'neutral'
elif args.color is not None:
    argb = hex_to_argb(args.color)
    hct = Hct.from_int(argb)

if args.scheme == 'fruitsalad':
    from materialyoucolor.scheme.scheme_fruit_salad import SchemeFruitSalad as Scheme
elif args.scheme == 'expressive':
    from materialyoucolor.scheme.scheme_expressive import SchemeExpressive as Scheme
elif args.scheme == 'monochrome':
    from materialyoucolor.scheme.scheme_monochrome import SchemeMonochrome as Scheme
elif args.scheme == 'rainbow':
    from materialyoucolor.scheme.scheme_rainbow import SchemeRainbow as Scheme
elif args.scheme == 'tonalspot':
    from materialyoucolor.scheme.scheme_tonal_spot import SchemeTonalSpot as Scheme
elif args.scheme == 'neutral':
    from materialyoucolor.scheme.scheme_neutral import SchemeNeutral as Scheme
elif args.scheme == 'fidelity':
    from materialyoucolor.scheme.scheme_fidelity import SchemeFidelity as Scheme
elif args.scheme == 'content':
    from materialyoucolor.scheme.scheme_content import SchemeContent as Scheme
elif args.scheme == 'vibrant':
    from materialyoucolor.scheme.scheme_vibrant import SchemeVibrant as Scheme
else:
    from schemes.scheme_morevibrant import SchemeMoreVibrant as Scheme

# Generate
scheme = Scheme(hct, darkmode, 0.0)

material_colors = {}
term_colors = {}

for color in vars(MaterialDynamicColors).keys():
    color_name = getattr(MaterialDynamicColors, color)
    if hasattr(color_name, "get_hct"):
        rgba = color_name.get_hct(scheme).to_rgba()
        material_colors[color] = rgba_to_hex(rgba)

# Extended material
if darkmode == True:
    material_colors['success'] = '#B5CCBA'
    material_colors['onSuccess'] = '#213528'
    material_colors['successContainer'] = '#374B3E'
    material_colors['onSuccessContainer'] = '#D1E9D6'
else:
    material_colors['success'] = '#4F6354'
    material_colors['onSuccess'] = '#FFFFFF'
    material_colors['successContainer'] = '#D1E8D5'
    material_colors['onSuccessContainer'] = '#0C1F13'

# Terminal Colors
if args.termscheme is not None:
    with open(args.termscheme, 'r') as f:
        json_termscheme = f.read()
    term_source_colors = json.loads(json_termscheme)['dark' if darkmode else 'light']

    primary_color_argb = hex_to_argb(material_colors['primary'])
    for color, val in term_source_colors.items():
        if(args.scheme == 'monochrome') :
            term_colors[color] = val
            continue
        if args.blend_bg_fg and color == "term0":
            harmonized = boost_chroma_tone(hex_to_argb(material_colors['surfaceContainerLow']), 1.2, 0.95)
        elif args.blend_bg_fg and color == "term15":
            harmonized = boost_chroma_tone(hex_to_argb(material_colors['onSurface']), 3, 1)
        else:
            harmonized = harmonize(hex_to_argb(val), primary_color_argb, args.harmonize_threshold, args.harmony)
            harmonized = boost_chroma_tone(harmonized, 1, 1 + (args.term_fg_boost * (1 if darkmode else -1)))
        term_colors[color] = argb_to_hex(harmonized)

if args.debug == False:
    print(f"$darkmode: {'true' if darkmode else 'false'};")
    print(f"$transparent: {'true' if transparent else 'false'};")
    for color, code in material_colors.items():
        print(f"${color}: {code};")
    for color, code in term_colors.items():
        print(f"${color}: {code};")
else:
    if args.path is not None:
        print('\n--------------Image properties-----------------')
        print(f"Image size: {wsize} x {hsize}")
        print(f"Resized image: {wsize_new} x {hsize_new}")
        print('\n-----------Top Most Repeated Colors------------')
        for i, (c_argb, count) in enumerate(sorted_colors[:5]):
            pct = (count / total_pixels) * 100
            c_rgba = rgba_from_argb(c_argb)
            c_hct = Hct.from_int(c_argb)
            print(f"#{i+1}: {display_color(c_rgba)} {argb_to_hex(c_argb)} | {count:5d} px ({pct:5.1f}%) | chroma: {c_hct.chroma:4.1f} | tone: {c_hct.tone:4.1f}")
    print('\n---------------Selected color------------------')
    print(f"Dark mode: {darkmode}")
    print(f"Scheme: {args.scheme}")
    print(f"Accent color: {display_color(rgba_from_argb(argb))} {argb_to_hex(argb)}")
    print(f"HCT: {hct.hue:.2f}  {hct.chroma:.2f}  {hct.tone:.2f}")
    print('\n---------------Material colors-----------------')
    for color, code in material_colors.items():
        rgba = rgba_from_argb(hex_to_argb(code))
        print(f"{color.ljust(32)} : {display_color(rgba)}  {code}")
    print('\n----------Harmonize terminal colors------------')
    for color, code in term_colors.items():
        rgba = rgba_from_argb(hex_to_argb(code))
        code_source = term_source_colors[color]
        rgba_source = rgba_from_argb(hex_to_argb(code_source))
        print(f"{color.ljust(6)} : {display_color(rgba_source)} {code_source} --> {display_color(rgba)} {code}")
    print('-----------------------------------------------')
