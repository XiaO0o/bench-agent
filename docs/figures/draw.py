"""Draw the figures of the README from the cases and the saved answers.

    python3 -B docs/figures/draw.py        writes docs/figures/*.svg, needs matplotlib
"""

import csv
import json
from math import sqrt
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
INCH = 100  # pixels; GitHub shows the figures 846 pixels wide

STYLE = {
    "font.family": "STIXGeneral", "mathtext.fontset": "stix", "font.size": 10, "axes.labelsize": 10.5,
    "xtick.labelsize": 9.5, "ytick.labelsize": 9.5, "legend.fontsize": 9.5,
    "axes.linewidth": .8, "lines.linewidth": 1.3, "patch.linewidth": .8,
    "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True, "ytick.right": True,
    "xtick.major.width": .8, "ytick.major.width": .8, "xtick.major.size": 3.5, "ytick.major.size": 3.5,
    "axes.grid": True, "grid.linewidth": .5, "axes.axisbelow": True,
    "legend.fancybox": False, "legend.framealpha": 1, "legend.borderpad": .35, "legend.handlelength": 1.2,
    "svg.fonttype": "path", "svg.hashsalt": "bench-agent-readme", "figure.dpi": INCH, "savefig.transparent": True,
}
THEMES = {
    "light": dict(ink="#000000", soft="#8a8a8a", grid="#d9d9d9", fill="#ececec", paper="#ffffff", blue="#33608c", red="#a8383b"),
    "dark": dict(ink="#e6edf3", soft="#8b949e", grid="#2f353d", fill="#262c34", paper="#0d1117", blue="#86b0dc", red="#e08a8a"),
}


def use(theme):
    c = THEMES[theme]
    plt.rcParams.update(STYLE)
    plt.rcParams.update({
        "text.color": c["ink"], "axes.labelcolor": c["ink"], "axes.edgecolor": c["ink"], "xtick.color": c["ink"],
        "ytick.color": c["ink"], "grid.color": c["grid"], "legend.edgecolor": c["soft"], "legend.facecolor": c["paper"],
        "axes.facecolor": "none",
    })
    return c


def place(fig, x, y, w, h, **more):
    """Axes at a place given in pixels from the top left corner."""
    width, height = fig.get_size_inches() * INCH
    return fig.add_axes([x / width, 1 - (y + h) / height, w / width, h / height], **more)


def below(fig, x, text):
    """The label of one part of the figure, centred on x."""
    width, height = fig.get_size_inches() * INCH
    fig.text(x / width, 8 / height, text, ha="center", va="baseline", fontsize=10.5)


def save(fig, name, theme):
    path = OUT / f"{name}-{theme}.svg"
    fig.savefig(path, metadata={"Date": None})
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("".join(line.rstrip() + "\n" for line in lines), encoding="utf-8", newline="\n")
    plt.close(fig)


# --- The problem: which number each frame carries, in the order of arrival ---

def arrivals(sequence, most=None):
    numbers = [n for part in sequence for n in range(part["first"], part["last"] + 1)]
    return numbers[:most]


def problem(theme):
    c = use(theme)
    cases = json.loads((ROOT / "bench/cases.json").read_text(encoding="utf-8"))
    overload = json.loads((ROOT / "bench/evidence.json").read_text(encoding="utf-8"))["day8/stress-b"]
    recorded = [{"first": part["first_seq"], "last": part["last_seq"]} for part in overload["sequence"]]
    fig = plt.figure(figsize=(8.46, 2.72))
    for x, name, sequence, low, high in ((48, "A", cases["A"]["sequence"], 41.2, 47.8),
                                         (326, "B", cases["B"]["sequence"], 41.2, 47.8),
                                         (616, "R", recorded, 1030, 1053)):
        numbers = arrivals(sequence, 12)
        a = place(fig, x, 30, 220, 160)
        a.set(xlim=(.3, len(numbers) + .7), ylim=(low, high), xlabel="order of arrival",
              xticks=range(1, len(numbers) + 1, 1 if len(numbers) < 9 else 2))
        a.set_yticks(range(42, 48) if name != "R" else range(1032, 1052, 4))
        seen, highest, skipped = set(), 0, set(range(min(numbers), max(numbers) + 1)) - set(numbers)
        for place_, number in enumerate(numbers, 1):
            late = number not in seen and number < highest
            style = dict(mfc=c["paper"], mec=c["blue"]) if number in seen else dict(mfc=c["red"] if late else c["blue"], mec="none")
            a.plot(place_, number, "o", ms=6.5, mew=1.3, zorder=4, **style)
            seen.add(number)
            highest = max(highest, number)
        for number in skipped:
            a.axhspan(number - .5, number + .5, color=c["red"], alpha=.16, lw=0, zorder=2)
        jumps = sum(max(0, q - p - 1) for p, q in zip(numbers, numbers[1:]))
        first = {"A": "7 frames, 1 skipped number", "B": "7 frames, 1 skipped number",
                 "R": f"{len(numbers)} frames, {jumps} skipped numbers"}[name]
        a.set_title(first, fontsize=10, pad=7)
        if name == "A":
            a.set_ylabel("number in the frame", labelpad=4)
            a.annotate("44 arrives late", xy=(5.15, 43.9), xytext=(5.0, 42.55), color=c["red"], ha="center", va="center",
                       arrowprops=dict(arrowstyle="-", color=c["red"], lw=.8, shrinkA=1, shrinkB=2))
        elif name == "B":
            a.text(7.55, 43.97, "44 never arrives", color=c["red"], ha="right", va="center")
            a.annotate("repeated", xy=(4.9, 43), xytext=(4.0, 42.2), ha="center", va="center",
                       arrowprops=dict(arrowstyle="-", color=c["ink"], lw=.8, shrinkA=1, shrinkB=3))
        else:
            a.text(12.5, 1037.4, "1036 to 1039 missing", color=c["red"], ha="right", va="center")
            a.text(.5, 1045.4, "1044 to 1047 missing", color=c["red"], ha="left", va="center")
        below(fig, x + 110, {"A": "(a) Case A, made up", "B": "(b) Case B, made up", "R": "(c) Case R, recorded"}[name])
    save(fig, "problem", theme)


