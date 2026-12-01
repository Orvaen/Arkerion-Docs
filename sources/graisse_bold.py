"""Arkerion Sans Bold — graisse dérivée du Regular.

Le Bold n'est pas redessiné lettre par lettre : il est calculé à partir des
contours du Regular, pour que les deux graisses gardent exactement le même
dessin (mêmes constructions, mêmes proportions, mêmes hauteurs).

Pour chaque glyphe :

1. les hauteurs sont resserrées de DY en haut et en bas, zone par zone
   (ligne de base, hauteur d'x, capitales, ascendantes, descendantes) ;
2. chaque contour est décalé vers l'extérieur de DX à l'horizontale et de DY
   à la verticale : les fûts passent d'environ 82–86 à 130–134 unités, les
   traverses de 74–78 à 106–110, et les hauteurs retrouvent leur valeur du
   Regular (0, 532, 700, 740, −200) ;
3. les points (i, j, tréma, ponctuation) sont agrandis en restant ronds ;
4. les accents et les empattements du A et du N prennent moins de gras ;
5. le tilde et les accolades, trop serrés pour un décalage, sont épaissis
   par copies superposées ;
6. les chasses grandissent de 2 × (DX − TIGHT), le crénage est conservé.

Usage : python3 graisse_bold.py ArkerionSans-Regular.otf ArkerionSans-Bold.otf
Puis   : python3 tools/otf2ttf.py ArkerionSans-Bold.otf
"""
import math
import sys
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.t2CharStringPen import T2CharStringPen

DX, DY = 24.0, 16.0      # décalage horizontal / vertical de chaque bord
KX = 1.0                 # élargissement préalable (aucun : la chasse ne grandit que du gras ajouté)
TIGHT = 7.0              # resserrement de chaque approche
DOT = 1.44               # agrandissement des points
MITER = 2.4              # au-delà (en multiples de DX), les angles saillants sont tronqués
XH, CAP, DESC = 532.0, 700.0, -200.0
ACCENT = 0.62            # les accents prennent moins de gras que les lettres
COPIES = {'asciitilde': (0.0, 14.0), 'braceleft': (17.0, 11.0), 'braceright': (17.0, 11.0)}
# ^ formes trop serrées pour un décalage : épaissies par copies superposées (pas en x, pas en y)
SERIF = 44.0             # épaisseur des empattements (32 en Regular) : A et N
VERSION = '0.960'

LOWER = set('abcdefghijklmnopqrstuvwxyz') | {
    'eacute', 'egrave', 'ecircumflex', 'edieresis', 'agrave', 'acircumflex', 'ugrave',
    'ucircumflex', 'ocircumflex', 'ccedilla', 'icircumflex', 'idieresis',
    'period', 'comma', 'colon', 'semicolon'}
TALL = {'parenleft', 'parenright', 'bracketleft', 'bracketright', 'braceleft', 'braceright',
        'slash', 'backslash', 'bar'}
IDENT = {'hyphen', 'underscore', 'equal', 'plus', 'asterisk', 'less', 'greater', 'asciitilde',
         'grave', 'asciicircum'}


# ---------------------------------------------------------------- contours

def contours(glyphset, name):
    """Liste de contours ; un contour = liste de segments ('L', p0, p1) ou ('C', p0, p1, p2, p3)."""
    rec = RecordingPen(); glyphset[name].draw(rec)
    out, cur, start, last = [], None, None, None
    for op, a in rec.value:
        if op == 'moveTo':
            cur, start, last = [], a[0], a[0]
        elif op == 'lineTo':
            if a[0] != last: cur.append(('L', last, a[0]))
            last = a[0]
        elif op == 'curveTo':
            cur.append(('C', last, a[0], a[1], a[2])); last = a[2]
        elif op in ('closePath', 'endPath'):
            if last != start: cur.append(('L', last, start))
            if cur: out.append(cur)
            cur = None
    return out


