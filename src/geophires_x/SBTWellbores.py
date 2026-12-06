import os
import sys

import numpy as np

import geophires_x.Model as Model
from .GeoPHIRESUtils import heat_capacity_water_J_per_kg_per_K
from .Parameter import floatParameter
from .Units import AngleUnit, LengthUnit, PressureUnit, Units
from .WellBores import WellBores, calculate_total_drilling_lengths_m


class SBTWellbores(WellBores):
    """
    SBTWellbores Child class of AGSWellBores; it is the same, but has advanced SBT closed-loop functionality
    """

    def __init__(self, model: Model):
        """
        The __init__ function is the constructor for a class. It is called whenever an instance of the class is created.
        The __init__ function can take arguments, but self is always the first one. Self refers to the instance of the
        object that has already been created, and it's used to access variables that belong to that object.
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: :class:`~geophires_x.Model.Model`
        :return: Nothing, and is used to initialize the class
        """
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')

        # Initialize the superclass first to gain access to those variables
        super().__init__(model)
        sclass = str(__class__).replace("<class \'", "")
        self.MyClass = sclass.replace("\'>", "")
        self.MyPath = os.path.abspath(__file__)
        self._flow_profile = None
        self._injection_profile = None
        self.Tini = 0.0

        # Set up the Parameters that will be predefined by this class using the different types of parameter classes.
        # Setting up includes giving it a name, a default value, The Unit Type (length, volume, temperature, etc.) and
        # Unit Name of that value, sets it as required (or not), sets allowable range, the error message if that range
        # is exceeded, the ToolTip Text, and the name of teh class that created it.
        # This includes setting up temporary variables that will be available to all the class but noy read in by user,
        # or used for Output
        # This also includes all Parameters that are calculated and then published using the Printouts function.
        # If you choose to subclass this master class, you can do so before or after you create your own parameters.
        # If you do, you can also choose to call this method from you class, which will effectively add and set all
        # these parameters to your class.
        # NB: inputs we already have ("already have it") need to be set at ReadParameter time so values are set at the
        # last possible time

        # Assume CLGS has 1 lateral by default (Non-CLGS default value is 0)
        self.numnonverticalsections.value = 1
        self.numnonverticalsections.ErrMessage = (f'assume default for Number of Nonvertical Wellbore Sections '
                                                  f'({self.numnonverticalsections.value})')

        self.loop_charge_pressure = self.ParameterDict['SBT Surface Charge Pressure'] = floatParameter(
            'SBT Surface Charge Pressure', DefaultValue=10000., Min=1., Max=100000.,
            UnitType=Units.PRESSURE, PreferredUnits=PressureUnit.KPASCAL, CurrentUnits=PressureUnit.KPASCAL,
            ToolTipText='Absolute surface pressure for closed-loop water properties. Subsurface properties use '
                        'this pressure plus a reference hydrostatic column of 1000 kg/m^3.')
        self.surface_equipment_drop = self.ParameterDict['SBT Surface Equipment Pressure Drop'] = floatParameter(
            'SBT Surface Equipment Pressure Drop', DefaultValue=68.95, Min=0., Max=100000.,
            UnitType=Units.PRESSURE, PreferredUnits=PressureUnit.KPASCAL, CurrentUnits=PressureUnit.KPASCAL,
            ToolTipText='Surface circuit loss per loop at the specified Production Flow Rate per Well. '
                        'Scales with the square of the flow ratio for file-supplied flows.')

        self.vertical_section_length = self.ParameterDict[self.vertical_section_length.Name] = floatParameter(
            'Vertical Section Length',
            AllowFormulaInput=True,
            DefaultValue=2000.0,
            Min=0.01,
            Max=10000.0,
            UnitType=Units.LENGTH,
            PreferredUnits=LengthUnit.METERS,
            CurrentUnits=LengthUnit.METERS,
            ErrMessage='assume default for Vertical Section Length (2000.0 meters)',
            ToolTipText='length/depth to the bottom of the vertical wellbores'
        )
        self.vertical_wellbore_spacing = self.ParameterDict[self.vertical_wellbore_spacing.Name] = floatParameter(
            'Vertical Wellbore Spacing',
            AllowFormulaInput=True,
            DefaultValue=100.0,
            Min=0.01,
            Max=10000.0,
            UnitType=Units.LENGTH,
            PreferredUnits=LengthUnit.METERS,
            CurrentUnits=LengthUnit.METERS,
            ErrMessage='assume default for Vertical Wellbore Spacing (100.0 meters)',
            ToolTipText='Horizontal distance between vertical wellbores'
        )
        self.lateral_spacing = self.ParameterDict[self.lateral_spacing.Name] = floatParameter(
            'Lateral Spacing',
            AllowFormulaInput=True,
            DefaultValue=100.0,
            Min=0.01,
            Max=10000.0,
            UnitType=Units.LENGTH,
            PreferredUnits=LengthUnit.METERS,
            CurrentUnits=LengthUnit.METERS,
            ErrMessage='assume default for Lateral Spacing (100.0 meters)',
            ToolTipText='Horizontal distance between laterals'
        )
        self.lateral_inclination_angle = self.ParameterDict[self.lateral_inclination_angle.Name] = floatParameter(
            'Lateral Inclination Angle',
            DefaultValue=20.0,
            Min=0.0,
            Max=89.999999,
            UnitType=Units.ANGLE,
            PreferredUnits=AngleUnit.DEGREES,
            CurrentUnits=AngleUnit.DEGREES,
            ErrMessage='assume default for Lateral Inclination Angle (20.0 degrees)',
            ToolTipText='Inclination of the lateral section, where 0 degrees would mean vertical while 90 degrees is pure horizontal'
        )
        self.element_length = self.ParameterDict[self.element_length.Name] = floatParameter(
            'Discretization Length',
            AllowFormulaInput=True,
            DefaultValue=250.0,
            Min=0.01,
            Max=10000.0,
            UnitType=Units.LENGTH,
            PreferredUnits=LengthUnit.METERS,
            CurrentUnits=LengthUnit.METERS,
            ErrMessage='assume default for Discretization Length (250.0 meters)',
            ToolTipText='distance between sample point along length of model'
        )
        self.junction_depth = self.ParameterDict[self.junction_depth.Name] = floatParameter(
            'Junction Depth',
            AllowFormulaInput=True,
            DefaultValue=4000.0,
            Min=1000,
            Max=15000.0,
            UnitType=Units.LENGTH,
            PreferredUnits=LengthUnit.METERS,
            CurrentUnits=LengthUnit.METERS,
            ErrMessage='assume default for Junction Depth (4000.0 meters)',
            ToolTipText='vertical depth where the different laterals branch out (where the multilateral section starts, second deepest depth of model)'
        )
        self.lateral_endpoint_depth = self.ParameterDict[self.lateral_endpoint_depth.Name] = floatParameter(
            'Lateral Endpoint Depth',
            AllowFormulaInput=True,
            DefaultValue=7000.0,
            Min=1000,
            Max=15000.0,
            UnitType=Units.LENGTH,
            PreferredUnits=LengthUnit.METERS,
            CurrentUnits=LengthUnit.METERS,
            ErrMessage='assume default for Lateral Endpoint Depth (7000.0 meters)',
            ToolTipText='vertical depth where the lateral section ends (tip of the multilateral section, deepest depth of model)'
        )

        model.logger.info(f'complete {__class__!s}: {sys._getframe().f_code.co_name}')

    @property
    def operating_flow_rate(self):
        return self.prodwellflowrate.value if self._flow_profile is None else self._flow_profile

    @property
    def operating_injection_temperature(self):
        return self.Tinj.value if self._injection_profile is None else self._injection_profile

    def __str__(self):
        return 'SBTWellbores'

    def read_parameters(self, model: Model) -> None:
        """
        The read_parameters function reads in the parameters from a dictionary and stores them in the parameters.
        It also handles special cases that need to be handled after a value has been read in and checked.
        If you choose to subclass this master class, you can also choose to override this method (or not), and if you do
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: :class:`~geophires_x.Model.Model`
        :return: None
        """
        model.logger.info(f'Init {str(__class__)}: {sys._getframe().f_code.co_name}')
        super().read_parameters(model)  # read the default parameters
        # if we call super, we don't need to deal with setting the parameters here, just deal with the special cases
        # for the variables in this class because the call to the super.readparameters will set all the variables,
        # including the ones that are specific to this class

        if len(model.InputParameters) > 0:
            # loop through all the parameters that the user wishes to set, looking for parameters that match this object
            for item in self.ParameterDict.items():
                ParameterToModify = item[1]
                key = ParameterToModify.Name.strip()
                if key in model.InputParameters:
                    ParameterReadIn = model.InputParameters[key]
                    # just handle special cases for this class - the call to super set all the values,
                    # including the value unique to this class
        else:
            model.logger.info("No parameters read because no content provided")

        model.logger.info(f'complete {str(__class__)}: {sys._getframe().f_code.co_name}')

    def Calculate(self, model: Model) -> None:
        """
        The calculate function verifies, initializes, and extracts the values from the AGS model
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: :class:`~geophires_x.Model.Model`
        :return: None
        """
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')
        self.Tini = np.max(model.reserv.Tresoutput.value)  # initial temperature of the reservoir
        self.ProducedTemperature.value = np.array(model.reserv.Tresoutput.value)

        # Calculate the drilled lengths
        self.tot_vert_m.value = self.vertical_section_length.quantity().to('km').magnitude
        input_vert_depth_km = self.vertical_section_length.quantity().to('km').magnitude
        output_vert_depth_km = self.lateral_endpoint_depth.quantity().to('km').magnitude
        junction_depth_km = self.junction_depth.quantity().to('km').magnitude
        angle_rad = ((90.0 * np.pi) / 180) - self.lateral_inclination_angle.quantity().to('radians').magnitude

        # Use the parents class implementation of calculate_total_drilling_lengths_m
        self.total_drilled_length.value, self.tot_vert_m.value, self.tot_lateral_m.value, self.tot_to_junction_m.value = \
            calculate_total_drilling_lengths_m(self.Configuration.value,
                                               self.numnonverticalsections.value,
                                               self.Nonvertical_length.value / 1000.0,
                                               input_vert_depth_km,
                                               output_vert_depth_km,
                                               self.nprod.value,
                                               self.ninj.value,
                                               junction_depth_km,
                                               angle_rad)
        self.total_drilled_length.value = self.total_drilled_length.value / 1000.0  # convert to km

        # The reservoir advances the thermal and hydraulic state on the same native grid.
        self._flow_profile, self._injection_profile = model.reserv.operating_profiles
        times, history = model.reserv.loop_hydraulics
        for output, series in zip((self.DPInjWell, self.DPProdWell, self.NonverticalPressureDrop,
                                   self.DPBouyancy, self.DPOverall, self.PumpingPower), history.T):
            output.value = np.interp(model.reserv.timevector.value, times, series)

        # Each matched injector/producer pair is an independent copy of the modeled loop.
        self.PumpingPower.value *= self.nprod.value
        self.PumpingPowerInj.value = self.PumpingPower.value.copy()
        self.PumpingPowerProd.value = np.zeros_like(self.PumpingPower.value)
        self.DPReserv.value = np.zeros_like(self.DPOverall.value)
        model.reserv.cpwater.value = heat_capacity_water_J_per_kg_per_K(
            np.average(self.ProducedTemperature.value), model.reserv.hydrostatic_pressure())

        self._sync_output_params_from_input_params()

        model.logger.info(f'complete {str(__class__)}: {sys._getframe().f_code.co_name}')
