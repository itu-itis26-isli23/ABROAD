"""Draw the ABROAD Chen ER diagram.

Entities are rectangles, attributes are ellipses (primary key underlined),
relationships are named diamonds. A double line marks total participation,
a single line partial participation; 1, N and M are the maximum cardinalities.
Run: python docs/er/draw_er.py   ->  docs/er/abroad_er.png and abroad_er.svg
"""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Ellipse, FancyBboxPatch, Polygon  # noqa: E402

OUT = Path(__file__).resolve().parent
ENTITY_W, ENTITY_H = 2.6, 0.8
DIAMOND_W, DIAMOND_H = 2.1, 0.95
ATTR_H = 0.5
ATTR_RADIUS = 2.05
FONT = "DejaVu Sans"

ENTITY_FILL = "#dbe8f7"
REL_FILL = "#fde7c4"
PK_FILL = "#fff6b8"
ATTR_FILL = "#ffffff"
EDGE = "#1f2d3d"

# name: (x, y, [attributes, first one is the primary key], fan start deg, fan end deg,
#        horizontal radius, vertical radius). Fans with 8+ attributes alternate two rings.
ENTITIES = {
    "StationOperator": (3.5, 15.0, ["operator_id", "company_name", "tax_no", "contact_phone"],
                        148, 232, 2.3, 1.6),
    "ChargingStation": (15.0, 15.0, ["station_id", "name", "address", "city", "district", "latitude",
                                     "longitude", "open_time", "close_time", "status"], 158, 22, 3.4, 1.55),
    "ChargingPoint": (26.5, 15.0, ["point_id", "point_no", "connector_type", "power_kw",
                                   "price_per_kwh", "status"], 105, -60, 2.4, 1.8),
    "User": (3.5, 8.5, ["user_id", "first_name", "last_name", "email", "password_hash", "phone",
                        "role", "balance", "is_active", "created_at"], 122, 238, 2.3, 2.5),
    "Review": (11.5, 11.2, ["review_id", "rating", "comment", "created_at"], 78, 172, 2.7, 1.75),
    "Reservation": (18.0, 7.6, ["reservation_id", "start_time", "end_time", "status", "created_at"],
                    340, 248, 3.0, 2.1),
    "ChargingSession": (26.5, 7.6, ["session_id", "start_time", "end_time", "energy_kwh", "cost",
                                    "status"], 70, -70, 2.4, 1.8),
    "Vehicle": (11.0, 3.6, ["vehicle_id", "plate", "make", "model", "battery_kwh", "connector_type"],
                190, 350, 2.6, 1.55),
    "PaymentMethod": (3.5, 0.6, ["method_id", "type", "label", "masked_ref", "is_default"],
                      160, 300, 2.4, 1.45),
    "Payment": (26.5, 0.6, ["payment_id", "amount", "status", "invoice_no", "paid_at"],
                -100, 30, 2.4, 1.5),
}

# (name, entity A, card A, total A, entity B, card B, total B, diamond x, diamond y)
RELATIONSHIPS = [
    ("Has Profile", "User", "1", False, "StationOperator", "1", True, 3.5, 11.8),
    ("Manages", "StationOperator", "1", False, "ChargingStation", "N", True, 9.0, 15.0),
    ("Contains", "ChargingStation", "1", True, "ChargingPoint", "N", True, 20.8, 15.0),
    ("Writes", "User", "1", False, "Review", "N", True, 7.6, 9.9),
    ("Receives", "ChargingStation", "1", False, "Review", "N", True, 15.0, 12.2),
    ("Makes", "User", "1", False, "Reservation", "N", True, 10.8, 7.6),
    ("Owns", "User", "1", False, "Vehicle", "N", True, 7.2, 5.5),
    ("Booked For", "Vehicle", "1", False, "Reservation", "N", True, 14.6, 5.0),
    ("Booked At", "ChargingPoint", "1", False, "Reservation", "N", True, 22.3, 11.3),
    ("Results In", "Reservation", "1", False, "ChargingSession", "1", True, 22.3, 7.6),
    ("Paid By", "ChargingSession", "1", False, "Payment", "1", True, 26.5, 4.5),
    ("Saves", "User", "1", False, "PaymentMethod", "N", True, 3.5, 3.7),
    ("Used In", "PaymentMethod", "1", False, "Payment", "N", True, 15.0, 0.6),
]


def text_width(text: str, size: float) -> float:
    """Approximate the drawn width of a label in data units.

    Input: label and font size.
    Output: width used to size ellipses.
    """
    return 0.105 * size / 10 * len(text) + 0.45


