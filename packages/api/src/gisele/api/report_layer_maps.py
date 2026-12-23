"""The report's maps drawn from the layers the run stores: one static renderer for v7's map slots
that were "Map not supplied".

What it reads, and nothing else:

- the raster store's bands (`raster_store`: `runs/<id>/context/rasters/<layer>/<band>.tif`,
  its manifest `context/rasters.json`), the same files the page's tiles are drawn from, in the
  tiles' own colours (`gisele.data.raster_tiles`);
- the tiles part (`context/tiles.json`): the nearest town and the feedstock cells;
- block 4's demand surface (`demand_breakdown`), with the squares its own rule holds back masked in
  a distributed copy, as its route masks them;
- block 7's designed network, for the risk map.

Each map is drawn once a run and kept beside the run's other context files
(`context/report_maps/<version>/<name>.png`): a later report, in any deploy, reads the kept
image, so nothing is drawn when a page opens. A map that cannot be drawn returns
None and the slot keeps its placeholder; nothing is ever computed for the study here, and no
number of the report moves.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from gisele.api import report_figs as figs

if TYPE_CHECKING:
    from gisele.api.report import Doc, RunData

# the renderer's version: a change to how a map is drawn draws every kept map again
VERSION = 2
CODE_VERSION = f"report-layer-maps/{VERSION}"
FOLDER = "context"
KEPT = f"report_maps/v{VERSION}"
DPI = 170
# the most source cells a map reads along a side: about twice a panel's printed pixels, so a large
# site's 10 m band is decimated as it is read, never decoded whole
MAX_PX = 1200


@dataclass(frozen=True)
class Grid:
    """A band on a regular lon-lat grid, ready to draw."""

    data: np.ndarray
    ok: np.ndarray
    extent: tuple[float, float, float, float]  # west, east, south, north


# ----------------------------------------------------------------------------- reading


def _raw(d: RunData, name: str) -> bytes | None:
    """A context file straight from the run's store (`RunData.raw`), so the bands and kept
    maps stay out of the report's read cache, which holds 256 entries with no byte limit."""
    reader = d.raw if d.raw is not None else d.file
    got = reader(FOLDER, name)
    return bytes(got) if got else None


def _json(d: RunData, name: str) -> dict[str, Any] | None:
    raw = d.file(FOLDER, name)
    if not raw:
        return None
    try:
        got = json.loads(raw)
    except ValueError:
        return None
    body = got.get("body") if isinstance(got, dict) else None
    return body if isinstance(body, dict) else None


def rasters(d: RunData) -> dict[str, Any] | None:
    """The raster store's manifest, once a report."""
    if "lm:rasters" not in d.cache:
        d.cache["lm:rasters"] = _json(d, "rasters.json")
    out: dict[str, Any] | None = d.cache["lm:rasters"]
    return out


def tiles(d: RunData) -> dict[str, Any] | None:
    """The tiles part: the nearest town and the feedstock cells."""
    if "lm:tiles" not in d.cache:
        d.cache["lm:tiles"] = _json(d, "tiles.json")
    out: dict[str, Any] | None = d.cache["lm:tiles"]
    return out


def entry(d: RunData, layer: str) -> dict[str, Any] | None:
    for e in (rasters(d) or {}).get("layers") or []:
        if e.get("id") == layer:
            return dict(e)
    return None


def _band_entry(d: RunData, layer: str, name: str | None) -> dict[str, Any] | None:
    e = entry(d, layer)
    if e is None:
        return None
    bands = e.get("bands") or []
    b = next((x for x in bands if name is None or str(x.get("band")) == name), None)
    return dict(b) if b is not None else None


def band_digest(d: RunData, layer: str, name: str | None = None) -> str:
    """The stored band's sha256 as the raster store's manifest records it, or "" without one."""
    b = _band_entry(d, layer, name)
    return str((b or {}).get("sha256") or "")


def band(
    d: RunData,
    layer: str,
    name: str | None = None,
    frame: Sequence[float] | None = None,
) -> Any:
    """One stored band as `raster_tiles.Band`, or None where the run holds none. With
    `frame` (west, south, east, north in degrees) only the window over the frame is read,
    decimated to at most `MAX_PX` cells a side, nearest neighbour, so each cell drawn is a
    source cell's own value."""
    import rasterio.windows
    from rasterio.enums import Resampling
    from rasterio.io import MemoryFile
    from rasterio.transform import Affine
    from rasterio.warp import transform_bounds

    from gisele.data import raster_tiles as rt

    e = entry(d, layer)
    b = _band_entry(d, layer, name)
    if e is None or b is None:
        return None
    path = str(b.get("file") or "")
    prefix = f"/{FOLDER}/"
    if prefix not in path:
        return None
    raw = _raw(d, path.split(prefix, 1)[1])
    if not raw:
        return None
    kind = "classes" if e.get("kind") == "classes" or e.get("classes") else "continuous"
    with MemoryFile(raw) as mem, mem.open() as src:
        full = rasterio.windows.Window(0, 0, src.width, src.height)
        window = full
        if frame is not None:
            west, south, east, north = transform_bounds("EPSG:4326", src.crs, *frame)
            asked = rasterio.windows.from_bounds(west, south, east, north, src.transform)
            window = asked.round_offsets().round_lengths().intersection(full)
        step = max(1, math.ceil(max(window.width, window.height) / MAX_PX))
        shape = (max(1, math.ceil(window.height / step)), max(1, math.ceil(window.width / step)))
        data = src.read(1, window=window, out_shape=shape, resampling=Resampling.nearest)
        t = src.window_transform(window) * Affine.scale(
            window.width / shape[1], window.height / shape[0]
        )
        return rt.Band(
            layer,
            str(b["band"]),
            kind,
            data,
            tuple(t)[:6],
            str(src.crs),
            None if src.nodata is None else float(src.nodata),
            e.get("classes"),
            e.get("unit"),
        )


def band_names(d: RunData, layer: str) -> list[str]:
    e = entry(d, layer)
    return [str(b.get("band")) for b in (e or {}).get("bands") or []]


def to_lonlat(b: Any) -> Grid:
    """A band on a lon-lat grid at about its own resolution, nearest neighbour, so each
    source cell keeps its own value."""
    from rasterio.enums import Resampling
    from rasterio.transform import Affine, array_bounds, from_bounds
    from rasterio.warp import reproject, transform_bounds

    from gisele.data import raster_tiles as rt

    h, w = b.data.shape
    src_t = Affine(*b.transform)
    ok = rt.valid(b)
    data = np.where(ok, b.data.astype(np.float32), np.float32(np.nan))
    if b.crs.upper() in ("EPSG:4326", "OGC:CRS84"):
        west, south, east, north = array_bounds(h, w, src_t)
        return Grid(data, ok, (west, east, south, north))
    west, south, east, north = transform_bounds(b.crs, "EPSG:4326", *array_bounds(h, w, src_t))
    # keep about the source's cell count along each side
    dst = np.full((h, w), np.nan, dtype=np.float32)
    reproject(
        data,
        dst,
        src_transform=src_t,
        src_crs=b.crs,
        dst_transform=from_bounds(west, south, east, north, w, h),
        dst_crs="EPSG:4326",
        resampling=Resampling.nearest,
        src_nodata=np.nan,
        dst_nodata=np.nan,
    )
    return Grid(dst, np.isfinite(dst), (west, east, south, north))


# ----------------------------------------------------------------------------- keeping


def protect(d: RunData) -> bool:
    """The drawing and the kept name read this one flag, so a map drawn masked is never kept under
    the unmasked name, nor the reverse."""
    from gisele.api import release

    return bool(d.distributed or release.protected())


def kept_name(key: str, d: RunData, inputs: Sequence[str] = (), masks: bool = False) -> str:
    """Where a map is kept: under a digest of the renderer's version and of every input it draws
    (each band's sha256, a step's `output_sha256`), so a resumed run or a context pass run again
    draws it anew; and apart in a view that masks, for a map that masks something. A map that masks
    nothing is kept once."""
    digest = hashlib.sha256("\n".join([CODE_VERSION, *inputs]).encode()).hexdigest()[:16]
    return f"{KEPT}/{key}-{digest}{'-distributed' if masks and protect(d) else ''}.png"


def band_inputs(d: RunData, panels: Sequence[tuple[str, str | None]]) -> list[str]:
    return [f"{layer}/{name or ''}:{band_digest(d, layer, name)}" for layer, name in panels]


def step_input(d: RunData, *steps: str) -> str:
    """A stored step's `output_sha256` as the registry records it, the first one held."""
    for step in steps:
        got = (d.digests or {}).get(step)
        if got:
            return f"{step}:{got}"
    return f"{steps[0]}:"


def map_inputs(d: RunData, panels: Sequence[tuple[str, str | None]]) -> list[str]:
    """A raster map's inputs: its bands, and block 2's roads drawn over them."""
    return [*band_inputs(d, panels), step_input(d, "block2")]


def keep_or_draw(
    d: RunData,
    key: str,
    draw: Callable[[], bytes | None],
    inputs: Sequence[str] = (),
    masks: bool = False,
) -> bytes | None:
    """The kept image of this map, or drawn now from the stored layers. It is kept only for
    a done run, and only when nothing was left out of it: a band not read, or any failure
    the drawing swallowed (`report_cache.watching`), leaves it unkept, so the next report
    draws it whole."""
    png, _ = keep_or_draw_with(d, key, lambda: (draw(), None), inputs, masks)
    return png


def keep_or_draw_with(
    d: RunData,
    key: str,
    draw: Callable[[], tuple[bytes | None, dict[str, Any] | None]],
    inputs: Sequence[str] = (),
    masks: bool = False,
) -> tuple[bytes | None, dict[str, Any]]:
    """`keep_or_draw` for a map whose caption reads figures from the band it drew (P04's span, P08's
    kilometres): those are kept in a small JSON beside the image, under the same key and inputs, so
    a kept build reads no band at all. A map kept without its figures is drawn again."""
    from gisele.api import report_cache as kept

    name = kept_name(key, d, inputs, masks)
    meta_name = name[: -len(".png")] + ".json"
    got = _raw(d, name)
    if got:
        if (raw_meta := _raw(d, meta_name)) is not None:
            with contextlib.suppress(ValueError):
                meta = json.loads(raw_meta)
                if isinstance(meta, dict):
                    return got, meta
        else:
            return got, {}
    with kept.watching() as holes:
        data, figures = draw()
    done = str(d.run.get("status") or "") == "done"
    if data is not None and done and not holes and d.keep is not None:
        # a map not kept is drawn again next time, never the report's failure
        with contextlib.suppress(Exception):
            if figures is not None:
                d.keep(FOLDER, meta_name, json.dumps(figures).encode())
            d.keep(FOLDER, name, data)
    return data, dict(figures or {})


