"""A batch-private, bounded cache for the state produced by SBTReservoir.Calculate."""

import hashlib
import json
from pathlib import Path

import numpy as np

from geophires_x.OptionList import Configuration
from geophires_x.OptionList import PlantType

# Fixed-operation SBT reads these plant properties and the economics reporting grid.
# Downstream prices, financing and costs cannot change a resolved prescribed history.
PLANT_INPUTS = (
    'rho_fluid',
    'cp_fluid',
    'mu_fluid',
    'k_fluid',
    'pump_efficiency',
    'plant_lifetime',
    'plant_type',
    'enduse_option',
)
FIELDS = (
    'depth',
    'averagegradient',
    'Trock',
    'timevector',
    'Tresoutput',
    'InitialReservoirHeatContent',
    'NonLinearTime_temperature',
)


def thermal_key(model, profiles):
    from geophires_x.SBTReservoir import SBTReservoir

    if type(model.reserv) is not SBTReservoir or model.wellbores.Configuration.value not in (
        Configuration.EAVORLOOP,
        Configuration.ULOOP,
    ):
        return None
    if model.surfaceplant.plant_type.value not in (
        PlantType.INDUSTRIAL,
        PlantType.SUB_CRITICAL_ORC,
        PlantType.SUPER_CRITICAL_ORC,
    ):
        return None
    components = (model.reserv, model.wellbores, model.surfaceplant, model.economics)
    known = set().union(*(part.ParameterDict for part in components), model.outputs.ParameterDict)
    for name in model.InputParameters:
        if name not in known or any(word in name.lower() for word in ('weather', 'dispatch', 'operating mode')):
            return None
        if 'file' in name.lower() and name not in profiles:
            return None

    def encode(value):
        if isinstance(value, np.ndarray):
            return value.tolist()
        if isinstance(value, np.generic):
            return value.item()
        raise TypeError(type(value).__name__)

    entries = []
    groups = (
        (model.reserv, model.reserv.ParameterDict.values()),
        (model.wellbores, model.wellbores.ParameterDict.values()),
        (model.surfaceplant, [getattr(model.surfaceplant, field) for field in PLANT_INPUTS]),
        (model.economics, [model.economics.timestepsperyear]),
    )
    for part, parameters in groups:
        for param in parameters:
            value = profiles.get(param.Name, param.value)
            entries.append((type(part).__name__, param.Name, value, str(param.CurrentUnits), param.Provided))
    try:
        payload = json.dumps(entries, default=encode, sort_keys=True).encode()
    except TypeError:
        return None
    return hashlib.sha256(payload).hexdigest()


def calculate_cached(model, key, directory, locks, solve):
    """Claim each missing key and solve outside the slot lock."""
    if key is None or not locks:
        solve()
        return
    slot = int(key[:16], 16) % len(locks)
    path = Path(directory) / f'{slot}.npz'
    reservoir = model.reserv
    condition = locks[slot]
    claim = path.with_name(f'{key}.pending')
    with condition:
        while claim.exists():
            condition.wait()
        if path.exists():
            with np.load(path, allow_pickle=False) as saved:
                if str(saved['key']) == key:
                    for field in FIELDS:
                        value = saved[field]
                        getattr(reservoir, field).value = value.item() if value.ndim == 0 else value
                    reservoir.loop_hydraulics = saved['times'], saved['hydraulics']
                    reservoir.operating_profiles = tuple(saved[k] if saved[k].size else None for k in ('flow', 'inlet'))
                    return
        claim.touch()
    try:
        solve()
        state = {field: np.asarray(getattr(reservoir, field).value) for field in FIELDS}
        times, hydraulics = reservoir.loop_hydraulics
        flow, inlet = reservoir.operating_profiles
        state.update(
            times=times, hydraulics=hydraulics, flow=[] if flow is None else flow, inlet=[] if inlet is None else inlet
        )
        if sum(np.asarray(value).nbytes for value in state.values()) <= 8 * 1024**2:
            temporary = path.with_name(f'{key}.new.npz')
            np.savez(temporary, key=key, **state)
            with condition:
                temporary.replace(path)
    finally:
        with condition:
            claim.unlink()
            condition.notify_all()