def box_edge_point(cx: float, cy: float, w: float, h: float, tx: float, ty: float) -> tuple[float, float]:
    """Point where the segment from a box centre toward (tx, ty) leaves the box.

    Input: box centre, size and the target point.
    Output: (x, y) on the box border.
    """
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    scale = min(
        (w / 2) / abs(dx) if dx else math.inf,
        (h / 2) / abs(dy) if dy else math.inf,
    )
    return cx + dx * scale, cy + dy * scale


def diamond_edge_point(cx: float, cy: float, tx: float, ty: float) -> tuple[float, float]:
    """Point where the segment from a diamond centre toward (tx, ty) leaves the diamond.

    Input: diamond centre and the target point.
    Output: (x, y) on the diamond border.
    """
    dx, dy = tx - cx, ty - cy
    denom = abs(dx) / (DIAMOND_W / 2) + abs(dy) / (DIAMOND_H / 2)
    if denom == 0:
        return cx, cy
    return cx + dx / denom, cy + dy / denom


def draw_line(ax, p, q, double: bool) -> None:
    """Draw a single or double connector between two points.

    Input: axes, start and end points, and whether participation is total.
    Output: none.
    """
    if not double:
        ax.plot([p[0], q[0]], [p[1], q[1]], color=EDGE, lw=1.3, zorder=1)
        return
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = math.hypot(dx, dy) or 1.0
    ox, oy = -dy / length * 0.06, dx / length * 0.06
    for sign in (1, -1):
        ax.plot([p[0] + sign * ox, q[0] + sign * ox], [p[1] + sign * oy, q[1] + sign * oy],
                color=EDGE, lw=1.3, zorder=1)


def draw_entity(ax, name: str, x: float, y: float) -> None:
    """Draw an entity rectangle.

    Input: axes, entity name and centre.
    Output: none.
    """
    ax.add_patch(FancyBboxPatch((x - ENTITY_W / 2, y - ENTITY_H / 2), ENTITY_W, ENTITY_H,
                                boxstyle="square,pad=0", fc=ENTITY_FILL, ec=EDGE, lw=1.8, zorder=3))
    ax.text(x, y, name, ha="center", va="center", fontsize=12.5, fontweight="bold",
            family=FONT, zorder=4)


def draw_attributes(ax, x: float, y: float, attrs: list[str], start: float, end: float,
                    rx: float, ry: float) -> None:
    """Fan attribute ellipses around an entity.

    Input: axes, entity centre, attribute names (PK first), fan angles in
    degrees and the fan's horizontal and vertical radius.
    Output: none. With 8 or more attributes every second one sits on an outer
    ring so neighbouring labels do not overlap.
    """
    count = len(attrs)
    for index, attr in enumerate(attrs):
        angle = math.radians(start + (end - start) * (index / (count - 1) if count > 1 else 0.5))
        ring = 1.55 if count >= 8 and index % 2 == 1 else 1.0
        ax_x = x + math.cos(angle) * rx * ring
        ax_y = y + math.sin(angle) * ry * ring
        width = text_width(attr, 10)
        start_pt = box_edge_point(x, y, ENTITY_W, ENTITY_H, ax_x, ax_y)
        ax.plot([start_pt[0], ax_x], [start_pt[1], ax_y], color="#6b7785", lw=0.9, zorder=1)
        is_pk = index == 0
        ax.add_patch(Ellipse((ax_x, ax_y), width, ATTR_H, fc=PK_FILL if is_pk else ATTR_FILL,
                             ec=EDGE, lw=1.0, zorder=2))
        ax.text(ax_x, ax_y, attr, ha="center", va="center", fontsize=10, family=FONT, zorder=3,
                fontweight="bold" if is_pk else "normal")
        if is_pk:
            half = (width - 0.45) / 2 * 1.05
            ax.plot([ax_x - half, ax_x + half], [ax_y - 0.15, ax_y - 0.15], color=EDGE, lw=1.0, zorder=3)


