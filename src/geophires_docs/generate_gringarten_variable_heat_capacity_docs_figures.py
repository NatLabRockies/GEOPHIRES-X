"""
Figures for docs/Gringarten-Variable-Heat-Capacity-Reservoir-Model.md (Reservoir Model 10): how the model relates to
Gringarten's (Reservoir Model 1), and the production temperatures that the two calculate.

Run with the GEOPHIRES development environment (takes a few seconds):

    python src/geophires_docs/generate_gringarten_variable_heat_capacity_docs_figures.py

Output goes to docs/_images/gringarten-variable-heat-capacity-*.svg.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from CoolProp.CoolProp import PropsSI
from mpmath import exp
from mpmath import invertlaplace
from mpmath import sqrt
from mpmath import tanh

# ruff: noqa: I001  # Successful module initialization is dependent on this specific import order.
import geophires_x.Model  # noqa: F401
from geophires_docs.generate_coupled_wellbore_docs_figures import _INK
from geophires_docs.generate_coupled_wellbore_docs_figures import _MUTED
from geophires_docs.generate_coupled_wellbore_docs_figures import _mpl
from geophires_docs.generate_coupled_wellbore_docs_figures import _savefig
from geophires_docs.generate_coupled_wellbore_docs_figures import _Svg
from geophires_x.MPFNumericalReservoir import get_outlet_temperatures_C

_PREFIX = 'gringarten-variable-heat-capacity-'

_MODEL_1_COLOR = '#2f6fd1'
_MODEL_10_COLOR = '#c2410c'
_ROCK = '#f3e3d3'
_ROCK_EDGE = '#c9a27e'
_HEAT = '#b45309'


# ---------------------------------------------------------------------------------------------------------------------
# Figure 1: one reservoir, one set of equations, two ways to treat the heat capacity of water
# ---------------------------------------------------------------------------------------------------------------------


def _fractures(svg: _Svg, left: float, top: float, height: float) -> None:
    """Three parallel fractures in rock: water flows up and warms, heat flows to it from the rock on both sides."""
    block, gap = 88, 16
    svg.raw(
        '<linearGradient id="water" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#3b82f6"/>'
        '<stop offset="1" stop-color="#ef7d4a"/></linearGradient>'
    )
    fractures, pitch = 3, block + gap
    width = fractures * pitch
    svg.raw(f'<rect x="{left}" y="{top}" width="{width}" height="{height}" fill="{_ROCK}"/>')
    for i in range(fractures + 1):
        svg.raw(
            f'<line x1="{left + i * pitch}" y1="{top}" x2="{left + i * pitch}" y2="{top + height}" '
            f'stroke="{_ROCK_EDGE}" stroke-width="1.2" stroke-dasharray="5 4"/>'
        )
    for i in range(fractures):
        x = left + i * pitch + block / 2
        svg.raw(f'<rect x="{x:.1f}" y="{top}" width="{gap}" height="{height}" fill="url(#water)"/>')
        center = x + gap / 2
        svg.arrow([(center, top + height + 26), (center, top + height + 3)], color='#3b82f6', width=2)
        svg.arrow([(center, top - 3), (center, top - 26)], color='#ef7d4a', width=2)
        for y in (0.2, 0.5, 0.8):
            svg.arrow([(x - 27, top + y * height), (x - 4, top + y * height)], color=_HEAT, width=1.3)
            svg.arrow([(x + gap + 27, top + y * height), (x + gap + 4, top + y * height)], color=_HEAT, width=1.3)

    svg.text(left - 10, top + height + 20, 'cold water in', 11.5, _MUTED, anchor='end')
    svg.text(left - 10, top - 12, 'hot water out', 11.5, _MUTED, anchor='end')
    svg.text(left - 10, top + height / 2 - 3, 'heat conducted', 11.5, _HEAT, anchor='end')
    svg.text(left - 10, top + height / 2 + 12, 'from the rock', 11.5, _HEAT, anchor='end')
    svg.text(left + width / 2, top + height + 46, 'no heat crosses the dashed lines', 11, _MUTED)


def relation_figure() -> Path:
    svg = _Svg(
        1000,
        650,
        "Reservoir Model 10 solves Gringarten's reservoir with a variable heat capacity",
        'Reservoir Models 1 and 10 share the parallel-fracture reservoir and the equations of Gringarten et al. '
        '(1975). Model 1 assumes a constant heat capacity of water and uses his Laplace-space solution. Model 10 takes '
        'the enthalpy of water from the steam tables and solves the same equations numerically. With a constant heat '
        'capacity, model 10 gives the result of model 1.',
    )
    svg.container(
        20,
        16,
        960,
        300,
        'Shared by both models: the reservoir and equations of Gringarten et al. (1975)',
        'geophires',
    )
    _fractures(svg, 140, 86, 160)

    ex = 560
    svg.text(ex, 82, 'Water in the fracture', 13.5, _INK, anchor='start', weight='bold')
    svg.text(ex, 104, 'G dh/dx = q', 15, _INK, anchor='start')
    svg.text(ex, 123, 'the water gains the heat that reaches it', 11.5, _MUTED, anchor='start')
    svg.text(ex, 156, 'Rock between the fractures', 13.5, _INK, anchor='start', weight='bold')
    svg.text(ex, 178, 'ρ_{r} c_{r} ∂T/∂t = k_{r} ∂^{2}T/∂y^{2}', 15, _INK, anchor='start')
    svg.text(ex, 197, 'heat is conducted to the nearest fracture', 11.5, _MUTED, anchor='start')
    svg.text(ex, 230, 'Simplifications', 13.5, _INK, anchor='start', weight='bold')
    for i, line in enumerate(
        (
            'identical fractures, evenly spaced, with equal flow',
            'rock at one temperature at the start (no gradient)',
            'no conduction along the fractures',
        )
    ):
        svg.text(ex, 250 + 17 * i, line, 12, _INK, anchor='start')

    question = svg.decision(500, 382, 330, 84, ['**Enthalpy h of the water', 'at temperature T?'])
    svg.arrow([(500, 316), question.top])

    w, h = 400, 118
    model_1 = svg.node(
        40,
        466,
        w,
        h,
        [
            '**Reservoir Model 1: Gringarten',
            "Gringarten's solution in Laplace space,",
            'which needs a constant heat capacity',
            '~converted back into time numerically',
        ],
        'new',
        size=13.5,
    )
    model_10 = svg.node(
        560,
        466,
        w,
        h,
        [
            '**Reservoir Model 10: Gringarten with',
            '**Variable Heat Capacity',
            'the same equations solved numerically',
            '~in steps along the fracture and in time',
        ],
        'plant',
        size=13.5,
    )
    svg.arrow(
        [question.left, (model_1.cx, question.cy), model_1.top],
        'h = c_{p} T\none constant heat capacity',
        label_at=(model_1.cx, 424),
        label_size=12.5,
    )
    svg.arrow(
        [question.right, (model_10.cx, question.cy), model_10.top],
        'h(T) from the steam tables\nheat capacity varies with temperature',
        label_at=(model_10.cx, 424),
        label_size=12.5,
    )
    svg.arrow(
        [model_10.bottom, (model_10.cx, 624), (model_1.cx, 624), model_1.bottom],
        dashed=True,
    )
    svg.text(500, 615, 'given a constant heat capacity: the same result', 12.5, _MUTED, italic=True)
    return svg.save('relation', _PREFIX)


# ---------------------------------------------------------------------------------------------------------------------
# Figure 2: production temperatures of the two models
# ---------------------------------------------------------------------------------------------------------------------

_SECONDS_PER_YEAR = 365.0 * 24.0 * 3600.0
_TIMES_YR = np.linspace(0, 25, 301)

_ROCK_TEMPERATURES_C = (200.0, 300.0, 400.0)
_PRESSURE_MPA = 31.0
_INJECTION_C = 63.0
_ROCK_CONDUCTIVITY = 3.05  # W/m/K
_ROCK_VOLUMETRIC_HEAT_CAPACITY = 2800.0 * 790.0  # J/m3/K

# 80 kg/s through the two faces of each of 250 square fractures
_FRACTURE_SIZE_M = 205.0
_FRACTURE_SPACING_M = 9.8255
_WATER_FLOW_KG_PER_S_PER_M = 80.0 / 250 / _FRACTURE_SIZE_M / 2


def _water(prop: str, temperature_C):
    return PropsSI(prop, 'T', np.asarray(temperature_C, dtype=float) + 273.15, 'P', _PRESSURE_MPA * 1e6, 'Water')


def _average_heat_capacity(rock_C: float) -> float:
    return float((_water('H', rock_C) - _water('H', _INJECTION_C)) / (rock_C - _INJECTION_C))


def _model_1(rock_C: float, heat_capacity: float) -> np.ndarray:
    """Equation (2) of docs/Theoretical-Basis-for-GEOPHIRES.md as in MPFReservoir, in mass flow rates."""
    ratio = (
        _WATER_FLOW_KG_PER_S_PER_M * heat_capacity * _FRACTURE_SPACING_M / 2 / (_ROCK_CONDUCTIVITY * _FRACTURE_SIZE_M)
    )
    time_factor = (
        (_WATER_FLOW_KG_PER_S_PER_M * heat_capacity / _FRACTURE_SIZE_M) ** 2
        / (_ROCK_CONDUCTIVITY * _ROCK_VOLUMETRIC_HEAT_CAPACITY)
        * _SECONDS_PER_YEAR
    )
    drops = [
        float(invertlaplace(lambda s: exp(-sqrt(s) * tanh(ratio * sqrt(s))) / s, t * time_factor, method='stehfest'))
        for t in _TIMES_YR[1:]
    ]
    return np.array([rock_C] + [rock_C - (rock_C - _INJECTION_C) * drop for drop in drops])


def _model_10(rock_C: float, heat_capacity: float | None = None) -> np.ndarray:
    return get_outlet_temperatures_C(
        times_yr=_TIMES_YR,
        rock_temperature_C=rock_C,
        injection_temperature_C=_INJECTION_C,
        pressure_kPa=_PRESSURE_MPA * 1000.0,
        water_flow_kg_per_s_per_m=_WATER_FLOW_KG_PER_S_PER_M,
        flow_length_m=_FRACTURE_SIZE_M,
        half_spacing_m=_FRACTURE_SPACING_M / 2,
        rock_conductivity_W_per_m_per_K=_ROCK_CONDUCTIVITY,
        rock_volumetric_heat_capacity_J_per_m3_per_K=_ROCK_VOLUMETRIC_HEAT_CAPACITY,
        water_heat_capacity_J_per_kg_per_K=heat_capacity,
    )


def comparison_figure() -> Path:
    plt = _mpl()
    fig, axes = plt.subplots(
        2, len(_ROCK_TEMPERATURES_C), figsize=(11, 6.9), sharex='row', sharey='row', height_ratios=(1, 1.5)
    )
    for (ax_cp, ax_t), rock_C in zip(axes.T, _ROCK_TEMPERATURES_C):
        average = _average_heat_capacity(rock_C)
        temperatures = np.linspace(_INJECTION_C, rock_C, 1000)
        ax_cp.plot(temperatures, _water('C', temperatures) / 1000, color=_MODEL_10_COLOR, lw=2)
        ax_cp.plot([_INJECTION_C, rock_C], [average / 1000] * 2, color=_MODEL_1_COLOR, lw=2)
        ax_cp.set_title(f'{rock_C:.0f} °C rock', loc='left')
        ax_cp.set_xlabel('Water temperature (°C)')

        gringarten = _model_1(rock_C, average)
        constant = _model_10(rock_C, average)
        variable = _model_10(rock_C)
        print(
            f'{rock_C:.0f} C: average heat capacity {average:.0f} J/kg/K; largest difference from Gringarten '
            f'{np.abs(constant - gringarten).max():.2f} C with a constant heat capacity, '
            f'{np.abs(variable - gringarten).max():.1f} C with that of the steam tables'
        )
        ax_t.plot(
            _TIMES_YR, gringarten, color=_MODEL_1_COLOR, lw=2, label='Model 1 (Gringarten), average heat capacity'
        )
        ax_t.plot(
            _TIMES_YR[::15],
            constant[::15],
            'o',
            ms=6.5,
            mfc='white',
            mec=_MODEL_10_COLOR,
            mew=1.5,
            clip_on=False,
            zorder=3,
            label='Model 10 given the same average heat capacity',
        )
        ax_t.plot(
            _TIMES_YR,
            variable,
            color=_MODEL_10_COLOR,
            lw=2,
            label='Model 10 with the heat capacity of the steam tables',
        )
        ax_t.set_xlabel('Time (years)')
        ax_t.set_xlim(0, 25)
        for ax in (ax_cp, ax_t):
            ax.grid(color='#e4e7eb', lw=0.6)
            ax.set_axisbelow(True)
            ax.spines[['top', 'right']].set_visible(False)

    axes[0][0].set_ylabel('Water heat capacity (kJ/kg/K)')
    axes[0][0].set_ylim(0, 22)
    axes[1][0].set_ylabel('Production temperature (°C)')
    axes[1][0].set_ylim(0, 420)
    handles, labels = axes[1][0].get_legend_handles_labels()
    fig.suptitle(
        'With a constant heat capacity, Model 10 matches Gringarten. With that of real water, they differ in hot rock.',
        x=0.01,
        ha='left',
        fontsize=12,
        fontweight='bold',
    )
    fig.legend(handles, labels, loc='upper left', bbox_to_anchor=(0.003, 0.955), ncols=3, frameon=False, fontsize=9.5)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    return _savefig(fig, 'comparison', _PREFIX)


def main() -> None:
    relation_figure()
    comparison_figure()


if __name__ == '__main__':
    main()
    sys.exit(0)