@contextlib.contextmanager
def closing(fig: Any) -> Iterator[Any]:
    """A pyplot figure closed however its drawing ends, so a failed map leaves nothing in
    pyplot's registry."""
    import matplotlib.pyplot as plt

    try:
        yield fig
    finally:
        plt.close(fig)


def png_bytes(fig: Any) -> bytes:
    import matplotlib.pyplot as plt

    try:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=DPI, bbox_inches="tight")
        return buf.getvalue()
    finally:
        plt.close(fig)


def img(data: bytes) -> str:
    import base64

    return f'<img alt="" src="data:image/png;base64,{base64.b64encode(data).decode()}"/>'


# ----------------------------------------------------------------------------- drawing


def _lat(extent: Sequence[float]) -> float:
    return (extent[2] + extent[3]) / 2.0


def _frame(
    site: Any, grid_extent: Sequence[float] | None, pad_km: float | None
) -> tuple[float, float, float, float]:
    """The map's bounds: the site padded by `pad_km`, inside the band's extent; the site's own
    padded bounds where no padding is asked."""
    x0, y0, x1, y1 = site.bounds
    if pad_km is None:
        return figs.pad_bounds((x0, y0, x1, y1))
    lat = (y0 + y1) / 2.0
    dx = pad_km / (111.32 * math.cos(math.radians(lat)))
    dy = pad_km / 110.57
    b = (x0 - dx, y0 - dy, x1 + dx, y1 + dy)
    if grid_extent is not None:
        w, e, s, n = grid_extent
        b = (max(b[0], w), max(b[1], s), min(b[2], e), min(b[3], n))
    return b


def _ramp(layer: str) -> Any:
    import matplotlib

    from gisele.data import raster_tiles as rt

    return matplotlib.colormaps[rt.RAMPS.get(layer, "viridis")]


def _span(values: Sequence[np.ndarray]) -> tuple[float, float]:
    """The ramp's span over every panel together, the tiles' 2nd to 98th percentile."""
    from gisele.data import raster_tiles as rt

    v = np.concatenate([x[np.isfinite(x)] for x in values]) if values else np.array([])
    if not len(v):
        return 0.0, 1.0
    lo, hi = (float(x) for x in np.percentile(v, rt.CLIP))
    return (lo, hi) if hi > lo else (lo, lo + 1.0)


def inside(g: Grid, bounds: Sequence[float]) -> np.ndarray:
    """The grid's values within the map's bounds (west, south, east, north); NaN elsewhere."""
    h, w = g.data.shape
    west, east, south, north = g.extent
    xs = west + (np.arange(w) + 0.5) * (east - west) / w
    ys = north - (np.arange(h) + 0.5) * (north - south) / h
    keep = np.outer((ys >= bounds[1]) & (ys <= bounds[3]), (xs >= bounds[0]) & (xs <= bounds[2]))
    return np.where(keep, g.data, np.nan)


def _classes_rgba(layer: str, g: Grid) -> tuple[np.ndarray, list[tuple[int, str]]]:
    from gisele.data import raster_tiles as rt

    colours = rt.CLASS_COLOURS.get(layer, {})
    rgba = np.zeros((*g.data.shape, 4), dtype=np.uint8)
    present: list[tuple[int, str]] = []
    vals = np.where(g.ok, g.data, -1).astype(np.int32)
    for k, c in colours.items():
        hit = vals == k
        if hit.any():
            rgba[hit] = [int(c[i : i + 2], 16) for i in (1, 3, 5)] + [ALPHA]
            present.append((k, c))
    return rgba, present


# layers whose zero means nothing there: a cell with none is left unpainted, as the tiles
# leave a cell with no value
ZERO_EMPTY = {"population", "population_ghsl"}


# a painted cell's opacity, 0.85 as a byte
ALPHA = 217


def _continuous_rgba(layer: str, g: Grid, lo: float, hi: float) -> np.ndarray:
    t = np.clip((np.nan_to_num(g.data, nan=lo) - lo) / (hi - lo), 0, 1)
    rgba = np.asarray(_ramp(layer)(t, bytes=True), dtype=np.uint8)
    shown = g.ok & (np.nan_to_num(g.data) > 0) if layer in ZERO_EMPTY else g.ok
    rgba[..., 3] = np.where(shown, ALPHA, 0).astype(np.uint8)
    return rgba


def _panel(
    ax: Any,
    rgba: np.ndarray,
    g: Grid,
    bounds: tuple[float, float, float, float],
    site: Any,
    roads: Sequence[Any],
    water: Sequence[Any],
) -> None:
    from matplotlib.collections import LineCollection, PolyCollection

    ax.set_facecolor("#fbfaf7")
    ax.imshow(rgba, extent=g.extent, origin="upper", interpolation="nearest", zorder=0.5)
    if water:
        polys = [w for w in water if w is not None and w.geom_type in ("Polygon", "MultiPolygon")]
        lines = [w for w in water if w is not None and "Line" in w.geom_type]
        ax.add_collection(
            PolyCollection(figs._polys(polys), facecolor=figs.WATER, edgecolor="none", zorder=1)
        )
        ax.add_collection(
            LineCollection(figs._lines(lines), colors=figs.WATER, linewidths=1.0, zorder=1)
        )
    if roads:
        ax.add_collection(
            LineCollection(figs._lines(roads), colors=figs.ROAD, linewidths=0.5, zorder=2)
        )
    ax.add_collection(
        PolyCollection(
            figs._polys([site]),
            facecolor="none",
            edgecolor=figs.INK,
            linewidths=1.3,
            linestyle="--",
            zorder=6,
        )
    )
    ax.set_xlim(bounds[0], bounds[2])
    ax.set_ylim(bounds[1], bounds[3])


def _colorbar(fig: Any, axes: Any, layer: str, lo: float, hi: float, label: str) -> None:
    import matplotlib as mpl

    sm = mpl.cm.ScalarMappable(norm=mpl.colors.Normalize(lo, hi), cmap=_ramp(layer))
    cb = fig.colorbar(sm, ax=axes, orientation="horizontal", fraction=0.05, pad=0.04, aspect=40)
    cb.set_label(label, fontsize=7)
    cb.ax.tick_params(labelsize=6.5)


def raster_map(
    d: RunData,
    panels: Sequence[tuple[str, str | None, str]],
    pad_km: float | None,
    label: str,
    attribution: str,
    classes: Mapping[int, str] | None = None,
    spans: dict[str, float] | None = None,
) -> bytes | None:
    """One to three panels of stored bands on one frame and one key: `(layer, band, title)`.
    A continuous key spans every panel together, so the panels compare."""
    import matplotlib.pyplot as plt

    from gisele.api import report_cache as kept

    site = d.polygon()
    want = _frame(site, None, pad_km)
    grids: list[tuple[str, str, Grid]] = []
    for layer, name, title in panels:
        b = band(d, layer, name, frame=want)
        if b is None:
            # a band asked for and not read: the map draws without it and is not kept
            kept.note_hole(f"map band {layer}/{name or ''}: not read")
            continue
        grids.append((layer, title, to_lonlat(b)))
    if not grids:
        return None
    w, e, s, n = grids[0][2].extent
    bounds = _frame(site, (w, e, s, n), pad_km)
    fig, axes = plt.subplots(1, len(grids), figsize=(3.4 * len(grids) + 0.4, 4.0), squeeze=False)
    with closing(fig):
        return _raster_panels(
            d, fig, list(axes[0]), grids, bounds, label, attribution, classes, spans
        )


def _raster_panels(
    d: RunData,
    fig: Any,
    axs: list[Any],
    grids: list[tuple[str, str, Grid]],
    bounds: tuple[float, float, float, float],
    label: str,
    attribution: str,
    classes: Mapping[int, str] | None,
    spans: dict[str, float] | None = None,
) -> bytes:
    site = d.polygon()
    roads = list(d.roads() or d.district_roads)
    continuous = classes is None
    # the key spans the cells the map shows, so a town's dense cells are not all one colour;
    # a class map has no span to find, so its cells are not copied for one
    shown = (
        [
            np.where(v > 0, v, np.nan) if layer in ZERO_EMPTY else v
            for layer, _, g in grids
            for v in [inside(g, bounds)]
        ]
        if continuous
        else []
    )
    lo, hi = _span(shown) if continuous else (0.0, 1.0)
    if spans is not None and continuous:
        # the key's span, for a caption that reads it without reading the band again
        spans.update(lo=float(lo), hi=float(hi))
    present: dict[int, str] = {}
    for ax, (layer, title, g) in zip(axs, grids, strict=True):
        if continuous:
            rgba = _continuous_rgba(layer, g, lo, hi)
        else:
            rgba, here = _classes_rgba(layer, g)
            present.update(dict(here))
        _panel(ax, rgba, g, bounds, site, roads, d.water)
        # the scale and north on each panel; the attribution once, under the figure
        figs.furnish(ax, _lat((bounds[0], bounds[2], bounds[1], bounds[3])), "")
        if len(grids) > 1:
            ax.set_title(title, fontsize=8)
    if continuous:
        _colorbar(fig, axs, grids[0][0], lo, hi, label)
    else:
        handles = [
            figs.patch(c, (classes or {}).get(str(k), (classes or {}).get(k, str(k))))  # type: ignore[call-overload]
            for k, c in sorted(present.items())
        ]
        if handles:
            key = fig.legend(
                handles=handles,
                loc="upper center",
                ncol=min(4, len(handles)),
                fontsize=6.5,
                frameon=False,
                bbox_to_anchor=(0.5, 0.04),
            )
            credit(fig, attribution, under=key)
            return png_bytes(fig)
    credit(fig, attribution)
    return png_bytes(fig)


def credit(fig: Any, attribution: str, under: Any = None) -> None:
    """The map's sources in small lines under it (under its key, when it has one), wrapped
    to the figure's width."""
    import textwrap

    y = 0.0
    if under is not None:
        fig.canvas.draw()
        y = under.get_window_extent().transformed(fig.transFigure.inverted()).y0 - 0.01
    width = int(fig.get_figwidth() * 17)
    fig.text(
        0.01,
        y,
        "\n".join(textwrap.wrap(attribution, width)),
        ha="left",
        va="top",
        fontsize=5.5,
        color="#555555",
    )


