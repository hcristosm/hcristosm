"""Jubarte, orca, beluga, krill e vaquita em 3D nadando, renderizadas por raymarching num campo de distância (SDF).

Cada animal é uma coluna de cones arredondados mais elipsoides (cabeça, nadadeiras, cauda, dorsal);
a jubarte, a maior, usa o perfil real do corpo e o contorno de cada nadadeira. Tudo fica
num sistema local com x da cauda (-1) à cabeça (+1) e y para o dorso. O nado é uma onda vertical que
corre para a cauda, com a cauda e as nadadeiras acompanhando a inclinação. A câmera fica parada,
em três quartos e um pouco de cima, para o corpo nunca virar uma silhueta chapada.
"""
import math
from dataclasses import dataclass, field

import numpy as np


# ---------- primitivas SDF ----------
def norm(v):
    return np.sqrt((v * v).sum(-1))


def sd_ellipsoid(p, r):
    k0 = norm(p / r)
    k1 = norm(p / (r * r))
    return k0 * (k0 - 1) / np.maximum(k1, 1e-9)


def sd_round_cone(p, a, b, r1, r2):
    ba = b - a
    l2 = ba @ ba
    rr = r1 - r2
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    pa = p - a
    y = pa @ ba
    z = y - l2
    q = pa * l2 - y[..., None] * ba
    x2 = (q * q).sum(-1)
    y2 = y * y * l2
    z2 = z * z * l2
    k = np.sign(rr) * rr * rr * x2
    d_end = np.sqrt(x2 + z2) * il2 - r2
    d_start = np.sqrt(x2 + y2) * il2 - r1
    d_mid = (np.sqrt(np.maximum(x2 * a2 * il2, 0)) + y * rr) * il2 - r1
    return np.where(np.sign(z) * a2 * z2 > k, d_end, np.where(np.sign(y) * a2 * y2 < k, d_start, d_mid))


def smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b * (1 - h) + a * h - k * h * (1 - h)


def sd_profile(p, prof):
    """Corpo de seção elíptica dado por (x, dorso, ventre, meia largura), com x crescente."""
    x = np.clip(p[..., 0], prof[0, 0], prof[-1, 0])
    top, bottom, half = (np.interp(x, prof[:, 0], prof[:, i]) for i in (1, 2, 3))
    h = (top - bottom) / 2
    q = np.stack([(p[..., 1] - (top + bottom) / 2) / h, p[..., 2] / half], -1)
    d = (norm(q) - 1) * np.minimum(h, half)
    out = np.abs(p[..., 0] - x)
    return np.where(out > 0, np.sqrt(np.maximum(d, 0) ** 2 + out ** 2), d) * 0.7


def sd_fin(lp, length, planform):
    """Lâmina fina: planform(u) dá a borda de ataque, a de fuga e a espessura em u = 0 (base) a 1 (ponta)."""
    lead, trail, thick = planform(np.clip(lp[..., 0] / length, 0, 1))
    q = np.stack([np.maximum(-lp[..., 0], lp[..., 0] - length),
                  np.maximum(lp[..., 1] - lead, trail - lp[..., 1]),
                  np.abs(lp[..., 2]) - thick], -1)
    return (norm(np.maximum(q, 0)) + np.minimum(q.max(-1), 0)) * 0.7


def smooth_profile(points, n=240):
    """Interpola os pontos do perfil e arredonda as quinas, mantendo as duas pontas."""
    pts = np.array(sorted(points))
    x = np.linspace(pts[0, 0], pts[-1, 0], n)
    k = np.hanning(25)
    k /= k.sum()
    cols = []
    for i in (1, 2, 3):
        v = np.interp(x, pts[:, 0], pts[:, i])
        pad = np.concatenate([2 * v[0] - v[12:0:-1], v, 2 * v[-1] - v[-2:-14:-1]])
        cols.append(np.convolve(pad, k, "valid"))
    return np.stack([x, *cols], -1)


def frame_basis(e1, hint):
    """Linhas = eixos locais: e1, a direção de `hint` ortogonalizada, e o produto vetorial."""
    e1 = e1 / np.linalg.norm(e1)
    e2 = hint - (hint @ e1) * e1
    e2 /= np.linalg.norm(e2)
    return np.stack([e1, e2, np.cross(e1, e2)])


def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


LIGHT = np.array([-0.35, 0.80, 0.50]); LIGHT /= np.linalg.norm(LIGHT)
FILL = np.array([0.30, -0.20, 0.93]); FILL /= np.linalg.norm(FILL)

