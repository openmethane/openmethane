"""The emission basis: the field the inversion's emission unknowns multiply.

The inversion solves for unknowns x, one per emission time step and grid cell,
and CMAQ reads the emissions E = x * B, where B (the basis) is a set of daily
emission files with the same layout as the emission records. EMIS_BASIS picks
the basis:

``prior``
    B is the emission record, T (the prior emissions), and the prior x is 1
    everywhere with a 1-sigma uncertainty of EMIS_UNC. A cell whose prior is
    zero has zero emissions whatever x is.

``domain_mean``
    B = T_avg * p, where T_avg is the mean of T over every cell and day of the
    run and p is each cell's daily profile: T on each day divided by the cell's
    mean over its emission time step. A cell whose prior is zero over a whole
    time step has a flat profile (p = 1). The prior x is that step mean divided
    by T_avg, so x * B = T wherever the prior is not zero over the step, and x is
    0 in the cells where it is. The 1-sigma uncertainty is
    EMIS_UNC * max(x, EMIS_UNC_FLOOR), so in a cell whose prior is zero the
    inversion can still add emissions. EMIS_UNC_FLOOR_SCOPE limits the floor to
    land cells (``land``) or applies it everywhere (``all``); outside its scope
    the floor is MIN_UNC, which holds a zero cell at zero.

Away from the floor the two bases pose the same problem: the uncertainty of
the emissions, EMIS_UNC times the prior, and the emissions' response to a
conditioned unknown are unchanged. They differ only in cells whose x is below
EMIS_UNC_FLOOR, and the multipliers they produce are on different scales:
``prior`` multipliers are relative to each cell's prior, ``domain_mean``
multipliers relative to T_avg.
"""

import os

import netCDF4 as nc
import numpy as np

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.params import input_defn, template_defn

PRIOR = "prior"
DOMAIN_MEAN = "domain_mean"
BASES = (PRIOR, DOMAIN_MEAN)

# 1-sigma uncertainty of x where the floor does not apply and x is 0: small
# enough to hold the cell at 0, but positive, as the conditioning divides by it
MIN_UNC = 1e-9

# the attribute of the prior's (and every archived PhysicalData's) emis group
# that names the basis its multipliers apply to
BASIS_ATTR = "EMIS_BASIS"


def basis_file_template() -> str:
    """Path template of the daily basis files the multipliers apply to."""
    if input_defn.emis_basis == PRIOR:
        return template_defn.emis
    return template_defn.emis_basis


def basis_glob(basis: str | None = None) -> str | None:
    """Glob, relative to template_defn.template_dir, of the daily basis files.

    For ``basis``, or EMIS_BASIS if it is None. None for ``prior``, whose
    basis is the emission records.
    """
    if (basis or input_defn.emis_basis) == PRIOR:
        return None
    rel = os.path.relpath(template_defn.emis_basis, template_defn.template_dir)
    return rel.replace("<YYYY-MM-DD>", "*")


def domain_mean_basis(emis: np.ndarray, tday: int) -> tuple[np.ndarray, np.ndarray, float]:
    """Build the domain-mean basis from daily prior emissions.

    Parameters
    ----------
    emis
        Prior emissions, shape (day, row, col), non-negative.
    tday
        Days per emission time step of the unknowns; must divide the number
        of days.

    Returns
    -------
    basis
        T_avg times each cell's daily profile, shape (day, row, col).
    x_prior
        The prior multipliers, shape (step, row, col): each cell's mean over
        the step divided by T_avg.
    t_avg
        Mean of ``emis`` over every day and cell.
    """
    emis = np.asarray(emis, dtype="f8")
    nday, nrow, ncol = emis.shape
    if nday % tday != 0:
        raise ValueError(f"tday ({tday}) must divide the number of days ({nday})")
    if (emis < 0).any():
        raise ValueError("prior emissions must be non-negative")
    t_avg = float(emis.mean())
    if not t_avg > 0:
        raise ValueError("prior emissions are zero everywhere: no domain mean to scale by")

    nstep = nday // tday
    by_step = emis.reshape(nstep, tday, nrow, ncol)
    step_mean = by_step.mean(axis=1)
    has_emis = step_mean > 0
    profile = np.ones_like(by_step)
    np.divide(by_step, step_mean[:, None], out=profile, where=has_emis[:, None])

    basis = (t_avg * profile).reshape(nday, nrow, ncol)
    x_prior = step_mean / t_avg
    return basis, x_prior, t_avg