# ----------------------------------------------------------------------------- the maps


def _source(d: RunData, layer: str) -> str:
    e = entry(d, layer) or {}
    ds = e.get("dataset") or {}
    name = str(e.get("title") or layer)
    ver = ds.get("version") if isinstance(ds, dict) else None
    lic = e.get("licence")
    return f"{name}{', ' + str(ver) if ver else ''}{'; ' + str(lic) if lic else ''} (P)"


def first_sentence(text: str) -> str:
    """A source's attribution up to its first full stop: the long ones go on in the report's
    sources (Annex B), which carry them whole."""
    text = text.strip()
    cut = text.find(". ")
    return (text[:cut] if cut > 0 else text).rstrip(".")


def _attribution(d: RunData, *layers: str) -> str:
    from gisele.api import report as rp

    names = []
    for layer in layers:
        e = entry(d, layer) or {}
        names.append(first_sentence(str(e.get("attribution") or e.get("title") or layer)))
    return rp.attribution("; ".join(names))


def _classes(d: RunData, layer: str) -> dict[str, str]:
    e = entry(d, layer) or {}
    return {str(k): str(v) for k, v in (e.get("classes") or {}).items()}


def draw_land_cover(d: RunData) -> bytes | None:
    if entry(d, "land_cover") is None:
        return None
    return keep_or_draw(
        d,
        "landcover",
        lambda: raster_map(
            d,
            [("land_cover", None, "ESA WorldCover")],
            3.0,
            "",
            _attribution(d, "land_cover"),
            classes=_classes(d, "land_cover"),  # type: ignore[arg-type]
        ),
        map_inputs(d, [("land_cover", None)]),
    )


def land_use_years(d: RunData) -> tuple[str, str] | None:
    uses = band_names(d, "land_use")
    return (uses[0], uses[-1]) if len(uses) >= 2 else None


def draw_land_use(d: RunData) -> bytes | None:
    years = land_use_years(d)
    if years is None:
        return None
    first, last = years
    return keep_or_draw(
        d,
        "landuse",
        lambda: raster_map(
            d,
            [("land_use", first, first), ("land_use", last, last)],
            3.0,
            "",
            _attribution(d, "land_use"),
            classes=_classes(d, "land_use"),  # type: ignore[arg-type]
        ),
        map_inputs(d, [("land_use", first), ("land_use", last)]),
    )


def people_panels(d: RunData) -> list[tuple[str, str | None, str]]:
    panels: list[tuple[str, str | None, str]] = []
    if entry(d, "population") is not None:
        panels.append(("population", None, "WorldPop"))
    if entry(d, "population_ghsl") is not None:
        panels.append(("population_ghsl", None, "GHSL"))
    return panels


def draw_people(d: RunData) -> bytes | None:
    panels = people_panels(d)
    if not panels:
        return None
    unit = str((entry(d, panels[0][0]) or {}).get("unit") or "people per cell")
    return keep_or_draw(
        d,
        "people",
        lambda: raster_map(
            d, panels, 3.0, f"People ({unit})", _attribution(d, *[p[0] for p in panels])
        ),
        map_inputs(d, [(p[0], p[1]) for p in panels]),
    )


def draw_wind(d: RunData) -> bytes | None:
    e = entry(d, "wind")
    if e is None:
        return None
    unit = str(e.get("unit") or "m/s")
    return keep_or_draw(
        d,
        "wind",
        lambda: raster_map(
            d, [("wind", None, "Wind")], 6.0, f"Mean wind speed ({unit})", _attribution(d, "wind")
        ),
        map_inputs(d, [("wind", None)]),
    )


# v8's P04: the Global Solar Atlas layer stores two bands under one unit field that names
# both, so each map is labelled by the band it draws, never by the shared field
SOLAR_BANDS = {
    "GHI": ("Global horizontal irradiation", "kWh/m² a day"),
    "PVOUT": ("Specific PV output", "kWh/kWp a day"),
}


def draw_solar(d: RunData, name: str) -> tuple[bytes | None, dict[str, Any]]:
    """One of the solar layer's stored bands on the site's frame, keyed by its band, with its
    key's span kept beside it."""
    if name not in SOLAR_BANDS or name not in band_names(d, "solar"):
        return None, {}
    what, unit = SOLAR_BANDS[name]

    def draw() -> tuple[bytes | None, dict[str, Any] | None]:
        spans: dict[str, float] = {}
        png = raster_map(
            d,
            [("solar", name, what)],
            6.0,
            f"{what} ({unit})",
            _attribution(d, "solar"),
            spans=spans,
        )
        return png, dict(spans) if spans else None

    return keep_or_draw_with(d, f"solar-{name}", draw, map_inputs(d, [("solar", name)]))


def solar(doc: Doc, d: RunData) -> str | None:
    """v8's P04: irradiation and PV output, each map with its own band's unit. The key
    spans the frame's own values, so the caption says how far apart its ends are: a solar
    map's colours can stretch a difference of a percent or two."""
    out = ""
    for name, (what, unit) in SOLAR_BANDS.items():
        data, figures = draw_solar(d, name)
        if data is None:
            continue
        lo, hi = float(figures.get("lo") or 0.0), float(figures.get("hi") or 0.0)
        spread = (
            f" Across the map it runs from {lo:,.2f} to {hi:,.2f}, {100 * (hi - lo) / lo:,.1f}% "
            "apart, so the colours stretch a small difference."
            if lo > 0 and hi > lo and (hi - lo) / lo < 0.10
            else ""
        )
        out += doc.figure(
            img(data),
            f"{what} around the site, in {unit}, as the Global Solar Atlas maps it: the "
            f"long-term daily average of its {name} band.{spread}",
            _source(d, "solar"),
        )
    return out or None


def land_cover(doc: Doc, d: RunData) -> str | None:
    data = draw_land_cover(d)
    if data is None:
        return None
    out = doc.figure(
        img(data),
        "Land cover around the site, as ESA WorldCover maps it at 10 m; the dashed line is "
        "the study's outline.",
        _source(d, "land_cover"),
    )
    more, years = draw_land_use(d), land_use_years(d)
    if more is not None and years is not None:
        out += doc.figure(
            img(more),
            f"Land use in {years[0]} and {years[1]}, as Impact Observatory maps it at 10 m.",
            _source(d, "land_use"),
            wide=True,
        )
    return out


def people(doc: Doc, d: RunData) -> str | None:
    data = draw_people(d)
    if data is None:
        return None
    panels = people_panels(d)
    two = len(panels) > 1
    return doc.figure(
        img(data),
        "People per 100 m cell around the site"
        + (
            ", WorldPop beside GHSL on one scale; the two models place the same census "
            "counts differently."
            if two
            else ", as WorldPop models them."
        ),
        "; ".join(_source(d, p[0]) for p in panels),
        wide=two,
    )


def wind(doc: Doc, d: RunData) -> str | None:
    data = draw_wind(d)
    if data is None:
        return None
    return doc.figure(
        img(data),
        "Mean wind speed around the site, as the Global Wind Atlas maps it; the run reads "
        "the speed at the power house's plot and at each turbine's hub height.",
        _source(d, "wind"),
    )


def stop_label(v: float, stops: Sequence[Mapping[str, Any]]) -> str:
    """A key's value with as many decimals as its largest stop needs to tell the stops apart."""
    top = max((abs(float(st["value"])) for st in stops), default=0.0)
    digits = 0 if top >= 100 else 1 if top >= 10 else 2 if top >= 1 else 3
    return f"{v:,.{digits}f}"


def _svg(fig: Any) -> str:
    return figs.svg(fig)


def _bounds_of(geoms: Sequence[Any]) -> tuple[float, float, float, float]:
    import shapely

    u = shapely.union_all([g for g in geoms if g is not None and not g.is_empty])
    return figs.pad_bounds(tuple(u.bounds))  # type: ignore[arg-type]


# the district's grid lines as the report's district map draws them (`figs.location_map`)
GRID_KINDS = (
    ("hv", "C_RED", 1.6, "HV line"),
    ("mv", "C_DARK", 1.2, "MV line (mapped)"),
    ("mv_model", "C_LIGHT", 1.0, "MV line (gridfinder model)"),
)


def grid_lines(
    ax: Any, d: RunData, bounds: tuple[float, float, float, float]
) -> tuple[list[Any], list[Any]]:
    """The run's stored grid lines on a regional map, for orientation: the
    figure's handles and the on-screen map's layers, each kind with a line in the frame."""
    import shapely
    from matplotlib.collections import LineCollection

    from gisele.api import report_maps as maps

    frame = shapely.box(*bounds)
    handles: list[Any] = []
    layers: list[Any] = []
    for kind, colour, lw, label in GRID_KINDS:
        geoms = [g for g, k in d.grid if k == kind and g.intersects(frame)]
        if not geoms:
            continue
        c = getattr(figs, colour)
        ax.add_collection(LineCollection(figs._lines(geoms), colors=c, linewidths=lw, zorder=4))
        handles.append(figs.line_handle(c, label, lw))
        layers.append(maps.line(label, c, geoms, width=lw + 0.4))
    return handles, layers


