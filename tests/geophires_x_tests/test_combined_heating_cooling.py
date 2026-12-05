import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from geophires_x.Model import Model

CAMPUS = Path(__file__).resolve().parents[1] / 'examples' / 'example_campus_heating_cooling.txt'


class CombinedHeatingCoolingTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.tmp_path = Path(temp_dir.name)

    def campus_model(self, plant_type=10, allocation=60, efficiency=1.0):
        text = CAMPUS.read_text().replace('Power Plant Type, 10', f'Power Plant Type, {plant_type}')
        text = text.replace('Heat Allocation to Chiller, 60', f'Heat Allocation to Chiller, {allocation}')
        text = text.replace('End-Use Efficiency Factor, 1', f'End-Use Efficiency Factor, {efficiency}')
        path = self.tmp_path / 'campus.txt'
        path.write_text(text)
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