# --- The system ---

def system(theme):
    c = use(theme)
    fig = plt.figure(figsize=(8.46, 2.02))
    ax = place(fig, 0, 0, 846, 202)
    ax.set(xlim=(0, 846), ylim=(202, 0))
    ax.axis("off")

    def box(x, y, w, text, h=44):
        ax.add_patch(Rectangle((x, y - h / 2), w, h, fc=c["paper"], ec=c["ink"], lw=.9, zorder=3))
        ax.text(x + w / 2, y, text, ha="center", va="center", zorder=4, linespacing=1.15)

    def arrow(points, text=None, at=None, **more):
        """A line with right angles and a head at its end."""
        xs, ys = zip(*points)
        ax.plot(xs[:-1], ys[:-1], color=c["ink"], lw=.9, solid_joinstyle="miter", zorder=2)
        ax.annotate("", xy=points[-1], xytext=points[-2], zorder=5,
                    arrowprops=dict(arrowstyle="-|>", color=c["ink"], lw=.9, shrinkA=0, shrinkB=0, mutation_scale=8))
        if text:
            ax.text(*at, text, ha="center", va="center", fontsize=9.5, style="italic", linespacing=1.1, **more)

    ax.add_patch(Rectangle((372, 12), 160, 74, fc=c["fill"], ec="none", zorder=1))
    box(1, 48, 104, "UART recording")
    box(180, 48, 84, "Decoder")
    box(388, 48, 128, "Rules or\nlanguage model")
    box(646, 48, 84, "Grader")
    box(372, 164, 160, "Order of arrival,\nbytes in no frame")
    box(646, 164, 84, "Answer key")
    arrow([(105, 48), (180, 48)], "bytes", (140, 38))
    arrow([(264, 48), (388, 48)], "question,\ncounts", (319, 30))
    arrow([(516, 48), (646, 48)], "findings,\nevidence", (590, 30))
    arrow([(730, 48), (774, 48)])
    ax.text(781, 48, "right,\nwrong or\nabstained", ha="left", va="center", fontsize=9.5, style="italic", linespacing=1.15)
    arrow([(222, 70), (222, 164), (372, 164)], "frames, errors", (298, 155))
    arrow([(430, 70), (430, 142)], "query", (408, 112))
    arrow([(474, 142), (474, 70)], "rows", (493, 112))
    arrow([(688, 142), (688, 70)])
    save(fig, "system", theme)


# --- Results ---

METHODS = (("rules", "Rules"), ("claude-opus-5-6, summary version", "Model, summary"),
           ("claude-opus-5-6, tools version", "Model, tools"), ("claude-opus-5-6, reworded version", "Model, reworded"))


def wilson(right, total, z=1.96):
    """95% interval of a share."""
    p, d = right / total, 1 + z * z / total
    middle, half = (p + z * z / (2 * total)) / d, z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    return middle - half, middle + half


