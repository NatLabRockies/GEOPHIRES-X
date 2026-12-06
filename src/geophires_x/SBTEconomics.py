import math
import os
import sys

import geophires_x.Model as Model
from .Economics import Economics, calculate_cost_of_one_vertical_well, CalculateFinancialPerformance, CalculateLCOELCOHLCOC
from .OptionList import Configuration, WellDrillingCostCorrelation, PlantType
from .Units import LengthUnit


def calculate_cost_of_lateral_section(model: Model, length_m: float, well_correlation: int,
                                      lateral_drilling_cost_per_m: float,
                                      num_lateral_sections: int,
                                      fixed_well_cost_name: str, NonverticalsCased: bool,
                                      well_cost_adjustment_factor: float) -> float:
    """
    calculate_cost_of_lateral_section calculates the cost of the lateral section of the well.
    Assume that the cost per meter for drilling of the lateral section is the same as the vertical section,
    except the casing cost is half, if it is uncased.
    :param model: The model object
    :type model: :class:`~geophires
    :param length_m: The depth of the well in meters
    :type length_m: float
    :param well_correlation: The well cost correlation
    :type well_correlation: int
    :param lateral_drilling_cost_per_m: The lateral drilling cost per meter in $/m
    :type lateral_drilling_cost_per_m: float
    :param num_lateral_sections: The number of lateral sections
    :type num_lateral_sections: int
    :param fixed_well_cost_name: The fixed well cost name
    :type fixed_well_cost_name: str
    :param NonverticalsCased: Are the laterals cased?
    :type NonverticalsCased: bool
    :param well_cost_adjustment_factor: The well cost adjustment factor
    :type well_cost_adjustment_factor: float
    :return: cost_of_one_well: The cost of the lateral section in MUSD
    :rtype: float
    """

    # if we are drilling a vertical well, the lateral cost is 0
    if model.wellbores.Configuration.value == Configuration.VERTICAL:
        return 0.0

    # Check if  well length is out of standard bounds for cost correlation
    length_per_section_m = length_m / num_lateral_sections
    correlations_min_valid_length_m = 500.
    correlations_max_valid_length_m = 8000.
    cost_of_lateral_section = 0.0
    cost_per_section = 0.0
    if length_per_section_m < correlations_min_valid_length_m and not well_correlation is WellDrillingCostCorrelation.SIMPLE:
        well_correlation = WellDrillingCostCorrelation.SIMPLE
        model.logger.warning(
            f'Invalid cost correlation specified ({well_correlation}) for per lateral section drilling length '
            f'<{correlations_min_valid_length_m}m ({length_per_section_m}m). '
            f'Falling back to simple user-specified cost '
            f'({lateral_drilling_cost_per_m} per meter)'
        )

    if length_per_section_m > correlations_max_valid_length_m and not well_correlation is WellDrillingCostCorrelation.SIMPLE:
        model.logger.warning(
            f'{well_correlation} may be invalid for per lateral section rilling length '
            f'>{correlations_max_valid_length_m}m ({length_per_section_m}m). '
            f'Consider using {WellDrillingCostCorrelation.SIMPLE} (per-meter cost) or '
            f'{fixed_well_cost_name} (fixed cost per well) instead.'
        )

    casing_factor = 1.0
    if not NonverticalsCased:
        # assume that casing & cementing costs 50% of drilling costs
        casing_factor = 0.5
    if model.economics.Nonvertical_drilling_cost_per_m.Provided or well_correlation is WellDrillingCostCorrelation.SIMPLE:
        cost_of_lateral_section = casing_factor * ((num_lateral_sections * lateral_drilling_cost_per_m * length_per_section_m)) * 1E-6
    else:
        cost_per_section = well_correlation.calculate_cost_MUSD(length_per_section_m)
        cost_of_lateral_section = casing_factor * num_lateral_sections * cost_per_section

    # account for adjustment factor
    cost_of_lateral_section = well_cost_adjustment_factor * cost_of_lateral_section
    return cost_of_lateral_section


