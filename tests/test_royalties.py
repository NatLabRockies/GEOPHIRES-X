import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import numpy_financial as npf
import pytest

from geophires_x.OptionList import RoyaltyRevenueBasis
from tests.geophires_x_tests import test_economics_sam as sam_tests

EXAMPLES = Path(__file__).parent / 'examples'


def simulate(file, **params):
    from geophires_x.Reservoir import Reservoir

    # Each scenario builds a new model. Release prior runs held by the reservoir calculation cache.
    Reservoir.Calculate.cache_clear()
    return sam_tests.EconomicsSamTestCase._new_model(EXAMPLES / file, params)


def cash_row(econ, label):
    rows = econ.sam_economics_calculations.sam_cash_flow_profile
    return np.array([float(v or 0) for v in next(row[1:] for row in rows if row[0] == label)])


def check_holder(econ):
    components = np.asarray([p.value for p in econ.annual_royalty_components.values()])
    np.testing.assert_allclose(components.sum(axis=0), econ.annual_royalty_cost.value)
    assert econ.royalty_holder_total_revenue.value == pytest.approx(components.sum())
    expected = npf.npv(econ.royalty_holder_discount_rate.value, components.sum(axis=0))
    if econ.discount_initial_year_cashflow.value:
        expected /= 1 + econ.royalty_holder_discount_rate.value
    assert econ.royalty_holder_npv.value == pytest.approx(expected)


