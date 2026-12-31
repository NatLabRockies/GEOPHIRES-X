from __future__ import annotations

import logging
import math
import os
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import numpy_financial as npf
import pandas as pd
from pint.facets.plain import PlainQuantity

from geophires_x.OptionList import PlantType
from geophires_x.Parameter import listParameter

from base_test_case import BaseTestCase

# ruff: noqa: I001  # Successful module initialization is dependent on this specific import order.
from geophires_x.Model import Model

# noinspection PyProtectedMember
from geophires_x.EconomicsSam import (
    calculate_sam_economics,
    get_sam_cash_flow_profile_tabulated_output,
    _ppa_pricing_model,
    _get_fed_and_state_tax_rates,
    _get_royalty_rate_schedule,
    _validate_construction_capex_schedule,
    _calculate_nominal_discount_rate_from_real_and_inflation_pct,
    validate_read_parameters,
)
import geophires_x.EconomicsSam as economics_sam
from geophires_x.EconomicsSamCalculations import SamEconomicsCalculations
from geophires_x.GeoPHIRESUtils import sig_figs, quantity, is_float

# noinspection PyProtectedMember
from geophires_x.EconomicsSamCashFlow import (
    _clean_profile,
    _is_category_row_label,
    _is_designator_row_label,
    _SAM_CASH_FLOW_NAN_STR,
)
from geophires_x.Units import convertible_unit
from geophires_x_client import GeophiresInputParameters, ImmutableGeophiresInputParameters
from geophires_x_client import GeophiresXClient
from geophires_x_client import GeophiresXResult

_log = logging.getLogger(__name__)


