"""
Coupled Wellbore Power Cycle surface plant (Power Plant Type 10).

Electricity generation from the wellhead state computed by the coupled wellbore model
(Production Wellbore Model 2). Three plant policies (Coupled Wellbore Plant Policy):

* cycle-only: the coupled-wellbore power cycle (superhot-wellbore; Scott, 2026; DiPippo, 2012/2016) at every time
  step: a binary cycle when the wellhead stream is superheated or single-phase supercritical, a single-flash cycle
  when it is two-phase, with a two-stage turbine expansion including the Baumann wet-stage correction. Unlike the ORC
  and flash plant correlations, which are fits in temperature for liquid water, this cycle works from the enthalpy
  and pressure the well actually delivers.
* correlation-first (the default): the plant follows the phase of the wellhead stream at each time step. A
  sub-critical liquid wellhead (a pumped well, or a dense self-flowing one) is served by GEOPHIRES's own liquid-water
  correlations: the supercritical ORC fit up to Coupled Wellbore ORC Maximum Wellhead Temperature and the double-flash
  fit above it. A sub-critical two-phase wellhead of steam quality x is served by a wet double flash: the double-flash
  correlation on the separated liquid at the saturation temperature of the wellhead pressure plus the dry-steam
  turbine work of the steam fraction (the coupled-wellbore cycle's two-stage turbine), which is continuous in x as x
  goes to 0. The turbine admits the steam at the wellhead pressure up to Coupled Wellbore Wet Double Flash Maximum
  Admission Pressure (4 MPa by default). Steam separated at a higher pressure is throttled to it; the moisture that
  forms is separated and valued with the double-flash correlation at the admission pressure. A superheated or
  vapor-like supercritical wellhead is served by the coupled-wellbore cycle, as under cycle-only; a dense
  (liquid-like) supercritical wellhead, whose enthalpy is below that cycle's own binary/flash selection boundary, is
  served by the liquid correlations at the wellhead temperature like a sub-critical liquid, so that the plant is
  continuous across the critical pressure. The liquid-water correlations are net plant fits; only the coupled-wellbore
  cycle and the dry-steam turbine are gross and are derated by the parasitic load. The double-flash fit is evaluated
  no hotter than LIQUID_CORRELATION_MAX_TEMPERATURE_C.
* best-output: the same paths are admissible for a given wellhead state as under correlation-first, plus the
  coupled-wellbore cycle for a two-phase or saturated-vapor wellhead, the wet double flash for a sub-critical
  superheated one and both liquid correlations for a liquid one, and at each time step the admissible path that yields
  the most electricity is taken. This removes the step at the phase label (a pumped liquid wellhead and the two-phase
  wellhead of the same well are no longer valued on different bases by fiat), at the price of comparing the
  gross-derated coupled-wellbore paths against the net correlations.
  Which plant takes the superheated steam is decided once for the plant lifetime, by the electricity that the wet
  double flash and the coupled-wellbore cycle would each make from all of it: near the output at which the two are
  equal, a choice at each time step would change plant for the last months before a redrilling, for a fraction of a
  percent more electricity and the cost of a second plant. The wet double flash values superheated steam as saturated
  steam at the wellhead pressure. Its superheat is not used, so the binary cycle keeps the wells with much of it. A
  well that delivers slightly superheated steam and cools into the two-phase region has one flash plant throughout.
  A liquid wellhead hotter than Coupled Wellbore ORC Maximum Wellhead Temperature stays admissible to the ORC
  correlation, valued at that temperature: a plant designed for the ceiling makes at least its design output from
  hotter brine, and the enthalpy above the ceiling is simply not converted. The double-flash correlation takes over
  where it yields more (about 266 C for a 245 C ceiling), so the plant output has no step at the ceiling.

The coupled-wellbore power cycle reports gross turbine power with no parasitic loads (cooling, gas extraction, feed
pumps) and no generator losses, which Scott (2026) puts at 5 to 15 percent of gross for typical plants. Coupled
Wellbore Power Cycle Parasitic Load derates it to the plant output GEOPHIRES reports as electricity produced;
production well pumping (when the coupled wellbore model pumps the well) and injection pumping are subtracted as
usual. The power cycle parameters follow the superhot-wellbore defaults (flash separation at 1 MPa, condenser at
0.01 MPa, dry turbine efficiency 0.85, working fluid pressure 1 MPa) except that the dead state for exergy is Ambient
Temperature and the binary cycle rejects the geofluid at Injection Temperature, so that its heat balance agrees with
GEOPHIRES'. Coupled Wellbore Power Cycle Flash Pressure and Coupled Wellbore Power Cycle Working Fluid Pressure set
the two pressures: 1 MPa is a conservative choice for a wellhead at 10 to 20 MPa. Where the cycle's approach temperature limits its working-fluid flow, the geofluid leaves the cycle warmer
than that and the heat left in it is not converted. Heat extraction is enthalpy based, as the wellhead stream is
generally not liquid.

Requires Production Wellbore Model 2 (Coupled Wellbore) and supports the electricity end-use only. Each plant path
is costed as the conventional plant of its type (supercritical ORC for the ORC correlation and the coupled-wellbore
binary cycle, double flash for the double-flash correlation and the wet double flash, single flash for the
coupled-wellbore flash cycle): with that plant's cost correlation, or with Capital Cost for Power Plant for
Electricity Generation where it is given. A run whose path changes between plant types over the plant lifetime takes
each time step's electricity from the plant suited to it, so it is charged for every plant type it uses, each in full
and sized on the peak output of the time steps it serves. That is an upper bound, since one plant designed for both
wellhead states would share equipment. Surface Plant Capital Cost, where given, is the cost of all of them.
"""