class RoyaltyTestCase(unittest.TestCase):
    def use_model_directory(self):
        import geophires_x

        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(Path(geophires_x.__file__).parent)

    def temporary_directory(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name)

    def test_chp_royalties_reconcile_on_both_sides_31(self):
        self.check_chp_royalties_reconcile_on_both_sides(31)

    def test_chp_royalties_reconcile_on_both_sides_32(self):
        self.check_chp_royalties_reconcile_on_both_sides(32)

    def test_chp_royalties_reconcile_on_both_sides_41(self):
        self.check_chp_royalties_reconcile_on_both_sides(41)

    def test_chp_royalties_reconcile_on_both_sides_42(self):
        self.check_chp_royalties_reconcile_on_both_sides(42)

    def test_chp_royalties_reconcile_on_both_sides_51(self):
        self.check_chp_royalties_reconcile_on_both_sides(51)

    def test_chp_royalties_reconcile_on_both_sides_52(self):
        self.check_chp_royalties_reconcile_on_both_sides(52)

    def check_chp_royalties_reconcile_on_both_sides(self, end_use):
        case = 'example_SAM-single-owner-PPA-7_chp.txt'
        params = {
            'End-Use Option': end_use,
            'Starting Heat Sale Price': 0.05,
            'Ending Heat Sale Price': 0.05,
            'Production Tax Credit Heat': 0.01,
            'Royalty Supplemental Payments': '1, 0, 0, 0.25',
        }
        base = simulate(case, **params)
        project = simulate(case, **params, **{'Royalty Revenue Basis': 4, 'Royalty Rate': 0.04})
        econ = project.economics
        construction = project.surfaceplant.construction_years.value
        heat = np.asarray(project.surfaceplant.HeatkWhProduced.value) * 0.05 * 0.04
        assert heat.max() > 0
        np.testing.assert_allclose(
            cash_row(econ, 'Heat royalty included in fixed O&M ($)')[construction:], heat, atol=0.51
        )
        np.testing.assert_allclose(
            (cash_row(econ, 'O&M fixed expense ($)') - cash_row(base.economics, 'O&M fixed expense ($)'))[
                construction:
            ],
            heat,
            atol=1,
        )
        electricity = cash_row(econ, 'PPA revenue ($)')[construction:] * 0.04
        np.testing.assert_allclose(
            econ.annual_royalty_cost.value[construction:], 0.25 + (heat + electricity) / 1e6, atol=1e-6
        )
        np.testing.assert_allclose(econ.annual_royalty_cost.value[:construction], [1, 0, 0])
        assert econ.ProjectNPV.value < base.economics.ProjectNPV.value
        check_holder(econ)

    def test_chp_contract_elections_and_zero_deliveries(self):
        model = simulate('example_SAM-single-owner-PPA-7_chp.txt', **{'Royalty Rate': 0.04})
        plant, econ = model.surfaceplant, model.economics
        n = plant.plant_lifetime.value
        plant.NetkWhProduced.value = np.full(n, 100_000_000.0)
        plant.HeatkWhProduced.value = np.full(n, 100_000_000.0)
        plant.HeatkWhProduced.value[-1] = 0.0
        econ.ElecStartPrice.value = econ.ElecEndPrice.value = 0.10
        econ.HeatStartPrice.value = econ.HeatEndPrice.value = 0.05
        for basis, first_year, final_year in [
            (RoyaltyRevenueBasis.ELECTRICITY, 400_000, 400_000),
            (RoyaltyRevenueBasis.HEAT, 200_000, 0),
            (RoyaltyRevenueBasis.ALL, 600_000, 400_000),
        ]:
            econ.royalty_revenue_basis.value = basis
            costs = sum(econ.production_royalties_usd(model, include_electricity=True).values())
            assert costs[0] == pytest.approx(first_year)
            assert costs[-1] == pytest.approx(final_year)

    def test_sam_thermal_royalty_heat(self):
        self.check_sam_thermal_royalty('example_SAM-single-owner-PPA-8_heat.txt', 2, 'Heat', 'HeatkWhProduced')

    def test_sam_thermal_royalty_cooling(self):
        self.check_sam_thermal_royalty(
            'example_SAM-single-owner-PPA-9_cooling.txt', 3, 'Cooling', 'cooling_kWh_Produced'
        )

    def check_sam_thermal_royalty(self, file, basis, product, energy):
        params = {
            'Starting ' + product + ' Sale Price': 0.03,
            'Ending ' + product + ' Sale Price': 0.03,
            'Production Tax Credit ' + product: 0.01,
        }
        base = simulate(file, **params)
        model = simulate(file, **params, **{'Royalty Revenue Basis': basis, 'Royalty Rate Schedule': '.02, .04'})
        econ = model.economics
        start = model.surfaceplant.construction_years.value
        expected = getattr(model.surfaceplant, energy).value * 0.03 * np.array(econ.get_royalty_rate_schedule(model))
        np.testing.assert_allclose(
            (cash_row(econ, 'O&M fixed expense ($)') - cash_row(base.economics, 'O&M fixed expense ($)'))[start:],
            expected,
            atol=1,
        )
        np.testing.assert_allclose(cash_row(econ, 'O&M production-based expense ($)'), 0)
        np.testing.assert_allclose(econ.annual_royalty_cost.value[start:], expected / 1e6)
        check_holder(econ)

    def test_conventional_models_apply_actual_annual_cost_fcr(self):
        self.check_conventional_models_apply_actual_annual_cost(1)

    def test_conventional_models_apply_actual_annual_cost_standardized(self):
        self.check_conventional_models_apply_actual_annual_cost(2)

    def test_conventional_models_apply_actual_annual_cost_bicycle(self):
        self.check_conventional_models_apply_actual_annual_cost(3)

    def check_conventional_models_apply_actual_annual_cost(self, economic_model):
        params = {
            'Economic Model': economic_model,
            'Construction Years': 3,
            'Starting Electricity Sale Price': 0.1,
            'Ending Electricity Sale Price': 0.1,
            'Production Tax Credit Electricity': 0.02,
        }
        base = simulate('example1.txt', **params)
        model = simulate(
            'example1.txt',
            **params,
            **{'Royalty Rate Schedule': '.01, .02', 'Royalty Supplemental Payments': '1, 2, 0'},
        )
        econ = model.economics
        earned = model.surfaceplant.NetkWhProduced.value * 0.1 * np.array(econ.get_royalty_rate_schedule(model)) / 1e6
        expected = np.r_[[1.0, 2.0, 0.0], earned]
        np.testing.assert_allclose(econ.annual_royalty_cost.value, expected)
        np.testing.assert_allclose(np.subtract(base.economics.TotalRevenue.value, econ.TotalRevenue.value), expected)
        assert econ.CCap.value - base.economics.CCap.value == pytest.approx(3.0)
        assert econ.Coam.value - base.economics.Coam.value == pytest.approx(earned.mean())
        assert econ.ProjectNPV.value < base.economics.ProjectNPV.value
        assert econ.LCOE.value > base.economics.LCOE.value
        check_holder(econ)

    def test_sam_chp_contract_elections_electricity(self):
        self.check_sam_chp_contract_elections('Electricity', 400000.0)

    def test_sam_chp_contract_elections_heat(self):
        self.check_sam_chp_contract_elections('Heat', 200000.0)

    def test_sam_chp_contract_elections_all_sales(self):
        self.check_sam_chp_contract_elections('All energy sales', 600000.0)

    def check_sam_chp_contract_elections(self, basis, expected):
        case = 'example_SAM-single-owner-PPA-7_chp.txt'
        baseline = simulate(case)
        start = baseline.surfaceplant.construction_years.value
        first_elec_kwh = (
            cash_row(baseline.economics, 'PPA revenue ($)')[start] / baseline.economics.ElecStartPrice.value
        )
        first_heat_kwh = baseline.surfaceplant.HeatkWhProduced.value[0]
        project = simulate(
            case,
            **{
                'Starting Electricity Sale Price': 10_000_000 / first_elec_kwh,
                'Starting Heat Sale Price': 5_000_000 / first_heat_kwh,
                'Ending Heat Sale Price': 1.0,
                'Royalty Rate': 0.04,
                'Royalty Revenue Basis': basis,
            },
        )
        assert project.economics.annual_royalty_cost.value[start] * 1e6 == pytest.approx(expected, abs=1.0)
        check_holder(project.economics)

    def test_surface_application_royalty_heat_pump(self):
        self.check_surface_application_royalty('example10_HP.txt', 2, 'Heat')

    def test_surface_application_royalty_district_heating(self):
        self.check_surface_application_royalty('example12_DH.txt', 2, 'Heat')

    def test_surface_application_royalty_absorption_chiller(self):
        self.check_surface_application_royalty('example11_AC.txt', 4, 'Cooling')

    def test_surface_application_royalty_storage(self):
        self.check_surface_application_royalty('SUTRAExample1.txt', 2, 'Heat')

    def test_surface_application_royalty_coaxial_heat(self):
        self.check_surface_application_royalty(
            'Beckers_et_al_2023_Tabulated_Database_Coaxial_water_heat.txt', 2, 'Heat'
        )

    def test_surface_application_royalty_uloop_electricity(self):
        self.check_surface_application_royalty(
            'Beckers_et_al_2023_Tabulated_Database_Uloop_water_elec.txt', 1, 'Electricity'
        )

    def test_surface_application_royalty_sbt_electricity(self):
        self.check_surface_application_royalty('example_SBT_Lo_T.txt', 1, 'Electricity')

    def check_surface_application_royalty(self, file, basis, product):
        from geophires_x_client import GeophiresXResult

        work_dir = self.temporary_directory()
        self.use_model_directory()
        model = simulate(
            file,
            **{
                'Royalty Revenue Basis': basis,
                'Royalty Rate': 0.04,
                'Starting ' + product + ' Sale Price': 0.1,
                'Ending ' + product + ' Sale Price': 0.1,
                'Royalty Supplemental Payments': '.75, 0',
            },
        )
        econ = model.economics
        check_holder(econ)
        start = model.surfaceplant.construction_years.value
        plant = model.surfaceplant
        if file == 'SUTRAExample1.txt':
            energy = plant.AnnualRecoveredHeatDelivered.quantity().to('kWh/yr').magnitude
        elif 'Coaxial_water_heat' in file:
            energy = plant.Annual_heat_production
        elif 'Uloop_water_elec' in file:
            energy = plant.Annual_electricity_production - plant.Annual_pumping_power
        elif file == 'example12_DH.txt':
            energy = plant.dh_geothermal_heating.value.reshape(-1, 365).sum(axis=1) * 24_000
        elif product == 'Heat':
            energy = plant.HeatkWhProduced.value
        elif product == 'Cooling':
            energy = plant.cooling_kWh_Produced.value
        else:
            energy = plant.NetkWhProduced.value
        expected = np.maximum(energy, 0.0) * 0.1 * 0.04 / 1e6
        assert expected.max() > 0
        np.testing.assert_allclose(econ.annual_royalty_cost.value[start:], expected)
        if file == 'SUTRAExample1.txt' or 'Tabulated_Database' in file:
            reference = simulate(file).economics
            discount = (1 + econ.discountrate.value) ** -np.arange(len(energy), dtype=float)
            present_cost_musd = 0.75 + sum(expected * discount)
            if file == 'SUTRAExample1.txt':
                total_delivery_kwh = plant.AnnualTotalHeatProduced.quantity().to('kWh/yr').magnitude
                delta = present_cost_musd * 1e8 / sum(total_delivery_kwh * discount)
                assert econ.LCOH.value - reference.LCOH.value == pytest.approx(delta)
                np.testing.assert_allclose(econ.Coam.value - reference.Coam.value, expected * 1e3)
            else:
                delta = present_cost_musd * 1e9 / sum(energy * discount)
                cost = 'LCOH' if product == 'Heat' else 'LCOE'
                assert getattr(econ, cost).value - getattr(reference, cost).value == pytest.approx(delta)
                assert econ.Coam.value - reference.Coam.value == pytest.approx(expected.mean() * 1e3)

        model.outputs.output_file = str(work_dir / 'report.out')
        model.outputs.PrintOutputs(model)
        parsed = GeophiresXResult(model.outputs.output_file)
        np.testing.assert_allclose(
            [row[-1] for row in parsed.result['ROYALTY PAYMENT PROFILE'][1:]],
            econ.annual_royalty_cost.value,
            atol=0.00000051,
        )

    def test_non_sam_addon_project_and_incremental_royalties(self):
        base = simulate('example1_addons.txt')
        model = simulate('example1_addons.txt', **{'Royalty Rate': 0.04, 'Royalty Supplemental Payments': '1, 0'})
        econ = model.economics
        check_holder(econ)
        addons = model.addeconomics
        np.testing.assert_allclose(
            np.subtract(base.addeconomics.ProjectCashFlow.value, addons.ProjectCashFlow.value),
            econ.annual_royalty_cost.value,
        )
        assert addons.AdjustedProjectCAPEX.value - base.addeconomics.AdjustedProjectCAPEX.value == pytest.approx(1.0)

    def test_invalid_royalty_basis(self):
        with self.assertRaisesRegex(ValueError, 'Unknown Royalty Revenue Basis'):
            simulate('example1.txt', **{'Royalty Revenue Basis': '2.7'})

    def test_levelized_cost_uses_payment_year_fcr(self):
        self.check_levelized_cost_uses_payment_year(1)

    def test_levelized_cost_uses_payment_year_standardized(self):
        self.check_levelized_cost_uses_payment_year(2)

    def test_levelized_cost_uses_payment_year_bicycle(self):
        self.check_levelized_cost_uses_payment_year(3)

    def check_levelized_cost_uses_payment_year(self, economic_model):
        params = {'Economic Model': economic_model, 'Construction Years': 2}
        early = simulate('example1.txt', **params, **{'Royalty Supplemental Payments': '0, 0, 1, 0'})
        late = simulate('example1.txt', **params, **{'Royalty Supplemental Payments': '0, 0, 0, 1, 0'})
        econ = early.economics
        kwh = early.surfaceplant.NetkWhProduced.value
        if economic_model == 1:
            expected_delta = 0.0
        elif economic_model == 2:
            discount = (1 + econ.discountrate.value) ** -np.arange(len(kwh), dtype=float)
            expected_delta = (discount[0] - discount[1]) * 1e8 / sum(kwh * discount)
        else:
            years = np.arange(1, len(kwh) + 1)
            cost_of_capital = (
                econ.FIB.value * econ.BIR.value * (1 - econ.CTR.value) + (1 - econ.FIB.value) * econ.EIR.value
            )
            discount = (1 + cost_of_capital) ** -years
            inflated_kwh = kwh * (1 + econ.RINFL.value) ** years
            expected_delta = (discount[0] - discount[1]) / (1 - econ.GTR.value) * 1e8 / sum(inflated_kwh * discount)
        assert econ.LCOE.value - late.economics.LCOE.value == pytest.approx(expected_delta, abs=1e-10)

    def test_sam_recalculation_replaces_prior_payment_stream(self):
        model = simulate('example_CHP_royalties.txt')
        econ = model.economics
        assert sum(econ.annual_royalty_components['Heat'].value) > 0
        econ.royalty_revenue_basis.value = RoyaltyRevenueBasis.ELECTRICITY
        model.Calculate()
        # Use the recomputed year's sales as deliveries can change between physics runs.
        start = model.surfaceplant.construction_years.value
        expected = cash_row(econ, 'PPA revenue ($)')[start:] * 0.04 / 1e6 + 0.1
        np.testing.assert_allclose(econ.annual_royalty_cost.value[start:], expected, atol=1e-6)
        np.testing.assert_array_equal(econ.annual_royalty_components['Heat'].value, 0.0)
        assert econ.royalty_holder_total_revenue.value > 0
        econ.royalty_rate.Provided = False
        econ.royalty_supplemental_payments.Provided = False
        model.Calculate()
        assert econ.annual_royalty_cost.value == []
        assert econ.royalty_holder_total_revenue.value == 0

    def test_cli_json_addon_retains_project_royalties(self):
        import json
        import subprocess
        import sys

        work_dir = self.temporary_directory()
        output = work_dir / 'addons.out'
        input_file = work_dir / 'addons.txt'
        input_file.write_text(
            (EXAMPLES / 'example1_addons.txt').read_text(encoding='utf-8')
            + '\nRoyalty Rate, 0.04\nRoyalty Supplemental Payments, 1, 0\n',
            encoding='utf-8',
        )
        subprocess.run(  # noqa: S603 - fixed interpreter, module and test-owned paths
            [sys.executable, '-m', 'geophires_x', str(input_file), str(output)],
            cwd=work_dir,
            check=True,
            capture_output=True,
        )
        result = json.loads(output.with_suffix('.json').read_text(encoding='utf-8'))
        payments = result['Annual Royalty Cost']['value']
        assert payments[0] == 1.0
        assert result['Royalty Holder Total Revenue']['value'] == pytest.approx(sum(payments))
        assert sum(result['Annual Electricity Royalty Payments']['value']) > 0.0

    def test_sam_thermal_sales_expenses_and_financing_heat_pump(self):
        self.check_sam_thermal_sales_expenses_and_financing('heat_pump')

    def test_sam_thermal_sales_expenses_and_financing_district_heating(self):
        self.check_sam_thermal_sales_expenses_and_financing('district_heating')

    def test_sam_thermal_sales_expenses_and_financing_storage(self):
        self.check_sam_thermal_sales_expenses_and_financing('storage')

    def check_sam_thermal_sales_expenses_and_financing(self, application):
        from geophires_x_client import GeophiresXResult

        work_dir = self.temporary_directory()
        self.use_model_directory()
        model = simulate(f'example_SAM_{application}_royalties.txt', **{'Production Tax Credit Heat': 0.01})
        plant, econ = model.surfaceplant, model.economics
        start = plant.construction_years.value
        tariff = plant.electricity_cost_to_buy.quantity().to('USD/kWh').magnitude
        pumping = plant.PumpingkWh.quantity().to('kWh/yr').magnitude * tariff
        purchases = {'Well pumping electricity': pumping}
        base_om = 0.0
        if application == 'storage':
            geothermal = plant.AnnualRecoveredHeatDelivered.value * 1e6
            auxiliary = plant.AnnualAuxiliaryHeatProduced.value * 1e6
            purchases['Storage charging heat'] = -plant.AnnualHeatInjected.value * 1e6 * 0.015
            np.testing.assert_allclose(plant.AnnualTotalHeatProduced.value * 1e6, geothermal + auxiliary)
            assert np.max(purchases['Storage charging heat']) > 0
        else:
            base_om = (econ.Coam.value - econ.royalties_average_annual_cost.value) * 1e6
            if application == 'district_heating':
                geothermal = plant.dh_geothermal_heating.value.reshape(-1, 365).sum(axis=1) * 24_000
                auxiliary = plant.dh_natural_gas_heating.value.reshape(-1, 365).sum(axis=1) * 24_000
                np.testing.assert_allclose(geothermal + auxiliary, np.sum(plant.daily_heating_demand.value) * 1000)
                assert econ.dhdistrictcost.value > 0
                assert econ.dhdistrictoandmcost.value > 0
            else:
                geothermal = plant.HeatkWhProduced.value
                auxiliary = np.zeros_like(geothermal)
                purchases['Heat pump compressor electricity'] = plant.heat_pump_electricity_kwh_used.value * tariff
        if application != 'heat_pump':
            np.testing.assert_allclose(cash_row(econ, 'Geothermal heat delivered (kWh)')[start:], geothermal, atol=0.51)
            np.testing.assert_allclose(cash_row(econ, 'Auxiliary heat delivered (kWh)')[start:], auxiliary, atol=0.51)
            assert max(auxiliary) > 0
            purchases['Auxiliary boiler fuel'] = auxiliary * econ.ngprice.value / econ.peakingboilerefficiency.value
        for label, purchase in purchases.items():
            np.testing.assert_allclose(
                cash_row(econ, label + ' included in fixed O&M ($)')[start:], purchase, atol=0.51
            )
        deliveries = geothermal + auxiliary
        np.testing.assert_allclose(cash_row(econ, 'Heat provided (kWh)')[start:], deliveries, atol=0.51)
        np.testing.assert_allclose(cash_row(econ, 'Heat revenue ($)')[start:], deliveries * 0.05, atol=0.51)
        credit = geothermal * econ.PTCHeatPrice
        np.testing.assert_allclose(cash_row(econ, 'Heat production credit revenue ($)')[start:], credit, atol=0.51)
        rates = np.array([0.04] * 10 + [0.05] * (len(deliveries) - 10))
        royalties = geothermal * 0.05 * rates + 20_000
        np.testing.assert_allclose(econ.annual_royalty_cost.value[:start], [0.1, 0])
        np.testing.assert_allclose(np.asarray(econ.annual_royalty_cost.value[start:]) * 1e6, royalties)
        np.testing.assert_allclose(
            cash_row(econ, 'O&M fixed expense ($)')[start:], base_om + sum(purchases.values()) + royalties, atol=1
        )
        check_holder(econ)
        np.testing.assert_allclose(
            np.asarray(econ.TotalRevenue.value) * 1e6, cash_row(econ, 'After-tax net cash flow ($)'), atol=1.0
        )
        assert econ.capex_total.value >= econ.overnight_capital_cost.value + 0.099
        assert econ.LCOH.value > 0
        model.outputs.output_file = work_dir / 'sam.out'
        model.outputs.PrintOutputs(model)
        parsed = GeophiresXResult(model.outputs.output_file)
        assert parsed.result['ROYALTY PAYMENT PROFILE']
        assert parsed.result['SAM CASH FLOW PROFILE']
        assert 'SAM CASH FLOW PROFILE' in parsed.as_csv()

    def test_district_heating_contract_elections(self):
        from geophires_x_client import GeophiresXResult

        work_dir = self.temporary_directory()
        # 100 GWh of annual load. Size the wells for a steady 80 GWh and let the peaker meet the balance.
        demand = work_dir / 'district-demand.csv'
        demand.write_text('MWh per day\n' + (f'{100_000 / 365}\n' * 365), encoding='utf-8')
        params = {
            'Economic Model': 5,
            'District Heating Demand File Name': str(demand),
            'District Heating Demand Data Column Number': 1,
            'District Heating Demand Data Time Resolution': 2,
            'Drawdown Parameter': 0,
            'Ramey Production Wellbore Model': 0,
            'Production Wellbore Temperature Drop': 0,
            'Production Flow Rate per Well': 26.2399848884,
            'Royalty Revenue Basis': 'Heat',
            'Royalty Rate Schedule': '0.04',
            'Royalty Supplemental Payments': '0',
            'Production Tax Credit Heat': 0.01,
        }
        fixed_om = []
        for election, expected in [(None, 160_000), ('Geothermal heat', 160_000), ('All customer heat', 200_000)]:
            contract = {} if election is None else {'District Heating Royalty Basis': election}
            project = simulate('example_SAM_district_heating_royalties.txt', **params, **contract)
            econ = project.economics
            start = project.surfaceplant.construction_years.value
            np.testing.assert_allclose(cash_row(econ, 'Heat revenue ($)')[start:], 5_000_000, atol=1.0)
            np.testing.assert_allclose(cash_row(econ, 'Geothermal heat delivered (kWh)')[start:], 80e6, atol=1.0)
            np.testing.assert_allclose(cash_row(econ, 'Auxiliary heat delivered (kWh)')[start:], 20e6, atol=1.0)
            np.testing.assert_allclose(
                cash_row(econ, 'Heat production credit revenue ($)')[start:],
                80e6 * np.array(econ.PTCHeatPrice),
                atol=1.0,
            )
            np.testing.assert_allclose(
                cash_row(econ, 'Heat royalty included in fixed O&M ($)')[start:], expected, atol=1.0
            )
            np.testing.assert_allclose(econ.annual_royalty_components['Heat'].value[start:], expected / 1e6)
            check_holder(econ)
            project.outputs.output_file = work_dir / 'district.out'
            project.outputs.PrintOutputs(project)
            report = GeophiresXResult(project.outputs.output_file)
            assert report.result['EXTENDED ECONOMICS']['District Heating Royalty Basis']['value'] == (
                election or 'Geothermal heat'
            )
            fixed_om.append(cash_row(econ, 'O&M fixed expense ($)')[start:])
        np.testing.assert_allclose(fixed_om[1], fixed_om[0])
        np.testing.assert_allclose(fixed_om[2] - fixed_om[0], 40_000, atol=1.0)

        electricity_only = simulate(
            'example_SAM_district_heating_royalties.txt',
            **{**params, 'Royalty Revenue Basis': 'Electricity', 'District Heating Royalty Basis': 2},
        )
        np.testing.assert_allclose(electricity_only.economics.annual_royalty_cost.value, 0)
        with self.assertRaisesRegex(ValueError, 'Unknown District Heating Royalty Basis'):
            simulate(
                'example_SAM_district_heating_royalties.txt', **params, **{'District Heating Royalty Basis': 'invalid'}
            )

    def test_same_heat_contract_across_economic_models_heat_pump(self):
        self.check_same_heat_contract_across_economic_models('example10_HP.txt')

    def test_same_heat_contract_across_economic_models_district_heating(self):
        self.check_same_heat_contract_across_economic_models('example12_DH.txt')

    def test_same_heat_contract_across_economic_models_storage(self):
        self.check_same_heat_contract_across_economic_models('SUTRAExample1.txt')

    def check_same_heat_contract_across_economic_models(self, file):

        self.use_model_directory()
        params = {
            'Royalty Revenue Basis': 'Heat',
            'Royalty Rate Schedule': '0.02 * 3, 0.05',
            'Royalty Supplemental Payments': '0.5, 0, 0.1',
            'Construction Years': 2,
        }
        if file == 'example12_DH.txt':
            params['District Heating Royalty Basis'] = 2
        reference = simulate(file, **params, **{'Economic Model': 5}).economics
        for economic_model in [2] if file.startswith('SUTRA') else [1, 2, 3]:
            econ = simulate(file, **params, **{'Economic Model': economic_model}).economics
            np.testing.assert_allclose(econ.annual_royalty_cost.value, reference.annual_royalty_cost.value)
            assert econ.royalty_holder_npv.value == pytest.approx(reference.royalty_holder_npv.value)

    def test_sam_storage_charging_changes_expenses_only(self):

        self.use_model_directory()
        free = simulate('SUTRAExample1.txt', **{'Economic Model': 5, 'Royalty Rate': 0.04, 'Royalty Revenue Basis': 2})
        paid = simulate(
            'SUTRAExample1.txt',
            **{
                'Economic Model': 5,
                'Royalty Rate': 0.04,
                'Royalty Revenue Basis': 2,
                'Storage Charging Heat Price': 0.025,
            },
        )
        assert paid.economics.ProjectNPV.value < free.economics.ProjectNPV.value
        assert paid.economics.LCOH.value > free.economics.LCOH.value
        np.testing.assert_allclose(paid.economics.annual_royalty_cost.value, free.economics.annual_royalty_cost.value)
        start = paid.surfaceplant.construction_years.value
        np.testing.assert_allclose(
            (cash_row(paid.economics, 'O&M fixed expense ($)') - cash_row(free.economics, 'O&M fixed expense ($)'))[
                start:
            ],
            -paid.surfaceplant.AnnualHeatInjected.value * 1e6 * 0.025,
            atol=1,
        )

    def test_sutra_interval_heat_and_electricity_balance(self):

        self.use_model_directory()
        model = simulate('SUTRAExample1.txt')
        # Four interval energies in kWh. The recovery interval straddles the year boundary.
        edges = np.array([0.0, 4000.0, 8000.0, 9532.0, 17532.0])
        model.reserv.TimeProfile.value = np.column_stack((edges[:-1], edges[1:])).ravel()
        model.reserv.TargetHeat.value = np.repeat([-80.0, 0.0, 80.0, 40.0], 2)
        model.reserv.SimulatedHeat.value = np.repeat([-100.0, 15.0, 100.0, 0.0], 2)
        model.wellbores.PumpingPower.value = np.array([2.0, 2.0, 2.0, 2.0, 2.0])
        plant = model.surfaceplant
        plant.Calculate(model)
        np.testing.assert_allclose(plant.AnnualRecoveredHeatDelivered.value * 1e6, [40.0, 40.0])
        np.testing.assert_allclose(plant.AnnualAuxiliaryHeatProduced.value * 1e6, [0.0, 40.0])
        np.testing.assert_allclose(plant.AnnualHeatProduced.value * 1e6, [65.0, 50.0])
        np.testing.assert_allclose(plant.AnnualHeatInjected.value * 1e6, [-100.0, 0.0])
        np.testing.assert_allclose(plant.AnnualTotalHeatProduced.value * 1e6, [40.0, 80.0])
        np.testing.assert_allclose(plant.PumpingkWh.value, [2 * 8766, 2 * 8766])

    def test_native_storage_levelized_heat_cost_in_dollars(self):

        self.use_model_directory()
        model = simulate('SUTRAExample1.txt')
        plant, econ = model.surfaceplant, model.economics
        discount = (1 + econ.discountrate.value) ** -np.arange(plant.plant_lifetime.value, dtype=float)
        capex = econ.CCap.quantity().to('USD').magnitude * (1 + econ.inflrateconstruction.value)
        opex = (
            plant.PumpingkWh.value * plant.electricity_cost_to_buy.value
            + plant.AnnualAuxiliaryHeatProduced.value * 1e6 * econ.ngprice.value / econ.peakingboilerefficiency.value
        )
        cost = (capex + sum(discount * opex)) / sum(discount * plant.AnnualTotalHeatProduced.value * 1e6)
        assert econ.LCOH.value == pytest.approx(100 * cost)

    def test_storage_zero_tariff_with_financial_addons(self):

        self.use_model_directory()
        contract = {
            'Economic Model': 5,
            'Royalty Revenue Basis': 2,
            'Royalty Rate': 0.04,
            'Starting Heat Sale Price': 0.0,
            'Ending Heat Sale Price': 0.0,
            'Royalty Supplemental Payments': '0.1, 0.02',
        }
        base = simulate('SUTRAExample1.txt', **contract).economics
        econ = simulate(
            'SUTRAExample1.txt',
            **contract,
            **{
                'AddOn Nickname 1': 'Storage service',
                'AddOn CAPEX 1': 1.0,
                'AddOn OPEX 1': 0.03,
                'AddOn Profit Gained 1': 0.02,
            },
        ).economics
        assert econ.overnight_capital_cost.value == pytest.approx(base.overnight_capital_cost.value + 1.0)
        start = 1  # SUTRAExample1 has one construction year.
        np.testing.assert_allclose(cash_row(econ, 'Heat revenue ($)'), 0)
        np.testing.assert_allclose(cash_row(econ, 'Capacity payment revenue ($)')[start:], 20_000)
        np.testing.assert_allclose(
            (cash_row(econ, 'O&M fixed expense ($)') - cash_row(base, 'O&M fixed expense ($)'))[start:], 30_000, atol=1
        )
        np.testing.assert_allclose(econ.annual_royalty_cost.value, [0.1] + [0.02] * 30)
        assert econ.LCOH.value > base.LCOH.value > 0
