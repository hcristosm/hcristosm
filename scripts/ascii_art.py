"""O que o header e as imagens dos projetos têm em comum: a fonte do ASCII, as cores de cada tema,
as cenas de cada animal (enquadramento, ritmo, bolhas) e a conversão de um quadro em linhas de SVG.

Cada cena é um animal de swim.py nadando, visto em três quartos de frente, com bolhas passando para
trás. No tema escuro o brilho vira caractere denso e cor clara; no claro é tinta no papel, então a
sombra é que fica densa e escura.
"""
import math
import random
from html import escape
from pathlib import Path

import swim

ROOT = Path(__file__).resolve().parent.parent

LFS, LCW, LLH = 7.5, 4.5, 8.9      # fonte do ASCII: tamanho, largura de coluna, altura de linha
# (uma cena pode trazer a sua em `font`)
RAMP = ".,-~:;=!*#$@"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"

# classes de cor: d* dorso e w* pele branca (da sombra para a luz), b* bolhas
THEMES = {
    "dark": dict(fg="#e6edf3", dim="#8b949e", blue="#79c0ff", colors={
        "d0": "#316dca", "d1": "#4493f8", "d2": "#79c0ff", "d3": "#cae8ff",
        "w0": "#8b949e", "w1": "#c9d1d9", "w2": "#ffffff",
        "b0": "#58a6ff", "b1": "#a5d6ff"}),
    "light": dict(fg="#1f2328", dim="#59636e", blue="#0969da", colors={
        "d0": "#0a3069", "d1": "#0550ae", "d2": "#0969da", "d3": "#218bff",
        "w0": "#57606a", "w1": "#6e7781", "w2": "#8c959f",
        "b0": "#54aeff", "b1": "#0969da"}),
}

# enquadramento (largura do mundo, centro vertical), grade, ritmo e bolhas de cada cena.
# white_ink: tinta da pele branca no tema claro (base, quanto a sombra soma); a beluga é toda branca
# e sumiria no papel com pouca tinta. colors: troca de cores de um tema só nesta cena.
SCENES = {
    # o header é só a baleia, na largura toda da coluna do README (cerca de 830 px). Grade grossa, com
    # fonte maior: menos texto por quadro, e o detalhe vem do modelo. As bolhas andam só metade da
    # largura por volta, em dois grupos iguais, para uma batida só já fechar o ciclo.
    "humpback": dict(cols=132, rows=38, x_range=(-1.24, 0.96), y_center=-0.07, period=3.2, n=32,
                     bubbles=6, bubble_groups=2, strokes=1, cheap_swap=True, font=(10.4, 6.25, 11.6),
                     density=0.85, contrast=1.2, edges=True, ss=(6, 4),
                     white_ink=(0.12, 0.55), colors={"dark": {"eye": "#ffffff"}, "light": {"eye": "#010409"}}),
    "orca": dict(cols=73, rows=25, x_range=(-0.95, 0.95), y_center=0.05, period=1.6, n=32,
                 bubbles=7, white_ink=(0.08, 0.5),
                 # orca é preta e branca: grafite no lugar do azul, e as manchas brancas mais claras
                 colors={"dark": {"d0": "#3d444d", "d1": "#59636e", "d2": "#7d8590", "d3": "#9198a1",
                                  "w0": "#d1d9e0", "w1": "#eef1f4", "w2": "#ffffff"},
                         "light": {"d0": "#010409", "d1": "#1f2328", "d2": "#32383f", "d3": "#59636e",
                                   "w0": "#6e7781", "w1": "#8c959f", "w2": "#afb8c1"}}),
    "beluga": dict(cols=73, rows=25, x_range=(-0.95, 0.95), y_center=0.05, period=2.2, n=32,
                   bubbles=7, white_ink=(0.22, 0.62)),
    # krill é rosado e translúcido: o corpo em salmão e os olhos quase pretos
    "krill": dict(cols=73, rows=25, x_range=(-0.95, 0.95), y_center=0.02, period=1.0, n=32,
                  bubbles=7, white_ink=(0.75, 0.25),
                  colors={"dark": {"d0": "#c4432b", "d1": "#ec6547", "d2": "#ff9b80", "d3": "#ffcdbf",
                                   "w0": "#1f2328", "w1": "#32383f", "w2": "#59636e"},
                          "light": {"d0": "#6e1606", "d1": "#a40e26", "d2": "#d1242f", "d3": "#fa4549",
                                    "w0": "#010409", "w1": "#1f2328", "w2": "#32383f"}}),
    # vaquita é cinza de barriga clara, com o olho e os lábios escuros
    "vaquita": dict(cols=73, rows=25, x_range=(-1.10, 0.92), y_center=0.05, period=1.4, n=32,
                    bubbles=7, cheap_swap=True, white_ink=(0.08, 0.5),
                    colors={"dark": {"d0": "#424a53", "d1": "#656d76", "d2": "#8c959f", "d3": "#afb8c1",
                                     "w0": "#d1d9e0", "w1": "#eef1f4", "w2": "#ffffff"},
                            "light": {"d0": "#1f2328", "d1": "#454c54", "d2": "#59636e", "d3": "#7d8590",
                                      "w0": "#8c959f", "w1": "#a3adb8", "w2": "#afb8c1"}}),
}
STROKES = 2  # batidas de cauda por volta da animação


