from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
from CoolProp.CoolProp import PropsSI
from mpmath import exp
from mpmath import invertlaplace
from mpmath import sqrt
from mpmath import tanh

from tests.base_test_case import BaseTestCase

# Ruff disabled because imports are order-dependent
# ruff: noqa: I001
from geophires_x.Model import Model
from geophires_x import MPFNumericalReservoir as numerical_module
from geophires_x.MPFNumericalReservoir import MPFNumericalReservoir
from geophires_x.MPFNumericalReservoir import get_outlet_temperatures_C
from geophires_x.OptionList import ReservoirModel
from geophires_x_client import GeophiresInputParameters
from geophires_x_client import GeophiresXClient

_SECONDS_PER_YEAR = 365.0 * 24.0 * 3600.0
_TIMES_YR = np.linspace(0, 25, 300)
_ROCK_CONDUCTIVITY = 3.05
_ROCK_HEAT_CAPACITY = 2800 * 790.0
_INJECTION_C = 63.0

# 80 kg/s through the two faces of each of 250 fractures, 205 m square
_HEIGHT_M = 205.0
_HALF_SPACING_M = 4.91
_FLOW = 80 / 250 / 205 / 2


def _water_enthalpy(T_C, pressure_kPa: float):
    return PropsSI('H', 'T', np.asarray(T_C, dtype=float) + 273.15, 'P', pressure_kPa * 1000.0, 'Water')


def _solve(rock_C: float, pressure_kPa: float, times_yr=_TIMES_YR, **overrides) -> np.ndarray:
    kwargs = {
        'times_yr': times_yr,
        'rock_temperature_C': rock_C,
        'injection_temperature_C': _INJECTION_C,
        'pressure_kPa': pressure_kPa,
        'water_flow_kg_per_s_per_m': _FLOW,
        'flow_length_m': _HEIGHT_M,
        'half_spacing_m': _HALF_SPACING_M,
        'rock_conductivity_W_per_m_per_K': _ROCK_CONDUCTIVITY,
        'rock_volumetric_heat_capacity_J_per_m3_per_K': _ROCK_HEAT_CAPACITY,
        **overrides,
    }
    return get_outlet_temperatures_C(**kwargs)


def _gringarten(rock_C: float, water_heat_capacity: float, flow: float, height: float, half_spacing: float):
    """Gringarten et al. (1975), in mass flow rates."""
    ratio = flow * water_heat_capacity * half_spacing / (_ROCK_CONDUCTIVITY * height)
    time_factor = (
        (flow * water_heat_capacity / height) ** 2 / (_ROCK_CONDUCTIVITY * _ROCK_HEAT_CAPACITY) * _SECONDS_PER_YEAR
    )
    drops = [
        float(invertlaplace(lambda s: exp(-sqrt(s) * tanh(ratio * sqrt(s))) / s, t * time_factor, method='stehfest'))
        for t in _TIMES_YR[1:]
    ]
    return np.array([rock_C] + [rock_C - (rock_C - _INJECTION_C) * drop for drop in drops])


