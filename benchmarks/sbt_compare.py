"""Capture a complete SBT run for dense/sparse numerical and timing comparisons."""

import argparse
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

from geophires_x.Model import Model


def capture(path):
    import geophires_x.SBTReservoir as sbt

    model = Model(False, path)
    model.read_parameters()
    steps = []
    elapsed = []
    if hasattr(sbt, 'solve_step'):
        target, original = sbt, sbt.solve_step
    else:
        target, original = np.linalg, np.linalg.solve

    def record(*args):
        start = time.perf_counter()
        solution = original(*args)
        elapsed.append(time.perf_counter() - start)
        steps.append(solution.ravel().copy())
        return solution

    start = time.perf_counter()
    with patch.object(target, original.__name__, record):
        model.Calculate()
    print(f'{path.name}: model {time.perf_counter()-start:.3f}s; linear steps {sum(elapsed):.3f}s')
    states = np.array(steps)
    return {
        'fluid_offsets': states[:, 0::3],
        'wall_offsets': states[:, 1::3],
        'pulses': states[:, 2::3],
        'outlet': model.reserv.NonLinearTime_temperature.value[:, 1],
        'pressure': model.wellbores.DPOverall.value,
        'pump': model.wellbores.PumpingPower.value,
        'pump_kwh': model.surfaceplant.PumpingkWh.value,
        'heat_kwh': model.surfaceplant.HeatkWhProduced.value,
        'extracted_kwh': model.surfaceplant.HeatkWhExtracted.value,
        'npv': model.economics.ProjectNPV.value,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('deck', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--compare', type=Path)
    args = parser.parse_args()
    data = capture(args.deck.resolve())
    np.savez(args.destination, **data)
    if args.compare:
        with np.load(args.compare) as reference:
            for key, value in data.items():
                error = np.max(np.abs(reference[key] - value), initial=0.0)
                print(f'{key}: max absolute difference {error:.5g}')
                np.testing.assert_allclose(value, reference[key], atol=1e-6, rtol=1e-8)