def font(sc):
    return sc.get("font", (LFS, LCW, LLH))


def strokes(sc):
    return sc.get("strokes", STROKES)


def y_range(sc):
    wpc = (sc["x_range"][1] - sc["x_range"][0]) / sc["cols"]
    _, cw, lh = font(sc)
    half = sc["rows"] * wpc * lh / cw / 2
    return sc["y_center"] - half, sc["y_center"] + half


def loop_seconds(name):
    return SCENES[name]["period"] * strokes(SCENES[name])


DENSITY = 0.6  # < 1 puxa os tons médios para os caracteres mais cheios (#, $, @): silhueta mais densa


# caracteres do contorno e quanto cada um cobre da célula, em 3 linhas x 2 colunas
EDGES = {"d": (0, 1, 1, 1, 1, 1), "b": (1, 0, 1, 1, 1, 1), "P": (1, 1, 1, 1, 1, 0), "9": (1, 1, 1, 1, 0, 1),
         "a": (0, 0, 1, 1, 1, 1), "_": (0, 0, 0, 0, 1, 1), ".": (0, 0, 0, 0, .5, .5), "Y": (1, 1, 1, 1, 0, 0),
         '"': (1, 1, 0, 0, 0, 0), "'": (.5, .5, 0, 0, 0, 0), "/": (0, 1, .5, .5, 1, 0), "\\": (1, 0, .5, .5, 0, 1),
         "J": (0, 1, 0, 1, 1, 1), "L": (1, 0, 1, 0, 1, 1), "F": (1, 1, 1, 0, 1, 0), "7": (1, 1, 0, 1, 0, 1)}


def edge_char(shape):
    """O caractere cujo desenho mais se parece com o pedaço do animal que cai na célula."""
    flat = [v for row in shape for v in row]
    return min(EDGES, key=lambda ch: sum((a - b) ** 2 for a, b in zip(EDGES[ch], flat)))


def ramp(v, density=DENSITY):
    v = max(0.0, v) ** density
    return RAMP[min(len(RAMP) - 1, int(v * len(RAMP)))]


def bubbles(name, i):
    """Posição das bolhas no quadro i: andam para a esquerda e sobem um pouco, fechando o ciclo."""
    sc = SCENES[name]
    rnd = random.Random(name)
    out = {}
    groups = sc.get("bubble_groups", 1)
    span = sc["cols"] / groups
    for _ in range(sc["bubbles"]):
        c0, r0 = rnd.uniform(0, sc["cols"]), rnd.uniform(2, sc["rows"] - 2)
        ch, cl = rnd.choice([("o", "b0"), ("°", "b1"), (".", "b0"), ("O", "b1"), ("o", "b1")])
        wob = rnd.uniform(0, 2 * math.pi)
        u = i / sc["n"]
        r = int(round(r0 - 1.5 * math.sin(2 * math.pi * u + wob)))
        if 0 <= r < sc["rows"]:
            for g in range(groups):
                out[(r, int((c0 + (g - u) * span) % sc["cols"]))] = (ch, cl)
    return out