def regional(doc: Doc, d: RunData) -> str | None:
    """The stored nearest town (`run_tiles.nearest_town`): its point, its distance and the
    straight line to the outline's edge, with the district's roads."""
    import shapely

    from gisele.api import report as rp
    from gisele.api import report_maps as maps

    town = (tiles(d) or {}).get("nearest_town")
    if not town:
        return None
    site = d.polygon()
    if not town.get("line"):
        return _in_town(doc, d, town)
    line = shapely.geometry.shape(town["line"])
    pt = line.coords[-1]
    far = shapely.Point(pt)
    if far.distance(site) < shapely.Point(line.coords[0]).distance(site):
        pt = line.coords[0]
    roads = list(d.district_roads or d.roads())
    bounds = _bounds_of([site, line])
    name = str(town.get("name") or "the nearest town")
    people_n = town.get("people")
    km = town.get("distance_km")
    label = f"{name}" + (f", {int(people_n):,} people" if isinstance(people_n, int | float) else "")
    attribution = rp.attribution("towns: DRE Atlas settlements")
    fig, ax = figs.base_map(bounds, site, roads, d.water)
    with closing(fig):
        grid_handles, grid_layers = grid_lines(ax, d, bounds)
        ax.plot(*line.xy, color=figs.C_DARK, lw=1.4, ls="--", zorder=7)
        ax.scatter([pt[0]], [pt[1]], s=40, marker="s", color=figs.C_DARK, zorder=8)
        right = pt[0] > (bounds[0] + bounds[2]) / 2
        ax.annotate(
            label,
            pt,
            xytext=(-6 if right else 6, -10),
            textcoords="offset points",
            ha="right" if right else "left",
            fontsize=7,
            zorder=9,
            bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.75, "pad": 1.0},
        )
        figs.furnish(ax, (bounds[1] + bounds[3]) / 2, attribution)
        figs.legend_below(
            ax,
            [
                figs.line_handle(
                    figs.C_DARK,
                    f"to the nearest town, {km} km" if km else "to the nearest town",
                    ls="--",
                ),
                figs.dot_handle(figs.C_DARK, "nearest town of 10,000 people or more", marker="s"),
                *grid_handles,
            ],
            ncol=2,
        )
        rule = str(town.get("rule") or "the nearest DRE Atlas settlement of 10,000 people or more")
        return doc.figure(
            _svg(fig),
            f"{name}, {rule}, lies {km} km from the outline's edge in a straight line"
            + (", with the mapped grid for orientation" if grid_handles else "")
            + ". Ports and airports are not stored for this run, so they are not drawn.",
            "DRE Atlas settlements, the run's stored nearest town (P)"
            + ("; grid lines: OpenStreetMap (P) and gridfinder (P)" if grid_handles else ""),
            map_spec=maps.spec(
                bounds,
                [
                    *rp.base_layers(site, roads, d.water),
                    *grid_layers,
                    maps.line("to the nearest town", figs.C_DARK, [line], dash=True),
                    maps.points(
                        "nearest town", figs.C_DARK, [(float(pt[0]), float(pt[1]))], [label]
                    ),
                ],
                attribution,
            ),
        )


def _in_town(doc: Doc, d: RunData, town: Mapping[str, Any]) -> str | None:
    """The site lies in a town of the rule's size itself: the site among the district's
    roads, 10 km around, and that said."""
    from gisele.api import report as rp
    from gisele.api import report_maps as maps

    if float(town.get("distance_km") or 0.0) > 0.0:
        return None
    site = d.polygon()
    roads = list(d.district_roads or d.roads())
    bounds = _frame(site, None, 3.0)
    attribution = rp.attribution("towns: DRE Atlas settlements")
    fig, ax = figs.base_map(bounds, site, roads, d.water)
    with closing(fig):
        grid_handles, grid_layers = grid_lines(ax, d, bounds)
        figs.furnish(ax, (bounds[1] + bounds[3]) / 2, attribution)
        if grid_handles:
            figs.legend_below(ax, grid_handles, ncol=3)
        name = str(town.get("name") or "a town")
        people_n = town.get("people")
        size = f", {int(people_n):,} people" if isinstance(people_n, int | float) else ""
        return doc.figure(
            _svg(fig),
            f"The site lies in {name}{size}, itself a DRE Atlas settlement of 10,000 people or "
            "more, shown here with the district's roads 3 km around"
            + (" and the mapped grid" if grid_handles else "")
            + ". Ports and airports are not stored for this run, so they are not drawn.",
            "DRE Atlas settlements, the run's stored nearest town (P)"
            + ("; grid lines: OpenStreetMap (P) and gridfinder (P)" if grid_handles else ""),
            map_spec=maps.spec(
                bounds, [*rp.base_layers(site, roads, d.water), *grid_layers], attribution
            ),
        )


def draw_population_pair(d: RunData) -> bytes | None:
    """WorldPop's people per 100 m cell on the site's own frame, the pair's first map."""
    if entry(d, "population") is None:
        return None
    unit = str((entry(d, "population") or {}).get("unit") or "people per cell")
    return keep_or_draw(
        d,
        "population-pair",
        lambda: raster_map(
            d,
            [("population", None, "WorldPop")],
            None,
            f"People ({unit})",
            _attribution(d, "population"),
        ),
        map_inputs(d, [("population", None)]),
    )


def population_pair(doc: Doc, d: RunData) -> str | None:
    data = draw_population_pair(d)
    if data is None:
        return None
    return doc.figure(
        img(data),
        "Where the people are: WorldPop's people per 100 m cell over the site, on the same "
        "frame as the demand map beside it.",
        _source(d, "population"),
    )


def _bundle(d: RunData) -> str:
    params = d.run.get("params") if isinstance(d.run, Mapping) else None
    bundles = (params or {}).get("bundles") if isinstance(params, Mapping) else None
    names = tuple(bundles or ("central",))
    return "central" if "central" in names else str(names[0])


def demand_squares(d: RunData) -> dict[str, Any] | None:
    """Block 4's demand surface for year 1 of the run's bundle, as its route serves it: in a
    distributed copy, or in the release, the squares its rule holds back show no figure."""
    from gisele.api import demand_breakdown as db

    basis_raw, summary_raw = d.file("block4", db.SURFACE_FILE), d.file("block4", db.SUMMARY_FILE)
    if not basis_raw or not summary_raw:
        return None
    summary = json.loads(summary_raw)
    if summary.get("status") != "available":
        return None
    bundle = _bundle(d)
    if bundle not in summary.get("bundles", {}):
        bundle = next(iter(summary.get("bundles") or {}), "")
    if not bundle:
        return None
    try:
        out: dict[str, Any] = db.surface(
            json.loads(basis_raw),
            summary,
            bundle,
            1,
            protect=protect(d),
        )
    except LookupError:
        return None
    return out


def held_back(fc: Mapping[str, Any]) -> str:
    """The surface's own rule for the squares it holds back, as its route serves it, else
    `household_types.K_MIN`'s: a square is held back to protect its neighbours too, so the reason is
    never only "fewer than 3 homes"."""
    from gisele.api.household_types import K_MIN

    rule = str(fc.get("rule") or "")
    return rule or (
        f"A square with fewer than {K_MIN} homes (or, with none, fewer than {K_MIN} "
        f"customers) shows no figures, and if those squares together hold fewer than {K_MIN}, "
        "the smallest other squares show none either."
    )


def demand_pair(doc: Doc, d: RunData) -> str | None:
    import matplotlib as mpl
    import shapely
    from matplotlib.collections import PolyCollection

    from gisele.api import report as rp
    from gisele.api import report_maps as maps

    fc = demand_squares(d)
    if not fc or not fc.get("features"):
        return None
    site = d.polygon()
    bounds = _frame(site, None, None)
    shown, hidden, values = [], [], []
    for f in fc["features"]:
        g = shapely.geometry.shape(f["geometry"])
        p = f.get("properties") or {}
        if p.get("few_buildings") or p.get("total_kwh") is None:
            hidden.append(g)
        else:
            shown.append(g)
            values.append(float(p["total_kwh"]))
    roads = list(d.roads())
    attribution = rp.attribution("demand: the run's block 4 surface")
    fig, ax = figs.base_map(bounds, site, roads, d.water)
    with closing(fig):
        cmap = mpl.colormaps["YlOrRd"]
        # the tiles' span, the 2nd to 98th percentile, so one large square does not wash out
        # the rest; a square above it takes the ramp's top colour
        lo, hi = _span([np.array(values)]) if values else (0.0, 1.0)
        norm = mpl.colors.Normalize(min(lo, 0.0), hi, clip=True)
        if shown:
            ax.add_collection(
                PolyCollection(
                    figs._polys(shown),
                    facecolor=[cmap(norm(v)) for v in values],
                    edgecolor="none",
                    alpha=0.85,
                    zorder=3,
                )
            )
        if hidden:
            ax.add_collection(
                PolyCollection(
                    figs._polys(hidden),
                    facecolor="#d9d9d9",
                    edgecolor="#9a9a9a",
                    hatch="///",
                    linewidths=0.3,
                    zorder=3,
                )
            )
        figs.furnish(ax, (bounds[1] + bounds[3]) / 2, attribution)
        sm = mpl.cm.ScalarMappable(norm=norm, cmap=cmap)
        cb = fig.colorbar(sm, ax=ax, orientation="horizontal", fraction=0.05, pad=0.04, aspect=40)
        cb.set_label(
            f"Electricity demand in year 1 ({fc.get('unit', 'kWh/year per square')})", fontsize=7
        )
        cb.ax.tick_params(labelsize=6.5)
        if hidden:
            figs.legend_below(
                ax,
                [figs.patch("#d9d9d9", "no figure shown", hatch="///")],
                ncol=1,
            )
        hex_ = [mpl.colors.to_hex(cmap(norm(v))) for v in values]
        tips = [f"{v:,.0f} kWh in year 1" for v in values]
        return doc.figure(
            _svg(fig),
            "Where the electricity demand is: the run's demand in year 1 on the same 100 m "
            "squares, all classes together"
            + (f". Hatched squares show no figure. {held_back(fc)}" if hidden else "."),
            "Block 4, the run's demand surface (M)",
            map_spec=maps.spec(
                bounds,
                [
                    *rp.base_layers(site, roads, d.water),
                    maps.fill("demand, year 1", figs.C_ORANGE, shown, tips, colors=hex_),
                    maps.fill(
                        "no figure shown",
                        "#d9d9d9",
                        hidden,
                        ["no figure shown"] * len(hidden),
                    ),
                ],
                attribution,
            ),
        )


# share-alike sources whose whole attribution goes with every figure drawn from them: MapSPAM 2020's
# crop tonnages, IFPRI's "bears no responsibility" sentence included (as
# `packages/web/src/content/licences.ts` carries it)
WHOLE_ATTRIBUTION = ("mapspam-2020",)


def licence_words(spdx: Any) -> str:
    """A licence's SPDX id as a reader writes it: "CC-BY-SA-4.0" as "CC BY-SA 4.0"."""
    text = str(spdx or "")
    m = re.fullmatch(r"CC-(BY(?:-[A-Z]{2})*)-(\d\.\d)", text)
    return f"CC {m.group(1)} {m.group(2)}" if m else text


