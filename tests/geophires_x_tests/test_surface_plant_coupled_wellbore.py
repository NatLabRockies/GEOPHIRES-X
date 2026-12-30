"""
Wellhead-state plant policy of SurfacePlantCoupledWellbore.

The wet double flash prices a sub-critical two-phase or saturated-vapor wellhead: the separated liquid with the
double-flash correlation, the steam fraction with the dry-steam turbine work of the superhot-wellbore package. That
work is reported per timestep and is undefined at a supercritical wellhead, so a profile that starts supercritical
and cools into the vapor region can hand the plant a timestep without it. The plant derives it from the wellhead
pressure instead of losing the timestep.

The steam turbine admits at no more than Coupled Wellbore Wet Double Flash Maximum Admission Pressure: steam separated
at a higher wellhead pressure is throttled to it, and the moisture that forms goes to the liquid train.
"""

import math
import unittest

import CoolProp.CoolProp as CP

from tests.base_test_case import BaseTestCase

# Ruff disabled because imports are order-dependent
# ruff: noqa: I001
from geophires_x.OptionList import PlantType
from geophires_x.SurfacePlantCoupledWellbore import SurfacePlantCoupledWellbore
from geophires_x.SurfacePlantUtils import liquid_plant_correlation


class SurfacePlantCoupledWellboreDrySteamWorkTestCase(BaseTestCase):
    def test_dry_steam_work_is_derived_from_the_wellhead_pressure(self):
        """A sub-critical wellhead always has a turbine work, whatever the timestep carries."""
        work_MJkg = SurfacePlantCoupledWellbore._dry_steam_work_MJkg(10.0)
        self.assertTrue(math.isfinite(work_MJkg), 'saturated steam at 10 MPa can drive a turbine')
        self.assertGreater(work_MJkg, 0.0)

        # The three cells that used to fail: 12.39, 13.76 and 21.51 MPa saturated vapor.
        for whp_MPa in (12.39, 13.76, 21.51):
            self.assertTrue(
                math.isfinite(SurfacePlantCoupledWellbore._dry_steam_work_MJkg(whp_MPa)),
                f'{whp_MPa} MPa is sub-critical and above the condenser pressure',
            )

    def test_no_work_outside_the_turbine_range(self):
        """Above the critical pressure, and at or below the condenser, there is no saturated steam to expand."""
        for whp_MPa in (22.1, 30.0, 0.0, -1.0, float('nan')):
            self.assertFalse(
                math.isfinite(SurfacePlantCoupledWellbore._dry_steam_work_MJkg(whp_MPa)),
                f'{whp_MPa} MPa is outside the dry-steam turbine range',
            )


class SurfacePlantCoupledWellboreThrottledSteamTestCase(BaseTestCase):
    T_AMBIENT_C = 15.0
    DERATE = 0.9

    def _throttled(self, whp_MPa: float, admission_MPa: float = 4.0) -> float:
        return SurfacePlantCoupledWellbore._throttled_steam_work_MJkg(
            whp_MPa, admission_MPa, self.T_AMBIENT_C, self.DERATE
        )

    def test_no_step_at_the_admission_pressure(self):
        """Steam separated at the admission pressure is not throttled: the work is the unthrottled dry-steam work."""
        unthrottled = SurfacePlantCoupledWellbore._dry_steam_work_MJkg(4.0) * self.DERATE
        self.assertAlmostEqual(self._throttled(4.0), unthrottled, delta=1e-9)
        self.assertAlmostEqual(self._throttled(4.001), unthrottled, delta=1e-4)

    def test_throttled_steam_is_separated_again(self):
        """
        Saturated steam at 10 MPa has less enthalpy than saturated steam at 4 MPa, so the throttle leaves it 4 % wet.
        The dry share drives the turbine from 4 MPa and the moisture is valued as 250 degC liquid in a double flash.
        """
        h_g_10, h_f_4, h_g_4 = (
            CP.PropsSI('H', 'P', pressure_MPa * 1e6, 'Q', quality, 'Water')
            for pressure_MPa, quality in ((10.0, 1), (4.0, 0), (4.0, 1))
        )
        dry_share = (h_g_10 - h_f_4) / (h_g_4 - h_f_4)
        self.assertAlmostEqual(dry_share, 0.956, delta=0.001)

        T_sat_4_C = CP.PropsSI('T', 'P', 4.0e6, 'Q', 0, 'Water') - 273.15
        A, etau, _ = liquid_plant_correlation(T_sat_4_C, self.T_AMBIENT_C, PlantType.DOUBLE_FLASH)
        expected = dry_share * SurfacePlantCoupledWellbore._dry_steam_work_MJkg(4.0) * self.DERATE + (
            1.0 - dry_share
        ) * float(A) * float(etau)
        self.assertAlmostEqual(self._throttled(10.0), expected, delta=1e-9)

    def test_the_limit_costs_under_a_tenth_of_the_steam_work(self):
        """The work falls with the wellhead pressure, and stays within 10 % of expanding from the wellhead pressure."""
        previous = self._throttled(4.0)
        for whp_MPa, loss in ((5.0, 0.025), (7.0, 0.056), (10.0, 0.082), (15.0, 0.097), (20.0, 0.087)):
            with self.subTest(whp_MPa=whp_MPa):
                throttled = self._throttled(whp_MPa)
                unthrottled = SurfacePlantCoupledWellbore._dry_steam_work_MJkg(whp_MPa) * self.DERATE
                self.assertLess(throttled, previous)
                self.assertAlmostEqual(1.0 - throttled / unthrottled, loss, delta=0.003)
                previous = throttled

    def test_superheat_left_by_the_throttle_is_not_used(self):
        """Below the 3 MPa peak of the saturated-steam enthalpy the throttled steam is dry, and counted as saturated."""
        unthrottled = SurfacePlantCoupledWellbore._dry_steam_work_MJkg(1.0) * self.DERATE
        self.assertAlmostEqual(self._throttled(3.0, admission_MPa=1.0), unthrottled, delta=1e-9)

    def test_no_work_below_the_condenser_pressure(self):
        self.assertFalse(math.isfinite(self._throttled(10.0, admission_MPa=0.005)))


if __name__ == '__main__':
    unittest.main()
