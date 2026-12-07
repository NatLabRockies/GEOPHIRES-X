import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.special import jv
from scipy.special import yv

from geophires_x.Model import Model
from geophires_x.NumpyUtils import np_trapz
from geophires_x.SBTHydraulics import upstream_weights
from geophires_x.SBTLinearSolver import cylinder_response
from geophires_x.SBTLinearSolver import solve_step


def corrected_dense_step(dt, theta, rates, upstream, heat, resistance, response, previous, inlet, rock_rhs, method):
    """Independently assemble the corrected dense equations, element by element (54e22884)."""
    n = len(previous)
    matrix = np.zeros((3 * n, 3 * n))
    rhs = np.zeros(3 * n)
    for i, rate in enumerate(rates):
        fluid = 3 * i
        wall, pulse = fluid + 1, fluid + 2
        if i == 0:
            matrix[fluid, fluid] = 1 / dt + rate * theta * 2
            rhs[fluid] = 1 / dt * previous[i] + rate * inlet * 2 - rate * previous[i] * (1 - theta) * 2
        else:
            matrix[fluid, ::3] = -rate * theta * upstream[i]
            matrix[fluid, fluid] += 1 / dt + rate * theta
            rhs[fluid] = previous[i] / dt + rate * (1 - theta) * (upstream[i] @ previous - previous[i])
        matrix[fluid, pulse] = heat[i]
        matrix[wall, fluid : pulse + 1] = (1, -1, resistance[i])
        matrix[pulse, wall] = 1
        matrix[pulse, 2::3] = response[i]
        rhs[pulse] = rock_rhs[i]
    return np.linalg.solve(matrix, rhs)


class JunctionTest(unittest.TestCase):
    def test_enthalpy_mixing(self):
        # One element per stem, then two per branch. The producer receives both outlets.
        weights = upstream_weights(1, 1, 2, np.array([15.0, 45.0]), 60.0)
        temperatures = np.array([22.0, 70.0, 33.0, 40.0, 44.0, 100.0])
        self.assertEqual(weights[1] @ temperatures, (15 * 40 + 45 * 100) / 60)

    def test_isothermal_trajectories(self):
        fixture = Path(__file__).resolve().parents[2] / 'benchmarks/rice_sbt.txt'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'isothermal.txt'
            for diameter, theta in [(0.156, 0.0), (0.3048, 0.5), (0.156, 1.0)]:
                with self.subTest(diameter=diameter, theta=theta):
                    # CI uses the same diameter ratio and junction on a smaller mesh.
                    path.write_text(
                        fixture.read_text() + f'\nGradient 1, 0\nInjection Temperature, 22\n'
                        f'Nonvertical Wellbore Diameter, {diameter}\nSBT Percent Implicit Euler Scheme, {theta}\n'
                        'Number of Multilateral Sections, 2\nPlant Lifetime, 1\n'
                    )
                    model = Model(False, path)
                    model.read_parameters()

                    def equilibrium_step(*args):
                        solution = solve_step(*args)
                        # All native fluid/wall offsets and heat pulses must stay zero.
                        np.testing.assert_array_equal(solution, np.zeros_like(solution))
                        return solution

                    with patch('geophires_x.SBTReservoir.solve_step', equilibrium_step):
                        model.reserv.Calculate(model)
                    np.testing.assert_allclose(
                        model.reserv.NonLinearTime_temperature.value[:, 1], 22, atol=1e-6, rtol=0
                    )

    def test_full_cylinder_tables(self):
        for count, points in ((25, 200), (50, 400), (100, 500), (200, 1000), (400, 2000)):
            grid = np.logspace(-10, 8, points)
            arguments = np.logspace(-5, 5, count)
            expected = [
                2
                / (2.5 * np.pi**3)
                * np_trapz((1 - np.exp(-(grid**2) * a)) / (grid**3 * (jv(1, grid) ** 2 + yv(1, grid) ** 2)), grid)
                for a in arguments
            ]
            np.testing.assert_array_equal(expected, cylinder_response(arguments, grid, 2.5))

    def test_raw_trajectories_at_all_accuracy_levels(self):
        fixture = Path(__file__).resolve().parents[2] / 'benchmarks/rice_sbt.txt'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'loop.txt'
            for accuracy in range(1, 6):
                with self.subTest(accuracy=accuracy):
                    path.write_text(
                        fixture.read_text() + f'\nSBT Accuracy Desired, {accuracy}\n'
                        'Number of Multilateral Sections, 2\nPlant Lifetime, 1\n'
                    )
                    history = []
                    for solver in (corrected_dense_step, solve_step):
                        trajectory = []

                        def record(*args, solver=solver, trajectory=trajectory):
                            solution = solver(*args[:-1], 'sparse')
                            trajectory.append(solution.copy())
                            return solution

                        model = Model(False, path)
                        model.read_parameters()
                        with patch('geophires_x.SBTReservoir.solve_step', record):
                            model.reserv.Calculate(model)
                        history.append(np.asarray(trajectory).reshape(len(trajectory), -1, 3))
                    np.testing.assert_allclose(history[1][:, :, :2], history[0][:, :, :2], atol=1e-6, rtol=0)
                    np.testing.assert_allclose(history[1][:, :, 2], history[0][:, :, 2], atol=1e-6, rtol=1e-8)

    def test_step_equivalence_and_singularity(self):
        n = 40
        rates = np.linspace(0.1, 1, n)
        up = np.eye(n, k=-1)
        args = (200.0, 0.7, rates, up, -rates, rates, np.eye(n), rates, 20.0, rates)
        np.testing.assert_allclose(solve_step(*args, 'sparse'), solve_step(*args, 'dense'), atol=1e-12)
        for method in ['dense', 'sparse']:
            with self.assertRaisesRegex(np.linalg.LinAlgError, 'SBT linear system'):
                solve_step(1.0, 1.0, rates, up, rates * 0, rates * 0, np.zeros_like(up), rates, 20.0, rates, method)

    def test_cooling_energy_dense_sparse(self):
        fixture = Path(__file__).resolve().parents[2] / 'benchmarks/rice_sbt.txt'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chiller.txt'
            path.write_text(fixture.read_text() + '\nPower Plant Type, 5\nPlant Lifetime, 1\n')
            results = []
            for method in ('dense', 'sparse'):
                with patch.dict(os.environ, GEOPHIRES_SBT_SOLVER=method):
                    model = Model(False, path)
                    model.read_parameters()
                    model.Calculate()
                    results.append(model.surfaceplant.cooling_kWh_Produced.value)
            self.assertGreater(max(results[0]), 0)
            np.testing.assert_allclose(results[0], results[1], rtol=1e-8, atol=1e-6)