def source_credit(src: Mapping[str, Any]) -> str:
    """A tile layer's source as a map's credit: its attribution's first sentence, or the whole
    of it with its licence written out where the licence asks for it (MapSPAM, share-alike)."""
    ds = src.get("dataset") or {}
    words = str(src.get("attribution") or "")
    if str(ds.get("id") or "") in WHOLE_ATTRIBUTION:
        return f"{words.rstrip()} Licence: {licence_words(src.get('licence'))}, shared alike."
    return first_sentence(words)


def feedstock(doc: Doc, d: RunData) -> str | None:
    """MapSPAM's cereals and GLW4's cattle as the run's tiles part stores them: each 5
    arc-minute cell in its own colour, with the reach the reading used."""
    import matplotlib.pyplot as plt
    import shapely
    from matplotlib.collections import PolyCollection

    from gisele.api import report_maps as maps

    layers = [
        lyr
        for lyr in (tiles(d) or {}).get("layers") or []
        if str(lyr.get("id", "")).startswith("feedstock-")
    ]
    if not layers:
        return None
    site = d.polygon()
    disk = layers[0].get("disk") or {}
    disk_g = shapely.geometry.shape(disk["geometry"]) if disk.get("geometry") else None
    cells_all = []
    for lyr in layers:
        for f in (lyr.get("data") or {}).get("features") or []:
            cells_all.append(shapely.geometry.shape(f["geometry"]))
    bounds = _bounds_of([site, *([disk_g] if disk_g else []), *cells_all])
    fig, axes = plt.subplots(1, len(layers), figsize=(3.4 * len(layers) + 0.4, 4.0), squeeze=False)
    with closing(fig):
        specs = []
        sources = []
        for ax, lyr in zip(list(axes[0]), layers, strict=True):
            feats = (lyr.get("data") or {}).get("features") or []
            geoms = [shapely.geometry.shape(f["geometry"]) for f in feats]
            cols = [str((f.get("properties") or {}).get("colour") or "#cccccc") for f in feats]
            vals = [(f.get("properties") or {}).get("value") for f in feats]
            ax.set_facecolor("#fbfaf7")
            ax.add_collection(
                PolyCollection(
                    figs._polys(geoms),
                    facecolor=cols,
                    edgecolor="#ffffff",
                    linewidths=0.4,
                    alpha=0.9,
                    zorder=1,
                )
            )
            if disk_g is not None:
                ax.add_collection(
                    PolyCollection(
                        figs._polys([disk_g]),
                        facecolor="none",
                        edgecolor=figs.C_DARK,
                        linewidths=1.0,
                        zorder=5,
                    )
                )
            ax.add_collection(
                PolyCollection(
                    figs._polys([site]),
                    facecolor="none",
                    edgecolor=figs.INK,
                    linewidths=1.3,
                    linestyle="--",
                    zorder=6,
                )
            )
            ax.set_xlim(bounds[0], bounds[2])
            ax.set_ylim(bounds[1], bounds[3])
            figs.furnish(ax, (bounds[1] + bounds[3]) / 2, "")
            legend = lyr.get("legend") or {}
            ax.set_title(str(lyr.get("title") or ""), fontsize=7.5)
            stops = legend.get("stops") or []
            if stops:
                handles = [
                    figs.patch(str(st["colour"]), stop_label(float(st["value"]), stops))
                    for st in stops
                ]
                ax.legend(
                    handles=handles,
                    title=str(legend.get("unit") or ""),
                    title_fontsize=6,
                    fontsize=6,
                    loc="upper center",
                    bbox_to_anchor=(0.5, -0.02),
                    ncol=min(5, len(handles)),
                    frameon=False,
                )
            src = lyr.get("source") or {}
            ds = src.get("dataset") or {}
            sources.append(
                f"{ds.get('id', '')} {ds.get('version', '')}; {licence_words(src.get('licence'))}"
            )
            tips = [
                f"{v:,.1f} {legend.get('unit', '')}" if isinstance(v, int | float) else ""
                for v in vals
            ]
            specs.append(
                maps.fill(
                    str(lyr.get("title") or ""),
                    cols[0] if cols else "#cccccc",
                    geoms,
                    tips,
                    colors=cols,
                )
            )
        attribution = "; ".join(source_credit(lyr.get("source") or {}) for lyr in layers)
        credit(fig, attribution)
        note = str(disk.get("rule") or "the run's biomass reach")
        return doc.figure(
            _svg(fig),
            f"The feedstock around the site as the sources report it, each 5 arc-minute cell "
            f"in its own colour; the solid circle is the reach the reading used ({note}). The "
            "reading's residue ratios and conversion are placeholders (D), shown with its figures.",
            "; ".join(sources) + " (P)",
            wide=len(layers) > 1,
            map_spec=maps.spec(
                bounds,
                [
                    *specs,
                    maps.line(
                        "the reading's reach", figs.C_DARK, [disk_g] if disk_g is not None else []
                    ),
                    maps.line("study polygon", figs.INK, [site], dash=True),
                ],
                attribution,
            ),
        )


# the report's cache flag a row that reads the wealth index sets when it draws, so the report's own
# credit note (`report.rwi_note`) follows what it shows: M07, P01, C27 and T26 read the index
# whatever block 3's source is
RWI_DRAWN = "lm:rwi_drawn"


def credits_index(fn: Callable[[Doc, RunData], str | None]) -> Callable[[Doc, RunData], str | None]:
    """A row that reads the wealth index: once it draws, the report carries the credit."""

    @functools.wraps(fn)
    def drawn(doc: Doc, d: RunData) -> str | None:
        out = fn(doc, d)
        if out:
            d.cache[RWI_DRAWN] = True
        return out

    return drawn


def index_source(row: Mapping[str, Any]) -> str:
    """A rank row's source line with the credit in it, whatever words it was served with."""
    from gisele.api import rwi_credit

    words = rwi_credit.credited(str(row.get("source") or "the settlement atlas"))
    if rwi_credit.CREDIT not in words:
        words = f"{words}; {rwi_credit.CREDIT}"
    return f"{words} (P)"


@credits_index
def wealth_cells(doc: Doc, d: RunData) -> str | None:
    """The relative wealth index's 2.4 km cells as the run's tiles part stores them, each
    in its stored colour, around the study outline."""
    import shapely
    from matplotlib.collections import PolyCollection

    from gisele.api import report as rp
    from gisele.api import report_maps as maps
    from gisele.api import rwi_credit

    lyr = next(
        (x for x in (tiles(d) or {}).get("layers") or [] if x.get("id") == "wealth-cells"),
        None,
    )
    feats = ((lyr or {}).get("data") or {}).get("features") or []
    if not feats:
        return None
    geoms = [shapely.geometry.shape(f["geometry"]) for f in feats]
    props = [f.get("properties") or {} for f in feats]
    cols = [str(p.get("colour") or "#cccccc") for p in props]
    vals = [float(p["rwi"]) for p in props if isinstance(p.get("rwi"), int | float)]
    site = d.polygon()
    bounds = _bounds_of([site, *geoms])
    roads = list(d.district_roads or d.roads())
    attribution = rp.attribution(rwi_credit.CREDIT)
    fig, ax = figs.base_map(bounds, None, roads, d.water)
    with closing(fig):
        ax.add_collection(
            PolyCollection(
                figs._polys(geoms),
                facecolor=cols,
                edgecolor="#ffffff",
                linewidths=0.4,
                alpha=0.85,
                zorder=2,
            )
        )
        ax.add_collection(
            PolyCollection(
                figs._polys([site]),
                facecolor="none",
                edgecolor=figs.INK,
                linewidths=1.3,
                linestyle="--",
                zorder=6,
            )
        )
        figs.furnish(ax, (bounds[1] + bounds[3]) / 2, "")
        stops = ((lyr or {}).get("legend") or {}).get("stops") or []
        handles = [
            figs.patch(
                str(st["colour"]),
                f"{float(st['value']):+.2f}".replace("+0.00", "0")
                + (" poorer" if i == 0 else " wealthier" if i == len(stops) - 1 else ""),
            )
            for i, st in enumerate(stops)
        ]
        figs.legend_below(
            ax, [figs.line_handle(figs.INK, "study outline", ls="--"), *handles], ncol=6
        )
        credit(fig, attribution, under=ax.get_legend())
        # the on-screen map groups the cells by their stored colour, each group's tip its range
        groups: dict[str, list[int]] = {}
        for i, c in enumerate(cols):
            groups.setdefault(c, []).append(i)
        layers = [*rp.base_layers(site, roads, d.water)]
        for c, ix in groups.items():
            vs = [
                float(props[i]["rwi"]) for i in ix if isinstance(props[i].get("rwi"), int | float)
            ]
            tip = f"index {min(vs):.2f} to {max(vs):.2f}" if vs else "no index"
            layers.append(
                maps.fill(f"wealth cells, {tip}", c, [geoms[i] for i in ix], [tip] * len(ix))
            )
        span = f", from {min(vals):.2f} to {max(vals):.2f} here," if vals else ""
        return doc.figure(
            _svg(fig),
            f"The relative wealth index's {len(geoms)} cells of 2.4 km around the site{span} "
            "on the index's usual range of -1.5 (poorer) to 1.5 (wealthier). A cell is far "
            "coarser than a household: it describes the area, not a home.",
            "Relative Wealth Index, 2.4 km cells, as the run's tiles store them (P)",
            map_spec=maps.spec(bounds, layers, attribution),
        )


# the field plan's section colours, light so the labels read on them
SECTION_COLOURS = ("#cfe3f3", "#f6dcc0", "#d6ecd2", "#eadcf0", "#f3efc4", "#d9e1e8")


