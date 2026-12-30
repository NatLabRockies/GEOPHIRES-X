from __future__ import annotations

import math

import numpy as np
from base_test_case import BaseTestCase

# ruff: noqa: I001  # Successful module initialization is dependent on this specific import order.

import geophires_x.Model  # noqa: F401  # WellBores and Model import each other
from geophires_x.WellBores import get_redrilling_schedule

# noinspection PyProtectedMember
from geophires_x_client import GeophiresInputParameters
from geophires_x_client import GeophiresXClient
from geophires_x_client import GeophiresXResult


class WellBoresTestCase(BaseTestCase):

    def test_number_of_doublets(self):
        r_prod_inj: GeophiresXResult = self._get_result(
            {
                'Number of Production Wells': 10,
                'Number of Injection Wells': 10,
            }
        )

        r_doublets: GeophiresXResult = self._get_result(
            {
                'Number of Doublets': 10,
            }
        )

        self.assertEqual(self._prod_inj_lcoe_production(r_doublets), self._prod_inj_lcoe_production(r_prod_inj))

    def test_number_of_doublets_validation(self):
        with self.assertRaises(RuntimeError):
            self._get_result(
                {
                    'Number of Production Wells': 10,
                    'Number of Injection Wells': 10,
                    'Number of Doublets': 10,
                }
            )

        with self.assertRaises(RuntimeError):
            self._get_result(
                {
                    'Number of Production Wells': 10,
                    'Number of Doublets': 10,
                }
            )

        with self.assertRaises(RuntimeError):
            self._get_result(
                {
                    'Number of Injection Wells': 10,
                    'Number of Doublets': 10,
                }
            )

    def test_number_of_doublets_non_integer(self):
        """
        Non-integer values are relevant for MC simulations, since distributions produce floats, and we want
        Number of Doublets to be compatible with MC.
        """

        prod_inj_lcoe = self._prod_inj_lcoe_production(
            self._get_result(
                {
                    'Number of Doublets': 40.7381,
                }
            )
        )

        self.assertEqual(prod_inj_lcoe[0], 40)
        self.assertEqual(prod_inj_lcoe[1], 40)

        prod_inj_lcoe_2 = self._prod_inj_lcoe_production(
            self._get_result(
                {
                    'Number of Doublets': 199.2,
                }
            )
        )

        self.assertEqual(prod_inj_lcoe_2[0], 199)
        self.assertEqual(prod_inj_lcoe_2[1], 199)

    def test_number_of_injection_wells_per_production_well(self):
        r_ratio: GeophiresXResult = self._get_result(
            {
                'Number of Production Wells': 63,
                'Number of Injection Wells per Production Well': 0.666,  # 3:2 ratio
            }
        )

        r_explicit_counts: GeophiresXResult = self._get_result(
            {'Number of Production Wells': 63, 'Number of Injection Wells': 42}
        )

        self.assertEqual(self._prod_inj_lcoe_production(r_explicit_counts), self._prod_inj_lcoe_production(r_ratio))

        self.assertEqual(
            self._prod_inj_lcoe_production(
                self._get_result(
                    {
                        'Number of Production Wells': 2,  # default value
                        'Number of Injection Wells per Production Well': 3,
                    }
                )
            ),
            self._prod_inj_lcoe_production(self._get_result({'Number of Injection Wells per Production Well': 3})),
        )

        with self.assertRaises(RuntimeError):
            self._get_result(
                {
                    'Number of Production Wells': 63,
                    'Number of Injection Wells per Production Well': 0.6666,  # 3:2 ratio
                    'Number of Injection Wells': 42,
                }
            )

        with self.assertRaises(RuntimeError):
            self._get_result(
                {
                    'Number of Production Wells': 63,
                    'Number of Injection Wells per Production Well': 0.6666,  # 3:2 ratio
                    'Number of Doublets': 52,
                }
            )

    def test_multilateral_sections_per_vertical_section(self):
        laterals_params = {
            'Well Geometry Configuration': 4,
            'Number of Production Wells': 2,
            'Number of Injection Wells': 2,
        }

        r_per_vertical_section: GeophiresXResult = self._get_result(
            {**laterals_params, 'Number of Multilateral Sections per Vertical Section': 3}
        )

        # 2 producers + 2 injectors with 3 laterals per well is equivalent to 2 * 2 * 3 = 12 total sections.
        r_total_sections: GeophiresXResult = self._get_result(
            {**laterals_params, 'Number of Multilateral Sections': 12}
        )

        # noinspection PyMethodMayBeStatic
        def _lateral_costs(_r: GeophiresXResult) -> tuple[float, float]:
            capital_costs = _r.result['CAPITAL COSTS (M$)']
            return (
                capital_costs['Drilling and completion costs']['value'],
                capital_costs['Drilling and completion costs per non-vertical section']['value'],
            )

        self.assertEqual(_lateral_costs(r_total_sections), _lateral_costs(r_per_vertical_section))

        # Total sections (and therefore total lateral cost) scale with the number of vertical sections, whereas the
        # cost per section does not.
        r_double_wells: GeophiresXResult = self._get_result(
            {
                'Well Geometry Configuration': 4,
                'Number of Production Wells': 4,
                'Number of Injection Wells': 4,
                'Number of Multilateral Sections per Vertical Section': 3,
            }
        )

        self.assertEqual(_lateral_costs(r_double_wells)[1], _lateral_costs(r_per_vertical_section)[1])
        self.assertGreater(_lateral_costs(r_double_wells)[0], _lateral_costs(r_per_vertical_section)[0])

    def test_multilateral_sections_per_vertical_section_validation(self):
        with self.assertRaises(RuntimeError):
            self._get_result(
                {
                    'Well Geometry Configuration': 4,
                    'Number of Multilateral Sections': 12,
                    'Number of Multilateral Sections per Vertical Section': 3,
                }
            )

    def test_multilateral_sections_per_vertical_section_unsupported_by_ags(self):
        """
        AGS/CLGS models do not support deriving the total number of multilateral sections from a
        per-vertical-section value.
        """

        with self.assertRaises(RuntimeError):
            GeophiresXClient().get_geophires_result(
                GeophiresInputParameters(
                    from_file_path=self._get_test_file_path(
                        '../examples/Wanju_Yuan_Closed-Loop_Geothermal_Energy_Recovery.txt'
                    ),
                    params={'Number of Multilateral Sections per Vertical Section': 1},
                )
            )

    def test_redrilling_schedule(self):
        # 25 years of monthly values that fall by 1 % of the initial value per year
        history = 100.0 - np.arange(300) / 12.0

        def schedule(maximum_drawdown: float, **kwargs) -> tuple[int, int]:
            return get_redrilling_schedule(history, maximum_drawdown, 25.0, **kwargs)

        self.assertEqual((0, 0), schedule(0.3))
        self.assertEqual((2, 121), schedule(0.1))
        self.assertEqual((1, 241), schedule(0.2))

        with self.subTest('well integrity'):
            self.assertEqual((4, 66), schedule(0.3, integrity_lifetime_yr=5.5))
            self.assertEqual((2, 121), schedule(0.1, integrity_lifetime_yr=15.0))
            self.assertEqual((0, 0), schedule(0.3, integrity_lifetime_yr=25.0))

        with self.subTest('minimum remaining lifetime'):
            # The only redrilling event would come after 24.1 years
            self.assertEqual((1, 289), schedule(0.24, min_remaining_lifetime_yr=0.9))
            self.assertEqual((0, 0), schedule(0.24, min_remaining_lifetime_yr=1.0))
            # The second would come after 24.2 years, so the first moves to the middle of the project lifetime
            self.assertEqual((2, 145), schedule(0.12, min_remaining_lifetime_yr=0.8))
            self.assertEqual((1, 150), schedule(0.12, min_remaining_lifetime_yr=1.0))
            # The wells last 12 years, so both events are needed
            self.assertEqual((2, 144), schedule(0.12, min_remaining_lifetime_yr=2.0, integrity_lifetime_yr=12.0))

    def test_redrilling_thermal_drawdown_dominates(self):
        """
        Verify that if thermal drawdown triggers before well integrity failure,
        the redrilling count reflects the thermal limit.
        """
        max_drawdown = 0.02
        result = self._get_result(
            {
                'Reservoir Model': 4,
                'Drawdown Parameter': 0.01,
                'Plant Lifetime': 30,
                'Maximum Drawdown': max_drawdown,
                'Well Integrity Maximum Lifetime': 50.0,
            }
        )

        redrill_events = int(result.result['ENGINEERING PARAMETERS']['Number of times redrilling']['value'])
        self.assertGreater(redrill_events, 2)

        profile = result.power_generation_profile
        header = profile[0]
        drawdown_idx = next(i for i, h in enumerate(header) if 'THERMAL DRAWDOWN' in str(h).upper())
        drawdowns = [float(row[drawdown_idx]) for row in profile[1:]]

        # Verify that drawdown hits the minimum defined by max drawdown param the same number of times as redrilling.
        # Each reset (value jumps back up to ~1.0) indicates a redrill event triggered by hitting the threshold.
        # We use a difference > 0.005 to filter out minor natural year-over-year increases (~0.001) that can occur
        # early in analytical thermal profiles.
        resets = sum(1 for i in range(len(drawdowns) - 1) if drawdowns[i + 1] - drawdowns[i] > 0.005)
        self.assertEqual(redrill_events, resets)

    def test_redrilling_well_integrity_dominates(self):
        """
        Verify that if well integrity failure triggers before thermal drawdown,
        the redrilling count reflects the chronological integrity limit.
        """
        max_drawdown = 0.90
        result = self._get_result(
            {
                'Reservoir Model': 4,
                'Drawdown Parameter': 0.01,
                'Plant Lifetime': 30,
                'Maximum Drawdown': max_drawdown,
                'Well Integrity Maximum Lifetime': 7.0,
            }
        )

        redrill_events = int(result.result['ENGINEERING PARAMETERS']['Number of times redrilling']['value'])
        self.assertEqual(redrill_events, 4)

        profile = result.power_generation_profile
        header = profile[0]
        drawdown_idx = next(i for i, h in enumerate(header) if 'THERMAL DRAWDOWN' in str(h).upper())
        drawdowns = [float(row[drawdown_idx]) for row in profile[1:]]

        # Verify that drawdown stays above the maximum drawdown value throughout project lifetime
        threshold = 1.0 - max_drawdown
        min_drawdown = min(drawdowns)
        self.assertGreater(min_drawdown, threshold)

        # Verify the chronological resets occurred the correct number of times.
        # We use a difference > 0.005 to filter out minor natural year-over-year increases.
        resets = sum(1 for i in range(len(drawdowns) - 1) if drawdowns[i + 1] - drawdowns[i] > 0.005)
        self.assertEqual(redrill_events, resets)

    def test_redrilling_learning_rate(self):
        """
        Redrilling Learning Rate lowers the cost of successive redrilling events (Wright's law at the site), without
        changing when or how often redrilling happens or the upfront capital cost.
        """
        params = {
            'Reservoir Model': 4,
            'Drawdown Parameter': 0.01,
            'Plant Lifetime': 30,
            'Maximum Drawdown': 0.90,
            'Well Integrity Maximum Lifetime': 7.0,
        }
        default_result = self._get_result(params)
        explicit_default_result = self._get_result({**params, 'Redrilling Learning Rate': 0})
        learning_result = self._get_result({**params, 'Redrilling Learning Rate': 0.15})

        def _redrilling(r: GeophiresXResult) -> tuple[int, float, float, float]:
            return (
                int(r.result['ENGINEERING PARAMETERS']['Number of times redrilling']['value']),
                r.result['OPERATING AND MAINTENANCE COSTS (M$/yr)']['Redrilling costs']['value'],
                r.result['SUMMARY OF RESULTS']['Electricity breakeven price']['value'],
                r.result['CAPITAL COSTS (M$)']['Total capital costs']['value'],
            )

        events, annual_cost, lcoe, capex = _redrilling(default_result)
        self.assertEqual(4, events)
        self.assertEqual(_redrilling(default_result), _redrilling(explicit_default_result))

        learning_events, learning_annual_cost, learning_lcoe, learning_capex = _redrilling(learning_result)
        self.assertEqual(events, learning_events)
        # Events 1-4 cost 0.85, 0.85^log2(3), 0.85^2 and 0.85^log2(5) of the original wellfield
        expected_factor = (0.85 + 3 ** math.log2(0.85) + 0.85**2 + 5 ** math.log2(0.85)) / 4
        self.assertAlmostEqual(expected_factor * annual_cost, learning_annual_cost, delta=0.02)
        self.assertLess(learning_lcoe, lcoe)
        self.assertEqual(capex, learning_capex)

    def test_redrilling_no_triggers(self):
        """
        Verify that if neither threshold is reached before project end,
        redrilling is 0 (or not triggered).
        """
        result = self._get_result(
            {
                'Reservoir Model': 4,
                'Drawdown Parameter': 0.01,
                'Plant Lifetime': 30,
                'Maximum Drawdown': 0.90,
                'Well Integrity Maximum Lifetime': 40.0,
            }
        )

        summary = result.result.get('ENGINEERING PARAMETERS', {})
        if 'Number of times redrilling' in summary:
            redrill_events = int(summary['Number of times redrilling']['value'])
            self.assertEqual(0, redrill_events)

    def test_redrilling_examples_equivalence(self) -> None:
        """
        example13 and example13b_well-integrity are expected to have identical results
        with the only difference being whether redrilling is triggered by drawdown or well integrity.
        """

        def _san(r: GeophiresXResult) -> tuple[int, int, float, float]:
            return self._sanitize_nan(self._strip_metadata(r))

        drawdown_example: GeophiresXResult = _san(
            GeophiresXResult(self._get_test_file_path('../examples/example13.out'))
        )
        well_integrity_example: GeophiresXResult = _san(
            GeophiresXResult(self._get_test_file_path('../examples/example13b_well-integrity.out'))
        )
        self.assertDictEqual(
            drawdown_example.result,
            well_integrity_example.result,
        )

    # noinspection PyMethodMayBeStatic
    def _get_result(self, _params) -> GeophiresXResult:
        params = GeophiresInputParameters(
            {'Reservoir Depth': 5, 'Gradient 1': 74, 'Power Plant Type': 2, 'Maximum Temperature': 600, **_params}
        )
        return GeophiresXClient().get_geophires_result(params)

    # noinspection PyMethodMayBeStatic
    def _prod_inj_lcoe_production(self, _r: GeophiresXResult) -> tuple[int, int, float, float]:
        return (
            _r.result['ENGINEERING PARAMETERS']['Number of Production Wells']['value'],
            _r.result['ENGINEERING PARAMETERS']['Number of Injection Wells']['value'],
            _r.result['SUMMARY OF RESULTS']['Electricity breakeven price']['value'],
            _r.result['SURFACE EQUIPMENT SIMULATION RESULTS']['Average Net Electricity Generation']['value'],
        )