DARK, WHITE, GRAY, INK, EYE = 0, 1, 2, 3, 4  # INK: traço fino (boca, pregas), que sobrevive à grade grossa
VIEW_YAW, VIEW_ELEV = -0.80, 0.22  # três quartos de frente: cabeça para a direita, vindo para a câmera


@dataclass
class Animal:
    spine: np.ndarray                 # (x, y, raio); com `profile`, (x, dorso, ventre, meia largura)
    scale_yz: tuple                   # achata/alarga o corpo (y, z)
    blobs: list                       # elipsoides extras unidos ao corpo: (centro, semi-eixos)
    pecs: tuple                       # (base, direção, semi-eixos) da peitoral do lado +z
    flukes: tuple                     # (base, direção da envergadura, semi-eixos)
    dorsal: tuple | None              # (base, direção, semi-eixos)
    amp: float                        # amplitude da onda na cauda
    wavenum: float                    # quantas "ondas" cabem no corpo
    flap: float                       # quanto as peitorais acompanham o nado
    material: callable = field(default=None)
    bob: float = 0.02                 # quanto o corpo sobe e desce com a batida
    pitch: float = 0.03               # quanto o corpo inclina com a batida
    legs: list = field(default_factory=list)  # pares extras: (base, direção, semi-eixos, fase, batida)
    profile: bool = False             # corpo pelo perfil real do animal, em vez de cones arredondados
    planforms: dict = field(default_factory=dict)  # contorno de cada nadadeira; sem ele, elipsoide
    view: tuple = (VIEW_YAW, VIEW_ELEV)            # giro e elevação da câmera


def spine_wave(a, x, ph):
    w = np.clip((1 - x) / 2, 0, 1) ** 2
    # a onda nasce perto da cabeça e corre para a cauda (+x -> -x), como num animal nadando para a frente
    return a.amp * w * np.sin(2 * math.pi * ph + a.wavenum * x)


def parts(a, ph):
    out = []
    flap = a.flap * math.sin(2 * math.pi * ph + 1.2)
    base, d, r = a.pecs
    for s in (1, -1):
        dd = np.array([d[0], d[1] + flap, d[2] * s])
        B = frame_basis(dd, np.array([1.0, 0, 0]))
        root = 0 if "pec" in a.planforms else r[0] * 0.9  # o contorno parte da base; o elipsoide, do centro
        out.append(("pec", np.array([base[0], base[1], base[2] * s]) + B[0] * root, B, np.array(r)))
    # a cauda segue a inclinação da onda na ponta
    x0 = a.flukes[0][0]
    slope = (spine_wave(a, np.array(x0 + 0.02), ph) - spine_wave(a, np.array(x0 - 0.02), ph)) / 0.04
    tilt = math.atan(float(slope)) * 1.3
    base, d, r = a.flukes
    for s in (1, -1):
        dd = rot_z(tilt) @ np.array([d[0], d[1], d[2] * s])
        B = frame_basis(dd, rot_z(tilt) @ np.array([1.0, 0, 0]))
        out.append(("fluke", np.array([base[0], base[1], base[2] * s]), B, np.array(r)))
    for base, d, r, fase, batida in a.legs:
        ang = batida * math.sin(2 * math.pi * ph + fase)
        for s in (1, -1):
            dd = rot_z(ang) @ np.array([d[0], d[1], d[2] * s])
            B = frame_basis(dd, np.array([1.0, 0, 0]))
            out.append(("pec", np.array([base[0], base[1], base[2] * s]) + B[0] * r[0] * 0.9, B, np.array(r)))
    if a.dorsal:
        base, d, r = a.dorsal
        B = frame_basis(np.array(d), np.array([1.0, 0, 0]))
        out.append(("dorsal", np.array(base) + B[0] * (0 if "dorsal" in a.planforms else r[0] * 0.85), B, np.array(r)))
    return out