def bbox(c):
    xs = [p[0] for s in c for p in s[1:]]; ys = [p[1] for s in c for p in s[1:]]
    return min(xs), min(ys), max(xs), max(ys)


def mapc(c, f):
    return [(s[0],) + tuple(f(p) for p in s[1:]) for s in c]


def is_dot(c):
    if any(s[0] != 'C' for s in c) or not 4 <= len(c) <= 5: return False
    x0, y0, x1, y1 = bbox(c)
    return (x1 - x0) < 110 and abs((x1 - x0) - (y1 - y0)) < 8


# ---------------------------------------------------------------- hauteurs

def ymap(kind, lo, hi, DY=DY):
    """Resserre les hauteurs de DY de part et d'autre de chaque zone d'alignement."""
    if kind == 'ident':
        return lambda y: y
    if kind == 'tall':
        k = (hi - lo - 2 * DY) / (hi - lo)
        return lambda y: lo + DY + (y - lo) * k
    top = XH if kind == 'lower' else CAP
    k = (top - 2 * DY) / top

    def f(y):
        if y <= 0: return y + DY
        if y >= top: return y - DY
        return DY + y * k
    return f


# ---------------------------------------------------------------- décalage

def _unit(v):
    l = math.hypot(*v)
    return (v[0] / l, v[1] / l) if l > 1e-9 else None


def _tan(seg, end):
    pts = seg[1:]
    if end: pts = pts[::-1]
    for q in pts[1:]:
        u = _unit((q[0] - pts[0][0], q[1] - pts[0][1]))
        if u: return (-u[0], -u[1]) if end else u
    return (1.0, 0.0)


def _nrm(t):            # normale à droite du sens de parcours : vers l'extérieur de la forme
    return (t[1], -t[0])


def _isect(p, u, q, v):
    den = u[0] * v[1] - u[1] * v[0]
    if abs(den) < 1e-6: return None
    t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / den
    return (p[0] + u[0] * t, p[1] + u[1] * t)


def despike(c):
    """Retire les allers-retours sans épaisseur (pointes des parenthèses et accolades)."""
    c = list(c)
    again = True
    while again and len(c) > 3:
        again = False
        for i in range(len(c)):
            a, b = c[i - 1], c[i]
            if a[0] != 'L' or b[0] != 'L': continue
            u, v = _unit((a[2][0] - a[1][0], a[2][1] - a[1][1])), _unit((b[2][0] - b[1][0], b[2][1] - b[1][1]))
            if u and v and u[0] * v[0] + u[1] * v[1] < -0.97:
                merged = ('L', a[1], b[2])
                if i == 0: c = [merged] + c[1:-1]
                else: c = c[:i - 1] + [merged] + c[i + 1:]
                c = [s for s in c if s[0] != 'L' or s[1] != s[2]]
                again = True
                break
    return c


def _dp(pts, tol):
    """Douglas-Peucker sur une ligne brisée ouverte."""
    if len(pts) < 3: return pts
    a, b = pts[0], pts[-1]
    l = math.hypot(b[0] - a[0], b[1] - a[1])
    best, bi = -1.0, 0
    for i in range(1, len(pts) - 1):
        q = pts[i]
        dist = (abs((q[0] - a[0]) * (b[1] - a[1]) - (q[1] - a[1]) * (b[0] - a[0])) / l if l > 1e-9
                else math.hypot(q[0] - a[0], q[1] - a[1]))
        if dist > best: best, bi = dist, i
    if best <= tol: return [a, b]
    return _dp(pts[:bi + 1], tol)[:-1] + _dp(pts[bi:], tol)