def results(theme):
    c = use(theme)
    rows = []
    for name in ("development", "final"):
        with (ROOT / f"reports/{name}.csv").open(encoding="utf-8", newline="") as file:
            rows += [{**row, "set": name} for row in csv.DictReader(file)]
    groups = [(s, k, sorted({r["case"] for r in rows if (r["set"], r["kind"]) == (s, k)}))
              for s in ("development", "final") for k in ("recorded", "made up")]
    fig = plt.figure(figsize=(8.46, 2.3))
    top, height, left, step = 46, 112, 106, 16
    y = {method: i for i, (method, _) in enumerate(METHODS)}

    width = step * sum(len(cases) for *_, cases in groups) + 26
    a = place(fig, left, top, width, height)
    a.set(xlim=(0, width), ylim=(3.5, -.5), xticks=[], yticks=range(4))
    a.set_yticklabels([label for _, label in METHODS])
    a.tick_params(length=0, pad=6)
    a.grid(False)
    x, edges, letters = 0, [], []
    for s, k, cases in groups:
        for i, case in enumerate(cases):
            at = x + step * (i + .5)
            letters.append((at, case))
            for r in rows:
                if r["case"] == case and r["set"] == s:
                    mark = {"right": dict(marker="o", mfc=c["blue"], mec="none", ms=6.5),
                            "wrong": dict(marker="x", mec=c["red"], mew=2, ms=7),
                            "abstained": dict(marker="o", mfc="none", mec=c["soft"], mew=1.1, ms=6)}[r["outcome"]]
                    a.plot(at, y[r["method"]], ls="none", **mark)
        edges.append((x, x + step * len(cases), s, k, len(cases)))
        x += step * len(cases) + (6 if k == "recorded" else 14)
    for at, case in letters:
        a.text(at, 3.72, case, ha="center", va="top", fontsize=9)
    for x0, x1, _, k, n in edges:
        a.text((x0 + x1) / 2, -.62, k, ha="center", va="bottom", fontsize=9.5, style="italic")
    for (x0, *_), (_, x1, s, _, _) in zip(edges[::2], edges[1::2]):
        a.plot([x0 + 2, x1 - 2], [-1.17, -1.17], color=c["ink"], lw=.8, clip_on=False)
        a.text((x0 + x1) / 2, -1.24, {"development": "development, 16 cases", "final": "held out, 8 cases"}[s],
               ha="center", va="bottom", fontsize=10)
    a.spines[:].set_visible(False)
    for line in (-.5, 3.5):
        a.plot([0, width], [line, line], color=c["ink"], lw=.8, clip_on=False)

    b = place(fig, 556, top, 130, height)
    d = place(fig, 708, top, 130, height)
    for method, label in METHODS:
        mine = [r for r in rows if r["method"] == method and r["set"] == "final"]
        right = sum(r["outcome"] == "right" for r in mine)
        low, high = wilson(right, len(mine))
        b.plot([100 * low, 100 * high], [y[method]] * 2, color=c["blue"], lw=1.4, solid_capstyle="butt")
        for end in (low, high):
            b.plot([100 * end] * 2, [y[method] - .13, y[method] + .13], color=c["blue"], lw=1.4)
        b.plot(100 * right / len(mine), y[method], "o", color=c["blue"], ms=6, clip_on=False, zorder=4)
        cents = [100 * float(r["dollars"]) for r in mine]
        d.plot(cents, [y[method]] * len(cents), "|", color=c["blue"], ms=9, mew=1.1)
        d.plot(sum(cents) / len(cents), y[method], "o", color=c["blue"], ms=6, zorder=4)
        print(f"  {label}: {right}/{len(mine)}, 95% interval {100 * low:.0f} to {100 * high:.0f}%, "
              f"{sum(cents) / len(cents):.2f} cents per case")
    for axes, limits, ticks, label in ((b, (0, 104), (0, 50, 100), "right, held out (%)"), (d, (-.2, 3.6), (0, 1, 2, 3), "cost per case (US cents)")):
        axes.set(xlim=limits, ylim=(3.5, -.5), yticks=range(4), xticks=ticks, xlabel=label)
        axes.tick_params(axis="y", labelleft=False, length=0)
        axes.grid(axis="y", visible=False)
    fig.legend(handles=[Line2D([], [], ls="none", marker="o", mfc=c["blue"], mec="none", ms=6.5, label="right"),
                        Line2D([], [], ls="none", marker="x", mec=c["red"], mew=2, ms=7, label="wrong"),
                        Line2D([], [], ls="none", marker="o", mfc="none", mec=c["soft"], mew=1.1, ms=6, label="abstained")],
               loc="upper left", bbox_to_anchor=(0, .995), frameon=False, labelspacing=.15, handletextpad=.3, borderaxespad=0)
    below(fig, left + width / 2, "(a) Outcome of each case")
    below(fig, 621, "(b) Accuracy")
    below(fig, 773, "(c) Cost")
    save(fig, "results", theme)


if __name__ == "__main__":
    for theme in THEMES:
        problem(theme)
        system(theme)
        results(theme)
