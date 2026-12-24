# SPDX-License-Identifier: GPL-3.0-or-later
"""Notes in the sidebar that can need more than one line. Blender cuts the middle out of a
label that is wider than the panel."""
import blf


def lines(text, room, width):
    """*text* split between words into lines of at most *room*. width: measures a text. A word
    that is wider than that gets a line of its own."""
    out = []
    for word in text.split(" "):
        if out and width(f"{out[-1]} {word}") <= room:
            out[-1] += " " + word
        else:
            out.append(word)
    return out


def note(context, layout, text, icon="NONE", boxes=0):
    """A label over as many lines as it needs. boxes: how many boxes the layout is in."""
    scale = context.preferences.system.ui_scale or 1.0      # 0 in a Blender without a window
    # what is left of the sidebar next to its margins and tabs, and the icon if there is one
    room = (context.region.width if context.region else 280 * scale) - scale * (
        62 + (26 if icon != "NONE" else 0) + 10 * boxes)
    blf.size(0, context.preferences.ui_styles[0].widget.points * scale)
    col = layout.column(align=True)
    for i, line in enumerate(lines(text, room, lambda t: blf.dimensions(0, t)[0])):
        col.label(text=line, icon="BLANK1" if i and icon != "NONE" else icon)
