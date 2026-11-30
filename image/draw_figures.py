"""image/ 의 개념도 5장을 figures4papers(scientific-figure-making) 스타일로 다시 그린다.

실행: python image/draw_figures.py  ->  image/academic/*.pdf, *.png
좌표 단위는 0.1 inch. 전폭(ACL \\textwidth ~ 6.3in)으로 줄이면 본문 글자가 약 7pt 가 된다.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import (Arc, Circle, Ellipse, FancyArrowPatch, FancyBboxPatch,
                                Polygon, Rectangle)

OUT = Path(__file__).resolve().parent / "academic"

# figures4papers design-theory: palette, fonts, spines, export
PALETTE = {
    "blue_main": "#0F4D92", "blue_secondary": "#3775BA",
    "green_1": "#DDF3DE", "green_2": "#AADCA9", "green_3": "#8BCF8B",
    "red_1": "#F6CFCB", "red_2": "#E9A6A1", "red_strong": "#B64342",
    "neutral": "#CFCECE", "highlight": "#FFD700", "teal": "#42949E", "violet": "#9A4D8E",
}
INK = "#272727"
GREY = "#767676"
KIND = {  # box fill, box edge
    "agent": ("#E4EDF7", PALETTE["blue_secondary"]),
    "search": (PALETTE["green_1"], "#5E9E5E"),
    "artifact": ("#FCEEEC", PALETTE["red_2"]),
    "infra": ("#F1F1F1", "#9E9E9E"),
    "plain": ("white", "#BDBDBD"),
}
C1_COLOR = ("#DCE7F4", PALETTE["blue_main"])
C2_COLOR = (PALETTE["green_1"], "#3F8A3F")

plt.rcParams.update({
    "font.family": ["Helvetica", "FreeSans", "Liberation Sans", "DejaVu Sans", "sans-serif"],
    "font.size": 12,
    "mathtext.fontset": "cm",
    "svg.fonttype": "none",
    "pdf.fonttype": 42,
})

FS = 11      # body
FT = 12      # box title
FP = 16      # panel letter


class Canvas:
    def __init__(self, w, h):
        self.fig = plt.figure(figsize=(w / 10, h / 10))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, w)
        self.ax.set_ylim(0, h)
        self.ax.set_aspect("equal")
        self.ax.axis("off")

    # ---- primitives -------------------------------------------------------------------------
    def box(self, x, y, w, h, kind="plain", fc=None, ec=None, lw=1.0, r=0.8, ls="-", z=1):
        f, e = KIND[kind]
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                         fc=fc or f, ec=ec or e, lw=lw, ls=ls, zorder=z))

    def titled(self, x, y, w, h, title, kind, size=FT, lw=1.1):
        self.box(x, y, w, h, kind, lw=lw)
        self.t(x + 0.9, y + h - 0.9, title, size=size, weight="bold", ha="left", va="top")

    def t(self, x, y, s, size=FS, weight="normal", color=INK, ha="center", va="center",
          style="normal", z=6, **kw):
        return self.ax.text(x, y, s, size=size, weight=weight, color=color, ha=ha, va=va,
                            style=style, zorder=z, **kw)

    def arrow(self, p, q, color=INK, lw=1.1, style="-|>", ms=9, ls="-", rad=0.0, z=4, shrink=0):
        self.ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=ms, color=color,
                                          lw=lw, ls=ls, zorder=z, shrinkA=shrink, shrinkB=shrink,
                                          connectionstyle=f"arc3,rad={rad}"))

    def path_arrow(self, pts, color=INK, lw=1.1, ls="-", ms=9, z=4):
        """poly-line through pts, arrow head on the last segment"""
        xs, ys = zip(*pts)
        self.ax.plot(xs[:-1] + (xs[-2],), ys[:-1] + (ys[-2],), color=color, lw=lw, ls=ls,
                     zorder=z, solid_capstyle="butt")
        self.ax.plot(xs[-2:], ys[-2:], color=color, lw=lw, ls=ls, zorder=z)
        self.arrow(pts[-2], pts[-1], color=color, lw=lw, ms=ms, z=z)

    def line(self, xs, ys, color=INK, lw=1.0, ls="-", z=3, **kw):
        self.ax.plot(xs, ys, color=color, lw=lw, ls=ls, zorder=z, **kw)

    def node(self, x, y, r=0.9, fc="white", ec=INK, lw=1.0, label=None, size=FS - 2, z=5,
             color=INK):
        self.ax.add_patch(Circle((x, y), r, fc=fc, ec=ec, lw=lw, zorder=z))
        if label:
            self.t(x, y, label, size=size, z=z + 1, color=color)

    def claim(self, x, y, k, r=1.25, size=FS - 1):
        fc, ec = C1_COLOR if k == 1 else C2_COLOR
        self.node(x, y, r, fc=fc, ec=ec, lw=1.2, label=f"C{k}", size=size, color=ec)

    def text_width(self, s, size, weight="normal"):
        t = self.ax.text(0, 0, s, size=size, weight=weight)
        px = t.get_window_extent(self.fig.canvas.get_renderer()).width
        t.remove()
        return px / self.fig.dpi * 10

    def op(self, x, y, s, w=None, h=1.8, size=FS - 1, min_w=2.6):
        if w is None:
            w = max(min_w, self.text_width(s, size) + 1.3)
        self.box(x - w / 2, y - h / 2, w, h, "plain", ec=INK, lw=0.9, r=0.4, z=5)
        self.t(x, y, s, size=size, z=6)

    # ---- small icons ------------------------------------------------------------------------
    def tree(self, x, y, s=1.0, fills=None, highlight=None, r=0.55, lw=0.9):
        """root at top, 2 children, 4 leaves; fills: 7 fill colours (root, c1, c2, l1..l4)"""
        pos = [(x, y + 2.4 * s), (x - 2.0 * s, y + 1.2 * s), (x + 2.0 * s, y + 1.2 * s),
               (x - 3.0 * s, y), (x - 1.0 * s, y), (x + 1.0 * s, y), (x + 3.0 * s, y)]
        edges = [(0, 1), (0, 2), (1, 3), (1, 4), (2, 5), (2, 6)]
        fills = fills or ["#9DBCE0"] * 7
        for a, b in edges:
            self.line([pos[a][0], pos[b][0]], [pos[a][1], pos[b][1]], color=INK, lw=lw, z=4)
        for i, (px, py) in enumerate(pos):
            ec = PALETTE["red_strong"] if highlight == i else INK
            fc = PALETTE["highlight"] if highlight == i else fills[i]
            self.node(px, py, r, fc=fc, ec=ec, lw=lw)

    def small_tree(self, x, y, root, left, right, s=1.0, leaf=None):
        """operator root with two claim leaves"""
        self.line([x, x - 1.9 * s], [y, y - 2.6 * s], lw=0.9)
        self.line([x, x + 1.9 * s], [y, y - 2.6 * s], lw=0.9)
        self.op(x, y, root, w=2.9 * s + 0.6, h=1.6)
        for dx, k in [(-1.9, left), (1.9, right)]:
            if isinstance(k, int):
                self.claim(x + dx * s, y - 2.6 * s, k, r=1.05, size=FS - 3)
            else:
                self.op(x + dx * s, y - 2.6 * s, k, w=3.2 * s, h=1.6, size=FS - 2)

    def doc(self, x, y, w=3.0, h=3.8, lines=3, fc="white", lw=0.9, z=5):
        f = 0.8
        self.ax.add_patch(Polygon([(x, y), (x + w, y), (x + w, y + h - f), (x + w - f, y + h),
                                   (x, y + h)], closed=True, fc=fc, ec=INK, lw=lw, zorder=z))
        self.line([x + w - f, x + w - f, x + w], [y + h, y + h - f, y + h - f], lw=lw, z=z + 1)
        for i in range(lines):
            yy = y + h - 1.4 - i * 0.8
            self.line([x + 0.5, x + w - 0.6], [yy, yy], color=GREY, lw=0.8, z=z + 1)

    def doc_stack(self, x, y, w=3.0, h=3.8, n=3, fc="white"):
        for i in reversed(range(n)):
            self.doc(x + 0.45 * i, y + 0.45 * i, w, h, lines=3 if i == 0 else 0, fc=fc, z=5 + (n - i))

    def lock(self, x, y, s=1.0, color=PALETTE["blue_main"]):
        self.ax.add_patch(Arc((x, y + 1.3 * s), 1.6 * s, 2.0 * s, theta1=0, theta2=180,
                              color=color, lw=2.0 * s, zorder=6))
        self.line([x - 0.8 * s, x - 0.8 * s], [y + 0.6 * s, y + 1.3 * s], color=color, lw=2.0 * s, z=6)
        self.line([x + 0.8 * s, x + 0.8 * s], [y + 0.6 * s, y + 1.3 * s], color=color, lw=2.0 * s, z=6)
        self.box(x - 1.3 * s, y - 0.9 * s, 2.6 * s, 1.8 * s, fc=color, ec=color, r=0.25 * s, z=7)
        self.node(x, y + 0.05 * s, 0.22 * s, fc="white", ec="white", z=8)

    def database(self, x, y, w=3.2, h=3.4):
        for i in range(3):
            yy = y + i * h / 3
            self.ax.add_patch(Rectangle((x - w / 2, yy), w, h / 3, fc="#DCE7F4", ec="none", zorder=4))
            self.ax.add_patch(Arc((x, yy), w, 0.9, theta1=180, theta2=360, color=INK, lw=0.9, zorder=6))
        self.line([x - w / 2, x - w / 2], [y, y + h], lw=0.9, z=6)
        self.line([x + w / 2, x + w / 2], [y, y + h], lw=0.9, z=6)
        self.ax.add_patch(Ellipse((x, y + h), w, 0.9, fc="#DCE7F4", ec=INK, lw=0.9, zorder=6))

    def magnifier(self, x, y, r=0.9):
        self.ax.add_patch(Circle((x, y), r, fc="white", ec=INK, lw=1.2, zorder=7))
        self.line([x + 0.7 * r, x + 1.6 * r], [y - 0.7 * r, y - 1.6 * r], lw=2.0, z=7)

    def table(self, x, y, cols, rows, cw, rh, head=True, size=FS - 2, fill=None, z=5):
        n = len(cols)
        self.ax.add_patch(Rectangle((x, y - rh * (rows + 1)), cw * n, rh * (rows + 1), fc="white",
                                    ec=INK, lw=0.8, zorder=z))
        self.ax.add_patch(Rectangle((x, y - rh), cw * n, rh, fc=fill or "#F1F1F1", ec=INK, lw=0.8,
                                    zorder=z))
        for i, c in enumerate(cols):
            self.t(x + cw * (i + 0.5), y - rh / 2, c, size=size, z=z + 2)
            if i:
                self.line([x + cw * i] * 2, [y, y - rh * (rows + 1)], lw=0.6, z=z + 1)
        for j in range(1, rows + 1):
            self.line([x, x + cw * n], [y - rh * j] * 2, lw=0.5, color="#9E9E9E", z=z + 1)

    def save(self, name):
        OUT.mkdir(parents=True, exist_ok=True)
        for ext in ("pdf", "png"):
            self.fig.savefig(OUT / f"{name}.{ext}", dpi=300, facecolor="white")
        plt.close(self.fig)


def panel_label(cv, x, y, letter, title):
    cv.t(x, y, letter, size=FP, weight="bold", ha="left", va="baseline")
    cv.t(x + 2.4, y, title, size=FT + 1, weight="bold", ha="left", va="baseline")


def legend(cv, x, y, items=(("agent", "Agent"), ("search", "Search / replay"),
                            ("artifact", "Artifact"), ("infra", "Infrastructure"))):
    for kind, label in items:
        cv.box(x, y - 0.7, 2.6, 1.4, kind, lw=1.0, r=0.35)
        cv.t(x + 3.3, y, label, size=FS - 1, ha="left")
        x += 3.3 + len(label) * 0.78 + 3.0


# =============================================================================================
# 1. framework overview
# =============================================================================================
def overview_panel_a(cv, top, D):
    """a: hypothesis generation. D = extra height over the 60-unit layout"""
    x0, w = 1.0, 29.0
    panel_label(cv, x0, top, "a", "Hypothesis generation")
    cv.titled(x0, 42.6 + D, w, 12.2, "Catalog + memory", "infra")
    cv.box(x0 + 1.0, 43.6 + D, 15.4, 7.6, "plain", r=0.5)
    cv.t(x0 + 8.7, 50.0 + D, "Inputs + operators", size=FS - 1)
    for i, (a, b) in enumerate([("$x_1$", "AND"), ("$x_2$", r"$\Delta$"), (r"$\cdots$", r"$\cdots$")]):
        cv.t(x0 + 5.0, 48.3 + D - i * 1.6, a, size=FS - 1)
        cv.t(x0 + 12.4, 48.3 + D - i * 1.6, b, size=FS - 1)
    cv.line([x0 + 8.7] * 2, [44.2 + D, 49.0 + D], color="#BDBDBD", lw=0.8)
    cv.doc_stack(x0 + 19.8, 43.8 + D, w=3.8, h=4.6)
    cv.t(x0 + 22.9, 50.0 + D, "Past runs", size=FS - 1)
    cv.arrow((x0 + w / 2, 42.6 + D), (x0 + w / 2, 40.4 + D))

    cv.titled(x0, 30.6 + D, w, 9.8, "Knowledge Agent", "agent")
    cv.tree(x0 + w / 2, 32.0 + D, s=1.35, r=0.55,
            fills=["#9DBCE0", "#9DBCE0", "white", "#9DBCE0", "#9DBCE0", "white", "white"])
    cv.t(x0 + w - 3.0, 33.0 + D, r"$\cdots$", size=FS)
    cv.arrow((x0 + w / 2, 30.6 + D), (x0 + w / 2, 28.4 + D))

    h2 = D / 2
    cv.titled(x0, 9.0, w, 19.4 + D, "Generated hypotheses", "artifact")
    cv.box(x0 + 1.0, 10.0, w - 2.0, 14.4 + D, "plain", r=0.5)
    cv.t(x0 + w / 2, 23.0 + D, "per hypothesis", size=FS - 1, style="italic", color=GREY)
    cv.claim(x0 + 4.0, 18.9 + h2, 1, r=1.35, size=FS - 2)
    cv.claim(x0 + 4.0, 15.2 + h2, 2, r=1.35, size=FS - 2)
    cv.t(x0 + 4.0, 11.6 + h2, "Claims", size=FS - 1)
    cv.small_tree(x0 + 10.3, 19.4 + h2, "AND", 1, 2, s=0.95)
    cv.small_tree(x0 + 16.6, 19.4 + h2, r"$-$", 1, 2, s=0.95)
    cv.t(x0 + 13.45, 11.6 + h2, "Variants", size=FS - 1)
    for yy in (20.2, 18.4, 16.6, 14.8):
        cv.arrow((x0 + 21.3, 17.5 + h2), (x0 + 26.8, yy + h2), lw=0.9, ls=(0, (2, 1.5)), ms=7, rad=-0.15)
    cv.t(x0 + 24.0, 11.6 + h2, "Path\nprediction", size=FS - 1, linespacing=1.0)
    for xx in (x0 + 7.0, x0 + 20.2):
        cv.line([xx, xx], [13.0 + h2, 21.4 + h2], color="#BDBDBD", lw=0.8, ls=(0, (2, 2)))
    legend(cv, x0 + 0.4, 5.2, items=(("agent", "Agent"), ("search", "Search / replay")))
    legend(cv, x0 + 0.4, 2.6, items=(("artifact", "Artifact"), ("infra", "Infrastructure")))



def overview_panel_c(cv, top, D, backtest):
    """c: frozen evaluation. returns (cx, ww)"""
    cx, ww = 84.0, 25.0
    panel_label(cv, cx, top, "c", "Frozen evaluation")
    cv.titled(cx, 42.6 + D, ww, 12.2, "Freeze all candidates", "artifact")
    cv.lock(cx + 4.2, 46.8 + D, s=1.25)
    for xx, s_ in ((cx + 9.6, "parent"), (cx + 17.2, "child")):
        cv.doc(xx, 43.6 + D, w=6.0, h=7.0, lines=0)
        cv.node(xx + 3.0, 48.0 + D, 0.5, fc="white", lw=0.8)
        for dx in (-1.2, 1.2):
            cv.line([xx + 3.0, xx + 3.0 + dx], [48.0 + D, 46.1 + D], lw=0.8)
            cv.node(xx + 3.0 + dx, 46.1 + D, 0.5, fc="#9DBCE0", lw=0.8)
        cv.t(xx + 3.0, 44.6 + D, s_, size=FS - 2, color=GREY)
    cv.arrow((cx + ww / 2, 42.6 + D), (cx + ww / 2, 40.4 + D))

    if backtest:
        cv.titled(cx, 24.6, ww, 15.8 + D, "Backtest", "infra")
        for k, (xx, s_) in enumerate(((cx + 1.2, "Validation"), (cx + 14.8, "Final"))):
            ch = 6.6 + D
            cv.box(xx, 30.0, 9.0, ch, "plain", ec=INK, lw=0.9, r=0.3, z=4)
            cv.lock(xx + 1.6, 30.0 + ch - 2.8, s=0.55)
            cv.node(xx + 7.4, 30.0 + ch - 2.4, 0.9, fc="white", ec=PALETTE["blue_main"], lw=0.9, z=6)
            py_ = 30.0 + ch - 2.4
            cv.ax.add_patch(Polygon([(xx + 7.1, py_ - 0.5), (xx + 7.1, py_ + 0.5), (xx + 7.9, py_)],
                                    closed=True, fc=PALETTE["blue_main"], ec="none", zorder=7))
            gx0, gy0 = xx + 1.2, 31.6
            gh = ch - 5.4
            cv.arrow((gx0, gy0), (gx0 + 7.2, gy0), lw=0.8, ms=5)
            cv.arrow((gx0, gy0), (gx0, gy0 + gh + 0.8), lw=0.8, ms=5)
            rng = np.random.default_rng(20 + k)
            u = np.linspace(0, 1, 50)
            v = 0.8 * u + 0.12 * np.cumsum(rng.normal(0, 1, 50)) / np.sqrt(50)
            v = (v - v.min()) / (v.max() - v.min())
            cv.line(np.linspace(gx0 + 0.3, gx0 + 6.8, 50), gy0 + 0.4 + v * gh,
                    color=PALETTE["blue_main"], lw=0.9, z=6)
            cv.box(xx, 26.8, 9.0, 2.2, "plain", r=0.4)
            cv.t(xx + 4.5, 27.9, s_, size=FS - 1)
        cv.arrow((cx + 10.4, 27.9), (cx + 14.6, 27.9))
    else:
        cv.titled(cx, 24.6, ww, 15.8, "Fixed replay", "infra")
        for xx, s_ in ((cx + 1.2, "Validation"), (cx + 14.8, "Final")):
            cv.doc(xx + 1.3, 30.0, w=6.4, h=6.0, lines=0)
            cv.lock(xx + 2.8, 34.2, s=0.5)
            cv.node(xx + 4.6, 34.0, 0.45, fc="white", lw=0.8)
            for dx in (-1.1, 1.1):
                cv.line([xx + 4.6, xx + 4.6 + dx], [34.0, 32.2], lw=0.8)
                cv.node(xx + 4.6 + dx, 32.2, 0.45, fc="#9DBCE0", lw=0.8)
            cv.box(xx, 26.8, 9.0, 2.2, "plain", r=0.4)
            cv.t(xx + 4.5, 27.9, s_, size=FS - 1)
        cv.arrow((cx + 10.4, 27.9), (cx + 14.6, 27.9))
    cv.t(cx + ww / 2, 25.6, "no reselection", size=FS - 2, style="italic", color=GREY)
    cv.arrow((cx + ww / 2, 24.6), (cx + ww / 2, 22.4))

    cv.titled(cx, 9.0, ww, 13.4, "Artifacts + memory", "artifact")
    cv.doc_stack(cx + 2.4, 11.0, w=4.4, h=5.2)
    cv.database(cx + 20.0, 11.6, w=4.0, h=4.4)
    cv.t(cx + 12.8, 13.6, "future\nruns", size=FS - 1, color=GREY, linespacing=1.0)
    cv.arrow((cx + 8.8, 13.6), (cx + 10.4, 13.6), lw=0.9, ms=6)
    cv.arrow((cx + 15.2, 13.6), (cx + 17.2, 13.6), lw=0.9, ms=6)

    return cx, ww


def execution_engine(cv, bx, w):
    cv.titled(bx, 0.6, w, 5.2, "", "infra")
    cv.t(bx + 1.0, 3.2, "Execution\nengine", size=FS - 1, weight="bold", ha="left", linespacing=1.0)
    ox0 = bx + 13.0
    for i, (wb, wa) in enumerate([(3.0, 1.2), (2.2, 2.0), (1.4, 2.8)]):
        yy = 2.4 + i * 0.8
        cv.ax.add_patch(Rectangle((ox0 - wb, yy), wb, 0.6, fc=PALETTE["green_3"], ec="none", zorder=5))
        cv.ax.add_patch(Rectangle((ox0, yy), wa, 0.6, fc=PALETTE["red_2"], ec="none", zorder=5))
    cv.line([ox0, ox0], [2.2, 4.8], lw=0.8, z=6)
    cv.t(ox0, 1.4, "Order book", size=FS - 3)
    qx = bx + 19.5
    for i in range(3):
        cv.ax.add_patch(Rectangle((qx + i * 1.4, 2.6), 1.1, 1.6, fc="#9DBCE0" if i == 0 else "white",
                                  ec=INK, lw=0.7, zorder=5))
    cv.t(qx + 2.0, 1.4, "Queue", size=FS - 3)
    fx = bx + 27.5
    cv.ax.add_patch(Rectangle((fx - 1.6, 2.7), 1.4, 1.4, fc="#9DBCE0", ec=INK, lw=0.7, zorder=5))
    for dy in (0.8, -0.8):
        cv.arrow((fx - 0.1, 3.4), (fx + 1.3, 3.4 + dy), lw=0.8, ms=5)
    cv.t(fx, 1.4, "Fills", size=FS - 3)
    kx = bx + 36.0
    for i in range(3):
        cv.ax.add_patch(Ellipse((kx, 2.6 + i * 0.55), 3.0, 0.9, fc="#F1E3B0", ec=INK, lw=0.7,
                                zorder=5 + i))
    cv.t(kx, 1.4, "Cash + costs", size=FS - 3)


def framework_overview():
    W, H = 110, 60
    cv = Canvas(W, H)
    top = 57.2
    x0, w = 1.0, 29.0
    overview_panel_a(cv, top, 0.0)

    # ---- b: discovery and refinement ---------------------------------------------------------
    bx, cw = 34.0, 27.0
    panel_label(cv, bx, top, "b", "Discovery and refinement")
    cv.arrow((x0 + w, 18.0), (bx - 1.6, 18.0), style="-")
    cv.path_arrow([(bx - 1.6, 18.0), (bx - 1.6, 50.5), (bx, 50.5)])

    cv.titled(bx, 46.6, cw, 8.2, "Entry grid search", "search")
    gx, gy = bx + 4.2, 48.0
    for i in range(6):
        for j in range(3):
            fc = PALETTE["green_3"] if i == 3 else "white"
            cv.ax.add_patch(Rectangle((gx + i * 1.6, gy + j * 1.0), 1.6, 1.0, fc=fc, ec=GREY,
                                      lw=0.6, zorder=5))
    cv.arrow((gx - 0.7, gy), (gx - 0.7, gy + 3.6), lw=0.9, ms=6)
    cv.arrow((gx, gy - 0.6), (gx + 10.2, gy - 0.6), lw=0.9, ms=6)
    cv.t(gx - 1.7, gy + 1.8, "$b$", size=FS)
    cv.t(gx + 11.2, gy - 0.6, "$a$", size=FS)
    cv.t(bx + 21.5, 49.5, "Net", size=FS - 1)
    cv.arrow((bx + 16.6, 49.5), (bx + 19.6, 49.5), lw=0.9, ms=6)
    cv.arrow((bx + cw / 2, 46.6), (bx + cw / 2, 44.6))

    cv.titled(bx, 36.8, cw, 7.8, "Exit search", "search")
    ex = [bx + 5.0, bx + 13.5, bx + 22.0]
    t = np.linspace(0, 1, 30)
    yy = 39.0 + 1.7 * t + 0.35 * np.sin(t * 14)
    cv.line(ex[0] - 3 + 6 * t, yy, lw=1.0)
    cv.line([ex[0] - 3, ex[0] + 3], [40.2] * 2, color=PALETTE["red_strong"], lw=1.0, ls=(0, (3, 2)))
    cv.line(ex[1] - 3 + 6 * t, yy, lw=1.0)
    peak = np.maximum.accumulate(yy) - 0.8
    cv.line(ex[1] - 3 + 6 * t[15:], peak[15:], color="#3F8A3F", lw=1.0, ls=(0, (3, 2)))
    cv.node(ex[2], 40.0, 1.3, fc="white", ec=INK, lw=1.0)
    cv.line([ex[2], ex[2]], [40.0, 41.0], lw=1.0, z=6)
    cv.line([ex[2], ex[2] + 0.7], [40.0] * 2, lw=1.0, z=6)
    for xx, s_ in zip(ex, ["Level", "Trail", "Time"]):
        cv.t(xx, 37.7, s_, size=FS - 1.5)
    cv.arrow((bx + cw / 2, 36.8), (bx + cw / 2, 34.8))

    cv.titled(bx, 25.6, cw + 5.0, 9.2, "Ledger + diagnostics", "artifact")
    cv.table(bx + 1.0, 31.4, ["Post", "Fill", "Exit", "Net"], 3, 3.6, 1.3, size=FS - 3)
    lx = bx + 16.8
    cv.t(lx, 31.0, "expected", size=FS - 2, ha="left", color=GREY)
    cv.line([lx, lx + 13], [29.9, 29.9], lw=0.9)
    for xx in (lx + 1.5, lx + 6.5, lx + 11.5):
        cv.node(xx, 29.9, 0.42, fc="#9DBCE0", lw=0.8)
    cv.t(lx, 28.3, "observed", size=FS - 2, ha="left", color=GREY)
    ox = np.linspace(lx, lx + 13, 40)
    cv.line(ox, 27.3 - 0.7 * np.sin((ox - lx) / 13 * np.pi), lw=0.9)
    for xx, fc in ((lx + 1.5, "#9DBCE0"), (lx + 6.5, PALETTE["highlight"]), (lx + 11.5, "#9DBCE0")):
        cv.node(xx, 27.3 - 0.7 * np.sin((xx - lx) / 13 * np.pi), 0.42, fc=fc, lw=0.8)
    cv.arrow((bx + cw / 2, 25.6), (bx + cw / 2, 23.6))

    cv.titled(bx, 16.4, cw + 5.0, 7.2, "Feedback Agent", "agent")
    cv.table(bx + 1.2, 20.2, ["", "", ""], 1, 1.3, 0.9, size=6)
    cv.magnifier(bx + 4.9, 18.7, 0.65)
    cv.arrow((bx + 7.0, 19.0), (bx + 9.2, 19.0), lw=0.9, ms=6)
    for xx, s_, fc in ((bx + 12.2, "candidate\nmechanism", "#9DBCE0"),
                       (bx + 22.6, "rival\nexplanation", "white")):
        cv.node(xx, 20.2, 0.5, fc=fc, lw=0.8)
        for dx in (-1.0, 1.0):
            cv.line([xx, xx + dx], [20.2, 18.3], lw=0.8)
            cv.node(xx + dx, 18.3, 0.5, fc=fc, lw=0.8)
        cv.t(xx + 1.9, 19.3, s_, size=FS - 2.5, ha="left", color=GREY, linespacing=1.0)
    cv.arrow((bx + cw / 2, 16.4), (bx + cw / 2, 14.4))

    cv.titled(bx, 7.4, cw, 7.0, "Entry Refinement Agent", "agent")
    for xx, hl, s_, lx_, ha in ((bx + 9.0, None, "before", -2.0, "right"), (bx + 18.0, 2, "after", 2.0, "left")):
        cv.node(xx, 10.9, 0.5, fc="#9DBCE0", lw=0.8)
        for k, dx in enumerate((-1.1, 1.1)):
            cv.line([xx, xx + dx], [10.9, 9.0], lw=0.8)
            hk = hl == k + 1
            cv.node(xx + dx, 9.0, 0.5, fc=PALETTE["highlight"] if hk else "#9DBCE0",
                    ec=PALETTE["red_strong"] if hk else INK, lw=0.8)
        cv.t(xx + lx_, 9.9, s_, size=FS - 2, ha=ha, color=GREY)
    cv.arrow((bx + 11.3, 9.9), (bx + 15.7, 9.9), lw=1.0)

    rx = bx + cw + 2.0
    cv.titled(rx, 7.4, 13.0, 7.0, "Child replay", "search")
    cv.line([rx + 1.2, rx + 11.8], [10.3, 10.3], lw=0.9)
    for xx, fc, s_ in ((rx + 2.2, "white", "Post"), (rx + 6.5, "#9DBCE0", "Partial\nfill"),
                       (rx + 10.8, PALETTE["highlight"], "Exit")):
        cv.node(xx, 10.3, 0.45, fc=fc, lw=0.8)
        cv.t(xx, 8.7, s_, size=FS - 3.5, va="center", linespacing=0.95)
    cv.arrow((bx + cw, 10.9), (rx, 10.9))
    cv.path_arrow([(rx + 6.5, 14.4), (rx + 6.5, 30.2), (bx + cw + 5.0, 30.2)])
    child_out = rx + 13.0

    execution_engine(cv, bx, cw + 15.0)

    cx, ww = overview_panel_c(cv, top, 0.0, False)

    # parents / children into the freeze box
    cv.path_arrow([(bx + cw, 40.7), (cx - 2.6, 40.7), (cx - 2.6, 49.6), (cx, 49.6)])
    cv.t(cx - 9.5, 41.6, "parents", size=FS - 1, weight="bold")
    cv.path_arrow([(child_out, 10.9), (cx - 1.2, 10.9), (cx - 1.2, 45.4), (cx, 45.4)])
    cv.t(cx - 2.1, 27.0, "children", size=FS - 1, weight="bold", rotation=90)
    cv.save("framework_overview")


def chip(cv, x, y, text, w=None, h=1.3, size=FS - 3.5, fc="white", ec="#9E9E9E", color=INK, lw=0.7,
         ha="center"):
    """small labelled pill centred at (x, y)"""
    w = w or cv.text_width(text, size) + 1.0
    cv.box(x - w / 2, y - h / 2, w, h, fc=fc, ec=ec, lw=lw, r=0.3, z=5)
    cv.t(x if ha == "center" else x - w / 2 + 0.5, y, text, size=size, color=color, ha=ha, z=7)
    return w


def mini_tree(cv, x, y, root, leaves, dx=3.3, drop=2.4, size=FS - 3.5, hl=None):
    """operator root with leaf expressions; hl = index of a highlighted (new) leaf"""
    n = len(leaves)
    xs = [x + (i - (n - 1) / 2) * dx for i in range(n)]
    for xx in xs:
        cv.line([x, xx], [y, y - drop], lw=0.8, z=4)
    cv.op(x, y, root, h=1.3, size=size, min_w=2.2)
    for i, (xx, lab) in enumerate(zip(xs, leaves)):
        if i == hl:
            w = cv.text_width(lab, size) + 1.1
            cv.box(xx - w / 2, y - drop - 0.65, w, 1.3, fc=PALETTE["highlight"], ec=PALETTE["red_strong"],
                   lw=0.9, r=0.3, z=5)
            cv.t(xx, y - drop, lab, size=size, z=7)
        else:
            cv.op(xx, y - drop, lab, h=1.3, size=size, min_w=1.8)
    return xs


def loop_icon(cv, x, y, r=1.4, label="$R$"):
    cv.ax.add_patch(Arc((x, y), 2 * r, 2 * r, theta1=40, theta2=340, color=PALETTE["blue_main"], lw=1.6,
                        zorder=6))
    a = np.deg2rad(40)
    tip = (x + r * np.cos(a), y + r * np.sin(a))
    cv.ax.add_patch(Polygon([tip, (tip[0] - 0.75, tip[1] + 0.05), (tip[0] - 0.15, tip[1] - 0.7)], closed=True,
                            fc=PALETTE["blue_main"], ec="none", zorder=7))
    cv.t(x, y, label, size=FS - 1, color=PALETTE["blue_main"], z=7)


def dami_panel_a(cv, top):
    x0, w = 1.0, 29.0
    panel_label(cv, x0, top, "a", "Hypothesis generation")
    # catalog + memory
    cv.titled(x0, 46.6, w, 12.2, "Catalog + memory", "infra")
    cv.box(x0 + 1.0, 47.4, 18.2, 8.6, "plain", r=0.5)
    cv.t(x0 + 1.7, 55.1, "Inputs + operators", size=FS - 2, weight="bold", ha="left")
    obx = x0 + 4.4
    for i, (wb, wa) in enumerate([(2.2, 1.0), (1.7, 1.6), (1.2, 2.1), (0.8, 2.4)]):
        yy = 52.6 - i * 0.9
        cv.ax.add_patch(Rectangle((obx - wb, yy), wb, 0.6, fc=PALETTE["blue_secondary"], alpha=0.8,
                                  ec="none", zorder=5))
        cv.ax.add_patch(Rectangle((obx, yy), wa, 0.6, fc=PALETTE["red_2"], ec="none", zorder=5))
    cv.line([obx, obx], [49.5, 53.5], lw=0.7, z=6)
    cv.t(obx, 48.5, "order book", size=FS - 4, color=GREY)
    for i, s_ in enumerate(["price", "qty", "volume", "time"]):
        cv.t(x0 + 8.0, 53.4 - i * 1.3, s_, size=FS - 3.5, ha="left")
    for i, s_ in enumerate(["compare", "difference", "rolling z", "persistence", "sequence"]):
        chip(cv, x0 + 15.2, 53.9 - i * 1.3, s_, w=6.2, h=1.05, size=FS - 4)
    cv.doc_stack(x0 + 21.2, 48.2, w=3.6, h=4.2)
    cv.t(x0 + 23.6, 54.6, "permitted\npast runs", size=FS - 2.5, linespacing=1.0)
    cv.arrow((x0 + w / 2, 46.6), (x0 + w / 2, 44.4))
    # knowledge agent
    cv.titled(x0, 34.6, w, 9.8, "Knowledge Agent", "agent")
    chip(cv, x0 + 4.2, 39.2, "catalog", size=FS - 3.5)
    chip(cv, x0 + 4.2, 36.9, "memory", size=FS - 3.5)
    tx = x0 + w / 2
    cv.arrow((x0 + 7.1, 39.2), (tx - 3.4, 38.4), lw=0.8, ms=5)
    cv.arrow((x0 + 7.1, 36.9), (tx - 3.4, 37.6), lw=0.8, ms=5)
    cv.tree(tx, 35.8, s=0.95, r=0.45,
            fills=["#9DBCE0", "#9DBCE0", "white", "#9DBCE0", "#9DBCE0", "white", "white"])
    cv.t(tx, 40.4, "search, combine, reason", size=FS - 3, style="italic", color=GREY)
    cv.arrow((tx + 3.6, 37.9), (x0 + w - 6.6, 37.9), lw=0.8, ms=5)
    chip(cv, x0 + w - 3.6, 37.9, "strategies", size=FS - 3.5)
    cv.arrow((x0 + w / 2, 34.6), (x0 + w / 2, 32.4))
    # generated hypotheses
    cv.titled(x0, 9.0, w, 23.4, "Generated hypotheses", "artifact")
    cv.box(x0 + 1.0, 10.0, w - 2.0, 19.6, "plain", r=0.5)
    cv.t(x0 + w - 1.8, 28.7, "per hypothesis", size=FS - 3, style="italic", color=GREY, ha="right")
    lx = x0 + 1.8
    cv.t(lx, 28.7, "Claims", size=FS - 2, weight="bold", ha="left")
    for k, obs, xx in ((1, "observable $x$", lx + 1.4), (2, "observable $y$", lx + 13.8)):
        cv.claim(xx, 26.4, k, r=1.05, size=FS - 3.5)
        cv.t(xx + 1.6, 26.4, obs, size=FS - 3, ha="left")
    cv.line([x0 + 1.6, x0 + w - 1.6], [24.8, 24.8], color="#E0E0E0", lw=0.8)
    cv.t(lx, 23.9, "Variants", size=FS - 2, weight="bold", ha="left")
    for vid, root, xx, params in (("V1", "AND", x0 + 8.4, "$a, b$"), ("V2", "$-$", x0 + 20.6, "$c$")):
        cv.node(xx - 5.0, 21.4, 0.95, fc=LIGHT_BLUE, ec=PALETTE["blue_main"], lw=1.0, label=vid,
                size=FS - 4, color=PALETTE["blue_main"])
        cv.small_tree(xx, 22.0, root, 1, 2, s=0.8)
        cv.t(xx + 3.6, 20.2, params, size=FS - 3, ha="left", color=GREY)
    cv.line([x0 + 1.6, x0 + w - 1.6], [18.0, 18.0], color="#E0E0E0", lw=0.8)
    cv.t(lx, 17.1, "Path prediction", size=FS - 2, weight="bold", ha="left")
    cv.t(x0 + w - 1.8, 17.1, "categorical", size=FS - 3, style="italic", color=GREY, ha="right")
    fields = ["bid move after fill", "move before fill", "fill rate", "spread selection",
              "opportunity selection", "loss pattern"]
    for i, f in enumerate(fields):
        r_, c_ = divmod(i, 2)
        chip(cv, x0 + 7.9 + c_ * 13.2, 15.1 - r_ * 1.75, f, w=12.4, h=1.35, size=FS - 3.5,
             fc="#FAFAFA")
    legend(cv, x0 + 0.4, 5.2, items=(("agent", "Agent"), ("search", "Search / replay")))
    legend(cv, x0 + 0.4, 2.6, items=(("artifact", "Artifact"), ("infra", "Infrastructure")))
    return x0, w


def dami_panel_c(cv, top):
    cx, ww = 84.0, 25.0
    panel_label(cv, cx, top, "c", "Frozen evaluation")
    cv.titled(cx, 46.6, ww, 12.2, "Freeze all candidates", "artifact")
    cv.lock(cx + 4.2, 51.4, s=1.25)
    for xx, s_ in ((cx + 9.6, "parent"), (cx + 17.2, "child")):
        cv.doc(xx, 48.8, w=6.0, h=6.2, lines=0)
        cv.node(xx + 3.0, 53.0, 0.45, fc="white", lw=0.8)
        for dx in (-1.1, 1.1):
            cv.line([xx + 3.0, xx + 3.0 + dx], [53.0, 51.4], lw=0.8)
            cv.node(xx + 3.0 + dx, 51.4, 0.45, fc="#9DBCE0", lw=0.8)
        cv.t(xx + 3.0, 49.7, s_, size=FS - 2.5, color=GREY)
    cv.t(cx + ww / 2, 47.5, "entry, exit and parameters fixed", size=FS - 3, style="italic", color=GREY)
    cv.arrow((cx + ww / 2, 46.6), (cx + ww / 2, 44.4))

    cv.titled(cx, 24.6, ww, 19.8, "Backtest", "infra")
    segs = [("discovery", PALETTE["green_1"], "#5E9E5E"), ("validation", LIGHT_BLUE, PALETTE["blue_secondary"]),
            ("final", PALETTE["red_1"], PALETTE["red_2"])]
    sx = cx + 1.2
    for lab, fc, ec in segs:
        cv.box(sx, 40.1, 7.4, 1.4, fc=fc, ec=ec, lw=0.8, r=0.2, z=4)
        cv.t(sx + 3.7, 40.8, lab, size=FS - 3.5)
        sx += 7.6
    cv.arrow((cx + 1.2, 39.4), (cx + ww - 1.0, 39.4), lw=0.7, ms=5)
    cv.t(cx + ww - 1.0, 38.5, "dates", size=FS - 4, ha="right", color=GREY)
    for k, (xx, s_) in enumerate(((cx + 1.2, "Validation"), (cx + 14.8, "Final"))):
        cv.box(xx, 29.8, 9.0, 8.0, "plain", ec=INK, lw=0.9, r=0.3, z=4)
        cv.lock(xx + 1.5, 35.4, s=0.5)
        cv.node(xx + 7.5, 35.8, 0.8, fc="white", ec=PALETTE["blue_main"], lw=0.9, z=6)
        cv.ax.add_patch(Polygon([(xx + 7.2, 35.35), (xx + 7.2, 36.25), (xx + 7.95, 35.8)], closed=True,
                                fc=PALETTE["blue_main"], ec="none", zorder=7))
        gx0, gy0 = xx + 1.2, 30.8
        cv.arrow((gx0, gy0), (gx0 + 7.2, gy0), lw=0.8, ms=5)
        cv.arrow((gx0, gy0), (gx0, gy0 + 4.2), lw=0.8, ms=5)
        rng = np.random.default_rng(20 + k)
        u = np.linspace(0, 1, 50)
        v = 0.8 * u + 0.12 * np.cumsum(rng.normal(0, 1, 50)) / np.sqrt(50)
        v = (v - v.min()) / (v.max() - v.min())
        cv.line(np.linspace(gx0 + 0.3, gx0 + 6.8, 50), gy0 + 0.3 + v * 3.4, color=PALETTE["blue_main"],
                lw=0.9, z=6)
        cv.box(xx, 26.8, 9.0, 2.2, "plain", r=0.4)
        cv.t(xx + 4.5, 27.9, s_, size=FS - 1)
    cv.arrow((cx + 10.4, 27.9), (cx + 14.6, 27.9))
    cv.t(cx + ww / 2, 25.6, "same frozen set, no reselection", size=FS - 2.5, style="italic", color=GREY)
    cv.arrow((cx + ww / 2, 24.6), (cx + ww / 2, 22.4))

    cv.titled(cx, 9.0, ww, 13.4, "Artifacts + memory", "artifact")
    cv.doc_stack(cx + 2.4, 12.4, w=4.4, h=5.0)
    cv.t(cx + 4.6, 11.0, "run artifacts", size=FS - 3, color=GREY)
    cv.database(cx + 20.0, 12.8, w=4.0, h=4.2)
    cv.t(cx + 20.0, 11.0, "memory", size=FS - 3, color=GREY)
    cv.arrow((cx + 8.4, 15.0), (cx + 17.6, 15.0), lw=0.9, ms=6)
    cv.t(cx + 13.0, 16.0, "future runs", size=FS - 2.5, color=GREY)
    cv.t(cx + ww / 2, 9.8, "read back as permitted past runs", size=FS - 3.5, style="italic", color=GREY)
    return cx, ww


def framework_discovery_backtest():
    """DAMI_Main_Framework_Discovery_Backtest: entry/exit search + backtest as one Discovery
    component, the Entry Refinement Stage loop emphasised, components drawn in detail"""
    W, H = 110, 64
    cv = Canvas(W, H)
    top = H - 2.8
    x0, w = dami_panel_a(cv, top)

    # ---- b: discovery and refinement ---------------------------------------------------------
    bx, bw = 34.0, 44.0
    panel_label(cv, bx, top, "b", "Discovery and refinement")
    dy0, dh = 47.4, 11.4
    cv.arrow((x0 + w, 20.0), (bx - 2.6, 20.0), style="-")
    cv.path_arrow([(bx - 2.6, 20.0), (bx - 2.6, dy0 + dh / 2), (bx, dy0 + dh / 2)])

    cv.titled(bx, dy0, bw, dh, "Discovery", "search")
    cv.t(bx + bw - 1.0, dy0 + dh - 1.3, "objective: Net", size=FS - 2.5, ha="right", style="italic", color=GREY)
    sw = (bw - 2.0 - 2 * 2.4) / 3
    sxs = [bx + 1.0 + i * (sw + 2.4) for i in range(3)]
    for i, (sx, lab) in enumerate(zip(sxs, ["Entry grid search", "Exit search", "Backtest"])):
        cv.box(sx, dy0 + 0.8, sw, dh - 3.6, "plain", r=0.4)
        cv.t(sx + sw / 2, dy0 + dh - 3.9, lab, size=FS - 2, weight="bold")
        if i:
            cv.arrow((sx - 2.4, dy0 + 4.2), (sx, dy0 + 4.2), lw=1.0, ms=7)
    # entry grid search: parameter grid, best cell by Net
    gx, gy = sxs[0] + 2.6, dy0 + 2.3
    for i in range(6):
        for j in range(3):
            fc = PALETTE["green_3"] if (i, j) == (3, 1) else ("#EEF7EE" if i == 3 or j == 1 else "white")
            cv.ax.add_patch(Rectangle((gx + i * 1.2, gy + j * 0.8), 1.2, 0.8, zorder=5, lw=0.5, ec=GREY, fc=fc))
    cv.arrow((gx - 0.6, gy), (gx - 0.6, gy + 3.0), lw=0.8, ms=5)
    cv.arrow((gx, gy - 0.5), (gx + 8.0, gy - 0.5), lw=0.8, ms=5)
    cv.t(gx - 1.5, gy + 1.3, "$b$", size=FS - 1)
    cv.t(gx + 8.7, gy - 0.5, "$a$", size=FS - 1)
    cv.t(sxs[0] + sw / 2, dy0 + 6.1, "parameter grid, max Net", size=FS - 4, color=GREY)
    # exit search: upper and lower rules from the exit catalog
    t = np.linspace(0, 1, 30)
    cells = [("target", 0), ("trailing", 1), ("price stop", 2), ("time stop", 3)]
    for lab, k in cells:
        r_, c_ = divmod(k, 2)
        ix = sxs[1] + 0.6 + c_ * (sw / 2)
        iy = dy0 + 4.0 - r_ * 2.4
        if lab == "time stop":
            cv.node(ix + 0.85, iy + 0.7, 0.7, fc="white", ec=INK, lw=0.8)
            cv.line([ix + 0.85, ix + 0.85], [iy + 0.7, iy + 1.15], lw=0.8, z=6)
            cv.line([ix + 0.85, ix + 1.2], [iy + 0.7, iy + 0.7], lw=0.8, z=6)
        else:
            yy = iy + 0.2 + 1.0 * t + 0.2 * np.sin(t * 14)
            cv.line(ix + 1.7 * t, yy, lw=0.8)
            if lab == "target":
                cv.line([ix, ix + 1.7], [iy + 1.35] * 2, color="#3F8A3F", lw=0.8, ls=(0, (2, 1.2)))
            elif lab == "trailing":
                peak = np.maximum.accumulate(yy) - 0.45
                cv.line(ix + 1.7 * t[12:], peak[12:], color="#3F8A3F", lw=0.8, ls=(0, (2, 1.2)))
            else:
                cv.line([ix, ix + 1.7], [iy + 0.05] * 2, color=PALETTE["red_strong"], lw=0.8, ls=(0, (2, 1.2)))
        cv.t(ix + 2.0, iy + 0.7, lab, size=FS - 4.5, ha="left")
    cv.t(sxs[1] + sw / 2, dy0 + 6.1, "upper and lower rules", size=FS - 4, color=GREY)
    # backtest
    px0, py0, pw0, ph0 = sxs[2] + 1.2, dy0 + 1.6, sw - 5.0, 3.8
    cv.arrow((px0, py0), (px0 + pw0, py0), lw=0.8, ms=5)
    cv.arrow((px0, py0), (px0, py0 + ph0), lw=0.8, ms=5)
    rng = np.random.default_rng(7)
    u = np.linspace(0, 1, 60)
    v = 0.75 * u + 0.18 * np.cumsum(rng.normal(0, 1, 60)) / np.sqrt(60)
    v = (v - v.min()) / (v.max() - v.min())
    cv.line(px0 + 0.3 + (pw0 - 0.8) * u, py0 + 0.3 + v * (ph0 - 0.8), color=PALETTE["blue_main"], lw=0.9)
    pbx, pby = sxs[2] + sw - 1.8, dy0 + 3.4
    cv.node(pbx, pby, 1.1, fc="white", ec=PALETTE["blue_main"], lw=1.0)
    cv.ax.add_patch(Polygon([(pbx - 0.35, pby - 0.55), (pbx - 0.35, pby + 0.55), (pbx + 0.55, pby)], closed=True,
                            fc=PALETTE["blue_main"], ec="none", zorder=7))
    cv.t(sxs[2] + sw / 2, dy0 + 6.1, "net after costs", size=FS - 4, color=GREY)

    # ---- Entry Refinement Stage (emphasised loop) ----------------------------------------------
    fx0, fy0, fx1, fy1 = 32.6, 7.4, 79.6, 45.2
    cv.box(fx0, fy0, fx1 - fx0, fy1 - fy0, fc="#F6F9FD", ec=PALETTE["blue_main"], lw=2.0, r=1.2, z=0.5)
    cv.t(fx1 - 1.0, fy1 - 1.2, "Entry Refinement Stage", size=FT + 0.5, weight="bold", ha="right",
         color=PALETTE["blue_main"])
    cv.t(fx0 + 1.0, fy1 - 1.2, "$R$ rounds, $R\\leq 10$", size=FS - 2, ha="left", color=PALETTE["blue_main"])
    c1x, c2x, bw2 = 33.6, 58.2, 20.2
    r1y, r2y, bh = 27.6, 9.0, 14.8
    cv.arrow((c1x + 13.4, dy0), (c1x + 13.4, r1y + bh), lw=1.1)
    cv.t(c1x + 13.9, 46.3, "parents", size=FS - 3, ha="left", color=GREY)

    # ledger + diagnostics (top left)
    cv.titled(c1x, r1y, bw2, bh, "Ledger + diagnostics", "artifact", lw=1.3)
    lt, cwl = c1x + 1.0, 6.05
    cv.table(lt, 39.7, ["status", "exit", "net"], 3, cwl, 1.0, size=FS - 3.5)
    rows = [("FILLED", "trailing", "+", "#3F8A3F"), ("UNFILLED", r"$-$", r"$\cdot$", GREY),
            ("FILLED", "time stop", r"$-$", PALETTE["red_strong"])]
    for j, (st, ex_, nt, colr) in enumerate(rows):
        yy = 39.7 - 1.0 * (j + 1.5)
        cv.t(lt + cwl * 0.5, yy, st, size=FS - 4)
        cv.t(lt + cwl * 1.5, yy, ex_, size=FS - 4)
        cv.t(lt + cwl * 2.5, yy, nt, size=FS - 1.5, color=colr, weight="bold")
    cv.t(lt, 34.9, "loss cohorts", size=FS - 3.5, ha="left", color=GREY)
    bx0, bwid = lt, 3 * cwl
    for lab, frac, fc in (("recovery", 0.27, PALETTE["green_2"]), ("reversal", 0.25, "#F3E3A1"),
                          ("cost", 0.19, PALETTE["neutral"]), ("adverse", 0.29, PALETTE["red_2"])):
        cv.ax.add_patch(Rectangle((bx0, 32.8), bwid * frac, 1.3, fc=fc, ec="white", lw=0.6, zorder=5))
        cv.t(bx0 + bwid * frac / 2, 33.45, lab, size=FS - 4, z=7)
        bx0 += bwid * frac
    cv.t(lt, 31.3, "expected", size=FS - 3.5, ha="left", color=GREY)
    cv.t(lt, 29.3, "observed", size=FS - 3.5, ha="left", color=GREY)
    lx = lt + 6.4
    cv.line([lx, lx + 11.8], [31.3, 31.3], lw=0.9, ls=(0, (3, 1.5)))
    ox = np.linspace(lx, lx + 11.8, 40)
    cv.line(ox, 29.6 - 0.6 * np.sin((ox - lx) / 11.8 * np.pi), lw=0.9)
    for xx, fc in ((lx + 1.2, "#9DBCE0"), (lx + 5.9, PALETTE["highlight"]), (lx + 10.6, "#9DBCE0")):
        cv.node(xx, 31.3, 0.36, fc="#9DBCE0", lw=0.7)
        cv.node(xx, 29.6 - 0.6 * np.sin((xx - lx) / 11.8 * np.pi), 0.36, fc=fc, lw=0.7)
    cv.line([lx + 5.9, lx + 5.9], [30.9, 29.4], color=PALETTE["red_strong"], lw=0.7, ls=(0, (1.5, 1)))

    # feedback agent (bottom left)
    cv.titled(c1x, r2y, bw2, bh, "Feedback Agent", "agent", lw=1.3)
    cv.table(c1x + 1.1, 19.6, ["", "", ""], 2, 1.2, 0.8, size=6)
    cv.line([c1x + 1.1, c1x + 4.7], [18.0, 18.0], color=PALETTE["red_strong"], lw=1.4, z=8)
    cv.t(c1x + 2.9, 16.0, "loss\nledger", size=FS - 3.5, color=GREY, linespacing=1.0)
    cv.arrow((c1x + 5.0, 18.4), (c1x + 6.2, 18.4), lw=0.9, ms=5)
    cv.box(c1x + 6.3, 16.6, 4.6, 3.6, "plain", ec=PALETTE["blue_secondary"], lw=0.9, r=0.4, z=5)
    cv.t(c1x + 8.6, 18.4, "loss\nfeedback", size=FS - 3.5, linespacing=1.0, z=7)
    cv.arrow((c1x + 11.0, 18.4), (c1x + 12.4, 18.4), lw=0.9, ms=5)
    for yy, lab, fc in ((20.4, "candidate\nmechanism", "#9DBCE0"), (15.6, "rival\nexplanation", "white")):
        xx = c1x + 13.9
        cv.node(xx, yy + 0.6, 0.38, fc=fc, lw=0.7)
        for dx in (-0.8, 0.8):
            cv.line([xx, xx + dx], [yy + 0.6, yy - 0.6], lw=0.7)
            cv.node(xx + dx, yy - 0.6, 0.38, fc=fc, lw=0.7)
        cv.t(xx + 1.1, yy, lab, size=FS - 4, ha="left", color=GREY, linespacing=1.0)
    cv.t(c1x + bw2 / 2, 10.3, "hypotheses: up to 3 proposals", size=FS - 3.5, style="italic", color=GREY)

    # entry refinement agent (bottom right)
    cv.titled(c2x, r2y, bw2, bh, "Entry Refinement Agent", "agent", lw=1.3)
    mini_tree(cv, c2x + 4.1, 20.0, "AND", ["$x>a$", "$y<b$"], dx=3.6, size=FS - 4.5)
    mini_tree(cv, c2x + 14.6, 20.0, "AND", ["$x>a$", "$y<b$", "$z>c$"], dx=3.6, hl=2, size=FS - 4.5)
    cv.arrow((c2x + 7.5, 18.9), (c2x + 9.2, 18.9), lw=1.0, ms=6)
    cv.t(c2x + 4.0, 15.9, "parent entry", size=FS - 3.5, color=GREY)
    cv.t(c2x + 14.6, 15.9, "child entry", size=FS - 3.5, color=GREY)
    cv.t(c2x + bw2 / 2, 14.3, "complete new entry expression", size=FS - 3.5, style="italic", color=GREY)
    w1 = chip(cv, c2x + 5.6, 11.4, "     exit inherited", size=FS - 3.5, fc="#FCEEEC", ec=PALETTE["red_2"])
    cv.lock(c2x + 5.6 - w1 / 2 + 0.9, 11.3, s=0.33)
    chip(cv, c2x + 15.4, 11.4, "grid $\\leq$ 50 cells", size=FS - 3.5)

    # child backtest (top right)
    cv.titled(c2x, r1y, bw2, bh, "Child Backtest", "search", lw=1.3)
    cv.doc(c2x + 1.0, 32.0, w=2.6, h=3.2, lines=2)
    cv.lock(c2x + 3.4, 35.0, s=0.3)
    cv.t(c2x + 2.3, 30.4, "parent\nexit", size=FS - 3.5, linespacing=0.95)
    ax0, ay0, aw, ah = c2x + 6.4, 29.2, bw2 - 7.4, 9.0
    cv.arrow((ax0, ay0), (ax0 + aw, ay0), lw=0.8, ms=5)
    cv.arrow((ax0, ay0), (ax0, ay0 + ah), lw=0.8, ms=5)
    cv.t(ax0 - 0.5, ay0 + ah / 2, "account value", size=FS - 4, rotation=90, ha="right", color=GREY)
    cv.t(ax0 + aw, ay0 - 0.9, "time", size=FS - 4, ha="right", color=GREY)
    u = np.linspace(0, 1, 60)
    vp = 0.12 + 0.55 * u + 0.05 * np.sin(u * 19)
    cv.line(ax0 + 0.3 + (aw - 0.8) * u, ay0 + ah * vp, color=GREY, lw=0.9, ls=(0, (3, 1.5)))
    v = np.where(u < 0.35, 0.12 + 0.03 * np.sin(u * 40), 0.12 + (u - 0.35) * 1.2) + 0.04 * np.sin(u * 25)
    cv.line(ax0 + 0.3 + (aw - 0.8) * u, ay0 + ah * v, color=PALETTE["blue_main"], lw=1.0)
    for uu, fc, lab in ((0.25, "#CFCECE", "Post"), (0.55, PALETTE["blue_secondary"], "Partial fill"),
                        (0.85, PALETTE["highlight"], "Exit")):
        vv = np.interp(uu, u, v)
        xx, yy_ = ax0 + 0.3 + (aw - 0.8) * uu, ay0 + ah * vv
        cv.node(xx, yy_, 0.42, fc=fc, lw=0.7, z=7)
        if lab == "Post":
            cv.t(xx, yy_ + 0.7, lab, size=FS - 4, va="bottom")
        else:
            cv.t(xx - 0.6, yy_ + 0.2, lab, size=FS - 4, ha="right", va="bottom")
    cv.line([ax0 + 0.8, ax0 + 2.2], [ay0 + ah - 0.4] * 2, color=PALETTE["blue_main"], lw=1.0)
    cv.t(ax0 + 2.5, ay0 + ah - 0.4, "child", size=FS - 4, ha="left")
    cv.line([ax0 + 0.8, ax0 + 2.2], [ay0 + ah - 1.5] * 2, color=GREY, lw=0.9, ls=(0, (3, 1.5)))
    cv.t(ax0 + 2.5, ay0 + ah - 1.5, "parent", size=FS - 4, ha="left")

    # the loop: ledger -> feedback -> refinement -> child backtest -> ledger
    loop = dict(color=PALETTE["blue_main"], lw=2.2, ms=13)
    cv.arrow((c1x + bw2 / 2, r1y), (c1x + bw2 / 2, r2y + bh), **loop)
    cv.arrow((c1x + bw2, r2y + bh / 2 - 0.6), (c2x, r2y + bh / 2 - 0.6), **loop)
    cv.arrow((c2x + bw2 / 2, r2y + bh), (c2x + bw2 / 2, r1y), **loop)
    cv.arrow((c2x, r1y + bh / 2), (c1x + bw2, r1y + bh / 2), **loop)
    loop_icon(cv, (c1x + bw2 + c2x) / 2, (r2y + bh + r1y) / 2, r=1.25)

    # execution engine (bottom)
    ex0 = bx
    cv.titled(ex0, 0.6, 42.0, 5.4, "", "infra")
    cv.t(ex0 + 1.0, 3.3, "Execution\nengine", size=FS - 1, weight="bold", ha="left", linespacing=1.0)
    ob = ex0 + 11.2
    for i, (wb, wa) in enumerate([(2.4, 1.0), (1.8, 1.6), (1.2, 2.2)]):
        yy = 3.1 + i * 0.7
        cv.ax.add_patch(Rectangle((ob - wb, yy), wb, 0.5, fc=PALETTE["green_3"], ec="none", zorder=5))
        cv.ax.add_patch(Rectangle((ob, yy), wa, 0.5, fc=PALETTE["red_2"], ec="none", zorder=5))
    cv.line([ob, ob], [2.9, 5.3], lw=0.7, z=6)
    cv.t(ob, 1.9, "limit post\nat best bid", size=FS - 4, linespacing=0.95)
    qx = ex0 + 16.4
    for i in range(4):
        cv.ax.add_patch(Rectangle((qx + i * 1.1, 3.2), 0.9, 1.4, fc=PALETTE["blue_secondary"] if i == 3 else "#E0E0E0",
                                  ec=INK, lw=0.6, zorder=5))
    cv.t(qx + 2.1, 1.9, "queue ahead,\nhold-through", size=FS - 4, linespacing=0.95)
    fx = ex0 + 25.6
    cv.ax.add_patch(Rectangle((fx - 1.4, 3.3), 1.2, 1.2, fc=PALETTE["blue_secondary"], ec=INK, lw=0.6, zorder=5))
    cv.arrow((fx + 1.6, 3.9), (fx, 3.9), lw=0.8, ms=5, color=PALETTE["red_strong"])
    cv.t(fx, 1.9, "fills from trades\nat my price", size=FS - 4, linespacing=0.95)
    gx_ = ex0 + 32.4
    cv.node(gx_, 4.0, 0.9, fc="white", ec=INK, lw=0.8)
    cv.line([gx_, gx_], [4.0, 4.6], lw=0.8, z=6)
    cv.line([gx_, gx_ + 0.45], [4.0, 4.0], lw=0.8, z=6)
    cv.t(gx_, 1.9, "close\nguard", size=FS - 4, linespacing=0.95)
    kx = ex0 + 38.0
    for i in range(3):
        cv.ax.add_patch(Ellipse((kx, 3.3 + i * 0.45), 2.4, 0.75, fc="#F1E3B0", ec=INK, lw=0.6, zorder=5 + i))
    cv.t(kx, 1.9, "cash +\ncosts", size=FS - 4, linespacing=0.95)

    # ---- c: frozen evaluation ----------------------------------------------------------------
    cx, ww = dami_panel_c(cv, top)
    cv.arrow((bx + bw, dy0 + dh / 2 - 0.6), (cx, dy0 + dh / 2 - 0.6))
    cv.t((bx + bw + cx) / 2, dy0 + dh / 2 + 0.6, "parents", size=FS - 1.5, weight="bold")
    cv.path_arrow([(c2x + bw2, r1y + bh / 2 - 1.6), (cx - 1.2, r1y + bh / 2 - 1.6), (cx - 1.2, 49.0),
                   (cx, 49.0)])
    cv.t(cx - 2.2, 41.0, "children", size=FS - 1.5, weight="bold", rotation=90)
    cv.save("DAMI_Main_Framework_Discovery_Backtest")


# =============================================================================================
# shared pieces for the hypothesis figures
# =============================================================================================
LIGHT_BLUE = "#DCE7F4"


def order_book(cv, x, y, w, h):
    """bid (blue) / ask (red) depth bars with headers, inside (x, y, w, h)"""
    half = w / 2
    cv.box(x, y + h - 1.6, half, 1.6, fc=LIGHT_BLUE, ec="#9E9E9E", lw=0.7, r=0.0, z=4)
    cv.box(x + half, y + h - 1.6, half, 1.6, fc=PALETTE["red_1"], ec="#9E9E9E", lw=0.7, r=0.0, z=4)
    cv.t(x + half / 2, y + h - 0.8, "Bid", size=FS - 2)
    cv.t(x + half * 1.5, y + h - 0.8, "Ask", size=FS - 2)
    n = 5
    for i in range(n):
        yy = y + h - 2.6 - i * (h - 3.0) / n
        wb = half * (0.95 - 0.12 * i)
        wa = half * (0.60 + 0.08 * i)
        cv.ax.add_patch(Rectangle((x + half - wb, yy - 0.35), wb, 0.7, fc=PALETTE["blue_secondary"],
                                  ec="none", alpha=0.75, zorder=5))
        cv.ax.add_patch(Rectangle((x + half, yy - 0.35), wa, 0.7, fc=PALETTE["red_2"], ec="none",
                                  zorder=5))
    cv.line([x + half] * 2, [y, y + h - 1.6], lw=0.6, color="#9E9E9E")


def operator_legend(cv, x, y, dy=1.9, size=FS - 1):
    for i, (a, b) in enumerate([("$x$", "feature"), (r"$\Delta$", "difference"), ("AND", "logical"),
                                (r"$\cdots$", "others")]):
        cv.t(x, y - i * dy, a, size=size, ha="center", weight="bold" if a == "AND" else "normal")
        cv.t(x + 2.2, y - i * dy, b, size=size - 1, ha="left", color=GREY)


def sparkline(cv, x, y, w, h, color, seed):
    rng = np.random.default_rng(seed)
    v = np.cumsum(rng.normal(0, 1, 60))
    v = (v - v.min()) / (v.max() - v.min())
    cv.line(np.linspace(x, x + w, 60), y + v * h, color=color, lw=0.9)
    cv.line([x, x + w], [y - 0.2, y - 0.2], lw=0.6, color="#9E9E9E")


def high_low(cv, x, y, h):
    cv.arrow((x, y + h / 2), (x, y + h), lw=0.8, ms=5)
    cv.arrow((x, y + h / 2), (x, y), lw=0.8, ms=5)
    cv.t(x + 0.8, y + h * 0.82, "high", size=FS - 3, ha="left", color=GREY)
    cv.t(x + 0.8, y + h * 0.18, "low", size=FS - 3, ha="left", color=GREY)


def axes2d(cv, x, y, w, h, xl, yl, size=FS - 1):
    cv.arrow((x, y), (x + w, y), lw=0.9, ms=6)
    cv.arrow((x, y), (x, y + h), lw=0.9, ms=6)
    cv.t(x + w + 0.2, y - 0.9, xl, size=size, ha="right")
    cv.t(x - 0.8, y + h - 0.3, yl, size=size, ha="right")


SHADE = LIGHT_BLUE


def form_level(cv, x, y, w, h, size=FS - 1):
    axes2d(cv, x, y, w, h, "$x$", "$y$", size)
    a, b = x + 0.45 * w, y + 0.55 * h
    cv.ax.add_patch(Rectangle((a, y), x + w * 0.92 - a, b - y, fc=SHADE, ec="none", zorder=2))
    cv.line([a, a], [y, y + h * 0.9], lw=0.8, ls=(0, (3, 2)))
    cv.line([x, x + w * 0.92], [b, b], lw=0.8, ls=(0, (3, 2)))
    cv.t(a, y - 0.9, "$a$", size=size)
    cv.t(x - 0.7, b, "$b$", size=size)


def form_change(cv, x, y, w, h, size=FS - 1):
    axes2d(cv, x, y, w, h, "", "$x$", size)
    u = np.linspace(0.05, 0.95, 60)
    v = 0.25 + 0.55 * u + 0.05 * np.sin(u * 22)
    cv.line(x + u * w, y + v * h, color=PALETTE["blue_main"], lw=1.0)
    u0, u1 = 0.22, 0.80
    v0 = 0.25 + 0.55 * u0 + 0.05 * np.sin(u0 * 22)
    v1 = 0.25 + 0.55 * u1 + 0.05 * np.sin(u1 * 22)
    for uu, vv in ((u0, v0), (u1, v1)):
        cv.node(x + uu * w, y + vv * h, 0.42, fc=PALETTE["highlight"], lw=0.7, z=7)
        cv.line([x + uu * w] * 2, [y, y + vv * h], lw=0.6, ls=(0, (2, 2)), color=GREY)
    cv.line([x + u0 * w, x + u1 * w], [y + v0 * h] * 2, lw=0.6, ls=(0, (2, 2)), color=GREY)
    cv.arrow((x + u1 * w + 1.0, y + v0 * h), (x + u1 * w + 1.0, y + v1 * h), style="<|-|>", lw=0.7, ms=4)
    cv.t(x + u1 * w + 1.6, y + (v0 + v1) / 2 * h, r"$\Delta x$", size=size - 1, ha="left")
    cv.t(x + u0 * w, y - 0.9, "$t-L$", size=size - 1)
    cv.t(x + u1 * w, y - 0.9, "$t$", size=size - 1)


def form_persistence(cv, x, y, w, h, size=FS - 1, boxes=True):
    axes2d(cv, x, y + (1.8 if boxes else 0), w, h - (1.8 if boxes else 0), "", "$x$", size)
    y0 = y + (1.8 if boxes else 0)
    hh = h - (1.8 if boxes else 0)
    a = y0 + 0.5 * hh
    cv.line([x, x + w * 0.95], [a, a], lw=0.8, ls=(0, (3, 2)))
    cv.t(x - 0.7, a, "$a$", size=size)
    above = [1, 1, 0, 1, 0, 1]
    for i, up in enumerate(above):
        xx = x + w * (0.12 + i * 0.155)
        yy = a + (0.28 if up else -0.2) * hh
        cv.line([xx, xx], [y0, yy], lw=0.5, ls=(0, (2, 2)), color=GREY)
        cv.node(xx, yy, 0.42, fc=PALETTE["blue_secondary"] if up else "white", lw=0.7, z=7)
        if boxes:
            cv.ax.add_patch(Rectangle((xx - 0.55, y - 0.2), 1.1, 1.1,
                                      fc=PALETTE["blue_secondary"] if up else "white", ec=INK, lw=0.6,
                                      zorder=6))
    if boxes:
        cv.t(x + w * 0.12 - 1.0, y + 0.35, "$N$", size=size - 1, ha="right")


def form_sequence(cv, x, y, w, h, first, second, size=FS - 1):
    base = y + 0.35 * h
    cv.arrow((x, base), (x + w, base), lw=0.9, ms=6)
    cv.t(x + w, base - 1.0, "tick", size=size - 2, ha="right", color=GREY)
    xa, xb = x + 0.25 * w, x + 0.72 * w
    for xx, lab in ((xa, first), (xb, second)):
        cv.line([xx, xx], [base, base + 0.5 * h], lw=0.6, ls=(0, (2, 2)), color=GREY)
        if isinstance(lab, int):
            cv.claim(xx, base + 0.5 * h, lab, r=1.15, size=size - 2)
        else:
            cv.node(xx, base + 0.5 * h, 1.15, fc=LIGHT_BLUE, ec=PALETTE["blue_main"], lw=1.0,
                    label=lab, size=size - 1, color=PALETTE["blue_main"])
    cv.arrow((xa + 1.4, base + 0.5 * h), (xb - 1.4, base + 0.5 * h), lw=0.9, ms=6)
    cv.arrow((xa, base - 1.0), (xb, base - 1.0), style="<|-|>", lw=0.7, ms=4)
    cv.t((xa + xb) / 2, base - 2.0, r"$\Delta t \leq W$", size=size - 1)


def form_composite(cv, x, y, w, h, size=FS - 1):
    axes2d(cv, x, y, w, h, "$x$", "$y$", size)
    c = x + 0.25 * w
    cv.ax.add_patch(Polygon([(c, y), (x + 0.92 * w, y), (x + 0.92 * w, y + 0.72 * h)], closed=True,
                            fc=SHADE, ec="none", zorder=2))
    cv.line([c, x + 0.92 * w], [y, y + 0.72 * h], lw=0.9, ls=(0, (3, 2)))
    cv.t(c, y - 0.9, "$c$", size=size)
    cv.t(x + 0.42 * w, y + 0.78 * h, "$y=x-c$", size=size - 1)


def badge(cv, x, y, k, size=FS - 1):
    cv.box(x - 0.9, y - 0.9, 1.8, 1.8, fc=PALETTE["blue_main"], ec=PALETTE["blue_main"], r=0.3, z=5)
    cv.t(x, y, str(k), size=size, weight="bold", color="white", z=7)


def claim_tags(cv, x, y, ks, r=0.85, size=FS - 3, step=2.1):
    for i, k in enumerate(ks):
        cv.claim(x + i * step, y, k, r=r, size=size)
    return x + len(ks) * step - 0.6


def param_table(cv, x, y, cols, rows, cw, rh=1.35, size=FS - 2):
    cv.table(x, y, cols, rows + 1, cw, rh, size=size)
    for j in range(rows + 1):
        for i, c in enumerate(cols):
            name = c.split()[0].strip("$")
            txt = r"$\cdots$" if j == rows else f"${name}_{j + 1}$"
            cv.t(x + cw * (i + 0.5), y - rh * (j + 1.5), txt, size=size)


# =============================================================================================
# 2. hypothesis construction and entry variants (merged)
# =============================================================================================
FORMS = [
    ("Level", "separate conditions", (1, 2), r"$x(t)>a$ AND $y(t)<b$", form_level),
    ("Change", "pre-anchor change", (1,), r"$x(t)-x(t-L)>c$", form_change),
    ("Persistence", "repeated condition", (1,), r"$x>a$ in $\geq m$ of $N$ ticks", form_persistence),
    ("Sequence", "ordered events", None, None, form_sequence),
    ("Composite", "one combined quantity", (1, 2), r"$x(t)-y(t)>c$", form_composite),
]


def catalog_column(cv, x, w, top, bottom_ka):
    """Catalog + memory (inputs, operators, permitted past runs) and the Knowledge Agent"""
    cv.titled(x, bottom_ka + 19.0, w, top - bottom_ka - 19.0, "Catalog + memory", "infra")
    ytop = top - 3.4
    cv.box(x + 1.0, ytop - 15.6, w - 2.0, 15.6, "plain", r=0.5)
    cv.t(x + 1.8, ytop - 1.1, "Inputs + operators", size=FS - 1, weight="bold", ha="left")
    order_book(cv, x + 1.8, ytop - 14.8, 8.8, 12.0)
    operator_legend(cv, x + 13.6, ytop - 4.2)
    y2 = ytop - 17.0
    cv.box(x + 1.0, bottom_ka + 20.0, w - 2.0, y2 - bottom_ka - 20.0, "plain", r=0.5)
    cv.t(x + 1.8, y2 - 1.1, "Permitted past runs", size=FS - 1, weight="bold", ha="left")
    cv.doc_stack(x + w / 2 - 4.0, bottom_ka + 22.6, w=7.0, h=8.6)
    cv.arrow((x + w / 2, bottom_ka + 19.0), (x + w / 2, bottom_ka + 16.6))
    cv.titled(x, bottom_ka, w, 16.6, "Knowledge Agent", "agent")
    cv.tree(x + w / 2, bottom_ka + 5.2, s=1.9, r=0.75,
            fills=["#9DBCE0", "#9DBCE0", "white", "#9DBCE0", "#9DBCE0", "white", "white"])
    cv.t(x + w - 2.0, bottom_ka + 6.6, r"$\cdots$", size=FS)
    cv.t(x + w / 2, bottom_ka + 2.2, "search, combine, reason", size=FS - 1.5, style="italic",
         color=GREY)


def section(cv, x, y, w, h, title, note=None, sub=None, sub_below=False):
    cv.box(x, y, w, h, "plain", ec="#BDBDBD", lw=0.9, r=0.6)
    tt = cv.t(x + 0.9, y + h - 1.2, title, size=FS, weight="bold", ha="left")
    if sub and sub_below:
        cv.t(x + 0.9, y + h - 3.0, sub, size=FS - 1.5, ha="left", style="italic", color=GREY)
    elif sub:
        cv.t(x + 0.9 + cv.text_width(title, FS, "bold") + 0.7, y + h - 1.2, sub, size=FS - 1.5, ha="left",
             color=GREY)
    if note:
        cv.t(x + w - 0.9, y + h - 1.2, note, size=FS - 1.5, ha="right", style="italic", color=GREY)


def structural_checks(cv, x, y, w, h, items, disc_x, disc_w, disc_text):
    cv.titled(x, y, w, h, "Structural checks", "infra")
    iw = (w - 2.0) / len(items)
    for i, (icon, head, sub) in enumerate(items):
        xx = x + 1.0 + i * iw
        if i:
            cv.line([xx, xx], [y + 0.8, y + h - 3.0], color="#BDBDBD", lw=0.8, ls=(0, (2, 2)))
        if icon == "doc":
            cv.doc(xx + 1.0, y + 0.9, w=2.8, h=3.4)
            cv.magnifier(xx + 3.6, y + 1.9, 0.6)
        elif icon == "tree":
            cv.node(xx + 2.6, y + 3.4, 0.5, fc="#9DBCE0", lw=0.8)
            for dx in (-1.1, 1.1):
                cv.line([xx + 2.6, xx + 2.6 + dx], [y + 3.4, y + 1.6], lw=0.8)
                cv.node(xx + 2.6 + dx, y + 1.6, 0.5, fc="#9DBCE0", lw=0.8)
        else:
            cv.database(xx + 2.6, y + 1.0, w=2.8, h=3.0)
        cv.t(xx + 5.0, y + 3.3, head, size=FS - 1.5, weight="bold", ha="left")
        cv.t(xx + 5.0, y + 1.6, sub, size=FS - 2.5, ha="left", color=GREY)
    cv.arrow((x + w, y + h / 2), (disc_x, y + h / 2))
    cv.titled(disc_x, y, disc_w, h, "Discovery", "search")
    cv.t(disc_x + 0.9, y + 2.6, disc_text, size=FS - 1.5, ha="left", color=GREY, linespacing=1.05)


def hypothesis_construction_merged():
    W, H = 112, 74
    cv = Canvas(W, H)
    catalog_column(cv, 1.0, 25.0, 72.6, 13.0)

    fx, fy, fw, fh = 28.5, 13.0, 82.5, 59.6
    cv.box(fx, fy, fw, fh, "artifact", fc="white", lw=1.4, r=1.0)
    cv.t(fx + 1.0, fy + fh - 1.6, "One hypothesis", size=FT + 0.5, weight="bold", ha="left")
    cv.t(fx + fw - 1.0, fy + fh - 1.6, "illustrative forms, not mandatory variants", size=FS - 1.5,
         ha="right", style="italic", color=GREY)
    cv.arrow((26.0, 21.3), (fx, 21.3))
    ix, iw = fx + 1.0, fw - 2.0

    # rationale
    ry = fy + fh - 9.4
    section(cv, ix, ry, iw, 6.0, "")
    cv.t(ix + 0.9, ry + 3.0, "Rationale", size=FS, weight="bold", ha="left")
    bw = (iw - 15.0 - 2 * 4.8) / 3
    for i, s in enumerate(["Market condition", "Proposed mechanism", "Expected pattern"]):
        bx = ix + 14.0 + i * (bw + 4.8)
        cv.box(bx, ry + 1.0, bw, 4.0, "agent", fc="white", ec=PALETTE["blue_secondary"], lw=0.9, r=0.5)
        cv.t(bx + bw / 2, ry + 3.0, s, size=FS - 1)
        if i:
            cv.arrow((bx - 4.8, ry + 3.0), (bx, ry + 3.0))

    # claims
    cy = ry - 9.2
    section(cv, ix, cy, iw, 8.6, "Claims", sub="(observable statements)")
    for k, obs, color, seed in ((1, "$x$", PALETTE["blue_main"], 3), (2, "$y$", "#3F8A3F", 11)):
        x0 = ix + 1.0 + (k - 1) * (iw / 2)
        cv.box(x0, cy + 0.8, iw / 2 - 2.0, 5.2, "plain", r=0.4)
        cv.claim(x0 + 2.6, cy + 3.4, k, r=1.35, size=FS - 2)
        cv.t(x0 + 5.0, cy + 3.4, "observable " + obs, size=FS - 1, ha="left")
        sparkline(cv, x0 + 17.0, cy + 1.9, 14.0, 3.0, color, seed)
        high_low(cv, x0 + 34.0, cy + 1.4, 4.0)

    # entry-expression forms
    ey = cy - 20.2
    section(cv, ix, ey, iw, 19.6, "Available entry-expression forms",
            note="select a subset to construct variants")
    cw = (iw - 2.0 - 4 * 1.0) / 5
    for i, (name, sub, ks, formula, fn) in enumerate(FORMS):
        x0 = ix + 1.0 + i * (cw + 1.0)
        cv.box(x0, ey + 0.8, cw, 16.2, "plain", r=0.4)
        badge(cv, x0 + 1.5, ey + 15.3, i + 1)
        cv.t(x0 + 3.0, ey + 15.6, name, size=FS - 1, weight="bold", ha="left")
        cv.t(x0 + 3.0, ey + 14.2, sub, size=FS - 2.5, ha="left", color=GREY)
        cv.box(x0 + 0.6, ey + 11.0, cw - 1.2, 2.2, "search", lw=0.7, r=0.4)
        if ks is None:
            cv.claim(x0 + cw / 2 - 2.4, ey + 12.1, 1, r=0.85, size=FS - 3)
            cv.arrow((x0 + cw / 2 - 1.3, ey + 12.1), (x0 + cw / 2 + 1.3, ey + 12.1), lw=0.8, ms=5)
            cv.claim(x0 + cw / 2 + 2.4, ey + 12.1, 2, r=0.85, size=FS - 3)
        else:
            claim_tags(cv, x0 + cw - 0.9 - (len(ks) - 1) * 1.6, ey + 15.6, ks, r=0.66, size=FS - 4.5, step=1.6)
            cv.t(x0 + cw / 2, ey + 12.1, formula, size=FS - 2.5)
        px, py, pw, ph = x0 + 2.2, ey + 2.4, cw - 4.0, 7.2
        if fn is form_sequence:
            fn(cv, x0 + 1.0, py, cw - 2.0, ph, 1, 2, size=FS - 1)
        else:
            fn(cv, px, py, pw, ph, size=FS - 1)

    # selected variants
    vy, vh = fy + 1.0, ey - fy - 2.0
    vw = 39.0
    section(cv, ix, vy, vw, vh, "Selected variants")
    for j, (title, ks, formula, cols, colw) in enumerate([
            ("V1: Level", (1, 2), r"$x(t)>a$ AND $y(t)<b$", ["$a$", "$b$"], 5.2),
            ("V2: Persistence", (1,), r"$x>a$ in $\geq m$ of $N$ ticks", ["$a$", "$m$", "$N$"], 5.2)]):
        x0 = ix + 1.0 + j * (vw / 2 - 0.5)
        cv.box(x0, vy + 0.8, vw / 2 - 1.5, vh - 3.6, "plain", r=0.4)
        cv.t(x0 + 0.8, vy + vh - 4.2, title, size=FS - 0.5, weight="bold", ha="left")
        claim_tags(cv, x0 + 0.8 + len(title) * 0.72 + 1.2, vy + vh - 4.2, ks, r=0.8)
        cv.t(x0 + (vw / 2 - 1.5) / 2, vy + vh - 6.3, formula, size=FS - 2)
        cv.t(x0 + (vw / 2 - 1.5) / 2, vy + vh - 8.3, "parameter candidates", size=FS - 2.5, color=GREY)
        param_table(cv, x0 + ((vw / 2 - 1.5) - colw * len(cols)) / 2, vy + vh - 9.2,
                    cols, 3, colw, rh=1.3, size=FS - 2)

    # path prediction
    px0 = ix + vw + 1.0
    pw = iw - vw - 1.0
    section(cv, px0, vy, pw, vh, "Path prediction", sub="shared across variants, categorical")
    cards = [("bid move after fill", "bid"), ("move before fill", "before"), ("loss pattern", "loss"),
             ("fill rate", "rate"), ("spread selection", "spread"), ("opportunity selection", "opp")]
    kw_, kh = (pw - 2.0 - 2 * 1.0) / 3, (vh - 6.4) / 2
    for n, (label, kind) in enumerate(cards):
        r_, c_ = divmod(n, 3)
        x0 = px0 + 1.0 + c_ * (kw_ + 1.0)
        y0 = vy + 2.4 + (1 - r_) * (kh + 0.8)
        cv.box(x0, y0, kw_, kh, "plain", r=0.4)
        cv.t(x0 + kw_ / 2, y0 + kh - 1.1, label, size=FS - 2)
        mx, my = x0 + kw_ / 2, y0 + (kh - 2.0) / 2
        if kind == "bid":
            cv.arrow((mx - 1.4, my + 1.2), (mx - 1.4, my - 1.2), color=PALETTE["red_strong"], lw=1.6, ms=8)
            cv.arrow((mx + 1.4, my - 1.2), (mx + 1.4, my + 1.2), color="#3F8A3F", lw=1.6, ms=8)
        elif kind == "before":
            cv.node(mx - 3.0, my, 0.55, fc=PALETTE["blue_secondary"], lw=0.8)
            cv.arrow((mx - 2.3, my), (mx + 2.3, my), lw=0.9, ls=(0, (2, 1.5)), ms=6)
            cv.node(mx + 3.0, my, 0.55, fc=PALETTE["blue_secondary"], lw=0.8)
        elif kind == "loss":
            u = np.linspace(0, 1, 40)
            v = np.where(u < 0.55, u * 1.2, 0.66 - (u - 0.55) * 1.6) + 0.05 * np.sin(u * 30)
            cv.line(mx - 3.5 + 7 * u[:23], my - 1.2 + 2.6 * v[:23], color=PALETTE["blue_main"], lw=1.0)
            cv.line(mx - 3.5 + 7 * u[22:], my - 1.2 + 2.6 * v[22:], color=PALETTE["red_strong"], lw=1.0)
        elif kind == "rate":
            for i, fc in enumerate([PALETTE["blue_main"], PALETTE["blue_main"], "white", "white"]):
                cv.node(mx - 3.0 + i * 2.0, my, 0.6, fc=fc, ec=PALETTE["blue_main"], lw=0.8)
        elif kind == "spread":
            for dx in (-2.6, 2.6):
                cv.ax.add_patch(Rectangle((mx + dx - 0.35, my - 1.2), 0.7, 2.4,
                                          fc=PALETTE["blue_secondary"], ec="none", zorder=5))
            cv.arrow((mx - 2.0, my), (mx + 2.0, my), style="<|-|>", lw=0.9, ms=5)
        else:
            sparkline(cv, mx - 4.2, my - 1.0, 3.6, 2.0, PALETTE["blue_main"], 5)
            sparkline(cv, mx + 0.6, my - 1.0, 3.6, 2.0, "#3F8A3F", 9)
    cv.t(px0 + pw - 1.0, vy + 1.2, "compared with the backtest ledger", size=FS - 2.5, ha="right",
         style="italic", color=GREY)

    # checks and discovery
    cv.arrow((fx + fw / 2, fy), (fx + fw / 2, 11.0))
    structural_checks(cv, fx, 1.0, 64.0, 10.0,
                      [("doc", "Claim linkage", "cited claim IDs (C1, C2)"),
                       ("tree", "Allowed operators", "within grammar"),
                       ("db", "Input / parameter validity", "valid sources and ranges")],
                      fx + 66.5, fw - 66.5, "backtest and\nparameter search")
    cv.save("hypothesis_construction_merged")


# =============================================================================================
# 3. hypothesis construction (A1)
# =============================================================================================
def expr_box(cv, x, y, s, size=FS - 1, h=1.9):
    cv.op(x, y, s, h=h, size=size)


def hypothesis_construction():
    W, H = 112, 60
    cv = Canvas(W, H)
    catalog_column(cv, 1.0, 25.0, 58.6, 1.0)

    fx, fy, fw, fh = 28.5, 13.0, 82.5, 45.6
    cv.box(fx, fy, fw, fh, "artifact", fc="white", lw=1.4, r=1.0)
    cv.t(fx + 1.0, fy + fh - 1.6, "One hypothesis", size=FT + 0.5, weight="bold", ha="left")
    cv.path_arrow([(26.0, 9.3), (27.2, 9.3), (27.2, 30.0), (fx, 30.0)])
    ix, iw = fx + 1.0, fw - 2.0

    # rationale and hypothesised relationship
    ry = fy + fh - 9.6
    section(cv, ix, ry, iw, 6.2, "")
    cv.t(ix + 0.9, ry + 3.1, "Rationale", size=FS, weight="bold", ha="left")
    bw = 14.0
    for i, s_ in enumerate(["Market condition", "Proposed mechanism", "Expected pattern"]):
        bx = ix + 12.0 + i * (bw + 3.4)
        cv.box(bx, ry + 1.0, bw, 4.2, "agent", fc="white", ec=PALETTE["blue_secondary"], lw=0.9, r=0.5)
        cv.t(bx + bw / 2, ry + 3.1, s_, size=FS - 1.5)
        if i:
            cv.arrow((bx - 3.4, ry + 3.1), (bx, ry + 3.1))
    hx = ix + 12.0 + 3 * bw + 2 * 3.4 + 1.6
    cv.line([hx, hx], [ry + 0.8, ry + 5.4], color="#BDBDBD", lw=0.8, ls=(0, (2, 2)))
    cv.t(hx + 1.0, ry + 4.8, "hypothesized relationship", size=FS - 2.5, ha="left", color=GREY)
    sparkline(cv, hx + 1.2, ry + 1.2, 6.0, 2.2, PALETTE["blue_secondary"], 4)
    cv.arrow((hx + 8.0, ry + 2.3), (hx + 10.0, ry + 2.3), lw=0.9, ms=6)
    u = np.linspace(0, 1, 30)
    cv.line(hx + 10.6 + 6.0 * u, ry + 1.2 + 2.2 * (u + 0.12 * np.sin(u * 16)) / 1.1, color="#3F8A3F", lw=0.9)
    cv.t(hx + 4.2, ry + 0.2, "condition", size=FS - 3.5, color=GREY)
    cv.t(hx + 13.6, ry + 0.2, "expectation", size=FS - 3.5, color=GREY)

    lh = ry - fy - 1.6
    ly = fy + 1.0
    # claims
    cw_ = 22.0
    section(cv, ix, ly, cw_, lh, "Claims")
    for k, obs, color, seed in ((1, "$x$", PALETTE["blue_main"], 3), (2, "$y$", "#3F8A3F", 11)):
        y0 = ly + lh - 3.2 - k * 12.6
        cv.box(ix + 1.0, y0, cw_ - 2.0, 11.6, "plain", r=0.4)
        cv.claim(ix + 3.2, y0 + 8.8, k, r=1.35, size=FS - 2)
        cv.t(ix + 5.6, y0 + 8.8, "observable " + obs, size=FS - 1, ha="left")
        sparkline(cv, ix + 2.4, y0 + 1.8, 13.0, 4.4, color, seed)
        high_low(cv, ix + 17.2, y0 + 1.6, 5.0)
    # variants
    vx, vw = ix + cw_ + 1.0, 31.5
    section(cv, vx, ly, vw, lh, "Variants")
    for j, (vid, root, left, right, cols) in enumerate([
            ("V1", "AND", ("$x>a$", 1), ("$y<b$", 2), ["$a$", "$b$"]),
            ("V2", "$>$", ("$-$", None), ("$c$", None), ["$c$", r"$\cdots$"])]):
        y0 = ly + lh - 3.2 - (j + 1) * 12.6
        cv.box(vx + 1.0, y0, vw - 2.0, 11.6, "plain", r=0.4)
        cv.node(vx + 3.2, y0 + 8.8, 1.35, fc=LIGHT_BLUE, ec=PALETTE["blue_main"], lw=1.2, label=vid,
                size=FS - 1.5, color=PALETTE["blue_main"])
        cv.t(vx + 11.5, y0 + 10.4, "entry expression", size=FS - 2.5, color=GREY)
        tx, ty = vx + 11.5, y0 + 8.0
        cv.line([tx, tx - 3.2], [ty, ty - 3.2], lw=0.9)
        cv.line([tx, tx + 3.2], [ty, ty - 3.2], lw=0.9)
        cv.op(tx, ty, root, w=3.6, h=1.8)
        for dx, (lab, k) in ((-3.2, left), (3.2, right)):
            expr_box(cv, tx + dx, ty - 3.2, lab, size=FS - 1.5, h=1.7)
            if k:
                cv.claim(tx + dx, ty - 5.6, k, r=0.75, size=FS - 4)
        if j == 1:
            for dx, k, lab in ((-5.0, 1, "$x$"), (-1.4, 2, "$y$")):
                cv.line([tx - 3.2, tx + dx], [ty - 3.2, ty - 5.4], lw=0.8)
                cv.op(tx + dx, ty - 5.4, lab, w=1.8, h=1.5, size=FS - 2)
                cv.claim(tx + dx + 1.9, ty - 5.4, k, r=0.7, size=FS - 4)
        cv.t(vx + 24.0, y0 + 10.4, "parameter grid", size=FS - 2.5, color=GREY)
        cv.table(vx + 19.4, y0 + 9.4, cols, 4, 4.3, 1.55, size=FS - 2)
        for r_ in range(4):
            for c_ in range(2):
                cv.t(vx + 19.4 + 4.3 * (c_ + 0.5), y0 + 9.4 - 1.55 * (r_ + 1.5),
                     r"$\cdots$" if r_ == 3 else r"$-$", size=FS - 3, color=GREY)
    # path prediction
    px_, pw_ = vx + vw + 1.0, iw - cw_ - vw - 2.0
    section(cv, px_, ly, pw_, lh, "Path prediction", sub="shared by all variants", sub_below=True)
    y0 = ly + 12.0
    cv.box(px_ + 1.0, y0, pw_ - 2.0, lh - 16.8, "plain", r=0.4)
    axes2d(cv, px_ + 4.5, y0 + 2.2, pw_ - 8.0, lh - 21.6, "time", "", FS - 2)
    cv.t(px_ + 1.8, y0 + lh - 20.0, "bid\nprice", size=FS - 2, ha="left", linespacing=1.0)
    u = np.linspace(0, 1, 50)
    cv.line(px_ + 5.0 + (pw_ - 9.5) * u, y0 + 3.0 + (lh - 23.0) * (0.15 + 0.75 * u + 0.08 * np.sin(u * 12)),
            color=PALETTE["blue_main"], lw=1.1, ls=(0, (4, 2)))
    cv.box(px_ + 1.0, ly + 1.0, pw_ - 2.0, 10.2, "plain", r=0.4)
    cv.t(px_ + 1.8, ly + 9.8, "order state timeline", size=FS - 1.5, ha="left")
    cv.arrow((px_ + 2.4, ly + 5.4), (px_ + pw_ - 2.2, ly + 5.4), lw=0.9, ms=6)
    for xx, fc, s_ in ((px_ + 5.5, "#CFCECE", "Post"), (px_ + pw_ / 2, PALETTE["blue_secondary"], "Fill"),
                       (px_ + pw_ - 6.0, PALETTE["highlight"], "Exit")):
        cv.node(xx, ly + 5.4, 0.75, fc=fc, lw=0.9)
        cv.t(xx, ly + 3.2, s_, size=FS - 1.5)

    cv.arrow((fx + fw / 2, fy), (fx + fw / 2, 11.0))
    structural_checks(cv, fx, 1.0, 64.0, 10.0,
                      [("doc", "Claim linkage", "cited claim IDs"),
                       ("tree", "Allowed operators", "within grammar"),
                       ("db", "Past / present inputs", "valid data sources")],
                      fx + 66.5, fw - 66.5, "entry / exit\nsearch")
    cv.save("hypothesis_construction")


# =============================================================================================
# 4. entry-expression variants (A2)
# =============================================================================================
def expr_tree(cv, x, y, root, left, right, spread=4.2, drop=4.4, size=FS - 1):
    for dx in (-spread, spread):
        cv.line([x, x + dx], [y, y - drop], lw=0.9)
    cv.op(x, y, root, h=2.0, size=size, min_w=3.2)
    for dx, lab in ((-spread, left), (spread, right)):
        if lab in ("A", "B"):
            cv.node(x + dx, y - drop, 1.2, fc=LIGHT_BLUE, ec=PALETTE["blue_main"], lw=1.0, label=lab,
                    size=size, color=PALETTE["blue_main"])
        else:
            expr_box(cv, x + dx, y - drop, lab, size=size, h=2.0)


def entry_variants():
    W, H = 112, 60
    cv = Canvas(W, H)
    cv.t(W / 2, 57.8, "One hypothesis: alternative observable forms", size=FT + 1, weight="bold")
    cv.t(W / 2, 55.6, "illustrative expressions, not five mandatory variants", size=FS - 1,
         style="italic", color=GREY)
    specs = [
        ("Level", "separate conditions", r"$x(t)>a$  AND  $y(t)<b$", form_level,
         ("AND", "$x(t)>a$", "$y(t)<b$")),
        ("Pre-anchor change", "change from a fixed lag", r"$x(t)-x(t-L)>c$", form_change,
         ("$>$", "$x(t)-x(t-L)$", "$c$")),
        ("Persistence", "repeated condition in a window", r"$x>a$ in at least $m$ of $N$ ticks",
         form_persistence, None),
        ("Sequence", "ordered events", r"$A$ then $B$ within $W$", form_sequence, ("THEN", "A", "B")),
        ("Composite", "one combined quantity", r"$x(t)-y(t)>c$", form_composite,
         ("$>$", "$x(t)-y(t)$", "$c$")),
    ]
    cw = 21.2
    for i, (name, sub, formula, fn, tree) in enumerate(specs):
        x0 = 1.0 + i * (cw + 1.0)
        cv.box(x0, 7.0, cw, 46.4, "plain", ec="#BDBDBD", lw=0.9, r=0.6)
        badge(cv, x0 + 1.9, 51.2, i + 1, size=FS)
        cv.t(x0 + 3.6, 51.3, name, size=FT, weight="bold", ha="left")
        cv.t(x0 + 3.6, 49.3, sub, size=FS - 2, ha="left", color=GREY)
        cv.box(x0 + 0.8, 44.2, cw - 1.6, 3.0, "search", lw=0.8, r=0.5)
        cv.t(x0 + cw / 2, 45.7, formula, size=FS - 1)
        if fn is form_sequence:
            fn(cv, x0 + 1.5, 26.0, cw - 3.0, 14.0, "A", "B", size=FS)
        elif fn is form_persistence:
            fn(cv, x0 + 3.2, 27.0, cw - 5.4, 13.0, size=FS, boxes=False)
        else:
            fn(cv, x0 + 3.2, 27.0, cw - 5.4, 13.0, size=FS)
        cv.line([x0 + 1.0, x0 + cw - 1.0], [22.8, 22.8], color="#DDDDDD", lw=0.8)
        if tree:
            expr_tree(cv, x0 + cw / 2, 19.6, *tree, spread=4.6 if i != 1 else 5.0, size=FS - 1)
        else:
            cv.t(x0 + 2.0, 17.4, "$x>a$?", size=FS, ha="left")
            for k, up in enumerate([1, 1, 0, 1, 0, 1]):
                cv.ax.add_patch(Rectangle((x0 + 6.6 + k * 2.2, 16.3), 1.9, 2.2,
                                          fc=PALETTE["blue_secondary"] if up else "white", ec=INK,
                                          lw=0.7, zorder=5))
            cv.arrow((x0 + 6.6, 14.6), (x0 + 6.6 + 6 * 2.2 - 0.3, 14.6), style="<|-|>", lw=0.7, ms=4)
            cv.t(x0 + 6.6 + 3 * 2.2, 13.3, "$N$ ticks, at least $m$ true", size=FS - 2)
        if fn is form_sequence:
            cv.box(x0 + cw / 2 - 4.0, 9.8, 8.0, 2.2, "plain", ec=INK, lw=0.9, r=0.4)
            cv.t(x0 + cw / 2, 10.9, r"$\Delta t\leq W$", size=FS - 1)
    cv.box(1.0, 1.0, W - 2.0, 4.4, "agent", lw=1.0, r=0.6)
    cv.t(W / 2, 3.2, "Path prediction is shared across variants of the same hypothesis", size=FS,
         weight="bold")
    cv.save("entry_variants")


# =============================================================================================
# 5. refinement example
# =============================================================================================
def mini_axes(cv, x, y, w, h, label, t_at, after=True, note=True):
    cv.arrow((x, y), (x + w, y), lw=0.9, ms=6)
    cv.arrow((x, y), (x, y + h), lw=0.9, ms=6)
    cv.t(x, y + h + 0.9, label, size=FS - 1, ha="left", weight="bold")
    cv.t(x + w, y - 1.0, "time", size=FS - 2.5, ha="right", color=GREY)
    tx = x + t_at * w
    if after:
        cv.ax.add_patch(Rectangle((tx, y + 0.1), x + w - tx - 0.6, h - 0.2, fc="#EEEEEE", ec="none",
                                  zorder=1))
        if note:
            cv.t(tx + 0.6, y + h - 0.9, "after decision:\ndiagnosis only", size=FS - 3.5, ha="left",
                 va="top", color=GREY, linespacing=1.0)
    cv.line([tx, tx], [y, y + h], lw=0.8, ls=(0, (2, 2)))
    cv.t(tx, y - 1.0, "$t$", size=FS - 1)
    return tx


def refinement_example():
    """정제 한 라운드의 내부 절차 (예시 아님). 글은 짧은 라벨, 설명은 작은 그림으로.

    근거: workflows/free_research.py _run_refinement · _refinement_loss_profile · _refined_strategy ·
    _parent_overlap · _next_round_parent, agents/refinement.py run() · validate_feedback ·
    validate_hypotheses, modules/refinement.py _loss_ledger_profile, path_alignment.py
    """
    W, H = 112, 58
    cv = Canvas(W, H)
    cw = 26.75
    kinds = ["artifact", "agent", "agent", "search"]
    titles = ["Loss profile  $Z_r$", "Feedback Agent  $A_F$", "Entry Refinement Agent  $A_R$",
              "Child backtest"]
    xs = [1.0 + i * (cw + 1.0) for i in range(4)]
    for i, x0 in enumerate(xs):
        cv.box(x0, 8.0, cw, 49.0, kinds[i], lw=1.1, r=0.8)
        badge(cv, x0 + 1.9, 54.9, i + 1, size=FS)
        cv.t(x0 + 3.6, 54.9, titles[i], size=FT, weight="bold", ha="left")
        if i:
            cv.arrow((x0 - 1.0, 32.0), (x0, 32.0), lw=1.3, ms=10)
    GREEN, RED, AMBER = "#5E9E5E", PALETTE["red_strong"], "#D39B2A"
    down = lambda x, y0, y1: cv.arrow((x, y0), (x, y1), lw=1.0, ms=7)

    def mini_bars(x, y, vals, w=1.1, s=2.2):
        cv.line([x - 0.3, x + len(vals) * (w + 0.35)], [y, y], lw=0.6, color=GREY, z=6)
        for k, v in enumerate(vals):
            cv.ax.add_patch(Rectangle((x + k * (w + 0.35), y), w, v * s, fc=PALETTE["green_3"] if v > 0
                                      else PALETTE["red_2"], ec="none", zorder=6))

    def tree_glyph(x, y, s=1.0, root="op"):
        """일반 진입식 트리: 연산 노드 하나와 빈 잎 둘 (값 없음)"""
        cv.line([x, x - 1.5 * s], [y, y - 2.1 * s], lw=0.8, z=4.5)
        cv.line([x, x + 1.5 * s], [y, y - 2.1 * s], lw=0.8, z=4.5)
        cv.op(x, y, root, w=2.6 * s, h=1.3 * s, size=FS - 3.5)
        for dx in (-1.5, 1.5):
            cv.node(x + dx * s, y - 2.1 * s, 0.55 * s, fc="#DCE7F4", ec=PALETTE["blue_main"], lw=0.8)

    def label(x, y, s, size=FS - 3, color=GREY, **kw):
        cv.t(x, y, s, size=size, color=color, **kw)

    # 1 loss profile ------------------------------------------------------------------------
    x0 = xs[0]
    cv.box(x0 + 1.0, 43.6, cw - 2.0, 9.6, "plain", r=0.4)
    cv.t(x0 + 1.8, 52.0, "Parent ledger $L_r$", size=FS - 1, weight="bold", ha="left")
    tx0, tcw, trh = x0 + 1.9, 5.75, 1.7
    cv.table(tx0, 50.6, ["fill", "entry", "path", "net"], 3, tcw, trh, size=FS - 3.5)
    for r_, (st, path, net) in enumerate((("f", 1, "+"), ("u", 0, "0"), ("f", -1, "−"))):
        yy = 50.6 - trh * (r_ + 1.5)
        cv.node(tx0 + tcw * 0.5, yy, 0.4, fc=PALETTE["blue_secondary"] if st == "f" else "white", lw=0.7, z=7)
        cv.t(tx0 + tcw * 1.5, yy, f"$x_{{t_{r_ + 1}}}$", size=FS - 3, z=7)
        if path:
            cv.line([tx0 + tcw * 2 + 1.2, tx0 + tcw * 3 - 1.2], [yy - 0.45 * path, yy + 0.45 * path], lw=1.0, z=7,
                    color=GREEN if path > 0 else RED)
        else:
            label(tx0 + tcw * 2.5, yy, "—", z=7)
        cv.t(tx0 + tcw * 3.5, yy, net, size=FS - 1, weight="bold", z=7,
             color={"+": GREEN, "0": GREY, "−": RED}[net])
    down(x0 + cw / 2, 43.6, 42.2)
    # 집단 필터: 깔때기 + 두 칩
    fx, fy = x0 + 4.2, 40.2
    cv.ax.add_patch(Polygon([(fx - 1.6, fy + 1.1), (fx + 1.6, fy + 1.1), (fx + 0.45, fy - 0.2),
                             (fx + 0.45, fy - 1.2), (fx - 0.45, fy - 1.2), (fx - 0.45, fy - 0.2)],
                            closed=True, fc="white", ec=INK, lw=0.8, zorder=6))
    cv.t(fx + 2.4, fy, "$P$", size=FS, ha="left")
    chip(cv, x0 + 14.2, fy, "all decisions", w=6.8, h=1.9, size=FS - 3)
    chip(cv, x0 + 21.6, fy, "filled only", w=6.2, h=1.9, size=FS - 3)
    down(x0 + cw / 2, 38.4, 37.0)
    # 프로필: 2 x 2 미니 차트
    cv.box(x0 + 1.0, 15.4, cw - 2.0, 21.6, "plain", r=0.4)
    cx = [x0 + 1.6, x0 + 13.9]
    cy = [26.6, 17.0]
    # (a) feature 구간별 순손익
    mini_bars(cx[0] + 1.2, cy[0] + 4.0, [-0.9, -0.55, -0.2, 0.25, 0.6, 0.9])
    label(cx[0] + 5.6, cy[0] + 0.8, "net by feature bin")
    # (b) 수익·손실 진입 상태 대비
    rng = np.random.default_rng(4)
    for k, (mu, col) in enumerate(((0.35, GREEN), (0.7, RED))):
        ys_ = cy[0] + 3.6 + 4.6 * np.clip(rng.normal(mu, 0.12, 14), 0.05, 0.95)
        cv.ax.scatter(cx[1] + 3.2 + 4.4 * k + rng.uniform(-0.8, 0.8, 14), ys_, s=4, color=col, zorder=6, lw=0)
    label(cx[1] + 3.2, cy[0] + 2.4, "win", color=GREEN)
    label(cx[1] + 7.6, cy[0] + 2.4, "loss", color=RED)
    label(cx[1] + 5.4, cy[0] + 0.8, "entry contrast")
    # (c) 체결 후 경로 4분류
    u = np.linspace(0, 1, 30)
    paths = [(GREEN, 0.9 * u), (AMBER, 1.6 * u * (1 - u) * 2 - 0.2 * u), ("#9E9E9E", 0.18 * u),
             (RED, -0.9 * u)]
    for col, v in paths:
        cv.line(cx[0] + 1.6 + 8.6 * u, cy[1] + 4.6 + 2.4 * v, lw=1.1, color=col, z=6)
    cv.node(cx[0] + 1.6, cy[1] + 4.6, 0.35, fc=PALETTE["blue_secondary"], lw=0.6, z=7)
    label(cx[0] + 5.6, cy[1] + 0.2, "post-fill path cohorts")
    # (d) 청산 사유 분포
    x_ = cx[1] + 1.4
    for w_, col in ((3.4, "#9DBCE0"), (2.6, PALETTE["green_2"]), (1.8, PALETTE["red_2"]), (1.2, "#CFCECE")):
        cv.ax.add_patch(Rectangle((x_, cy[1] + 4.0), w_, 1.6, fc=col, ec="white", lw=0.5, zorder=6))
        x_ += w_
    label(cx[1] + 5.4, cy[1] + 1.8, "exit reasons")
    label(cx[1] + 5.4, cy[1] + 0.2, "+ parent overlap")
    cv.line([x0 + 13.4, x0 + 13.4], [16.2, 36.2], lw=0.5, color="#DDDDDD", z=5)
    cv.line([x0 + 1.6, x0 + cw - 1.6], [25.9, 25.9], lw=0.5, color="#DDDDDD", z=5)
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 5.0, "plain", ec=PALETTE["red_2"], lw=0.9, r=0.4)
    cv.t(x0 + cw / 2, 11.5, "decision-time inputs only", size=FS - 0.5, weight="bold")

    # 2 feedback agent ----------------------------------------------------------------------
    x0 = xs[1]
    tiles = [x0 + 1.6 + k * 6.1 for k in range(4)]
    for k, xt in enumerate(tiles):
        cv.box(xt, 45.0, 5.4, 7.6, "plain", r=0.35)
    mini_bars(tiles[0] + 0.9, 48.8, [-0.6, -0.2, 0.4, 0.8], w=0.7, s=1.8)
    cv.op(tiles[1] + 2.7, 49.4, "$f_r$", w=3.6, h=1.8, size=FS - 1)
    u = np.linspace(0, 1, 12)
    cv.line(tiles[2] + 0.8 + 3.8 * u, 47.8 + 2.4 * u, lw=0.9, ls=(0, (2, 1.2)), color=GREEN)
    cv.line(tiles[2] + 0.8 + 3.8 * u, 49.8 - 2.2 * u, lw=0.9, color=RED)
    cv.database(tiles[3] + 2.7, 47.6, w=2.8, h=2.8)
    for xt, lab in zip(tiles, ("$Z_r$", "rule", "$\\delta_r$", "memory")):
        label(xt + 2.7, 46.2, lab, size=FS - 3.3, color=INK)
    down(x0 + cw / 2, 45.0, 42.4)
    cv.table(x0 + 8.5, 41.2, ["", "", ""], 2, 2.0, 1.3, size=6)
    cv.magnifier(x0 + 14.0, 38.2, 1.0)
    label(x0 + cw / 2, 34.6, "ledger-based interpretation", size=FS - 2)
    down(x0 + cw / 2, 33.4, 32.0)
    cv.box(x0 + 1.0, 16.0, cw - 2.0, 16.0, "plain", r=0.4)
    cv.doc(x0 + 2.6, 20.6, w=5.0, h=6.4, lines=4, fc="#F4F7FB")
    cv.t(x0 + 5.1, 18.4, "$F_r$", size=FS, weight="bold")
    for k, lab in enumerate(("observation", "likely cause", "rival cause", "prediction")):
        chip(cv, x0 + 17.3, 29.0 - k * 3.2, lab, w=12.0, h=2.3, size=FS - 2.5,
             fc="#F4F7FB", ec=PALETTE["blue_secondary"])
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 5.4, "plain", ec=PALETTE["blue_secondary"], lw=0.9, r=0.4)
    cv.t(x0 + 5.2, 11.6, "↻", size=FS + 5, family="DejaVu Sans", color=PALETTE["blue_secondary"])
    cv.t(x0 + 7.6, 11.6, "check → repair once", size=FS - 0.5, weight="bold", ha="left")

    # 3 entry refinement agent --------------------------------------------------------------
    x0 = xs[2]
    chip(cv, x0 + 9.4, 50.8, "$F_r$", w=4.2, h=2.2, size=FS - 1, fc="#F4F7FB", ec=PALETTE["blue_secondary"])
    chip(cv, x0 + 17.4, 50.8, "$f_r$", w=4.2, h=2.2, size=FS - 1)
    down(x0 + cw / 2, 49.2, 46.6)
    cv.box(x0 + 1.0, 29.4, cw - 2.0, 17.2, "plain", r=0.4)
    tree_glyph(x0 + 5.4, 40.8, s=1.1)
    label(x0 + 5.4, 36.0, "current $f_r$", color=INK)
    cv.arrow((x0 + 9.2, 39.6), (x0 + 12.2, 39.6), lw=1.1, ms=8)
    for k in reversed(range(3)):
        dx = 0.9 * k
        cv.box(x0 + 13.2 + dx, 34.2 + dx, 8.2, 8.6, "plain", ec=INK, lw=0.8, r=0.3, z=2.0 + 0.5 * (3 - k))
    tree_glyph(x0 + 17.3, 40.9, s=0.95)
    cv.t(x0 + 17.3, 35.7, "$f'$, $\\Theta'$, $\\hat{p}'$", size=FS - 2.5, z=9)
    label(x0 + cw / 2, 31.2, "at most $M$ proposals", size=FS - 2, color=INK)
    down(x0 + cw / 2, 29.4, 28.0)
    cv.box(x0 + 1.0, 21.8, cw - 2.0, 6.2, "plain", ec=PALETTE["blue_secondary"], lw=0.9, r=0.4)
    for k, lab in enumerate(("catalog", "causal", "grid cap")):
        xx = x0 + 2.8 + k * 7.9
        cv.t(xx, 24.9, "✓", size=FS + 1, color=GREEN, weight="bold", family="DejaVu Sans")
        cv.t(xx + 1.2, 24.9, lab, size=FS - 2.5, ha="left")
    down(x0 + cw / 2, 21.8, 20.4)
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 11.4, "artifact", lw=0.9, r=0.4)
    cv.lock(x0 + 4.0, 15.4, s=1.1)
    cv.t(x0 + 7.4, 18.2, "Child $\\pi_{r+1}$", size=FS, weight="bold", ha="left")
    for k, s_ in enumerate(("$e_r$, $\\rho_r$ inherited", "gates re-attached", "parent claims: check only")):
        cv.t(x0 + 7.4, 15.6 - k * 2.1, s_, size=FS - 2.5, ha="left")

    # 4 child backtest ----------------------------------------------------------------------
    x0 = xs[3]
    cv.box(x0 + 1.0, 44.0, cw - 2.0, 9.2, "plain", r=0.4)
    for i in range(5):
        for j in range(3):
            cv.ax.add_patch(Rectangle((x0 + 2.4 + i * 1.3, 45.6 + j * 1.3), 1.15, 1.15,
                                      fc=GREEN if (i, j) == (3, 1) else PALETTE["green_1"],
                                      ec="white", lw=0.4, zorder=6))
    cv.t(x0 + 10.2, 50.8, "entry grid $\\Theta'$", size=FS - 1.5, weight="bold", ha="left")
    cv.t(x0 + 10.2, 47.6, "$\\theta^*_{r+1} = \\arg\\max\\, J_D$", size=FS - 1.5, ha="left")
    down(x0 + cw / 2, 44.0, 42.6)
    cv.box(x0 + 1.0, 32.6, cw - 2.0, 10.0, "plain", r=0.4)
    tt = np.linspace(0, 1, 60)
    eq = 0.25 + 0.5 * tt + 0.07 * np.sin(tt * 22) + 0.04 * np.sin(tt * 57)
    cv.arrow((x0 + 2.4, 34.0), (x0 + 16.5, 34.0), lw=0.8, ms=5)
    cv.arrow((x0 + 2.4, 34.0), (x0 + 2.4, 41.4), lw=0.8, ms=5)
    cv.line(x0 + 2.6 + 13.4 * tt, 34.3 + 6.6 * eq, color=PALETTE["blue_main"], lw=1.0)
    cv.node(x0 + 21.2, 37.6, 1.6, fc="white", ec=PALETTE["blue_main"], lw=1.1)
    cv.ax.add_patch(Polygon([(x0 + 20.6, 36.8), (x0 + 20.6, 38.4), (x0 + 22.0, 37.6)], closed=True,
                            fc=PALETTE["blue_main"], ec="none", zorder=7))
    label(x0 + 21.2, 34.6, "same engine", size=FS - 3.2)
    label(x0 + 21.2, 33.4, "and costs", size=FS - 3.2)
    down(x0 + cw / 2, 32.6, 31.2)
    cv.box(x0 + 1.0, 16.6, cw - 2.0, 14.6, "plain", r=0.4)
    bx, kx, kw_ = x0 + 5.6, x0 + 13.4, 1.8
    cv.ax.add_patch(Rectangle((bx, 25.8), kx - bx, 1.8, fc=PALETTE["red_1"], ec=PALETTE["red_2"], lw=0.6,
                              hatch="////", zorder=5))
    cv.ax.add_patch(Rectangle((kx, 25.8), kw_, 1.8, fc="#9E9E9E", ec="none", zorder=6))
    cv.ax.add_patch(Rectangle((kx, 23.2), kw_, 1.8, fc="#9E9E9E", ec="none", zorder=6))
    cv.ax.add_patch(Rectangle((kx + kw_, 23.2), 9.0, 1.8, fc=PALETTE["green_1"], ec=GREEN, lw=0.6, zorder=5))
    cv.line([kx, kx], [22.4, 28.4], lw=0.6, ls=(0, (2, 1.5)), z=7)
    cv.line([kx + kw_, kx + kw_], [22.4, 28.4], lw=0.6, ls=(0, (2, 1.5)), z=7)
    cv.t(bx - 0.6, 26.7, "$T_r$", size=FS - 1.5, ha="right")
    cv.t(bx - 0.6, 24.1, "$T_{r+1}$", size=FS - 1.5, ha="right")
    cv.t((bx + kx) / 2, 29.3, "D  dropped", size=FS - 2.5, weight="bold", color=RED)
    cv.t(kx + kw_ / 2, 21.0, "K  kept", size=FS - 2.5, weight="bold", color=GREY)
    cv.t(kx + kw_ + 4.9, 21.0, "N  new", size=FS - 2.5, weight="bold", color=GREEN)
    label(x0 + cw / 2, 18.2, "trades and net per set", size=FS - 2.5)
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 6.6, "plain", ec=GREEN, lw=0.9, r=0.4)
    cv.t(x0 + cw / 2, 12.3, "fewer trades or\nbetter selection?", size=FS - 0.5, weight="bold", linespacing=1.05)

    # 다음 라운드 --------------------------------------------------------------------------
    cv.path_arrow([(xs[3] + cw / 2, 8.0), (xs[3] + cw / 2, 3.6), (xs[0] + cw / 2, 3.6), (xs[0] + cw / 2, 8.0)])
    cv.t((xs[0] + xs[3] + cw) / 2, 4.9, "next round: the best child with fills $\\geq n_{min}$ becomes the parent",
         size=FS - 1)
    cv.t((xs[0] + xs[3] + cw) / 2, 1.6, "entry rule changes only · every parent and child is frozen for evaluation",
         size=FS - 1.5, style="italic", color=GREY)
    cv.save("refinement_example")



def fill_model():
    """백테스트 엔진의 체결 모델 (한 결정이 원장 한 행이 되기까지).

    근거: framework/fill.py (BEST_QUEUE, hold-through, 가격 필터 반대편 체결, 설명 안 된 잔량 감소),
    canonical.py 실행 프로필 (매 틱 결정, 동시 주문 상한·우선순위, 게시 유효 시간, 추적 청산,
    최대 보유 뒤 따라가기, 장 마감 규칙, 비용 항등식)
    """
    W, H = 112, 58
    cv = Canvas(W, H)
    cw = 26.75
    kinds = ["search", "search", "search", "artifact"]
    titles = ["Decision and posting", "Queue at the posted price $p$", "Exit and session close",
              "Costs and ledger"]
    xs = [1.0 + i * (cw + 1.0) for i in range(4)]
    for i, x0 in enumerate(xs):
        cv.box(x0, 8.0, cw, 49.0, kinds[i], lw=1.3 if i == 1 else 1.1, r=0.8)
        badge(cv, x0 + 1.9, 54.9, i + 1, size=FS)
        cv.t(x0 + 3.6, 54.9, titles[i], size=FT, weight="bold", ha="left")
        if i:
            cv.arrow((x0 - 1.0, 32.0), (x0, 32.0), lw=1.3, ms=10)
    GREEN, RED, BLUE = "#5E9E5E", PALETTE["red_strong"], PALETTE["blue_secondary"]
    ASK, BIDC = PALETTE["red_1"], "#C9D7EE"
    down = lambda x, y0, y1: cv.arrow((x, y0), (x, y1), lw=1.0, ms=7)

    def label(x, y, s, size=FS - 3, color=GREY, **kw):
        cv.t(x, y, s, size=size, color=color, **kw)

    def clock(x, y, r=0.9):
        cv.node(x, y, r, fc="white", lw=0.9)
        cv.line([x, x], [y, y + 0.6 * r], lw=0.9, z=7)
        cv.line([x, x + 0.5 * r], [y, y], lw=0.9, z=7)

    # 1 decision and posting ----------------------------------------------------------------
    x0 = xs[0]
    cv.box(x0 + 1.0, 47.2, cw - 2.0, 5.8, "plain", r=0.4)
    for k in range(16):
        xx = x0 + 3.0 + k * 1.35
        cv.line([xx, xx], [48.6, 49.8], lw=0.8, color=GREY)
    cv.ax.add_patch(Polygon([(x0 + 3.0 + 9 * 1.35 - 0.6, 50.3), (x0 + 3.0 + 9 * 1.35 + 0.6, 50.3),
                             (x0 + 3.0 + 9 * 1.35, 51.4)], closed=True, fc=BLUE, ec="none", zorder=7))
    label(x0 + 3.0, 51.5, "every tick", size=FS - 2.5, color=INK, ha="left")
    label(x0 + 3.0 + 9 * 1.35 + 1.2, 51.2, "$s_t = 1$", size=FS - 2, color=BLUE, ha="left")
    down(x0 + cw / 2, 47.2, 45.8)
    cv.box(x0 + 1.0, 33.4, cw - 2.0, 12.4, "plain", r=0.4)
    gy = [43.6, 40.8, 38.0, 35.2]
    # 보유 중 아님
    cv.box(x0 + 2.2, gy[0] - 0.8, 1.6, 1.6, "plain", ec=INK, lw=0.8, r=0.2, z=6)
    cv.t(x0 + 3.0, gy[0], "×", size=FS - 1, z=7)
    # 동시 주문 자리
    for k in range(5):
        cv.ax.add_patch(Rectangle((x0 + 1.9 + k * 0.5, gy[1] - 0.7), 0.4, 1.4,
                                  fc=BLUE if k < 3 else "white", ec=INK, lw=0.5, zorder=6))
    clock(x0 + 3.0, gy[2])
    cv.ax.add_patch(Rectangle((x0 + 2.3, gy[3] - 0.7), 1.4, 1.4, fc=PALETTE["highlight"], ec=INK, lw=0.6,
                              zorder=6))
    for y_, s_ in zip(gy, ("not holding this stock", "open orders $< K$, strongest first",
                           "before the entry cutoff", "budget buys $\\geq$ 1 share")):
        cv.t(x0 + 5.0, y_, s_, size=FS - 2.5, ha="left")
    down(x0 + cw / 2, 33.4, 32.0)
    # 호가창과 내 주문
    cv.box(x0 + 1.0, 15.2, cw - 2.0, 16.8, "plain", r=0.4)
    rows = [("ASK2", 29.0, ASK, 7.0), ("ASK1", 26.6, ASK, 5.0), ("BID1", 22.4, None, 0), ("BID2", 20.0, BIDC, 8.0)]
    for name, y_, col, L in rows:
        label(x0 + 2.2, y_, name, size=FS - 3, ha="left", color=INK)
        if col:
            cv.ax.add_patch(Rectangle((x0 + 7.0, y_ - 0.7), L, 1.4, fc=col, ec="none", zorder=5))
    cv.line([x0 + 6.6, x0 + cw - 1.6], [25.0, 25.0], lw=0.5, ls=(0, (2, 2)), color=GREY)
    for k in range(5):
        cv.ax.add_patch(Rectangle((x0 + 7.0 + k * 2.0, 21.7), 1.8, 1.4, fc=BIDC, ec="#8A8A8A", lw=0.5,
                                  zorder=6))
    cv.ax.add_patch(Rectangle((x0 + 17.2, 21.7), 2.4, 1.4, fc="white", ec=PALETTE["blue_main"], lw=1.3,
                              zorder=7))
    cv.line([x0 + 7.0, x0 + 7.0, x0 + 16.8, x0 + 16.8], [18.4, 17.9, 17.9, 18.4], lw=0.7, z=6)
    label(x0 + 11.9, 16.9, "$D_0$: displayed depth ahead", size=FS - 3)
    label(x0 + 18.4, 23.95, "my order $q$", size=FS - 3.3, color=PALETTE["blue_main"], weight="bold")
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 5.2, "plain", ec=GREEN, lw=0.9, r=0.4)
    cv.t(x0 + cw / 2, 11.6, "buy limit at BID1, behind the queue", size=FS - 1.5, weight="bold")

    # 2 queue at the posted price -----------------------------------------------------------
    x0 = xs[1]
    cv.box(x0 + 1.0, 42.6, cw - 2.0, 10.4, "plain", ec=PALETTE["blue_main"], lw=1.0, r=0.4)
    cv.t(x0 + cw / 2, 50.9, "$R_0 = D_0 + q$", size=FS)
    cv.t(x0 + cw / 2, 47.9, "$R_t = R_{t-1} - V_t - u\\,\\Delta_t\\,\\mathbf{1}[b_t = p]$", size=FS)
    cv.t(x0 + cw / 2, 44.6, "fill at the first $R_t \\leq 0$", size=FS - 1.5, weight="bold")
    down(x0 + cw / 2, 42.6, 41.2)
    # 두 상태
    for k, (head, sub) in enumerate((("BID1 still at $p$", "trades + $u \\cdot$ drop"),
                                     ("BID1 moved away", "trades reaching $p$ only"))):
        bx = x0 + 1.0 + k * 12.55
        cv.box(bx, 23.6, 12.2, 17.6, "plain", r=0.4)
        cv.t(bx + 6.1, 39.8, head, size=FS - 2.5, weight="bold")
        label(bx + 6.1, 25.0, sub, size=FS - 3.3, color=INK)
    # 왼쪽: 호가 유지, 반대편 체결 + 설명 안 된 감소
    bx = x0 + 1.0
    cv.line([bx + 0.8, bx + 11.4], [31.0, 31.0], lw=0.6, ls=(0, (2, 2)), color=GREY)
    label(bx + 11.3, 31.8, "$p$", size=FS - 2.5, ha="right", color=INK)
    for k in range(4):
        used = k < 1
        cv.ax.add_patch(Rectangle((bx + 1.2 + k * 1.8, 29.2), 1.6, 1.4, fc="white" if used else BIDC,
                                  ec="#8A8A8A", lw=0.5, ls=(0, (2, 1.2)) if used else "-", zorder=6))
    cv.ax.add_patch(Rectangle((bx + 1.2 + 4 * 1.8, 29.2), 1.9, 1.4, fc="white", ec=PALETTE["blue_main"],
                              lw=1.2, zorder=7))
    for k in range(3):
        cv.arrow((bx + 1.6 + k * 0.9, 36.6), (bx + 1.6 + k * 0.9, 31.0), lw=0.9, ms=6, color=RED)
    label(bx + 4.8, 36.0, "$V_t$ sells", size=FS - 3.3, color=RED, ha="left")
    cv.ax.add_patch(Rectangle((bx + 3.1, 27.0), 1.6, 1.4, fc="none", ec=GREEN, lw=0.8, ls=(0, (1.5, 1.2)),
                              zorder=6))
    cv.arrow((bx + 3.9, 28.9), (bx + 3.9, 27.9), lw=0.7, ms=5, color=GREEN)
    label(bx + 5.2, 27.7, "$\\Delta_t$", size=FS - 2.5, color=GREEN, ha="left")
    # 오른쪽: 호가가 밀려도 게시가에서 대기
    bx = x0 + 13.55
    tt = np.linspace(0, 1, 40)
    cv.line(bx + 0.8 + 10.4 * tt, 30.0 + 5.0 * np.clip((tt - 0.25) * 2.2, 0, 1) + 0.25 * np.sin(tt * 30),
            lw=1.0, color=PALETTE["blue_main"])
    cv.line([bx + 0.8, bx + 11.4], [30.0, 30.0], lw=0.9, ls=(0, (3, 2)), color=PALETTE["blue_main"])
    label(bx + 11.3, 29.1, "my order at $p$", size=FS - 3.5, ha="right", color=PALETTE["blue_main"])
    label(bx + 10.2, 33.4, "BID1", size=FS - 3.3, color=PALETTE["blue_main"])
    cv.arrow((bx + 2.0, 36.9), (bx + 2.0, 30.4), lw=0.9, ms=6, color=RED)
    label(bx + 1.0, 38.2, "sell reaching $p$", size=FS - 3.5, color=RED, ha="left")
    # 끝나는 경우
    for k, (lab, fc) in enumerate((("filled", PALETTE["green_1"]), ("rest timeout", "white"),
                                   ("signal off", "white"), ("end of data", "white"))):
        chip(cv, x0 + 7.4 + (k % 2) * 12.0, 21.4 - (k // 2) * 2.6, lab, w=10.6, h=2.0, size=FS - 3,
             fc=fc, ec=GREEN if lab == "filled" else "#9E9E9E")
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 6.6, "plain", ec=PALETTE["blue_main"], lw=0.9, r=0.4)
    cv.t(x0 + cw / 2, 13.2, "hold-through: a price move", size=FS - 1.5, weight="bold")
    cv.t(x0 + cw / 2, 11.2, "neither fills nor cancels the order", size=FS - 1.5, weight="bold")

    # 3 exit and session close --------------------------------------------------------------
    x0 = xs[2]
    cv.box(x0 + 1.0, 31.6, cw - 2.0, 21.4, "plain", r=0.4)
    ax0, ay0, aw, ah = x0 + 2.6, 37.0, cw - 5.0, 12.6
    cv.arrow((ax0, ay0), (ax0 + aw, ay0), lw=0.8, ms=5)
    cv.arrow((ax0, ay0), (ax0, ay0 + ah), lw=0.8, ms=5)
    label(ax0 + aw, ay0 - 1.0, "time", size=FS - 3.5, ha="right")
    t = np.linspace(0, 1, 120)
    ask = 0.25 + 0.55 * np.clip(t / 0.45, 0, 1) - 0.45 * np.clip((t - 0.5) / 0.5, 0, 1) + 0.03 * np.sin(t * 60)
    cv.line(ax0 + 0.2 + (aw - 0.4) * t, ay0 + ah * ask, lw=1.0, color=INK)
    run_high = np.maximum.accumulate(ask)
    cv.line(ax0 + 0.2 + (aw - 0.4) * t, ay0 + ah * run_high, lw=0.8, ls=(0, (3, 2)), color=GREY)
    cv.node(ax0 + 0.4, ay0 + ah * ask[0], 0.5, fc=BLUE, lw=0.7, z=8)
    label(ax0 + 1.2, ay0 + ah * ask[0] - 1.3, "fill", size=FS - 3.5, color=BLUE, ha="left")
    ti = int(np.argmax(ask < run_high - 0.14))
    tx_, ty_ = ax0 + 0.2 + (aw - 0.4) * t[ti], ay0 + ah * ask[ti]
    cv.line([tx_, tx_], [ty_, ay0 + ah * run_high[ti]], lw=0.8, color=RED, z=7)
    label(tx_ + 0.5, (ty_ + ay0 + ah * run_high[ti]) / 2, "3 ticks", size=FS - 3.5, color=RED, ha="left")
    cv.ax.add_patch(Polygon([(tx_ - 0.55, ty_ + 0.8), (tx_ + 0.55, ty_ + 0.8), (tx_, ty_ - 0.2)],
                            closed=True, fc=PALETTE["highlight"], ec=INK, lw=0.5, zorder=8))
    mx = ax0 + aw * 0.84
    cv.line([mx, mx], [ay0, ay0 + ah], lw=0.7, ls=(0, (2, 2)), color=GREY)
    label(mx - 0.3, ay0 + ah - 0.2, "max hold", size=FS - 3.8, ha="right", va="top")
    cv.line([x0 + 2.4, x0 + 4.2], [34.8, 34.8], lw=0.8, ls=(0, (3, 2)), color=GREY)
    label(x0 + 4.6, 34.8, "running high", size=FS - 3.8, color=INK, ha="left")
    cv.ax.add_patch(Polygon([(x0 + 11.6, 35.3), (x0 + 12.6, 35.3), (x0 + 12.1, 34.4)], closed=True,
                            fc=PALETTE["highlight"], ec=INK, lw=0.5, zorder=8))
    label(x0 + 13.0, 34.8, "ASK1 limit, repost on change", size=FS - 3.8, color=INK, ha="left")
    label(x0 + cw / 2, 32.7, "no price stop · after max hold: follow, then market", size=FS - 3.8, color=INK)
    down(x0 + cw / 2, 31.6, 30.2)
    cv.box(x0 + 1.0, 17.2, cw - 2.0, 13.0, "plain", r=0.4)
    cv.t(x0 + 1.8, 28.9, "Session close", size=FS - 1.5, weight="bold", ha="left")
    tl0, tl1, ty = x0 + 3.0, x0 + cw - 3.0, 24.4
    cv.arrow((tl0, ty), (tl1 + 1.0, ty), lw=0.9, ms=6)
    marks = [(tl0 + 2.0, "15:15", "no new\nentry"), ((tl0 + tl1) / 2 + 0.6, "15:17", "cancel buys\nflatten"),
             (tl1 - 1.6, "15:19", "market\neach tick")]
    for mx_, hh, ss in marks:
        cv.line([mx_, mx_], [ty - 0.7, ty + 0.7], lw=1.0, z=7)
        cv.t(mx_, ty + 1.7, hh, size=FS - 2.5, weight="bold")
        label(mx_, ty - 3.2, ss, size=FS - 3.5, color=INK, linespacing=1.0)
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 6.8, "plain", ec=GREEN, lw=0.9, r=0.4)
    cv.t(x0 + cw / 2, 13.3, "unsold positions are closed,", size=FS - 1.5, weight="bold")
    cv.t(x0 + cw / 2, 11.2, "never dropped from the ledger", size=FS - 1.5, weight="bold")

    # 4 costs and ledger --------------------------------------------------------------------
    x0 = xs[3]
    cv.box(x0 + 1.0, 42.0, cw - 2.0, 11.0, "plain", r=0.4)
    cv.t(x0 + 1.8, 51.7, "Costs", size=FS - 1, weight="bold", ha="left")
    # 스프레드는 체결가 안에
    cv.ax.add_patch(Rectangle((x0 + 2.4, 45.9), 3.2, 1.3, fc=BIDC, ec="none", zorder=6))
    cv.ax.add_patch(Rectangle((x0 + 5.6, 45.9), 3.2, 1.3, fc=ASK, ec="none", zorder=6))
    label(x0 + 4.0, 44.8, "BID", size=FS - 3.8, color=INK)
    label(x0 + 7.2, 44.8, "ASK", size=FS - 3.8, color=INK)
    label(x0 + 10.0, 48.9, "spread: inside real fill prices", size=FS - 3.2, color=INK, ha="left")
    label(x0 + 10.0, 46.6, "fees and tax: explicit $c$", size=FS - 3.2, color=INK, ha="left")
    cv.t(x0 + cw / 2, 43.2, "check: gross $-$ net $= c$ per trade", size=FS - 2.5, weight="bold")
    down(x0 + cw / 2, 42.0, 40.6)
    cv.box(x0 + 1.0, 18.4, cw - 2.0, 22.2, "plain", r=0.4)
    cv.t(x0 + 1.8, 39.3, "Ledger $L$  (one row per decision)", size=FS - 1, weight="bold", ha="left")
    tx0, tcw, trh = x0 + 1.8, 4.63, 1.8
    cv.table(tx0, 37.6, ["status", "prices", "entry $x_t$", "path", "net"], 3, tcw, trh, size=FS - 3.8)
    for r_, (st, path, net) in enumerate((("f", 1, "+"), ("u", 0, "0"), ("f", -1, "−"))):
        yy = 37.6 - trh * (r_ + 1.5)
        cv.node(tx0 + tcw * 0.5, yy, 0.42, fc=BLUE if st == "f" else "white", lw=0.7, z=7)
        marks = (("#CFCECE", -1.1), (BLUE, 0.0), (PALETTE["highlight"], 1.1)) if st == "f" else (("#CFCECE", 0.0),)
        for col, dx in marks:
            cv.node(tx0 + tcw * 1.5 + dx, yy, 0.38, fc=col, lw=0.6, z=7)
        label(tx0 + tcw * 2.5, yy, f"$x_{{t_{r_ + 1}}}$", size=FS - 3.2, color=INK, z=7)
        if path:
            cv.line([tx0 + tcw * 3 + 0.9, tx0 + tcw * 4 - 0.9], [yy - 0.45 * path, yy + 0.45 * path], lw=1.0,
                    z=7, color=GREEN if path > 0 else RED)
        else:
            label(tx0 + tcw * 3.5, yy, "—", z=7)
        cv.t(tx0 + tcw * 4.5, yy, net, size=FS - 1.5, weight="bold", z=7,
             color={"+": GREEN, "0": GREY, "−": RED}[net])
    label(x0 + cw / 2, 26.0, "filled · unfilled · partial rows all kept", size=FS - 3.2, color=INK)
    for k, lab in enumerate(("account net $J$", "loss profile $Z_r$")):
        chip(cv, x0 + 7.4 + k * 12.0, 21.6, lab, w=10.8, h=2.2, size=FS - 3,
             fc=PALETTE["green_1"] if k == 0 else "#FCEEEC", ec=GREEN if k == 0 else PALETTE["red_2"])
    label(x0 + cw / 2, 19.4, "selection            refinement", size=FS - 3.8)
    cv.box(x0 + 1.0, 9.0, cw - 2.0, 7.6, "plain", ec=PALETTE["red_2"], lw=0.9, r=0.4)
    cv.t(x0 + cw / 2, 13.9, "same engine for parents,", size=FS - 1.5, weight="bold")
    cv.t(x0 + cw / 2, 11.7, "children, validation and final", size=FS - 1.5, weight="bold")

    cv.t(W / 2, 4.6, "every candidate is scored by what it could actually have traded", size=FS - 0.5, weight="bold")
    cv.t(W / 2, 1.8, "queue position, adverse fills, exits, session close and costs are all inside the backtest",
         size=FS - 1.5, style="italic", color=GREY)
    cv.save("fill_model")

if __name__ == "__main__":
    framework_overview()
    framework_discovery_backtest()
    hypothesis_construction_merged()
    hypothesis_construction()
    entry_variants()
    refinement_example()
    fill_model()
