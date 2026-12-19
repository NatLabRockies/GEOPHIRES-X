import tempfile
import unittest
from pathlib import Path

import numpy as np

from geophires_x.Model import Model
from geophires_x.SBTHydraulics import upstream_weights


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
                    model.reserv.Calculate(model)
                    np.testing.assert_allclose(
                        model.reserv.NonLinearTime_temperature.value[:, 1], 22, atol=1e-6, rtol=0
                    )
