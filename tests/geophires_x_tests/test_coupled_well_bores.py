from __future__ import annotations

import importlib.util
import math
import os
import sys
import tempfile
import unittest
import uuid
import warnings
from pathlib import Path
from unittest.mock import patch

import numpy as np
import CoolProp.CoolProp as CP

from tests.base_test_case import BaseTestCase

# Ruff disabled because imports are order-dependent
# ruff: noqa: I001
from geophires_x.Model import Model
from geophires_x.MPFNumericalReservoir import MPFNumericalReservoir
from geophires_x.OptionList import CoupledWellboreInflowPropertyModel
from geophires_x.OptionList import CoupledWellborePlantPolicy
from geophires_x.OptionList import CoupledWellboreProductivityIndexReferenceFluid
from geophires_x.OptionList import CoupledWellborePumpEnvelope
from geophires_x.OptionList import CoupledWellborePumpPolicy
from geophires_x.OptionList import PlantType
import geophires_x.CoupledWellBores as coupled_well_bores_module
from geophires_x.CoupledWellBores import SUPERHOT_WELLBORE_INSTALL_HINT
from geophires_x.CoupledWellBores import CoupledWellBores
from geophires_x.SurfacePlantCoupledWellbore import SurfacePlantCoupledWellbore, PLANT_PATH_COST_TYPES
from geophires_x.SurfacePlantUtils import liquid_plant_correlation
from geophires_x.WellBores import WellPressureDrop
from geophires_x_client import GeophiresInputParameters
from geophires_x_client import GeophiresXClient
from geophires_x_client import GeophiresXResult

SUPERHOT_WELLBORE_AVAILABLE = importlib.util.find_spec('superhot_wellbore') is not None

_EXAMPLE_FILE = 'examples/example_SHR-4.txt'
_PUMPED_EXAMPLE_FILE = 'examples/example_SHR-6.txt'

# Keeps the secondary tests short: the thermal decline is solved at two points and interpolated in between.
_FAST_SOLVE = {'Coupled Wellbore Maximum Solve Points': 2}


def _synthetic_profile(times_yr, **fields):
    """
    A superhot-wellbore ProductionProfile with one identical, successful, solved time step per time (no physics),
    for tests of the GEOPHIRES bookkeeping around the client. Keyword arguments override TimestepResult fields.
    """
    from superhot_wellbore.client.config import CoupledWellboreRequest
    from superhot_wellbore.client.results import ProductionProfile, TimestepResult

    defaults = {
        'P_reservoir_MPa': 30.0,
        'T_reservoir_C': 450.0,
        'mass_flow_kgs': 60.0,
        'whp_MPa': 10.0,
        'T_wellhead_C': 317.0,
        'h_wellhead_MJkg': 2.77,
        'T_feedzone_C': 391.0,
        'h_feedzone_MJkg': 2.82,
        'P_bh_MPa': 18.5,
        'dP_reservoir_MPa': 11.5,
        'power_MWe': 32.0,
        'cycle': 'flash',
        'eta_utilization': 0.4,
        'exergy_rate_MW': 80.0,
        'wellhead_phase': 'single_phase_vapor',
        'self_flowing': True,
        'self_flow_whp_MPa': 10.0,
        'converged': True,
        'success': True,
        'solved': True,
    }
    defaults.update(fields)
    request = CoupledWellboreRequest.from_dict(
        {
            'name': 'synthetic',
            'reservoir': {'P_reservoir_MPa': 30.0, 'T_reservoir_C': 450.0},
            'well': {'depth_m': 3500},
            'operating': {'control': 'flow', 'mass_flow_kgs': defaults['mass_flow_kgs']},
        }
    )
    timesteps = [
        TimestepResult(time_yr=float(t), **{k: (list(v) if isinstance(v, list) else v) for k, v in defaults.items()})
        for t in times_yr
    ]
    return ProductionProfile(request=request, depth_m=3500.0, timesteps=timesteps)


