"""The tiles a site reads for land-cover change: Impact Observatory's UTM zone and band tiles and
Hansen's 10 degree tiles, named as their buckets name them. No network."""

from __future__ import annotations

from gisele.data import landchange as dl


def test_io_tiles_name_the_zone_and_band_and_cross_a_zone_edge() -> None:
    assert dl.io_tiles((36.75, -13.70, 36.81, -13.65)) == [("37L", 32737)]
    assert dl.io_tiles((35.95, -13.70, 36.05, -13.65)) == [("36L", 32736), ("37L", 32737)]
    assert dl.io_url("37L", 2024) == "https://io-10m-annual-lulc.s3.amazonaws.com/37L_2024.tif"


def test_hansen_tiles_are_named_by_their_north_west_corner() -> None:
    assert dl.hansen_tile(36.78, -13.67) == "10S_030E"
    assert dl.hansen_tile(32.5, -25.9) == "20S_030E"
    assert dl.hansen_tile(-0.5, 5.2) == "10N_010W"
    assert dl.hansen_url("lossyear", "10S_030E") == (
        "https://storage.googleapis.com/earthenginepartners-hansen/GFC-2023-v1.11/"
        "Hansen_GFC-2023-v1.11_lossyear_10S_030E.tif"
    )


def test_glad_reads_hansens_tiles_one_map_a_year() -> None:
    assert dl.glad_url(2020, "10S_030E") == (
        "https://storage.googleapis.com/earthenginepartners-hansen/GLCLU2000-2020/v2/2020/"
        "10S_030E.tif"
    )
    assert dl.GLAD_YEARS == (2000, 2005, 2010, 2015, 2020)


def test_glad_groups_cover_the_legends_classes_once() -> None:
    seen: list[int] = []
    for _name, ranges in dl.GLAD_GROUPS.values():
        for lo, hi in ranges:
            seen += list(range(lo, hi + 1))
    assert len(seen) == len(set(seen))
    used = set(range(0, 49)) | set(range(100, 149)) | set(range(200, 208)) | {241, 244, 250, 254}
    assert set(seen) == used and dl.GLAD_NODATA not in seen


def test_the_io_legend_holds_the_products_classes_clouds_aside() -> None:
    assert set(dl.IO_CLASSES) == {1, 2, 4, 5, 7, 8, 9, 11}
    assert tuple(range(2017, 2025)) == dl.IO_YEARS