def sdf(a, p, ph, fins):
    yc = spine_wave(a, p[..., 0], ph)
    p = np.stack([p[..., 0], p[..., 1] - yc, p[..., 2]], -1)  # endireita o corpo
    if a.profile:
        body = sd_profile(p, a.spine)
    else:
        q = p * np.array([1.0, 1 / a.scale_yz[0], 1 / a.scale_yz[1]])
        body = None
        for s0, s1 in zip(a.spine[:-1], a.spine[1:]):
            d = sd_round_cone(q, np.array([s0[0], s0[1], 0]), np.array([s1[0], s1[1], 0]), s0[2], s1[2])
            body = d if body is None else np.minimum(body, d)
        body = body * min(a.scale_yz)
    for c, r in a.blobs:
        body = smin(body, sd_ellipsoid(p - np.array(c), np.array(r)) * 0.8, 0.05)
    dist = body
    part = np.zeros(p.shape[:-1], int)  # 0 corpo, 1 peitoral, 2 cauda, 3 dorsal
    for kind, c, B, r in fins:
        lp = (p - c) @ B.T
        if kind in a.planforms:
            d = sd_fin(lp, r[0], a.planforms[kind])
        else:
            t = np.clip((lp[..., 0] + r[0]) / (2 * r[0]), 0, 1)  # afina na ponta
            lp = lp * np.stack([np.ones_like(t), 1 / (1.1 - 0.5 * t), np.ones_like(t)], -1)
            d = sd_ellipsoid(lp, r) * 0.75
        part = np.where(d < dist, {"pec": 1, "fluke": 2, "dorsal": 3}[kind], part)
        dist = smin(dist, d, 0.03)
    return dist, p, part


# ---------- os animais ----------
# Proporções da jubarte: cabeça chata com quase um terço do corpo, garganta cheia, dorso que cai
# depois da corcova, pedúnculo fino, peitorais com um terço do comprimento e cauda larga com entalhe.
HUMPBACK_PROFILE = smooth_profile([
    (1.00, -0.035, -0.075, 0.035), (0.95, 0.000, -0.135, 0.085), (0.85, 0.028, -0.185, 0.130),
    (0.70, 0.058, -0.230, 0.165), (0.55, 0.095, -0.255, 0.190), (0.35, 0.145, -0.262, 0.215),
    (0.10, 0.172, -0.240, 0.215), (-0.15, 0.172, -0.190, 0.190), (-0.35, 0.155, -0.130, 0.150),
    (-0.55, 0.095, -0.080, 0.095), (-0.75, 0.050, -0.045, 0.050), (-0.90, 0.032, -0.030, 0.032),
    (-1.00, 0.022, -0.022, 0.028)])


def humpback_mouth(x):
    """Altura da linha da boca: quase reta desde o bico e caindo no canto, abaixo do olho."""
    return -0.050 + 0.020 * np.clip((1 - x) / 0.25, 0, 1) - 0.09 * np.clip((0.68 - x) / 0.16, 0, 1) ** 2


def humpback_material(p, part):
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    body = part == 0
    mouth = body & (np.abs(y - humpback_mouth(x)) < 0.013) & (x > 0.52)
    r_eye = np.where(body, np.hypot(x - 0.47, y + 0.045), 1)
    # garganta e barriga claras, com as pregas correndo do queixo até o umbigo
    limit = np.where(x > 0.52, humpback_mouth(x) - 0.035, -0.11 - 0.10 * np.clip(0.3 - x, 0, 1))
    belly = body & (y < limit) & (x > -0.30)
    grooves = belly & (np.sin((y - 0.12 * x) * 110) > 0.45) & (x > 0.0)
    skin = np.where(mouth | grooves | (r_eye < 0.036), INK, np.where((part == 1) | belly, WHITE, DARK))
    return np.where(r_eye < 0.012, EYE, skin)


def humpback_pec(u):
    # borda de ataque com os tubérculos, curva para trás e ponta arredondada
    tip = np.sqrt(np.clip(1 - u ** 5, 0, 1))
    mid = -0.13 * u ** 2
    knobs = 0.013 * np.abs(np.sin(u * 6 * math.pi))
    return mid + (0.050 + 0.018 * np.sin(math.pi * u) + knobs) * tip, mid - (0.050 - 0.015 * u) * tip, 0.016 - 0.009 * u


def humpback_fluke(u):
    # enflechada, com a borda de fuga em S até o entalhe do meio
    lead = 0.10 - 0.27 * u ** 1.35
    trail = -0.045 - 0.125 * u - 0.045 * np.sin(math.pi * u) ** 2
    return lead, trail, 0.016 - 0.010 * u


def humpback_dorsal(u):
    # baixa e em gancho, sobre a corcova
    return 0.13 - 0.19 * u, -0.060 - 0.030 * u, 0.020 - 0.010 * u