class MPFNumericalReservoirTestCase(BaseTestCase):

    def test_constant_heat_capacity_reproduces_gringarten(self):
        for rock_C, height, half_spacing, flow in (
            (400.0, 205.0, 4.91, _FLOW),
            (200.0, 174.64, 4.91, 60 / 250 / 174.64 / 2),
            (300.0, 100.0, 10.0, 40 / 60 / 100 / 2),
            (300.0, 300.0, 50.0, 40 / 20 / 300 / 2),
        ):
            with self.subTest(rock_C=rock_C, height=height, half_spacing=half_spacing):
                expected = _gringarten(rock_C, 5000.0, flow, height, half_spacing)
                actual = _solve(
                    rock_C,
                    31_000.0,
                    water_flow_kg_per_s_per_m=flow,
                    flow_length_m=height,
                    half_spacing_m=half_spacing,
                    water_heat_capacity_J_per_kg_per_K=5000.0,
                )
                np.testing.assert_allclose(actual, expected, atol=0.7)
                self.assertLess(np.sqrt(np.mean((actual - expected) ** 2)), 0.2)

    def test_thin_rock_reproduces_the_exact_equilibrium_solution(self):
        """
        Thin rock is always at the water's temperature, and the heat balance becomes the scalar conservation law
        rho c L dT/dt + G dh(T)/dx = 0. Its entropy solution for cold water entering hot rock is, at the outlet,
        the temperature that minimizes G h(T) - (H / t) rho c L T, jumps (shocks) included.
        """
        half_spacing = 0.25
        flow = _FLOW * half_spacing / _HALF_SPACING_M
        for rock_C, pressure_kPa in ((400.0, 31_000.0), (450.0, 33_800.0), (300.0, 24_600.0)):
            with self.subTest(rock_C=rock_C, pressure_kPa=pressure_kPa):
                T = np.linspace(_INJECTION_C, rock_C, 10_001)
                h = _water_enthalpy(T, pressure_kPa)
                exact = [rock_C] + [
                    T[
                        np.argmin(
                            flow * h - _HEIGHT_M / (t * _SECONDS_PER_YEAR) * _ROCK_HEAT_CAPACITY * half_spacing * T
                        )
                    ]
                    for t in _TIMES_YR[1:]
                ]
                actual = _solve(rock_C, pressure_kPa, half_spacing_m=half_spacing, water_flow_kg_per_s_per_m=flow)

                # Compared in heat per kilogram: a small shift of a jump in time is a large temperature difference
                error = np.abs(_water_enthalpy(actual, pressure_kPa) - np.interp(exact, T, h)) / (h[-1] - h[0])
                self.assertLess(float(np.mean(error)), 0.01)

    def test_water_carries_away_the_heat_of_the_rock(self):
        """Until the rock is cold, the water gains the heat the rock loses, whatever the heat capacity of water."""
        times_yr = np.linspace(0, 100, 2401)
        rock_heat_J_per_m = _ROCK_HEAT_CAPACITY * _HALF_SPACING_M * _HEIGHT_M
        for rock_C, pressure_kPa in ((200.0, 16_800.0), (400.0, 31_000.0), (450.0, 33_800.0)):
            with self.subTest(rock_C=rock_C):
                outlet = _solve(rock_C, pressure_kPa, times_yr=times_yr)
                self.assertAlmostEqual(_INJECTION_C, outlet[-1], delta=0.1)
                gain = _water_enthalpy(outlet, pressure_kPa) - _water_enthalpy(_INJECTION_C, pressure_kPa)
                carried = _FLOW * float(np.sum(0.5 * (gain[1:] + gain[:-1]) * np.diff(times_yr))) * _SECONDS_PER_YEAR
                self.assertAlmostEqual(1.0, carried / (rock_heat_J_per_m * (rock_C - _INJECTION_C)), delta=0.003)

    def test_finer_grid_gives_the_same_result(self):
        for rock_C, pressure_kPa in ((200.0, 16_800.0), (400.0, 31_000.0), (450.0, 33_800.0)):
            with self.subTest(rock_C=rock_C):
                coarse = _solve(rock_C, pressure_kPa)
                numerical_module._outlet_temperatures_C.cache_clear()
                with patch.multiple(numerical_module, _FLOW_SEGMENTS=400, _MAX_TIME_STEP_YR=1 / 48):
                    fine = _solve(rock_C, pressure_kPa)
                numerical_module._outlet_temperatures_C.cache_clear()
                np.testing.assert_allclose(coarse, fine, atol=0.5)

    def test_near_critical_water_cools_early_and_gradually(self):
        """At 400 C and 31 MPa the heat capacity at the rock temperature is about four times the average."""
        rock_C, pressure_kPa = 400.0, 31_000.0
        average = (_water_enthalpy(rock_C, pressure_kPa) - _water_enthalpy(_INJECTION_C, pressure_kPa)) / (
            rock_C - _INJECTION_C
        )
        steam_tables = _solve(rock_C, pressure_kPa)
        constant = _solve(rock_C, pressure_kPa, water_heat_capacity_J_per_kg_per_K=float(average))

        def first_year_below(outlet: np.ndarray, T_C: float) -> float:
            return float(_TIMES_YR[np.argmax(outlet < T_C)])

        self.assertLess(first_year_below(steam_tables, 399.0), 4.0)
        self.assertGreater(first_year_below(constant, 399.0), 10.0)
        # ... and ends warmer, because the same heat is spread over more time
        self.assertGreater(first_year_below(steam_tables, 100.0), first_year_below(constant, 100.0) + 3.0)

    def test_boiling_water_stays_at_the_saturation_temperature(self):
        """At a subcritical pressure the water that boils in the fractures leaves at the saturation temperature."""
        pressure_kPa = 10_000.0
        saturation_C = PropsSI('T', 'P', pressure_kPa * 1000.0, 'Q', 0, 'Water') - 273.15
        outlet = _solve(400.0, pressure_kPa)
        self.assertGreater(int(np.sum(np.abs(outlet - saturation_C) < 1.0)), 24)
        self.assertTrue(np.all(np.diff(outlet) < 0.01))

    def test_injection_temperature_must_be_below_rock_temperature(self):
        with self.assertRaises(ValueError) as e:
            _solve(60.0, 31_000.0)
        self.assertIn('injection temperature', str(e.exception))

    def _model(self, params: dict) -> Model:
        input_params = GeophiresInputParameters(
            from_file_path=self._get_test_file_path(Path('generic-egs-case.txt')), params=params
        )
        stash_cwd, stash_sys_argv = Path.cwd(), sys.argv
        sys.argv = ['', input_params.as_file_path()]
        try:
            model = Model(enable_geophires_logging_config=False)
            model.read_parameters()
            model.Calculate()
        finally:
            sys.argv = stash_sys_argv
            os.chdir(stash_cwd)
        return model

    def test_reservoir_model_10(self):
        """In liquid water far below the critical point the model agrees with Gringarten's to within a few percent."""
        params = {
            'Number of Fractures': 600,
            'Fracture Separation': 10,
            'Fracture Height': 1000,
            'Fracture Width': 1000,
        }
        gringarten = self._model({**params, 'Reservoir Model': 1}).reserv
        numerical = self._model({**params, 'Reservoir Model': 10}).reserv

        self.assertIsInstance(numerical, MPFNumericalReservoir)
        self.assertIs(numerical.resoption.value, ReservoirModel.MULTIPLE_PARALLEL_FRACTURES_NUMERICAL)
        self.assertEqual(numerical.Trock.value, numerical.Tresoutput.value[0])
        self.assertLess(numerical.Tresoutput.value[-1], 0.95 * numerical.Trock.value)  # it cools
        np.testing.assert_allclose(numerical.Tresoutput.value, gringarten.Tresoutput.value, rtol=0.05)

    def test_redrilling_when_the_heat_per_kilogram_falls(self):
        """With Redrilling Trigger Temperature 2, Maximum Drawdown limits the loss of heat, not of temperature."""
        params = {
            'Reservoir Model': 10,
            'Number of Fractures': 600,
            'Fracture Separation': 10,
            'Fracture Height': 1000,
            'Fracture Width': 1000,
            'Maximum Drawdown': 0.1,
        }

        def output(trigger: int):
            model = self._model({**params, 'Redrilling Trigger Temperature': trigger})
            heat = model.wellbores.reservoir_output_heat_J_per_kg(model)
            return model, np.asarray(model.reserv.Tresoutput.value) / model.reserv.Trock.value, heat / heat[0]

        by_temperature, temperature_1, heat_1 = output(1)
        by_heat, temperature_2, heat_2 = output(2)
        for model in (by_temperature, by_heat):
            self.assertGreaterEqual(model.wellbores.redrill.value, 1)

        # The last step before a redrill is the last one inside the limit
        self.assertTrue(0.9 <= temperature_1.min() < 0.91, temperature_1.min())
        self.assertTrue(0.9 <= heat_2.min() < 0.91, heat_2.min())
        # 10% of the temperature in C is more than 10% of the heat above the injection temperature
        self.assertLess(heat_1.min(), 0.89)

    def test_no_redrilling_shortly_before_the_end_of_the_plant_lifetime(self):
        """A last redrilling event with too little plant lifetime left is dropped and the others are spaced evenly."""
        params = {
            'Reservoir Model': 10,
            'Number of Fractures': 600,
            'Fracture Separation': 10,
            'Fracture Height': 1000,
            'Fracture Width': 1000,
            'Redrilling Trigger Temperature': 1,
            'Maximum Drawdown': 0.03,
        }
        min_remaining = 'Minimum Remaining Plant Lifetime for Redrilling'

        every = self._model(params)
        lifetime_yr = every.surfaceplant.plant_lifetime.value
        temperatures = np.asarray(every.reserv.Tresoutput.value)
        steps, redrills = len(temperatures), every.wellbores.redrill.value
        trigger = int(np.flatnonzero(np.diff(temperatures) > 1)[0]) + 1  # the temperature recovers at each redrill
        self.assertEqual(steps // trigger, redrills)
        remaining_yr = (steps - redrills * trigger) * lifetime_yr / steps

        kept = self._model({**params, min_remaining: remaining_yr * 0.9})
        self.assertEqual(redrills, kept.wellbores.redrill.value)
        np.testing.assert_array_equal(temperatures, kept.reserv.Tresoutput.value)

        dropped = self._model({**params, min_remaining: remaining_yr * 1.1})
        self.assertEqual(redrills - 1, dropped.wellbores.redrill.value)
        output = np.asarray(dropped.reserv.Tresoutput.value)
        self.assertEqual(steps, len(output))
        self.assertEqual(redrills - 1, np.count_nonzero(np.diff(output) > 1))

        # Wells at the end of their integrity life are redrilled however little of the plant lifetime is left
        integrity = {'Well Integrity Maximum Lifetime': trigger * lifetime_yr / steps}
        worn_out = self._model({**params, **integrity, min_remaining: remaining_yr * 1.1})
        self.assertEqual(redrills, worn_out.wellbores.redrill.value)

    def test_redrilling_and_report(self):
        example = self._get_test_file_path(Path('..', 'examples', 'example1.txt'))
        result = GeophiresXClient().get_geophires_result(
            GeophiresInputParameters(
                from_file_path=example,
                params={'Reservoir Model': 10, 'Maximum Drawdown': 0.02, 'Number of Fractures': 8},
            )
        )
        self.assertEqual(
            'Multiple Parallel Fractures Model (Gringarten with Variable Heat Capacity)',
            result.result['RESERVOIR PARAMETERS']['Reservoir Model'],
        )
        self.assertIn('Fracture separation', result.result['RESERVOIR PARAMETERS'])
        self.assertGreater(result.result['ENGINEERING PARAMETERS']['Number of times redrilling']['value'], 0)
