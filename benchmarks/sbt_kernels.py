"""Replay the accuracy-5 table and the neighbour-history lookup on a Rice-sized mesh."""

from statistics import median
from timeit import repeat
from tracemalloc import get_traced_memory
from tracemalloc import start
from tracemalloc import stop

import numpy as np
from scipy.special import jv
from scipy.special import yv

from geophires_x.NumpyUtils import np_trapz
from geophires_x.SBTLinearSolver import cylinder_response


def measure(label, operation):
    times = repeat(operation, repeat=5, number=1)
    start()
    result = operation()
    _, peak = get_traced_memory()
    stop()
    print(
        f'{label}: {1000 * median(times):.2f} ms median ({1000 * min(times):.2f}-{1000 * max(times):.2f}), '
        f'{peak / 2**20:.2f} MiB peak allocations'
    )
    return result


if __name__ == '__main__':
    grid = np.logspace(-10, 8, 2000)
    arguments = np.logspace(-5, 5, 400)

    def original_table():
        return [
            2
            / (2.5 * np.pi**3)
            * np_trapz((1 - np.exp(-(grid**2) * a)) / (grid**3 * (jv(1, grid) ** 2 + yv(1, grid) ** 2)), grid)
            for a in arguments
        ]

    np.testing.assert_array_equal(
        measure('Original cylinder table', original_table),
        measure('Cached cylinder table', lambda: cylinder_response(arguments, grid, 2.5)),
    )
    # Deterministic indices isolate allocation cost from the physics of neighbour selection.
    n, count, step = 330, 4, 121
    order = (np.arange(n)[:, None] + np.arange(count)) % n
    pulses = np.arange(n * (step + 1), dtype=float).reshape(n, -1)

    def original_lookup():
        indices = order.reshape(-1, 1) * np.ones((1, step - 1)) + np.ones((n * count, 1)) * n * np.arange(step - 1)
        return pulses.T.ravel()[indices.astype(int)]

    np.testing.assert_array_equal(
        measure('Original pulse lookup', original_lookup),
        measure('Direct pulse lookup', lambda: pulses[order.ravel(), : step - 1]),
    )