class EconomicsSamTestCase(BaseTestCase):

    def _egs_test_file_path(self) -> str:
        return self._get_test_file_path('generic-egs-case-2_sam-single-owner-ppa.txt')

    def _get_result(self, _params, file_path=None) -> GeophiresXResult:
        if file_path is None:
            file_path = self._egs_test_file_path()

        return GeophiresXClient().get_geophires_result(
            GeophiresInputParameters(
                from_file_path=file_path,
                params={'Economic Model': 5, **_params},
            )
        )

    def test_economic_model_single_owner_ppa_sam(self):
        def _lcoe(r: GeophiresXResult) -> float:
            return r.result['SUMMARY OF RESULTS']['Electricity breakeven price']['value']

        base_result = self._get_result({})
        base_lcoe = _lcoe(base_result)
        self.assertGreater(base_lcoe, 7)

        econ = base_result.result['ECONOMIC PARAMETERS']

        ir = econ['Interest Rate']
        self.assertIsNone(ir)

        rdr = econ['Real Discount Rate']
        self.assertEqual(rdr['value'], 7.0)
        self.assertEqual(rdr['unit'], '%')

        itc_output = econ['Investment Tax Credit']
        self.assertIsNotNone(itc_output)
        self.assertAlmostEqualWithinPercentage(
            base_result.result['CAPITAL COSTS (M$)']['Total CAPEX']['value'] * 0.3, itc_output['value'], percent=5
        )

    def test_drawdown(self):
        r = self._get_result(
            {'Plant Lifetime': 20, 'End-Use Option': 1}, file_path=self._get_test_file_path('../examples/example13.txt')
        )

        cash_flow = r.result['SAM CASH FLOW PROFILE']

        def get_row(name: str) -> list[float]:
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

        elec_net_kWh = get_row('Electricity to grid net (kWh)')
        self.assertLess(elec_net_kWh[15], elec_net_kWh[14])
        self.assertGreater(elec_net_kWh[16], elec_net_kWh[15])
        self.assertLess(elec_net_kWh[20], elec_net_kWh[16])

    def test_plant_lifetime(self):
        r = self._get_result({'Plant Lifetime': 30})

        cash_flow = r.result['SAM CASH FLOW PROFILE']

        def get_row(name: str) -> list[float]:
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

        self.assertEqual(32, len(cash_flow[0]))
        self.assertEqual('Year 30', cash_flow[0][-1])
        self.assertEqual(31, len(get_row('Electricity to grid net (kWh)')))

    def test_npv(self):
        def _npv(r: GeophiresXResult) -> float:
            return r.result['ECONOMIC PARAMETERS']['Project NPV']['value']

        _pricing_conversion_constant = 0.745
        inflation = 0.02
        rate_params = [
            {
                'Starting Electricity Sale Price': x / 100.0,
                # Escalation rate must remain constant percent
                'Electricity Escalation Rate Per Year': x * inflation / 100.0 / _pricing_conversion_constant,
            }
            for x in range(1, 20, 4)
        ]
        npvs = [_npv(self._get_result(rp)) for rp in rate_params]
        for i in range(len(npvs) - 1):
            self.assertLess(npvs[i], npvs[i + 1])

    def test_npv_and_irr_for_net_cash_flow(self):
        """
        Verification relevant to discussion at https://github.com/NREL/SAM/issues/2129#issuecomment-3687452532
        """

        def prnt(msg: str) -> None:
            if self._is_github_actions():
                _log.info(msg)
            else:
                print(msg)

        with open(self._get_test_file_path('test_npv_2-cash_flow.csv')) as f:
            df = pd.read_csv(f, index_col=0)

        # Extract the cash flow row
        cash_flows = df.loc['After-tax net cash flow ($)'].values.astype(float)

        # Extract the expected IRR and NPV rows
        cash_flow_irr = df.loc['After-tax cumulative IRR (%)'].values
        cash_flow_npv = df.loc['After-tax cumulative NPV ($)'].values.astype(float)

        # Discount rate
        real_discount_rate = 0.08
        discount_rate = _calculate_nominal_discount_rate_from_real_and_inflation_pct(real_discount_rate, 0.023) / 100.0

        prnt('Verifying NPV and IRR calculations for all years:\n')
        prnt('=' * 100)

        calculated_npvs = []
        irr_matches = []
        npv_matches = []

        # Verify for each year
        for i in range(len(cash_flows)):
            # Get cash flows up to current year (inclusive)
            cash_flows_to_date = cash_flows[: i + 1]

            # Calculate NPV
            calculated_npv = npf.npv(discount_rate, cash_flows_to_date)
            calculated_npvs.append(calculated_npv)
            cash_flow_npv_value = cash_flow_npv[i]
            npv_match = abs(calculated_npv - cash_flow_npv_value) < 1  # Allow for rounding
            npv_matches.append(npv_match)

            # Calculate IRR
            try:
                calculated_irr = npf.irr(cash_flows_to_date) * 100  # Convert to percentage
                cash_flow_irr_value = cash_flow_irr[i]

                if pd.isna(cash_flow_irr_value):
                    irr_match = pd.isna(calculated_irr) or calculated_irr != calculated_irr
                    irr_status = '✓ Both NaN'
                else:
                    expected_irr_float = float(cash_flow_irr_value)
                    irr_match = abs(calculated_irr - expected_irr_float) < 0.01  # Allow small difference
                    irr_status = (
                        '✓ Match' if irr_match else f'✗ Mismatch (diff: {calculated_irr - expected_irr_float:.4f})'
                    )
            except Exception:
                calculated_irr = float('nan')
                irr_match = pd.isna(cash_flow_irr[i])

                irr_status = '✓ Both NaN' if irr_match else '✗ Error calculating'

            irr_matches.append(irr_match)

            npv_status = '✓ Match' if npv_match else f'✗ Mismatch (diff: {calculated_npv - cash_flow_npv_value:,.0f})'

            year_label = df.columns[i]
            prnt(f'\n{year_label}:')
            prnt(f'  Cash flows used: {cash_flows_to_date.tolist()}')
            prnt(
                f'  NPV: Calculated (Expected)={calculated_npv:,.0f}, Value in Cash Flow={cash_flow_npv_value:,.0f} - {npv_status}'
            )
            prnt(
                f'  IRR: Calculated (Expected)={calculated_irr:.2f}%, Value in Cash Flow={cash_flow_irr[i]} - {irr_status}'
            )

        prnt('\n' + '=' * 100)
        # prnt("\nSummary:")
        prnt(f'Total years checked: {len(cash_flows)}')

        self.assertEqual(len(cash_flows), len(npv_matches))
        self.assertTrue(all(npv_matches))
        self.assertEqual(len(cash_flows), len(irr_matches))
        self.assertTrue(all(irr_matches))

    def test_electricity_generation_profile(self):
        r = self._get_result({})
        lifetime = r.result['ECONOMIC PARAMETERS']['Project lifetime']['value']

        cash_flow = r.result['SAM CASH FLOW PROFILE']

        def get_row(name: str) -> list[float]:
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

        geophires_avg_net_gen_GWh = r.result['SURFACE EQUIPMENT SIMULATION RESULTS'][
            'Average Annual Net Electricity Generation'
        ]['value']

        sam_gen_profile = get_row('Electricity to grid net (kWh)')

        # Discrepancy is probably due to windowing and/or rounding effects,
        #  may merit further investigation when time permits.
        allowed_delta_percent = 5
        self.assertAlmostEqualWithinPercentage(
            geophires_avg_net_gen_GWh,
            np.average(sam_gen_profile) * 1e-6,
            percent=allowed_delta_percent,
        )

        elec_idx = r.result['HEAT AND/OR ELECTRICITY EXTRACTION AND GENERATION PROFILE'][0].index(
            'ELECTRICITY PROVIDED (GWh/year)'
        )
        for i in range(lifetime):
            geophires_elec = r.result['HEAT AND/OR ELECTRICITY EXTRACTION AND GENERATION PROFILE'][1:][i][elec_idx]
            sam_elec = sam_gen_profile[i + 1] * 1e-6
            self.assertAlmostEqual(geophires_elec, sam_elec, places=0)

    def test_cash_flow(self):
        m: Model = EconomicsSamTestCase._new_model(Path(self._egs_test_file_path()))

        sam_econ = calculate_sam_economics(m)
        cash_flow = sam_econ.sam_cash_flow_profile
        self.assertIsNotNone(cash_flow)

        print(
            get_sam_cash_flow_profile_tabulated_output(
                m,
                # cash_flow,
                # tablefmt='pretty',
                # tablefmt='psql',
                # tablefmt='simple_grid',
                # tablefmt='fancy_grid',
                # headers='keys'
            )
        )

        self.assertEqual(22, len(cash_flow[0]))

        def get_row(name: str) -> list[float]:
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

        def get_single_value(name: str) -> list[float]:
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)[0]

        self.assertListEqual(get_row('PPA revenue ($)')[:-1], get_row('Total revenue ($)')[:-1])

        tic = get_single_value('Total installed cost ($)')
        self.assertLess(tic, 0)
        self.assertAlmostEqual(get_single_value('Cash flow from investing activities ($)'), tic, places=2)

        self.assertAlmostEqual(get_single_value('Cash flow from financing activities ($)'), -1.0 * tic, places=2)

        self.assertAlmostEqual(
            m.economics.LCOE.value, get_single_value('LCOE Levelized cost of energy nominal (cents/kWh)'), places=2
        )

    @staticmethod
    def _get_cash_flow_row(cash_flow: list[list[Any]], name: str) -> list[Any]:

        def r_0(r):
            if r is not None and len(r) > 0:
                return r[0]

            return None

        return next(
            [GeophiresXResult._get_sam_cash_flow_profile_entry_display_to_entry_val(ed) for ed in r]
            for r in cash_flow
            if r_0(r) == name
        )[1:]

    def test_direct_use_heat_end_use_supported(self):
        self.assertIsNotNone(self._get_result({'End-Use Option': 2}))

    def test_supported_plant_types(self):
        m: Model = self._new_model(self._egs_test_file_path(), {'Print Output to Console': 1})
        supported_plant_types = [
            PlantType.SUB_CRITICAL_ORC,
            PlantType.SUPER_CRITICAL_ORC,
            PlantType.SINGLE_FLASH,
            PlantType.DOUBLE_FLASH,
            PlantType.ABSORPTION_CHILLER,
            PlantType.INDUSTRIAL,
            PlantType.COUPLED_WELLBORE,
        ]

        for plant_type in supported_plant_types:
            m.surfaceplant.plant_type.value = plant_type

            validate_read_parameters(m)  # should not raise an exception

        for plant_type in [it for it in PlantType if it not in supported_plant_types]:
            m.surfaceplant.plant_type.value = plant_type

            with self.assertRaises(ValueError):
                validate_read_parameters(m)

    def test_multiple_construction_years(self):
        construction_years_2: GeophiresXResult = self._get_result(
            {
                'Construction Years': 2,
                'Construction CAPEX Schedule': '0.5,0.5',
                'Fraction of Investment in Bonds': 0.25,
            }
        )
        self.assertIsNotNone(construction_years_2)
        cy2_cf = construction_years_2.result['SAM CASH FLOW PROFILE']
        self.assertEqual('Year -1', cy2_cf[0][1])
        self.assertEqual('Year 20', cy2_cf[0][-1])

        try:
            with self.assertLogs(level='INFO') as logs:
                construction_years_4 = self._get_result(
                    {'Construction Years': 4, 'Construction CAPEX Schedule': '0.5,0.5'}
                )

                self.assertHasLogRecordWithMessage(
                    logs, 'has been adjusted to: [0.25, 0.25, 0.25, 0.25]', treat_substring_match_as_match=True
                )
        except AssertionError as ae:
            self._handle_assert_logs_failure(ae)

        cy4_cf = construction_years_4.result['SAM CASH FLOW PROFILE']

        cy4_result_npv = construction_years_4.result['ECONOMIC PARAMETERS']['Project NPV']
        self.assertAlmostEqualWithinSigFigs(
            quantity(cy4_result_npv['value'], cy4_result_npv['unit']).to('USD').magnitude,
            self._get_cash_flow_row(cy4_cf, 'After-tax cumulative NPV ($)')[-1],
            num_sig_figs=4,
        )

        cy4_result_irr = construction_years_4.result['ECONOMIC PARAMETERS']['After-tax IRR']

        self.assertAlmostEqualWithinSigFigs(
            quantity(cy4_result_irr['value'], cy4_result_irr['unit']).to(convertible_unit('percent')).magnitude,
            self._get_cash_flow_row(cy4_cf, 'After-tax cumulative IRR (%)')[-1],
        )

        def _floats(_cf: list[Any]) -> list[float]:
            return [float(it) for it in _cf if is_float(it)]

        self.assertEqual(
            _floats(self._get_cash_flow_row(cy4_cf, 'Debt balance [construction] ($)'))[-1],
            _floats(self._get_cash_flow_row(cy4_cf, 'Debt balance ($)'))[0],
        )

        def _sum(cf_row_name: str, abs_val: bool = False) -> float:
            return sum([abs(it) if abs_val else it for it in _floats(self._get_cash_flow_row(cy4_cf, cf_row_name))])

        idc_sum = _sum('Capitalized interest [construction] ($)')

        cy4_idc = construction_years_4.result['CAPITAL COSTS (M$)']['Interest during construction']
        self.assertAlmostEqualWithinSigFigs(
            idc_sum, quantity(cy4_idc['value'], cy4_idc['unit']).to('USD').magnitude, num_sig_figs=4
        )

        installed_cost_from_construction_cash_flow = (
            _sum('Nominal capital expenditure [construction] ($)', abs_val=True) + idc_sum
        )

        sam_total_installed_cost_usd = abs(_floats(self._get_cash_flow_row(cy4_cf, 'Total installed cost ($)'))[0])
        self.assertEqual(
            sam_total_installed_cost_usd,
            installed_cost_from_construction_cash_flow,
        )

        installed_cost_construction_line_item_sum = _sum('Installed cost [construction] ($)', abs_val=True)
        self.assertAlmostEqualWithinSigFigs(sam_total_installed_cost_usd, installed_cost_construction_line_item_sum, 8)

        self.assertLess(
            construction_years_4.result['CAPITAL COSTS (M$)']['Overnight Capital Cost']['value'],
            installed_cost_from_construction_cash_flow,
        )

        self.assertLess(
            construction_years_4.result['CAPITAL COSTS (M$)']['Overnight Capital Cost']['value'],
            construction_years_4.result['CAPITAL COSTS (M$)']['Total CAPEX']['value'],
        )

        self.assertAlmostEqualWithinSigFigs(
            _sum('Issuance of equity [construction] ($)'),
            _floats(self._get_cash_flow_row(cy4_cf, 'Issuance of equity ($)'))[0],
            8,
        )

    def test_validate_construction_capex_schedule(self):
        model = self._new_model(self._egs_test_file_path(), {'Print Output to Console': 1})
        model_logger = model.logger

        def _sched(sched: list[float]) -> listParameter:
            construction_capex_schedule_name = 'Construction CAPEX Schedule'
            schedule_param = listParameter(
                construction_capex_schedule_name,
                DefaultValue=[1.0],
                Min=0.0,
                Max=1.0,
                ToolTipText=construction_capex_schedule_name,
            )
            schedule_param.value = sched
            return schedule_param

        half_half = [0.5, 0.5]
        self.assertListEqual(half_half, _validate_construction_capex_schedule(_sched(half_half), 2, model))

        try:
            with self.assertLogs(logger=model_logger.name, level='WARNING') as logs:
                quarters = [0.25] * 4
                self.assertListEqual(half_half, _validate_construction_capex_schedule(_sched(quarters), 2, model))
                self.assertHasLogRecordWithMessage(
                    logs, 'has been adjusted to: [0.5, 0.5]', treat_substring_match_as_match=True
                )
        except AssertionError as ae:
            self._handle_assert_logs_failure(ae)

        try:
            with self.assertLogs(logger=model_logger.name, level='WARNING') as logs2:
                double_ones = [1.0, 1.0]
                self.assertListEqual(half_half, _validate_construction_capex_schedule(_sched(double_ones), 2, model))
                self.assertHasLogRecordWithMessage(logs2, 'does not sum to 1.0', treat_substring_match_as_match=True)
        except AssertionError as ae:
            self._handle_assert_logs_failure(ae)

    def test_bond_interest_rate_during_construction(self):
        fraction_in_bonds: float = 0.5
        r: GeophiresXResult = self._get_result(
            {
                'Construction Years': 2,
                'Inflation Rate During Construction': 0,
                'Fraction of Investment in Bonds': fraction_in_bonds,
                'Inflated Bond Interest Rate During Construction': 0,
            }
        )

        def get_equity_usd(_r: GeophiresXResult) -> float:
            equity_str = self._get_cash_flow_row(_r.result['SAM CASH FLOW PROFILE'], 'Issuance of equity ($)')[-1]

            return float(equity_str)

        equity_musd = quantity(get_equity_usd(r), 'USD').to('MUSD').magnitude
        total_capex_musd = r.result['SUMMARY OF RESULTS']['Total CAPEX']['value']
        self.assertAlmostEqual(total_capex_musd * fraction_in_bonds, equity_musd, places=2)

    def test_bond_financing_start_year(self):
        construction_years = 4

        def _get_result_(_financing_start_year: int, _construction_years: int = construction_years) -> GeophiresXResult:
            return self._get_result(
                {
                    'Construction Years': _construction_years,
                    'Inflation Rate During Construction': 0,
                    'Fraction of Investment in Bonds': 0.5,
                    'Bond Financing Start Year': _financing_start_year,
                }
            )

        def get_debt_issuance_usd(_r: GeophiresXResult) -> list[float]:
            return self._get_cash_flow_row(_r.result['SAM CASH FLOW PROFILE'], 'Issuance of debt [construction] ($)')

        def _assert_debt_issuance_cash_flow_reflects_bond_financing_start_year(_r, _financing_start_year: int) -> None:
            di = get_debt_issuance_usd(_r)
            year_indexes = [int(it.replace('Year ', '')) for it in _r.result['SAM CASH FLOW PROFILE'][0][1:]]
            bond_financing_start_cash_flow_index = (
                year_indexes.index(_financing_start_year) if year_indexes[0] <= _financing_start_year else 0
            )
            self.assertTrue(all(it == 0 for it in di[:bond_financing_start_cash_flow_index]))
            self.assertTrue(all(it > 0 for it in di[bond_financing_start_cash_flow_index:]))

        for financing_start_year in range(-1 * (construction_years - 1), 1):
            r: GeophiresXResult = _get_result_(financing_start_year)
            _assert_debt_issuance_cash_flow_reflects_bond_financing_start_year(r, financing_start_year)

        fsy_min = -13
        r_prior_construction: GeophiresXResult = _get_result_(fsy_min)
        _assert_debt_issuance_cash_flow_reflects_bond_financing_start_year(r_prior_construction, fsy_min)

        max_construction_years = 14
        _assert_debt_issuance_cash_flow_reflects_bond_financing_start_year(
            _get_result_(fsy_min, _construction_years=max_construction_years), fsy_min
        )

        with self.assertRaises(RuntimeError):
            _get_result_(1)  # Bond financing start year is negative year indexed, so value must be less than 0

    def test_construction_loan_upfront_fee_reduces_npv_and_irr(self):
        def _get_result_(_params: dict[str, Any]) -> GeophiresXResult:
            return GeophiresXClient().get_geophires_result(
                ImmutableGeophiresInputParameters(
                    from_file_path=self._get_test_file_path('../examples/example_SAM-single-owner-PPA-5.txt'),
                    params=_params,
                )
            )

        def _npv(_r: GeophiresXResult) -> float:
            return _r.result['ECONOMIC PARAMETERS']['Project NPV']['value']

        def _irr(_r: GeophiresXResult) -> float:
            return _r.result['ECONOMIC PARAMETERS']['After-tax IRR']['value']

        r_no_fee = _get_result_({})
        r_fee = _get_result_({'Construction Loan Up-Front Fee': 0.05})

        self.assertLess(_npv(r_fee), _npv(r_no_fee))
        self.assertLess(_irr(r_fee), _irr(r_no_fee))

    def test_debt_tenor(self):
        def _debt_balance(params: dict) -> list[float]:
            r = self._get_result(params)
            return self._get_cash_flow_row(r.result['SAM CASH FLOW PROFILE'], 'Debt balance ($)')

        default_balance = _debt_balance({'Plant Lifetime': 22})
        self.assertEqual(0, default_balance[22])
        self.assertGreater(default_balance[21], 0)

        tenor_balance = _debt_balance({'Plant Lifetime': 22, 'Debt Tenor': 12})
        self.assertEqual(0, tenor_balance[12])
        self.assertGreater(tenor_balance[11], 0)
        self.assertTrue(all(it == 0 for it in tenor_balance[12:]))

        equal_balance = _debt_balance({'Plant Lifetime': 22, 'Debt Tenor': 22})
        self.assertEqual(default_balance, equal_balance)

        with self.assertRaises(RuntimeError):
            self._get_result({'Plant Lifetime': 13, 'Debt Tenor': 25})

    def test_depreciation_schedule(self):
        def _federal_depreciation(r: GeophiresXResult) -> list[float]:
            return self._get_cash_flow_row(r.result['SAM CASH FLOW PROFILE'], 'Total federal tax depreciation ($)')

        def _irr(r: GeophiresXResult) -> float:
            return r.result['ECONOMIC PARAMETERS']['After-tax IRR']['value']

        macrs_result = self._get_result({'Depreciation Schedule': 2})
        macrs_depreciation = _federal_depreciation(macrs_result)

        # 5-year MACRS (200% declining balance, half-year convention) depreciates the entire basis in years 1-6.
        basis = sum(macrs_depreciation)
        self.assertGreater(basis, 0)
        for year, macrs_pct in enumerate([20, 32, 19.2, 11.52, 11.52, 5.76], start=1):
            self.assertAlmostEqual(basis * macrs_pct / 100, macrs_depreciation[year], delta=2)
        self.assertTrue(all(it == 0 for it in macrs_depreciation[7:]))

        # 20-year straight line with half-year convention on the same basis
        default_result = self._get_result({})
        default_depreciation = _federal_depreciation(default_result)
        self.assertAlmostEqual(basis * 0.025, default_depreciation[1], delta=2)
        self.assertAlmostEqual(basis * 0.05, default_depreciation[2], delta=2)

        straight_line_result = self._get_result({'Depreciation Schedule': 1})
        self.assertEqual(default_depreciation, _federal_depreciation(straight_line_result))

        self.assertGreater(_irr(macrs_result), _irr(default_result))

        with self.assertRaises(RuntimeError):
            self._get_result({'Depreciation Schedule': 3})

    def test_salvage_value_rate(self):
        def _final_year_salvage_usd(r: GeophiresXResult) -> float:
            return self._get_cash_flow_row(r.result['SAM CASH FLOW PROFILE'], 'Salvage value ($)')[-1]

        def _npv(r: GeophiresXResult) -> float:
            return r.result['ECONOMIC PARAMETERS']['Project NPV']['value']

        default_result = self._get_result({})
        total_capex_usd = default_result.result['SUMMARY OF RESULTS']['Total CAPEX']['value'] * 1e6

        # Default salvage value is 10% of total installed cost, credited in the final year
        self.assertAlmostEqual(
            0.1 * total_capex_usd, _final_year_salvage_usd(default_result), delta=0.001 * total_capex_usd
        )

        rate_50_pct_result = self._get_result({'Salvage Value Rate': 0.5})
        self.assertAlmostEqual(
            0.5 * total_capex_usd, _final_year_salvage_usd(rate_50_pct_result), delta=0.001 * total_capex_usd
        )

        no_salvage_result = self._get_result({'Salvage Value Rate': 0})
        self.assertEqual(0, _final_year_salvage_usd(no_salvage_result))

        self.assertLess(_npv(no_salvage_result), _npv(default_result))
        self.assertLess(_npv(default_result), _npv(rate_50_pct_result))

        with self.assertRaises(RuntimeError):
            # Salvage Value Rate is only supported for SAM Economic Models
            self._get_result({'Economic Model': 3, 'Salvage Value Rate': 0.2})

    def test_ppa_pricing_model(self):
        self.assertListEqual(
            [
                0.15,
                0.15,
                0.154053223,
                0.15810644599999998,
                0.162159669,
                0.166212892,
                0.170266115,
                0.174319338,
                0.17837256099999999,
                0.18242578399999998,
                0.186479007,
                0.19053223,
                0.194585453,
                0.198638676,
                0.202691899,
                0.206745122,
                0.210798345,
                0.214851568,
                0.218904791,
                0.22295801399999998,
            ],
            _ppa_pricing_model(20, 0.15, 1.00, 1, 0.004053223),
        )

    def test_property_tax_rate(self):
        pt_rate = 0.01
        m: Model = EconomicsSamTestCase._new_model(
            self._egs_test_file_path(), additional_params={'Property Tax Rate': pt_rate}
        )

        sam_econ = calculate_sam_economics(m)
        cash_flow = sam_econ.sam_cash_flow_profile

        def get_row(name: str):
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

        ptv_row = get_row('Property tax net assessed value ($)')
        pte_row = get_row('Property tax expense ($)')
        self.assertIsNotNone(pte_row)
        self.assertAlmostEqual(ptv_row[1] * pt_rate, pte_row[1], places=0)  # Assumes 100% property tax basis

    def test_incentives(self):
        def assert_incentives(params, expected_ibi_usd):
            m: Model = EconomicsSamTestCase._new_model(self._egs_test_file_path(), additional_params=params)

            sam_econ = calculate_sam_economics(m)
            cash_flow = sam_econ.sam_cash_flow_profile

            def get_row(name: str):
                return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

            other_ibi = get_row('Other IBI income ($)')[0]
            total_ibi = get_row('Total IBI income ($)')[0]
            self.assertEqual(expected_ibi_usd, other_ibi)
            self.assertEqual(other_ibi, total_ibi)

        assert_incentives({'One-time Grants Etc': 1}, 1_000_000)
        assert_incentives({'Other Incentives': 2.5}, 2_500_000)

        assert_incentives({'One-time Grants Etc': 100, 'Other Incentives': 0.1}, 100_100_000)

    def test_inflation_rate_during_construction(self):
        infl_rate = 0.05
        r_no_infl = self._get_result({'Inflation Rate During Construction': 0})
        r_infl = self._get_result({'Inflation Rate During Construction': infl_rate})

        cash_flow_no_infl = r_no_infl.result['SAM CASH FLOW PROFILE']
        cash_flow_infl = r_infl.result['SAM CASH FLOW PROFILE']

        tic = 'Total installed cost ($)'
        tic_no_infl = EconomicsSamTestCase._get_cash_flow_row(cash_flow_no_infl, tic)[0]
        tic_infl = EconomicsSamTestCase._get_cash_flow_row(cash_flow_infl, tic)[0]

        self.assertAlmostEqual(tic_no_infl * (1 + infl_rate), tic_infl, places=0)

        def _infl_cost_musd(r: GeophiresXResult) -> float:
            return r.result['CAPITAL COSTS (M$)']['Inflation costs during construction']['value']

        params_3 = {
            'Construction Years': 3,
            'Inflation Rate': 0.04769,
            'Inflated Bond Interest Rate During Construction': 0,
        }
        r3: GeophiresXResult = self._get_result(
            params_3, file_path=self._get_test_file_path('generic-egs-case-3_no-inflation-rate-during-construction.txt')
        )

        # Validate that inflation during construction is calculated by compounding the inflation rate over construction years
        occ_3 = r3.result['CAPITAL COSTS (M$)']['Overnight Capital Cost']['value']
        infl_rate_3 = params_3['Inflation Rate']
        # Default uniform schedule for 3 years
        schedule = [1 / 3, 1 / 3, 1 / 3]

        expected_infl_cost_3 = sum([occ_3 * s * ((1 + infl_rate_3) ** (y + 1) - 1) for y, s in enumerate(schedule)])

        self.assertAlmostEqual(expected_infl_cost_3, _infl_cost_musd(r3), places=1)

        cash_flow_3 = r3.result['SAM CASH FLOW PROFILE']
        tic_3 = EconomicsSamTestCase._get_cash_flow_row(cash_flow_3, tic)[-1]

        # Verify TIC matches OCC + Inflation Cost (IDC is 0)
        self.assertAlmostEqual(occ_3 + expected_infl_cost_3, quantity(abs(tic_3), 'USD').to('MUSD').magnitude, places=0)

        params4 = {
            'Construction Years': 3,
            'Inflation Rate During Construction': 0.15,
            'Inflated Bond Interest Rate During Construction': 0,
        }
        r4: GeophiresXResult = self._get_result(
            params4, file_path=self._get_test_file_path('generic-egs-case-3_no-inflation-rate-during-construction.txt')
        )

        # r4 treats 'Inflation Rate During Construction' as the annual inflation rate in the current implementation
        infl_rate_4 = params4['Inflation Rate During Construction']
        occ_4 = r4.result['CAPITAL COSTS (M$)']['Overnight Capital Cost']['value']

        expected_infl_cost_4 = sum([occ_4 * s * ((1 + infl_rate_4) ** (y + 1) - 1) for y, s in enumerate(schedule)])
        self.assertAlmostEqual(expected_infl_cost_4, _infl_cost_musd(r4), places=1)

    def test_ptc(self):
        def assert_ptc(params, expected_ptc_usd_per_kWh):
            m: Model = EconomicsSamTestCase._new_model(self._egs_test_file_path(), additional_params=params)

            sam_econ = calculate_sam_economics(m)
            cash_flow = sam_econ._sam_cash_flow_profile_operational_years

            def get_row(name: str):
                return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

            ptc_vals = get_row('Federal PTC income ($)')
            self.assertListAlmostEqual(expected_ptc_usd_per_kWh, ptc_vals, percent=1)

        assert_ptc({}, [0] * 21)

        base_expected = [
            0,
            126447893,
            127031474,
            127215192,
            127324226,
            127400735,
            127459143,
            127506088,
            127545160,
            127578508,
            127607522,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
        ]

        assert_ptc({'Production Tax Credit Electricity': 0.04}, base_expected)

        inflation_rate = 0.03

        # Ideally this would be calculated from first principles here in the test (approximately: base_expected *
        # an inflation vector with correct offset for PTC escalation year = 2), but this is fine for now.
        inflation_expected = [
            0,
            126447893,
            130207261,
            133575951,
            140056649,
            143325827,
            146578015,
            153007306,
            156242820,
            162662598,
            165889779,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
        ]

        assert_ptc(
            {
                'Production Tax Credit Electricity': 0.04,
                'Production Tax Credit Inflation Adjusted': True,
                'Inflation Rate': inflation_rate,
            },
            inflation_expected,
        )

        shortened_term_duration_yr = 9
        shortened_term_expected = base_expected.copy()
        shortened_term_expected[shortened_term_duration_yr + 1] = 0
        assert_ptc(
            {'Production Tax Credit Electricity': 0.04, 'Production Tax Credit Duration': 9}, shortened_term_expected
        )

    def test_capacity_factor(self):
        r_90 = self._get_result({'Utilization Factor': 0.9})
        cash_flow_90 = r_90.result['SAM CASH FLOW PROFILE']

        r_20 = self._get_result({'Utilization Factor': 0.2})
        cash_flow_20 = r_20.result['SAM CASH FLOW PROFILE']

        etg = 'Electricity to grid (kWh)'

        etg_90 = EconomicsSamTestCase._get_cash_flow_row(cash_flow_90, etg)
        etg_20 = EconomicsSamTestCase._get_cash_flow_row(cash_flow_20, etg)

        etg_20_expected = [(etg_90_entry / 0.9) * 0.2 for etg_90_entry in etg_90]

        self.assertListAlmostEqual(etg_20_expected, etg_20, percent=1)

    def test_unsupported_econ_params_ignored_with_warning(self):
        is_github_actions = 'CI' in os.environ or 'TOXPYTHON' in os.environ
        try:
            with self.assertLogs(level='INFO') as logs:
                gtr_provided_result = self._get_result({'Gross Revenue Tax Rate': 0.5})

                self.assertHasLogRecordWithMessage(
                    logs,
                    'Gross Revenue Tax Rate provided value (0.5) will be ignored. '
                    '(SAM Economics tax rates are determined from Combined Income Tax Rate and Property Tax Rate.)',
                )
        except AssertionError as ae:
            if is_github_actions:
                # TODO to investigate and fix
                self.skipTest('Skipping due to intermittent failure on GitHub Actions')
            else:
                raise ae

        def _npv(r: GeophiresXResult) -> float:
            return r.result['ECONOMIC PARAMETERS']['Project NPV']['value']

        default_result = self._get_result({})

        self.assertEqual(_npv(default_result), _npv(gtr_provided_result))  # Check GTR is ignored in calculations

        try:
            with self.assertLogs(level='INFO') as logs:
                eir_provided_result = self._get_result({'Inflated Equity Interest Rate': 0.25})

                self.assertHasLogRecordWithMessage(
                    logs,
                    'Inflated Equity Interest Rate provided value (0.25) will be ignored. '
                    '(SAM Economics does not support Inflated Equity Interest Rate.)',
                )
        except AssertionError as ae:
            if is_github_actions:
                # TODO to investigate and fix
                self.skipTest('Skipping due to intermittent failure on GitHub Actions')
            else:
                raise ae

        self.assertEqual(_npv(default_result), _npv(eir_provided_result))  # Check EIR is ignored in calculations

    def test_carbon_calculations(self):
        r = self._get_result(
            {
                'Do Carbon Price Calculations': True,
                'Starting Carbon Credit Value': 0.015,
                'Ending Carbon Credit Value': 0.1,
                'Carbon Escalation Start Year': 5,
                'Carbon Escalation Rate Per Year': 0.01,
                'Units:Total Saved Carbon Production': 'kilotonne',
            }
        )

        ace = r.result['SUMMARY OF RESULTS']['Total Avoided Carbon Emissions']
        self.assertEqual('kilotonne', ace['unit'])
        self.assertAlmostEqualWithinPercentage(27159, ace['value'], percent=20)

    def test_clean_profile(self):
        profile = [
            ['foo', 1, 2, 3],
            [None] * 4,
            ['bar', 4, 5, 6],
            [None] * 4,
            [None] * 4,
            ['baz', 7, 8, 9],
        ]

        clean = _clean_profile(profile)

        self.assertListEqual(
            clean,
            [
                ['foo', 1, 2, 3],
                [None] * 4,
                ['bar', 4, 5, 6],
                [None] * 4,
                ['baz', 7, 8, 9],
            ],
        )

    def test_is_category_row_label(self):
        self.assertTrue(_is_category_row_label('OPERATING ACTIVITIES'))
        self.assertFalse(_is_category_row_label('plus PBI if not available for debt service:'))

    def test_is_designator_row_label(self):
        self.assertTrue(_is_designator_row_label('plus PBI if not available for debt service:'))

    def test_sig_figs(self):
        self.assertListEqual(sig_figs([1.14, 2.24], 2), [1.1, 2.2])
        self.assertListEqual(sig_figs((1.14, 2.24), 2), [1.1, 2.2])

    def test_get_fed_and_state_tax_rates(self):
        self.assertEqual(([21], [7]), _get_fed_and_state_tax_rates(0.28))
        self.assertEqual(([21], [0]), _get_fed_and_state_tax_rates(0.21))
        self.assertEqual(([21], [9]), _get_fed_and_state_tax_rates(0.3))
        self.assertEqual(([10], [0]), _get_fed_and_state_tax_rates(0.1))

    def test_after_tax_mirr(self):
        """
        After-tax MIRR is numpy-financial's MIRR of the same cash flow that Project NPV and After-tax IRR use, with the
        nominal discount rate as both the finance and reinvestment rates, so it exceeds the nominal discount rate
        exactly when Project NPV is positive.
        """

        original_combined_cash_flow = economics_sam._get_combined_after_tax_cash_flow_usd
        series: list[list[float]] = []

        def _capture(*args, **kwargs):
            cf = original_combined_cash_flow(*args, **kwargs)
            series.append(list(cf))
            return cf

        for sale_price in [0.04, 0.15]:
            with self.subTest(sale_price=sale_price):
                series.clear()

                # Nested rather than parenthesized context managers, which need Python 3.10+
                with patch.object(economics_sam, '_get_combined_after_tax_cash_flow_usd', side_effect=_capture):
                    with patch.object(economics_sam.npf, 'mirr', wraps=npf.mirr) as mirr_spy:
                        m = self._new_model(
                            Path(self._egs_test_file_path()),
                            additional_params={'Starting Electricity Sale Price': sale_price},
                        )

                econ = m.economics
                cash_flow, finance_rate, reinvest_rate = mirr_spy.call_args.args

                # Same series for Project NPV, After-tax IRR and After-tax MIRR
                self.assertGreaterEqual(len(series), 3)
                self.assertTrue(all(s == list(cash_flow) for s in series[-3:]))

                # Both rates are the reported nominal discount rate
                self.assertEqual(finance_rate, reinvest_rate)
                self.assertAlmostEqual(econ.nominal_discount_rate.value / 100.0, finance_rate, delta=1e-4)

                expected_mirr_pct = npf.mirr(cash_flow, finance_rate, reinvest_rate) * 100.0
                mirr_pct = econ.after_tax_mirr.value
                self.assertAlmostEqual(expected_mirr_pct, mirr_pct, delta=abs(expected_mirr_pct) * 1e-4)
                self.assertEqual(econ.ProjectNPV.value > 0, mirr_pct > finance_rate * 100.0)

                result = self._get_result_from_model(m)
                self.assertAlmostEqual(
                    mirr_pct, result.result['ECONOMIC PARAMETERS']['After-tax MIRR']['value'], delta=0.006
                )
                self.assertEqual('%', result.result['ECONOMIC PARAMETERS']['After-tax MIRR']['unit'])

    def test_nan_after_tax_irr_output_param(self):
        """
        Verify that After-tax IRRs that would have been calculated as NaN by SAM are instead calculated with
        numpy-financial.irr
        """

        def _irr(_r: GeophiresXResult) -> float:
            return _r.result['ECONOMIC PARAMETERS']['After-tax IRR']['value']

        rate_params = {
            'Electricity Escalation Rate Per Year': 0.00348993288590604,
            'Starting Electricity Sale Price': 0.13,
        }
        r: GeophiresXResult = self._get_result(rate_params)
        after_tax_irr_cash_flow_entries = EconomicsSamTestCase._get_cash_flow_row(
            r.result['SAM CASH FLOW PROFILE'], 'After-tax cumulative IRR (%)'
        )
        sam_after_tax_irr_calc = float(after_tax_irr_cash_flow_entries[-1])

        try:
            # As of 2025-11-14, this assertion is expected to fail because After-tax cumulative IRR is now backfilled
            # upstream by the SAM-EM as part of adjusting IRR for multi-year construction periods.
            # However, we would want to run the remainder of the test if the assertion does pass, hence why skipping
            # is conditional.
            assert math.isnan(sam_after_tax_irr_calc)
        except AssertionError:
            self.skipTest('Skipping because NaN after-tax IRR is now handled upstream by SAM-EM')

        after_tax_cash_flow = EconomicsSamTestCase._get_cash_flow_row(
            r.result['SAM CASH FLOW PROFILE'], 'Total after-tax returns ($)'
        )
        npf_irr = npf.irr(after_tax_cash_flow) * 100.0

        r_irr = _irr(r)
        self.assertFalse(math.isnan(r_irr))
        self.assertAlmostEqual(npf_irr, r_irr, places=2)

    def test_nan_irr_cash_flow_line_items_for_multiple_construction_years(self):
        """
        IRR during construction years is expected to be nan - serialized as 'NaN'
        """

        def _irr(_r: GeophiresXResult) -> float:
            return _r.result['ECONOMIC PARAMETERS']['After-tax IRR']['value']

        construction_years = 2

        rate_params = {
            'Electricity Escalation Rate Per Year': 0.00348993288590604,
            'Starting Electricity Sale Price': 0.13,
            'Construction Years': construction_years,
        }
        r: GeophiresXResult = self._get_result(rate_params)
        after_tax_irr_cash_flow_entries = EconomicsSamTestCase._get_cash_flow_row(
            r.result['SAM CASH FLOW PROFILE'], 'After-tax cumulative IRR (%)'
        )
        self.assertTrue(
            all(it == _SAM_CASH_FLOW_NAN_STR for it in after_tax_irr_cash_flow_entries[:construction_years])
        )
        self.assertTrue(all(is_float(it) for it in after_tax_irr_cash_flow_entries[construction_years:]))

    def test_nan_project_payback_period(self):
        def _payback_period(_r: GeophiresXResult) -> float:
            return _r.result['ECONOMIC PARAMETERS']['Project Payback Period']['value']

        never_pays_back_params = {
            'Starting Electricity Sale Price': 0.00001,
            'Ending Electricity Sale Price': 0.00002,
        }
        r: GeophiresXResult = self._get_result(never_pays_back_params)
        self.assertIsNone(_payback_period(r))

    def test_accrued_financing_during_construction(self):
        def _accrued_financing(_r: GeophiresXResult) -> float:
            econ_params = _r.result['ECONOMIC PARAMETERS']
            acf_key = 'Accrued financing during construction'
            if econ_params[acf_key] is None:
                self.skipTest(f'Economic parameters do not contain {acf_key}. (This is expected/OK.)')

            return econ_params[acf_key]['value']

        params1 = {
            'Construction Years': 1,
            'Inflation Rate': 0.04769,
        }
        r1: GeophiresXResult = self._get_result(
            params1, file_path=self._get_test_file_path('generic-egs-case-3_no-inflation-rate-during-construction.txt')
        )
        self.assertAlmostEqual(0, _accrued_financing(r1), places=1)

        params2 = {
            'Construction Years': 1,
            'Inflation Rate During Construction': 0.15,
        }
        r2: GeophiresXResult = self._get_result(
            params2, file_path=self._get_test_file_path('generic-egs-case-3_no-inflation-rate-during-construction.txt')
        )
        self.assertEqual(0, _accrued_financing(r2))

    def test_add_ons(self):
        no_add_ons_result = self._get_result(
            {'Do AddOn Calculations': False}, file_path=self._get_test_file_path('egs-sam-em-add-ons.txt')
        )
        self._assert_capex_line_items_sum_to_total(no_add_ons_result)

        add_ons_result = self._get_result(
            {'Do AddOn Calculations': True}, file_path=self._get_test_file_path('egs-sam-em-add-ons.txt')
        )
        self.assertIsNotNone(add_ons_result)
        self._assert_capex_line_items_sum_to_total(add_ons_result)

        self.assertGreater(
            add_ons_result.result['SUMMARY OF RESULTS']['Total CAPEX']['value'],
            no_add_ons_result.result['SUMMARY OF RESULTS']['Total CAPEX']['value'],
        )

        self.assertGreater(add_ons_result.result['CAPITAL COSTS (M$)']['Total Add-on CAPEX']['value'], 0)

        self.assertGreater(
            add_ons_result.result['OPERATING AND MAINTENANCE COSTS (M$/yr)']['Total operating and maintenance costs'][
                'value'
            ],
            no_add_ons_result.result['OPERATING AND MAINTENANCE COSTS (M$/yr)'][
                'Total operating and maintenance costs'
            ]['value'],
        )

        self.assertGreater(
            add_ons_result.result['OPERATING AND MAINTENANCE COSTS (M$/yr)']['Total Add-on OPEX']['value'], 0
        )

        with self.assertRaises(RuntimeError, msg='AddOn Electricity is not supported for SAM Economic Models'):
            self._get_result(
                {'Do AddOn Calculations': True, 'AddOn Electricity Gained 1': 100},
                file_path=self._get_test_file_path('egs-sam-em-add-ons.txt'),
            )

        with self.assertRaises(RuntimeError, msg='AddOn Heat is not supported for SAM Economic Models'):
            self._get_result(
                {'Do AddOn Calculations': True, 'AddOn Heat Gained 1': 100},
                file_path=self._get_test_file_path('egs-sam-em-add-ons.txt'),
            )

        add_ons_multiple_construction_years_result = self._get_result(
            {'Do AddOn Calculations': True, 'Construction Years': 3},
            file_path=self._get_test_file_path('egs-sam-em-add-ons.txt'),
        )
        self.assertGreater(
            add_ons_multiple_construction_years_result.result['SUMMARY OF RESULTS']['Total CAPEX']['value'],
            add_ons_result.result['SUMMARY OF RESULTS']['Total CAPEX']['value'],
        )
        self.assertEqual(
            add_ons_multiple_construction_years_result.result['CAPITAL COSTS (M$)']['Total Add-on CAPEX']['value'],
            add_ons_result.result['CAPITAL COSTS (M$)']['Total Add-on CAPEX']['value'],
        )

    def _assert_capex_line_items_sum_to_total(self, r: GeophiresXResult):
        capex_line_items = {key: value for key, value in r.result['CAPITAL COSTS (M$)'].items() if value is not None}

        total_capex_unit = capex_line_items['Total CAPEX']['unit']
        total_capex = quantity(capex_line_items['Total CAPEX']['value'], total_capex_unit)

        capex_line_item_sum = 0
        for line_item_name, capex_line_item in capex_line_items.items():
            if line_item_name not in [
                'Overnight Capital Cost',
                'Total CAPEX',
                'Total surface equipment costs',
                'Drilling and completion costs per well',
                'Drilling and completion costs per vertical production well',
                'Drilling and completion costs per vertical injection well',
                'Drilling and completion costs per non-vertical section',
                'Stimulation costs per well',
                'Stimulation costs per production well',
                'Stimulation costs per injection well',
            ]:
                capex_line_item_sum += quantity(capex_line_item['value'], capex_line_item['unit']).to(total_capex_unit)

        self.assertAlmostEqual(
            total_capex,
            capex_line_item_sum,
            places=10,  # Values are effectively exactly equal but summation is subject to a floating point issue
        )

    def test_royalty_rate(self):
        royalty_rate = 0.1
        m: Model = EconomicsSamTestCase._new_model(
            self._egs_test_file_path(), additional_params={'Royalty Rate': royalty_rate}
        )

        sam_econ: SamEconomicsCalculations = calculate_sam_economics(m)
        cash_flow = sam_econ.sam_cash_flow_profile

        def get_row(name: str):
            return EconomicsSamTestCase._get_cash_flow_row(cash_flow, name)

        ppa_revenue_row_USD = get_row('PPA revenue ($)')
        expected_royalties_USD = [x * royalty_rate for x in ppa_revenue_row_USD]
        self.assertListAlmostEqual(expected_royalties_USD, sam_econ.royalties_opex.value, places=0)

        om_prod_based_expense_row = get_row('O&M production-based expense ($)')
        self.assertListAlmostEqual(expected_royalties_USD, om_prod_based_expense_row, places=0)
        # Note the above assertion assumes royalties are the only production-based O&M expenses. If this changes,
        # the assertion will need to be updated.

    def test_royalty_rate_schedule(self):
        royalty_rate = 0.1
        escalation_rate = 0.01
        max_rate = royalty_rate + 5 * escalation_rate
        rate_based_params = {
            'Royalty Rate': royalty_rate,
            'Royalty Rate Escalation': escalation_rate,
            'Royalty Rate Maximum': max_rate,
        }

        expected_schedule_1 = [0.1, 0.11, 0.12, 0.13, 0.14, *[0.15] * 20]
        expected_schedule_2 = [*[0.03] * 10, *[0.04] * 10, *[0.05] * 5]

        rate_based_case_name = 'Rate-based'

        base_additional_params = {'Plant Lifetime': 25}

        royalty_rate_schedule_param_name = 'Royalty Rate Schedule'

        for params_type_case in [
            (rate_based_case_name, rate_based_params, expected_schedule_1),
            (
                'Schedule-based 1',
                {royalty_rate_schedule_param_name: '0.1, 0.11, 0.12, 0.13, 0.14, 0.15 * 15'},
                expected_schedule_1,
            ),
            (
                'Schedule-based 2',
                {royalty_rate_schedule_param_name: '0.03, 0.03 * 9, 0.04 * 10, 0.05'},
                expected_schedule_2,
            ),
            (
                'Schedule-based 3',
                {royalty_rate_schedule_param_name: '0.03 * 10, 0.04 * 10, 0.05'},
                expected_schedule_2,
            ),
        ]:
            case_name = params_type_case[0]
            with self.subTest(case_name):
                m: Model = EconomicsSamTestCase._new_model(
                    self._egs_test_file_path(),
                    additional_params={**params_type_case[1], **base_additional_params},
                )

                schedule: list[float] = _get_royalty_rate_schedule(m)
                expected_schedule = params_type_case[2]

                self.assertListAlmostEqual(
                    expected_schedule,
                    schedule,
                    places=3,
                )

                case_result: GeophiresXResult = EconomicsSamTestCase._get_result_from_model(m)

                royalty_rate_row = self._get_cash_flow_row(
                    case_result.result['SAM CASH FLOW PROFILE'], 'Royalty rate (%)'
                )[1:]
                self.assertIsNotNone(royalty_rate_row)

                if case_name == rate_based_case_name:
                    equivalent_schedule_param = ', '.join([str(float(it) / 100.0) for it in royalty_rate_row])
                    equivalent_schedule_based_result: GeophiresXResult = GeophiresXClient().get_geophires_result(
                        ImmutableGeophiresInputParameters(
                            from_file_path=self._egs_test_file_path(),
                            params={
                                royalty_rate_schedule_param_name: equivalent_schedule_param,
                                **base_additional_params,
                            },
                        )
                    )

                    equivalent_schedule_based_result_royalty_rate_row = self._get_cash_flow_row(
                        case_result.result['SAM CASH FLOW PROFILE'], 'Royalty rate (%)'
                    )[1:]

                    self.assertListEqual(
                        [round(it * 100) for it in expected_schedule], equivalent_schedule_based_result_royalty_rate_row
                    )

                    def _d_san(d: dict[str, Any]) -> dict[str, Any]:
                        for k in ['metadata', 'Simulation Metadata']:
                            d.pop(k, None)

                        return d

                    try:
                        self.assertDictAlmostEqual(
                            _d_san(case_result.result),
                            _d_san(equivalent_schedule_based_result.result),
                            percent=0.04698,
                        )
                    except AssertionError as dict_almost_equal_error:
                        try:
                            self.assertDictEqual(
                                _d_san(case_result.result), _d_san(equivalent_schedule_based_result.result)
                            )
                        except AssertionError as dict_exactly_equal_error:
                            raise dict_exactly_equal_error from dict_almost_equal_error

    def test_royalty_schedule_ignores_rate_modifier_params(self):
        plant_lifetime = 25
        construction_years = 5

        royalty_rate_schedule_param_name = 'Royalty Rate Schedule'

        base_params = {
            royalty_rate_schedule_param_name: '0.1, 0.11, 0.12, 0.13, 0.14, 0.15 * 15',
            'Plant Lifetime': plant_lifetime,
            'Construction Years': construction_years,
        }

        m_base: Model = EconomicsSamTestCase._new_model(
            self._egs_test_file_path(), additional_params=base_params, read_and_calculate=True
        )
        r_base: GeophiresXResult = self._get_result_from_model(m_base)

        m_mod: Model = EconomicsSamTestCase._new_model(
            self._egs_test_file_path(),
            additional_params={**base_params, 'Royalty Rate Escalation': 0.01},
            read_and_calculate=True,
            enable_logging_config=True,
        )
        r_mod: GeophiresXResult = self._get_result_from_model(m_mod)

        def _dm(r_r: dict[str, Any]) -> dict[str, Any]:
            for k in ['metadata', 'Simulation Metadata']:
                r_r.pop(k, None)
            return r_r

        self.assertDictAlmostEqual(_dm(r_base.result), _dm(r_mod.result))

        # TODO assert ignore message in logs

    def test_royalty_rate_escalation_start_year(self) -> None:
        construction_years: int = 5
        plant_lifetime: int = 20

        def _get_result(start_year: int) -> tuple[str, dict[str, Any], GeophiresXResult]:
            _input_file_path = self._get_test_file_path('generic-egs-case.txt')
            _additional_params = {
                'Economic Model': 5,
                'Construction Years': construction_years,
                'Plant Lifetime': plant_lifetime,
                'Royalty Rate': 0.04,
                'Royalty Rate Maximum': 0.06,
                'Royalty Rate Escalation': 0.02,
                'Royalty Rate Escalation Start Year': start_year,
                'Print Output to Console': 1,
            }
            input_params: GeophiresInputParameters = ImmutableGeophiresInputParameters(
                from_file_path=_input_file_path,
                params=_additional_params,
            )
            return _input_file_path, _additional_params, GeophiresXClient().get_geophires_result(input_params)

        def __cash_flow_row(r: GeophiresXResult, row_name: str) -> str:
            from geophires_x.EconomicsSam import _cash_flow_profile_row

            return [it for it in _cash_flow_profile_row(r.result['SAM CASH FLOW PROFILE'], row_name) if is_float(it)]

        def _royalty_cash_flow(r: GeophiresXResult) -> list[float]:
            return __cash_flow_row(r, 'O&M production-based expense ($)')[1:]  # Drop year 0 ($0 revenue)

        def _royalty_rates_from_cash_flow(r: GeophiresXResult) -> list[float]:
            return __cash_flow_row(r, 'Royalty rate (%)')

        input_file_path, additional_params, result_4 = _get_result(4)

        expected_royalty_rate_schedule_4 = [*([0.04] * 3), *([0.06] * (plant_lifetime - 3))]
        model = EconomicsSamTestCase._new_model(input_file_path, additional_params=additional_params)
        econ_royalty_rate_schedule_4 = model.economics.get_royalty_rate_schedule(model)
        self.assertListEqual(expected_royalty_rate_schedule_4, econ_royalty_rate_schedule_4)

        result_4_royalty_cash_flow_usd = _royalty_cash_flow(result_4)
        self.assertEqual(len(expected_royalty_rate_schedule_4), len(result_4_royalty_cash_flow_usd))

        econ_royalty_rate_schedule_4_percent = [
            quantity(it, 'dimensionless').to(convertible_unit('percent')).magnitude
            for it in econ_royalty_rate_schedule_4
        ]
        royalty_rates_from_cash_flow_4 = _royalty_rates_from_cash_flow(result_4)
        self.assertListEqual(econ_royalty_rate_schedule_4_percent, royalty_rates_from_cash_flow_4)

        expected_royalties_based_on_cash_flow_ppa_revenue = []
        cash_flow_ppa_revenue = __cash_flow_row(result_4, 'PPA revenue ($)')[1:]
        for i, _rev_usd in enumerate(econ_royalty_rate_schedule_4_percent):
            expected_royalties_based_on_cash_flow_ppa_revenue.append(
                cash_flow_ppa_revenue[i] * econ_royalty_rate_schedule_4[i]
            )

        self.assertListAlmostEqual(
            expected_royalties_based_on_cash_flow_ppa_revenue, result_4_royalty_cash_flow_usd, percent=0.0001
        )

    def test_royalty_supplemental_payments(self):
        plant_lifetime = 25
        construction_years = 5

        m: Model = EconomicsSamTestCase._new_model(
            self._egs_test_file_path(),
            additional_params={
                'Royalty Supplemental Payments': '1 * 3, 0.25 * 5, 0.1',
                'Plant Lifetime': plant_lifetime,
                'Construction Years': construction_years,
            },
        )

        schedule_usd: list[float] = m.economics.get_royalty_supplemental_payments_schedule_usd(m)
        expected_schedule = [1e6, 1e6, 1e6, 0.25e6, 0.25e6, *[0.25e6] * 3, *[0.1e6] * (plant_lifetime - 3)]

        self.assertListAlmostEqual(
            expected_schedule,
            schedule_usd,
            places=3,
        )

        result: GeophiresXResult = EconomicsSamTestCase._get_result_from_model(m)

        pre_rev_cashflow = self._get_cash_flow_row(
            result.result['SAM CASH FLOW PROFILE'], 'Royalty supplemental payments [construction] ($)'
        )
        self.assertEqual(-3_500_000, sum(pre_rev_cashflow))

        opex_cashflow = self._get_cash_flow_row(result.result['SAM CASH FLOW PROFILE'], 'O&M fixed expense ($)')

        operational_years_opex_cashflow_usd = opex_cashflow[construction_years:]
        self.assertEqual(150_000, operational_years_opex_cashflow_usd[2] - operational_years_opex_cashflow_usd[3])

        royalty_holder_total_revenue_vu = result.result['EXTENDED ECONOMICS']['Royalty Holder Total Revenue']
        self.assertAlmostEqual(
            royalty_holder_total_revenue_vu['value'],
            PlainQuantity(sum(expected_schedule), 'USD').to(royalty_holder_total_revenue_vu['unit']).magnitude,
            places=2,
        )

        cap_costs = result.result['CAPITAL COSTS (M$)']
        expected_total_musd = 0
        for field in [
            'Overnight Capital Cost',
            'Inflation costs during construction',
            'Royalty supplemental payments during construction',
            'Interest during construction',
        ]:
            output = cap_costs[field]
            assert output['unit'] == 'MUSD'
            expected_total_musd += output['value']

        self.assertAlmostEqual(cap_costs['Total CAPEX']['value'], expected_total_musd, places=1)

    def test_royalty_supplemental_payments_negative_value_invalid(self):
        plant_lifetime = 25
        construction_years = 5

        with self.assertRaises(ValueError) as ve:
            EconomicsSamTestCase._new_model(
                self._egs_test_file_path(),
                additional_params={
                    'Royalty Supplemental Payments': '-1 * 3, 0.25 * 5, 0.1',
                    'Plant Lifetime': plant_lifetime,
                    'Construction Years': construction_years,
                },
            )
            self.assertIn('Invalid value provided for Royalty Supplemental Payments:', str(ve.exception))

    def test_sam_cash_flow_total_after_tax_returns_all_years(self):
        input_file = self._egs_test_file_path()
        additional_params = {'Construction Years': 2}
        m: Model = EconomicsSamTestCase._new_model(input_file, additional_params=additional_params)

        input_params = ImmutableGeophiresInputParameters(additional_params, from_file_path=Path(input_file))

        sam_econ: SamEconomicsCalculations = calculate_sam_economics(m)
        after_tax_returns_cash_flow = sam_econ.sam_after_tax_net_cash_flow_all_years
        construction_years = EconomicsSamTestCase.get_input_parameter(input_params, 'Construction Years')
        plant_lifetime = EconomicsSamTestCase.get_input_parameter(input_params, 'Plant Lifetime')

        self.assertEqual(construction_years + plant_lifetime, len(after_tax_returns_cash_flow))

        self.assertListEqual(
            EconomicsSamTestCase._get_cash_flow_row(sam_econ.sam_cash_flow_profile, 'After-tax net cash flow ($)'),
            sam_econ.sam_after_tax_net_cash_flow_all_years,
        )

    def test_post_processed_levelized_metrics(self):
        r: GeophiresXResult = GeophiresXResult(
            self._get_test_file_path('../examples/example_SAM-single-owner-PPA-5.out')
        )

        def _row(row_name: str) -> list[float]:
            return EconomicsSamTestCase._get_cash_flow_row(r.result['SAM CASH FLOW PROFILE'], row_name)

        lcoe_row = _row('LCOE Levelized cost of energy nominal (cents/kWh)')
        pv_annual_costs_row = _row('Present value of annual costs ($)')
        pv_annual_energy_row = _row('Present value of annual energy nominal (kWh)')

        for row in [lcoe_row, pv_annual_costs_row, pv_annual_energy_row]:
            self.assertEqual(1, len(row))

        self.assertEqual(lcoe_row[0], round(pv_annual_costs_row[0] * 100 / pv_annual_energy_row[0], 2))

    def test_chp_output(self):
        r: GeophiresXResult = GeophiresXResult(self._get_test_file_path('../examples/example14_data-center.out'))

        capex_vus = r.result['CAPITAL COSTS (M$)']

        surface_power_plant_costs_vu = capex_vus['Surface power plant costs']

        self.assertEqual('MUSD', surface_power_plant_costs_vu['unit'])

        self.assertAlmostEqual(4225, surface_power_plant_costs_vu['value'], places=0)

        self.assertEqual(
            surface_power_plant_costs_vu['value'],
            sum(capex_vus[it]['value'] for it in ['of which Electrical Plant Cost', 'of which Heat Plant Cost']),
        )

        self.assertAlmostEqual(
            capex_vus['Total surface equipment costs']['value'],
            sum(
                capex_vus[it]['value']
                for it in ['Surface power plant costs', 'Transmission pipeline cost', 'Field gathering system costs']
            ),
            places=1,
        )

        opex_vus = r.result['OPERATING AND MAINTENANCE COSTS (M$/yr)']
        total_opex_field_name = 'Total operating and maintenance costs'

        self.assertAlmostEqual(
            opex_vus[total_opex_field_name]['value'],
            sum(v['value'] if v is not None and k != total_opex_field_name else 0 for k, v in opex_vus.items()),
            places=1,
        )

    def test_chp_fixed_plant_cost_requires_electrical_plant_cost_allocation_ratio(self):
        with self.assertRaises(RuntimeError) as re:
            GeophiresXClient().get_geophires_result(
                ImmutableGeophiresInputParameters(
                    from_file_path=self._get_test_file_path('../examples/example_SAM-single-owner-PPA-7_chp.txt'),
                    params={'Surface Plant Capital Cost': 200},
                )
            )

        self.assertIn('CHP Electrical Plant Cost Allocation Ratio is required', str(re.exception))

    def test_state_itc_amount(self):
        def _get_result(state_itc_amount_musd: float, fed_itc_rate_frac: float = 0.0) -> GeophiresXResult:
            return GeophiresXClient().get_geophires_result(
                ImmutableGeophiresInputParameters(
                    from_file_path=self._get_test_file_path('generic-egs-case-2_sam-single-owner-ppa.txt'),
                    params={
                        'State Investment Tax Credit Amount': state_itc_amount_musd,
                        'Investment Tax Credit Rate': fed_itc_rate_frac,
                        'Construction Years': 1,
                    },
                )
            )

        def _itc_output_vu(r: GeophiresXResult) -> dict[str, float]:
            return r.result['ECONOMIC PARAMETERS']['Investment Tax Credit']

        def _itc_output_q(r: GeophiresXResult) -> dict[str, float]:
            itc_vu = _itc_output_vu(r)
            return quantity(itc_vu['value'], itc_vu['unit'])

        r_state_itc_amount_only = _get_result(4)

        line_item = 'State ITC amount income ($)'
        cash_flow_row = self._get_cash_flow_row(r_state_itc_amount_only.result['SAM CASH FLOW PROFILE'], line_item)
        self.assertEqual(4_000_000, cash_flow_row[1])
        self.assertEqual(quantity(4, 'MUSD'), _itc_output_q(r_state_itc_amount_only))

        r_fed_itc_rate_only = _get_result(0, 0.3)
        fed_itc_rate_only_q = _itc_output_q(r_fed_itc_rate_only)

        r_fed_itc_rate_and_state_itc_amount = _get_result(4, 0.3)
        self.assertEqual(
            _itc_output_q(r_state_itc_amount_only) + fed_itc_rate_only_q,
            _itc_output_q(r_fed_itc_rate_and_state_itc_amount),
        )

    def test_other_incentives_one_time_flat_fees_and_total_grants(self):
        def _assert_occ_plus_modifiers_equals_total_capex(_r: GeophiresXResult) -> None:
            with open(_r.output_file_path, encoding='utf-8') as f:
                lines = f.readlines()

            is_parsing = False
            occ_val = 0.0
            total_capex_val = 0.0
            intermediate_sum = 0.0

            for line in lines:
                clean_line = line.strip()

                if clean_line.startswith('Overnight Capital Cost:'):
                    is_parsing = True
                    occ_val = float(clean_line.split(':')[1].replace('MUSD', '').strip())
                    continue

                if is_parsing:
                    if clean_line.startswith('Total CAPEX:'):
                        total_capex_val = float(clean_line.split(':')[1].replace('MUSD', '').strip())
                        break

                    if ':' in clean_line:
                        val_str = clean_line.split(':')[1].replace('MUSD', '').strip()
                        try:
                            intermediate_sum += float(val_str)
                        except ValueError:
                            pass

            self.assertAlmostEqual(
                occ_val + intermediate_sum,
                total_capex_val,
                places=2,
                msg='Total CAPEX should be the sum of OCC and all intermediate items (e.g., inflation, interest, incentives)',
            )

        _assert_occ_plus_modifiers_equals_total_capex(
            GeophiresXClient().get_geophires_result(
                ImmutableGeophiresInputParameters(
                    from_file_path=self._get_test_file_path('other-incentives-and-one-time-flat-fees.txt'),
                    params={
                        # 'Print Output to Console': True,
                    },
                )
            )
        )

        _assert_occ_plus_modifiers_equals_total_capex(
            GeophiresXClient().get_geophires_result(
                ImmutableGeophiresInputParameters(
                    from_file_path=self._get_test_file_path('other-incentives-and-one-time-flat-fees.txt'),
                    params={'Print Output to Console': True, 'One-time Grants Etc': 50},
                )
            )
        )

    def test_construction_start_calendar_year_cash_flow_profile(self):
        # Default (no Construction Start Calendar Year provided): row 1 is CONSTRUCTION
        m_default = self._new_model(Path(self._egs_test_file_path()))
        cf_default = m_default.economics.sam_economics_calculations.sam_cash_flow_profile
        self.assertIsNone(cf_default[0][0])
        self.assertEqual(cf_default[0][1], 'Year 0')
        self.assertEqual(cf_default[1][0], 'CONSTRUCTION')

        # Single construction year with Construction Start Calendar Year = 2026
        m_single = self._new_model(
            Path(self._egs_test_file_path()),
            additional_params={'Construction Start Calendar Year': 2026},
        )
        cf_single = m_single.economics.sam_economics_calculations.sam_cash_flow_profile
        self.assertIsNone(cf_single[0][0])
        self.assertEqual(cf_single[0][1], 'Year 0')
        self.assertEqual(cf_single[1][0], 'Calendar year')
        self.assertEqual(len(cf_single[1]), len(cf_single[0]))
        self.assertEqual(cf_single[1][1:4], ['2026', '2027', '2028'])
        self.assertEqual(cf_single[1][-1], str(2026 + len(cf_single[0]) - 2))
        self.assertEqual(cf_single[2], [''] * len(cf_single[0]))
        self.assertEqual(cf_single[3][0], 'CONSTRUCTION')

        # Economic metrics are identical with and without Construction Start Calendar Year
        self.assertEqual(m_single.economics.ProjectNPV.value, m_default.economics.ProjectNPV.value)
        self.assertEqual(m_single.economics.after_tax_irr.value, m_default.economics.after_tax_irr.value)
        self.assertEqual(m_single.economics.LCOE.value, m_default.economics.LCOE.value)

        # Assert directly on the Calendar year line in tabulated output (no thousands comma separators)
        tabulated_output = get_sam_cash_flow_profile_tabulated_output(m_single)
        calendar_lines = [line for line in tabulated_output.splitlines() if line.lstrip().startswith('Calendar year')]
        self.assertEqual(len(calendar_lines), 1)
        calendar_line_tokens = calendar_lines[0].split()
        self.assertEqual(calendar_line_tokens[:5], ['Calendar', 'year', '2026', '2027', '2028'])
        self.assertNotIn('2,026', calendar_lines[0])

        # Multi-year construction (3 years: Year -2, Year -1, Year 0) with Construction Start Calendar Year = 2026
        m_multi = self._new_model(
            Path(self._egs_test_file_path()),
            additional_params={'Construction Years': 3, 'Construction Start Calendar Year': 2026},
        )
        cf_multi = m_multi.economics.sam_economics_calculations.sam_cash_flow_profile
        self.assertEqual(cf_multi[0][1:5], ['Year -2', 'Year -1', 'Year 0', 'Year 1'])
        self.assertEqual(cf_multi[1][0], 'Calendar year')
        self.assertEqual(cf_multi[1][1:5], ['2026', '2027', '2028', '2029'])
        self.assertEqual(cf_multi[2], [''] * len(cf_multi[0]))
        self.assertEqual(cf_multi[3][0], 'CONSTRUCTION')

        # Round-trip test: .out -> GeophiresXResult -> as_csv()
        client = GeophiresXClient()
        res_default = client.get_geophires_result(
            ImmutableGeophiresInputParameters(
                from_file_path=Path(self._egs_test_file_path()),
                params={'Economic Model': 5},
            )
        )
        res_with_cal_year = client.get_geophires_result(
            ImmutableGeophiresInputParameters(
                from_file_path=Path(self._egs_test_file_path()),
                params={'Economic Model': 5, 'Construction Start Calendar Year': 2026},
            )
        )
        self.assertEqual(
            res_with_cal_year.result['ECONOMIC PARAMETERS']['Project NPV']['value'],
            res_default.result['ECONOMIC PARAMETERS']['Project NPV']['value'],
        )
        self.assertEqual(
            res_with_cal_year.result['ECONOMIC PARAMETERS']['After-tax IRR']['value'],
            res_default.result['ECONOMIC PARAMETERS']['After-tax IRR']['value'],
        )
        self.assertEqual(
            res_with_cal_year.result['SUMMARY OF RESULTS']['Electricity breakeven price']['value'],
            res_default.result['SUMMARY OF RESULTS']['Electricity breakeven price']['value'],
        )

        parsed_cf = res_with_cal_year.result['SAM CASH FLOW PROFILE']
        self.assertIsNotNone(parsed_cf)
        self.assertEqual(parsed_cf[1][0], 'Calendar year')
        self.assertEqual(parsed_cf[1][1:4], ['2026', '2027', '2028'])

        csv_text = res_with_cal_year.as_csv()
        csv_calendar_rows = [
            line.split(',') for line in csv_text.splitlines() if line.startswith('SAM CASH FLOW PROFILE,Calendar year,')
        ]
        self.assertEqual(len(csv_calendar_rows), len(parsed_cf[0]) - 1)
        self.assertEqual(csv_calendar_rows[0], ['SAM CASH FLOW PROFILE', 'Calendar year', '0', '2026', ''])
        self.assertEqual(csv_calendar_rows[1], ['SAM CASH FLOW PROFILE', 'Calendar year', '1', '2027', ''])

    @staticmethod
    def _new_model(
        input_file: Path,
        additional_params: dict[str, Any] | None = None,
        read_and_calculate=True,
        enable_logging_config: bool = False,
    ) -> Model:
        if additional_params is not None:
            params = GeophiresInputParameters(from_file_path=input_file, params=additional_params)
            input_file = params.as_file_path()

        stash_cwd = Path.cwd()
        stash_sys_argv = sys.argv

        sys.argv = ['']

        m = Model(enable_geophires_logging_config=enable_logging_config, input_file=input_file)

        sys.argv = stash_sys_argv
        os.chdir(stash_cwd)

        if read_and_calculate:
            m.read_parameters()
            m.Calculate()

        return m

    @staticmethod
    def _get_result_from_model(m: Model) -> GeophiresXResult:
        m.outputs.PrintOutputs(m)
        result: GeophiresXResult = GeophiresXResult(m.outputs.output_file)
        #  Ideally we'd provide a temporary output file path, but the default (HDR.out) is fine for now...

        return result
