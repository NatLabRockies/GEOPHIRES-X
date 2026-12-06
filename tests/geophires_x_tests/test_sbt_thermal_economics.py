import tempfile
import unittest
from pathlib import Path

import numpy as np

from geophires_x.Model import Model
from geophires_x.OptionList import PlantType
from geophires_x.SBTEconomics import SBTEconomics

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'example_SBT_ULoop.txt'


class SbtThermalEconomicsTestCase(unittest.TestCase):
    def run_plant(self, plant_type, allocation=None, laterals=1):
        params = {
            'Number of Multilateral Sections': laterals,
            'End-Use Option': 2,
            'Power Plant Type': plant_type.int_value,
            'Economic Model': 2,
            'SBT Generate Wireframe Graphics': 'False',
            'SBT Accuracy Desired': 1,
            'Reservoir Impedance': 0.3,
            'Discretization Length': 200,
            'SBT Final Timestep Count': 12,
            'Plant Lifetime': 3,
            'Construction Years': 2,
            'End-Use Efficiency Factor': 0.8,
            'Absorption Chiller COP': 0.7,
            'Starting Heat Sale Price': 0.04,
            'Ending Heat Sale Price': 0.04,
            'Starting Cooling Sale Price': 0.06,
            'Ending Cooling Sale Price': 0.06,
            'Royalty Rate': 0.04,
            'Royalty Revenue Basis': 4,
        }
        if allocation is not None:
            params['Heat Allocation to Chiller'] = allocation
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sbt.txt'
            path.write_text(
                EXAMPLE.read_text(encoding='utf-8') + '\n' + '\n'.join(f'{k}, {v}' for k, v in params.items()),
                encoding='utf-8',
            )
            model = Model(enable_geophires_logging_config=False, input_file=path)
            model.read_parameters()
            model.Calculate()
        self.assertIsInstance(model.economics, SBTEconomics)
        self.assertEqual(model.surfaceplant.plant_type.value, plant_type)
        self.assertGreater(model.economics.Cwell.value, 0)
        if laterals > 1:
            self.assertGreater(model.economics.cost_lateral_section.value, 0)
        return model

    def check_product_revenue(self, model, chiller_fraction):
        plant, econ = model.surfaceplant, model.economics
        operating = slice(plant.construction_years.value, None)
        available = np.asarray(plant.HeatkWhExtracted.value) * 0.8
        self.assertTrue(np.all(available > 0))
        heat = available * (1 - chiller_fraction) * 0.04 / 1e6
        cooling = available * chiller_fraction * 0.7 * 0.06 / 1e6
        np.testing.assert_allclose(econ.HeatRevenue.value[operating], heat)
        np.testing.assert_allclose(econ.CoolingRevenue.value[operating], cooling)
        np.testing.assert_allclose(econ.annual_royalty_cost.value[operating], 0.04 * (heat + cooling))
        np.testing.assert_allclose(econ.TotalCummRevenue.value, np.cumsum(econ.TotalRevenue.value))
        return heat + cooling

    def test_single_lateral_single_product_sales(self):
        for plant_type, fraction in [(PlantType.INDUSTRIAL, 0), (PlantType.ABSORPTION_CHILLER, 1)]:
            with self.subTest(plant=plant_type):
                self.check_product_revenue(self.run_plant(plant_type), fraction)

    @unittest.skipUnless('HEATING_AND_COOLING' in PlantType.__members__, 'Requires the combined plant from #559')
    def test_combined_product_sales_and_cashflow(self):
        for allocation, laterals in [(0, 1), (60, 1), (100, 1), (60, 2)]:
            with self.subTest(allocation=allocation, laterals=laterals):
                model = self.run_plant(PlantType.HEATING_AND_COOLING, allocation, laterals)
                sales = self.check_product_revenue(model, allocation / 100)
                plant, econ = model.surfaceplant, model.economics
                construction = plant.construction_years.value
                pumping = plant.PumpingkWh.value * plant.electricity_cost_to_buy.value / 1e6
                self.assertGreater(np.mean(pumping), 0)
                self.assertAlmostEqual(econ.averageannualpumpingcosts.value, np.mean(pumping))
                self.assertAlmostEqual(econ.chilleropex.value, 0.02 * econ.chillercapex.value)
                # Coam includes average royalties. Cash flow charges the actual year's royalty.
                fixed_om = econ.Coam.value - econ.royalties_average_annual_cost.value
                np.testing.assert_allclose(econ.TotalRevenue.value[construction:], sales * 0.96 - fixed_om - pumping)
                np.testing.assert_allclose(econ.TotalRevenue.value[:construction], -econ.CCap.value / construction)