def sample_sections(doc: Doc, d: RunData) -> str | None:
    """v8's P13: block 2's survey sections, each with the households the field plan samples in it.
    No home is drawn, and a section of fewer than 3 households shows no count."""
    import shapely
    from matplotlib.collections import PolyCollection

    from gisele.api import report as rp
    from gisele.api import report_maps as maps
    from gisele.api.household_types import K_MIN

    feats = (d.layer("block2", "sections") or {}).get("features") or []
    samples = {
        int(s["section"]): s
        for s in (d.fieldplan or {}).get("samples") or []
        if isinstance(s.get("section"), int)
    }
    if not feats or not samples:
        return None
    site = d.polygon()
    shapes, labels, marks, cols = [], [], [], []
    for i, f in enumerate(feats):
        sec = (f.get("properties") or {}).get("section")
        if not isinstance(sec, int) or sec not in samples:
            continue
        s = samples[sec]
        shapes.append(shapely.geometry.shape(f["geometry"]))
        homes, n = s.get("households"), s.get("sample")
        few = not isinstance(homes, int | float) or homes < K_MIN
        labels.append(
            f"section {sec + 1}: fewer than {K_MIN} households, no figure shown"
            if few
            else f"section {sec + 1}: {int(n)} of {int(homes):,} households sampled"
        )
        marks.append(f"S{sec + 1}\nno figure" if few else f"S{sec + 1}\n{int(n)} of {int(homes):,}")
        cols.append(SECTION_COLOURS[i % len(SECTION_COLOURS)])
    if not shapes:
        return None
    bounds = _bounds_of([site, *shapes])
    roads = list(d.roads())
    attribution = rp.attribution("survey sections: this run")
    fig, ax = figs.base_map(bounds, site, roads, d.water)
    with closing(fig):
        ax.add_collection(
            PolyCollection(
                figs._polys(shapes), facecolor=cols, edgecolor="#666666", linewidths=0.6, zorder=3
            )
        )
        for g, mark in zip(shapes, marks, strict=True):
            p = g.representative_point()
            ax.annotate(
                mark,
                (p.x, p.y),
                ha="center",
                va="center",
                fontsize=6,
                zorder=9,
                bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.7, "pad": 0.8},
            )
        figs.furnish(ax, (bounds[1] + bounds[3]) / 2, attribution)
        shown = [s for s in samples.values() if isinstance(s.get("households"), int | float)]
        total = sum(int(s.get("sample") or 0) for s in shown if s["households"] >= K_MIN)
        homes = sum(int(s["households"]) for s in shown if s["households"] >= K_MIN)
        rule = str(next(iter(samples.values())).get("rule") or "").split(" against ")[0]
        return doc.figure(
            _svg(fig),
            f"The survey's {len(shapes)} sections, each labelled with the households the field "
            f"plan samples in it: {total:,} of {homes:,} in all"
            + (f", {rule} in each section" if rule else "")
            + ". No home is drawn: the plan picks them in the field.",
            "Block 2's survey sections and the field plan's sample (D)",
            map_spec=maps.spec(
                bounds,
                [
                    *rp.base_layers(site, roads, d.water),
                    *[
                        maps.fill(lab, c, [g], [lab])
                        for g, lab, c in zip(shapes, labels, cols, strict=True)
                    ],
                ],
                attribution,
            ),
        )


# the page's national map ramp (`packages/web/src/rwiMap.ts`), so the two read alike
RWI_STOPS = ("#440154", "#3b528b", "#21918c", "#5ec962", "#fde725")
RWI_SPAN = (-1.5, 1.5)


def draw_national_wealth(d: RunData, nat: Mapping[str, Any]) -> bytes | None:
    """The country's atlas settlements as dots coloured by their index, poorest first so the
    wealthiest show on top, the country's border and the site ringed. Kept once a run for
    the table's version, so a new table draws it again."""
    import matplotlib.pyplot as plt
    import shapely
    from matplotlib.colors import LinearSegmentedColormap

    from gisele.api import rwi_credit

    lon = np.asarray(nat.get("lon") or [], dtype=float)
    lat = np.asarray(nat.get("lat") or [], dtype=float)
    rwi = np.asarray(nat.get("rwi") or [], dtype=float)
    if not lon.size or lon.size != lat.size or lon.size != rwi.size:
        return None
    version = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(nat.get("reference_version") or "v"))

    def draw() -> bytes | None:
        fig, ax = plt.subplots(figsize=(5.4, 5.4))
        with closing(fig):
            ax.set_facecolor("#fbfaf7")
            border = d.border
            if border is not None and not border.is_empty:
                for part in getattr(border, "geoms", [border]):
                    ax.plot(*part.exterior.xy, color="#8a8a8a", lw=0.6, zorder=1)
            cmap = LinearSegmentedColormap.from_list("rwi", list(RWI_STOPS))
            dots = ax.scatter(
                lon,
                lat,
                c=rwi,
                cmap=cmap,
                vmin=RWI_SPAN[0],
                vmax=RWI_SPAN[1],
                s=1.4,
                linewidths=0,
                rasterized=True,
                zorder=2,
            )
            c = shapely.geometry.shape(d.site["geom"]).centroid
            ax.scatter([c.x], [c.y], s=120, facecolors="none", edgecolors="white", lw=3.0, zorder=4)
            ax.scatter(
                [c.x], [c.y], s=120, facecolors="none", edgecolors=figs.INK, lw=1.4, zorder=5
            )
            mid = float(np.nanmedian(lat))
            ax.set_aspect(1.0 / math.cos(math.radians(mid)))
            ax.set_xticks([])
            ax.set_yticks([])
            for side in ax.spines.values():
                side.set_visible(False)
            bar = fig.colorbar(dots, ax=ax, orientation="horizontal", fraction=0.04, pad=0.03)
            bar.set_label("Relative wealth index: poorer, left, to wealthier, right", fontsize=7)
            bar.ax.tick_params(labelsize=6)
            # under the bar's own label, so the credit never runs over its ticks or words
            credit(fig, f"{nat.get('source') or ''}; {rwi_credit.CREDIT}", under=bar.ax.xaxis.label)
            return png_bytes(fig)

    return keep_or_draw(d, "national-wealth", draw, [f"rwi-table:{version}"])


@credits_index
def national_wealth(doc: Doc, d: RunData) -> str | None:
    """v8's P01: the country's atlas settlements by their relative wealth index, from the table the
    ranks read."""
    nat = d.national_rwi() if d.national_rwi is not None else None
    if not nat or nat.get("status") != "computed":
        return None
    data = draw_national_wealth(d, nat)
    if data is None:
        return None
    from gisele.api.find_sites import COUNTRY_NAMES

    card = d.site.get("site_card") or {}
    iso3 = str(nat.get("iso3") or "")
    # the site card may carry the code itself as its country, so the name comes first
    stored = str((card.get("country") or {}).get("value") or "")
    country = COUNTRY_NAMES.get(iso3) or COUNTRY_NAMES.get(stored) or stored or "the country"
    left = int(nat.get("left_out") or 0)
    return doc.figure(
        img(data),
        f"Relative wealth across {country}: {int(nat.get('count') or 0):,} atlas settlements, "
        "each a dot at its own point, poorer in purple and wealthier in yellow, the site "
        "ringed."
        + placed_words(d)
        + (
            f" {left:,} settlement{'s' if left != 1 else ''} without an index "
            f"{'are' if left != 1 else 'is'} not drawn."
            if left
            else ""
        ),
        f"{nat.get('source') or 'the settlement atlas'} (P)",
    )


def placed_words(d: RunData) -> str:
    """What the national map says of the site's ranks: that they follow only where the wealth annex
    draws them (C27 and T26, from `RunData.ranks`); where no atlas settlement holds the site, why it
    is not ranked, in Wealth's words; and nothing before the report reads the ranks, so the caption
    never promises an annex that is not there."""
    if wealth_levels(d) is not None:
        return (
            " The site's ranks in its locality, district, province and country follow in "
            "the wealth annex."
        )
    if (getattr(d, "ranks", None) or {}).get("status") == "no_settlement":
        return (
            " The site holds no settlement of the settlement atlas, so it is not placed among them."
        )
    return ""


LEVEL_WORDS = {
    "admin3": "locality",
    "admin2": "district",
    "admin1": "province",
    "country": "country",
}


def wealth_levels(d: RunData) -> tuple[Mapping[str, Any], list[Mapping[str, Any]]] | None:
    """The site's relative wealth index row of `/ranks` and its four reference sets, as the report's
    run data carries them (`RunData.ranks`), or None before it."""
    ranks = getattr(d, "ranks", None) or {}
    row = (ranks.get("indicators") or {}).get("rwi") or {}
    levels = [lv for lv in row.get("levels") or [] if lv.get("bins")]
    return (row, levels) if levels and isinstance(row.get("value"), int | float) else None


@credits_index
def wealth_histograms(doc: Doc, d: RunData) -> str | None:
    """v8's C27: the four reference sets' histograms of the index, the site's bar dark, as
    Wealth's rank block draws them; bar heights follow the square root of the count, so a
    small group still shows."""
    import matplotlib.pyplot as plt

    from gisele.api import rwi_credit

    got = wealth_levels(d)
    if got is None:
        return None
    row, levels = got
    name = str(((getattr(d, "ranks", None) or {}).get("settlement") or {}).get("name") or "")
    fig, axes = plt.subplots(len(levels), 1, figsize=(6.6, 1.35 * len(levels) + 0.5))
    with closing(fig):
        axes = np.atleast_1d(axes)
        for ax, lv in zip(axes, levels, strict=True):
            bins = lv["bins"]
            counts = np.array([float(b.get("count") or 0) for b in bins])
            site = lv.get("site_bin")
            cols = ["#e0a000" if i == site else "#b5aca0" for i in range(len(bins))]
            x = np.arange(len(bins))
            ax.bar(x, np.sqrt(counts), color=cols, width=0.92)
            for i, n in enumerate(counts):
                ax.text(i, math.sqrt(n), f"{int(n):,}", ha="center", va="bottom", fontsize=5.5)
            ax.set_xticks([0, len(bins) - 1])
            ax.set_xticklabels([f"{bins[0]['from']:g}", f"{bins[-1]['to']:g}"], fontsize=6)
            ax.set_yticks([])
            for side in ("top", "right", "left"):
                ax.spines[side].set_visible(False)
            ax.set_title(str(lv.get("words") or lv.get("set") or ""), fontsize=7, loc="left")
        fig.tight_layout()
        fig.subplots_adjust(bottom=0.08)
        credit(fig, rwi_credit.CREDIT)
        return doc.figure(
            img(png_bytes(fig)),
            f"{name or 'The site'}'s relative wealth index, {float(row['value']):.2f}, among the "
            "atlas settlements of its locality, district, province and country: each chart counts "
            "the settlements by their index, poorer on the left, and the dark bar is the site's.",
            index_source(row),
        )


