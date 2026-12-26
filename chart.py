"""Draw the methods next to each other: what they got right, what they looked up, what it cost.

The picture is an SVG file, which is plain text, so the same numbers always give the same file.
"""

from xml.sax.saxutils import escape

INK, SOFT, LINE, PAPER = "#191919", "#666666", "#c2c2c2", "#ffffff"
BLUE, ORANGE = "#257de0", "#f47230"  # Colour-blind readers can tell these two apart.
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"

NAMES, PANEL, GAP = 220, 170, 58  # Width of the names, of the longest bar, and between panels.
TOP, ROW, BAR = 96, 46, 18  # Height of the headings, of a row, and of the bar in it.


def text(x, y, words, size=13, colour=INK, anchor="start", weight="normal"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{colour}" '
            f'text-anchor="{anchor}" font-weight="{weight}">{escape(words)}</text>')


def bar(x, y, width, colour, last=True):
    """Draw a bar from x to the right. Only the end of the last part of a bar is round."""
    r = min(4, width / 2) if last else 0
    return (f'<path fill="{colour}" d="M{x:.1f} {y:.1f}h{width - r:.1f}q{r:.1f} 0 {r:.1f} {r:.1f}'
            f'v{BAR - 2 * r:.1f}q0 {r:.1f} -{r:.1f} {r:.1f}h-{width - r:.1f}z"/>')


def draw_bar(x, y, scale, parts, form):
    """Draw one bar with its number. parts holds the amount and the colour of each part."""
    parts = [(amount, colour) for amount, colour in parts if amount]
    if len(parts) < 2:
        amount = parts[0][0] if parts else 0
        width = PANEL * amount / scale
        return [bar(x, y, width, colour) for _, colour in parts] + [
            text(x + width + 7, y + 14, form.format(amount) if amount else "0")]
    drawn = []
    for amount, colour in parts:  # A narrow gap keeps the parts apart.
        width, last = PANEL * amount / scale, (amount, colour) == parts[-1]
        drawn.append(bar(x, y, width if last else width - 2, colour, last))
        if width >= 20:  # In a part that is too narrow, the number would not fit.
            drawn.append(text(x + width / 2 - 1, y + 13.5, form.format(amount), 12, PAPER,
                              "middle", "600"))
        x += width
    return drawn


def draw(title, methods):
    """Return the picture.

    methods  one dict for each method: "name", "about" in a few words, "planned" cases, "right"
             answers, "needed" and "extra" queries, and "dollars". A method that never ran has
             "right": None.
    """
    ran = [method for method in methods if method["right"] is not None]
    planned = methods[0]["planned"]
    panels = [(f"Right answers, of {planned}", planned, "{}", lambda method: [
                  (method["right"], BLUE)]),
              ("Queries", max(method["needed"] + method["extra"] for method in ran) or 1, "{}",
               lambda method: [(method["needed"], BLUE), (method["extra"], ORANGE)]),
              ("Cost in US dollars", max(method["dollars"] for method in ran) or 1, "{:.2f}",
               lambda method: [(method["dollars"], BLUE)])]
    height, width = TOP + ROW * len(methods) + 14, NAMES + 3 * PANEL + 2 * GAP + 60
    parts = [f'<rect width="{width}" height="{height}" fill="{PAPER}"/>',
             text(16, 28, title, 15, weight="600")]

    for number, (heading, scale, form, amounts) in enumerate(panels):
        x = NAMES + number * (PANEL + GAP)
        parts.append(text(x, 60, heading, weight="600"))
        for row, method in enumerate(methods):
            if method in ran:
                y = TOP + ROW * row + (ROW - BAR) / 2
                parts += draw_bar(x, y, scale, amounts(method), form)
        parts.append(f'<path d="M{x - 0.5} {TOP + 4}V{height - 14}" stroke="{LINE}"/>')
        if heading == "Queries":
            for place, colour, words in ((x, BLUE, "needed"), (x + 70, ORANGE, "not needed")):
                parts.append(f'<rect x="{place}" y="71" width="10" height="10" rx="2" '
                             f'fill="{colour}"/>')
                parts.append(text(place + 15, 80, words, 12, SOFT))

    for row, method in enumerate(methods):
        y = TOP + ROW * row + ROW / 2
        parts += [text(16, y - 2, method["about"]), text(16, y + 14, method["name"], 11, SOFT)]
        if method not in ran:
            parts.append(text(NAMES + 8, y + 4.5, "not tested", 12, SOFT))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" font-family="{FONT}">\n'
            f"<title>{escape(title)}</title>\n" + "\n".join(parts) + "\n</svg>\n")
