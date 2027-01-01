"""Optional lazy ASDF/FITS product readers for local or fsspec-supported URIs.

These readers open one caller-selected product; they do not discover or poll MAST.
Array values remain file-backed/lazy where supported and the context must stay open
while those values are used.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import math
from typing import Any, Iterator, Mapping


@dataclass(frozen=True)
class ProductView:
    data: Any
    var: Any
    dq: Any
    wcs: Any
    psf_ref: Any
    epoch_mjd: float
    source_uri: str


def validate_product_tree(tree: Mapping[str, Any], *, source_uri: str = "memory://product") -> ProductView:
    """Validate required ASDF-like keys without materializing array contents."""
    required = {"data", "var", "dq", "wcs", "psf_ref", "epoch_mjd"}
    missing = required.difference(tree.keys())
    if missing:
        raise ValueError(f"product is missing required fields: {', '.join(sorted(missing))}")
    data, var, dq = tree["data"], tree["var"], tree["dq"]
    if any(not hasattr(value, "shape") for value in (data, var, dq)):
        raise ValueError("data, var, and dq must be array-like and expose shape")
    if tuple(data.shape) != tuple(var.shape) or tuple(data.shape) != tuple(dq.shape):
        raise ValueError("data, var, and dq shapes must match")
    if tree["wcs"] is None or tree["psf_ref"] is None:
        raise ValueError("wcs and psf_ref are required and cannot be null")
    epoch = float(tree["epoch_mjd"])
    if not math.isfinite(epoch) or epoch < 0:
        raise ValueError("epoch_mjd must be a finite nonnegative number")
    return ProductView(data, var, dq, tree["wcs"], tree["psf_ref"], epoch, source_uri)


@contextmanager
def open_asdf_product(uri: str, *, storage_options: dict[str, Any] | None = None) -> Iterator[ProductView]:
    """Open one ASDF product through fsspec and retain its lazy arrays in scope."""
    try:
        import asdf
        import fsspec
    except ImportError as exc:
        raise RuntimeError("ASDF reader requires the optional dependencies: pip install '.[asdf]'") from exc
    with fsspec.open(uri, "rb", **(storage_options or {})) as stream:
        with asdf.open(stream, lazy_load=True) as af:
            yield validate_product_tree(af.tree, source_uri=uri)


@contextmanager
def open_fits_product(uri: str, *, storage_options: dict[str, Any] | None = None) -> Iterator[ProductView]:
    """Read conventional DATA/VAR/DQ FITS extensions, deferring array reads."""
    try:
        from astropy.io import fits
        from astropy.wcs import WCS
        import fsspec
    except ImportError as exc:
        raise RuntimeError("FITS reader requires the optional dependencies: pip install '.[fits]'") from exc
    with fsspec.open(uri, "rb", **(storage_options or {})) as stream:
        with fits.open(stream, mode="readonly", memmap=False, lazy_load_hdus=True) as hdul:
            names = {hdu.name.upper(): hdu for hdu in hdul}
            for key in ("DATA", "VAR", "DQ"):
                if key not in names:
                    raise ValueError(f"FITS product is missing {key} extension")
            header = hdul[0].header
            if "MJD-OBS" not in header:
                raise ValueError("FITS primary header is missing MJD-OBS")
            psf_ref = header.get("PSFREF")
            if psf_ref is None and "PSF_REF" in names:
                psf_ref = names["PSF_REF"].section
            tree = {"data": names["DATA"].section, "var": names["VAR"].section,
                    "dq": names["DQ"].section, "wcs": WCS(header),
                    "psf_ref": psf_ref, "epoch_mjd": header["MJD-OBS"]}
            yield validate_product_tree(tree, source_uri=uri)
