"""Word-ready figures: 6.5 in wide (US Letter, 1 in margins), 600 dpi PNG,
10 pt type, no title or caption on the image. Suggested captions are written
to output/figures/figure_notes.md.

Word compresses pictures to 220 ppi by default; untick File > Options >
Advanced > "Do not compress images in file" to keep full resolution.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

from . import config  # noqa: E402

WIDTH_IN = 6.5
DPI = 600

# USDA palette (USDA logo colors + USWDS tokens), shared with the RIA figures;
# sources and color-vision checks are in ria.reporting.palette.
from ria.reporting import palette as P  # noqa: E402

OUTCOME_COLORS = dict(zip(
    ["Coronary heart disease", "Stroke", "Type 2 diabetes", "Colorectal cancer", "Obesity-related cancers"],
    P.CATEGORICAL))
TRACK_COLORS = {"mortality": P.MORTALITY, "morbidity": P.MORBIDITY, "total": "#000000"}
RATE_COLORS = P.RATE
BENEFIT_COLOR = P.BENEFIT
HARM_COLOR = P.HARM          # unfavorable diet change
COST_COLOR = P.COST          # program and adult-diet costs (neutral, so it never matches morbidity orange)
SINGLE = P.BLUE_50V          # one-series bars (lighter than the USDA blue for large areas)


def _font() -> str:
    names = {f.name for f in font_manager.fontManager.ttflist}
    for n in ("Arial", "Liberation Sans", "Helvetica", "DejaVu Sans"):
        if n in names:
            return n
    return "sans-serif"


plt.rcParams.update({
    "font.family": _font(),
    "font.size": 10,
    "axes.titlesize": 10,
    "axes.labelsize": 10,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "legend.fontsize": 9,
    "legend.frameon": False,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.color": P.GRID,
    "grid.linewidth": 0.6,
    "axes.axisbelow": True,
    "savefig.dpi": DPI,
    "figure.dpi": 100,
})


def new(height: float, nrows: int = 1, ncols: int = 1, **kw):
    return plt.subplots(nrows, ncols, figsize=(WIDTH_IN, height), **kw)


def save(fig, name: str, directory: Path = config.FIG_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.png"
    fig.savefig(path, dpi=DPI, bbox_inches="tight", pad_inches=0.04, facecolor="white")
    plt.close(fig)
    return path


def billions(x, _pos=None) -> str:
    sign = "\u2212" if x < 0 else ""
    return f"{sign}${abs(x) / 1e9:,.0f}B"


def comma(x, _pos=None) -> str:
    return f"{x:,.0f}"


def write_notes(notes: dict[str, str], section: str, directory: Path = config.FIG_DIR) -> Path:
    """Replace this section's block in figure_notes.md with `notes`."""
    path = directory / "figure_notes.md"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else [
        "# Figure notes", "",
        "Suggested caption text for each figure. The images carry no titles or",
        "captions, so set the caption in Word.", ""]
    head = f"## {section}"
    if head in lines:
        start = lines.index(head)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines = lines[:start] + lines[end:]
    block = [head, ""]
    for k, v in notes.items():
        block += [f"**{k}**", "", v, ""]
    path.write_text("\n".join(lines + block) + "\n", encoding="utf-8")
    return path
