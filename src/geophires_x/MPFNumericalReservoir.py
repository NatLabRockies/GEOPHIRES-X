"""
Multiple Parallel Fractures (Gringarten with Variable Heat Capacity): Gringarten's reservoir, solved numerically.

The reservoir is the one of the Multiple Parallel Fractures model (Gringarten et al., 1975; MPFReservoir): identical,
equally spaced parallel fractures, one-dimensional water flow along each, and heat conduction through the rock at right
angles to the fractures, with no heat flow across the planes midway between them. Gringarten's solution in Laplace
space needs a constant water heat capacity. That holds for liquid water well below the critical point (374 C, 22.1 MPa),
but at supercritical pressures the heat capacity peaks near the pseudo-critical temperature: at 31 MPa it is about
21 kJ/kg/K at 400 C, against an average of 5.4 between 63 and 400 C.

This model solves the same problem in the water's enthalpy, from the steam tables at the reservoir pressure, so it needs
no heat capacity. With a constant heat capacity in their place, the result is Gringarten's
(docs/Gringarten-Variable-Heat-Capacity-Reservoir-Model.md has a comparison). Per unit of fracture width and for one
fracture face:

* water:  G dh/dx = q, with G the mass flow rate and q the heat flux from the rock;
* rock:   rho c dT/dt = k d2T/dy2, with T = T_water at the face, no flux at the half spacing L, and q = k dT/dy.

As in Gringarten's solution, heat stored in the water in the fractures, conduction along the fractures and the
geothermal gradient across the fracture height are neglected, and the flow is the same in every fracture.

Numerics:

* Conduction through the half spacing is expanded in the eigenfunctions of the slab, which turns it into a set of
  first-order relaxations, integrated exactly for a water temperature that varies linearly within each time step. The
  expansion is truncated, with the heat capacity of the remaining terms held at the water temperature.
* Along the fracture, the heat given up by each rock segment is balanced with the water's enthalpy gain by the box
  scheme, which is second order in distance. Time integration is close to trapezoidal (_IMPLICITNESS), with a few
  implicit steps at the start to damp the jump at the inlet.
* Each time step is a set of nonlinear equations in the enthalpies along the fracture, solved by Newton's method.
"""

from __future__ import annotations

import math
import sys
from functools import lru_cache
from typing import Sequence

import numpy as np
from CoolProp.CoolProp import PropsSI
from scipy.linalg import solve_banded

import geophires_x.Model as Model
from .GeoPHIRESUtils import celsius_to_kelvin
from .Reservoir import Reservoir

_SECONDS_PER_YEAR = 365.0 * 24.0 * 3600.0

_FLOW_SEGMENTS = 200
"""Segments along the fracture."""
_MAX_TIME_STEP_YR = 1.0 / 24.0
_MIN_TIME_STEPS_PER_SWEEP = 300
"""Time steps in the time that the water takes to carry away the heat of the rock, if that is short."""
_MAX_TIME_STEPS = 6_000
_IMPLICIT_START_STEPS = 4
_IMPLICITNESS = 0.55
"""Weight of the new time level in the water's heat balance. 0.5 (trapezoidal) is the most accurate but leaves ripples
of a few degrees where water boils; this weight removes them and adds less than 0.3 C of error elsewhere."""
_MIN_CONDUCTION_MODES, _MAX_CONDUCTION_MODES = 12, 400
_MAX_NEWTON_ITERATIONS = 50
_NEWTON_TOLERANCE = 1e-7
"""Relative to the water's enthalpy gain from injection to rock temperature."""

_TEMPERATURE_TABLE_STEP_C = 0.1
_ENTHALPY_TABLE_POINTS = 8000


def _water_temperature_by_enthalpy(
    injection_temperature_C: float, rock_temperature_C: float, pressure_kPa: float
) -> tuple[np.ndarray, np.ndarray]:
    """
    The temperature of water [C] at equally spaced enthalpies [J/kg] from the injection to the rock temperature, at a
    constant pressure. Where the pressure is subcritical and the water boils in between, the temperature is flat there.
    """
    points = 2 + int((rock_temperature_C - injection_temperature_C) / _TEMPERATURE_TABLE_STEP_C)
    temperatures_C = np.linspace(injection_temperature_C, rock_temperature_C, points)
    enthalpies = np.asarray(
        PropsSI('H', 'T', celsius_to_kelvin(0.0) + temperatures_C, 'P', pressure_kPa * 1000.0, 'Water'), dtype=float
    )
    valid = np.isfinite(enthalpies)  # CoolProp has no single enthalpy exactly at saturation
    if not (valid[0] and valid[-1]):
        raise ValueError(
            f'The enthalpy of water is not defined at {injection_temperature_C:g} C or {rock_temperature_C:g} C and '
            f'{pressure_kPa:g} kPa.'
        )
    enthalpy_grid = np.linspace(enthalpies[0], enthalpies[-1], _ENTHALPY_TABLE_POINTS)
    return enthalpy_grid, np.interp(enthalpy_grid, enthalpies[valid], temperatures_C[valid])