from __future__ import annotations

import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import CoolProp.CoolProp as CP

from .OptionList import CoupledWellborePlantPolicy, EndUseOptions, PlantType
from .Parameter import floatParameter, intParameter, OutputParameter
from .SurfacePlant import SurfacePlant
from .SurfacePlantUtils import liquid_plant_correlation
from .Units import Units, PercentUnit, PressureUnit, TemperatureUnit
from geophires_x.GeoPHIRESUtils import enthalpy_water_kJ_per_kg, quantity
import geophires_x.Model as Model

# The liquid-water plant correlations are fits in temperature. The double-flash fit is evaluated no hotter than this
# (the saturation temperature of a wellhead at the critical pressure is 373.9 C; a compressed-liquid wellhead can be
# hotter still); the ORC fit is evaluated no hotter than Coupled Wellbore ORC Maximum Wellhead Temperature.
LIQUID_CORRELATION_MAX_TEMPERATURE_C = 375.0

# Specific enthalpy of water at the critical point [MJ/kg]: the coupled-wellbore cycle's own boundary between a dense
# (liquid-like) and a vapor-like supercritical wellhead, used when the installed superhot-wellbore predates its
# public helper.
WATER_CRITICAL_ENTHALPY_MJ_PER_KG = 2.084

# Plant paths served by the coupled-wellbore power cycle rather than a GEOPHIRES correlation; the prefix is what
# _calculate_wellhead_state_policy dispatches on, so PLANT_PATH_COST_TYPES and _plant_path must both use it.
COUPLED_WELLBORE_PATH_PREFIX = 'coupled_wellbore_'

# Plant paths of the correlation-first policy, and the conventional plant each one is costed as.
PLANT_PATH_COST_TYPES = {
    'correlation_orc': PlantType.SUPER_CRITICAL_ORC,
    'correlation_double_flash': PlantType.DOUBLE_FLASH,
    # TODO: the wet double flash is two turbine trains, a double-flash plant for the separated liquid and a steam turbine
    # for the steam share, but is costed as one double-flash plant. Splitting it into GEOPHIRES's double- and
    # single-flash correlations moves the plant cost by only -2 to -5 % (single flash is costed 20 % below double
    # flash, and the economies of scale are weak). The steam turbine admits at no more than Coupled Wellbore Wet Double
    # Flash Maximum Admission Pressure (4 MPa by default), which is above the 0.5-2 MPa of most geothermal steam
    # turbines; GEOPHIRES has no cost correlation for the difference.
    'wet_double_flash': PlantType.DOUBLE_FLASH,
    f'{COUPLED_WELLBORE_PATH_PREFIX}binary': PlantType.SUPER_CRITICAL_ORC,
    f'{COUPLED_WELLBORE_PATH_PREFIX}flash': PlantType.SINGLE_FLASH,
}

WATER_CRITICAL_PRESSURE_MPA = 22.064

# A sub-critical vapor wellhead is superheated (served by the coupled-wellbore cycle) when its enthalpy exceeds that
# of saturated steam at the wellhead pressure by this margin; the cycle uses the same margin to pick binary over flash.
SUPERHEAT_MARGIN_KJ_PER_KG = 50.0


