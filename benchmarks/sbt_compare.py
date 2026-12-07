"""Capture a complete SBT run for dense/sparse numerical and timing comparisons."""

import argparse
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from geophires_x.Model import Model


def capture(path, matrix_stats=False):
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
    with ExitStack() as patches:
        patches.enter_context(patch.object(target, original.__name__, record))
        if matrix_stats:
            import geophires_x.SBTLinearSolver as linear

            samples = []
            factor = linear.splu

            def count(matrix):
                samples.append((matrix.shape[0], matrix.count_nonzero()))
                return factor(matrix)

            patches.enter_context(patch.object(linear, 'splu', count))
        model.Calculate()
    if matrix_stats and samples:
        print(
            'Sparse (unknowns, nonzeros) at five equally spaced timesteps:',
            [samples[i] for i in np.linspace(0, len(samples) - 1, 5, dtype=int)],
        )
    print(f'{path.name}: model {time.perf_counter()-start:.3f}s; linear steps {sum(elapsed):.3f}s')
    states = np.array(steps)
    return {
        'fluid_offsets': states[:, 0::3],
        'wall_offsets': states[:, 1::3],
        'pulses': states[:, 2::3],
        'seconds': model.reserv.NonLinearTime_temperature.value[:, 0],
        'outlet': model.reserv.NonLinearTime_temperature.value[:, 1],
        'pressure': model.wellbores.DPOverall.value,
        'pump': model.wellbores.PumpingPower.value,
        'pump_kwh': model.surfaceplant.PumpingkWh.value,
        'heat_kwh': model.surfaceplant.HeatkWhProduced.value,
        'extracted_kwh': model.surfaceplant.HeatkWhExtracted.value,
        'npv': model.economics.ProjectNPV.value,
    }


def rice_equilibrium(deck):
    """Exercise the full 12-lateral module through its native temperature history."""
    trajectories = {}
    with TemporaryDirectory() as temporary:
        for name, diameter in [('unequal', 0.156), ('equal', 0.3048)]:
            path = Path(temporary) / f'{name}.txt'
            path.write_text(
                deck.read_text() + f'\nGradient 1, 0\nInjection Temperature, 22\n'
                f'Nonvertical Wellbore Diameter, {diameter}\n'
            )
            model = Model(False, path)
            model.read_parameters()
            model.reserv.Calculate(model)
            temperatures = model.reserv.NonLinearTime_temperature.value[:, 1]
            print(
                f'{name} diameters: min {min(temperatures):.9f}, max {max(temperatures):.9f}, '
                f'year 30 {temperatures[-1]:.9f} C'
            )
            trajectories[name] = temperatures
    return trajectories


def check_rice_energy(data):
    """Independent module control-volume budget on the specified Rice geometry (theta=1)."""
    from geophires_x.SBTReservoir import generate_wireframe_model_EAVOR

    xi, yi, zi, xp, yp, zp, xl, yl, zl = generate_wireframe_model_EAVOR(
        5500, 12, 100, 250, 3500, 2500, np.deg2rad(55), 200
    )
    paths = [np.column_stack((xi, yi, zi)), np.column_stack((xp, yp, zp))]
    paths.extend(np.column_stack((xl[:, j], yl[:, j], zl[:, j])) for j in range(12))
    lengths = np.concatenate([np.linalg.norm(np.diff(p, axis=0), axis=1) for p in paths])
    depths = -np.concatenate([(p[:-1, 2] + p[1:, 2]) / 2 for p in paths])
    outlet_element = len(xi) + len(xp) - 3
    diameter = np.full(len(lengths), 0.156)
    diameter[: outlet_element + 1] = 0.3048
    # Inlet equation uses the half-cell between the inlet and the first centre.
    lengths[0] /= 2
    capacity = 970 * 4200 * np.pi * diameter**2 / 4 * lengths
    temperature = data['fluid_offsets'] + 22
    change = np.diff(np.vstack((22 + 0.03 * depths, temperature)), axis=0)
    storage = (change @ capacity) / np.diff(data['seconds'])
    rock_watts = data['pulses'] @ lengths
    delivered = 60 * 4200 * (temperature[:, outlet_element] - 70)
    residual = np.max(np.abs(rock_watts - storage - delivered))
    print(f'Maximum module energy imbalance: {residual:.5g} W')
    np.testing.assert_allclose(rock_watts, storage + delivered, atol=1e-4, rtol=1e-8)
    assert data['outlet'].min() >= 22 - 1e-6
    assert data['outlet'].max() <= 22 + 0.03 * 5500 + 1e-6


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('deck', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--rice-energy', action='store_true')
    parser.add_argument('--matrix-stats', action='store_true')
    parser.add_argument('--rice-equilibrium', action='store_true')
    args = parser.parse_args()
    if args.rice_equilibrium:
        data = rice_equilibrium(args.deck.resolve())
        np.savez(args.destination, **data)
        for values in data.values():
            np.testing.assert_allclose(values, 22, atol=1e-6, rtol=0)
        raise SystemExit(0)
    data = capture(args.deck.resolve(), args.matrix_stats)
    np.savez(args.destination, **data)
    if args.rice_energy:
        check_rice_energy(data)
    if args.compare:
        with np.load(args.compare) as reference:
            for key, value in data.items():
                error = np.max(np.abs(reference[key] - value), initial=0.0)
                print(f'{key}: max absolute difference {error:.5g}')
                rtol = 0 if key in ('fluid_offsets', 'wall_offsets', 'outlet') else 1e-8
                np.testing.assert_allclose(value, reference[key], atol=1e-6, rtol=rtol)
