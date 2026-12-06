"""Hydraulics of one sealed SBT water loop, with parallel pipes between two junctions."""
from dataclasses import dataclass

import numpy as np
from scipy.optimize import root


def friction_drop_pa(flow, length, diameter, density, viscosity):
    """Signed Darcy-Weisbach drop. Inputs use SI units, including mass flow in kg/s."""
    reynolds = 4 * np.abs(flow) / (np.pi * viscosity * diameter)
    # Blend laminar and Haaland turbulent factors through the transition region.
    turbulent_re = np.maximum(reynolds, 2300)
    roughness_m = 1e-4  # Same absolute pipe roughness as WellBores.WellPressureDrop
    turbulent = (-1.8 * np.log10((roughness_m / (3.7 * diameter)) ** 1.11 + 6.9 / turbulent_re)) ** -2
    blend = np.clip((reynolds - 2300) / 1700, 0, 1)
    # Poiseuille form avoids division by zero at shut-in.
    laminar_drop = 128 * viscosity * length * flow / (np.pi * density * diameter ** 4)
    turbulent_drop = turbulent * 8 * length * flow * np.abs(flow) / (np.pi ** 2 * density * diameter ** 5)
    return (1 - blend) * laminar_drop + blend * turbulent_drop


@dataclass
class LoopBalance:
    branch_flows: np.ndarray
    injection_kpa: float
    production_kpa: float
    lateral_kpa: float
    gravity_kpa: float
    surface_kpa: float

    @property
    def total_kpa(self):
        return self.injection_kpa + self.production_kpa + self.lateral_kpa + self.gravity_kpa + self.surface_kpa

    def pumping_mw(self, mass_flow, inlet_density, efficiency):
        return max(0., self.total_kpa) * mass_flow / (1000 * inlet_density * efficiency)


def balance_loop(flow, length, dz, diameter, density, viscosity, n_inj, n_prod, n_branches, surface_kpa):
    """Solve equal signed branch pressure differences and conserve total prescribed flow."""
    if not np.isfinite(flow) or flow < 0:
        raise ValueError('SBT loop mass flow must be finite and nonnegative')
    stems = n_inj + n_prod
    gravity = density * 9.81 * dz
    stem_friction = friction_drop_pa(flow, length[:stems], diameter[:stems], density[:stems], viscosity[:stems])
    branch_geometry = [a[stems:].reshape(n_branches, -1) for a in (length, diameter, density, viscosity)]
    branch_gravity = gravity[stems:].reshape(n_branches, -1).sum(axis=1)

    def branch_friction(flows):
        return friction_drop_pa(flows[:, None], *branch_geometry).sum(axis=1)

    branch_flows = np.full(n_branches, flow / n_branches)
    if flow > 0 and n_branches > 1:
        def pressure_residual(independent_flows):
            flows = np.append(independent_flows, flow - independent_flows.sum())
            head = branch_friction(flows) + branch_gravity
            return head[:-1] - head[-1]

        if np.max(np.abs(pressure_residual(branch_flows[:-1]))) > 1e-5:
            solution = root(pressure_residual, branch_flows[:-1], tol=1e-10)
            if not np.all(np.isfinite(solution.fun)) or np.max(np.abs(solution.fun)) > 0.01:
                raise ValueError('SBT parallel lateral pressure balance failed to converge within 0.01 Pa')
            branch_flows = np.append(solution.x, flow - solution.x.sum())

    # Any flowing branch gives the same total head. Report friction and gravity
    # along the highest-flow branch, including its junction connections.
    path = np.argmax(branch_flows)
    return LoopBalance(branch_flows, stem_friction[:n_inj].sum() / 1000,
                       stem_friction[n_inj:].sum() / 1000, branch_friction(branch_flows)[path] / 1000,
                       (gravity[:stems].sum() + branch_gravity[path]) / 1000, surface_kpa)


def upstream_weights(n_inj, n_prod, n_lateral, branch_flows, flow):
    """Upwind thermal mixing at both junctions, including lateral cross-flow."""
    n_stem = n_inj + n_prod
    starts = n_stem + np.arange(len(branch_flows)) * n_lateral
    ends = starts + n_lateral - 1
    n = n_stem + len(branch_flows) * n_lateral
    weights = np.eye(n, k=-1)
    forward = branch_flows >= 0
    # When the loop is shut in all velocities vanish.
    if flow == 0:
        return weights
    total_forward = branch_flows[forward].sum()
    downstream_mix = np.zeros(n)
    downstream_mix[ends[forward]] = branch_flows[forward] / total_forward
    upstream_mix = np.zeros(n)
    upstream_mix[n_inj - 1] = flow / total_forward
    upstream_mix[starts[~forward]] = -branch_flows[~forward] / total_forward
    weights[n_inj] = downstream_mix
    weights[starts[forward]] = upstream_mix
    for start, end in zip(starts[~forward], ends[~forward]):
        rows = np.arange(start, end)
        weights[rows, rows - 1] = 0
        weights[rows, rows + 1] = 1
        weights[end] = downstream_mix
    return weights