def draw_relationship(ax, rel) -> None:
    """Draw a named diamond, its two connectors and cardinality labels.

    Input: axes and one RELATIONSHIPS tuple.
    Output: none.
    """
    name, a, card_a, total_a, b, card_b, total_b, rx, ry = rel
    for entity, card, total in ((a, card_a, total_a), (b, card_b, total_b)):
        ex, ey = ENTITIES[entity][0], ENTITIES[entity][1]
        p = box_edge_point(ex, ey, ENTITY_W, ENTITY_H, rx, ry)
        q = diamond_edge_point(rx, ry, ex, ey)
        draw_line(ax, p, q, total)
        lx = p[0] + (q[0] - p[0]) * 0.22
        ly = p[1] + (q[1] - p[1]) * 0.22
        ax.text(lx, ly, card, ha="center", va="center", fontsize=12, fontweight="bold", color="#b3261e",
                family=FONT, zorder=5,
                bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none"))
    ax.add_patch(Polygon([(rx - DIAMOND_W / 2, ry), (rx, ry + DIAMOND_H / 2),
                          (rx + DIAMOND_W / 2, ry), (rx, ry - DIAMOND_H / 2)],
                         closed=True, fc=REL_FILL, ec="#a0631b", lw=1.5, zorder=3))
    ax.text(rx, ry, name, ha="center", va="center", fontsize=10.5, fontweight="bold",
            family=FONT, zorder=4)


def draw_legend(ax) -> None:
    """Draw the notation legend in the free lower-middle area.

    Input: axes.
    Output: none.
    """
    x0, y0 = 17.5, 3.25
    ax.add_patch(FancyBboxPatch((x0, y0 - 1.85), 6.4, 3.6, boxstyle="round,pad=0.1",
                                fc="#f7f8fa", ec="#9aa4af", lw=1.0, zorder=0))
    ax.text(x0 + 0.2, y0 + 1.45, "Notation (Chen)", fontsize=11, fontweight="bold", family=FONT,
            va="center")
    rows = [
        ("entity", "Entity"),
        ("rel", "Relationship (name)"),
        ("pk", "Primary key attribute"),
        ("attr", "Attribute"),
        ("double", "Total participation (mandatory)"),
        ("single", "Partial participation (optional)"),
    ]
    for i, (kind, label) in enumerate(rows):
        y = y0 + 0.95 - i * 0.48
        cx = x0 + 0.9
        if kind == "entity":
            ax.add_patch(FancyBboxPatch((cx - 0.55, y - 0.18), 1.1, 0.36, boxstyle="square,pad=0",
                                        fc=ENTITY_FILL, ec=EDGE, lw=1.2))
        elif kind == "rel":
            ax.add_patch(Polygon([(cx - 0.55, y), (cx, y + 0.21), (cx + 0.55, y), (cx, y - 0.21)],
                                 closed=True, fc=REL_FILL, ec="#a0631b", lw=1.2))
        elif kind in ("pk", "attr"):
            ax.add_patch(Ellipse((cx, y), 1.1, 0.36, fc=PK_FILL if kind == "pk" else ATTR_FILL,
                                 ec=EDGE, lw=1.0))
            if kind == "pk":
                ax.text(cx, y, "id", ha="center", va="center", fontsize=9, fontweight="bold")
                ax.plot([cx - 0.12, cx + 0.12], [y - 0.10, y - 0.10], color=EDGE, lw=0.9)
        else:
            draw_line(ax, (cx - 0.55, y), (cx + 0.55, y), kind == "double")
        ax.text(x0 + 1.75, y, label, fontsize=10, va="center", family=FONT)
    ax.text(x0 + 0.2, y0 - 1.65, "1, N = maximum cardinality", fontsize=10, va="center",
            family=FONT, color="#b3261e", fontweight="bold")


def main() -> None:
    """Render the diagram to PNG (300 dpi) and SVG.

    Input: none.
    Output: none. Writes abroad_er.png and abroad_er.svg next to this script.
    """
    fig, ax = plt.subplots(figsize=(31, 20))
    ax.set_xlim(-1.2, 30.4)
    ax.set_ylim(-1.8, 19.0)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.text(14.7, 18.6, "ABROAD – EV Charging Station Reservation System · ER Diagram (revised for M3)",
            ha="center", va="center", fontsize=16, fontweight="bold", family=FONT)

    for name, (x, y, attrs, start, end, rx, ry) in ENTITIES.items():
        draw_attributes(ax, x, y, attrs, start, end, rx, ry)
    for rel in RELATIONSHIPS:
        draw_relationship(ax, rel)
    for name, (x, y, *_rest) in ENTITIES.items():
        draw_entity(ax, name, x, y)
    draw_legend(ax)

    fig.savefig(OUT / "abroad_er.png", dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(OUT / "abroad_er.svg", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"wrote {OUT / 'abroad_er.png'}")


if __name__ == "__main__":
    main()