class CoupledWellBoresTestCase(BaseTestCase):
    """
    Tests of the coupled wellbore model. The ones that solve the coupled model require the optional
    superhot-wellbore package and are skipped without it.
    """

    def _example_path(self) -> str:
        return self._get_test_file_path(Path('..', _EXAMPLE_FILE))

    def _model(self, params: dict | None = None, without: tuple[str, ...] = (), calculate: bool = True) -> Model:
        """
        Build, read and (optionally) calculate a model from the example input file, optionally overriding parameters
        (params) or removing them from the input (without).
        """
        example_path = self._example_path()
        if without:
            with open(example_path, encoding='utf-8') as f:
                lines = [line for line in f if line.split(',')[0].strip() not in without]
            example_path = os.path.join(tempfile.gettempdir(), f'example_SHR-4-{uuid.uuid4()!s}.txt')
            with open(example_path, 'w', encoding='utf-8') as f:
                f.writelines(lines)

        input_params = GeophiresInputParameters(from_file_path=example_path, params=params)

        stash_cwd = Path.cwd()
        stash_sys_argv = sys.argv
        sys.argv = ['', input_params.as_file_path()]
        try:
            model = Model(enable_geophires_logging_config=False)
            model.read_parameters()
            if calculate:
                model.Calculate()
        finally:
            sys.argv = stash_sys_argv
            os.chdir(stash_cwd)

        return model

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_reservoir_gives_up_the_heat_the_well_carries_away(self):
        """The heat per kilogram taken from the rock equals the enthalpy gain the coupled wellbore starts from."""
        for trock_gradient in (40, 107):
            with self.subTest(gradient=trock_gradient):
                model = self._model(
                    {'Gradient 1': trock_gradient, 'Reservoir Depth': 360 / trock_gradient, **_FAST_SOLVE}
                )
                initial = model.wellbores.coupled_profile.initial
                t_injection_c = model.wellbores.Tinj.value
                h_injection_kj_per_kg = (
                    CP.PropsSI('H', 'T', t_injection_c + 273.15, 'P', initial.P_reservoir_MPa * 1e6, 'Water') / 1000.0
                )

                reservoir_heat = model.reserv.cpwater.value * (model.reserv.Trock.value - t_injection_c) / 1000.0
                well_heat = initial.h_feedzone_MJkg * 1000.0 - h_injection_kj_per_kg
                self.assertAlmostEqual(well_heat, reservoir_heat, delta=0.002 * well_heat)

    def test_other_wellbore_models_keep_the_reservoir_heat_capacity(self):
        """Ramey's model leaves the reservoir model's single-temperature liquid heat capacity in place."""
        model = self._model(
            {'Production Wellbore Model': 1, 'Power Plant Type': 4, 'Production Flow Rate per Well': 60},
            without=('Production Wellhead Pressure',),
        )
        wellbores = model.wellbores
        t_injection_c = wellbores.Tinj.value - wellbores.tempgaininj.value
        t_mean_c = 0.55 * t_injection_c + 0.45 * model.reserv.Trock.value
        pressure_pa = model.reserv.hydrostatic_pressure().to('Pa').magnitude
        self.assertIsNone(wellbores.reservoir_water_heat_capacity_J_per_kg_per_K(model, t_injection_c))
        self.assertAlmostEqual(
            CP.PropsSI('C', 'T', t_mean_c + 273.15, 'P', pressure_pa, 'Water'), model.reserv.cpwater.value, places=3
        )

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_warns_about_a_constant_heat_capacity_near_the_critical_pressure(self):
        """Gringarten's model is warned about where the heat capacity of water peaks; the numerical one is not."""
        hot = {'Gradient 1': 107, 'Reservoir Depth': 3.66, **_FAST_SOLVE}
        cooler = {'Gradient 1': 55, 'Reservoir Depth': 4.5, 'Production Flow Rate per Well': 60, **_FAST_SOLVE}
        for params, reservoir_model, expect_warning in ((hot, 1, True), (hot, 10, False), (cooler, 1, False)):
            with self.subTest(params=params, reservoir_model=reservoir_model):
                model = self._model({**params, 'Reservoir Model': reservoir_model}, calculate=False)
                model.reserv.Calculate(model)
                with patch('builtins.print') as printed:
                    model.wellbores._warn_if_heat_capacity_varies(
                        model, model.wellbores.initial_reservoir_pressure_kPa(model) / 1000.0
                    )
                messages = ' '.join(str(call.args[0]) for call in printed.call_args_list)
                self.assertEqual(expect_warning, 'assumes a constant water heat capacity' in messages)

    def test_wellbore_model_selection(self):
        """The flag swaps in the superhot well bores without needing the optional dependency at construction."""
        stash_sys_argv = sys.argv
        try:
            sys.argv = ['', GeophiresInputParameters({'Production Wellbore Model': 2}).as_file_path()]
            model = Model(enable_geophires_logging_config=False)
            self.assertIsInstance(model.wellbores, CoupledWellBores)

            sys.argv = ['', GeophiresInputParameters({'Production Wellbore Model': 1}).as_file_path()]
            model = Model(enable_geophires_logging_config=False)
            self.assertNotIsInstance(model.wellbores, CoupledWellBores)

            sys.argv = [
                '',
                GeophiresInputParameters(
                    {'Production Wellbore Model': 2, 'Reservoir Model': 8, 'Is AGS': True}
                ).as_file_path(),
            ]
            with self.assertRaises(ValueError) as cm:
                Model(enable_geophires_logging_config=False)
            self.assertIn('cannot be combined', str(cm.exception))
        finally:
            sys.argv = stash_sys_argv

    def test_missing_dependency_is_reported_clearly(self):
        """Without superhot-wellbore, reading parameters fails with an installation hint rather than later."""
        import geophires_x.CoupledWellBores as module

        original_import = module._import_coupled_wellbore_client

        def _unavailable():
            raise ImportError(SUPERHOT_WELLBORE_INSTALL_HINT)

        module._import_coupled_wellbore_client = _unavailable
        try:
            with self.assertRaises(ImportError) as cm:
                self._model(calculate=False)
        finally:
            module._import_coupled_wellbore_client = original_import

        self.assertIn('pip install', str(cm.exception))

    def test_superhot_wellbore_release_is_named_consistently(self):
        """setup.py, the installation hint and the documentation all name the same superhot-wellbore release tag."""
        from geophires_x.CoupledWellBores import SUPERHOT_WELLBORE_RELEASE

        repo = Path(__file__).resolve().parents[2]
        self.assertRegex(SUPERHOT_WELLBORE_RELEASE, r'^v\d+\.\d+\.\d+$')
        pinned = f'superhot-wellbore/@{SUPERHOT_WELLBORE_RELEASE}#egg=superhot-wellbore'
        self.assertIn(pinned, (repo / 'setup.py').read_text(encoding='utf-8'))
        install = f'superhot-wellbore.git@{SUPERHOT_WELLBORE_RELEASE}'
        self.assertIn(install, SUPERHOT_WELLBORE_INSTALL_HINT)
        self.assertIn(install, coupled_well_bores_module.__doc__)
        self.assertIn(install, (repo / 'docs' / 'Coupled-Wellbore-Model.md').read_text(encoding='utf-8'))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_example_couples_fractured_reservoir_and_superhot_wellbore(self):
        model = self._model()
        reserv = model.reserv
        wellbores: CoupledWellBores = model.wellbores
        profile = wellbores.coupled_profile

        self.assertIsInstance(reserv, MPFNumericalReservoir)
        self.assertIsNotNone(profile)
        self.assertEqual(len(profile.timesteps), len(reserv.timevector.value))
        self.assertEqual(profile.n_failed, 0)

        # Reservoir state and inflow geometry assembled from the standard GEOPHIRES parameters
        self.assertAlmostEqual(reserv.Trock.value, 450.0, delta=0.1)
        self.assertAlmostEqual(profile.request.reservoir.P_reservoir_MPa, 30.0, delta=1e-6)
        self.assertAlmostEqual(profile.request.reservoir.T_reservoir_C, reserv.Trock.value, delta=1e-9)
        self.assertAlmostEqual(profile.depth_m, 3500.0, delta=1e-9)
        self.assertAlmostEqual(profile.request.well.diameter_m, 0.217, delta=1e-3)
        self.assertAlmostEqual(wellbores.drainage_radius_m, 500.0, delta=15.0)  # per-well share of the fracture volume
        self.assertAlmostEqual(wellbores.transmissivity_md_m, 1000.0, delta=50.0)  # from Productivity Index 0.35
        self.assertEqual(profile.request.operating.control, 'flow')

        # Initial operating point: the flow rate delivering the 10 MPa target wellhead pressure, then held constant
        first = profile.initial
        self.assertGreater(first.mass_flow_kgs, 0)
        self.assertAlmostEqual(first.whp_MPa, 10.0, delta=0.5)
        self.assertAlmostEqual(wellbores.prodwellflowrate.value, first.mass_flow_kgs, delta=1e-9)
        flows = np.array(profile.mass_flow_kgs)
        self.assertAlmostEqual(float(np.max(flows) - np.min(flows)), 0.0, delta=1e-9)
        self.assertLess(first.T_wellhead_C, first.T_feedzone_C)
        self.assertLess(first.T_feedzone_C, reserv.Trock.value)

        # The far-field decline (with redrilling, as in Fervo_Project_Cape-6) drives the superhot solves; the
        # wellhead pressure and temperature respond with the flow held
        self.assertAlmostEqual(reserv.Tresoutput.value[0], reserv.Trock.value, delta=1e-9)
        self.assertGreater(wellbores.redrill.value, 0)
        self.assertLess(np.min(reserv.Tresoutput.value), 0.95 * reserv.Trock.value)
        np.testing.assert_allclose(profile.T_reservoir_C, reserv.Tresoutput.value)
        # With the flow held, the wellhead pressure rises as the cooler fluid gets denser. The stream turns two-phase,
        # so its temperature follows the saturation temperature up while its enthalpy falls.
        self.assertGreater(np.max(profile.whp_MPa) - np.min(profile.whp_MPa), 0.05)
        self.assertLess(np.min(profile.h_wellhead_MJkg), first.h_wellhead_MJkg - 0.1)
        self.assertLess(np.min(wellbores.coupled_feedzone_temperature.value), first.T_feedzone_C)

        # Production well state reported through the standard well bore outputs
        self.assertFalse(wellbores.rameyoptionprod.value)
        self.assertFalse(wellbores.productionwellpumping.value)
        self.assertFalse(wellbores.impedancemodelused.value)
        # Self-flowing throughout: the production pump stage leaves the well and the pumping power untouched
        self.assertFalse(profile.any_pumped)
        self.assertTrue(all(not ts.pumped for ts in profile.timesteps))
        np.testing.assert_allclose(wellbores.PumpingPower.value, wellbores.PumpingPowerInj.value)
        self.assertEqual(float(np.max(wellbores.PumpingPowerProd.value)), 0.0)
        self.assertEqual(wellbores.pumpdepth.value, 0.0)
        self.assertEqual(wellbores.coupled_self_flowing_fraction.value, 1.0)
        # Every phase over the plant lifetime, most frequent first: this well is vapor-dominated but crosses into
        # two-phase as the reservoir declines.
        self.assertEqual(wellbores.coupled_wellhead_phase.value, 'single_phase_vapor, two_phase')
        self.assertEqual(wellbores.coupled_pump_flags.value, '')
        self.assertAlmostEqual(
            wellbores.coupled_self_flow_wellhead_pressure.value[0], first.whp_MPa * 1000.0, delta=1e-6
        )
        np.testing.assert_allclose(wellbores.ProducedTemperature.value, profile.production_temperature_C)
        np.testing.assert_allclose(
            wellbores.ProdTempDrop.value, np.array(reserv.Tresoutput.value) - np.array(profile.production_temperature_C)
        )
        np.testing.assert_allclose(wellbores.Pprodwellhead.value, np.array(profile.whp_MPa) * 1000.0)
        np.testing.assert_allclose(wellbores.DPReserv.value, np.array(profile.dP_reservoir_MPa) * 1000.0)
        self.assertAlmostEqual(wellbores.ppwellhead.value, first.whp_MPa * 1000.0, delta=1e-6)
        np.testing.assert_allclose(wellbores.production_reservoir_pressure.value, 30000.0)

        # Coupled wellbore model outputs
        self.assertTrue(np.all(np.isfinite(wellbores.coupled_feedzone_temperature.value)))
        self.assertTrue(np.all(wellbores.coupled_bottomhole_pressure.value < 30000.0))
        self.assertTrue(np.all(wellbores.coupled_gross_power.value > 0))

        # Coupled Wellbore Power Cycle plant: electricity from the coupled-wellbore cycle, derated by the parasitic load
        plant = model.surfaceplant
        self.assertIsInstance(plant, SurfacePlantCoupledWellbore)
        self.assertEqual(plant.coupled_power_cycle.value, 'flash')
        self.assertTrue(plant.coupled_cycle_is_flash)
        self.assertIs(plant.plant_policy.value, CoupledWellborePlantPolicy.CYCLE_ONLY)
        self.assertEqual(plant.coupled_plant_path_output.value, 'coupled_wellbore_flash')
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SINGLE_FLASH)
        nprod = wellbores.nprod.value
        gross = np.array(profile.power_MWe)
        np.testing.assert_allclose(plant.ElectricityProduced.value, nprod * gross * (1 - plant.parasitic_load.value))
        np.testing.assert_allclose(wellbores.coupled_gross_power.value, gross)
        np.testing.assert_allclose(plant.Availability.value, np.array(profile.exergy_rate_MW) / first.mass_flow_kgs)
        self.assertGreater(plant.ElectricityProduced.value[0], 0)
        # Enthalpy-based heat extraction exceeds the liquid-water cp estimate for a steam-dominated wellhead stream
        cp_based_MW = (
            nprod * first.mass_flow_kgs * reserv.cpwater.value * (first.T_wellhead_C - wellbores.Tinj.value) / 1e6
        )
        self.assertGreater(plant.HeatExtracted.value[0], cp_based_MW)
        self.assertGreater(plant.FirstLawEfficiency.value[0], 0.1)
        self.assertLess(plant.FirstLawEfficiency.value[0], 0.3)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_prescribed_flow_rate(self):
        model = self._model(
            {'Production Flow Rate per Well': 40, **_FAST_SOLVE}, without=('Production Wellhead Pressure',)
        )
        wellbores: CoupledWellBores = model.wellbores
        profile = wellbores.coupled_profile

        self.assertEqual(profile.request.operating.control, 'flow')
        self.assertAlmostEqual(profile.initial.mass_flow_kgs, 40.0, delta=1e-9)
        self.assertAlmostEqual(wellbores.prodwellflowrate.value, 40.0, delta=1e-9)
        self.assertGreater(profile.initial.whp_MPa, 10.0)  # less flow than the 10 MPa solution, so higher pressure
        self.assertAlmostEqual(wellbores.ppwellhead.value, profile.initial.whp_MPa * 1000.0, delta=1e-6)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_flow_rate_and_wellhead_pressure_are_mutually_exclusive_without_a_pump(self):
        with self.assertRaises(ValueError) as cm:
            self._model({'Production Flow Rate per Well': 40, 'Coupled Wellbore Pump Policy': 'never'})
        self.assertIn('not both', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_prescribed_flow_rate_with_wellhead_pressure_is_the_pump_set_point(self):
        """With the pump enabled, both may be given: the flow rate is prescribed and the pressure is pumped to."""
        model = self._model({'Production Flow Rate per Well': 40, **_FAST_SOLVE})
        wellbores: CoupledWellBores = model.wellbores
        profile = wellbores.coupled_profile

        self.assertEqual(profile.request.operating.control, 'flow')
        self.assertAlmostEqual(profile.request.pump.target_whp_MPa, 10.0, delta=1e-9)
        self.assertEqual(profile.request.pump.mode, 'auto')
        # 40 kg/s self-flows above the 10 MPa set point, so no pump is needed
        self.assertGreater(profile.initial.whp_MPa, 10.0)
        self.assertFalse(profile.any_pumped)
        self.assertFalse(wellbores.productionwellpumping.value)

    def test_invalid_pump_parameters_are_rejected(self):
        for params, choices in (
            ({'Coupled Wellbore Pump Policy': 'sometimes'}, '1 (never), 2 (auto), 3 (always)'),
            ({'Coupled Wellbore Pump Policy': 0}, '1 (never), 2 (auto), 3 (always)'),
            ({'Coupled Wellbore Pump Envelope': 'ignore'}, '1 (flag), 2 (enforce), 3 (omit)'),
            ({'Coupled Wellbore Pump Envelope': 4}, '1 (flag), 2 (enforce), 3 (omit)'),
            (
                {'Coupled Wellbore Inflow Property Model': 'downstream'},
                '1 (pseudo-pressure), 2 (pseudo-pressure-isothermal), 3 (upstream)',
            ),
            (
                {'Coupled Wellbore Inflow Property Model': 4},
                '1 (pseudo-pressure), 2 (pseudo-pressure-isothermal), 3 (upstream)',
            ),
            (
                {'Coupled Wellbore Productivity Index Reference Fluid': 'steam'},
                '1 (reservoir-fluid), 2 (liquid-water)',
            ),
            (
                {'Coupled Wellbore Productivity Index Reference Fluid': 3},
                '1 (reservoir-fluid), 2 (liquid-water)',
            ),
        ):
            with self.subTest(params=params):
                with self.assertRaises(ValueError) as cm:
                    self._model(params, calculate=False)
                self.assertIn(f'must be one of {choices}', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_policy_parameters_are_read_by_number_or_by_name(self):
        """
        The policies are numbered, as GEOPHIRES options are. Their names are read too: inputs written for GEOPHIRES
        3.22.0, where these parameters were strings, give them by name.
        """
        model = self._model(calculate=False)
        self.assertIs(model.wellbores.production_pump.value, CoupledWellborePumpPolicy.AUTO)
        self.assertIs(model.wellbores.production_pump_envelope.value, CoupledWellborePumpEnvelope.FLAG)
        # The example names cycle-only, by its number. The default is correlation-first.
        self.assertIs(model.surfaceplant.plant_policy.value, CoupledWellborePlantPolicy.CYCLE_ONLY)
        self.assertIs(
            self._model(without=('Coupled Wellbore Plant Policy',), calculate=False).surfaceplant.plant_policy.value,
            CoupledWellborePlantPolicy.CORRELATION_FIRST,
        )
        self.assertIs(model.wellbores.inflow_property_model.value, CoupledWellboreInflowPropertyModel.PSEUDO_PRESSURE)
        self.assertIs(
            model.wellbores.productivity_index_reference_fluid.value,
            CoupledWellboreProductivityIndexReferenceFluid.RESERVOIR_FLUID,
        )

        for name, parameter, member in (
            (
                'Coupled Wellbore Inflow Property Model',
                lambda m: m.wellbores.inflow_property_model,
                CoupledWellboreInflowPropertyModel.UPSTREAM,
            ),
            (
                'Coupled Wellbore Productivity Index Reference Fluid',
                lambda m: m.wellbores.productivity_index_reference_fluid,
                CoupledWellboreProductivityIndexReferenceFluid.LIQUID_WATER,
            ),
            ('Coupled Wellbore Pump Policy', lambda m: m.wellbores.production_pump, CoupledWellborePumpPolicy.ALWAYS),
            (
                'Coupled Wellbore Pump Envelope',
                lambda m: m.wellbores.production_pump_envelope,
                CoupledWellborePumpEnvelope.OMIT,
            ),
            (
                'Coupled Wellbore Plant Policy',
                lambda m: m.surfaceplant.plant_policy,
                CoupledWellborePlantPolicy.BEST_OUTPUT,
            ),
        ):
            for given in (member.int_value, f'{member.int_value}.0', member.value, f' {member.value.upper()}'):
                with self.subTest(parameter=name, given=given):
                    model = self._model({name: given}, calculate=False)
                    self.assertIs(parameter(model).value, member)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_pump_policy_names_are_the_ones_superhot_wellbore_takes(self):
        """They are passed to superhot-wellbore as they are."""
        client = coupled_well_bores_module._import_coupled_wellbore_client()
        self.assertEqual(tuple(it.value for it in CoupledWellborePumpPolicy), tuple(client.PUMP_MODES))
        self.assertEqual(tuple(it.value for it in CoupledWellborePumpEnvelope), tuple(client.PUMP_ENVELOPES))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_inflow_property_model_names_are_the_ones_superhot_wellbore_takes(self):
        """They are passed to superhot-wellbore with underscores for their hyphens."""
        from superhot_wellbore.client.config import INFLOW_PROPERTY_MODES

        self.assertEqual(
            {it.value.replace('-', '_') for it in CoupledWellboreInflowPropertyModel}, set(INFLOW_PROPERTY_MODES)
        )

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_inflow_property_model(self):
        """
        The example's superhot fluid expands on its way to the well. Integrated along that path, its density and
        mobility give less flow at the target wellhead pressure than the Productivity Index would at the same
        drawdown; taken at the denser upstream state of Scott (2026), they give more. The well delivers the least
        when the path is isothermal, the fluid then expanding the most.
        """
        productivity_index = 0.35  # kg/s/bar, the example's
        flow_rate_kgs = {}
        for inflow_property_model in CoupledWellboreInflowPropertyModel:
            with self.subTest(inflow_property_model=inflow_property_model.value):
                model = self._model(
                    {'Coupled Wellbore Inflow Property Model': inflow_property_model.int_value, **_FAST_SOLVE}
                )
                profile = model.wellbores.coupled_profile
                self.assertEqual(
                    profile.request.reservoir.inflow_properties, inflow_property_model.value.replace('-', '_')
                )
                self.assertAlmostEqual(model.wellbores.transmissivity_md_m, 1000.0, delta=50.0)

                first = profile.initial
                flow_rate_kgs[inflow_property_model.value] = first.mass_flow_kgs
                effective_productivity_index = first.mass_flow_kgs / (first.dP_reservoir_MPa * 10.0)
                if inflow_property_model is CoupledWellboreInflowPropertyModel.UPSTREAM:
                    self.assertGreater(effective_productivity_index, 1.5 * productivity_index)
                else:
                    self.assertLess(effective_productivity_index, 0.9 * productivity_index)

        self.assertAlmostEqual(flow_rate_kgs['pseudo-pressure'], 44.8, delta=0.1)
        self.assertAlmostEqual(flow_rate_kgs['pseudo-pressure-isothermal'], 37.7, delta=0.1)
        self.assertAlmostEqual(flow_rate_kgs['upstream'], 71.4, delta=0.1)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_convective_acceleration(self):
        """
        The momentum equation includes the convective acceleration term by default. At a prescribed flow rate it lowers
        the wellhead pressure, by more the faster the steam and the lower its pressure, and leaves the inflow alone.
        """
        parameter = 'Coupled Wellbore Convective Acceleration'

        def _initial(flow_rate_kgs: float, **params):
            model = self._model(
                {
                    'Production Flow Rate per Well': flow_rate_kgs,
                    'Coupled Wellbore Feedzone Transmissivity': 3000,
                    **params,
                    **_FAST_SOLVE,
                },
                without=('Production Wellhead Pressure',),
            )
            self.assertEqual(
                model.wellbores.coupled_profile.request.well.convective_acceleration, params.get(parameter, True)
            )
            return model.wellbores.coupled_profile.initial

        drop_kPa = {}
        for flow_rate_kgs in (40.0, 90.0):
            with_term = _initial(flow_rate_kgs)
            without = _initial(flow_rate_kgs, **{parameter: False})
            self.assertAlmostEqual(with_term.P_bh_MPa, without.P_bh_MPa, delta=1e-9)
            drop_kPa[flow_rate_kgs] = (without.whp_MPa - with_term.whp_MPa) * 1000.0

        # 1.3 kPa of 20.8 MPa at 40 kg/s, 91 kPa of 8.9 MPa at 90 kg/s
        self.assertAlmostEqual(drop_kPa[40.0], 1.3, delta=0.5)
        self.assertAlmostEqual(drop_kPa[90.0], 91.0, delta=10.0)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_power_cycle_pressures(self):
        """
        The flash pressure and the working-fluid pressure of the coupled-wellbore power cycle are 1 MPa unless given.
        The example's 10 MPa wellhead of nearly saturated steam yields a fifth more in a flash cycle at 4 MPa.
        """
        flash_pressure = 'Coupled Wellbore Power Cycle Flash Pressure'
        working_fluid_pressure = 'Coupled Wellbore Power Cycle Working Fluid Pressure'

        def _solved(params: dict):
            profile = self._model({**params, **_FAST_SOLVE}).wellbores.coupled_profile
            return profile.request.power_cycle, profile.initial

        power_cycle, initial = _solved({})
        self.assertEqual((power_cycle.P_flash_MPa, power_cycle.P_wf_MPa), (1.0, 1.0))
        self.assertEqual(initial.cycle, 'flash')

        raised_power_cycle, raised = _solved({flash_pressure: 4000, working_fluid_pressure: 6000})
        self.assertEqual((raised_power_cycle.P_flash_MPa, raised_power_cycle.P_wf_MPa), (4.0, 6.0))
        self.assertEqual(raised.cycle, 'flash')
        self.assertAlmostEqual(raised.whp_MPa, initial.whp_MPa, delta=1e-9)
        self.assertAlmostEqual(raised.power_MWe / initial.power_MWe, 1.22, delta=0.01)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_no_fixed_power_cycle_pressure_suits_every_wellhead(self):
        """
        Why the two power cycle pressures are 1 MPa by default (documentation, 2.4 and R10). With both at 4 MPa the
        cycle makes more from a steam-rich or supercritical wellhead at high pressure, less from a wet wellhead or
        from superheated steam at low pressure, and nothing from a two-phase wellhead below 4 MPa. The flash cycle's
        turbine exhaust is at the package's minimum steam quality with the separator near 1 MPa.
        """
        from superhot_wellbore.power_cycle import DEFAULT_POWER_PARAMS, power_cycle_analysis

        def _enthalpy_MJkg(pressure_MPa: float, **state) -> float:
            ((name, value),) = state.items()
            return CP.PropsSI('H', 'P', pressure_MPa * 1e6, name, value, 'Water') / 1e6

        def _cycle(whp_MPa: float, h_MJkg: float, cycle_pressure_MPa: float) -> dict:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)
                return power_cycle_analysis(
                    {'mass_flow_kgs': 1.0, 'whp_MPa': whp_MPa, 'h_surface_MJkg': h_MJkg},
                    {'P_flash_MPa': cycle_pressure_MPa, 'P_wf_MPa': cycle_pressure_MPa, 'T_reject_C': 50.0},
                )

        def _gain(whp_MPa: float, **state) -> float:
            h_MJkg = _enthalpy_MJkg(whp_MPa, **state)
            return _cycle(whp_MPa, h_MJkg, 4.0)['power_MWe'] / _cycle(whp_MPa, h_MJkg, 1.0)['power_MWe'] - 1.0

        # More from steam-rich and supercritical wellheads at high pressure.
        self.assertAlmostEqual(_gain(6.0, Q=0.6), 0.12, delta=0.01)
        self.assertAlmostEqual(_gain(10.0, Q=1.0), 0.22, delta=0.01)
        self.assertAlmostEqual(_gain(21.2, T=389.0 + 273.15), 0.15, delta=0.01)
        self.assertAlmostEqual(_gain(25.0, T=450.0 + 273.15), 0.17, delta=0.01)

        # Less from a wet wellhead, where less steam separates at the higher pressure.
        self.assertAlmostEqual(_gain(6.0, Q=0.1), -0.32, delta=0.01)

        # Much less from superheated steam that condenses below the working fluid's boiling temperature (250 degC).
        self.assertLess(_gain(2.0, T=300.0 + 273.15), -0.9)
        self.assertLess(_gain(3.0, T=300.0 + 273.15), -0.9)

        # Nothing from a two-phase wellhead below the flash pressure.
        wet_3_MPa = _enthalpy_MJkg(3.0, Q=0.1)
        self.assertGreater(_cycle(3.0, wet_3_MPa, 1.0)['power_MWe'], 0.1)
        self.assertFalse(_cycle(3.0, wet_3_MPa, 4.0)['success'])

        # The flash cycle expands saturated steam from the separator, so its exhaust depends on the separator
        # pressure alone: at the minimum steam quality near 1 MPa, wetter above.
        steam_10_MPa = _enthalpy_MJkg(10.0, Q=1.0)
        minimum_exit_quality = DEFAULT_POWER_PARAMS['x_exit_min']
        self.assertEqual(minimum_exit_quality, 0.85)
        self.assertAlmostEqual(_cycle(10.0, steam_10_MPa, 1.0)['x_exit'], 0.853, delta=0.001)
        self.assertLess(_cycle(10.0, steam_10_MPa, 1.25)['x_exit'], minimum_exit_quality)
        self.assertAlmostEqual(_cycle(10.0, steam_10_MPa, 4.0)['x_exit'], 0.81, delta=0.005)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_skin_factor(self):
        """
        A skin factor is added to ln(r_e / r_w). Given a transmissivity, a damaged well (positive skin) delivers less
        at the target wellhead pressure and a stimulated one more. Given a Productivity Index the well delivers the
        same, because the index is that of the well with its skin: the transmissivity it implies changes instead, in
        proportion to ln(r_e / r_w) + S.
        """
        transmissivity = {'Coupled Wellbore Feedzone Transmissivity': 1000}

        def _solved(params: dict):
            model = self._model({**params, **_FAST_SOLVE})
            wellbores: CoupledWellBores = model.wellbores
            self.assertEqual(
                wellbores.coupled_profile.request.reservoir.skin, params.get('Coupled Wellbore Skin Factor', 0.0)
            )
            log_term = np.log(wellbores.drainage_radius_m / wellbores._wellbore_radius_m())
            return wellbores.coupled_profile.initial.mass_flow_kgs, wellbores.transmissivity_md_m, log_term

        flow_rate_kgs, _, _ = _solved(transmissivity)
        damaged_flow_rate_kgs, _, _ = _solved({**transmissivity, 'Coupled Wellbore Skin Factor': 5.0})
        stimulated_flow_rate_kgs, _, _ = _solved({**transmissivity, 'Coupled Wellbore Skin Factor': -5.0})
        self.assertAlmostEqual(flow_rate_kgs, 44.8, delta=0.1)
        self.assertAlmostEqual(damaged_flow_rate_kgs, 30.4, delta=0.1)
        self.assertAlmostEqual(stimulated_flow_rate_kgs, 79.8, delta=0.1)

        index_flow_rate_kgs, index_transmissivity_md_m, log_term = _solved({})
        skin_flow_rate_kgs, skin_transmissivity_md_m, _ = _solved({'Coupled Wellbore Skin Factor': 5.0})
        self.assertAlmostEqual(skin_flow_rate_kgs, index_flow_rate_kgs, delta=1e-6)
        self.assertAlmostEqual(
            skin_transmissivity_md_m / index_transmissivity_md_m, (log_term + 5.0) / log_term, delta=1e-9
        )

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_skin_factor_must_leave_an_inflow_resistance(self):
        with self.assertRaises(ValueError) as cm:
            self._model({'Coupled Wellbore Skin Factor': -9.0, **_FAST_SOLVE})
        self.assertIn('Coupled Wellbore Skin Factor of -9 leaves no inflow resistance', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_productivity_index_reference_fluid(self):
        """
        A Productivity Index for a liquid-water well corresponds to a lower transmissivity than the same index for the
        example's supercritical reservoir fluid, in the ratio of the two fluids' kinematic viscosities, and the well
        delivers less. The run warns when the reservoir fluid is not liquid and the input does not say which fluid
        the index refers to.
        """
        reference_fluid = 'Coupled Wellbore Productivity Index Reference Fluid'
        warning = 'which is not liquid water'

        def _solved(params: dict):
            # The example says which fluid its index refers to; the cases here say so themselves, or not at all.
            with patch('builtins.print') as printed:
                model = self._model({**params, **_FAST_SOLVE}, without=(reference_fluid,))
            warned = any(warning in str(call.args[0]) for call in printed.call_args_list if call.args)
            return model.wellbores.transmissivity_md_m, model.wellbores.coupled_profile.initial.mass_flow_kgs, warned

        transmissivity_md_m, flow_rate_kgs, warned = _solved({})
        self.assertAlmostEqual(transmissivity_md_m, 999.2, delta=0.1)
        self.assertTrue(warned)

        self.assertEqual(_solved({reference_fluid: 1}), (transmissivity_md_m, flow_rate_kgs, False))

        liquid_transmissivity_md_m, liquid_flow_rate_kgs, warned = _solved({reference_fluid: 2})
        self.assertFalse(warned)
        self.assertAlmostEqual(liquid_flow_rate_kgs, 36.2, delta=0.1)

        def _kinematic_viscosity(temperature_C: float) -> float:
            return CP.PropsSI('V', 'T', temperature_C + 273.15, 'P', 30e6, 'Water') / CP.PropsSI(
                'D', 'T', temperature_C + 273.15, 'P', 30e6, 'Water'
            )

        self.assertAlmostEqual(
            liquid_transmissivity_md_m / transmissivity_md_m,
            _kinematic_viscosity(200.0) / _kinematic_viscosity(450.0),
            delta=1e-3,
        )

        hotter_transmissivity_md_m, _, _ = _solved(
            {reference_fluid: 2, 'Coupled Wellbore Productivity Index Reference Temperature': 300}
        )
        self.assertAlmostEqual(
            hotter_transmissivity_md_m / transmissivity_md_m,
            _kinematic_viscosity(300.0) / _kinematic_viscosity(450.0),
            delta=1e-3,
        )

        # A transmissivity needs no reference fluid.
        self.assertFalse(_solved({'Coupled Wellbore Feedzone Transmissivity': 1000})[2])

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_liquid_reservoir_needs_no_productivity_index_reference_fluid(self):
        """The pumped example's reservoir fluid is liquid water, so its Productivity Index is not warned about."""
        with patch('builtins.print') as printed:
            self._pumped_model(_FAST_SOLVE)
        self.assertFalse(
            any('which is not liquid water' in str(call.args[0]) for call in printed.call_args_list if call.args)
        )

    # ------------------------------------------------------------------------------------------------------------
    # Production pump
    # ------------------------------------------------------------------------------------------------------------

    def _pumped_model(self, params: dict | None = None, calculate: bool = True) -> Model:
        stash = self._example_path
        self._example_path = lambda: self._get_test_file_path(Path('..', _PUMPED_EXAMPLE_FILE))
        try:
            return self._model(params, calculate=calculate)
        finally:
            self._example_path = stash

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_wellhead_pressure_below_the_floor_is_pumped_to_the_floor(self):
        """
        A Production Wellhead Pressure below Coupled Wellbore Minimum Self-Flow Wellhead Pressure does not take a
        pumped well below that floor: the well is pumped to the floor, and the run warns.
        """
        warning = 'is below Coupled Wellbore Minimum Self-Flow Wellhead Pressure'

        def _solved(params: dict):
            with patch('builtins.print') as printed:
                model = self._pumped_model({**params, **_FAST_SOLVE})
            warned = any(warning in str(call.args[0]) for call in printed.call_args_list if call.args)
            return model.wellbores, warned

        wellbores, warned = _solved({'Production Wellhead Pressure': 500})
        self.assertTrue(warned)
        self.assertTrue(all(ts.pumped for ts in wellbores.coupled_profile.timesteps))
        np.testing.assert_allclose(wellbores.Pprodwellhead.value, 1000.0, atol=15.0)

        # Above the floor, the given pressure is the pumped wellhead pressure
        wellbores, warned = _solved({'Production Wellhead Pressure': 2500})
        self.assertFalse(warned)
        np.testing.assert_allclose(wellbores.Pprodwellhead.value, 2500.0, atol=15.0)

        # With the floor lowered, a pumped well is delivered below 1 MPa
        wellbores, warned = _solved(
            {'Production Wellhead Pressure': 500, 'Coupled Wellbore Minimum Self-Flow Wellhead Pressure': 400}
        )
        self.assertFalse(warned)
        np.testing.assert_allclose(wellbores.Pprodwellhead.value, 500.0, atol=15.0)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_pumped_liquid_well(self):
        """
        example_SHR-6: a 200 C well at 5.12 km that cannot lift 60 kg/s to the surface is pumped from about 600 m,
        delivers a liquid wellhead to the ORC correlation, and the pumping power and pump cost reach the economics.
        """
        model = self._pumped_model()
        wellbores: CoupledWellBores = model.wellbores
        plant: SurfacePlantCoupledWellbore = model.surfaceplant
        profile = wellbores.coupled_profile
        nprod = int(wellbores.nprod.value)
        first = profile.initial

        self.assertTrue(profile.any_pumped)
        self.assertTrue(all(ts.pumped for ts in profile.timesteps))
        self.assertTrue(wellbores.productionwellpumping.value)
        self.assertGreater(float(np.max(wellbores.PumpingPowerProd.value)), 0.0)
        np.testing.assert_allclose(wellbores.PumpingPowerProd.value, nprod * np.array(profile.pump_power_MWe))
        np.testing.assert_allclose(
            wellbores.PumpingPower.value, np.array(wellbores.PumpingPowerInj.value) + wellbores.PumpingPowerProd.value
        )
        self.assertGreaterEqual(wellbores.pumpdepth.value, 500.0)
        self.assertLessEqual(wellbores.pumpdepth.value, 700.0)
        self.assertEqual(wellbores.pumpdepth.value, float(np.max(profile.pump_depth_m)))
        self.assertEqual(wellbores.coupled_pump_depth.value, wellbores.pumpdepth.value)
        self.assertGreaterEqual(wellbores.DPProdWell.value[0], 4500.0)
        self.assertLessEqual(wellbores.DPProdWell.value[0], 6500.0)
        np.testing.assert_allclose(wellbores.DPProdWell.value, np.array(profile.dP_pump_MPa) * 1000.0)
        np.testing.assert_allclose(wellbores.coupled_pump_power.value, profile.pump_power_MWe)

        # Pumped liquid wellhead just above its vapor pressure (NPSH margin), a little cooler than the intake
        self.assertGreaterEqual(wellbores.ProducedTemperature.value[0], 185.0)
        self.assertLessEqual(wellbores.ProducedTemperature.value[0], 195.0)
        P_sat_intake_kPa = CP.PropsSI('P', 'T', first.T_pump_intake_C + 273.15, 'Q', 0, 'Water') / 1000.0
        self.assertAlmostEqual(
            wellbores.Pprodwellhead.value[0], P_sat_intake_kPa + wellbores.pump_npsh_margin.value, delta=15.0
        )
        self.assertEqual(wellbores.coupled_wellhead_phase.value, 'single_phase_liquid')
        self.assertEqual(wellbores.coupled_self_flowing_fraction.value, 0.0)
        self.assertTrue(all(np.isnan(wellbores.coupled_self_flow_wellhead_pressure.value)))
        self.assertEqual(wellbores.coupled_pump_flags.value, '')
        self.assertEqual(wellbores.redrill.value, 1)

        # Plant: the liquid wellhead goes to the ORC correlation; the plant is costed as a supercritical ORC plant
        self.assertIs(plant.plant_policy.value, CoupledWellborePlantPolicy.CORRELATION_FIRST)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_orc'})
        self.assertEqual(plant.coupled_plant_path_output.value, 'correlation_orc')
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SUPER_CRITICAL_ORC)
        self.assertFalse(plant.coupled_cycle_is_flash)
        flow = float(wellbores.prodwellflowrate.value)
        A, etau, _ = liquid_plant_correlation(
            wellbores.ProducedTemperature.value, plant.ambient_temperature.value, PlantType.SUPER_CRITICAL_ORC
        )
        np.testing.assert_allclose(plant.ElectricityProduced.value, A * etau * nprod * flow)
        np.testing.assert_allclose(plant.Availability.value, A)
        np.testing.assert_allclose(
            plant.NetElectricityProduced.value, plant.ElectricityProduced.value - wellbores.PumpingPower.value
        )
        self.assertGreater(plant.NetElectricityProduced.value[0], 0.0)

        # Economics: the production pumps are priced with the standard correlation (Cpumpsprod > 0)
        econ = model.economics
        prodpumphp = np.max(wellbores.PumpingPowerProd.value) / nprod * 1341
        Cpumpsprod = (
            nprod
            * 1.5
            * (1750 * prodpumphp**0.7 + 5750 * prodpumphp**0.2 + 10000 + wellbores.pumpdepth.value * 50 * 3.281)
        )
        self.assertGreater(Cpumpsprod, 0.0)
        self.assertGreater(econ.Cpumps, Cpumpsprod)

        # Cross-check against the productivity-index pump model with the same PI, depth, diameter and flow rate:
        # the same order of magnitude (the difference is the temperature-dependent density along the column)
        depth_m = float(model.reserv.depth.quantity().to('m').magnitude)
        DP_kPa, f3, vprod, rho = WellPressureDrop(
            model, np.array(model.reserv.Tresoutput.value), flow, wellbores.prodwelldiam.value, False, depth_m
        )
        P_hydrostatic_kPa = float(wellbores.production_reservoir_pressure.value[0])
        P_minimum_kPa = CP.PropsSI('P', 'T', model.reserv.Trock.value + 273.15, 'Q', 0, 'Water') / 1000.0 + 344.7
        PI_kPa = float(wellbores.PI.value) / 100.0
        pi_pump_depth_m = np.max(
            depth_m
            + (P_minimum_kPa - P_hydrostatic_kPa + flow / PI_kPa)
            / (f3 * (rho * vprod**2 / 2.0) * (1 / wellbores.prodwelldiam.value) / 1e3 + rho * 9.81 / 1e3)
        )
        pi_DP_kPa = P_minimum_kPa - (
            P_hydrostatic_kPa
            - flow / PI_kPa
            - rho * 9.81 * depth_m / 1e3
            - f3 * (rho * vprod**2 / 2.0) * (depth_m / wellbores.prodwelldiam.value) / 1e3
        )
        pi_pump_power_MW = np.max(pi_DP_kPa * flow / rho / plant.pump_efficiency.value / 1e3)
        self.assertAlmostEqualWithinPercentage(pi_pump_depth_m, wellbores.pumpdepth.value, percent=25)
        self.assertAlmostEqualWithinPercentage(pi_pump_power_MW, np.max(profile.pump_power_MWe), percent=25)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_pumped_example_result(self):
        """The pumped example input reproduces its checked-in result (see also test_geophires_examples)."""
        client = GeophiresXClient()
        example_path = self._get_test_file_path(Path('..', _PUMPED_EXAMPLE_FILE))
        result = client.get_geophires_result(GeophiresInputParameters(from_file_path=example_path))
        expected = self._strip_metadata(GeophiresXResult(example_path.replace('.txt', '.out')))
        self.assertDictEqual(expected.result, self._strip_metadata(result).result)

        reservoir_results = result.result['RESERVOIR SIMULATION RESULTS']
        self.assertEqual(reservoir_results['Wellhead Fluid Phase']['value'], 'single_phase_liquid')
        self.assertEqual(reservoir_results['Production Well Self-Flowing Fraction']['value'], 0.0)
        self.assertGreater(reservoir_results['Production Pump Depth']['value'], 500.0)
        self.assertGreater(reservoir_results['Average Production Well Pumping Power']['value'], 0.0)
        self.assertGreater(reservoir_results['Average Production Well Pump Pressure Drop']['value'], 0.0)
        self.assertEqual(
            result.result['SURFACE EQUIPMENT SIMULATION RESULTS']['Power Cycle Path']['value'], 'correlation_orc'
        )

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_enforced_pump_envelope_aborts(self):
        with self.assertRaises(RuntimeError) as cm:
            self._pumped_model(
                {'Coupled Wellbore Pump Envelope': 'enforce', 'Coupled Wellbore Pump Maximum Depth': 400}
            )
        self.assertIn('depth_limit', str(cm.exception))
        self.assertIn('400', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_flagged_pump_envelope_reports(self):
        model = self._pumped_model({'Coupled Wellbore Pump Maximum Depth': 400, **_FAST_SOLVE})
        wellbores: CoupledWellBores = model.wellbores
        self.assertTrue(wellbores.productionwellpumping.value)
        self.assertIn('depth_limit', wellbores.coupled_pump_flags.value)
        self.assertIn('pump_outside_envelope', wellbores.coupled_pump_flags.value)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_omitted_pump_envelope_leaves_a_self_flowing_well_unpumped(self):
        """
        A self-flowing well whose wellhead pressure is below the floor wants a pump; when that pump would sit outside
        the envelope, 'omit' leaves the well self-flowing (flags kept) where 'enforce' aborts.
        """
        params = {
            'Production Flow Rate per Well': 40,
            'Coupled Wellbore Minimum Self-Flow Wellhead Pressure': 50000,
            'Coupled Wellbore Pump Maximum Intake Temperature': 50,
            **_FAST_SOLVE,
        }
        with self.assertRaises(RuntimeError):
            self._model(
                {**params, 'Coupled Wellbore Pump Envelope': 'enforce'}, without=('Production Wellhead Pressure',)
            )

        model = self._model(
            {**params, 'Coupled Wellbore Pump Envelope': 'omit'}, without=('Production Wellhead Pressure',)
        )
        wellbores: CoupledWellBores = model.wellbores
        profile = wellbores.coupled_profile
        self.assertFalse(profile.any_pumped)
        self.assertFalse(wellbores.productionwellpumping.value)
        self.assertTrue(all(ts.success for ts in profile.timesteps))
        self.assertIn('self_flow_below_floor', wellbores.coupled_pump_flags.value)
        self.assertTrue(
            {'pump_outside_envelope', 'no_liquid_intake'} & set(wellbores.coupled_pump_flags.value.split(', ')),
            wellbores.coupled_pump_flags.value,
        )
        self.assertEqual(wellbores.coupled_self_flowing_fraction.value, 0.0)
        self.assertLess(float(wellbores.coupled_self_flow_wellhead_pressure.value[0]), 50000.0)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_omitted_pump_envelope_aborts_a_well_that_cannot_reach_the_surface(self):
        with self.assertRaises(RuntimeError) as cm:
            self._pumped_model(
                {'Coupled Wellbore Pump Envelope': 'omit', 'Coupled Wellbore Pump Maximum Depth': 400, **_FAST_SOLVE}
            )
        self.assertIn('depth_limit', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_pump_never_aborts_a_well_that_cannot_self_flow(self):
        with self.assertRaises(RuntimeError) as cm:
            self._pumped_model({'Coupled Wellbore Pump Policy': 'never', **_FAST_SOLVE})
        self.assertIn('cannot sustain', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_pump_wiring_with_synthetic_profile(self):
        """
        The GEOPHIRES bookkeeping around the client, without the physics: a synthetic pumped profile returned in
        place of the solve fills the standard pumping outputs and the superhot outputs.
        """
        pumped = {
            'pumped': True,
            'pump_depth_m': 600.0,
            'P_pump_intake_MPa': 1.3,
            'T_pump_intake_C': 192.0,
            'dP_pump_MPa': 5.0,
            'pump_power_MWe': 0.45,
            'self_flowing': False,
            'self_flow_whp_MPa': float('nan'),
            'wellhead_phase': 'single_phase_liquid',
            'wellhead_quality': float('nan'),
            'whp_MPa': 1.65,
            'T_wellhead_C': 191.0,
            'h_wellhead_MJkg': 0.812,
            'pump_flags': ['depth_limit', 'pump_outside_envelope'],
        }
        original = CoupledWellBores._memoized_profile
        CoupledWellBores._memoized_profile = lambda self_, model_, client_, times_: _synthetic_profile(times_, **pumped)
        try:
            model = self._model(
                {
                    'Production Flow Rate per Well': 60,
                    'Coupled Wellbore Plant Policy': 'correlation-first',
                    **_FAST_SOLVE,
                },
                without=('Production Wellhead Pressure',),
            )
        finally:
            CoupledWellBores._memoized_profile = original

        wellbores: CoupledWellBores = model.wellbores
        nprod = int(wellbores.nprod.value)
        n = len(model.reserv.timevector.value)
        self.assertTrue(wellbores.productionwellpumping.value)
        np.testing.assert_allclose(wellbores.PumpingPowerProd.value, np.full(n, nprod * 0.45))
        np.testing.assert_allclose(
            wellbores.PumpingPower.value, np.array(wellbores.PumpingPowerInj.value) + nprod * 0.45
        )
        self.assertEqual(wellbores.pumpdepth.value, 600.0)
        np.testing.assert_allclose(wellbores.DPProdWell.value, np.full(n, 5000.0))
        np.testing.assert_allclose(wellbores.coupled_pump_power.value, np.full(n, 0.45))
        self.assertEqual(wellbores.coupled_pump_depth.value, 600.0)
        self.assertEqual(wellbores.coupled_wellhead_phase.value, 'single_phase_liquid')
        self.assertEqual(wellbores.coupled_self_flowing_fraction.value, 0.0)
        self.assertEqual(wellbores.coupled_pump_flags.value, 'depth_limit, pump_outside_envelope')
        np.testing.assert_allclose(wellbores.Pprodwellhead.value, np.full(n, 1650.0))
        np.testing.assert_allclose(wellbores.ProducedTemperature.value, np.full(n, 191.0))
        self.assertEqual(model.surfaceplant.coupled_plant_path_output.value, 'correlation_orc')
        self.assertGreater(model.economics.Cpumps, 0.0)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_production_history_memo(self):
        """Repeated solves of the same (rounded) request reuse the memoized profile; a changed request does not."""
        from superhot_wellbore.client.config import CoupledWellboreRequest

        class _FakeClient:
            def __init__(self, request):
                self.request = request
                self.calls = 0

            def solve_profile(self, time_yr):
                self.calls += 1
                return _synthetic_profile(time_yr)

        def _request(T_offset_C: float = 0.0, roughness_m: float = 4.6e-5) -> CoupledWellboreRequest:
            return CoupledWellboreRequest.from_dict(
                {
                    'reservoir': {'P_reservoir_MPa': 30.0, 'T_reservoir_C': 450.0 + T_offset_C},
                    'well': {'depth_m': 3500, 'roughness_m': roughness_m},
                    'operating': {'control': 'flow', 'mass_flow_kgs': 60.0},
                    'decline': {
                        'temperature_mode': 'explicit',
                        'temperature_profile': [[0.0, 450.0 + T_offset_C], [10.0, 440.0 + T_offset_C]],
                    },
                }
            )

        model = self._model(calculate=False)
        wellbores: CoupledWellBores = model.wellbores
        coupled_well_bores_module._HISTORY_MEMO.clear()
        times = np.linspace(0.0, 10.0, 5)

        client = _FakeClient(_request())
        first = wellbores._memoized_profile(model, client, times)
        second = wellbores._memoized_profile(model, client, times)
        self.assertEqual(client.calls, 1)
        self.assertIsNot(first, second)  # a copy, so that tiling one profile does not alter the memo
        self.assertEqual(len(second.timesteps), len(times))

        # a temperature perturbation within the 0.05 C rounding is a hit, a larger one a miss
        client = _FakeClient(_request(T_offset_C=0.02))
        wellbores._memoized_profile(model, client, times)
        self.assertEqual(client.calls, 0)
        client = _FakeClient(_request(T_offset_C=0.1))
        wellbores._memoized_profile(model, client, times)
        self.assertEqual(client.calls, 1)

        # any other request change (here the casing roughness) or time vector is a miss
        client = _FakeClient(_request(roughness_m=5e-5))
        wellbores._memoized_profile(model, client, times)
        self.assertEqual(client.calls, 1)
        client = _FakeClient(_request())
        wellbores._memoized_profile(model, client, np.linspace(0.0, 10.0, 6))
        self.assertEqual(client.calls, 1)

        self.assertLessEqual(
            len(coupled_well_bores_module._HISTORY_MEMO), coupled_well_bores_module._HISTORY_MEMO_MAX_ENTRIES
        )
        coupled_well_bores_module._HISTORY_MEMO.clear()

    # ------------------------------------------------------------------------------------------------------------
    # Plant policy
    # ------------------------------------------------------------------------------------------------------------

    def _plant_model(self, policy: str = 'correlation-first') -> Model:
        """A read model with a calculated reservoir, ready for a surface plant calculation on a synthetic profile."""
        model = self._model(
            {'Production Flow Rate per Well': 60}, without=('Production Wellhead Pressure',), calculate=False
        )
        model.reserv.Calculate(model)
        model.surfaceplant.plant_policy.value = CoupledWellborePlantPolicy.from_input_string(policy)
        return model

    def _plant_on(self, model: Model, **fields) -> SurfacePlantCoupledWellbore:
        return self._plant_on_profile(model, _synthetic_profile(model.reserv.timevector.value, **fields))

    def _plant_on_profile(self, model: Model, profile) -> SurfacePlantCoupledWellbore:
        wellbores = model.wellbores
        wellbores.coupled_profile = profile
        wellbores.prodwellflowrate.value = 60.0
        wellbores.ProducedTemperature.value = np.array(profile.production_temperature_C)
        wellbores.PumpingPower.value = np.zeros(len(profile.timesteps))
        model.surfaceplant.Calculate(model)
        return model.surfaceplant

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_wellhead_state_policy_paths(self):
        model = self._plant_model()
        nprod = int(model.wellbores.nprod.value)
        flow = 60.0
        T_ambient = model.surfaceplant.ambient_temperature.value
        derate = 1.0 - model.surfaceplant.parasitic_load.value

        # sub-critical liquid at 190 C: ORC correlation
        liquid_190 = {
            'wellhead_phase': 'single_phase_liquid',
            'whp_MPa': 1.65,
            'T_wellhead_C': 190.0,
            'h_wellhead_MJkg': 0.81,
        }
        plant = self._plant_on(model, **liquid_190)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_orc'})
        A, etau, _ = liquid_plant_correlation(np.array([190.0]), T_ambient, PlantType.SUPER_CRITICAL_ORC)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], A[0] * etau[0] * nprod * flow, delta=1e-9)
        self.assertAlmostEqual(plant.Availability.value[0], A[0], delta=1e-12)
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SUPER_CRITICAL_ORC)
        self.assertFalse(plant.coupled_cycle_is_flash)

        # sub-critical liquid at 280 C: double-flash correlation
        plant = self._plant_on(
            model, wellhead_phase='single_phase_liquid', whp_MPa=10.0, T_wellhead_C=280.0, h_wellhead_MJkg=1.24
        )
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_double_flash'})
        A, etau, _ = liquid_plant_correlation(np.array([280.0]), T_ambient, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], A[0] * etau[0] * nprod * flow, delta=1e-9)
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.DOUBLE_FLASH)

        # the ORC maximum temperature decides between the two liquid correlations
        liquid_245 = {
            'wellhead_phase': 'single_phase_liquid',
            'whp_MPa': 5.0,
            'T_wellhead_C': 245.5,
            'h_wellhead_MJkg': 1.06,
        }
        plant = self._plant_on(model, **liquid_245)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_double_flash'})
        model.surfaceplant.liquid_orc_max_temperature.value = 260.0
        plant = self._plant_on(model, **liquid_245)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_orc'})
        model.surfaceplant.liquid_orc_max_temperature.value = 245.0

        # two-phase at 1.8 MPa with x -> 0: the wet double flash tends to the double-flash correlation at T_sat
        whp = 1.8
        T_sat = CP.PropsSI('T', 'P', whp * 1e6, 'Q', 0, 'Water') - 273.15
        w_dry = 0.517
        two_phase = {
            'wellhead_phase': 'two_phase',
            'whp_MPa': whp,
            'T_wellhead_C': T_sat,
            'h_wellhead_MJkg': 1.0,
            'dry_steam_work_MJkg': w_dry,
            'exergy_rate_MW': 40.0,
        }
        plant = self._plant_on(model, wellhead_quality=0.001, **two_phase)
        self.assertEqual(set(plant.coupled_plant_path), {'wet_double_flash'})
        A, etau, _ = liquid_plant_correlation(np.array([T_sat]), T_ambient, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqualWithinPercentage(
            A[0] * etau[0] * nprod * flow, plant.ElectricityProduced.value[0], percent=0.5
        )
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqual(plant.Availability.value[0], 40.0 / flow, delta=1e-12)
        # ...and with x = 1 to the dry-steam turbine work, derated by the parasitic load
        plant = self._plant_on(model, wellhead_quality=1.0, **two_phase)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], nprod * flow * w_dry * derate, delta=1e-9)
        # ...in between, linear in x
        plant = self._plant_on(model, wellhead_quality=0.06, **two_phase)
        expected = nprod * flow * (0.94 * A[0] * etau[0] + 0.06 * w_dry * derate)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], expected, delta=1e-9)
        # ...and without a quality (a time step interpolated from a supercritical solve), x is that of its enthalpy
        h_f, h_g = (CP.PropsSI('H', 'P', whp * 1e6, 'Q', q, 'Water') / 1e6 for q in (0, 1))
        plant = self._plant_on(
            model, wellhead_quality=float('nan'), **{**two_phase, 'h_wellhead_MJkg': 0.94 * h_f + 0.06 * h_g}
        )
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], expected, delta=1e-6)

        # saturated vapor below the superheat margin counts as x = 1; superheated vapor goes to the coupled-wellbore cycle
        h_g = CP.PropsSI('H', 'P', 16.0e6, 'Q', 1, 'Water') / 1e6
        plant = self._plant_on(
            model,
            wellhead_phase='single_phase_vapor',
            whp_MPa=16.0,
            T_wellhead_C=348.0,
            h_wellhead_MJkg=h_g + 0.01,
            dry_steam_work_MJkg=0.55,
            wellhead_quality=float('nan'),
        )
        self.assertEqual(set(plant.coupled_plant_path), {'wet_double_flash'})
        # ...throttled from 16 MPa to the 4 MPa admission pressure of the steam turbine: 13 % of it condenses
        throttled_work = SurfacePlantCoupledWellbore._throttled_steam_work_MJkg(16.0, 4.0, T_ambient, derate)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], nprod * flow * throttled_work, delta=1e-9)
        self.assertAlmostEqual(
            throttled_work, 0.9 * SurfacePlantCoupledWellbore._dry_steam_work_MJkg(16.0) * derate, delta=0.01
        )
        # ...and expanded from the wellhead pressure when the admission pressure allows it
        admission_pressure = model.surfaceplant.wet_double_flash_max_admission_pressure
        admission_pressure.value = 22064.0
        plant = self._plant_on(
            model,
            wellhead_phase='single_phase_vapor',
            whp_MPa=16.0,
            T_wellhead_C=348.0,
            h_wellhead_MJkg=h_g + 0.01,
            dry_steam_work_MJkg=0.55,
            wellhead_quality=float('nan'),
        )
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], nprod * flow * 0.55 * derate, delta=1e-9)
        admission_pressure.value = 4000.0
        plant = self._plant_on(
            model,
            wellhead_phase='single_phase_vapor',
            whp_MPa=16.0,
            T_wellhead_C=363.0,
            h_wellhead_MJkg=h_g + 0.1,
            cycle='binary',
            power_MWe=25.0,
            exergy_rate_MW=70.0,
        )
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], nprod * 25.0 * derate, delta=1e-9)
        self.assertAlmostEqual(plant.Availability.value[0], 70.0 / flow, delta=1e-12)
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SUPER_CRITICAL_ORC)

        # vapor-like supercritical (enthalpy above the critical point's): the coupled-wellbore cycle, costed by the cycle it
        # selected. A dense supercritical wellhead takes the liquid path instead (see the dense-supercritical test).
        supercritical = {
            'wellhead_phase': 'supercritical',
            'whp_MPa': 26.2,
            'T_wellhead_C': 450.0,
            'h_wellhead_MJkg': 2.9,
        }
        plant = self._plant_on(model, cycle='binary', power_MWe=30.0, exergy_rate_MW=80.0, **supercritical)
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], nprod * 30.0 * derate, delta=1e-9)
        plant = self._plant_on(model, cycle='flash', power_MWe=30.0, exergy_rate_MW=80.0, **supercritical)
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_flash'})
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SINGLE_FLASH)
        self.assertTrue(plant.coupled_cycle_is_flash)

        # a failed coupled-wellbore cycle aborts only when the path needs it
        plant = self._plant_on(model, power_MWe=float('nan'), exergy_rate_MW=float('nan'), **liquid_190)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_orc'})
        with self.assertRaises(RuntimeError):
            self._plant_on(model, power_MWe=float('nan'), **supercritical)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_plant_policy_defaults_to_correlation_first(self):
        """
        Without a Coupled Wellbore Plant Policy the plant follows the wellhead phase. The example names cycle-only.
        Without that line its wellhead of nearly saturated steam goes to the wet double flash, which is costed as a
        double-flash plant and makes more electricity than the coupled-wellbore flash cycle.
        """
        named = self._model(_FAST_SOLVE).surfaceplant
        self.assertIs(named.plant_policy.value, CoupledWellborePlantPolicy.CYCLE_ONLY)
        self.assertEqual(named.coupled_plant_path_output.value, 'coupled_wellbore_flash')

        default = self._model(_FAST_SOLVE, without=('Coupled Wellbore Plant Policy',)).surfaceplant
        self.assertIs(default.plant_policy.value, CoupledWellborePlantPolicy.CORRELATION_FIRST)
        self.assertEqual(default.coupled_plant_path_output.value, 'wet_double_flash')
        self.assertEqual(default.coupled_cost_plant_type, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqual(
            np.average(default.NetElectricityProduced.value) / np.average(named.NetElectricityProduced.value),
            1.23,
            delta=0.02,
        )

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_cycle_only_policy_reproduces_the_coupled_wellbore_cycle(self):
        model = self._plant_model('cycle-only')
        nprod = int(model.wellbores.nprod.value)
        derate = 1.0 - model.surfaceplant.parasitic_load.value

        # even a liquid wellhead goes to the coupled-wellbore cycle under the cycle-only policy
        plant = self._plant_on(
            model,
            wellhead_phase='single_phase_liquid',
            whp_MPa=1.65,
            T_wellhead_C=190.0,
            cycle='binary',
            power_MWe=4.0,
            exergy_rate_MW=12.0,
            eta_utilization=0.3,
        )
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary'})
        np.testing.assert_allclose(plant.ElectricityProduced.value, nprod * 4.0 * derate)
        np.testing.assert_allclose(plant.Availability.value, 12.0 / 60.0)
        np.testing.assert_allclose(plant.coupled_utilization_efficiency.value, 0.3 * derate)
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SUPER_CRITICAL_ORC)

        plant = self._plant_on(model, cycle='flash', power_MWe=32.0, exergy_rate_MW=80.0)
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SINGLE_FLASH)
        self.assertTrue(plant.coupled_cycle_is_flash)
        with self.assertRaises(RuntimeError):
            self._plant_on(model, power_MWe=float('nan'))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_cycle_only_policy_costs_each_time_step_as_its_own_cycle(self):
        # K11: binary at the first time step and flash after it. The flash plant serves most of the lifetime, and the
        # first time step's binary plant is costed as well (K25), as under the other policies.
        model = self._plant_model('cycle-only')
        profile = _synthetic_profile(model.reserv.timevector.value, cycle='flash')
        profile.timesteps[0].cycle = 'binary'
        plant = self._plant_on_profile(model, profile)
        self.assertEqual(plant.coupled_plant_path[0], 'coupled_wellbore_binary')
        self.assertEqual(set(plant.coupled_plant_path[1:]), {'coupled_wellbore_flash'})
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SINGLE_FLASH)
        self.assertEqual(
            [plant_type for plant_type, _, _ in plant.coupled_cost_plants],
            [PlantType.SINGLE_FLASH, PlantType.SUPER_CRITICAL_ORC],
        )
        self.assertEqual(plant.coupled_power_cycle.value, 'binary, flash')

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_a_path_change_between_plant_types_costs_every_plant_type(self):
        """
        K25: a run gets each time step's electricity from the plant suited to it, so it pays for every plant type it
        uses, each in full and sized on the peak output of the time steps it serves.
        """
        model = self._plant_model('cycle-only')
        times = model.reserv.timevector.value
        nprod = int(model.wellbores.nprod.value)
        derate = 1.0 - model.surfaceplant.parasitic_load.value
        binary_steps = len(times) // 3

        def plant_cost(cycles: list[str], power_MWe: list[float]) -> tuple[SurfacePlantCoupledWellbore, float, float]:
            profile = _synthetic_profile(times)
            for timestep, cycle, power in zip(profile.timesteps, cycles, power_MWe):
                timestep.cycle = cycle
                timestep.power_MWe = power
            plant = self._plant_on_profile(model, profile)
            model.economics.calculate_plant_costs(model)
            return plant, model.economics.Cplantcorrelation, model.economics.Cplant.value

        # Binary at 40 MW a well for the first third of the lifetime, then flash at 32 MW a well, declining to 24 MW.
        # The warning is read from the model's logger itself: before Python 3.9 that logger, getLogger('root'), is not
        # the root logger, and the logging configuration of a model built earlier in the test run disables it.
        flash_power = list(np.linspace(32.0, 24.0, len(times) - binary_steps))
        with patch.object(model.logger, 'warning') as warned:
            plant, both_correlation, both_cost = plant_cost(
                ['binary'] * binary_steps + ['flash'] * (len(times) - binary_steps),
                [40.0] * binary_steps + flash_power,
            )
        self.assertEqual(plant.coupled_cost_plant_type, PlantType.SINGLE_FLASH)
        self.assertEqual(
            [(plant_type, round(peak_MW, 9)) for plant_type, peak_MW, _ in plant.coupled_cost_plants],
            [
                (PlantType.SINGLE_FLASH, round(nprod * 32.0 * derate, 9)),
                (PlantType.SUPER_CRITICAL_ORC, round(nprod * 40.0 * derate, 9)),
            ],
        )
        warning = '\n'.join(str(call.args[0]) for call in warned.call_args_list)
        self.assertIn('every plant type it uses is costed in full', warning)
        self.assertIn('Single-Flash', warning)
        self.assertIn('Supercritical ORC', warning)

        # Each plant on its own, for the whole lifetime at the peak it serves above.
        _, flash_correlation, flash_cost = plant_cost(['flash'] * len(times), [32.0] * len(times))
        _, binary_correlation, binary_cost = plant_cost(['binary'] * len(times), [40.0] * len(times))
        self.assertEqual(len(model.surfaceplant.coupled_cost_plants), 1)
        self.assertGreater(flash_correlation, 0.0)
        self.assertGreater(binary_correlation, 0.0)
        self.assertAlmostEqual(both_correlation, flash_correlation + binary_correlation, delta=1e-9)
        self.assertAlmostEqual(both_cost, flash_cost + binary_cost, delta=1e-9)

        # With a plant cost given per kW, the capacity of both plants is charged.
        model.economics.Power_plant_cost_per_kWe.value = 2000.0
        model.economics.Power_plant_cost_per_kWe.Provided = True
        _, _, both_cost_per_kW = plant_cost(
            ['binary'] * binary_steps + ['flash'] * (len(times) - binary_steps),
            [40.0] * binary_steps + flash_power,
        )
        _, _, binary_cost_per_kW = plant_cost(['binary'] * len(times), [40.0] * len(times))
        self.assertAlmostEqual(both_cost_per_kW / binary_cost_per_kW, (32.0 + 40.0) / 40.0, delta=1e-9)

        # A total plant cost given by the user is the cost of both plants, and the warning says so.
        model.economics.ccplantfixed.value = 500.0
        model.economics.ccplantfixed.Valid = True
        with patch.object(model.logger, 'warning') as warned:
            _, _, given_cost = plant_cost(
                ['binary'] * binary_steps + ['flash'] * (len(times) - binary_steps),
                [40.0] * binary_steps + flash_power,
            )
        self.assertEqual(given_cost, 500.0)
        warning = '\n'.join(str(call.args[0]) for call in warned.call_args_list)
        self.assertIn('Surface Plant Capital Cost is given and is taken to cover all of them', warning)
        self.assertNotIn('costed in full', warning)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_a_path_change_within_one_plant_type_costs_one_plant(self):
        """The double-flash correlation and the wet double flash are one double-flash plant (K25)."""
        model = self._plant_model()
        whp = 1.8
        T_sat = CP.PropsSI('T', 'P', whp * 1e6, 'Q', 0, 'Water') - 273.15
        two_phase = {
            'wellhead_phase': 'two_phase',
            'whp_MPa': whp,
            'T_wellhead_C': T_sat,
            'h_wellhead_MJkg': 1.0,
            'wellhead_quality': 0.06,
            'dry_steam_work_MJkg': 0.517,
            'exergy_rate_MW': 40.0,
        }
        profile = _synthetic_profile(model.reserv.timevector.value, **two_phase)
        liquid = {'wellhead_phase': 'single_phase_liquid', 'whp_MPa': 10.0, 'T_wellhead_C': 280.0}
        for timestep in profile.timesteps[: len(profile.timesteps) // 3]:
            for name, value in {**liquid, 'h_wellhead_MJkg': 1.24}.items():
                setattr(timestep, name, value)
        plant = self._plant_on_profile(model, profile)

        self.assertEqual(set(plant.coupled_plant_path), {'correlation_double_flash', 'wet_double_flash'})
        self.assertEqual(plant.coupled_plant_path_output.value, 'wet_double_flash, correlation_double_flash')
        self.assertEqual(len(plant.coupled_cost_plants), 1)
        plant_type, peak_MW, max_temperature_degC = plant.coupled_cost_plants[0]
        self.assertEqual(plant_type, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqual(peak_MW, np.max(plant.ElectricityProduced.value), delta=1e-12)
        self.assertAlmostEqual(max_temperature_degC, 280.0, delta=1e-12)

    def test_plant_path_cost_mapping(self):
        self.assertEqual(PLANT_PATH_COST_TYPES['correlation_orc'], PlantType.SUPER_CRITICAL_ORC)
        self.assertEqual(PLANT_PATH_COST_TYPES['coupled_wellbore_binary'], PlantType.SUPER_CRITICAL_ORC)
        self.assertEqual(PLANT_PATH_COST_TYPES['correlation_double_flash'], PlantType.DOUBLE_FLASH)
        self.assertEqual(PLANT_PATH_COST_TYPES['wet_double_flash'], PlantType.DOUBLE_FLASH)
        self.assertEqual(PLANT_PATH_COST_TYPES['coupled_wellbore_flash'], PlantType.SINGLE_FLASH)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_dense_supercritical_wellhead_takes_the_liquid_path(self):
        """A compressed-liquid wellhead above the critical pressure is continuous with its sub-critical neighbour."""
        model = self._plant_model()
        nprod = int(model.wellbores.nprod.value)
        flow = 60.0
        T_ambient = model.surfaceplant.ambient_temperature.value
        dense = {'wellhead_phase': 'supercritical', 'T_wellhead_C': 365.0, 'h_wellhead_MJkg': 1.75}

        # Dense (h below the critical enthalpy): the double-flash correlation at the wellhead temperature, and the
        # coupled-wellbore cycle's power for that state is irrelevant, even NaN.
        plant = self._plant_on(model, whp_MPa=22.5, power_MWe=float('nan'), exergy_rate_MW=float('nan'), **dense)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_double_flash'})
        A, etau, _ = liquid_plant_correlation(np.array([365.0]), T_ambient, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], A[0] * etau[0] * nprod * flow, delta=1e-9)

        # Its sub-critical neighbour: the same path and the same number.
        neighbour = self._plant_on(
            model, wellhead_phase='single_phase_liquid', whp_MPa=21.9, T_wellhead_C=365.0, h_wellhead_MJkg=1.75
        )
        self.assertEqual(set(neighbour.coupled_plant_path), {'correlation_double_flash'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], neighbour.ElectricityProduced.value[0], delta=1e-9)

        # Vapor-like supercritical (h above the boundary): the coupled-wellbore cycle, as before.
        plant = self._plant_on(
            model,
            wellhead_phase='supercritical',
            whp_MPa=26.2,
            T_wellhead_C=450.0,
            h_wellhead_MJkg=2.9,
            cycle='binary',
            power_MWe=30.0,
            exergy_rate_MW=80.0,
        )
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary'})

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_best_output_policy_takes_the_most_productive_admissible_path(self):
        model = self._plant_model(policy='best-output')
        nprod = int(model.wellbores.nprod.value)
        flow = 60.0
        derate = 1.0 - model.surfaceplant.parasitic_load.value
        T_ambient = model.surfaceplant.ambient_temperature.value

        # A two-phase wellhead: the wet double flash competes with the coupled-wellbore flash cycle; a generous cycle power
        # wins, a stingy one loses.
        two_phase = {
            'wellhead_phase': 'two_phase',
            'whp_MPa': 3.0,
            'T_wellhead_C': 233.9,
            'h_wellhead_MJkg': 1.4,
            'dry_steam_work_MJkg': 0.5,
            'exergy_rate_MW': 40.0,
            'wellhead_quality': 0.2,
            'cycle': 'flash',
        }
        plant = self._plant_on(model, power_MWe=40.0, **two_phase)
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_flash'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], nprod * 40.0 * derate, delta=1e-9)
        plant = self._plant_on(model, power_MWe=1.0, **two_phase)
        self.assertEqual(set(plant.coupled_plant_path), {'wet_double_flash'})

        # A liquid wellhead below the ORC ceiling: whichever of ORC and double flash is higher (ORC, at 190 C).
        plant = self._plant_on(
            model, wellhead_phase='single_phase_liquid', whp_MPa=1.65, T_wellhead_C=190.0, h_wellhead_MJkg=0.81
        )
        A, etau, _ = liquid_plant_correlation(np.array([190.0]), T_ambient, PlantType.SUPER_CRITICAL_ORC)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_orc'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], A[0] * etau[0] * nprod * flow, delta=1e-9)

        # The coupled-wellbore cycle's binary/flash selection is reported only for the time steps it served.
        self.assertEqual('', plant.coupled_power_cycle.value)

        # Just above the ORC ceiling: the ORC correlation valued at the ceiling, not the double-flash correlation's
        # 17 % lower output, so the output has no step at the ceiling; well above it the double flash takes over.
        ceiling = model.surfaceplant.liquid_orc_max_temperature.value
        A_c, etau_c, _ = liquid_plant_correlation(np.array([ceiling]), T_ambient, PlantType.SUPER_CRITICAL_ORC)
        at_ceiling = A_c[0] * etau_c[0] * nprod * flow
        plant = self._plant_on(
            model, wellhead_phase='single_phase_liquid', whp_MPa=5.0, T_wellhead_C=ceiling + 0.5, h_wellhead_MJkg=1.06
        )
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_orc'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], at_ceiling, delta=1e-9)
        plant = self._plant_on(
            model, wellhead_phase='single_phase_liquid', whp_MPa=9.0, T_wellhead_C=300.0, h_wellhead_MJkg=1.34
        )
        A_df, etau_df, _ = liquid_plant_correlation(np.array([300.0]), T_ambient, PlantType.DOUBLE_FLASH)
        self.assertEqual(set(plant.coupled_plant_path), {'correlation_double_flash'})
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], A_df[0] * etau_df[0] * nprod * flow, delta=1e-9)
        self.assertGreater(plant.ElectricityProduced.value[0], at_ceiling)

    @staticmethod
    def _cycle_fields(whp_MPa: float, h_wellhead_MJkg: float, flow_kgs: float = 60.0) -> dict:
        """The fields of a sub-critical vapor or two-phase time step, with the coupled-wellbore cycle's real output."""
        from superhot_wellbore.power_cycle import power_cycle_analysis

        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            cycle = power_cycle_analysis(
                {'mass_flow_kgs': flow_kgs, 'whp_MPa': whp_MPa, 'h_surface_MJkg': h_wellhead_MJkg},
                {'T_reject_C': 50.0},
            )
        h_g_MJkg = CP.PropsSI('H', 'P', whp_MPa * 1e6, 'Q', 1, 'Water') / 1e6
        return {
            'wellhead_phase': 'single_phase_vapor' if h_wellhead_MJkg >= h_g_MJkg else 'two_phase',
            'whp_MPa': whp_MPa,
            'T_wellhead_C': CP.PropsSI('T', 'P', whp_MPa * 1e6, 'H', h_wellhead_MJkg * 1e6, 'Water') - 273.15,
            'h_wellhead_MJkg': h_wellhead_MJkg,
            'wellhead_quality': float('nan'),
            'dry_steam_work_MJkg': float('nan'),
            'cycle': cycle['cycle'],
            'power_MWe': cycle['power_MWe'],
            'exergy_rate_MW': cycle.get('exergy_rate_MW', float('nan')),  # not reported by a failed cycle
        }

    def _plant_on_two_states(self, model: Model, first: dict, last: dict, last_steps: int):
        profile = _synthetic_profile(model.reserv.timevector.value, **first)
        for timestep in profile.timesteps[-last_steps:]:
            for name, value in last.items():
                setattr(timestep, name, value)
        return self._plant_on_profile(model, profile)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_best_output_policy_serves_slightly_superheated_steam_with_the_flash_plant(self):
        """
        K26: a well whose steam is 75 kJ/kg above saturation when fresh and two-phase once it has cooled, as in the
        CATF SHR analysis at 450 degC and 107 degC/km. The wet double flash makes more than the binary cycle from both,
        so best-output has one plant where correlation-first has two.
        """
        fresh, cooled = self._cycle_fields(16.28, 2.647), self._cycle_fields(17.0, 2.456)
        self.assertEqual((fresh['cycle'], cooled['cycle']), ('binary', 'flash'))
        self.assertEqual((fresh['wellhead_phase'], cooled['wellhead_phase']), ('single_phase_vapor', 'two_phase'))

        plant = self._plant_on_two_states(self._plant_model(), fresh, cooled, last_steps=3)
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary', 'wet_double_flash'})
        self.assertEqual(
            [plant_type for plant_type, _, _ in plant.coupled_cost_plants],
            [PlantType.SUPER_CRITICAL_ORC, PlantType.DOUBLE_FLASH],
        )
        binary_MW = plant.ElectricityProduced.value[0]

        model = self._plant_model(policy='best-output')
        plant = self._plant_on_two_states(model, fresh, cooled, last_steps=3)
        self.assertEqual(set(plant.coupled_plant_path), {'wet_double_flash'})
        self.assertEqual([plant_type for plant_type, _, _ in plant.coupled_cost_plants], [PlantType.DOUBLE_FLASH])
        # The superheat is not used: the output is that of saturated steam at the wellhead pressure.
        steam_work_MJkg = SurfacePlantCoupledWellbore._throttled_steam_work_MJkg(
            16.28, 4.0, model.surfaceplant.ambient_temperature.value, 1.0 - model.surfaceplant.parasitic_load.value
        )
        flash_MW = plant.ElectricityProduced.value[0]
        self.assertAlmostEqual(flash_MW, model.wellbores.nprod.value * 60.0 * steam_work_MJkg, delta=1e-9)
        self.assertGreater(flash_MW, 1.05 * binary_MW)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_best_output_policy_chooses_one_plant_for_all_superheated_steam(self):
        """
        K26: example_SHR-5's wellhead. The binary cycle makes more from the fresh well's steam and the wet double flash
        slightly more from the steam just before a redrilling. Changing plant for those time steps would cost a second
        plant, so the binary cycle, which makes more over the plant lifetime, keeps them.
        """
        fresh, cooled = self._cycle_fields(21.23, 2.675), self._cycle_fields(20.90, 2.545)
        model = self._plant_model(policy='best-output')
        self.assertEqual(set(self._plant_on(model, **fresh).coupled_plant_path), {'coupled_wellbore_binary'})
        self.assertEqual(set(self._plant_on(model, **cooled).coupled_plant_path), {'wet_double_flash'})

        plant = self._plant_on_two_states(model, fresh, cooled, last_steps=3)
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary'})
        self.assertEqual([plant_type for plant_type, _, _ in plant.coupled_cost_plants], [PlantType.SUPER_CRITICAL_ORC])

        # A time step that the chosen plant cannot serve keeps the other one.
        failed = {**cooled, 'power_MWe': float('nan'), 'exergy_rate_MW': float('nan')}
        plant = self._plant_on_two_states(model, fresh, failed, last_steps=1)
        self.assertEqual(set(plant.coupled_plant_path[:-1]), {'coupled_wellbore_binary'})
        self.assertEqual(plant.coupled_plant_path[-1], 'wet_double_flash')

        # Above the critical pressure there is no saturated steam to separate: the coupled-wellbore cycle only.
        plant = self._plant_on(
            model,
            wellhead_phase='supercritical',
            whp_MPa=22.5,
            T_wellhead_C=390.0,
            h_wellhead_MJkg=2.55,
            cycle='binary',
            power_MWe=1.0,
        )
        self.assertEqual(set(plant.coupled_plant_path), {'coupled_wellbore_binary'})

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_best_output_policy_serves_superheated_steam_too_cold_for_the_binary_cycle(self):
        """K20: superheated steam below about 0.68 MPa cannot boil the binary cycle's working fluid at 1 MPa."""
        whp_MPa = 0.5
        too_cold = self._cycle_fields(whp_MPa, CP.PropsSI('H', 'P', whp_MPa * 1e6, 'Q', 1, 'Water') / 1e6 + 0.055)
        self.assertEqual(too_cold['cycle'], 'binary')
        self.assertTrue(math.isnan(too_cold['power_MWe']))

        with self.assertRaises(RuntimeError):
            self._plant_on(self._plant_model(), **too_cold)
        plant = self._plant_on(self._plant_model(policy='best-output'), **too_cold)
        self.assertEqual(set(plant.coupled_plant_path), {'wet_double_flash'})
        self.assertGreater(plant.ElectricityProduced.value[0], 0.0)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_correlation_input_is_clamped_to_the_fit_domain(self):
        """A liquid wellhead hotter than the double-flash fit is priced at the top of the fit, not extrapolated."""
        model = self._plant_model()
        nprod = int(model.wellbores.nprod.value)
        T_ambient = model.surfaceplant.ambient_temperature.value
        plant = self._plant_on(
            model, wellhead_phase='single_phase_liquid', whp_MPa=30.0, T_wellhead_C=390.0, h_wellhead_MJkg=1.9
        )
        A, etau, _ = liquid_plant_correlation(np.array([375.0]), T_ambient, PlantType.DOUBLE_FLASH)
        self.assertAlmostEqual(plant.ElectricityProduced.value[0], A[0] * etau[0] * nprod * 60.0, delta=1e-9)

    def test_conventional_plant_needs_its_outlet_pressure(self):
        """A conventional plant type is sized from Plant Outlet Pressure, which the coupled model cannot derive."""
        with self.assertRaises(ValueError) as cm:
            self._model({'Power Plant Type': 2}, without=('Plant Outlet Pressure',), calculate=False)
        self.assertIn('Plant Outlet Pressure', str(cm.exception))

    def test_redrilling_trigger_is_the_reservoir_output_temperature(self):
        """The coupled model measures Maximum Drawdown on the reservoir output, never on the wellhead temperature."""
        from geophires_x.OptionList import RedrillingTriggerTemperature

        model = self._model({'Redrilling Trigger Temperature': 0}, calculate=False)
        self.assertIs(model.wellbores.redrilling_trigger_temperature.value, RedrillingTriggerTemperature.RESERVOIR)

        model = self._model({'Redrilling Trigger Temperature': 2}, calculate=False)
        self.assertIs(model.wellbores.redrilling_trigger_temperature.value, RedrillingTriggerTemperature.RESERVOIR_HEAT)

    def test_invalid_plant_policy_is_rejected(self):
        for policy in ('correlations', 4):
            with self.subTest(policy=policy):
                with self.assertRaises(ValueError) as cm:
                    self._model({'Coupled Wellbore Plant Policy': policy}, calculate=False)
                self.assertIn(
                    'must be one of 1 (cycle-only), 2 (correlation-first), 3 (best-output)', str(cm.exception)
                )

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_overpressure_transmissivity_and_maximum_temperature(self):
        """
        The GEOPHIRES overpressure mechanism drives the far-field pressure; transmissivity may be given directly;
        Maximum Temperature is raised to admit the reservoir instead of capping the depth.
        """
        model = self._model(
            {
                'Overpressure Percentage': 110,
                'Overpressure Depletion Rate': 3,
                'Injection Reservoir Depth': 3500,
                'Injection Reservoir Temperature': 300,
                'Injection Reservoir Inflation Rate': 0,
                'Coupled Wellbore Feedzone Transmissivity': 1000,
                'Maximum Temperature': 400,
                # A flow rate the well still delivers once the overpressure has depleted; the flow rate that delivers
                # the target wellhead pressure at the initial 33 MPa is beyond the well at 30.3 MPa.
                'Production Flow Rate per Well': 40,
                **_FAST_SOLVE,
            },
            without=('Production Wellhead Pressure',),
        )
        reserv = model.reserv
        wellbores: CoupledWellBores = model.wellbores
        profile = wellbores.coupled_profile

        self.assertAlmostEqual(wellbores.transmissivity_md_m, 1000.0, delta=1e-9)

        pressures_kPa = np.array(profile.P_reservoir_MPa) * 1000.0
        self.assertAlmostEqual(pressures_kPa[0], 33000.0, delta=1e-6)
        self.assertLess(pressures_kPa[-1], pressures_kPa[0])
        np.testing.assert_allclose(pressures_kPa, wellbores.production_reservoir_pressure.value)

        self.assertAlmostEqual(reserv.Trock.value, 450.0, delta=0.1)
        self.assertAlmostEqual(reserv.depth.quantity().to('m').magnitude, 3500.0, delta=1e-6)
        self.assertGreater(reserv.Tmax.value, 450.0)

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_coupled_power_cycle_requires_superhot_wellbores(self):
        with self.assertRaises(ValueError) as cm:
            self._model(
                {'Ramey Production Wellbore Model': True, **_FAST_SOLVE},
                without=('Production Wellbore Model',),
            )
        self.assertIn('requires Production Wellbore Model 2', str(cm.exception))

    def test_coupled_power_cycle_is_electricity_only(self):
        with self.assertRaises(ValueError) as cm:
            self._model({'End-Use Option': 2}, calculate=False)
        self.assertIn('supports End-Use Option', str(cm.exception))

    @unittest.skipUnless(SUPERHOT_WELLBORE_AVAILABLE, 'superhot-wellbore is not installed')
    def test_example_result(self):
        """The example input reproduces its checked-in result (see also test_geophires_examples)."""
        client = GeophiresXClient()
        result = client.get_geophires_result(GeophiresInputParameters(from_file_path=self._example_path()))
        expected = self._strip_metadata(GeophiresXResult(self._example_path().replace('.txt', '.out')))
        self.assertDictEqual(expected.result, self._strip_metadata(result).result)