def simplify(c, tol=0.8):
    """Allège les contours faits de centaines de petits segments (chiffres, &, $, accolades…) :
    les micro-irrégularités, invisibles en Regular, feraient des accrocs une fois décalées."""
    if len(c) < 40 or any(s[0] != 'L' for s in c): return c
    pts = [s[1] for s in c]
    # départ sur un angle marqué, pour ne pas l'arrondir
    def turn(i):
        a, b, d = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
        u, v = _unit((b[0] - a[0], b[1] - a[1])), _unit((d[0] - b[0], d[1] - b[1]))
        return u[0] * v[0] + u[1] * v[1] if u and v else 1
    corners = [i for i in range(len(pts)) if turn(i) < 0.8 and
               math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]) > 6]
    if not corners: corners = [0]
    out = []
    for j, i0 in enumerate(corners):
        i1 = corners[(j + 1) % len(corners)]
        run = pts[i0:i1 + 1] if i1 > i0 else pts[i0:] + pts[:i1 + 1]
        out += _dp(run, tol)[:-1]
    return [('L', out[i], out[(i + 1) % len(out)]) for i in range(len(out))]


def clip_paren(c):
    """Parenthèses : le Regular laisse dépasser l'arc intérieur au-delà de la coupe verticale."""
    ys = [s[1][1] for s in c]
    lo, hi = min(ys), max(ys)
    cut = [s for s in c if s[0] == 'L' and s[1][0] == s[2][0] and abs(s[2][1] - s[1][1]) > 50
           and abs((s[1][1] + s[2][1]) / 2 - (lo + hi) / 2) > 0.3 * (hi - lo)]
    if not cut: return c
    xc = cut[0][1][0]
    xs = [s[1][0] for s in c]
    left = sum(xs) / len(xs) < xc
    pts = [s[1] for s in c if (s[1][0] <= xc + 0.5 if left else s[1][0] >= xc - 0.5)]
    return [('L', pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def _area(pts):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def _seg_x(a, b, c, d):
    den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
    if abs(den) < 1e-9: return None
    t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
    u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
    if 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6:
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    return None


def unloop(c):
    """Ligne brisée décalée : retire les petites boucles inversées nées dans les creux
    plus serrés que le décalage."""
    if any(s[0] != 'L' for s in c): return c
    pts = [s[1] for s in c]
    sign = 1 if _area(pts) > 0 else -1
    again = True
    while again:
        again = False
        n = len(pts)
        for i in range(n):
            for k in range(2, min(n - 1, 40)):
                j = (i + k) % n
                x = _seg_x(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n])
                if not x: continue
                loop = [x] + [pts[(i + m) % n] for m in range(1, k + 1)]
                if _area(loop) * sign < 0 and abs(_area(loop)) < 1200:
                    keep = [pts[(j + m) % n] for m in range(1, n - k + 1)]   # de j+1 à i
                    pts = keep + [x]
                    again = True
                    break
            if again: break
    return [('L', pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def offset(c, d, ky, miter=MITER):
    """Décale le contour de d vers l'extérieur (d / ky à la verticale)."""
    c = mapc(despike(c), lambda p: (p[0], p[1] * ky))
    n = len(c)
    nodes = []      # pour chaque nœud i (début du segment i) : points successifs du raccord
    for i in range(n):
        p = c[i][1]
        t1, t2 = _tan(c[i - 1], True), _tan(c[i], False)
        n1, n2 = _nrm(t1), _nrm(t2)
        e1 = (p[0] + d * n1[0], p[1] + d * n1[1])          # fin décalée du segment précédent
        e2 = (p[0] + d * n2[0], p[1] + d * n2[1])          # début décalé du segment suivant
        dot = n1[0] * n2[0] + n1[1] * n2[1]
        cross = t1[0] * t2[1] - t1[1] * t2[0]
        if dot > 0.99995:
            nodes.append([((e1[0] + e2[0]) / 2, (e1[1] + e2[1]) / 2)])
            continue
        k = 1 + dot
        mlen = math.sqrt(2 / k) if k > 1e-6 else 1e9      # longueur de l'onglet / d
        if cross > 0 and mlen > miter:                    # angle saillant trop aigu : tronqué
            e = math.tan(math.acos(max(-1, min(1, dot))) / 4)
            mid = [(e1[0] + d * t1[0] * e, e1[1] + d * t1[1] * e), (e2[0] - d * t2[0] * e, e2[1] - d * t2[1] * e)]
        elif k < 1e-6:
            mid = [e1]
        else:
            mid = [(p[0] + d * (n1[0] + n2[0]) / k, p[1] + d * (n1[1] + n2[1]) / k)]
        if cross > 0:
            # angle saillant : une courbe garde son extrémité décalée, prolongée
            # en ligne droite jusqu'à l'onglet (la courbe n'est pas déformée)
            if c[i - 1][0] == 'C': mid = [e1] + mid
            if c[i][0] == 'C': mid = mid + [e2]
        nodes.append(mid)
    # courbe rentrante plus serrée que le décalage : elle devient un angle vif
    sharp = {}
    for i in range(n):
        s = c[i]
        if s[0] != 'C': continue
        a, b = nodes[i][-1], nodes[(i + 1) % n][0]
        t0, t3 = _tan(s, False), _tan(s, True)
        if t0[0] * t3[1] - t0[1] * t3[0] >= 0: continue
        x = _isect(a, t0, b, t3)
        if not x: continue
        back_a = (x[0] - a[0]) * t0[0] + (x[1] - a[1]) * t0[1] < 0
        back_b = (b[0] - x[0]) * t3[0] + (b[1] - x[1]) * t3[1] < 0
        if back_a or back_b:
            sharp[i] = x
            if back_a: nodes[i] = [x]
            if back_b: nodes[(i + 1) % n] = [x]
    out = []
    for i in range(n):
        s = c[i]
        a, b = nodes[i][-1], nodes[(i + 1) % n][0]
        for q0, q1 in zip(nodes[i], nodes[i][1:]):
            if math.hypot(q1[0] - q0[0], q1[1] - q0[1]) > 0.01: out.append(('L', q0, q1))
        if s[0] == 'L':
            out.append(('L', a, b)); continue
        p0, p1, p2, p3 = s[1:]
        if i in sharp:
            x = sharp[i]
            for q0, q1 in ((a, x), (x, b)):
                if math.hypot(q1[0] - q0[0], q1[1] - q0[1]) > 0.01: out.append(('L', q0, q1))
            continue
        u0, u1, u2 = (_unit((p1[0] - p0[0], p1[1] - p0[1])), _unit((p2[0] - p1[0], p2[1] - p1[1])),
                      _unit((p3[0] - p2[0], p3[1] - p2[1])))
        q1 = q2 = None
        if u0 and u1:
            m = _nrm(u1)
            q1 = _isect(a, u0, (p1[0] + d * m[0], p1[1] + d * m[1]), u1)
        if u2 and u1:
            m = _nrm(u1)
            q2 = _isect(b, u2, (p2[0] + d * m[0], p2[1] + d * m[1]), u1)

        def fallback(pc, u, anchor, pa):
            if not u: return anchor
            l = math.hypot(pc[0] - pa[0], pc[1] - pa[1])
            return (anchor[0] + (pc[0] - pa[0]), anchor[1] + (pc[1] - pa[1])) if l else anchor
        f1, f2 = fallback(p1, u0, a, p0), fallback(p2, u2, b, p3)
        if q1 is None or math.hypot(q1[0] - f1[0], q1[1] - f1[1]) > 2.5 * d: q1 = f1
        if q2 is None or math.hypot(q2[0] - f2[0], q2[1] - f2[1]) > 2.5 * d: q2 = f2
        # une poignée ne doit pas repartir en arrière
        if u0 and (q1[0] - a[0]) * u0[0] + (q1[1] - a[1]) * u0[1] < 0: q1 = a
        if u2 and (b[0] - q2[0]) * u2[0] + (b[1] - q2[1]) * u2[1] < 0: q2 = b
        out.append(('C', a, q1, q2, b))
    return mapc(unloop(out), lambda p: (p[0], p[1] / ky))


# ---------------------------------------------------------------- glyphes

def kind_of(name):
    if name in LOWER: return 'lower'
    if name in TALL: return 'tall'
    if name in IDENT: return 'ident'
    return 'upper'


def is_serif(kind, c, b):
    return (kind == 'upper' and len(c) == 4 and all(s[0] == 'L' for s in c)
            and abs(b[3] - b[1] - 32) < 1 and (abs(b[1]) < 1 or abs(b[3] - CAP) < 1))


def is_fillet(kind, c, b):
    return (kind == 'upper' and len(c) == 3 and sum(s[0] == 'C' for s in c) == 1
            and (b[2] - b[0]) < 100 and (b[3] - b[1]) < 100)


def offset_line(p, q, d, ky):
    t = _unit((q[0] - p[0], (q[1] - p[1]) * ky)); m = _nrm(t)
    return (p[0] + d * m[0], p[1] + d * m[1] / ky), (q[0] + d * m[0], q[1] + d * m[1] / ky)


def move_fillet(c, others, pre, shift):
    """Congé d'empattement : déplacé d'un bloc pour suivre le fût et l'empattement épaissis."""
    lines = [s for s in c if s[0] == 'L']; curve = [s for s in c if s[0] == 'C'][0]
    pts = [p for s in lines for p in s[1:]]
    v = [p for p in pts if pts.count(p) == 2][0]                  # sommet commun aux deux droites
    t = [p for p in pts if p != v and abs(p[1] - v[1]) > 1][0]     # fin de l'arc, côté fût
    ctl = curve[2] if curve[1] == t else curve[3]
    u = _unit((ctl[0] - t[0], ctl[1] - t[1]))
    best = None
    for o in others:
        for s in o:
            if s[0] != 'L': continue
            w = _unit((s[2][0] - s[1][0], s[2][1] - s[1][1]))
            if not w or abs(w[0] * u[1] - w[1] * u[0]) > 0.15 or abs(w[1]) < 0.3: continue
            dist = abs((t[0] - s[1][0]) * w[1] - (t[1] - s[1][1]) * w[0])
            if best is None or dist < best[0]: best = (dist, s)
    s = best[1]
    xl = s[1][0] + (v[1] - s[1][1]) * (s[2][0] - s[1][0]) / (s[2][1] - s[1][1])
    a, b = offset_line(pre(s[1]), pre(s[2]), DX, DX / DY)
    bottom = v[1] < CAP / 2
    vy = SERIF if bottom else CAP - SERIF
    nx = a[0] + (vy - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) + shift + (v[0] - xl)
    return mapc(c, lambda p: (p[0] + nx - v[0], p[1] + vy - v[1]))


def embolden(name, cs, adv):
    kind = kind_of(name)
    kx = 1.0 if kind == 'ident' else KX
    shift = DX - TIGHT
    if not cs:
        return [], round(adv * kx + 2 * shift)
    boxes = [bbox(c) for c in cs]
    lo, hi = min(b[1] for b in boxes), max(b[3] for b in boxes)
    if name in COPIES:
        sx, sy = COPIES[name]
        f = ymap(kind, lo, hi, sy)
        out = []
        for c in cs:
            c = mapc(simplify(c), lambda p: (p[0] + shift, f(p[1])))
            for ix in ((-1, 0, 1) if sx else (0,)):
                for iy in ((-1, 0, 1) if sy else (0,)):
                    out.append(mapc(c, lambda p: (p[0] + ix * sx, p[1] + iy * sy)))
        return out, round(adv + 2 * shift)
    f = ymap(kind, lo, hi)
    top = XH if kind == 'lower' else CAP
    out = []
    special = [is_serif(kind, c, b) or is_fillet(kind, c, b) or is_dot(c) for c, b in zip(cs, boxes)]
    plain = [c for c, sp in zip(cs, special) if not sp]
    for c, b in zip(cs, boxes):
        if is_serif(kind, c, b):
            x0, x1 = b[0] * kx + shift - DX, b[2] * kx + shift + DX
            y0, y1 = (0, SERIF) if b[1] < 1 else (CAP - SERIF, CAP)
            out.append([('L', (x0, y0), (x1, y0)), ('L', (x1, y0), (x1, y1)),
                        ('L', (x1, y1), (x0, y1)), ('L', (x0, y1), (x0, y0))])
            continue
        if is_fillet(kind, c, b):
            out.append(move_fillet(c, plain, lambda p: (p[0] * kx, f(p[1])), shift))
            continue
        if is_dot(c):
            cx, r = (b[0] + b[2]) / 2, (b[3] - b[1]) / 2
            if b[1] < 20: cy = b[1] + r * DOT                 # posé sur la ligne de base
            elif abs(b[3] - XH) < 6: cy = b[3] - r * DOT       # deux-points : aligné sur la hauteur d'x
            else: cy = (b[1] + b[3]) / 2 + 4                   # point du i, tréma
            ncx = cx * kx + shift
            out.append(mapc(c, lambda p: (ncx + (p[0] - cx) * DOT, cy + (p[1] - (b[1] + r)) * DOT)))
            continue
        accent = kind in ('lower', 'upper') and b[1] > top + 15
        k = ACCENT if accent else 1.0
        g = (lambda y: y + DY * k) if accent else f   # accent : sa base ne descend pas vers la lettre
        if name in ('parenleft', 'parenright'): c = clip_paren(c)
        c2 = mapc(simplify(c), lambda p: (p[0] * kx, g(p[1])))
        c2 = offset(c2, DX * k, DX / DY, 3.4 if accent or name == 'asciicircum' else MITER)
        out.append(mapc(c2, lambda p: (p[0] + shift, p[1])))
    return out, round(adv * kx + 2 * shift)


def draw(pen, c):
    R = lambda p: (round(p[0]), round(p[1]))
    pen.moveTo(R(c[0][1]))
    for i, s in enumerate(c):
        if s[0] == 'L':
            if i < len(c) - 1: pen.lineTo(R(s[2]))
        else: pen.curveTo(R(s[2]), R(s[3]), R(s[4]))
    pen.closePath()


def main(src, dst):
    f = TTFont(src)
    gs = f.getGlyphSet()
    top = f['CFF '].cff.topDictIndex[0]
    chars = top.CharStrings
    new = {}
    for name in f.getGlyphOrder():
        adv = f['hmtx'][name][0]
        if name == '.notdef':
            continue
        new[name] = embolden(name, contours(gs, name), adv)
    for name, (cs, adv) in new.items():
        pen = T2CharStringPen(adv, None)
        for c in cs: draw(pen, c)
        old = chars[name]
        chars[name] = pen.getCharString(private=old.private, globalSubrs=old.globalSubrs)
        xs = [p[0] for c in cs for s in c for p in s[1:]]
        f['hmtx'][name] = (adv, round(min(xs)) if xs else 0)

    # noms et style
    cff = f['CFF '].cff
    cff.fontNames = ['ArkerionSans-Bold']
    top.FullName = 'Arkerion Sans Bold'; top.Weight = 'Bold'
    for rec in f['name'].names:
        s = {1: 'Arkerion Sans', 2: 'Bold', 3: 'ArkerionSans-Bold-' + VERSION, 4: 'Arkerion Sans Bold',
             5: 'Version %s; étude' % VERSION, 6: 'ArkerionSans-Bold'}.get(rec.nameID)
        if s: rec.string = s
    os2 = f['OS/2']
    os2.usWeightClass = 700
    os2.fsSelection = (os2.fsSelection & ~0x40) | 0x20      # BOLD, plus REGULAR
    f['head'].macStyle |= 1
    f.save(dst)


if __name__ == '__main__':
    main(*sys.argv[1:3])