HUMPBACK = Animal(
    spine=HUMPBACK_PROFILE, profile=True,
    scale_yz=(1.0, 1.0),
    # os tubérculos do rostro, em duas fileiras
    blobs=[((x, 0.003 + 0.105 * (0.95 - x), z * (0.6 + 1.2 * (0.95 - x))), (0.020, 0.020, 0.020))
           for x in (0.90, 0.80, 0.70, 0.60) for z in (0.085, -0.085)],
    pecs=((0.36, -0.15, 0.16), (-0.55, -0.62, 0.55), (0.62, 0, 0)),
    flukes=((-1.00, 0.0, 0.0), (-0.05, 0.02, 1.0), (0.36, 0, 0)),
    dorsal=((-0.36, 0.13, 0.0), (-0.35, 1.0, 0.0), (0.125, 0, 0)),
    amp=0.15, wavenum=2.0, flap=0.20,
    material=humpback_material, bob=0.025, pitch=0.05,
    planforms={"pec": humpback_pec, "fluke": humpback_fluke, "dorsal": humpback_dorsal},
    view=(-0.50, 0.04),
)


def orca_material(p, part):
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    # mancha branca atrás do olho
    patch = (((x - 0.60) / 0.13) ** 2 + ((y - 0.065) / 0.05) ** 2 < 1) & (np.abs(z) > 0.07)
    # queixo e barriga brancos, subindo pelo flanco atrás da dorsal
    flank = -0.07 + 0.13 * np.exp(-((x + 0.32) / 0.16) ** 2)
    belly = (y < flank) & (x > -0.62) & (x < 0.95) & (part == 0)
    saddle = (x > -0.38) & (x < -0.02) & (y > 0.13) & (part == 0)
    return np.where(patch | belly, WHITE, np.where(saddle, GRAY, DARK))


ORCA = Animal(
    spine=np.array([(1.00, -0.03, 0.05), (0.92, -0.025, 0.14), (0.76, -0.01, 0.215), (0.48, 0.0, 0.255),
                    (0.16, 0.0, 0.25), (-0.14, 0.0, 0.21), (-0.44, 0.0, 0.14), (-0.72, 0.0, 0.075), (-0.90, 0.0, 0.045)]),
    scale_yz=(1.0, 0.95),
    blobs=[],
    pecs=((0.52, -0.15, 0.16), (-0.35, -0.55, 0.75), (0.17, 0.085, 0.02)),
    flukes=((-0.98, 0.0, 0.13), (-0.30, 0.0, 1.0), (0.17, 0.065, 0.012)),
    dorsal=((0.02, 0.21, 0.0), (-0.38, 1.0, 0.0), (0.21, 0.085, 0.022)),
    amp=0.09, wavenum=2.2, flap=0.08,
    material=orca_material,
)


def beluga_material(p, part):
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    eye = (((x - 0.74) / 0.035) ** 2 + ((y + 0.025) / 0.03) ** 2 < 1) & (np.abs(z) > 0.08) & (part == 0)
    return np.where(eye, DARK, WHITE)


BELUGA = Animal(
    spine=np.array([(1.00, -0.07, 0.035), (0.95, -0.07, 0.07), (0.84, -0.03, 0.15), (0.70, -0.01, 0.17),
                    (0.55, -0.01, 0.185), (0.32, 0.0, 0.235), (0.05, 0.0, 0.245), (-0.25, 0.0, 0.2),
                    (-0.52, 0.0, 0.13), (-0.76, 0.0, 0.07), (-0.92, 0.0, 0.042)]),
    scale_yz=(1.0, 1.0),
    blobs=[((0.82, 0.04, 0.0), (0.15, 0.13, 0.15))],          # o melão, a testa redonda
    pecs=((0.48, -0.14, 0.16), (-0.40, -0.45, 0.80), (0.13, 0.07, 0.018)),
    flukes=((-0.97, 0.0, 0.12), (-0.28, 0.0, 1.0), (0.15, 0.06, 0.012)),
    dorsal=((-0.30, 0.17, 0.0), (-1.0, 0.18, 0.0), (0.18, 0.03, 0.03)),  # só uma crista baixa
    amp=0.11, wavenum=3.0, flap=0.12,
    material=beluga_material,
)

def krill_material(p, part):
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    # olho composto, grande e escuro, dos dois lados da cabeça
    eye = (((x - 0.47) / 0.095) ** 2 + ((y - 0.05) / 0.095) ** 2 < 1) & (np.abs(z) > 0.06) & (part == 0)
    return np.where(eye, WHITE, DARK)