@credits_index
def wealth_table(doc: Doc, d: RunData) -> str | None:
    """v8's T26: the site's place in each reference set, the area named in every row."""
    got = wealth_levels(d)
    if got is None:
        return None
    row, levels = got
    rows = [
        [
            LEVEL_WORDS.get(str(lv.get("level")), str(lv.get("level"))),
            str(lv.get("set") or ""),
            f"{int(lv.get('n') or 0):,}",
            str(lv.get("words") or ""),
        ]
        for lv in levels
    ]
    return doc.table(
        ["Level", "Reference set", "Settlements", "Where the site sits"],
        rows,
        "Where the site's relative wealth index sits in each reference set; each row names its "
        "area, so no rank stands without its set.",
        index_source(row),
    )


def _tree_loss(d: RunData) -> str:
    raw = _json(d, "land_change.json") or {}
    tl = raw.get("tree_loss") or {}
    if not tl.get("available"):
        return ""
    poly, ring = tl.get("polygon") or {}, tl.get("ring") or {}
    years = sorted((poly.get("loss_ha") or ring.get("loss_ha") or {}).keys())
    if not years:
        return ""
    ring_m = raw.get("ring_m")
    ring_txt = (
        f"its {float(ring_m) / 1000:g} km ring" if isinstance(ring_m, int | float) else "its ring"
    )
    return (
        f" Hansen's tree cover loss, {years[0]} to {years[-1]}, at {poly.get('canopy_pct', 30):g}% "
        f"canopy: {float(poly.get('loss_total_ha') or 0):,.1f} ha within the site and "
        f"{float(ring.get('loss_total_ha') or 0):,.1f} ha in {ring_txt}; it is stored as totals, "
        "not as a map, so it is not drawn."
    )


def draw_risk(d: RunData) -> bytes | None:
    """Impact Observatory's land use in its last year, the cells whose class changed since its
    first year marked, under the designed network."""
    import matplotlib.pyplot as plt

    years = land_use_years(d)
    if years is None:
        return None
    first, last = years
    network = [g for g, _ in d.network()]

    def draw() -> bytes | None:
        from gisele.api import report_cache as kept

        site = d.polygon()
        x0, y0, x1, y1 = _bounds_of([site, *network])
        lat = (y0 + y1) / 2
        pad = 1.0 / 111.0
        bounds = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
        a = band(d, "land_use", first, frame=bounds)
        b = band(d, "land_use", last, frame=bounds)
        if a is None or b is None:
            kept.note_hole("map band land_use: not read")
            return None
        ga, gb = to_lonlat(a), to_lonlat(b)
        rgba, present = _classes_rgba("land_use", gb)
        rgba[..., 3] = np.where(gb.ok, 89, 0).astype(np.uint8)  # 0.35 as a byte
        changed = (
            ga.ok & gb.ok & (ga.data != gb.data)
            if ga.data.shape == gb.data.shape
            else np.zeros_like(gb.ok)
        )
        rgba[changed] = [166, 54, 3, 230]
        fig, ax = plt.subplots(figsize=(6.6, 4.6))
        with closing(fig):
            return _risk_panel(d, fig, ax, rgba, gb, bounds, network, present, first, last, lat)

    return keep_or_draw(
        d,
        f"risk-{d.lens}",
        draw,
        [
            *map_inputs(d, [("land_use", first), ("land_use", last)]),
            step_input(d, f"block7@{d.lens}", "block7"),
        ],
    )


def _risk_panel(
    d: RunData,
    fig: Any,
    ax: Any,
    rgba: np.ndarray,
    gb: Grid,
    bounds: tuple[float, float, float, float],
    network: Sequence[Any],
    present: Sequence[tuple[int, str]],
    first: str,
    last: str,
    lat: float,
) -> bytes:
    from matplotlib.collections import LineCollection

    site = d.polygon()
    roads = list(d.roads())
    _panel(ax, rgba, gb, bounds, site, roads, d.water)
    if network:
        ax.add_collection(
            LineCollection(figs._lines(network), colors=figs.C_DARK, linewidths=1.6, zorder=7)
        )
    figs.furnish(ax, lat, "")
    classes = _classes(d, "land_use")
    handles = [figs.patch("#a63603", f"class changed, {first} to {last}")]
    handles += [figs.line_handle(figs.C_DARK, "designed network", lw=1.6)]
    handles += [figs.patch(c + "59", classes.get(str(k), str(k))) for k, c in present]
    key = fig.legend(
        handles=handles,
        loc="upper center",
        ncol=3,
        fontsize=6.5,
        frameon=False,
        bbox_to_anchor=(0.5, 0.04),
    )
    credit(fig, _attribution(d, "land_use"), under=key)
    return png_bytes(fig)


# WorldCover's tree cover class (its product user manual)
TREE_CLASS = 10


