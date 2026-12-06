import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from geophires_x.Model import Model
from geophires_x_client import GeophiresXResult

CAMPUS = Path(__file__).resolve().parents[1] / 'examples' / 'example_campus_heating_cooling.txt'


class CombinedHeatingCoolingTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.tmp_path = Path(temp_dir.name)

    def campus_model(self, plant_type=10, allocation=60, efficiency=1.0, extra=''):
        text = CAMPUS.read_text().replace('Power Plant Type, 10', f'Power Plant Type, {plant_type}')
        text = text.replace('Heat Allocation to Chiller, 60', f'Heat Allocation to Chiller, {allocation}')
        text = text.replace('End-Use Efficiency Factor, 1', f'End-Use Efficiency Factor, {efficiency}')
        return self.read_model(text + '\n' + extra)

    def read_model(self, text):
        path = self.tmp_path / 'input.txt'
        path.write_text(text, encoding='utf-8')
        model = Model(enable_geophires_logging_config=False, input_file=path)
        model.read_parameters()
        return model

    def test_project_cashflow_at_ten_mw(self):
        model = self.campus_model()
        model.reserv.Calculate(model)
        wells, plant, econ = model.wellbores, model.surfaceplant, model.economics
        wells.Calculate(model)
        heat_capacity_rate = wells.nprod.value * wells.prodwellflowrate.value * model.reserv.cpwater.value
        wells.ProducedTemperature.value[:] = wells.Tinj.value + 10e6 / heat_capacity_rate
        plant.utilization_factor.value = 1000 / 8760
        plant.Calculate(model)
        econ.Calculate(model)

        np.testing.assert_allclose(plant.HeatExtracted.value, 10)
        np.testing.assert_allclose(plant.HeatProduced.value, 4)
        np.testing.assert_allclose(plant.chiller_heat_input.value, 6)
        np.testing.assert_allclose(plant.cooling_produced.value, 4.2)
        np.testing.assert_allclose(plant.HeatkWhProduced.value, 4e6)
        np.testing.assert_allclose(plant.cooling_kWh_Produced.value, 4.2e6)
        operating = slice(plant.construction_years.value, None)
        np.testing.assert_allclose(econ.HeatRevenue.value[operating], 0.160)
        np.testing.assert_allclose(econ.CoolingRevenue.value[operating], 0.252)
        np.testing.assert_allclose(
            econ.TotalRevenue.value[operating],
            0.412 - econ.Coam.value - plant.PumpingkWh.value * plant.electricity_cost_to_buy.value / 1e6,
        )
        np.testing.assert_allclose(
            sum(econ.TotalRevenue.value[: operating.start]), -econ.CCap.value, rtol=1e-6, atol=1e-12
        )

    def test_zero_percent_chiller_allocation(self):
        self.check_allocation(0)

    def test_sixty_percent_chiller_allocation(self):
        self.check_allocation(60)

    def test_full_chiller_allocation(self):
        self.check_allocation(100)

    def check_allocation(self, allocation):
        mixed, heat, cooling = [self.campus_model(plant_type, allocation, 0.8) for plant_type in (10, 9, 5)]
        for model in (mixed, heat, cooling):
            model.Calculate()
        f = allocation / 100
        plant = mixed.surfaceplant
        np.testing.assert_allclose(plant.HeatProduced.value, (1 - f) * heat.surfaceplant.HeatProduced.value)
        np.testing.assert_allclose(plant.cooling_produced.value, f * cooling.surfaceplant.cooling_produced.value)
        np.testing.assert_allclose(plant.HeatkWhProduced.value, (1 - f) * heat.surfaceplant.HeatkWhProduced.value)
        np.testing.assert_allclose(
            plant.cooling_kWh_Produced.value, f * cooling.surfaceplant.cooling_kWh_Produced.value
        )
        np.testing.assert_allclose(plant.PumpingkWh.value, heat.surfaceplant.PumpingkWh.value)
        np.testing.assert_allclose(
            plant.HeatExtracted.value, plant.direct_heat_input.value + plant.chiller_heat_input.value
        )
        np.testing.assert_allclose(
            mixed.economics.CCap.value,
            heat.economics.CCap.value + f * cooling.economics.chillercapex.value,
            rtol=1e-6,
            atol=1e-12,
        )
        assert np.isfinite(mixed.economics.LCOH.value)
        assert np.isfinite(mixed.economics.LCOC.value)

    def test_negative_chiller_allocation(self):
        with self.assertRaisesRegex(ValueError, 'Heat Allocation to Chiller'):
            self.campus_model(allocation=-1)

    def test_chiller_allocation_above_100(self):
        with self.assertRaisesRegex(ValueError, 'Heat Allocation to Chiller'):
            self.campus_model(allocation=101)

    def test_tabulated_ags_rejects_combined_plant(self):
        case = CAMPUS.with_name('Beckers_et_al_2023_Tabulated_Database_Uloop_water_heat.txt').read_text()
        for economics in (2, 4):
            with self.subTest(economics=economics):
                text = case + f'\nEconomic Model, {economics}\nPower Plant Type, 10\nHeat Allocation to Chiller, 60\n'
                with self.assertRaisesRegex(ValueError, 'tabulated AGS.*Power Plant Type 10'):
                    self.read_model(text)

    def test_thermal_only_carbon_capture_requires_electricity_generation(self):
        for plant_type in (9, 10):
            with self.subTest(plant_type=plant_type):
                with self.assertRaisesRegex(ValueError, 'S-DAC-GT requires on-site electricity generation'):
                    self.campus_model(plant_type=plant_type, extra='Do S-DAC-GT Calculations, True')

    def test_heat_addon_sales_and_adjusted_cooling_cost(self):
        base = self.campus_model(extra='Construction Years, 2')
        base.Calculate()
        for capex in (0, 2):
            with self.subTest(capex=capex):
                model = self.campus_model(
                    extra=f'Construction Years, 2\nAddOn Nickname 1, Heat recovery\nAddOn Heat Gained 1, 1000000\n'
                    f'AddOn CAPEX 1, {capex}'
                )
                model.Calculate()
                plant, econ, addons = model.surfaceplant, model.economics, model.addeconomics
                start = plant.construction_years.value
                base_net = np.array(base.economics.TotalRevenue.value[start:])
                np.testing.assert_allclose(econ.TotalRevenue.value[start:], base_net + 0.04)
                np.testing.assert_allclose(addons.ProjectCashFlow.value[start:], base_net + 0.04)
                np.testing.assert_allclose(addons.AddOnHeatRevenue.value, 0.04)
                self.assertAlmostEqual(sum(addons.ProjectCashFlow.value[:start]), -(econ.CCap.value + capex))
                self.assertAlmostEqual(addons.LCOC.value, addons.LCOH.value / plant.absorption_chiller_cop.value)
                if capex:
                    self.assertGreater(addons.LCOC.value, econ.LCOC.value)
                else:
                    self.assertAlmostEqual(addons.LCOC.value, econ.LCOC.value)
                report = self.tmp_path / 'addons.out'
                model.outputs.output_file = model.addoutputs.output_file = str(report)
                model.outputs.PrintOutputs(model)
                adjusted = GeophiresXResult(report).result['EXTENDED ECONOMICS']
                self.assertEqual(
                    adjusted['Adjusted Project LCOC (after incentives, grants, AddOns,etc)']['value'],
                    round(addons.LCOC.value, 2),
                )

    def test_combined_html_and_improved_text_reports(self):
        html = self.tmp_path / 'campus.html'
        text = self.tmp_path / 'rich.txt'
        model = self.campus_model(extra=f'HTML Output File, {html}\nImproved Text Output File, {text}')
        model.Calculate()
        model.outputs.output_file = str(self.tmp_path / 'campus.out')
        with redirect_stdout(StringIO()):
            model.outputs.PrintOutputs(model)
        for file in (html, text):
            with self.subTest(report=file.suffix):
                report = file.read_text(encoding='utf-8')
                for label in (
                    'Average Cooling Production',
                    'LCOH',
                    'LCOC',
                    'Chiller Driving Heat',
                    'Useful Heating',
                    'Useful Cooling',
                ):
                    self.assertIn(label, report)
                self.assertIn('32.3328', report)
                self.assertIn('33.9494', report)
