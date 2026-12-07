import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from geophires_x.Model import Model
from geophires_x.SBTHydraulics import balance_loop
from geophires_x.SBTHydraulics import friction_drop_pa
from geophires_x.SBTHydraulics import upstream_weights


class TestLoopBalance(unittest.TestCase):
    def balance(self, flow=0.01, lengths=(100, 100, 200), densities=(1000, 1000, 1000), surface=0):
        n = len(lengths)
        return balance_loop(
            flow,
            np.array(lengths),
            np.array([-100, 100] + [0] * (n - 2)),
            np.full(n, 0.2),
            np.array(densities),
            np.full(n, 0.001),
            1,
            1,
            n - 2,
            surface,
        )

    def test_laminar_loop_and_signed_gravity(self):
        flow = 0.01
        # Hagen-Poiseuille for all 400 m, with an independently specified surface loss.
        expected_kpa = 128 * 0.001 * 400 * flow / (np.pi * 1000 * 0.2**4) / 1000
        balance = self.balance(flow, surface=10)
        self.assertEqual(balance.gravity_kpa, 0)
        self.assertAlmostEqual(balance.total_kpa, expected_kpa + 10)
        self.assertAlmostEqual(balance.pumping_mw(flow, 1000, 0.8), (expected_kpa + 10) * flow / 800000)
        assisted = self.balance(densities=(1000, 900, 950))
        self.assertAlmostEqual(assisted.gravity_kpa, -98.1)
        self.assertLess(assisted.total_kpa, 0)
        self.assertEqual(assisted.pumping_mw(flow, 1000, 0.8), 0)
        self.assertGreater(self.balance(densities=(1000, 900, 950), surface=99).total_kpa, 0)

    def test_turbulent_pipe(self):
        # Colebrook reference at Re=100000, epsilon/D=0.001 has Darcy f=0.022175.
        diameter, length, density, viscosity = 0.1, 250.0, 1000.0, 0.001
        velocity = 100000 * viscosity / (density * diameter)
        mass_flow = velocity * density * np.pi * diameter**2 / 4
        reference_pa = 0.022175 * length / diameter * density * velocity**2 / 2
        np.testing.assert_allclose(
            friction_drop_pa(mass_flow, length, diameter, density, viscosity), reference_pa, rtol=0.02
        )

    def test_parallel_paths_share_pressure_and_conserve_flow(self):
        for length, expected in [(200, [0.005, 0.005]), (400, [0.01 * 2 / 3, 0.01 / 3])]:
            with self.subTest(length=length):
                b = self.balance(lengths=(100, 100, 200, length), densities=[1000] * 4)
                np.testing.assert_allclose(b.branch_flows, expected)
                drops = 128 * 0.001 * np.array([200, length]) * expected / (np.pi * 1000 * 0.2**4)
                np.testing.assert_allclose(drops / 1000, b.lateral_kpa)
                self.assertAlmostEqual(b.injection_kpa, self.balance().injection_kpa)

    def test_reverse_lateral_and_both_mixing_junctions(self):
        flow = 1.0
        dz = np.array([-100, 100, -100, 100, -100, 100])
        density = np.array([1000, 1000, 1000, 900, 950, 950])
        length, diam, mu = np.full(6, 120.0), np.full(6, 0.1), np.full(6, 0.001)
        b = balance_loop(flow, length, dz, diam, density, mu, 1, 1, 2, 0)
        q1, q2 = b.branch_flows
        self.assertLess(q2, 0)
        self.assertAlmostEqual(q1 + q2, flow)
        branch_dp = friction_drop_pa(np.repeat([q1, q2], 2), length[2:], diam[2:], density[2:], mu[2:])
        head = (branch_dp + 9.81 * density[2:] * dz[2:]).reshape(2, 2).sum(axis=1)
        self.assertAlmostEqual(head[0], head[1], places=5)
        weights = upstream_weights(1, 1, 2, b.branch_flows, flow)
        np.testing.assert_allclose(weights[1:].sum(axis=1), 1)
        np.testing.assert_allclose(weights[2, [0, 4]], [flow / q1, -q2 / q1])
        self.assertEqual(weights[1, 3], 1)
        self.assertEqual(weights[4, 5], 1)
        self.assertEqual(weights[5, 3], 1)


