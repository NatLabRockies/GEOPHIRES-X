import dataclasses

from geophires_x.GeoPHIRESUtils import UpgradeSymbologyOfUnits


@dataclasses.dataclass
class OutputTableItem:
    parameter: str = ''
    value: str = ''
    units: str = ''

    def __init__(self, parameter: str, value: str = '', units: str = ''):
        self.parameter = parameter
        self.value = value
        self.units = units
        if self.units:
            self.units = UpgradeSymbologyOfUnits(self.units)


def heat_allocation_profile(model, annual):
    """Return the five combined-plant report columns in MW or GWh per year."""
    plant = model.surfaceplant
    if annual:
        unit = "GWh/year"
        extracted = plant.HeatkWhExtracted.quantity().to("GWh/year").magnitude
        driving = extracted * plant.chiller_allocation.quantity().to("percent").magnitude / 100.
        series = [extracted, extracted - driving, driving, plant.HeatkWhProduced.quantity().to("GWh").magnitude,
                  plant.cooling_kWh_Produced.quantity().to("GWh/year").magnitude]
    else:
        unit = "MW"
        series = [p.quantity().to(unit).magnitude[::model.economics.timestepsperyear.value][:plant.plant_lifetime.value]
                  for p in (plant.HeatExtracted, plant.direct_heat_input, plant.chiller_heat_input,
                            plant.HeatProduced, plant.cooling_produced)]

    headers = [("GEOTHERMAL", "EXTRACTED"), ("DIRECT HEAT", "ALLOCATED"), ("CHILLER", "DRIVING HEAT"),
               ("USEFUL", "HEATING"), ("USEFUL", "COOLING")]
    return unit, dict(zip(headers, series))