class SBTEconomics(Economics):
    """
    SBTEconomics Child class of Economics; it is the same, but has advanced SBT closed-loop functionality
    """

    def __init__(self, model: Model):
        """
        The __init__ function is the constructor for a class.  It is called whenever an instance of the class is created.
        The __init__ function can take arguments, but self is always the first one. Self refers to the instance of the
        object that has already been created, and it's used to access variables that belong to that object
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: Model
        :return: Nothing, and is used to initialize the class
        """
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')

        # Initialize the superclass first to gain access to those variables
        super().__init__(model)
        sclass = str(__class__).replace("<class \'", "")
        self.MyClass = sclass.replace("\'>", "")
        self.MyPath = os.path.abspath(__file__)

        model.logger.info(f'complete {__class__!s}: {sys._getframe().f_code.co_name}')

    def __str__(self):
        return 'SBTEconomics'

    def read_parameters(self, model: Model) -> None:
        """
        The read_parameters function reads in the parameters from a dictionary and stores them in the parameters.
        It also handles special cases that need to be handled after a value has been read in and checked.
        If you choose to subclass this master class, you can also choose to override this method (or not), and if you do
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: :class:`~geophires_x.Model.Model`
        :return: None
        """
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')
        super().read_parameters(model)  # read the default parameters
        # if we call super, we don't need to deal with setting the parameters here,
        # just deal with the special cases for the variables in this class
        # because the call to the super.readparameters will set all the variables,
        # including the ones that are specific to this class

        model.logger.info(f'complete {__class__!s}: {sys._getframe().f_code.co_name}')

    def Calculate(self, model: Model) -> None:
        """
        The Calculate function is where all the calculations are done.
        This function can be called multiple times, and will only recalculate what has changed each time it is called.
        This is where all the calculations are made using all the values that have been set.
        If you subclass this class, you can choose to run these calculations before (or after) your calculations,
        but that assumes you have set all the values that are required for these calculations
        If you choose to subclass this master class, you can also choose to override this method (or not),
        and if you do, do it before or after you call you own version of this method.  If you do,
        you can also choose to call this method from you class, which can effectively run the calculations
        of the superclass, making all thr values available to your methods. but you had
        better have set all the parameters!
        :param model: The container class of the application, giving access to everything else, including the logger
        :type model: :class:`~geophires_x.Model.Model`
        :return: Nothing, but it does make calculations and set values in the model
        """
        model.logger.info(f'Init {__class__!s}: {sys._getframe().f_code.co_name}')

        #if hasattr(model.wellbores, 'numnonverticalsections') and model.wellbores.numnonverticalsections.Provided:
            #self.cost_lateral_section.value = 0.0

        # capital costs
        # well costs (using GeoVision drilling correlations). These are calculated whether totalcapcostvalid = 1
        # start with the cost of one well
        # C1well is well drilling and completion cost in M$/well
        if self.per_production_well_cost.Valid:
            self.cost_one_production_well.value = self.per_production_well_cost.value
            if not self.per_injection_well_cost.Provided:
                self.cost_one_injection_well.value = self.per_production_well_cost.value
            else:
                self.cost_one_injection_well.value = self.per_injection_well_cost.value
            self.Cwell.value = ((self.cost_one_production_well.value * model.wellbores.nprod.value) +
                                (self.cost_one_injection_well.value * model.wellbores.ninj.value))
        else:
            # calculate the cost of one vertical production well
            self.cost_one_production_well.value = (
                self._wellfield_indirect_cost_factor
                * calculate_cost_of_one_vertical_well(model,
                                                      model.wellbores.vertical_section_length.value,
                                                      self.wellcorrelation.value,
                                                      self.Vertical_drilling_cost_per_m.value,
                                                      self.per_production_well_cost.Name,
                                                      self.production_well_cost_adjustment_factor.value)
            )

            # If there is no injector well, then we assume we are doing a coaxial closed-loop.
            if model.wellbores.ninj.value == 0:
                self.cost_one_injection_well.value = 0.0
            else:
                # Now calculate the cost of one vertical injection well
                # assume the cost of the injector and producer is the same
                self.cost_one_injection_well.value = self.cost_one_production_well.value

            if hasattr(model.wellbores, 'numnonverticalsections') and model.wellbores.numnonverticalsections.Provided:
                # now calculate the costs if we have a lateral section
                self.cost_lateral_section.value = (
                    self._wellfield_indirect_cost_factor
                    * calculate_cost_of_lateral_section(model,
                                                        model.wellbores.tot_lateral_m.value,
                                                        self.wellcorrelation.value,
                                                        self.Nonvertical_drilling_cost_per_m.value,
                                                        model.wellbores.numnonverticalsections.value,
                                                        self.per_injection_well_cost.Name,
                                                        model.wellbores.NonverticalsCased.value,
                                                        self.production_well_cost_adjustment_factor.value)
                )

                # If it is an EavorLoop, we need to calculate the cost of the section of the well from
                # the bottom of the vertical to the junction with the laterals.
                # This section is not vertical, but it is cased, so we will estimate the cost
                # of this section as if it were a vertical section.
                if model.wellbores.Configuration.value == Configuration.EAVORLOOP:
                    self.cost_to_junction_section.value = (
                        self._wellfield_indirect_cost_factor
                        * calculate_cost_of_one_vertical_well(model,
                                                              model.wellbores.tot_to_junction_m.value,
                                                              self.wellcorrelation.value,
                                                              self.Vertical_drilling_cost_per_m.value,
                                                              self.per_injection_well_cost.Name,
                                                              self.injection_well_cost_adjustment_factor.value)
                    )
            else:
                self.cost_lateral_section.value = 0.0
                self.cost_to_junction_section.value = 0.0

            # cost of the well field
            self.Cwell.value = ((self.cost_one_production_well.value * model.wellbores.nprod.value) +
                                (self.cost_one_injection_well.value * model.wellbores.ninj.value) +
                                self.cost_lateral_section.value + self.cost_to_junction_section.value)

        self.Cstim.value = self.calculate_stimulation_costs(model).to(self.Cstim.CurrentUnits).magnitude
        self.calculate_field_gathering_costs(model)
        self.calculate_plant_costs(model)

        if not self.totalcapcost.Valid:
            # exploration costs (same as in Geophires v1.2) (M$)
            if self.ccexplfixed.Valid:
                self.Cexpl.value = self.ccexplfixed.value
            else:
                self.Cexpl.value = 1.15 * self.ccexpladjfactor.value * self._indirect_cost_factor * (
                    1. + self.cost_one_production_well.value * 0.6)  # 1.15 for 15% contingency

            # Surface Piping Length Costs (M$) #assumed $750k/km
            self.Cpiping.value = 750 / 1000 * model.surfaceplant.piping_length.value

            # district heating network costs
            if model.surfaceplant.plant_type.value == PlantType.DISTRICT_HEATING:  # district heat
                if self.dhtotaldistrictnetworkcost.Provided:
                    self.dhdistrictcost.value = self.dhtotaldistrictnetworkcost.value
                elif self.dhpipinglength.Provided:
                    self.dhdistrictcost.value = self.dhpipinglength.value * self.dhpipingcostrate.value / 1000  # M$
                elif self.dhroadlength.Provided:  # check if road length is provided to calculate cost
                    self.dhdistrictcost.value = self.dhroadlength.value * 0.75 * self.dhpipingcostrate.value / 1000  # M$ (assuming 75% of road length is used for district network piping)
                else:  # calculate district network cost based on population density
                    if self.dhlandarea.Provided == False:
                        model.logger.warning("District heating network cost calculated based on default district area")
                    if self.dhpopulation.Provided:
                        self.populationdensity.value = self.dhpopulation.value / self.dhlandarea.value
                    elif model.surfaceplant.dh_number_of_housing_units.Provided:
                        self.populationdensity.value = model.surfaceplant.dh_number_of_housing_units.value * 2.6 / self.dhlandarea.value  # estimate population based on 2.6 number of people per household
                    else:
                        model.logger.warning(
                            "District heating network cost calculated based on default number of people in district")
                        self.populationdensity.value = self.dhpopulation.value / self.dhlandarea.value

                    if self.populationdensity.value > 1000:
                        self.dhpipinglength.value = 7.5 * self.dhlandarea.value  # using constant 7.5km of pipe per km^2 when population density is >1500
                    else:
                        self.dhpipinglength.value = max(
                            self.populationdensity.value / 1000 * 7.5 * self.dhlandarea.value,
                            self.dhlandarea.value)  # scale the piping length based on population density, but with a minimum of 1 km of piping per km^2 of area
                    self.dhdistrictcost.value = self.dhpipingcostrate.value * self.dhpipinglength.value / 1000

            else:
                self.dhdistrictcost.value = 0

            self.CCap.value = self.Cexpl.value + self.Cwell.value + self.Cstim.value + self.Cgath.value + self.Cplant.value + self.Cpiping.value + self.dhdistrictcost.value
        else:
            self.CCap.value = self.totalcapcost.value

        # update the capitol costs, assuming the entire ITC is used to reduce the capitol costs
        if self.RITC.Provided:
            self.RITCValue.value = self.RITC.value * self.CCap.value
            self.CCap.value = self.CCap.value - self.RITCValue.value

        # Add in the FlatLicenseEtc, OtherIncentives, & TotalGrant
        self.CCap.value = self.CCap.value + self.FlatLicenseEtc.value - self.OtherIncentives.value - self.TotalGrant.value

        self.calculate_operating_and_maintenance_costs(model)

        # The Reservoir depth measure was arbitrarily changed to meters despite being defined in the docs as kilometers.
        # For display consistency sake, we need to convert it back
        if model.reserv.depth.value > 500:
            model.reserv.depth.value = model.reserv.depth.value / 1000.0
            model.reserv.depth.CurrentUnits = LengthUnit.KILOMETERS

        self.build_price_models(model)
        self.calculate_additional_economics(model)
        self.calculate_cashflow(model)
        self.apply_cashflow_royalties(model)

        # Calculate more financial values using numpy financials
        self.ProjectNPV.value, self.ProjectIRR.value, self.ProjectVIR.value, self.ProjectMOIC.value = \
            CalculateFinancialPerformance(model.surfaceplant.plant_lifetime.value, self.FixedInternalRate.value,
                                                    self.TotalRevenue.value, self.TotalCummRevenue.value, self.CCap.value,
                                                    self.Coam.value)

        # Calculate the project payback period
        self.ProjectPaybackPeriod.value = 0.0   # start by assuming the project never pays back
        for i in range(0, len(self.TotalCummRevenue.value), 1):
                # find out when the cumm cashflow goes from negative to positive
                if self.TotalCummRevenue.value[i] > 0 >= self.TotalCummRevenue.value[i - 1]:
                    # we just crossed the threshold into positive project cummcashflow, so we can calculate payback period
                    dFullDiff = self.TotalCummRevenue.value[i] + math.fabs(self.TotalCummRevenue.value[(i - 1)])
                    dPerc = math.fabs(self.TotalCummRevenue.value[(i - 1)]) / dFullDiff
                    self.ProjectPaybackPeriod.value = i + dPerc


        # Calculate LCOE/LCOH
        self.LCOE.value, self.LCOH.value, self.LCOC.value = CalculateLCOELCOHLCOC(self, model)

        self._calculate_derived_outputs(model)
        model.logger.info(f'complete {__class__!s}: {sys._getframe().f_code.co_name}')