def frame_cells(name, i):
    """Grade de (caractere no tema escuro, caractere no tema claro, classe de cor) do quadro i."""
    sc = SCENES[name]
    R = swim.render(swim.ANIMALS[name], (strokes(sc) * i / sc["n"]) % 1, sc["cols"], sc["rows"], sc["x_range"], y_range(sc),
                    sc.get("ss", (3, 2)))
    bub = bubbles(name, i)
    base, shade = sc["white_ink"]
    dens, contrast = sc.get("density", DENSITY), sc.get("contrast", 1)
    # o olho é um caractere só, na célula que mais pega dele
    eye = max(((R["eye"][r, c], r, c) for r in range(sc["rows"]) for c in range(sc["cols"])))
    grid = []
    for r in range(sc["rows"]):
        line = []
        for c in range(sc["cols"]):
            cov = R["cov"][r, c]
            if eye[0] > 0 and (r, c) == eye[1:]:
                line.append(("@", "@", "eye"))
            elif cov >= (0.2 if sc.get("edges") else 0.3):
                edge = 1 if sc.get("edges") else min(1, 0.4 + cov)
                b = R["bright"][r, c] * edge
                if R["white"][r, c] >= 0.5:
                    chars = ramp(b, dens), ramp((base + shade * (1 - b)) * edge, dens)
                    cl = "w" + str(min(2, int(b * 3)))
                else:
                    b **= contrast
                    chars = ramp(b, dens), ramp((0.45 + 0.55 * (1 - b)) * edge, dens)
                    cl = "d" + str(min(3, int(b * 4)))
                if sc.get("edges") and cov < 0.85:
                    chars = (edge_char(R["shape"][r, c]),) * 2
                line.append((*chars, cl))
            elif (r, c) in bub:
                ch, cl = bub[(r, c)]
                line.append((ch, ch, cl))
            else:
                line.append((" ", " ", None))
        grid.append(line)
    return grid


def line_svg(cells, x, y, theme, cw=LCW):
    """Uma linha de texto com um <tspan> por trecho da mesma cor. textLength trava a largura,
    para o desenho não desalinhar quando o sistema usa outra fonte monoespaçada."""
    k = 0 if theme == "dark" else 1
    runs, cur, buf = [], None, ""
    for cell in cells:
        ch, cl = cell[k], cell[2] or cur
        if cl != cur and buf:
            runs.append((buf, cur))
            buf = ""
        cur = cl
        buf += ch
    if buf:
        runs.append((buf, cur))
    while runs and not runs[-1][0].strip():
        runs.pop()
    if not runs:
        return ""
    runs[-1] = (runs[-1][0].rstrip(), runs[-1][1])
    n = sum(len(t) for t, _ in runs)
    spans = "".join(f'<tspan class="{c}">{escape(t)}</tspan>' if c else escape(t) for t, c in runs)
    return f'<text x="{x}" y="{y:.2f}" textLength="{n * cw:.1f}" lengthAdjust="spacing">{spans}</text>'


def frames_svg(name, frames, theme, x0, y0):
    """Os quadros, um <g> cada; uma animação CSS mostra um por vez."""
    T = loop_seconds(name)
    n = SCENES[name]["n"]
    _, cw, lh = font(SCENES[name])
    return "".join(
        f'<g class="fr" style="animation-delay:{i * T / n:.3f}s">'
        + "".join(line_svg(line, x0, y0 + r * lh, theme, cw) for r, line in enumerate(fr)) + "</g>"
        for i, fr in enumerate(frames))


def style(name, theme, extra=""):
    T = loop_seconds(name)
    n = SCENES[name]["n"]
    palette = {**THEMES[theme]["colors"], **SCENES[name].get("colors", {}).get(theme, {})}
    if SCENES[name].get("cheap_swap"):
        # visibility em vez de opacity: quadro escondido não é pintado (com opacity o navegador compõe
        # todos, o tempo todo). Quem pede menos movimento vê só o primeiro quadro.
        swap = (f".fr {{ visibility: hidden; animation: frf {T:.1f}s steps(1) infinite; }}\n"
                f"@keyframes frf {{ 0% {{ visibility: visible; }} {100 / n:.3f}%, 100% {{ visibility: hidden; }} }}\n"
                "@media (prefers-reduced-motion: reduce) { .fr { animation: none; } .fr:first-of-type { visibility: visible; } }")
    else:
        swap = (f".fr {{ opacity: 0; animation: frf {T:.1f}s steps(1) infinite; }}\n"
                f"@keyframes frf {{ 0% {{ opacity: 1; }} {100 / n:.3f}% {{ opacity: 0; }} 100% {{ opacity: 0; }} }}")
    colors = "".join(f".{k}{{fill:{v}}}" for k, v in palette.items())
    return f'''<style>
text {{ font-family: {MONO}; font-size: {font(SCENES[name])[0]}px; font-weight: 700; white-space: pre; }}
{extra}{colors}
{swap}
</style>'''