@lru_cache(maxsize=64)
def _outlet_temperatures_C(
    times_yr: tuple[float, ...],
    rock_temperature_C: float,
    injection_temperature_C: float,
    pressure_kPa: float,
    water_flow_kg_per_s_per_m: float,
    flow_length_m: float,
    half_spacing_m: float,
    rock_conductivity_W_per_m_per_K: float,
    rock_volumetric_heat_capacity_J_per_m3_per_K: float,
    water_heat_capacity_J_per_kg_per_K: float | None,
) -> tuple[float, ...]:
    if water_heat_capacity_J_per_kg_per_K is None:
        h_table, T_table = _water_temperature_by_enthalpy(injection_temperature_C, rock_temperature_C, pressure_kPa)
    else:
        T_table = np.array([injection_temperature_C, rock_temperature_C])
        h_table = water_heat_capacity_J_per_kg_per_K * T_table

    h_inlet, enthalpy_gain = h_table[0], h_table[-1] - h_table[0]
    h_step = h_table[1] - h_table[0]
    dT_dh = np.diff(T_table) / h_step

    def temperature_drop(h: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Water temperature below the initial rock temperature [K], and its derivative [K/(J/kg)]."""
        i = np.clip(((h - h_inlet) / h_step).astype(int), 0, len(dT_dh) - 1)
        return rock_temperature_C - (T_table[i] + dT_dh[i] * (h - h_table[i])), -dT_dh[i]

    inlet_drop = rock_temperature_C - injection_temperature_C
    rock_heat_J_per_m2_per_K = rock_volumetric_heat_capacity_J_per_m3_per_K * half_spacing_m
    diffusivity_m2_per_s = rock_conductivity_W_per_m_per_K / rock_volumetric_heat_capacity_J_per_m3_per_K

    # Time steps: whole fractions of the output interval
    output_steps = len(times_yr) - 1
    interval_s = (times_yr[-1] - times_yr[0]) / output_steps * _SECONDS_PER_YEAR
    sweep_s = (
        rock_heat_J_per_m2_per_K * flow_length_m * inlet_drop / (water_flow_kg_per_s_per_m * enthalpy_gain)
    )  # when the water has carried away the heat of the rock
    target_step_s = min(_MAX_TIME_STEP_YR * _SECONDS_PER_YEAR, sweep_s / _MIN_TIME_STEPS_PER_SWEEP)
    substeps = max(1, min(math.ceil(interval_s / target_step_s - 1e-9), max(1, _MAX_TIME_STEPS // output_steps)))
    dt = interval_s / substeps

    # Slab conduction modes. The truncated ones hold 2 / (pi^2 modes) of the rock: keep that thin against the depth the
    # cooling reaches into the rock in one output interval.
    modes = int(
        np.clip(
            math.ceil(half_spacing_m * 0.2 / (0.05 * math.sqrt(diffusivity_m2_per_s * interval_s))),
            _MIN_CONDUCTION_MODES,
            _MAX_CONDUCTION_MODES,
        )
    )
    mu = (np.arange(modes) + 0.5) * math.pi
    share = 2.0 / mu**2
    rate = diffusivity_m2_per_s * (mu / half_spacing_m) ** 2 * dt
    decay = np.exp(-rate)
    weight_new = 1.0 - (1.0 - decay) / rate
    weight_old = (1.0 - decay) / rate - decay
    response = float(share @ weight_new) + 1.0 - float(share.sum())

    n = _FLOW_SEGMENTS
    # Enthalpy the water gains along a segment per kelvin of mean rock cooling in one time step
    gain = flow_length_m / n * rock_heat_J_per_m2_per_K / (water_flow_kg_per_s_per_m * dt)

    h = np.full(n, h_table[-1])  # at the end of each segment
    wall = np.zeros(n)  # mean temperature drop at the fracture face of each segment
    modal = np.zeros((modes, n))
    stored = np.zeros(n)  # mean temperature drop of the rock of each segment
    previous_rise = np.zeros(n)
    matrix = np.zeros((2, n))
    outlet = np.empty(output_steps + 1)
    outlet[0] = rock_temperature_C

    def rise(values: np.ndarray) -> np.ndarray:
        return np.diff(values, prepend=h_inlet)

    def segment_mean(drop_at_end: np.ndarray) -> np.ndarray:
        return 0.5 * (drop_at_end + np.concatenate(([inlet_drop], drop_at_end[:-1])))

    for step in range(output_steps * substeps):
        implicitness = 1.0 if step < _IMPLICIT_START_STEPS else _IMPLICITNESS
        explicit_rise = (1.0 - implicitness) * previous_rise
        modal = decay[:, None] * modal + weight_old[:, None] * wall
        carried = share @ modal - stored

        for _ in range(_MAX_NEWTON_ITERATIONS):
            drop, slope = temperature_drop(h)
            residual = implicitness * rise(h) + explicit_rise - gain * (carried + response * segment_mean(drop))
            matrix[0] = implicitness - 0.5 * gain * response * slope
            matrix[1, :-1] = -implicitness - 0.5 * gain * response * slope[:-1]
            correction = solve_banded((1, 0), matrix, -residual, check_finite=False)
            h = h + correction
            if np.max(np.abs(correction)) < _NEWTON_TOLERANCE * enthalpy_gain:
                break
        else:
            raise RuntimeError('The numerical parallel-fracture reservoir model did not converge.')

        drop, _ = temperature_drop(h)
        wall = segment_mean(drop)
        modal = modal + weight_new[:, None] * wall
        stored = stored + carried + response * wall
        previous_rise = rise(h)

        if (step + 1) % substeps == 0:
            outlet[(step + 1) // substeps] = rock_temperature_C - drop[-1]

    return tuple(float(T) for T in np.clip(outlet, injection_temperature_C, rock_temperature_C))


def get_outlet_temperatures_C(
    times_yr: Sequence[float],
    rock_temperature_C: float,
    injection_temperature_C: float,
    pressure_kPa: float,
    water_flow_kg_per_s_per_m: float,
    flow_length_m: float,
    half_spacing_m: float,
    rock_conductivity_W_per_m_per_K: float,
    rock_volumetric_heat_capacity_J_per_m3_per_K: float,
    water_heat_capacity_J_per_kg_per_K: float | None = None,
) -> np.ndarray:
    """
    Temperature of the water leaving parallel fractures [C] at equally spaced times, starting at 0 [years].
    :param water_flow_kg_per_s_per_m: mass flow rate along one fracture face per metre of fracture width
    :param flow_length_m: distance the water travels along the fracture
    :param half_spacing_m: half the distance between fractures
    :param water_heat_capacity_J_per_kg_per_K: a constant heat capacity in place of the steam tables, with which the
        result is Gringarten's
    """
    if not rock_temperature_C > injection_temperature_C:
        raise ValueError(
            f'The numerical parallel-fracture reservoir model needs an injection temperature '
            f'({injection_temperature_C:g} C) below the rock temperature ({rock_temperature_C:g} C).'
        )
    return np.array(
        _outlet_temperatures_C(
            tuple(float(t) for t in times_yr),
            float(rock_temperature_C),
            float(injection_temperature_C),
            float(pressure_kPa),
            float(water_flow_kg_per_s_per_m),
            float(flow_length_m),
            float(half_spacing_m),
            float(rock_conductivity_W_per_m_per_K),
            float(rock_volumetric_heat_capacity_J_per_m3_per_K),
            None if water_heat_capacity_J_per_kg_per_K is None else float(water_heat_capacity_J_per_kg_per_K),
        )
    )


class MPFNumericalReservoir(Reservoir):
    """
    The Multiple Parallel Fractures reservoir solved numerically, with the heat capacity of water from the steam tables
    (see the module documentation). It takes the same inputs as the Gringarten model (MPFReservoir).
    """

    def __init__(self, model: Model):
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')
        super().__init__(model)
        self.MyClass = self.__class__.__name__
        model.logger.info(f'Complete {__class__!s}: {sys._getframe().f_code.co_name}')

    def __str__(self):
        return 'MPFNumericalReservoir'

    def Calculate(self, model: Model) -> None:
        """
        Calculate the reservoir output temperature history.
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: :class:`~geophires_x.Model.Model`
        """
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')
        super().Calculate(model)

        wellbores = model.wellbores
        total_flow_kg_per_s = wellbores.nprod.value * wellbores.prodwellflowrate.value
        faces_width_m = 2.0 * self.fracnumbcalc.value * self.fracwidthcalc.value

        self.Tresoutput.value = get_outlet_temperatures_C(
            times_yr=self.timevector.value,
            rock_temperature_C=self.Trock.value,
            injection_temperature_C=wellbores.Tinj.value,  # includes the Injection Wellbore Temperature Gain
            pressure_kPa=wellbores.initial_reservoir_pressure_kPa(model),
            water_flow_kg_per_s_per_m=total_flow_kg_per_s / faces_width_m,
            flow_length_m=self.fracheightcalc.value,
            half_spacing_m=self.fracsepcalc.value / 2.0,
            rock_conductivity_W_per_m_per_K=self.krock.value,
            rock_volumetric_heat_capacity_J_per_m3_per_K=self.rhorock.value * self.cprock.value,
        )

        model.logger.info(f'Complete {__class__!s}: {sys._getframe().f_code.co_name}')