# noinspection string-conversion-without-dunder-method
class SurfacePlantCoupledWellbore(SurfacePlant):
    def __init__(self, model: Model):
        model.logger.info(f'Init {str(__class__)}: {sys._getframe().f_code.co_name}')
        super().__init__(model)
        self.MyClass = self.__class__.__name__
        self.MyPath = Path(__file__).resolve()

        self.coupled_cost_plant_type: PlantType = PlantType.SUPER_CRITICAL_ORC
        """Conventional plant type that serves most of the plant lifetime, available after Calculate()"""
        self.coupled_cost_plants: list[tuple[PlantType, float, float]] = []
        """
        Every conventional plant type the run is costed as (Economics), most used first, each with the peak output
        [MW] and the highest wellhead temperature [degC] of the time steps it serves. Available after Calculate().
        """
        self.coupled_plant_path: list = []
        """Plant path serving each time step (see PLANT_PATH_COST_TYPES), available after Calculate()"""

        self.parasitic_load = self.ParameterDict[self.parasitic_load.Name] = floatParameter(
            'Coupled Wellbore Power Cycle Parasitic Load',
            DefaultValue=0.10,
            Min=0.0,
            Max=0.5,
            UnitType=Units.PERCENT,
            PreferredUnits=PercentUnit.TENTH,
            CurrentUnits=PercentUnit.TENTH,
            ToolTipText='Fraction of the gross turbine power of the coupled-wellbore power cycle consumed by plant '
            'parasitic loads (cooling, gas extraction, feed pumps) and generator losses. The coupled-wellbore power '
            'cycle reports gross turbine power; Scott (2026) cites 5 to 15 percent for typical geothermal plants. '
            'Applies to the coupled-wellbore cycle and to the dry-steam turbine of the wet double flash only; the '
            'liquid water plant correlations are net. Production and injection well pumping are accounted for '
            'separately.',
        )

        self.plant_policy = self.ParameterDict[self.plant_policy.Name] = intParameter(
            'Coupled Wellbore Plant Policy',
            DefaultValue=CoupledWellborePlantPolicy.CORRELATION_FIRST.int_value,
            AllowableRange=[it.int_value for it in CoupledWellborePlantPolicy],
            ValuesEnum=CoupledWellborePlantPolicy,
            UnitType=Units.NONE,
            ToolTipText='; '.join([f'{it.int_value}: {it.value}' for it in CoupledWellborePlantPolicy])
            + '. cycle-only: the coupled-wellbore power cycle (the binary/flash cycle of superhot-wellbore) at '
            'every time step. '
            'correlation-first: per time step, a sub-critical liquid wellhead is served by GEOPHIRES\'s supercritical '
            'ORC correlation (up to Coupled Wellbore ORC Maximum Wellhead Temperature) or double-flash correlation, '
            'a sub-critical two-phase wellhead by a wet double flash (double-flash correlation on the separated '
            'liquid plus the dry-steam turbine work of the steam fraction, admitted at no more than Coupled Wellbore '
            'Wet Double Flash Maximum Admission Pressure), a dense supercritical wellhead by the '
            'liquid correlations and a superheated or vapor-like supercritical wellhead by the coupled-wellbore '
            'cycle. best-output: per time step, the admissible path (as under correlation-first, plus the '
            'coupled-wellbore cycle for a two-phase wellhead, the wet double flash for a sub-critical superheated one '
            '(valued as saturated steam) and both liquid correlations for a liquid one, the ORC correlation above its '
            'ceiling valued at the ceiling) that yields the most electricity; which plant takes superheated steam is '
            'decided once for the plant lifetime, by the electricity from all of it. The value can be '
            'given by its name in place of its number. correlation-first is the default because cycle-only does not '
            'serve a pumped liquid wellhead: its flash cycle discards the separated liquid.',
        )

        self.liquid_orc_max_temperature = self.ParameterDict[self.liquid_orc_max_temperature.Name] = floatParameter(
            'Coupled Wellbore ORC Maximum Wellhead Temperature',
            DefaultValue=245.0,
            Min=150.0,
            Max=300.0,
            UnitType=Units.TEMPERATURE,
            PreferredUnits=TemperatureUnit.CELSIUS,
            CurrentUnits=TemperatureUnit.CELSIUS,
            ToolTipText='Under the correlation-first plant policy, a sub-critical liquid wellhead up to this temperature '
            'is served by the supercritical ORC correlation (whose utilization efficiency fit peaks near 245 degC), '
            'a hotter one by the double-flash correlation. Under best-output, a hotter liquid wellhead can still take '
            'the ORC correlation, valued at this temperature (the enthalpy above it is not converted), when that '
            'yields more than the double-flash correlation.',
        )

        self.wet_double_flash_max_admission_pressure = self.ParameterDict[
            self.wet_double_flash_max_admission_pressure.Name
        ] = floatParameter(
            'Coupled Wellbore Wet Double Flash Maximum Admission Pressure',
            DefaultValue=4000.0,
            Min=100.0,
            Max=22064.0,
            UnitType=Units.PRESSURE,
            PreferredUnits=PressureUnit.KPASCAL,
            CurrentUnits=PressureUnit.KPASCAL,
            ToolTipText='Highest pressure at which the steam turbine of the wet double flash admits steam. Steam '
            'separated at a higher wellhead pressure is throttled to this pressure; the moisture that forms is '
            'separated and valued with the double-flash correlation, and the dry steam is expanded from this '
            'pressure. Saturated steam expanded from 7 to 20 MPa would leave the turbine at a steam quality of 0.78 '
            'to 0.67; from 4 MPa it leaves at 0.81, and from 1 MPa at 0.85. The limit lowers the work of the steam '
            'share by 6% at a 7 MPa wellhead and by 8% at 10 MPa. A value at or above the wellhead pressure leaves '
            'the steam unthrottled.',
        )

        self.coupled_power_cycle = self.OutputParameterDict[self.coupled_power_cycle.Name] = OutputParameter(
            Name='Wellhead Power Cycle',
            value='',
            UnitType=Units.NONE,
            ToolTipText='The coupled-wellbore power cycle\'s binary or flash selection: binary for a superheated or '
            'vapor-like supercritical wellhead stream, flash for a two-phase one, over the time steps it served; '
            'empty when every time step was served by a GEOPHIRES plant correlation',
        )

        self.coupled_plant_path_output = self.OutputParameterDict[self.coupled_plant_path_output.Name] = (
            OutputParameter(
                Name='Power Cycle Path',
                value='',
                UnitType=Units.NONE,
                ToolTipText='Plant path(s) serving the plant lifetime, most frequent first: correlation_orc, '
                'correlation_double_flash, wet_double_flash, coupled_wellbore_binary or coupled_wellbore_flash. '
                'Paths of different plant types (ORC or binary, double flash, single flash) are separate plants, and '
                'each is costed in full',
            )
        )

        self.coupled_utilization_efficiency = self.OutputParameterDict[self.coupled_utilization_efficiency.Name] = (
            OutputParameter(
                Name='Power Cycle Utilization Efficiency',
                value=[],
                UnitType=Units.PERCENT,
                PreferredUnits=PercentUnit.TENTH,
                CurrentUnits=PercentUnit.TENTH,
                ToolTipText='Electricity produced divided by the exergetic power of the wellhead stream, after the '
                'parasitic load',
            )
        )

        model.logger.info(f'Complete {str(__class__)}: {sys._getframe().f_code.co_name}')

    def __str__(self):
        return 'SurfacePlantCoupledWellbore'

    @property
    def coupled_cycle_is_flash(self) -> bool:
        """Whether the plant is costed as a flash plant (True) or a binary/ORC plant (False)"""
        return self.coupled_cost_plant_type == PlantType.SINGLE_FLASH

    def read_parameters(self, model: Model) -> None:
        model.logger.info(f'Init {str(__class__)}: {sys._getframe().f_code.co_name}')
        super().read_parameters(model)

        if self.enduse_option.value != EndUseOptions.ELECTRICITY:
            raise ValueError(
                f'{self.plant_type.Name} {self.plant_type.value.value} supports {self.enduse_option.Name} '
                f'{EndUseOptions.ELECTRICITY.int_value} ({EndUseOptions.ELECTRICITY.value}) only.'
            )

        model.logger.info(f'Complete {str(__class__)}: {sys._getframe().f_code.co_name}')

    def Calculate(self, model: Model) -> None:
        model.logger.info(f'Init {str(__class__)}: {sys._getframe().f_code.co_name}')

        # Imported here rather than at module scope: CoupledWellBores -> WellBores -> Model -> SurfacePlantCoupledWellbore
        # is a circular import at load time.
        from .CoupledWellBores import COUPLED_WELLBORE_MODEL_LABEL  # noqa: PLC0415

        wellbores = model.wellbores
        if not getattr(wellbores, 'uses_coupled_wellbore_model', False):
            raise ValueError(
                f'{self.plant_type.Name} {self.plant_type.value.value} requires {COUPLED_WELLBORE_MODEL_LABEL}, '
                'which provides the wellhead state the power cycle runs on.'
            )
        profile = wellbores.coupled_profile

        nprod = int(wellbores.nprod.value)
        flow_rate_kgs = float(wellbores.prodwellflowrate.value)
        derate = 1.0 - float(self.parasitic_load.value)

        self.TenteringPP.value = np.array(wellbores.ProducedTemperature.value, dtype=float)

        if self.plant_policy.value is CoupledWellborePlantPolicy.CYCLE_ONLY:
            self._calculate_coupled_wellbore_cycle_policy(model, profile, nprod, flow_rate_kgs, derate)
        else:
            self._calculate_wellhead_state_policy(model, profile, nprod, flow_rate_kgs, derate)

        # The coupled-wellbore cycle's binary/flash selection, for the time steps that cycle actually served.
        served_by_cycle = [path.startswith(COUPLED_WELLBORE_PATH_PREFIX) for path in self.coupled_plant_path]
        cycles = sorted({ts.cycle for ts, served in zip(profile.timesteps, served_by_cycle) if served and ts.cycle})
        self.coupled_power_cycle.value = ', '.join(cycles)

        path_counts = Counter(self.coupled_plant_path)
        paths_by_frequency = [path for path, _ in path_counts.most_common()]
        self.coupled_plant_path_output.value = ', '.join(paths_by_frequency)

        self.coupled_cost_plants = self._cost_plants()
        self.coupled_cost_plant_type = self.coupled_cost_plants[0][0]
        if len(paths_by_frequency) > 1:
            path_change = (
                f'The coupled wellbore plant path changes between {" and ".join(paths_by_frequency)} over the plant '
                'lifetime as the wellhead state changes'
            )
            if len(self.coupled_cost_plants) > 1:
                plants = ', '.join(
                    f'{plant_type.value} ({peak_MW:.1f} MW)' for plant_type, peak_MW, _ in self.coupled_cost_plants
                )
                given_plant_cost = getattr(getattr(model, 'economics', None), 'ccplantfixed', None)
                if given_plant_cost is not None and given_plant_cost.Valid:
                    model.logger.warning(
                        f'{path_change}, and it uses more than one plant type: {plants}. {given_plant_cost.Name} is '
                        'given and is taken to cover all of them.'
                    )
                else:
                    model.logger.warning(
                        f'{path_change}; every plant type it uses is costed in full, sized on the peak output of the '
                        f'time steps it serves: {plants}. One plant designed for both wellhead states would cost less '
                        'than that.'
                    )
            else:
                model.logger.warning(
                    f'{path_change}; both are costed as one {self.coupled_cost_plant_type.value} plant.'
                )

        # Heat extracted from an enthalpy balance between the wellhead stream and the injected liquid.
        h_injection_kJ_per_kg = enthalpy_water_kJ_per_kg(
            wellbores.Tinj.value, pressure=quantity(float(profile.initial.whp_MPa), 'MPa')
        )
        h_wellhead_kJ_per_kg = np.array(profile.h_wellhead_MJkg, dtype=float) * 1000.0
        self.HeatExtracted.value = nprod * flow_rate_kgs * (h_wellhead_kJ_per_kg - h_injection_kJ_per_kg) / 1e3
        self.HeatProduced.value = np.empty(0)

        self.NetElectricityProduced.value = self.ElectricityProduced.value - wellbores.PumpingPower.value
        self.FirstLawEfficiency.value = self.NetElectricityProduced.value / self.HeatExtracted.value

        (
            self.HeatkWhExtracted.value,
            self.PumpingkWh.value,
            self.TotalkWhProduced.value,
            self.NetkWhProduced.value,
            self.HeatkWhProduced.value,
        ) = SurfacePlant.annual_electricity_pumping_power(
            self,
            self.plant_lifetime.value,
            self.enduse_option.value,
            self.HeatExtracted.value,
            model.economics.timestepsperyear.value,
            self.utilization_factor.value,
            wellbores.PumpingPower.value,
            self.ElectricityProduced.value,
            self.NetElectricityProduced.value,
            self.HeatProduced.value,
        )

        self.RemainingReservoirHeatContent.value = SurfacePlant.remaining_reservoir_heat_content(
            self, model.reserv.InitialReservoirHeatContent.value, self.HeatkWhExtracted.value
        )

        self._calculate_derived_outputs(model)

        model.logger.info(
            f'coupled wellbore plant ({self.plant_policy.value.value}): path {self.coupled_plant_path_output.value}; '
            f'power cycle {self.coupled_power_cycle.value}; {self.ElectricityProduced.value[0]:.2f} MW initial plant output '
            f'after a parasitic load of {self.parasitic_load.value * 100:.0f}% on gross cycle power; utilization '
            f'efficiency {self.coupled_utilization_efficiency.value[0] * 100:.1f}%; costed as '
            f'{" + ".join(plant_type.value for plant_type, _, _ in self.coupled_cost_plants)}'
        )
        model.logger.info(f'Complete {str(__class__)}: {sys._getframe().f_code.co_name}')

    def _cost_plants(self) -> list[tuple[PlantType, float, float]]:
        """
        The conventional plant types the plant paths are costed as, most used first, each with the peak output [MW] and
        the highest wellhead temperature [degC] of the time steps it serves. Paths of one plant type are one plant.
        """
        cost_types = [PLANT_PATH_COST_TYPES[path] for path in self.coupled_plant_path]
        electricity_MW = np.asarray(self.ElectricityProduced.value, dtype=float)
        temperature_degC = np.asarray(self.TenteringPP.value, dtype=float)

        # PlantType is not hashable: count its members by name.
        plants = []
        for name, _ in Counter(cost_type.name for cost_type in cost_types).most_common():
            served = np.array([cost_type.name == name for cost_type in cost_types])
            plants.append(
                (PlantType[name], float(np.max(electricity_MW[served])), float(np.max(temperature_degC[served])))
            )
        return plants

    def _calculate_coupled_wellbore_cycle_policy(
        self, model: Model, profile, nprod: int, flow_rate_kgs: float, derate: float
    ) -> None:
        """The coupled-wellbore power cycle at every time step (the cycle-only policy)."""
        gross_power_MWe = np.array(profile.power_MWe, dtype=float)
        exergy_rate_MW = np.array(profile.exergy_rate_MW, dtype=float)
        if not np.all(np.isfinite(gross_power_MWe)) or not np.all(np.isfinite(exergy_rate_MW)):
            raise RuntimeError(
                'The power cycle analysis failed for at least one time step: the wellhead pressure may be below '
                'Coupled Wellbore Power Cycle Flash Pressure, or the wellhead stream too cold to boil the working '
                'fluid at Coupled Wellbore Power Cycle Working Fluid Pressure. Check those two pressures, the '
                'reservoir state, the operating point and the superhot-wellbore log notes.'
            )

        # Each time step's own binary or flash cycle, so that, as under the other policies, every cycle the plant
        # lifetime uses is costed (Calculate() warns when the cycle changes).
        first_cycle = profile.timesteps[0].cycle
        self.coupled_plant_path = [
            f'{COUPLED_WELLBORE_PATH_PREFIX}{ts.cycle or first_cycle}' for ts in profile.timesteps
        ]

        self.Availability.value = exergy_rate_MW / flow_rate_kgs
        self.ElectricityProduced.value = nprod * gross_power_MWe * derate
        self.coupled_utilization_efficiency.value = np.array(profile.eta_utilization, dtype=float) * derate

    def _calculate_wellhead_state_policy(
        self, model: Model, profile, nprod: int, flow_rate_kgs: float, derate: float
    ) -> None:
        """
        Per time step, the plant path that fits the phase of the wellhead stream (correlation-first), or the
        admissible path that yields the most electricity (best-output); see the module docstring.
        """
        timesteps = profile.timesteps
        n = len(timesteps)
        T_ambient = float(self.ambient_temperature.value)
        orc_max_T = float(self.liquid_orc_max_temperature.value)
        best_output = self.plant_policy.value is CoupledWellborePlantPolicy.BEST_OUTPUT

        T_wellhead_C = np.array([ts.T_wellhead_C for ts in timesteps], dtype=float)
        clamped = T_wellhead_C > LIQUID_CORRELATION_MAX_TEMPERATURE_C
        if np.any(clamped):
            model.logger.warning(
                f'coupled wellbore plant: the wellhead is hotter than {LIQUID_CORRELATION_MAX_TEMPERATURE_C:g} C at '
                f'{int(np.sum(clamped))} of {n} time steps; the double-flash correlation is evaluated at '
                f'{LIQUID_CORRELATION_MAX_TEMPERATURE_C:g} C there'
            )
        A_orc, etau_orc, _ = liquid_plant_correlation(
            np.minimum(T_wellhead_C, orc_max_T), T_ambient, PlantType.SUPER_CRITICAL_ORC
        )
        A_df, etau_df, _ = liquid_plant_correlation(
            np.minimum(T_wellhead_C, LIQUID_CORRELATION_MAX_TEMPERATURE_C), T_ambient, PlantType.DOUBLE_FLASH
        )

        evaluated_by_step = []
        reasons_by_step = []
        for i, ts in enumerate(timesteps):
            candidates = self._candidate_paths(ts, orc_max_T) if best_output else [self._plant_path(ts, orc_max_T)]
            evaluated = []
            reasons = []
            for path in candidates:
                result = self._path_electricity(
                    path, ts, nprod, flow_rate_kgs, derate, T_ambient, A_orc[i], etau_orc[i], A_df[i], etau_df[i]
                )
                if isinstance(result, str):
                    reasons.append(f'{path}: {result}')
                else:
                    evaluated.append((path, *result))
            evaluated_by_step.append(evaluated)
            reasons_by_step.append(reasons)

        if best_output:
            self._keep_one_plant_for_superheated_steam(timesteps, evaluated_by_step)

        electricity_MW = np.zeros(n)
        availability = np.zeros(n)
        paths = []
        for i, (ts, evaluated, reasons) in enumerate(zip(timesteps, evaluated_by_step, reasons_by_step)):
            if not evaluated:
                raise RuntimeError(
                    f'No plant path could serve the wellhead at t = {ts.time_yr:.2f} yr ({float(ts.whp_MPa):.2f} MPa, '
                    f'{ts.T_wellhead_C:.1f} C, {ts.wellhead_phase or "unknown phase"}): {"; ".join(reasons)}. '
                    'Check the reservoir state, the operating point and the superhot-wellbore log notes.'
                )
            path, electricity_MW[i], availability[i] = max(evaluated, key=lambda candidate: candidate[1])
            paths.append(path)

        invalid = [i for i in range(n) if not (math.isfinite(electricity_MW[i]) and electricity_MW[i] >= 0.0)]
        if invalid:
            i = invalid[0]
            raise RuntimeError(
                f'Electricity production is {electricity_MW[i]:.3f} MW at t = {timesteps[i].time_yr:.2f} yr '
                f'({paths[i]}); the plant correlation is outside its range for this wellhead state.'
            )

        self.coupled_plant_path = paths
        self.Availability.value = availability
        self.ElectricityProduced.value = electricity_MW
        safe_availability = np.where(availability > 0, availability, 1.0)
        utilization = np.where(availability > 0, electricity_MW / (nprod * flow_rate_kgs * safe_availability), 0.0)
        self.coupled_utilization_efficiency.value = utilization

    def _path_electricity(
        self,
        path: str,
        ts,
        nprod: int,
        flow_rate_kgs: float,
        derate: float,
        T_ambient: float,
        A_orc: float,
        etau_orc: float,
        A_df: float,
        etau_df: float,
    ):
        """
        Electricity [MW] and availability [MJ/kg] of one plant path at one time step, or a string saying why the
        path cannot serve that state.
        """
        whp_MPa = float(ts.whp_MPa)
        if path.startswith(COUPLED_WELLBORE_PATH_PREFIX):
            if not (math.isfinite(ts.power_MWe) and math.isfinite(ts.exergy_rate_MW)):
                return 'the coupled-wellbore power cycle analysis failed for this wellhead state'
            return nprod * float(ts.power_MWe) * derate, float(ts.exergy_rate_MW) / flow_rate_kgs
        if path == 'correlation_orc':
            return A_orc * etau_orc * nprod * flow_rate_kgs, A_orc
        if path == 'correlation_double_flash':
            return A_df * etau_df * nprod * flow_rate_kgs, A_df

        # wet double flash: the double-flash correlation on the separated liquid at the saturation temperature of the
        # wellhead pressure, plus the dry-steam turbine work of the steam fraction, admitted at no more than Coupled
        # Wellbore Wet Double Flash Maximum Admission Pressure (_throttled_steam_work_MJkg).
        # A superheated wellhead (best-output only) is valued as saturated steam at the wellhead pressure.
        # TODO: the exhaust is still wetter than the x >= 0.85 of geothermal practice: 0.81 for saturated steam admitted
        # at 4 MPa (0.78-0.67 from 7-20 MPa without the limit). See also the PLANT_PATH_COST_TYPES TODO.
        quality = float(ts.wellhead_quality)
        if ts.wellhead_phase == 'single_phase_vapor':
            quality = 1.0
        elif not math.isfinite(quality):
            # A time step interpolated between a supercritical solve, which has no quality, and a two-phase one.
            quality = self._steam_quality(whp_MPa, float(ts.h_wellhead_MJkg))
        quality = min(max(quality, 0.0), 1.0)
        T_sat_C = min(self._saturation_temperature_C(whp_MPa), LIQUID_CORRELATION_MAX_TEMPERATURE_C)
        A_sat, etau_sat, _ = liquid_plant_correlation(T_sat_C, T_ambient, PlantType.DOUBLE_FLASH)
        dry_steam_work_MJkg = float(ts.dry_steam_work_MJkg)
        if quality > 0.0 and not math.isfinite(dry_steam_work_MJkg):
            # superhot-wellbore reports this per time step, but a profile whose earlier time steps were supercritical
            # can leave it undefined here. It depends on the wellhead pressure alone, so recompute it.
            dry_steam_work_MJkg = self._dry_steam_work_MJkg(whp_MPa)
        if quality > 0.0 and not math.isfinite(dry_steam_work_MJkg):
            return (
                f'no dry-steam turbine work for a wellhead at {whp_MPa:.2f} MPa with quality {quality:.3f} (a '
                'saturated-vapor or two-phase wellhead must sit below the critical pressure and above the condenser '
                'pressure of the coupled-wellbore power cycle)'
            )
        steam_work_MJkg = dry_steam_work_MJkg * derate
        admission_MPa = float(self.wet_double_flash_max_admission_pressure.quantity().to('MPa').magnitude)
        if quality > 0.0 and whp_MPa > admission_MPa:
            steam_work_MJkg = self._throttled_steam_work_MJkg(whp_MPa, admission_MPa, T_ambient, derate)
            if not math.isfinite(steam_work_MJkg):
                return (
                    f'no dry-steam turbine work at the admission pressure of {admission_MPa:.2f} MPa '
                    f'({self.wet_double_flash_max_admission_pressure.Name}), which must lie above the condenser '
                    'pressure of the coupled-wellbore power cycle'
                )
        liquid_MW = (1.0 - quality) * float(A_sat) * float(etau_sat)
        steam_MW = quality * steam_work_MJkg if quality > 0.0 else 0.0
        exergy = float(ts.exergy_rate_MW)
        availability = exergy / flow_rate_kgs if math.isfinite(exergy) and exergy > 0 else float(A_sat)
        return nprod * flow_rate_kgs * (liquid_MW + steam_MW), availability

    @staticmethod
    def _throttled_steam_work_MJkg(whp_MPa: float, admission_MPa: float, T_ambient: float, derate: float) -> float:
        """
        Net work [MJ/kg] of saturated steam separated at the wellhead pressure and throttled to the admission pressure
        of the steam turbine, or NaN when the turbine model has no work at that pressure.

        The enthalpy of saturated steam peaks near 3 MPa, so steam throttled from a higher pressure is slightly wet at
        an admission pressure of 3 MPa or more: 4 % moisture from 10 MPa to 4 MPa, 23 % from 20 MPa. The dry share is
        expanded from the admission pressure and derated by the parasitic load. The moisture is separated and joins the
        liquid train, valued with the double-flash correlation at the saturation temperature of the admission pressure.
        At a lower admission pressure the throttled steam can be superheated (by up to 26 kJ/kg at 1 MPa); that
        superheat is not used. At a wellhead pressure equal to the admission pressure this is the unthrottled dry-steam
        work.
        """
        plant = SurfacePlantCoupledWellbore
        dry_steam_work_MJkg = plant._dry_steam_work_MJkg(admission_MPa)
        if not math.isfinite(dry_steam_work_MJkg):
            return float('nan')
        h_separated_steam_MJkg = CP.PropsSI('H', 'P', whp_MPa * 1e6, 'Q', 1, 'Water') / 1e6
        dry_share = plant._steam_quality(admission_MPa, h_separated_steam_MJkg)
        A_moisture, etau_moisture, _ = liquid_plant_correlation(
            plant._saturation_temperature_C(admission_MPa), T_ambient, PlantType.DOUBLE_FLASH
        )
        return dry_share * dry_steam_work_MJkg * derate + (1.0 - dry_share) * float(A_moisture) * float(etau_moisture)

    def _candidate_paths(self, ts, orc_max_temperature_C: float) -> list:
        """
        The plant paths admissible for the wellhead state of one time step, for the best-output policy: a liquid
        wellhead (including a dense supercritical one) can go to the ORC correlation, valued at no more than its
        ceiling temperature (a plant designed for the ceiling fed hotter brine; the enthalpy above it is not
        converted), and to the double-flash correlation; any other sub-critical wellhead (two-phase, saturated vapor or
        superheated vapor) to the wet double flash or the coupled-wellbore cycle; a vapor-like supercritical wellhead,
        which has no saturated steam to separate, only to the coupled-wellbore cycle.
        """
        phase = ts.wellhead_phase
        whp_MPa = float(ts.whp_MPa)
        cycle_path = f'{COUPLED_WELLBORE_PATH_PREFIX}{ts.cycle or "binary"}'
        # The ORC correlation is evaluated at min(wellhead temperature, ceiling) (_calculate_wellhead_state_policy), so
        # above the ceiling it offers the ceiling's output rather than dropping out: no step in output at the ceiling.
        liquid_paths = ['correlation_orc', 'correlation_double_flash']
        if not phase:
            return [cycle_path]
        if phase == 'supercritical' or whp_MPa >= WATER_CRITICAL_PRESSURE_MPA:
            return liquid_paths if self._is_dense_supercritical(whp_MPa, float(ts.h_wellhead_MJkg)) else [cycle_path]
        if phase == 'single_phase_liquid':
            return liquid_paths
        return ['wet_double_flash', cycle_path]

    def _keep_one_plant_for_superheated_steam(self, timesteps: list, evaluated_by_step: list) -> None:
        """
        Leave each superheated time step, for the best-output policy, only the plant that makes more electricity from
        all of the plant lifetime's superheated steam: the wet double flash or the coupled-wellbore cycle (see the
        module docstring). A time step that this plant cannot serve keeps the other one.

        :param evaluated_by_step: (path, electricity [MW], availability [MJ/kg]) of every admissible path that can serve
            each time step; the lists of the superheated time steps are changed in place.
        """
        superheated = [i for i, ts in enumerate(timesteps) if self._is_subcritical_superheated(ts)]
        flash_MW, cycle_MW = (
            sum(
                electricity_MW
                for i in superheated
                for path, electricity_MW, _ in evaluated_by_step[i]
                if (path == 'wet_double_flash') is flash
            )
            for flash in (True, False)
        )
        for i in superheated:
            kept = [
                candidate
                for candidate in evaluated_by_step[i]
                if (candidate[0] == 'wet_double_flash') is (flash_MW > cycle_MW)
            ]
            if kept:
                evaluated_by_step[i] = kept

    @classmethod
    def _is_subcritical_superheated(cls, ts) -> bool:
        return (
            ts.wellhead_phase == 'single_phase_vapor'
            and float(ts.whp_MPa) < WATER_CRITICAL_PRESSURE_MPA
            and cls._is_superheated(ts)
        )

    @staticmethod
    def _is_dense_supercritical(whp_MPa: float, h_wellhead_MJkg: float) -> bool:
        """
        Whether a wellhead at or above the critical pressure is dense (liquid-like: its enthalpy is below the
        coupled-wellbore cycle's own binary/flash selection boundary), so that the liquid-water plant correlations at
        the wellhead temperature describe it and the coupled-wellbore fixed-pressure flash cycle does not. A
        vapor-like supercritical wellhead is left to the coupled-wellbore cycle.
        """
        if not math.isfinite(h_wellhead_MJkg):
            return False
        try:
            from superhot_wellbore.client import is_dense_supercritical  # noqa: PLC0415  (optional dependency)

            return bool(is_dense_supercritical(whp_MPa, h_wellhead_MJkg))
        except (ImportError, AttributeError):
            return whp_MPa >= WATER_CRITICAL_PRESSURE_MPA and h_wellhead_MJkg < WATER_CRITICAL_ENTHALPY_MJ_PER_KG

    @staticmethod
    def _dry_steam_work_MJkg(whp_MPa: float) -> float:
        """
        Gross specific turbine work of saturated steam expanded from the wellhead pressure [MJ/kg], from the
        coupled-wellbore power cycle model (superhot-wellbore), or NaN when the pressure is outside its range. Used
        when a timestep carries no value of its own (see the wet double flash above).
        """
        try:
            from superhot_wellbore import power_cycle  # noqa: PLC0415  (optional dependency)

            return float(power_cycle.dry_steam_specific_work(float(whp_MPa)))
        except Exception:  # noqa: BLE001  (any failure means "no work available", handled by the caller)
            return float('nan')

    def _plant_path(self, ts, orc_max_temperature_C: float) -> str:
        """
        Plant path of one time step from its wellhead phase (correlation-first): the coupled-wellbore cycle for a
        vapor-like supercritical or superheated wellhead (or an unknown phase), the liquid correlations for a
        sub-critical liquid or a dense supercritical wellhead, the wet double flash for a two-phase or saturated-vapor
        wellhead.
        """
        phase = ts.wellhead_phase
        whp_MPa = float(ts.whp_MPa)
        cycle_path = f'{COUPLED_WELLBORE_PATH_PREFIX}{ts.cycle or "binary"}'
        liquid_path = (
            'correlation_orc' if float(ts.T_wellhead_C) <= orc_max_temperature_C else 'correlation_double_flash'
        )
        if not phase:
            return cycle_path
        if phase == 'supercritical' or whp_MPa >= WATER_CRITICAL_PRESSURE_MPA:
            return liquid_path if self._is_dense_supercritical(whp_MPa, float(ts.h_wellhead_MJkg)) else cycle_path
        if phase == 'single_phase_vapor':
            return cycle_path if self._is_superheated(ts) else 'wet_double_flash'
        if phase == 'single_phase_liquid':
            return liquid_path
        return 'wet_double_flash'

    @staticmethod
    def _is_superheated(ts) -> bool:
        """A sub-critical vapor wellhead is superheated when its enthalpy exceeds that of saturated steam at the
        wellhead pressure by SUPERHEAT_MARGIN_KJ_PER_KG."""
        whp_MPa = float(ts.whp_MPa)
        h_saturated_vapor_kJ_per_kg = CP.PropsSI('H', 'P', whp_MPa * 1e6, 'Q', 1, 'Water') / 1000.0
        return float(ts.h_wellhead_MJkg) * 1000.0 >= h_saturated_vapor_kJ_per_kg + SUPERHEAT_MARGIN_KJ_PER_KG

    @staticmethod
    def _steam_quality(pressure_MPa: float, enthalpy_MJkg: float) -> float:
        """Steam mass fraction of a sub-critical stream from its pressure and enthalpy; 0 for liquid, 1 for vapor."""
        h_liquid, h_vapor = (CP.PropsSI('H', 'P', pressure_MPa * 1e6, 'Q', q, 'Water') / 1e6 for q in (0, 1))
        return min(max((enthalpy_MJkg - h_liquid) / (h_vapor - h_liquid), 0.0), 1.0)

    @staticmethod
    def _saturation_temperature_C(pressure_MPa: float) -> float:
        return float(CP.PropsSI('T', 'P', pressure_MPa * 1e6, 'Q', 0, 'Water')) - 273.15
