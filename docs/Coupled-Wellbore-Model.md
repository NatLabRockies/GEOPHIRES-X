# Coupled Wellbore Model (beta)

_Production Wellbore Model 2 (Coupled Wellbore) and Power Plant Type 10 (Coupled Wellbore Power Cycle)_

> **Status: beta.** The model and its results may change between GEOPHIRES releases while subject-matter experts review
> it. This page is a draft for that review. It documents the model as implemented, including its idealizations and the
> issues found while documenting it. Section 8 lists the questions we would most like reviewers to answer. The first two
> parts of the [Reviewer guide](#reviewer-guide) say how to respond.

GEOPHIRES normally treats a production well in three separate steps:

- a productivity index turns the flow rate into a reservoir drawdown;
- Ramey's model, or a fixed temperature drop, gives the heat lost up the well;
- the surface plant correlations turn the produced _temperature_ of liquid water into electricity.

These steps are adequate for pumped, liquid-dominated wells. They do not describe a well that flashes, flows on its
own, or delivers superheated or supercritical fluid to the surface. That is the regime of superhot rock (SHR)
reservoirs above the critical temperature of water (374 °C), and also of many conventional wells hotter than about
250 °C.

The coupled wellbore model replaces the three steps with one steady-state simulation of the well, from the
far-field reservoir to the wellhead. The simulation is done by the
[superhot-wellbore](https://github.com/softwareengineerprogrammer/superhot-wellbore) package (Scott, 2026). It
couples:

- radial Darcy inflow;
- isenthalpic entry into the well;
- a bottom-to-surface thermohydraulic march with flashing and heat loss;
- a downhole pump when the well cannot flow on its own.

It returns the wellhead pressure, temperature, specific enthalpy and phase.

A companion surface plant, Power Plant Type 10, turns that wellhead state into electricity, either with a power cycle
analysis of the actual wellhead enthalpy and pressure or with GEOPHIRES's own correlations chosen by wellhead phase.

The model pairs with any GEOPHIRES thermal reservoir model. The reservoir model provides the far-field temperature
history; the coupled model provides everything between the far field and the wellhead.

## Reviewer guide

**How to respond.** Comment on the pull request or send notes, citing the question IDs in section 8 (R1–R14) and the
known-issue IDs in section 7 (K1–K26). Each question states what the model assumes now and what we would change
depending on the answer.

**Where to focus by expertise:**

| Expertise                       | Sections      | Questions   |
|---------------------------------|---------------|-------------|
| Reservoir engineering, well testing | 2.1, 3.2, 3.4 | R1, R2, R3 |
| Wellbore two-phase flow         | 2.2           | R4, R5, R6  |
| Artificial lift                 | 2.3           | R7          |
| Geothermal power plants         | 2.4, 4        | R8–R11      |
| Techno-economic modeling        | 3.4, 3.5, 4   | R12–R14     |

**What has been checked.** Every equation, default value and decision rule on this page was taken from the source
code of GEOPHIRES (`CoupledWellBores.py`, `SurfacePlantCoupledWellbore.py`) and superhot-wellbore (`reservoir.py`,
`wellbore_physics.py`, `power_cycle.py` and `client/`). Where the code differs from its own documentation or from the
literature it cites, the difference is listed in section 7. The findings marked _verified_ there were reproduced
numerically.

**Try it.** Three examples cover the main regimes:

- `tests/examples/example_SHR-4.txt`: a self-flowing superhot well that delivers slightly superheated steam;
- `tests/examples/example_SHR-5.txt`: a self-flowing well whose wellhead pressure stays near the critical pressure;
- `tests/examples/example_SHR-6.txt`: a 200 °C well that must be pumped.

Section 5 summarizes them.

## 1 Overview

![Coupled wellbore model in the GEOPHIRES calculation chain](_images/coupled-wellbore-model-chain.svg)

_Figure 1. Where the coupled model sits in a GEOPHIRES run. `CoupledWellBores` translates GEOPHIRES parameters into
a superhot-wellbore request, solves the production history, and writes the results back into the standard wellbore
outputs that the surface plant and economics read._

### Enabling the model

```
Production Wellbore Model, 2                -- Coupled Wellbore
Power Plant Type, 10                        -- Coupled Wellbore Power Cycle (optional; see section 4)
Production Wellhead Pressure, 10 MPa        -- or: Production Flow Rate per Well, 60
```

The model requires the superhot-wellbore package. GEOPHIRES does not install it by default: it is the
`coupled-wellbore` extra of the GEOPHIRES installation. In an editable installation, run this in the GEOPHIRES
directory:

```
pip install -e ".[coupled-wellbore]"
```

To install the package on its own:

```
pip install git+https://github.com/softwareengineerprogrammer/superhot-wellbore.git@v1.3.0
```

### What changes compared with the standard wellbore model

| Quantity | Standard GEOPHIRES | Coupled wellbore model |
|---|---|---|
| Reservoir drawdown | `ΔP = ṁ / PI` (Productivity Index) | radial Darcy flow with transmissivity `k·b`, fluid properties taken along the path of the fluid to the well (2.1) |
| Flow rate per well | input | input, or solved for a target wellhead pressure at the start of production (3.4) |
| Wellbore heat loss | Ramey's transient model, or a fixed temperature drop | steady conduction with a constant coefficient `U` to a static geotherm (2.2) |
| Wellbore pressure and phase | not modeled; liquid assumed | pressure–enthalpy march with flashing, superheated and supercritical states (2.2) |
| Production pumping | productivity-index pump model: the pump is set deep enough to keep the produced fluid liquid | pump only where the well cannot self-flow; its depth comes from the liquid column in the well (2.3) |
| Wellhead state | temperature | pressure, temperature, specific enthalpy, phase, steam quality |
| Power plant | correlations in temperature for liquid water | Power Plant Type 10: a cycle analysis in (P, h), or correlations chosen by wellhead phase (4) |
| Heat taken from the rock | one heat capacity of liquid water, at a temperature between injection and rock | the water's enthalpy gain from injection to rock temperature, as in the well and the plant (3.2) |
| Injection wells, economics | unchanged | unchanged |

## 2 Physical model

The equations in this section are those of superhot-wellbore (Scott, 2026). They are solved for one production well
at one far-field reservoir state, i.e. as a steady state. Section 3 describes how GEOPHIRES strings these steady
states along the plant lifetime.

![Coupled wellbore model: geometry and governing equations](_images/coupled-wellbore-well-schematic.svg)

_Figure 2. Geometry and governing equations. All quantities are per production well. `ṁ` is the mass flow rate and
`z` is positive upward._

### 2.1 Reservoir inflow

**Drawdown.** Steady-state radial Darcy flow from a constant-pressure boundary at the drainage radius `r_e` to the
wellbore radius `r_w`:

```
ΔP_res = μ · ṁ · [ln(r_e / r_w) + S] / (2π · ρ · k·b)          P_bh = P_res − ΔP_res
```

- `k·b` is the feedzone transmissivity (permeability–thickness product).
- `r_w` is half the casing inner diameter (Production Well Diameter).
- `r_e` is derived from the reservoir volume (3.2).
- `S` is the skin factor (Coupled Wellbore Skin Factor, 0 by default): positive for a damaged zone around the well,
  negative for a stimulated one (van Everdingen, 1953). It also stands in for a fractured well: a vertical fracture of
  half-length `x_f` with infinite conductivity behaves as a wellbore of radius `x_f / 2`, which is
  `S = ln(2 r_w / x_f)` (Prats, 1961), about −5.5 for a 50 m half-length and a 0.1 m wellbore radius.
  `ln(r_e / r_w) + S` must be positive.

**Fluid properties.** The drawdown formula holds for constant `μ` and `ρ`. Steam-like and supercritical fluid expands
as its pressure falls toward the well, so both change along the way. Coupled Wellbore Inflow Property Model sets how
the inflow accounts for that:

| Value | `ρ` and `μ` are taken | |
|---|---|---|
| 1 `pseudo-pressure` (default) | along the flow path, at constant enthalpy | the path of the isenthalpic entry below |
| 2 `pseudo-pressure-isothermal` | along the flow path, at the far-field temperature | the rock reheats the fluid as it expands |
| 3 `upstream` | at one state: the far-field pressure and the feedzone temperature | the model of Scott (2026) |

_Pseudo-pressure (1 and 2)._ Steady radial Darcy flow of a fluid whose properties vary with pressure obeys the mass
form of the real-gas pseudo-pressure relation of gas-well analysis (Al-Hussainy et al., 1966):

```
ṁ · [ln(r_e / r_w) + S] / (2π · k·b) = ∫ (ρ/μ) dP,  from P_bh to P_res
```

`ρ/μ` comes from CoolProp along the path, in pressure steps of at most 0.05 MPa down to 0.1 MPa, and `P_bh` is the
pressure at which the integral equals the left-hand side. No iteration is needed. If the integral down to 0.1 MPa is
still too small, the flow is beyond the inflow capacity and the state fails. With constant properties the integral is
`(ρ/μ) · ΔP_res`, which is the drawdown formula.

_Upstream (3)._ `μ` and `ρ` come from CoolProp at the far-field pressure `P_res` and a temperature that is iterated:

1. Start from the reservoir temperature.
2. After each pass, set the temperature to the feedzone temperature.
3. Stop when successive temperatures differ by less than 1 °C.

A pass uses properties at a temperature the iteration has not yet cooled to. At high flow, where the uncooled `ρ/μ` is
much lower than at the feedzone, a pass can overshoot to `P_bh` ≤ 0, and the passes can oscillate between a hot,
low-pressure state and a cool, high-pressure one. When a pass overshoots, or three passes have not converged, the state
the passes converge to is found directly: the root of `P_res − ΔP_res(T_fz(P_bh)) − P_bh` between 0.5 MPa and `P_res`.
If there is none, the flow is beyond the inflow capacity and the state fails. When the passes converge, their state is
used as is. See K4.

The properties are then those of a mixed state, (far-field pressure, feedzone temperature). The package documents that
this underpredicts the drawdown by about 10–15 % at 4 MPa drawdown and 30–40 % at 8 MPa under IDDP-1 conditions. It
keeps this choice because the resulting calibrated transmissivities agree better with independent estimates
(Scott, 2026).

_The three compared._ They agree where `ρ/μ` hardly changes between the far field and the well, as in the liquid water
of SHR-6. In SHR-4 they do not. The states below are those of each model's solved well:

| State | Pressure, temperature | `ρ` (kg/m³) | `ρ/μ` relative to the far field |
|---|---|---|---|
| far field | 30 MPa, 450 °C | 148 | 1.00 |
| at the well, isenthalpic path (1) | 14.9 MPa, 368 °C | 75 | 0.66 |
| at the well, isothermal path (2) | 14.0 MPa, 450 °C | 50 | 0.38 |
| upstream state (3) | 30 MPa, 392 °C | 453 | 1.78 |

The upstream state pairs the pressure at the far-field end of the path with the temperature at the well end, so it is
denser and more mobile than any state the fluid passes through. Its enthalpy is 1983 kJ/kg; the fluid carries
2821 kJ/kg. For SHR-4's 10 MPa wellhead pressure the three models give 44.8, 37.7 and 71.4 kg/s per well. The
isenthalpic integral down to 0.1 MPa allows 64 kg/s, so the upstream flow rate is more than this transmissivity
delivers at any drawdown along that path.

GEOPHIRES defaults to value 1, because the model already takes the fluid to the well at constant enthalpy. Value 2 is
the other limit, in which the rock holds the fluid at the far-field temperature. See R1 and K4.

**Entry into the well** is isenthalpic in all three models. The specific enthalpy of the far-field state,
`h = h(P_res, T_res)`, is carried to the flowing bottom-hole pressure, so the feedzone state is (`P_bh`, `h`).
Expansion cools steam-like and supercritical fluid strongly, and can flash it at the sandface. Compressed liquid warms
slightly (the Joule–Thomson effect): in example SHR-6 the feedzone is 200.9 °C for a 199.9 °C reservoir. The state
fails if `P_bh` < 0.5 MPa.

**Idealizations:**

- steady state, with no transient or pseudo-steady-state term;
- no non-Darcy (turbulent) term, and no skin unless Coupled Wellbore Skin Factor is given;
- single-phase flow in the reservoir;
- no hydrostatic correction between the reservoir pressure datum and the feedzone.

The package calls the result "an idealized upper bound" on deliverability.

### 2.2 Wellbore flow

A one-dimensional, vertical, constant-diameter pipe, marched from the feedzone to the surface.

**Mass.** `ṁ` is constant along the well, and `v = ṁ / (ρ A)` with `A = π D² / 4`.

**Momentum:**

```
dP/dz = −ρ_m g − f ρ_m v² / (2D) − ρ_m v dv/dz
```

- The last term is the convective acceleration: the pressure it takes to accelerate fluid that expands on its way up.
  With `v = ṁ / (ρ A)` it is `ρ v dv/dz = −(ṁ/A)² ρ⁻² dρ/dz`, evaluated with the density gradient that the energy
  equation uses for its kinetic-energy term.
- Scott (2026) omits the term, following Nathenson (1974), and so does superhot-wellbore by default. GEOPHIRES includes
  it unless Coupled Wellbore Convective Acceleration is False, as the review recommends (R4).
- The term is small for a dense, slow column and grows with velocity. It lowers SHR-4's initial wellhead pressure of
  10.1 MPa by 8 kPa. For steam that reaches the surface at 2.3 MPa and 100 m/s it is 74 kPa (3.1 %), and for a
  flashing liquid column at 90 kg/s it is 153 kPa (7.0 %). Tonkin et al. (2021, section 7.1) report a wellhead
  pressure 35–40 % too high without it in an aggressively flashing test case. See K5.
- `f` is the Darcy friction factor from the Swamee–Jain explicit approximation of Colebrook. It is evaluated with the
  mixture density and viscosity, with casing roughness 0.046 mm by default. There is no two-phase multiplier.

**Energy:**

```
dh/dz = −g + (ṁ/A)² ρ⁻³ dρ/dz − U (T − T_rock(z)) / ṁ
```

- The kinetic-energy term is always included, with or without the acceleration term in the momentum equation.
- Friction does not appear because the equation is written in total enthalpy.
- `U` is a heat loss coefficient per metre of well (W/m/K), constant in depth and in time. The default is 2.5 W/m/K,
  from Albertsson et al. (2003) for a 9⅝ in well in basalt after one year of production.
- There is no time-dependent conduction term like Ramey's: heat loss does not diminish as the formation around the
  well warms up. See K6 and R5.

**Formation temperature.** `T_rock(z)` is piecewise linear through the GEOPHIRES geothermal gradient segments, from
Surface Temperature to the bottom-hole temperature at the feedzone. It is fixed over the plant lifetime, even when the
reservoir cools.

**Two-phase flow.** The homogeneous equilibrium model: no slip, and `T = T_sat(P)` inside the saturation dome:

```
1/ρ_m = x/ρ_g + (1 − x)/ρ_f          μ_m = ρ_m [x μ_g/ρ_g + (1 − x) μ_f/ρ_f]
```

**Fluid properties.**

- Pure water, from the pressure and specific enthalpy.
- CoolProp (IAPWS-95) everywhere except between 21.564 and 27.064 MPa, where IAPWS-97 (the `iapws` package) is used.
- Within 0.5 MPa of the critical pressure, density, viscosity and temperature are relaxed toward the previous step
  (weighting 0.9 new, 0.1 previous) for numerical stability.
- Phases:
  - `two_phase` inside the dome;
  - otherwise `single_phase_vapor` if ρ < 322 kg/m³ (the critical density);
  - otherwise `single_phase_liquid`, a label that includes dense supercritical fluid.
- The client labels any wellhead at or above 22.064 MPa `supercritical`.

**Numerics.** Explicit Euler in depth, with step Δz (Coupled Wellbore Integration Step, 10 m by default). The well
depth is rounded to a whole number of steps, and each state is stored at its own depth. The march ends early if the
pressure reaches zero. A well reaches the surface only if the march ends at the wellhead.

**Choked flow.** Flagged when the velocity reaches the sound speed. In the two-phase region that is the
homogeneous-equilibrium sound speed of the mixture, `c² = (∂P/∂ρ)_s`. The flag does not change the march: there is no
critical-flow closure. With the acceleration term, the momentum and energy equations together give a pressure gradient
with `1 − (v/c)²` in its denominator, so the gradient steepens as the velocity nears the sound speed. A flow rate
beyond what the well can carry runs out of pressure below the surface, with or without the term, and the state fails.
See K2 and R6.

### 2.3 Production pump stage

For a prescribed flow rate, the pump stage decides whether, where and how hard to pump. It never runs when the flow
rate itself is being solved for a target wellhead pressure.

![Production pump stage of the coupled wellbore model](_images/coupled-wellbore-pump-stage.svg)

_Figure 3. Decision flow of the pump stage (superhot-wellbore `client/pump.py`). The flags listed in the orange box
are reported in the GEOPHIRES output Production Pump Flags._

The main decision rules:

- **Self-flow.** The unpumped well self-flows if it reaches the surface with a wellhead pressure of at least the floor.
  The floor is Coupled Wellbore Minimum Self-Flow Wellhead Pressure (1 MPa by default), raised to Production Wellhead
  Pressure when both that and a flow rate are given.
- **Pump policy** (Coupled Wellbore Pump Policy):
  - `auto` (2), the default, pumps only a well that does not self-flow;
  - `always` (3) pumps whenever there is an intake;
  - `never` (1) returns the unpumped well, which fails if it does not reach the surface.
- **Intake.** The top of the contiguous column, measured from the feedzone upward, that is single-phase liquid
  (ρ ≥ 322 kg/m³) with `P ≥ P_sat(T) + NPSH margin`. The NPSH margin is 344.7 kPa, the same 50 psi as GEOPHIRES's
  productivity-index pump model.
- **Envelope.** Coupled Wellbore Pump Maximum Depth (1500 m) and Maximum Intake Temperature (250 °C) represent an
  electric submersible pump. Coupled Wellbore Pump Envelope decides what happens outside them:
  - `flag` (1), the default, models the pump anyway and reports the condition;
  - `enforce` (2) fails the state;
  - `omit` (3) leaves a well that reaches the surface unpumped, below the floor.
- **Target and pressure rise.** The pumped wellhead pressure is Production Wellhead Pressure, if given with a flow
  rate, or else `P_sat(T_intake) + NPSH margin`, and in either case at least the floor. Without a Production Wellhead
  Pressure the floor governs for an intake below about 162 °C, where the vapor pressure plus the margin is less than
  1 MPa. The pressure rise ΔP is found by re-marching the section above the pump (secant iteration with bisection
  safeguard, ±0.01 MPa).
  - Pump losses heat the fluid: `h₂ = h₁ + ΔP/(ρ₁ η)`.
  - Pump power per well is `ṁ ΔP / (ρ₁ η)`, where η is Circulation Pump Efficiency.
  - If the unpumped well already meets the target, which can happen only under `always`, ΔP = 0.

| Flag | Meaning |
|---|---|
| `self_flow_below_floor` | reaches the surface, but below the floor |
| `no_liquid_intake`, `two_phase_at_sandface` | no qualifying intake point, not even at the feedzone |
| `depth_limit` / `temperature_limit` | the intake is deeper / hotter than the envelope |
| `pump_outside_envelope` | either envelope limit exceeded |
| `choked_flow` | the march found velocity above the sound speed (set by the client) |

### 2.4 Coupled-wellbore power cycle

For every solved state, superhot-wellbore also analyzes a power cycle on the wellhead stream. Power Plant Type 10 uses
this analysis (section 4); with a conventional plant it is only reported.

**Cycle selection.** A binary cycle is used if `h_wh ≥ h_sel(P_wh) + 50 kJ/kg`, otherwise a flash cycle.

- `h_sel` is the saturated-vapor enthalpy below the critical pressure, and 2084 kJ/kg (the critical enthalpy) at or
  above it.
- Slightly superheated vapor, within 50 kJ/kg of saturation, therefore goes to the flash cycle and its superheat is
  discarded.

**Flash cycle.**

1. The wellhead stream flashes isenthalpically to the flash pressure, 1 MPa by default.
2. The separated steam expands through the turbine to the 0.01 MPa condenser.
3. The separated brine produces no work.

The cycle fails, giving no power, if the wellhead pressure is below the flash pressure.

**Binary cycle.** The working fluid is water, at 1 MPa by default, not an organic fluid (following Dichter, 2025).

- It is heated from 40 °C to 5 K below the geofluid temperature (the hot-end pinch).
- The geofluid is cooled to the rejection temperature, which GEOPHIRES sets to Injection Temperature but at least
  41 °C, and the working-fluid flow follows from the energy balance. Where that flow would bring the two streams closer
  than 5 K inside the exchanger, it is the largest flow that keeps 5 K everywhere, and the geofluid leaves warmer than
  the rejection temperature. The heat left in it is not converted.
- The limit is usually where the working fluid starts to boil (179.9 °C). Dense and supercritical geofluid reaches
  that temperature with too little heat left to preheat the flow its hotter part could evaporate. At SHR-5's initial
  wellhead (21.2 MPa, 389 °C) the limit lowers the flow and the output by 4.7 %, and the geofluid leaves at 78 °C. It
  is injected at 50 °C. See K19.
- There is no feed pump work.
- The cycle fails if the working fluid cannot boil, i.e. if its outlet temperature, 5 K below the wellhead temperature,
  is at or below the 180 °C saturation temperature at 1 MPa. With the defaults this affects superheated wellheads
  below about 0.68 MPa. See K20.

**Turbine.** Two stages:

1. A dry stage, for a superheated inlet, with isentropic efficiency 0.85. It ends where its actual expansion line meets
   the saturated-vapor line, so its losses are carried into the wet stage (R8). If the line stays superheated down to
   the condenser, the whole expansion is dry.
2. A wet stage, from that saturated vapor to the condenser, with the Baumann wetness correction in DiPippo's closed
   form (2012, Eq. 5.15). See K1.

A saturated inlet, as in the flash cycle, has only the wet stage. Exit quality below 0.85 is not prevented.

**Cycle pressures.** Coupled Wellbore Power Cycle Flash Pressure and Coupled Wellbore Power Cycle Working Fluid
Pressure are both 1 MPa by default, as in the package. The review calls that a conservative lower bound for a wellhead
at 10–20 MPa: a plant would admit such steam at a higher pressure, or raise clean steam in a reboiler at a higher
pressure where the fluid chemistry calls for isolation, as was evaluated for IDDP-1 (R10). At 4 MPa:

- the flash cycle makes 662 kJ/kg from SHR-4's initial wellhead (10.1 MPa, 41 kJ/kg of superheat) against 542 kJ/kg
  at 1 MPa, and its turbine exhausts at a steam quality of 0.81 against 0.85. Over the plant lifetime SHR-4 then
  averages 130.08 MW at 5.84 ¢/kWh, against 106.83 MW at 6.34 ¢/kWh;
- the binary cycle makes 660 kJ/kg from SHR-5's initial wellhead (21.2 MPa, 389 °C) against 574 kJ/kg, and exhausts
  at 0.88 against 0.96. SHR-5 then averages 70.03 MW at 7.60 ¢/kWh, against 60.95 MW at 7.95 ¢/kWh.

A pressure is fixed over the plant lifetime. A cycle at a higher pressure gives no power once the wellhead falls below
the flash pressure, or to within 5 K of the working fluid's boiling temperature (250 °C at 4 MPa). See K19.

The default stays at 1 MPa because no fixed pressure suits every wellhead (R10). With both pressures at 4 MPa in
place of 1 MPa, per kilogram of geofluid, the cycle makes:

- 12–22 % more from steam-rich and supercritical wellheads at 6–25 MPa;
- 32 % less from a 6 MPa wellhead at a steam quality of 0.1, where less steam separates;
- 92–93 % less from superheated steam at 300 °C and 2–3 MPa, which condenses below the working fluid's boiling
  temperature;
- nothing from a two-phase or saturated wellhead below 4 MPa.

Of the pressures tried between 0.3 and 8 MPa, the best is 0.3 MPa for a liquid wellhead and 8 MPa for steam at
10 MPa and above. The flash cycle's turbine exhausts at a steam quality of 0.853 with the separator at 1 MPa, and
below the package's minimum of 0.85 with the separator above about 1.1 MPa.

**Output.** Gross turbine shaft power, with no parasitic loads and no generator losses. Utilization efficiency is
defined as `η_u = W / (ṁ e)`:

- `W` is the gross turbine power;
- `e = (h − h₀) − T₀ (s − s₀)` is the specific exergy of the wellhead stream;
- the dead state is saturated liquid at `T₀`, which GEOPHIRES sets to Ambient Temperature.

![Flowing profiles along the example wells](_images/coupled-wellbore-depth-profiles.svg)

_Figure 4. Pressure and temperature along the three example wells at their first (solid) and most-declined (dashed)
solved states. The shaded bands are two-phase. Details:_

- _SHR-4 enters the well as superheated steam and stays vapor to the wellhead. By the end of its redrilling period
  (9.5 years, 422 °C far field) some of the steam condenses on the way up, and the upper 1.9 km are two-phase. The
  whole column is then at a higher pressure, because the cooler, denser fluid reaches the well with less drawdown._
- _SHR-5 enters the well supercritical and reaches the surface as vapor at 21.2 MPa. By the end of its redrilling period
  (9.9 years, 427 °C far field) the wellhead has fallen to 20.7 MPa and 371 °C._
- _SHR-6 cannot lift 60 kg/s from 5.1 km on its own and is pumped from 600 m. The pump appears as the pressure step._

_The formation temperature (grey) is the static geotherm used for heat loss._

## 3 Coupling to GEOPHIRES

### 3.1 Calculation sequence

![Calculation sequence of the coupled wellbore model](_images/coupled-wellbore-calculation-sequence.svg)

_Figure 5. Calculation sequence in `CoupledWellBores.read_parameters` and `CoupledWellBores.Calculate`._

### 3.2 Parameter mapping

The model reuses standard GEOPHIRES parameters wherever their meaning is the same:

| GEOPHIRES parameter | Used as | Notes |
|---|---|---|
| Reservoir model temperature history (`Tresoutput`) | far-field temperature `T_res(t)` | any thermal reservoir model; redrilled by the standard wellbore pass (3.5) |
| Reservoir Hydrostatic Pressure (or the built-in correlation) × Overpressure Percentage | far-field pressure `P_res,0` | history `P_res(t)` from the standard Overpressure Depletion Rate mechanism |
| Productivity Index | transmissivity `k·b = PI · μ · [ln(r_e/r_w) + S] / (2π ρ)`, with μ, ρ of the fluid the index refers to: by default the reservoir fluid at (P_res,0, T_res,0) | the well's productivity at small drawdown (3.4), unless Coupled Wellbore Feedzone Transmissivity is given; see R2 |
| Fracture Height | feedzone thickness `b` | used for `r_e` only |
| Calculated reservoir volume ÷ Number of Production Wells | `r_e = √(V_well / (π b))` | must exceed 2 `r_w`; see R3 |
| Reservoir Depth | well depth (feedzone) | rounded to whole integration steps |
| Production Well Diameter | casing inner diameter `D`; `r_w = D/2` | |
| Surface Temperature, Gradient segments | formation temperature `T_rock(z)` | anchored to the bottom-hole temperature |
| Production Flow Rate per Well / Production Wellhead Pressure | operating point (3.4) | 10 MPa target if neither is given |
| Circulation Pump Efficiency | pump efficiency η | |
| Ambient Temperature | exergy dead state `T₀` of the power cycle | |
| Injection Temperature | binary-cycle rejection temperature; heat-extraction reference | at least 41 °C for the cycle |
| Plant Lifetime, Time steps per year | time vector of the production history | |
| Maximum Drawdown | redrilling trigger, on the reservoir output temperature or heat | Redrilling Trigger Temperature 0 is replaced by 1 (3.5) |
| Maximum Temperature | raised automatically, with a warning, if it would cap the well above the feedzone | superhot reservoirs exceed the 400 °C default |

These parameters are switched off, with a warning where the user set them:

- Ramey Production Wellbore Model and Production Wellbore Temperature Drop;
- the productivity-index production pump model;
- the reservoir impedance model.

A conventional Power Plant Type used with the coupled model also requires Plant Outlet Pressure, because the
injection pumps are sized from it.

**Reservoir heat balance.** The thermal reservoir models need one heat capacity for the water that cools the rock. With
this wellbore model it is the average between injection and rock temperature at the far-field pressure:

`c_p = [h(T_rock, P_res,0) − h(T_inj, P_res,0)] / (T_rock − T_inj)`

where `T_inj` includes the Injection Wellbore Temperature Gain. Until the produced water starts to cool, the rock then
gives up the same heat per kilogram as the well carries away. The value is still a constant, so it sets the total heat
but not how the cooling is spread over time. Near the critical pressure, use Reservoir Model 10
(Gringarten with Variable Heat Capacity), which takes the enthalpy of water at every point along the fractures at `P_res,0` and needs no heat capacity
(K22). It is described in
[Gringarten Reservoir Model with Variable Heat Capacity](Gringarten-Variable-Heat-Capacity-Reservoir-Model.html).
GEOPHIRES warns where a model with
a constant heat capacity is used across the peak. With other wellbore models, GEOPHIRES uses the heat capacity of liquid water at one temperature,
0.55 `T_inj` + 0.45 `T_rock` (K21).

### 3.3 Coupled Wellbore parameters

| Parameter | Default | Meaning |
|---|---|---|
| Coupled Wellbore Feedzone Transmissivity | −1 (derive from PI) | `k·b` in md·m, as in Scott (2026) |
| Coupled Wellbore Inflow Property Model | 1 (pseudo-pressure) | 1 pseudo-pressure / 2 pseudo-pressure-isothermal / 3 upstream (2.1) |
| Coupled Wellbore Skin Factor | 0 | skin factor `S`, added to `ln(r_e/r_w)` (2.1) |
| Coupled Wellbore Productivity Index Reference Fluid | 1 (reservoir-fluid) | 1 reservoir-fluid / 2 liquid-water: the fluid whose `ρ/μ` converts Productivity Index to `k·b` (3.4) |
| Coupled Wellbore Productivity Index Reference Temperature | 200 °C | temperature of that liquid water, taken at `P_res,0` |
| Coupled Wellbore Casing Roughness | 4.6×10⁻⁵ m | absolute roughness for Swamee–Jain |
| Coupled Wellbore Heat Loss Coefficient | 2.5 W/m/K | `U` per metre of well |
| Coupled Wellbore Convective Acceleration | True | include `ρ v dv/dz` in the momentum equation (2.2); False is the equation of Scott (2026) |
| Coupled Wellbore Integration Step | 10 m | march step Δz (whole metres) |
| Coupled Wellbore Maximum Solve Points | 8 | coupled solves per history (or per redrilling period); 0 = every time step |
| Coupled Wellbore Pump Policy | 2 (auto) | 1 never / 2 auto / 3 always (2.3) |
| Coupled Wellbore Pump Envelope | 1 (flag) | 1 flag / 2 enforce / 3 omit (2.3) |
| Coupled Wellbore Pump Maximum Depth | 1500 m | pump setting depth limit |
| Coupled Wellbore Pump Maximum Intake Temperature | 250 °C | pump intake temperature limit |
| Coupled Wellbore Minimum Self-Flow Wellhead Pressure | 1000 kPa | self-flow floor under `auto`; also the lowest pumped wellhead pressure |
| Coupled Wellbore Pump NPSH Margin | 344.7 kPa | intake margin above vapor pressure; also the pumped wellhead margin |
| Coupled Wellbore Power Cycle Parasitic Load | 0.10 | derate of the gross coupled-wellbore cycle (4) |
| Coupled Wellbore Plant Policy | 2 (correlation-first) | 1 cycle-only / 2 correlation-first / 3 best-output (4) |
| Coupled Wellbore ORC Maximum Wellhead Temperature | 245 °C | ORC/double-flash boundary for liquid wellheads (4) |
| Coupled Wellbore Wet Double Flash Maximum Admission Pressure | 4000 kPa | highest steam turbine inlet pressure of the wet double flash (4) |
| Coupled Wellbore Power Cycle Flash Pressure | 1000 kPa | separator pressure of the coupled-wellbore flash cycle (2.4) |
| Coupled Wellbore Power Cycle Working Fluid Pressure | 1000 kPa | working-fluid pressure of the coupled-wellbore binary cycle (2.4) |

The inflow property model, the Productivity Index reference fluid, the two pump parameters and the plant policy take
the number of a value or its name:
`Coupled Wellbore Plant Policy, 3` and `Coupled Wellbore Plant Policy, best-output` are the same input.

### 3.4 Operating point and flow rate

**Operating point.** GEOPHIRES carries one flow rate per production well for the whole plant lifetime. The operating
point is set in one of three ways:

- **Flow rate given.** It is prescribed. If Production Wellhead Pressure is also given, it is the pumped wellhead
  pressure, which requires a pump policy other than `never`.
- **Only Production Wellhead Pressure given, or neither.** The target is 10 MPa if neither is given. The flow rate that
  delivers the target at the initial far-field state is solved by a scan and bisection on `ṁ`, with tolerance
  0.15 MPa. The reservoir model is then re-run with that flow rate, so that its thermal decline reflects the actual
  production.

**After the start.** The flow rate is held, and the wellhead pressure responds to the reservoir decline. In SHR-5 it
falls from 21.2 to 20.7 MPa in the 9.9 years before redrilling, as the cooler column gets heavier. In SHR-4 it rises
from 10.1 to 13.8 MPa in 9.5 years: the cooler, denser fluid reaches the well with 4.2 MPa less drawdown, which
outweighs the heavier column. Holding the flow, not the wellhead pressure, is a GEOPHIRES structural constraint; see
R12.

**Effective productivity index.** Productivity Index is converted to transmissivity with the far-field `ρ/μ` (3.2),
so it is the productivity of the well at a small drawdown. Where `ρ/μ` changes along the flow path, the solved well
delivers a different flow per unit drawdown. In SHR-4 the input of 0.35 kg/s/bar gives 44.8 kg/s at 15.1 MPa drawdown,
an effective 0.30 kg/s/bar, because the expanding fluid loses a third of its mobility on the way to the well (2.1).
With the upstream inflow properties the same input gives 71.4 kg/s at 11.5 MPa, an effective 0.62 kg/s/bar. See R2.

**The fluid a Productivity Index refers to.** The conversion multiplies the index by `μ/ρ`, so it depends on the fluid
the index was measured or assumed for. Coupled Wellbore Productivity Index Reference Fluid says which:

- `reservoir-fluid` (1, the default): the fluid at the far-field state, as above.
- `liquid-water` (2): liquid water at Coupled Wellbore Productivity Index Reference Temperature (200 °C by default) and
  the far-field pressure, for an index taken from a liquid-water well.

The two agree for a liquid-water reservoir at the reference temperature. They differ where the reservoir fluid is
steam-like or supercritical, which is less dense for its viscosity than liquid water:

| Fluid | `ρ/μ` (10⁶ s/m²) | Liquid water at 200 °C relative to it |
|---|---|---|
| liquid water, 200 °C, 30 MPa | 6.25 | |
| 450 °C, 30 MPa (SHR-4) | 4.77 | 1.31 |
| 450 °C, 20 MPa | 2.81 | 2.24 |
| 450 °C, 16.1 MPa (IDDP-1) | 2.16 | 2.93 |

A liquid-water index converted with the reservoir fluid therefore gives a transmissivity that is too high by the
last column. In SHR-4 the index of 0.35 kg/s/bar is 999 md·m for the reservoir fluid and 763 md·m for liquid water at
200 °C, and the well then delivers 36.2 kg/s in place of 44.8. GEOPHIRES warns, with both transmissivities, when the
reservoir fluid is not liquid water and the input does not say which fluid the index refers to. Coupled Wellbore
Feedzone Transmissivity avoids the question and is the recommended input for such reservoirs.

**Skin and the Productivity Index.** A Productivity Index is that of the well with its skin, so the skin factor is part
of the conversion (3.2). With an index given, the skin factor changes the transmissivity the index implies and leaves
the flow rate as it was. With a transmissivity given, it changes the drawdown: at SHR-4's 1000 md·m, a skin of +5 lowers
the flow rate from 44.8 to 30.4 kg/s, and a skin of −5 raises it to 79.8 kg/s.

### 3.5 Time discretization, redrilling and interpolation

**Solve points.** Each coupled solve takes seconds, so GEOPHIRES solves the model at up to Coupled Wellbore Maximum
Solve Points states along the history. The states are evenly spaced in time and always include the first and last.
Values in between are interpolated:

- linearly in time: wellhead pressure, temperature, enthalpy and quality; feedzone temperature and enthalpy;
  bottom-hole pressure and drawdown; pump depth, intake state, pressure rise and power; self-flow wellhead pressure;
  gross cycle power, exergy rate and utilization efficiency;
- copied from the nearest successful solve: the wellhead phase, the cycle, and the `pumped` and `self_flowing`
  labels;
- recomputed per time step from its own wellhead pressure: the dry-steam turbine work used by the wet double flash;
- recomputed from its own wellhead pressure and enthalpy where the solve on one side is supercritical and so has no
  steam quality: the quality of a two-phase wellhead.

A reservoir that does not decline is solved once.

**Redrilling.** The standard wellbore pass applies redrilling to the far-field history. With the coupled model,
Maximum Drawdown is measured on the reservoir output temperature (Redrilling Trigger Temperature 1), because the
wellhead temperature is only known after the redrilled history has been solved. The trigger therefore differs from
the default for other wellbore models, which use the produced temperature. See R13. With Redrilling Trigger Temperature 2
it is measured on the heat that each kilogram of water takes from the reservoir, `h(T_res, P_res,0) − h(T_inj, P_res,0)`.
Near the pseudo-critical temperature that falls much faster than the temperature: at 31 MPa, water that cools from 400 to
390 °C brings up 9 % less heat.

Minimum Remaining Plant Lifetime for Redrilling leaves out a last redrilling event that would come too late to pay off,
and spaces the others evenly.

**Repeated periods.** When redrilling repeats the history and the reservoir pressure is constant, one redrilling period
is solved and repeated, so the solve points resolve the decline within each period.

**Memoization.** Goal-seeking on the number of wells re-evaluates the same production history many times. An
in-process memo, keyed on the request rounded to 0.05 °C, 1 kPa and three significant figures of transmissivity,
reuses solved histories.

![Example wells over the plant lifetime](_images/coupled-wellbore-time-histories.svg)

_Figure 6. Far-field, feedzone and wellhead temperatures, wellhead pressure and plant output of the example wells.
Open markers are solved states; lines between them are interpolated._

- _SHR-4 is redrilled every 9.5 years and SHR-5 every 9.9 years, each time the reservoir gives up 10 % less heat per
  kilogram of water than at the start. The wellhead response within a period is interpolated between the solved states,
  so the number of solve points matters (R14)._
- _The plant-output shading shows the cycle that served each time step._

### 3.6 Outputs

The model sets the standard wellbore outputs:

- produced temperature, which is the wellhead temperature;
- production wellhead pressure and reservoir pressure drop, both as histories;
- production pumping power, pump depth and pump pressure rise.

The pumping power is subtracted from the plant output, and the pumps are costed with the standard GEOPHIRES
correlation.

It adds these outputs:

| Output | Meaning |
|---|---|
| Wellhead Fluid Phase | phases over the lifetime, most frequent first |
| Production Well Self-Flowing Fraction | fraction of the lifetime without a pump |
| Initial Self-Flow Wellhead Pressure; Self-Flow Wellhead Pressure (history) | wellhead pressure the unpumped well would deliver |
| Production Pump Depth, Production Pump Power | deepest setting depth; pump power per well |
| Production Pump Flags | every pump-stage flag raised at any time step |
| Feedzone Temperature, Flowing Bottom-hole Pressure, Wellhead Enthalpy | histories |
| Wellhead Power Cycle Gross Electric Power | the coupled-wellbore cycle's gross power per well |

### 3.7 Failure handling

The run aborts with the time, reservoir state, pump flags and remedies if any of the following happens:

- a solved state fails (for example, the well cannot deliver the flow rate and pumping is disabled or not admissible);
- a pump flag that the envelope policy forbids is raised:
  - under `enforce`: `pump_outside_envelope`, `no_liquid_intake` or `choked_flow`;
  - under `omit`: `choked_flow`.

Failed states are not bridged by interpolation.

## 4 Surface plant: Coupled Wellbore Power Cycle (Power Plant Type 10)

Power Plant Type 10 requires Production Wellbore Model 2 and supports the electricity end-use only. The Coupled
Wellbore Plant Policy chooses how each time step's wellhead state is converted:

- **cycle-only** (1): the coupled-wellbore power cycle (2.4) at every time step, derated by the parasitic load.
- **correlation-first** (2, the default): the plant path follows the wellhead phase (Figure 7):
  - Liquid wellheads, sub-critical or dense supercritical, use GEOPHIRES's liquid-water correlations at the wellhead
    temperature: the supercritical ORC correlation up to Coupled Wellbore ORC Maximum Wellhead Temperature (245 °C),
    and the double-flash correlation above it.
  - Two-phase and saturated-vapor wellheads use a _wet double flash_.
  - Superheated and vapor-like supercritical wellheads use the coupled-wellbore cycle.
- **best-output** (3): at each time step, every admissible path for the wellhead state is evaluated, and the one with
  the most electricity is taken.
  - A path of another plant type, taken for some of the time steps, brings the cost of that plant with it (Costing,
    below).
  - Liquid wellheads may use either correlation. Above its ceiling the ORC correlation is valued at the ceiling: a
    plant designed for 245 °C still makes its design output from hotter brine.
  - Two-phase wellheads may also use the coupled-wellbore flash cycle.
  - Superheated wellheads below the critical pressure may also use the wet double flash. It values their steam as
    saturated steam at the wellhead pressure, so the superheat is not used. It makes more than the binary cycle up to
    220–290 kJ/kg of superheat at 4–20 MPa.
  - Which plant takes the superheated steam is decided once for the lifetime, by the electricity each would make from
    all of it. Decided at each time step, SHR-5 would change plant for the last months before each redrilling, for 0.2 %
    more electricity and the cost of a second plant (K26).

The examples under each policy, as average net electricity and levelized cost, with the plant path that serves them:

| Example | cycle-only | correlation-first | best-output |
|---|---|---|---|
| SHR-4 | 106.83 MW, 6.34 ¢/kWh (flash cycle) | 129.58 MW, 6.09 ¢/kWh (wet double flash) | as correlation-first |
| SHR-5 | 60.95 MW, 7.95 ¢/kWh (binary cycle) | as cycle-only | as cycle-only |
| SHR-6 | −10.97 MW (flash cycle) | 43.14 MW, 23.09 ¢/kWh (ORC correlation) | as correlation-first |

SHR-6's pumped liquid wellhead yields 8.7 MW in the flash cycle, less than its production pumps draw. That is why
correlation-first is the default (R11). SHR-4 names cycle-only in its input, and SHR-5's wellhead is served by the
binary cycle under every policy.

![Plant path by wellhead state](_images/coupled-wellbore-plant-path-map.svg)

_Figure 7. Plant path by wellhead state under correlation-first, on a pressure–enthalpy diagram of water, with the
wellhead trajectories of the examples.
The boundaries are:_

- _the saturation envelope;_
- _50 kJ/kg of superheat;_
- _the critical enthalpy (2084 kJ/kg) above the critical pressure;_
- _the 245 °C ORC ceiling._

_Cycle-only uses the coupled-wellbore cycle everywhere: binary to the right of the +50 kJ/kg line and of 2084 kJ/kg,
flash elsewhere. Hatching marks what best-output admits as well: the coupled-wellbore flash cycle for two-phase
wellheads, and the wet double flash for superheated ones below the critical pressure._

| Plant path | Electricity per time step | Gross or net | Costed as |
|---|---|---|---|
| `correlation_orc` | `n ṁ A(T) η_u(T)`: GEOPHIRES supercritical ORC correlation at `min(T_wh, 245 °C)` | net (as GEOPHIRES's correlations) | supercritical ORC |
| `correlation_double_flash` | GEOPHIRES double-flash correlation at `min(T_wh, 375 °C)` | net | double flash |
| `wet_double_flash` | `n ṁ [(1 − x) A η_u(T_sat(P_wh)) + x · w_steam]`: the double-flash correlation on the separated liquid, plus the turbine work of the steam (below) | mixed | double flash |
| `coupled_wellbore_binary` / `_flash` | `n · W_gross · (1 − parasitic)` | gross, derated | supercritical ORC / single flash |

**Steam turbine of the wet double flash.** Up to Coupled Wellbore Wet Double Flash Maximum Admission Pressure (4 MPa
by default), the steam separated at the wellhead pressure enters the turbine as it is:
`w_steam = w_dry(P_wh) · (1 − parasitic)`, with `w_dry` the work of saturated steam in the two-stage turbine of 2.4.
Steam separated at a higher pressure is throttled to the admission pressure `P_a` first.

- The enthalpy of saturated steam peaks near 3 MPa, so steam throttled from a higher pressure is slightly wet: a
  share `y` stays dry, 0.96 from 10 MPa to 4 MPa and 0.77 from 20 MPa.
- The dry share drives the turbine from `P_a`. The moisture is separated and valued with the double-flash correlation
  at `T_sat(P_a)`: `w_steam = y · w_dry(P_a) · (1 − parasitic) + (1 − y) A η_u(T_sat(P_a))`.
- The limit follows the review (R11). Without it, saturated steam expanded from 7–20 MPa leaves the turbine at a
  quality of 0.78–0.67. From 4 MPa it leaves at 0.81, and from 1 MPa at 0.85.
- The limit lowers the work of the steam share by 6 % at a 7 MPa wellhead, 8 % at 10 MPa and 10 % at 15 MPa. SHR-4
  under correlation-first, whose wellhead steam near 10 MPa counts as saturated, makes 129.58 MW with the limit and
  141.47 MW without it. See K10.

**Parasitic load.** Coupled Wellbore Power Cycle Parasitic Load (default 10 %) derates only the gross terms. Scott
(2026) gives 5–15 % of gross for cooling, gas extraction, feed pumps and generator losses. Production and injection
pumping are subtracted separately, as for every GEOPHIRES plant. The derate is consistent only if the liquid-water
correlations are net of in-plant parasitics. Beckers (2016), the source of the correlations, holds out only downhole
pumping explicitly. See R9.

**Heat extraction** uses an enthalpy balance, `n ṁ (h_wh − h_inj)`, with `h_inj` the liquid enthalpy at Injection
Temperature and the initial wellhead pressure. The first-law efficiency reported is net electricity divided by this
heat. It includes the heat that the binary cycle leaves in the geofluid when its approach temperature keeps it from
cooling the geofluid to the injection temperature (2.4).

**Costing.** Each plant path is costed as the conventional plant of its type (last column): with that plant's cost
correlation, or with Capital Cost for Power Plant for Electricity Generation where it is given.

- A run that keeps to one plant type is costed as that plant, sized on its peak output. The double-flash correlation
  and the wet double flash are one plant type, and so are the ORC correlation and the binary cycle.
- A run whose path changes between plant types over the lifetime takes each time step's electricity from the plant
  suited to it. It is charged for every plant type it uses, each in full and sized on the peak output of the time
  steps it serves, and GEOPHIRES warns (K25).
- That charge is an upper bound: one plant designed for both wellhead states would share equipment.
- The rule is the same under every policy. Under cycle-only the plant types are the binary and the flash cycle (K11).
- Surface Plant Capital Cost, where given, is the cost of every plant type the run uses.

**With a conventional plant.** The coupled wellbore model can also feed a conventional GEOPHIRES plant (Power Plant
Type 1–9). That plant then sees only the wellhead temperature, and its correlations assume liquid water. GEOPHIRES
warns when the plant entering temperature exceeds the critical temperature.

## 5 Examples

| | SHR-4 | SHR-5 | SHR-6 |
|---|---|---|---|
| Setting | 100 MWe-class superhot EGS modeled on Cape Station Phase I | Newberry NOAK scenario (SHR-3 with the coupled model and longer laterals) | 200 °C EGS well at 36.7 °C/km, pumped |
| Reservoir | 450 °C, 30 MPa at 3.5 km; Gringarten with variable heat capacity | 450 °C at 4 km; Gringarten with variable heat capacity | 200 °C at 5.12 km; Gringarten |
| Operating point | 10 MPa target → 44.8 kg/s per well | 60 kg/s prescribed | 60 kg/s prescribed |
| Initial wellhead | 10.11 MPa, 318 °C, 2764 kJ/kg (vapor, 41 kJ/kg superheat) | 21.2 MPa, 389 °C, 2675 kJ/kg (vapor) | 1.65 MPa, 191 °C, liquid |
| Pump | none (self-flowing 100 %) | none | 600 m, 0.44 MW per well |
| Plant policy / path | cycle-only / coupled-wellbore flash | correlation-first (default) / binary | correlation-first / ORC correlation |
| Wells, redrilling | 5 production, 3 redrills | 2 production, 2 redrills | 12 production, 1 redrill |
| Average net electricity | 106.83 MW | 60.95 MW | 43.14 MW |
| LCOE | 6.34 ¢/kWh | 7.95 ¢/kWh | 23.09 ¢/kWh |

Run them with `python -m geophires_x tests/examples/example_SHR-4.txt` (and likewise for SHR-5 and SHR-6). Each takes
tens of seconds to a few minutes.

## 6 Verification and validation status

**GEOPHIRES tests** (`tests/geophires_x_tests/test_coupled_well_bores.py`, `test_production_wellbore_model.py`,
`test_surface_plant_coupled_wellbore.py`, `test_mpf_numerical_reservoir.py`, and the example regression tests in `tests/test_geophires_x.py`) cover:

- the parameter mapping: transmissivity, drainage radius, overpressure, Maximum Temperature;
- the three inflow property models;
- the prescribed-flow and target-pressure operating points;
- pump wiring into the standard pumping outputs and pump cost;
- the three envelope policies;
- failure reporting;
- the history memo;
- every plant path and policy, including the dense-supercritical routing and correlation clamping;
- the redrilling-trigger basis;
- regression of the SHR-4, SHR-5 and SHR-6 example outputs.

**superhot-wellbore tests** cover:

- Swamee–Jain against iterative Colebrook (within 1 % for Re = 10⁴–10⁷);
- phase labels across the dome;
- monotonic pressure and enthalpy and a bounded temperature step across the critical pressure;
- an IDDP-1-like well (530 °C, 16.4 MPa, 2.1 km), checking internal consistency;
- choked-flow flagging in single-phase and two-phase flow;
- the pump stage against hand-checkable liquid columns;
- the equivalence of self-flowing pumped and unpumped solves;
- the wet-stage turbine against DiPippo's Eq. 5.15 and the Baumann rule;
- the binary cycle's approach temperature along its heat exchanger, rebuilt from the reported geofluid outlet
  temperature;
- the march against limits independent of it, over superheated, condensing, flashing and supercritical wells:
  - the adiabatic, frictionless limit, an isentropic column, matched to 0.17 % of the column pressure drop at the
    default 10 m step;
  - energy-balance closure, integrated heat loss against ṁΔh, to 0.16–0.40 % at 10 m;
  - step-size convergence, first order, with a Richardson error of the wellhead pressure of at most 11 kPa at 10 m.

**Calibration.** Scott (2026) calibrates reservoir pressure and transmissivity to six measured wellhead
pressure/flow-rate points of IDDP-1 (Ingason et al., 2014), obtaining 16.11 MPa and 5318 md·m. The package's
`examples/figure5_calibrate_iddp1.py` reproduces this, and a regression test asserts the fit: a wellhead pressure RMS
error of 0.755 MPa at those values, which rises when either is moved by 5 %. The calibration uses the upstream inflow
properties (2.1). It has not been repeated with the pseudo-pressure properties, which give more drawdown for the same
transmissivity (R1).

**Not yet done:**

- comparison with another wellbore simulator;
- comparison with measured wellhead data beyond the IDDP-1 calibration.

See R14.

## 7 Assumptions, limitations and known issues

Severity reflects the expected effect on GEOPHIRES results: **high** can change LCOE or plant choice by more than a few
percent; **medium** matters in some regimes; **low** is a numerical or reporting detail.

| ID | Area | Issue | Severity |
|---|---|---|---|
| K1 | Power cycle | _Verified and fixed._ The wet-stage turbine equation (`power_cycle._dipippo_outlet_enthalpy`) was not DiPippo's Eq. 5.15, which its docstring quoted. For saturated steam at 1 MPa expanded to 10 kPa, the code gave 466.5 kJ/kg (effective efficiency 0.674, exit quality 0.886). Eq. 5.15, which a direct fixed-point solution of the Baumann rule reproduces exactly, gives 545.0 kJ/kg (0.788, 0.853). The wet-stage work was therefore about 14 % low. This affected every coupled-wellbore cycle result and the steam term of the wet double flash. The code now evaluates Eq. 5.15. | high |
| K2 | Wellbore | _Verified and fixed._ Choked flow was detected as velocity > sound speed, and the sound speed is undefined (NaN) for two-phase states, so choking was never detected in two-phase flow. Two-phase states are now checked against the homogeneous-equilibrium sound speed, and choking sets the same flag as in single-phase flow (R6). Detection only sets a flag; it does not fail the state. | medium |
| K3 | Numerics | _Verified and fixed._ The march loop ran from the feedzone to depth 0 inclusive and stored post-step pressure and enthalpy against pre-step depth. It integrated `depth + Δz`, and the stored wellhead temperature lagged the stored wellhead pressure and enthalpy by one step (10 m). The march now takes exactly depth/Δz steps and stores each state at its own depth. | low |
| K4 | Inflow | _Verified and changed._ GEOPHIRES used the upstream properties of Scott (2026) through v3.22.1: Darcy `ρ` and `μ` at (far-field pressure, feedzone temperature), a state denser and more mobile than any on the flow path (2.1). The package documents that this underpredicts the drawdown by 30–40 % at 8 MPa drawdown. For SHR-4 it gave 71.4 kg/s per well, more than the 64 kg/s the isenthalpic path allows at any drawdown. GEOPHIRES now defaults to the mass pseudo-pressure along the isenthalpic path, which gives 44.8 kg/s. The upstream model remains as value 3 of Coupled Wellbore Inflow Property Model. A liquid feedzone is hardly affected (SHR-6: under 0.1 % of output). _Fixed earlier, in the upstream model:_ near the overshoot the passes oscillated, and the third pass could stop far from the state they oscillate around (5.2 MPa instead of 9.0 MPa at 20 MPa, 450 °C and 37 kg/s). A first pass that overshot to `P_bh` ≤ 0 failed the state. Both cases now solve for that state directly (2.1). | high |
| K5 | Wellbore | Homogeneous no-slip two-phase flow; mixture-property friction factor with no two-phase multiplier. Slip matters mainly at low flow rates and steam qualities below about 0.2 (R4). _Fixed:_ the momentum equation had no acceleration term, which overstated the wellhead pressure of fast, expanding flow: by 0.1 % at SHR-4's wellhead, 3 % for steam at 2.3 MPa and 100 m/s, and 7 % for a flashing liquid column at 90 kg/s. GEOPHIRES now includes the term (2.2). | medium |
| K6 | Wellbore | Heat loss has a constant `U` and a static geotherm, with no Ramey-type time dependence, although the GEOPHIRES alternative is Ramey's transient model. The review finds 2.5 W/m/K reasonable and slightly conservative over 25–30 years, and a constant `U` acceptable for screening (R5). | medium |
| K7 | Coupling | One flow rate per well for the whole lifetime. The wellhead pressure declines instead; an operator would choke back or re-optimize. | medium |
| K8 | Coupling | Between solve points, power is interpolated linearly while the phase and cycle labels come from the nearest solve. Across a binary/flash or phase transition, the interpolated power blends two cycles. | low |
| K9 | Plant | The parasitic load derates only the gross paths. Whether GEOPHIRES's correlations are net of in-plant parasitics (fans, feed pumps) is asserted in the module but not in their source. | high |
| K10 | Plant | _Fixed:_ the wet double flash expanded the steam fraction from the full wellhead pressure (3–20 MPa), so exit quality fell to 0.67–0.78 at 7–20 MPa and the plant needed a high-pressure steam turbine. The steam is now admitted at 4 MPa at most (4), which lowers the work of the steam share by up to 10 %. _Remaining:_ the exhaust quality at 4 MPa admission is 0.81, still below the 0.85 of geothermal practice, which this turbine model reaches at 1 MPa. The plant is costed as one double-flash plant, although it has a second turbine train for the steam. | medium |
| K11 | Plant | _Fixed._ Under cycle-only, the plant was costed by the cycle of the first time step, whereas the module documentation says the path serving most of the lifetime. It was then costed by that path, as under the other policies, and every cycle used is now costed (K25). | low |
| K12 | Pump | _Fixed._ The pumped wellhead target (`P_sat(T_intake)` + margin) was independent of the self-flow floor. A well below the floor could be "pumped" with ΔP = 0 and still deliver below the floor. The target is now at least the floor (2.3), whether it comes from the vapor pressure or from Production Wellhead Pressure. This changes pumped wells with an intake below about 162 °C, and runs that give a Production Wellhead Pressure below the floor, which now warn. SHR-6, with a 200 °C intake, is unchanged. | low |
| K13 | Pump | The envelope (1500 m, 250 °C) represents an electric submersible pump; the pump is costed with GEOPHIRES's generic production pump correlation. | medium |
| K14 | Fluid | Pure water: no non-condensable gas, salinity, silica scaling or corrosion. | medium |
| K15 | Inflow | The reservoir is single-phase. Flashing between the far field and the sandface is represented only by the isenthalpic entry. | low |
| K16 | Coupling | The redrilling trigger cannot use the wellhead temperature with this model. It uses the reservoir output temperature by default, or the heat the water takes from the reservoir (3.5). | low |
| K17 | Properties | The IAPWS-95 (CoolProp) and IAPWS-97 formulations meet at 21.564 and 27.064 MPa. Near-critical relaxation mixes 10 % of the previous step's properties. _Fixed:_ the code, module docstring and function docstring each stated a different routing band. The docstrings now state the band the code uses. | low |
| K18 | Plant | The dense-supercritical boundary (`h < 2084 kJ/kg`) and the cycle's binary selection (`h ≥ 2084 + 50 kJ/kg`) differ by the 50 kJ/kg margin above the critical pressure. States between them go to the fixed-pressure flash cycle under cycle-only. | low |
| K19 | Power cycle | Binary cycle: water working fluid at a fixed pressure, no feed-pump work. Flash cycle: fixed separator pressure, brine discarded, fails below that wellhead pressure. Both pressures are 1 MPa by default, which the review calls a conservative lower bound for wellheads at 10–20 MPa. They are inputs (2.4), but they are not optimized and do not follow the wellhead as it declines. The flash throttles the wellhead stream from its own pressure to the separator. At SHR-4's initial wellhead (10.1 MPa, 41 kJ/kg of superheat) it yields 542 kJ/kg at 1 MPa, 47 % of the stream's exergy, and 662 kJ/kg at 4 MPa. A turbine stage from the wellhead pressure to a 1 MPa separator would add about 230 kJ/kg, but it would exhaust at a quality of 0.84. The 50 kJ/kg selection margin is also a step in output: at that wellhead pressure the binary cycle yields 581 kJ/kg just above the margin and the flash 544 kJ/kg just below it. See R10. | medium |
| K20 | Power cycle | _Fixed._ Cycle selection sends superheated wellheads below about 0.68 MPa to the binary cycle, although they are too cold to boil its working fluid at 1 MPa. The turbine model was then fed liquid and reported power, e.g. 1.74 MW for a 0.3 MPa wellhead at 10 kg/s. The cycle now fails for them (2.4). GEOPHIRES then stops with an error under cycle-only and correlation-first, and best-output takes another admissible plant path. | low |
| K21 | Coupling | _Verified and fixed._ The reservoir model cooled the rock by one heat capacity of liquid water, taken between the injection and rock temperatures, while the well and the plant used steam-table enthalpy. In the hottest, steepest-gradient cells of the CATF SHR analysis the rock gave up about 18 % less heat than the well carried away at 400 °C and about 29 % less at 450 °C (under 2 % at 250 °C), so it cooled too slowly. The reservoir now uses the water's enthalpy gain (3.2). In SHR-4 this moved the first redrill from 17 to 11 years and added a second one. | high |
| K22 | Coupling | _Fixed with Reservoir Model 10 (Gringarten with Variable Heat Capacity)._ The Multiple Parallel Fractures model (Gringarten) assumes a constant water heat capacity. The real one rises steeply near the pseudo-critical temperature, so the produced water starts to cool earlier, and cools more gradually, than that model predicts. For a 400 °C well at 3.7 km (31 MPa) in the CATF SHR analysis, the numerical model gives a first 1 °C of cooling after about 3 years instead of 11. At 300 °C and below the difference is small. The models with a constant heat capacity (1, 2 and 3) remain available, with a warning where they do not apply. | high |
| K23 | Plant | _Fixed._ A time step interpolated between a supercritical and a two-phase solve has no steam quality, and the wet double flash took it as all steam. Its output could spike to nearly twice the correct value for a few time steps, and a wellfield sized on peak output then came out too small. The quality now comes from the time step's own pressure and enthalpy. | medium |
| K24 | Power cycle | _Verified and fixed._ The binary cycle set its working-fluid flow from the energy balance and checked the approach temperature at the hot end only. Dense and supercritical geofluid then ended up colder than the working fluid inside the exchanger: at SHR-5's wellhead by 16 K where the working fluid starts to boil. The flow is now limited to keep the 5 K approach everywhere (2.4). That lowers SHR-5's gross output by 4.7 %, from 36.1 to 34.4 MW per well. A superheated wellhead below 1 MPa condenses below the working fluid's boiling temperature, so only its superheat can evaporate working fluid: 30 kg/s at 0.8 MPa and 230 °C now give 0.9 MW, where the cycle reported 17.4 MW. | medium |
| K25 | Plant | _Fixed._ The plant was costed once, as the conventional plant of the path that serves the most time steps. A run whose wellhead changed phase over the lifetime changed plant path with it, took each time step's electricity from the plant suited to it, and paid for one plant. Every plant type a run uses is now costed in full, sized on the peak output of the time steps it serves (4). A change between the double-flash correlation and the wet double flash adds no cost, because they are one plant type. No example changes plant type. _Not done:_ a plant chosen once for the lifetime, with the other time steps at its off-design output. | medium |
| K26 | Plant | _Fixed._ Under best-output, a wellhead more than 50 kJ/kg above saturation could only go to the binary cycle, although the wet double flash makes more from slightly superheated steam. In the CATF SHR analysis, a 450 °C well at 107 °C/km delivers steam at 16.3 MPa, 75 kJ/kg above saturation, and turns two-phase as it cools. Its plant changed from the binary cycle to the wet double flash before each redrilling, and the run paid for both (K25). The wet double flash is now admissible for superheated steam below the critical pressure, and one plant takes all of the lifetime's superheated steam (4). That plant is a double flash throughout, and makes 9 % more from the fresh well. The examples are unchanged. _Not done:_ correlation-first still sends superheated steam to the binary cycle. | medium |

## 8 Questions for reviewers

Each question lists the current assumption and the decision it informs. "The review" is the subject-matter-expert
review of this page in
[pull request 189](https://github.com/softwareengineerprogrammer/GEOPHIRES/pull/189#issuecomment-7519026559).

- **R1 (inflow property state).** Darcy `ρ` and `μ` are integrated along the isenthalpic path from the far field to
  the well (2.1, K4). Scott (2026) evaluates them at (far-field P, feedzone T) and finds that transmissivities
  calibrated that way agree better with independent estimates. The choice matters: SHR-4 flows 44.8 kg/s per well
  with the integral and 71.4 kg/s with the single state, and at IDDP-1 conditions and 48 kg/s the drawdown is 9.43 MPa
  (10.74 MPa along the isothermal path) against 6.18 MPa. Which path does superhot fluid follow on its way to the
  well: isenthalpic, isothermal, or something between that depends on how long the well has flowed? Does the better
  agreement of the single-state calibration point to something the radial model leaves out, such as fracture flow near
  the well?
- **R2 (PI → transmissivity).** _Decided:_ Coupled Wellbore Feedzone Transmissivity is the recommended input for
  superhot reservoirs. A Productivity Index is converted to `k·b` with the `ρ/μ` of the fluid it refers to (3.4): by
  default the reservoir fluid at the far-field state, which makes it the well's productivity at a small drawdown, or
  liquid water. GEOPHIRES warns when the reservoir fluid is not liquid water and the input does not say which. The
  review points out that Productivity Index inputs are usually based on liquid water, and that converting one with
  superhot far-field properties inflates `k·b`: by a factor of 1.3 at 450 °C and 30 MPa and of 2.9 at IDDP-1's
  16 MPa. The solved well still delivers less per bar where the fluid expands (SHR-4: effective PI 0.30 against 0.35
  input).
- **R3 (drainage geometry).** _Decided:_ radial inflow with a skin factor. `r_e` is the radius of a cylinder of height
  equal to the fracture height holding one well's share of the reservoir volume. Coupled Wellbore Skin Factor is added
  to `ln(r_e/r_w)` and can stand in for a fractured well (2.1). The review judges this the right level of detail for
  now: `r_e` sits inside a logarithm (`ln(500/0.1)` = 8.5 against `ln(150/0.1)` = 7.3), and how well the fractures
  connect to the well matters more. A multi-fracture inflow model for a lateral EGS producer is deferred until field
  data constrain the fraction of fractures that flow.
- **R4 (two-phase momentum).** _Decided:_ the momentum equation includes the acceleration term (2.2, K5). The review
  put it first: the density gradient it needs is already computed for the energy equation, and it ties the pressure
  gradient to critical flow through `1 − (v/c)²`. Flow stays homogeneous, with no slip and mixture friction. The
  review expects drift-flux (e.g. Shi et al., 2005) to matter mainly at low flow rates and steam qualities below about
  0.2.
- **R5 (heat loss).** _Decided:_ constant `U` = 2.5 W/m/K with a static geotherm stays (K6). The review finds the
  value reasonable and slightly conservative over 25–30 years: Ramey's transient conduction function would lower the
  effective `U` toward 1.2–1.8 W/m/K in years 5–30. At 60–80 kg/s conductive heat loss is a small fraction of the
  enthalpy flow, so a constant `U` is acceptable for screening. Scaling `U` with Ramey's time function at each solve
  point is a possible refinement.
- **R6 (critical flow).** _Decided:_ two-phase choking, detected against the homogeneous-equilibrium sound speed, sets
  the choked flag like a single-phase choke (K2), and there is no critical-flow closure. The review finds the check
  sufficient for screening. At 60–80 kg/s in 8.5–9.625 in casing, single-phase superhot flow rarely chokes unless the
  wellhead pressure is drawn below about 2–3 MPa. Two-phase mixtures can choke much earlier, because the
  homogeneous-equilibrium sound speed drops sharply inside the saturation dome.
- **R7 (pumping).** _Decided:_ the defaults stay, and a pumped well is delivered at the self-flow floor or above (K12).
  The review calls 1500 m and 250 °C reasonable upper limits for electric submersible pumps: commercial units mostly
  run at or below 200–230 °C and 1000–1500 m, and lineshaft pumps are set at about 400–600 m. Still open: should pump
  capital cost depend on intake temperature and depth (K13)?
- **R8 (turbine).** _Decided:_ the wet-stage equation is corrected to DiPippo Eq. 5.15 (K1), and the dry-stage losses
  are carried into the wet stage (2.4). Carrying them raises the specific work of the binary cycle's water working fluid
  at 1 MPa by 0.3–2.2 % for 200–500 °C inlets.
- **R9 (parasitic basis).** Are GEOPHIRES's liquid-water plant correlations (Beckers, 2016) net or gross of in-plant
  parasitics such as air-cooled condenser fans and feed pumps (K9)? What derate should the gross cycle carry to be
  commensurate? The review's answer to R11 takes the two bases as commensurate; the source question stays open.
- **R10 (cycle design).** _Decided:_ the flash and working-fluid pressures stay at 1 MPa by default and are inputs
  (2.4, K19). The review's answer: for superheated steam at 10–20 MPa a plant would expand the steam at a higher
  admission pressure, or use a clean-steam reboiler at a higher pressure where brine chemistry or non-condensable
  gases call for isolation, as was evaluated for IDDP-1. The 1 MPa cycle is acceptable for screening as a
  conservative lower bound. At SHR-4's wellhead the flash converts 47 % of the exergy at 1 MPa. At 4 MPa the
  examples make 15–22 % more electricity, with a wetter turbine exhaust, but wellheads that are wetter, or below
  4 MPa, make less or nothing (2.4). A higher default would therefore fail runs that work today. _Not done:_ a
  cycle pressure chosen for each wellhead state, or one that follows the wellhead pressure as the reservoir
  declines. Is a pressure re-optimized over the plant lifetime a fair picture of a plant, or should the pressure
  be chosen once, for the initial wellhead?
- **R11 (plant policy).** _Decided:_ `correlation-first` is the default. It was `cycle-only`.
  - `cycle-only` is physically uniform but ignores GEOPHIRES's calibrated correlations.
  - `correlation-first` changes basis at the phase boundaries.
  - `best-output` removes those steps but compares gross-derated paths with net correlations.

  The review recommends `correlation-first` or `best-output` as the default for general use, because `cycle-only` does
  not serve pumped liquid wells such as SHR-6 (section 4), and would keep `cycle-only` for uniform thermodynamic
  studies. `correlation-first` is chosen over `best-output` because it assigns one plant to each wellhead state.
  `best-output` takes whichever admissible plant makes the most at each time step, and so compares gross output
  less a derate with net correlations (R9). SHR-4 keeps `cycle-only` by naming it. _Also decided:_ the wet double
  flash admits its steam at 4 MPa at most, as the review proposed (K10).
- **R12 (operating strategy).** The flow rate is held for the lifetime and the wellhead pressure declines (K7). Would
  you rather hold the wellhead pressure (letting the flow decline) or re-optimize periodically? GEOPHIRES's single flow
  rate per well is the constraint.
- **R13 (redrilling trigger).** Redrilling is triggered by a fractional drop (Maximum Drawdown) of the far-field
  reservoir output temperature, or of the heat that each kilogram of water takes from the reservoir (Redrilling Trigger
  Temperature 2), rather than of the wellhead temperature. Is either the right basis for a well whose wellhead
  temperature is governed by flashing?
- **R14 (validation).** Which field data would you consider sufficient to validate the model, and what acceptance
  criteria would you apply? Candidate data include IDDP-1, Kakkonda WD-1a, Larderello, Newberry, Utah FORGE, and
  flowing surveys of high-enthalpy wells. Are 4–8 solve points per history with linear interpolation (Figure 6)
  adequate, or should solve points concentrate where the reservoir declines fastest?

## 9 Reproducing the figures

The figures on this page are generated by `src/geophires_docs/generate_coupled_wellbore_docs_figures.py`. The
flowcharts are written as SVG. The physics plots solve the three examples with superhot-wellbore and CoolProp, which
takes about a minute.

```
python src/geophires_docs/generate_coupled_wellbore_docs_figures.py
```

## References

- Albertsson, A., Bjarnason, J.Ö., Gunnarsson, T. (2003). _IDDP Feasibility Report Part 3: Fluid Handling and
  Evaluation_. Iceland Deep Drilling Project.
- Al-Hussainy, R., Ramey, H.J. Jr., Crawford, P.B. (1966). The flow of real gases through porous media.
  _J. Pet. Technol._ 18(5), 624–636.
- Baumann, K. (1921). Some recent developments in large steam turbine practice. _J. Inst. Elect. Eng._ 59, 565–623.
- Beckers, K.F. (2016). _Low-temperature geothermal energy: systems modeling, reservoir simulation, and economic
  analysis_. Ph.D. dissertation, Cornell University.
- Bell, I.H., Wronski, J., Quoilin, S., Lemort, V. (2014). Pure and pseudo-pure fluid thermophysical property
  evaluation and the open-source thermophysical property library CoolProp. _Ind. Eng. Chem. Res._ 53(6), 2498–2508.
- Dichter, D.W. (2025). Water-based geothermal binary cycles. _Proceedings, 50th Workshop on Geothermal Reservoir
  Engineering_, Stanford University, SGP-TR-229.
- DiPippo, R. (2012). _Geothermal Power Plants: Principles, Applications, Case Studies and Environmental Impact_, 3rd
  ed. Butterworth-Heinemann.
- Gringarten, A.C., Witherspoon, P.A., Ohnishi, Y. (1975). Theory of heat extraction from fractured hot dry rock.
  _J. Geophys. Res._ 80(8), 1120–1124.
- Ingason, K., Kristjánsson, V., Einarsson, K. (2014). Design and development of the discharge system of IDDP-1.
  _Geothermics_ 49, 58–65.
- Nathenson, M. (1974). Flashing flow in hot-water geothermal wells. _J. Res. U.S. Geol. Surv._ 2(6), 743–751.
- Prats, M. (1961). Effect of vertical fractures on reservoir behavior: incompressible fluid case. _SPE Journal_ 1(2),
  105–118.
- Ramey, H.J. Jr. (1962). Wellbore heat transmission. _J. Petrol. Technol._ 14(4), 427–435.
- Scott, S.W. (2026). Thermo-hydraulic drivers of superhot geothermal well performance. _Geothermics_ 141, 103784.
  https://doi.org/10.1016/j.geothermics.2026.103784
- Shi, H., Holmes, J.A., Durlofsky, L.J., et al. (2005). Drift-flux modeling of two-phase flow in wellbores. _SPE
  Journal_ 10(1), 24–33.
- Swamee, P.K., Jain, A.K. (1976). Explicit equations for pipe-flow problems. _J. Hydraul. Div._ 102(5), 657–664.
- Tonkin, R.A., O'Sullivan, M.J., O'Sullivan, J.P. (2021). A review of mathematical models for geothermal wellbore
  simulation. _Geothermics_ 97, 102255.
- van Everdingen, A.F. (1953). The skin effect and its influence on the productive capacity of a well. _Trans. AIME_
  198, 171–176.
- Wagner, W., Pruß, A. (2002). The IAPWS formulation 1995 for the thermodynamic properties of ordinary water substance
  for general and scientific use. _J. Phys. Chem. Ref. Data_ 31, 387–535.
- Wagner, W., et al. (2000). The IAPWS industrial formulation 1997 for the thermodynamic properties of water and steam.
  _J. Eng. Gas Turbines Power_ 122, 150–184.
