"""Assemble and solve the three equations per SBT element in their original ordering."""
import os
from functools import lru_cache

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu
from scipy.special import jv, yv

from .NumpyUtils import np_trapz


@lru_cache(maxsize=5)
def _bessel_denominator(dtype, grid_bytes):
    # The five accuracy levels use distinct float grids. Cache by contents so
    # a grid with different endpoints or precision cannot alias another one.
    grid = np.frombuffer(grid_bytes, dtype=dtype)
    result = grid**3 * (jv(1, grid)**2 + yv(1, grid)**2)
    result.flags.writeable = False
    return result


def bessel_denominator(grid):
    return _bessel_denominator(grid.dtype.str, grid.tobytes())


def cylinder_response(arguments, grid, conductivity):
    denominator = bessel_denominator(grid)
    squared_grid = grid**2
    return np.array([2 / (conductivity * np.pi**3) * np_trapz(
        (1 - np.exp(-squared_grid * argument)) / denominator, grid) for argument in arguments])


def solve_step(dt, theta, rates, upstream, heat_coefficient, resistance, response,
               previous, injection, rock_rhs, method):
    """Temperatures are offsets from the surface datum. Pulses have units W/m."""
    n = len(rates)
    elements = np.arange(n)
    # The inlet boundary temperature acts across half of the first element.
    rates = rates.copy()
    rates[0] *= 2
    right = np.zeros((n, 3))
    right[:, 0] = previous / dt + rates * (1 - theta) * (
        np.einsum('ij,j->i', upstream, previous) - previous)
    # Keep the corrected dense inlet row's operation order in sensitive flow-reversal cases.
    right[0, 0] = (1/dt * previous[0] + rates[0] * injection
                   - rates[0] * previous[0] * (1 - theta))
    right[:, 2] = rock_rhs
    rhs = right.ravel()

    outlets, inlets = upstream.nonzero()
    receivers, emitters = response.nonzero()
    temp = 3 * elements
    wall = temp + 1
    pulse = temp + 2
    rows = np.concatenate((temp, temp, wall, wall, wall, pulse, 3*outlets, 3*receivers + 2))
    cols = np.concatenate((temp, pulse, temp, wall, pulse, wall, 3*inlets, 3*emitters + 2))
    ones = np.ones(n)
    values = np.concatenate((1/dt + theta*rates, heat_coefficient, ones, -ones, resistance, ones,
                             -theta*rates[outlets]*upstream[outlets, inlets], response[receivers, emitters]))
    size = 3*n
    # At 312 unknowns the bundled low-temperature case saves little solve time
    # and the coupled branch flows amplify pivot-order roundoff over 30 years.
    sparse = method == 'sparse' or (method == 'auto' and size >= 384 and len(values) < size**2 / 5)
    if sparse:
        matrix = coo_matrix((values, (rows, cols)), shape=(size, size)).tocsc()
    else:
        matrix = np.zeros((size, size))
        matrix[rows, cols] = values
    try:
        solution = splu(matrix).solve(rhs) if sparse else np.linalg.solve(matrix, rhs)
    except (RuntimeError, np.linalg.LinAlgError) as exc:
        raise np.linalg.LinAlgError(f'SBT linear system failed ({size} unknowns, dt={dt:g} s): {exc}') from exc

    # Componentwise backward error; avoids declaring small physical rows accurate
    # just because another block has large coefficients.
    residual = np.abs(matrix @ solution - rhs)
    scale = np.abs(matrix) @ np.abs(solution) + np.abs(rhs)
    if not np.all(np.isfinite(solution)) or np.any(residual > 1e-10 * scale + 1e-12):
        raise ArithmeticError(f'SBT linear solve residual exceeded tolerance at dt={dt:g} s')
    return solution


def solver_method():
    method = os.getenv('GEOPHIRES_SBT_SOLVER', 'auto').lower()
    if method not in ('auto', 'dense', 'sparse'):
        raise ValueError('GEOPHIRES_SBT_SOLVER must be auto, dense or sparse')
    return method