class TestSBTSystem(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def model(self, extra=None, electricity=False):
        params = {
            'Reservoir Model': 8,
            'Is AGS': True,
            'Well Geometry Configuration': 5,
            'Plant Lifetime': 1,
            'End-Use Option': 1 if electricity else 2,
            'Power Plant Type': 1 if electricity else 9,
            'Economic Model': 2,
            'Number of Production Wells': 1,
            'Number of Injection Wells': 1,
            'Production Well Diameter': '8.5 inch',
            'Injection Well Diameter': 7,
            'Production Flow Rate per Well': 20,
            'Nonvertical Wellbore Diameter': 0.2,
            'Number of Multilateral Sections': 2,
            'Vertical Section Length': 600,
            'Vertical Wellbore Spacing': 1000,
            'Junction Depth': 1000,
            'Lateral Endpoint Depth': 1800,
            'Lateral Inclination Angle': 30,
            'Discretization Length': 120,
            'Gradient 1': 65,
            'SBT Generate Wireframe Graphics': False,
            'SBT Surface Equipment Pressure Drop': 2000,
            'Time steps per year': 5,
        }
        params.update(extra or {})
        path = Path(self.directory.name) / 'loop.txt'
        path.write_text(''.join(f'{k}, {v}\n' for k, v in params.items()))
        model = Model(False, input_file=path)
        model.read_parameters()
        return model

    def test_paired_loops_units_and_formation_independence(self):
        single = self.model()
        single.Calculate()
        pair = self.model(
            {
                'Number of Production Wells': 2,
                'Number of Injection Wells': 2,
                'Production Well Diameter': '0.2159 meter',
                'Reservoir Impedance': 0.05,
                'Productivity Index': 3,
                'Injectivity Index': 4,
            }
        )
        pair.wellbores.productionwellpumping.value = False
        pair.Calculate()
        self.assertFalse(single.wellbores.impedancemodelused.value)
        self.assertTrue(pair.wellbores.impedancemodelused.value)
        np.testing.assert_allclose(pair.wellbores.DPOverall.value, single.wellbores.DPOverall.value)
        wells = single.wellbores
        np.testing.assert_allclose(
            wells.DPOverall.value,
            wells.DPInjWell.value
            + wells.DPProdWell.value
            + wells.NonverticalPressureDrop.value
            + wells.DPBouyancy.value
            + 2000,
        )
        power = pair.wellbores.PumpingPower.value
        self.assertTrue(np.all(power > 0))
        np.testing.assert_allclose(power, 2 * single.wellbores.PumpingPower.value)
        # One year with uniformly spaced reporting samples. Integrate MW to kWh independently.
        annual_kwh = (power[:-1] + power[1:]).mean() / 2 * 8760000 * pair.surfaceplant.utilization_factor.value
        np.testing.assert_allclose(pair.surfaceplant.PumpingkWh.value, annual_kwh)
        self.assertAlmostEqual(
            pair.economics.averageannualpumpingcosts.value,
            annual_kwh * pair.surfaceplant.electricity_cost_to_buy.value / 1e6,
        )

    def test_uloop_flow_file_shut_in_restart_and_net_electricity(self):
        year = 365 * 86400
        profile = Path(self.directory.name) / 'profile.xlsx'
        pd.DataFrame({'seconds': np.array([0, 0.25, 0.75, 1]) * year, 'kg/s': [20, 0, 0, 20]}).to_excel(
            profile, index=False
        )
        model = self.model(
            {'Well Geometry Configuration': 1, 'Flowrate Model': 2, 'Flowrate File': str(profile)}, electricity=True
        )
        model.Calculate()
        power = model.wellbores.PumpingPower.value
        self.assertGreater(power[0], 0)
        self.assertGreater(power[-1], 0)
        np.testing.assert_array_equal(power[1:-1], 0)
        plant = model.surfaceplant
        np.testing.assert_array_equal(plant.ElectricityProduced.value[1:-1], 0)
        np.testing.assert_array_equal(plant.NetElectricityProduced.value[1:-1], 0)
        np.testing.assert_allclose(plant.ElectricityProduced.value - plant.NetElectricityProduced.value, power)
        np.testing.assert_allclose(plant.TotalkWhProduced.value - plant.NetkWhProduced.value, plant.PumpingkWh.value)

    def test_inlet_profile_preserves_user_input(self):
        profile = Path(self.directory.name) / 'temperature.xlsx'
        pd.DataFrame({'seconds': [0, 365 * 86400], 'degC': [20, 45]}).to_excel(profile, index=False)
        model = self.model({'Injection Temperature Model': 2, 'Injection Temperature File': str(profile)})
        original_temperature = model.wellbores.Tinj.value
        model.Calculate()
        wells = model.wellbores
        self.assertEqual(wells.Tinj.value, original_temperature)
        expected_temperature = 20 + 25 * model.reserv.timevector.value
        np.testing.assert_allclose(wells.operating_injection_temperature, expected_temperature)
        expected_heat = 20 * model.reserv.cpwater.value * (wells.ProducedTemperature.value - expected_temperature) / 1e6
        np.testing.assert_allclose(model.surfaceplant.HeatExtracted.value, expected_heat)

    def test_unsupported_layouts(self):
        with self.assertRaisesRegex(ValueError, 'one injection well'):
            self.model({'Number of Injection Wells': 2}).Calculate()
        with self.assertRaisesRegex(NotImplementedError, 'coaxial'):
            self.model({'Well Geometry Configuration': 2}).Calculate()