# o krill não ondula como um cetáceo: o corpo fica quase reto e quem nada são as patas do abdome
# (pleópodes), batendo em onda da cauda para a cabeça. As antenas longas apontam para a frente.
KRILL = Animal(
    spine=np.array([(0.60, 0.00, 0.03), (0.52, 0.01, 0.11), (0.38, 0.03, 0.165), (0.18, 0.04, 0.175),
                    (0.00, 0.02, 0.155), (-0.20, -0.01, 0.135), (-0.40, -0.05, 0.11), (-0.58, -0.10, 0.085),
                    (-0.74, -0.15, 0.06), (-0.84, -0.19, 0.04)]),
    scale_yz=(1.0, 0.8),
    blobs=[((0.47, 0.05, 0.08), (0.09, 0.09, 0.07)), ((0.47, 0.05, -0.08), (0.09, 0.09, 0.07))],
    pecs=((0.52, 0.02, 0.03), (1.0, 0.10, 0.30), (0.24, 0.012, 0.012)),     # antenas
    flukes=((-0.87, -0.20, 0.02), (-0.75, -0.25, 1.0), (0.13, 0.025, 0.06)),  # leque da cauda
    dorsal=((0.54, 0.03, 0.0), (1.0, 0.45, 0.0), (0.27, 0.013, 0.013)),      # a outra antena
    amp=0.015, wavenum=1.0, flap=0.06,
    material=krill_material, bob=0.03, pitch=0.02,
    legs=[((x, -0.13 - 0.012 * i, 0.05), (-0.25, -1.0, 0.25), (0.09, 0.016, 0.016), 1.1 * i, 0.45)
          for i, x in enumerate((-0.42, -0.30, -0.18, -0.06, 0.06))]          # pleópodes, em onda
         + [((x, -0.15, 0.06), (0.35, -1.0, 0.35), (0.10, 0.014, 0.014), 0.0, 0.08)
            for x in (0.18, 0.28, 0.38)],                                     # patas do cesto de filtrar
)


# a vaquita é a menor das toninhas: corpo curto e cheio, cabeça redonda sem bico, dorsal alta e
# triangular, peitorais grandes para o tamanho. A marca dela é o anel escuro no olho e os lábios escuros.
VAQUITA_PROFILE = smooth_profile([
    (0.88, 0.010, -0.100, 0.060), (0.85, 0.090, -0.150, 0.120), (0.76, 0.165, -0.190, 0.170),
    (0.60, 0.215, -0.225, 0.205), (0.38, 0.250, -0.255, 0.235), (0.12, 0.265, -0.260, 0.240),
    (-0.14, 0.240, -0.225, 0.205), (-0.38, 0.170, -0.155, 0.145), (-0.58, 0.100, -0.095, 0.085),
    (-0.74, 0.058, -0.055, 0.050), (-0.86, 0.038, -0.038, 0.035)])


def vaquita_material(p, part):
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    body = part == 0
    eye = body & (((x - 0.62) / 0.070) ** 2 + ((y - 0.055) / 0.055) ** 2 < 1) & (np.abs(z) > 0.05)
    # os lábios sobem no canto, como um sorriso
    lips = body & (np.abs(y + 0.060 - 0.40 * np.clip(0.84 - x, 0, 1) ** 1.5) < 0.028) & (x > 0.72)
    belly = body & (y < -0.11 + 0.04 * np.clip(-x, 0, 1)) & (x > -0.60)
    return np.where(eye | lips, INK, np.where(belly, WHITE, DARK))


def vaquita_pec(u):
    tip = np.sqrt(np.clip(1 - u ** 4, 0, 1))
    mid = -0.07 * u ** 2
    return mid + 0.070 * tip, mid - 0.065 * tip, 0.018 - 0.009 * u


def vaquita_fluke(u):
    return 0.08 - 0.20 * u ** 1.4, -0.035 - 0.105 * u - 0.03 * np.sin(math.pi * u) ** 2, 0.016 - 0.010 * u


def vaquita_dorsal(u):
    # alta e triangular, com a ponta um pouco para trás
    return 0.200 - 0.25 * u, -0.150 + 0.065 * u, 0.028 - 0.016 * u