def tree_km(g: Grid, network: Sequence[Any]) -> tuple[float, float]:
    """The designed network's length in km, and how much of it crosses WorldCover's tree
    cover: each line read every 10 m against the stored band's cell under it."""
    w, e, s, n = g.extent
    rows, cols = g.data.shape
    total = inside_trees = 0.0
    for line in network:
        for part in getattr(line, "geoms", [line]):
            if part.geom_type != "LineString" or part.length == 0:
                continue
            lat = part.centroid.y
            k = math.cos(math.radians(lat))
            xy = np.asarray(part.coords)
            metres = float(
                np.sum(np.hypot(np.diff(xy[:, 0]) * 111_320 * k, np.diff(xy[:, 1]) * 110_570))
            )
            steps = max(1, int(metres // 10))
            mids = [part.interpolate((i + 0.5) / steps, normalized=True) for i in range(steps)]
            px = np.array([m.x for m in mids])
            py = np.array([m.y for m in mids])
            c = ((px - w) / (e - w) * cols).astype(int)
            r = ((n - py) / (n - s) * rows).astype(int)
            on = (c >= 0) & (c < cols) & (r >= 0) & (r < rows)
            hit = np.zeros(len(mids), dtype=bool)
            hit[on] = g.ok[r[on], c[on]] & (g.data[r[on], c[on]] == TREE_CLASS)
            total += metres
            inside_trees += metres * float(hit.mean())
    return total / 1000.0, inside_trees / 1000.0


def draw_trees(d: RunData) -> tuple[bytes | None, dict[str, Any]]:
    """v8's P08: WorldCover's tree cover under the designed network, the rest of the land
    cover faint, with the line's length in tree cover kept beside it."""
    import matplotlib.pyplot as plt

    network = [g for g, _ in d.network()]
    if entry(d, "land_cover") is None or not network:
        return None, {}

    def draw() -> tuple[bytes | None, dict[str, Any] | None]:
        from gisele.api import report_cache as kept

        site = d.polygon()
        bounds = tree_frame(d, network)
        b = band(d, "land_cover", frame=bounds)
        if b is None:
            kept.note_hole("map band land_cover: not read")
            return None, None
        g = to_lonlat(b)
        total, in_trees = tree_km(g, network)
        y0, y1 = bounds[1], bounds[3]
        rgba, _ = _classes_rgba("land_cover", g)
        trees = g.ok & (g.data == TREE_CLASS)
        rgba[..., 3] = np.where(g.ok, 31, 0).astype(np.uint8)  # 0.12 as a byte
        rgba[trees] = [0, 100, 0, ALPHA]
        fig, ax = plt.subplots(figsize=(6.6, 4.6))
        with closing(fig):
            png = _trees_panel(d, fig, ax, rgba, g, bounds, site, network, (y0 + y1) / 2)
        return png, {"total_km": round(total, 3), "tree_km": round(in_trees, 3)}

    return keep_or_draw_with(
        d,
        f"trees-{d.lens}",
        draw,
        [*map_inputs(d, [("land_cover", None)]), step_input(d, f"block7@{d.lens}", "block7")],
    )


def tree_frame(d: RunData, network: Sequence[Any]) -> tuple[float, float, float, float]:
    """The trees map's frame: the outline and the network, half a kilometre around."""
    x0, y0, x1, y1 = _bounds_of([d.polygon(), *network])
    pad = 0.5 / 111.0
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def _trees_panel(
    d: RunData,
    fig: Any,
    ax: Any,
    rgba: np.ndarray,
    g: Grid,
    bounds: tuple[float, float, float, float],
    site: Any,
    network: Sequence[Any],
    lat: float,
) -> bytes:
    from matplotlib.collections import LineCollection

    _panel(ax, rgba, g, bounds, site, list(d.roads()), d.water)
    ax.add_collection(
        LineCollection(figs._lines(network), colors=figs.C_RED, linewidths=1.6, zorder=7)
    )
    figs.furnish(ax, lat, "")
    key = fig.legend(
        handles=[
            figs.patch("#006400", "tree cover (WorldCover)"),
            figs.line_handle(figs.C_RED, "designed network", lw=1.6),
            figs.patch("#bbbbbb", "other land cover, faint"),
        ],
        loc="upper center",
        ncol=3,
        fontsize=6.5,
        frameon=False,
        bbox_to_anchor=(0.5, 0.04),
    )
    credit(fig, _attribution(d, "land_cover"), under=key)
    return png_bytes(fig)


def trees(doc: Doc, d: RunData) -> str | None:
    """v8's P08, with the length of line that crosses tree cover."""
    data, figures = draw_trees(d)
    if data is None:
        return None
    # the kilometres the drawing read from its own band, kept beside the map: a kept build reads no
    # band
    km = (
        (float(figures["total_km"]), float(figures["tree_km"]))
        if "total_km" in figures and "tree_km" in figures
        else None
    )
    share = ""
    if km and km[0] > 0:
        share = (
            f" {km[1]:,.1f} km of the network's {km[0]:,.1f} km crosses tree cover, a line a "
            "field walk checks for clearance."
            if km[1] >= 0.05
            else f" None of the network's {km[0]:,.1f} km crosses mapped tree cover."
        )
    return doc.figure(
        img(data),
        "WorldCover's tree cover at 10 m under the designed network, the other classes faint."
        + share
        + " Flood, drought and cyclone layers are not stored for this run, so they are not "
        "drawn.",
        _source(d, "land_cover") + "; the run's designed network (D)",
    )


def risk(doc: Doc, d: RunData) -> str | None:
    data = draw_risk(d)
    years = land_use_years(d)
    if data is None or years is None:
        return None
    return doc.figure(
        img(data),
        f"Where the land has changed near the designed network: Impact Observatory's land use "
        f"in {years[1]}, each 10 m cell whose class changed since {years[0]} in dark red."
        + _tree_loss(d)
        + " Flood, drought and cyclone layers are not stored for this run, so they are not drawn.",
        _source(d, "land_use"),
    )


# the stored sizes a plan labels, in the order they read, with their words and units
PLAN_SIZES = (
    ("pv_kwp", "PV array", "kWp"),
    ("pv_inverter_kw", "PV inverters", "kW"),
    ("battery_kwh_usable", "battery, usable", "kWh"),
    ("battery_inverter_kw", "battery inverter", "kW"),
    ("genset_kw", "diesel genset", "kW"),
    ("wind_kw", "wind", "kW"),
    ("gasifier_kw", "biomass gasifier", "kW"),
    ("biogas_kw", "biogas genset", "kW"),
)


def plan_sizes(d: RunData) -> list[str]:
    """The equipment the lens's design sizes, each with its stored figure; none at zero."""
    b6 = d.read(f"block6@{d.lens}") or d.read("block6") or {}
    sizes = b6.get("sizes") or {}
    out = []
    for key, words, unit in PLAN_SIZES:
        v = (sizes.get(key) or {}).get("value")
        if isinstance(v, int | float) and v > 0:
            out.append(f"{words} {v:,.1f} {unit}" if v < 100 else f"{words} {v:,.0f} {unit}")
    return out


def plot_ground(chosen: dict[str, Any]) -> str:
    """Block 5's stored access and land status for the chosen plot, in words: the road the
    access track block 8 prices would reach, the land cover, whether the plot is inside the
    study outline, what it overlaps, and that tenure is a field item."""
    out: list[str] = []
    road = chosen.get("access_road_m")
    if isinstance(road, int | float):
        out.append(f"its edge is {float(road):,.0f} m from the nearest mapped road")
    elif chosen.get("access_note"):
        out.append(str(chosen["access_note"]))
    status = chosen.get("land_status") or {}
    cover = status.get("landcover") or chosen.get("landcover")
    inside = status.get("inside_study_area")
    where = [f"on {cover}"] if cover else []
    if isinstance(inside, bool):
        where.append("inside the study outline" if inside else "outside the study outline")
    if where:
        out.append("it lies " + ", ".join(where))
    overlaps = [str(o) for o in status.get("overlaps") or []]
    out.append(
        f"it overlaps {', '.join(overlaps)}"
        if overlaps
        else "it overlaps no mapped land use or public building"
    )
    if status.get("tenure"):
        out.append("who holds the land is checked in the field")
    return "; ".join(out)


def _label_corner(
    bounds: tuple[float, float, float, float], pts: list[tuple[float, float]]
) -> tuple[float, float, str, str]:
    """Where the plan's size labels go: the top left or bottom right corner farther from
    its markers (the north arrow and the scale bar hold the other two), or beside the map
    when a marker sits near both, so no label hides the power house or the plot."""
    x0, y0, x1, y1 = bounds
    rel = [((x - x0) / (x1 - x0), (y - y0) / (y1 - y0)) for x, y in pts]

    def gap(cx: float, cy: float) -> float:
        return min(math.hypot(px - cx, py - cy) for px, py in rel)

    # the label box spans about a third of the frame from its corner, so its middle is
    # about 0.2 in from it and a marker nearer than 0.3 would sit under it
    top_left, bottom_right = gap(0.17, 0.85), gap(0.83, 0.15)
    if max(top_left, bottom_right) < 0.3:
        return 1.03, 1.0, "left", "top"
    if top_left >= bottom_right:
        return 0.02, 0.97, "left", "top"
    return 0.98, 0.03, "right", "bottom"


def _apart_m(plot: Any, point: Any) -> float:
    """Metres from the plot's edge to the power house, on the local scale."""
    from shapely.ops import nearest_points

    a, b = nearest_points(plot, point)
    k = math.cos(math.radians(point.y))
    return math.hypot((a.x - b.x) * 111_320 * k, (a.y - b.y) * 110_570)


def powerhouse(doc: Doc, d: RunData) -> str | None:
    """The plan from what the run stores: block 5's chosen plot, the design's power house and
    block 6's sizes as labels. The fenced compound and the PV rows are not designed at this
    step, so the caption says so."""
    import shapely
    from matplotlib.collections import PolyCollection

    from gisele.api import report as rp
    from gisele.api import report_maps as maps

    ph = d.power_house()
    chosen = (d.read("block5") or {}).get("chosen") or {}
    if ph is None or not chosen.get("polygon"):
        return None
    plot = shapely.geometry.shape(chosen["polygon"])
    point = shapely.Point(ph)
    x0, y0, x1, y1 = shapely.union_all([plot, point]).bounds
    lat = (y0 + y1) / 2
    pad_x, pad_y = 0.12 / (111.32 * math.cos(math.radians(lat))), 0.12 / 110.57
    bounds = (x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y)
    site = d.polygon()
    roads = list(d.roads())
    attribution = rp.attribution("plot and power house: stored design")
    fig, ax = figs.base_map(bounds, site, roads, d.water)
    with closing(fig):
        ax.add_collection(
            PolyCollection(
                figs._polys([plot]),
                facecolor=figs.C_SAND,
                edgecolor=figs.C_ORANGE,
                linewidths=1.4,
                zorder=4,
            )
        )
        ax.scatter([ph[0]], [ph[1]], s=60, marker="s", color=figs.C_RED, zorder=8)
        sizes = plan_sizes(d)
        if sizes:
            lx, ly, ha, va = _label_corner(bounds, [ph, (plot.centroid.x, plot.centroid.y)])
            ax.text(
                lx,
                ly,
                "\n".join(sizes),
                transform=ax.transAxes,
                ha=ha,
                va=va,
                fontsize=6.5,
                zorder=20,
                bbox={"facecolor": "white", "edgecolor": "#bbbbbb", "alpha": 0.9, "pad": 3},
            )
        figs.furnish(ax, lat, attribution)
        figs.legend_below(
            ax,
            [
                figs.patch(figs.C_SAND, "chosen plot", edge=figs.C_ORANGE),
                figs.dot_handle(figs.C_RED, "power house", marker="s"),
            ],
            ncol=2,
        )
        area = chosen.get("area_m2")
        dims = (
            f" ({float(chosen['width_m']):.0f} by {float(chosen['height_m']):.0f} m, "
            f"{float(area):,.0f} m²)"
            if isinstance(area, int | float) and chosen.get("width_m") and chosen.get("height_m")
            else ""
        )
        words = ", ".join(sizes) if sizes else "no equipment sized"
        ground = plot_ground(chosen)
        # a power house off the plot: the run's own point (a user's, or block 7's) is drawn
        # where it is stored, and the caption says how far it stands from the plot
        apart = _apart_m(plot, point)
        off = ""
        if apart > 50.0:
            far = f"{apart / 1000:,.1f} km" if apart >= 1000 else f"{apart:,.0f} m"
            user = bool(((d.run or {}).get("params") or {}).get("root_point"))
            off = (
                f"The power house stands {far} from this plot, at "
                + ("the point the run's user set for it" if user else "the design's stored point")
                + "; both are drawn where they are stored. "
            )
        return doc.figure(
            _svg(fig),
            f"The design's power house and the plot block 5 chose for the plant{dims}, with the "
            f"equipment the design sizes: {words}. "
            + off
            + (f"The plot: {ground}. " if ground else "")
            + "The fenced compound and the PV rows are not designed at this step, so they are "
            "not drawn.",
            "Block 5's chosen plot, block 7's power house and block 6's sizes (D)",
            map_spec=maps.spec(
                bounds,
                [
                    *rp.base_layers(site, roads, d.water),
                    maps.fill("chosen plot", figs.C_SAND, [plot], ["chosen plot" + dims]),
                    maps.points("power house", figs.C_RED, [(float(ph[0]), float(ph[1]))], [words]),
                ],
                attribution,
            ),
        )


# ----------------------------------------------------------------------------- not drawn

# a run made before the background pass stored its layers (the honest line, never "not supplied")
BEFORE = "This run was made before its map layers were stored, so this map is not drawn for it."

# the dataset each raster slot draws, for its line where the run's store holds none of it
SLOT_LAYERS = {
    "landcover": ("land_cover", "ESA WorldCover"),
    "people": ("population", "WorldPop"),
    "population-concentration": ("population", "WorldPop"),
    "wind-map": ("wind", "The Global Wind Atlas"),
    "risk-map": ("land_use", "Impact Observatory's land use"),
}


def not_drawn(d: RunData, key: str) -> str:
    """Why a slot is not drawn for this run, in one plain sentence."""
    if key in SLOT_LAYERS:
        if rasters(d) is None:
            return BEFORE
        return f"{SLOT_LAYERS[key][1]} is not stored for this run's area, so this map is not drawn."
    if key == "electricity-concentration":
        return "This run's demand step stored no 100 m demand surface, so this map is not drawn."
    if tiles(d) is None:
        return BEFORE
    if key == "regional-access":
        return (
            "No town of 10,000 people or more is stored near this run's site, so this map is "
            "not drawn."
        )
    if key == "biomass-map":
        return "This run read no crop or livestock feedstock, so this map is not drawn."
    return BEFORE


# every kept map by its key, for the warm-up and the tests
DRAW: dict[str, Callable[[RunData], bytes | None]] = {
    "solar-GHI": lambda d: draw_solar(d, "GHI")[0],
    "solar-PVOUT": lambda d: draw_solar(d, "PVOUT")[0],
    "landcover": draw_land_cover,
    "landuse": draw_land_use,
    "people": draw_people,
    "wind": draw_wind,
    "population-pair": draw_population_pair,
    "risk": draw_risk,
    "trees": lambda d: draw_trees(d)[0],
}

# each slot of `report_evidence_maps.MISSING` this module fills, by its key
SLOTS: dict[str, Callable[[Doc, RunData], str | None]] = {
    "landcover": land_cover,
    "people": people,
    "regional-access": regional,
    "population-concentration": population_pair,
    "electricity-concentration": demand_pair,
    "wind-map": wind,
    "biomass-map": feedstock,
    "risk-map": risk,
}

# each v8 register row this module draws, by its ID, so the report's v8 pages place each on its page
V8: dict[str, Callable[[Doc, RunData], str | None]] = {
    "M05": land_cover,
    "M06": people,
    "M07": wealth_cells,
    "M08": demand_pair,
    "M12": wind,
    "M14": feedstock,
    "M15": powerhouse,
    "M18": risk,
    "M20": regional,
    "P01": national_wealth,
    "P04": solar,
    "P08": trees,
    "P13": sample_sections,
    "C27": wealth_histograms,
    "T26": wealth_table,
}