def floored_unc(
    x_prior: np.ndarray, unc: float, floor: float, in_scope: np.ndarray | None
) -> np.ndarray:
    """1-sigma uncertainty of the domain-mean multipliers.

    ``unc * max(x_prior, floor)`` in the cells where ``in_scope`` is true (all
    cells if it is None), and ``unc * max(x_prior, MIN_UNC)`` elsewhere.
    ``in_scope`` has shape (row, col) and applies to every step.
    """
    if not floor > 0:
        raise ValueError(f"EMIS_UNC_FLOOR must be positive, got {floor}")
    cell_floor = np.full(x_prior.shape[-2:], floor)
    if in_scope is not None:
        cell_floor = np.where(in_scope, floor, MIN_UNC)
    return unc * np.maximum(x_prior, cell_floor)


def land_mask(prior_file: str, shape: tuple[int, int]) -> np.ndarray:
    """The land mask of the openmethane-prior emissions file, as booleans."""
    with nc.Dataset(prior_file) as ds:
        mask = np.asarray(ds["land_mask"][:]) > 0
    if mask.shape != shape:
        raise ValueError(f"land_mask in {prior_file} has shape {mask.shape}, the emissions {shape}")
    return mask


def write_basis(emis_template: str, basis_template: str, tday: int) -> np.ndarray:
    """Write the domain-mean basis files and return the prior multipliers.

    Reads layer 0 of each day's emission record (``emis_template``), and
    writes a copy of it with the basis in place of the emissions to
    ``basis_template``. Every hour of a day gets the same basis, as the
    records do. Returns x_prior with shape (step, 1, row, col), as the
    multipliers have one layer.
    """
    dates = dt.get_datelist()
    days = []
    for date in dates:
        with nc.Dataset(dt.replace_date(emis_template, date)) as ds:
            emis = np.asarray(ds["CH4"][:], dtype="f8")
        if (emis[:, 1:] != 0).any():
            raise ValueError("the emission records have emissions above layer 0")
        if not (emis[:, 0] == emis[0, 0]).all():
            raise ValueError("the emission records vary within a day")
        days.append(emis[0, 0])

    basis, x_layer0, t_avg = domain_mean_basis(np.stack(days), tday)

    for i, date in enumerate(dates):
        src = dt.replace_date(emis_template, date)
        dst = dt.replace_date(basis_template, date)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with nc.Dataset(src) as ds_in, nc.Dataset(dst, "w", format=ds_in.data_model) as ds_out:
            ds_out.setncatts({a: ds_in.getncattr(a) for a in ds_in.ncattrs()})
            for name, dim in ds_in.dimensions.items():
                ds_out.createDimension(name, None if dim.isunlimited() else len(dim))
            for name, var in ds_in.variables.items():
                out = ds_out.createVariable(name, var.datatype, var.dimensions)
                out.setncatts({a: var.getncattr(a) for a in var.ncattrs()})
                out[:] = var[:]
            ds_out["CH4"][:] = 0.0
            ds_out["CH4"][:, 0] = np.broadcast_to(basis[i], ds_out["CH4"][:, 0].shape)
            ds_out.setncattr(BASIS_ATTR, DOMAIN_MEAN)
            ds_out.setncattr("EMIS_T_AVG", t_avg)

    x_prior = x_layer0[:, None]
    print(
        f"Domain-mean emission basis written to {os.path.dirname(basis_template)}: "
        f"T_avg {t_avg:.6g} mol/s per cell, "
        f"{int((x_layer0 == 0).sum())} of {x_layer0.size} cell-steps with zero prior"
    )
    return x_prior


def file_basis(emis_group) -> str:
    """The basis named by a PhysicalData file's emis group (a netCDF4 Group)."""
    return getattr(emis_group, BASIS_ATTR, PRIOR)


def basis_attrs() -> dict[str, str]:
    """Attributes naming the basis, for the emis group of a PhysicalData file.

    Empty for EMIS_BASIS=prior, so those files are as they were before the
    basis could be chosen; a file without the attribute is read as ``prior``.
    """
    if input_defn.emis_basis == PRIOR:
        return {}
    return {BASIS_ATTR: input_defn.emis_basis}


def check_prior_basis(basis: str) -> None:
    """Fail if a prior's multipliers apply to another basis than EMIS_BASIS."""
    if basis != input_defn.emis_basis:
        raise ValueError(
            f"the prior was made with EMIS_BASIS={basis}, but EMIS_BASIS is "
            f"{input_defn.emis_basis}. Set EMIS_BASIS={basis}, or regenerate the "
            "prior with make_prior.py."
        )