VAQUITA = Animal(
    spine=VAQUITA_PROFILE, profile=True,
    scale_yz=(1.0, 1.0),
    blobs=[],
    pecs=((0.42, -0.14, 0.16), (-0.50, -0.60, 0.60), (0.30, 0, 0)),
    flukes=((-0.86, 0.0, 0.0), (-0.10, 0.0, 1.0), (0.26, 0, 0)),
    dorsal=((-0.02, 0.20, 0.0), (-0.35, 1.0, 0.0), (0.30, 0, 0)),
    amp=0.12, wavenum=2.4, flap=0.12,
    material=vaquita_material,
    planforms={"pec": vaquita_pec, "fluke": vaquita_fluke, "dorsal": vaquita_dorsal},
    view=(-0.70, 0.14),
)

ANIMALS = {"humpback": HUMPBACK, "orca": ORCA, "beluga": BELUGA, "krill": KRILL, "vaquita": VAQUITA}


def render(a, ph, cols, rows, x_range, y_range, ss=(3, 2)):
    sy, sx = ss
    xs = np.linspace(*x_range, cols * sx + 1)[:-1] + (x_range[1] - x_range[0]) / (cols * sx) / 2
    ys = np.linspace(y_range[1], y_range[0], rows * sy + 1)[:-1] - (y_range[1] - y_range[0]) / (rows * sy) / 2
    X, Y = np.meshgrid(xs, ys)
    # o corpo sobe e desce e inclina de leve com a batida
    bob = a.bob * math.sin(2 * math.pi * ph + 2.0)
    pitch = a.pitch * math.sin(2 * math.pi * ph + 0.6)
    M = (rot_x(a.view[1]) @ rot_y(a.view[0]) @ rot_z(pitch)).T  # câmera -> local
    fins = parts(a, ph)

    def scene(pc):
        pl = (pc - np.array([0, bob, 0])) @ M.T
        return sdf(a, pl, ph, fins)

    # só os raios que ainda andam são calculados; os que acertaram ou saíram da cena param
    shape = X.shape
    o = np.stack([X, Y, np.full_like(X, 3.0)], -1).reshape(-1, 3)
    t = np.zeros(len(o))
    hit = np.zeros(len(o), bool)
    active = np.arange(len(o))
    for _ in range(140):
        d, _, _ = scene(o[active] + t[active, None] * np.array([0, 0, -1.0]))
        hit[active[d < 0.002]] = True
        go = d >= 0.002
        active, d = active[go], d[go]
        t[active] += np.maximum(d * 0.6, 0.002)
        active = active[t[active] <= 6]
        if not len(active):
            break
    # normal, material e luz só onde há animal
    p = o[hit] + t[hit, None] * np.array([0, 0, -1.0])
    e = 0.003
    n = np.stack([scene(p + e * np.eye(3)[i])[0] - scene(p - e * np.eye(3)[i])[0] for i in range(3)], -1)
    n /= np.maximum(norm(n)[..., None], 1e-9)
    _, pl, part = scene(p)
    mat = a.material(pl, part)
    lum = (0.10 + 0.72 * np.clip(n @ LIGHT, 0, 1) + 0.28 * np.clip(n @ FILL, 0, 1)
           + np.clip(1 - n[..., 2], 0, 1) ** 3 * 0.25)
    # pele branca continua clara na sombra; a sela da orca é um cinza médio
    lum = np.where(mat == DARK, lum * 0.82, np.where(mat == GRAY, lum * 0.5, 0.35 + 0.65 * lum))

    def full(v):
        out = np.zeros(len(o), v.dtype)
        out[hit] = v
        return out.reshape(shape)

    lum, mat, hit = full(lum), full(mat), hit.reshape(shape)

    def cells(v):
        return v.reshape(rows, sy, cols, sx).mean((1, 3))

    cov = cells(hit.astype(float))
    bright = np.clip(cells(np.where(hit, lum, 0)) / np.maximum(cov, 1e-9), 0, 1)
    ink = cells((hit & (mat == INK)).astype(float)) / np.maximum(cov, 1e-9)
    bright = np.where(ink >= 0.4, 0.06, bright)
    white = cells((hit & ((mat == WHITE) | (mat == GRAY))).astype(float)) / np.maximum(cov, 1e-9)
    # cobertura em 3x2 por célula, para o contorno escolher o caractere pelo formato
    shape = hit.astype(float).reshape(rows, 3, sy // 3, cols, 2, sx // 2).mean((2, 5)).transpose(0, 2, 1, 3)
    return dict(cov=cov, bright=bright, white=white, shape=shape, eye=cells((hit & (mat == EYE)).astype(float)))
