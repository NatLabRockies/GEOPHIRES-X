.. raw:: html

    <style type="text/css">
        a.image-reference {
            max-width: 66%;
        }

        a.image-reference > img, a.image-reference > img:active {
            max-width: 100%;
        }

        a.image-reference {
          display: block;
          margin: auto;
          align-content: center;
        }

    </style>

# SAM Economic Models: End Uses and Surface Applications

[SAM Economic Models](SAM-Economic-Models.html) support a variety of geothermal end-use options and surface applications.

See the [Theoretical Basis for GEOPHIRES End-use options documentation](Theoretical-Basis-for-GEOPHIRES.html#enduse-options)
for details on the underlying physical simulation mechanics.

## Electricity

For pure electricity generation configurations, SAM Economic Models calculate standard project finance metrics,
including a nominal Levelized Cost of Electricity (LCOE).

### Examples:

1. [example_SAM-single-owner-PPA](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA): 50 MWe
1. [example_SAM-single-owner-PPA-6_carbon-revenue](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-6_carbon-revenue): Electricity with Carbon Credits

See [SAM Economic Models documentation](SAM-Economic-Models.html#examples) for additional electricity examples.

## Direct-Use Heat

Direct-use heat configurations evaluate pure thermal energy extraction, reporting financial viability via the nominal
Levelized Cost of Heat (LCOH) in $/MMBTU.
Heat revenue is modeled as capacity payment revenue and included as the `Heat revenue ($)` cash flow line item.

### Grid Electricity Consumption and Cash Flow Reporting

In GEOPHIRES, pure direct-use heat and cooling configurations
typically require parasitic pumping power purchased from the grid. The cost of this grid electricity is calculated
and fully accounted for within GEOPHIRES' baseline OPEX calculations prior to executing the SAM financial engine.

Because these costs are injected directly into the fixed O&M parameters passed to SAM, SAM's native grid-purchase
mechanisms are bypassed. Consequently, the specific cash flow line items for `Electricity from grid (kWh)`,
`Electricity to grid net (kWh)`, and `Electricity purchase ($)` are intentionally removed from the final SAM cash flow profile report.
This prevents the display of default zero values, which could otherwise mislead analysts into assuming parasitic power
costs were omitted.

### Examples:

1. [example_SAM-single-owner-PPA-8_heat](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-8_heat): Direct-Use Heat

## Cogeneration

Combined Heat and Power (CHP) end-uses simulate both electricity and direct-use heat generation.
The model outputs allocated metrics for both product streams, including `Electricity CAPEX ($/kWe)`, `Heat CAPEX ($/kWth)`, LCOE, and LCOH.

*Schematic of a GEOPHIRES Combined Heat and Power (CHP) Topping Cycle. High-temperature geofluid first drives electricity generation in the upstream power plant before residual heat is extracted for direct-use applications prior to reinjection:*

![](_images/chp-topping-diagram.png)

### CHP Cost Allocation Ratio

To separate the levelized costs of electricity and heat, GEOPHIRES utilizes the `CHP Electrical Plant Cost Allocation Ratio`.
When calculating the levelized metrics, the total present value of annual costs includes not only CAPEX, but also OPEX,
taxes, and debt service. By applying a CAPEX-derived allocation ratio to this total present value, the model
mathematically forces the assumption that thermal OPEX and financing burdens scale exactly proportionally to thermal CAPEX.
If the electrical power plant has a high O&M burden and the direct-use heat component has a relatively low O&M burden,
applying the CAPEX ratio to the total PV will artificially inflate the LCOH and artificially lower the LCOE.
Analysts should be aware of this proportional scaling approximation when evaluating granular CHP OPEX profiles.

### Injection Temperature and CHP Topping Cycles

In GEOPHIRES, adjusting the `Injection Temperature` for a Cogeneration Topping Cycle will affect the amount of direct-use heat produced, but it will **not** affect electricity production.

This is the physically correct behavior. In a topping cycle, the geofluid flows sequentially: it first passes through the power plant (which extracts heat to generate electricity and rejects the fluid at a calculated thermodynamic exhaust temperature), and then passes through the direct-use application (which extracts the residual heat down to the user-defined `Injection Temperature`).

Because the power plant sits upstream, its electricity production is governed entirely by the production temperature and its own exhaust temperature. Lowering the `Injection Temperature` simply increases the temperature delta across the downstream direct-use application, yielding more heat without altering the upstream power cycle.

### Examples:

1. [example_SAM-single-owner-PPA-7_chp](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-7_chp): Combined Heat and Power (CHP): Cogeneration Topping Cycle
1. [example_SAM-single-owner-PPA-7b_chp-cc](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-7b_chp-cc): Combined Heat and Power (CHP): Carbon Credits
1. [example_SAM-single-owner-PPA-7c](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-7c): Combined Heat and Power (CHP): Carbon Credits with fixed Surface Plant Capital Cost
1. [example_SAM-single-owner-PPA-7d_chp-bottoming](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-7d_chp-bottoming): Combined Heat and Power (CHP): Cogeneration Bottoming Cycle
1. [example_SAM-single-owner-PPA-7e_chp-parallel](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-7d_chp-parallel): Combined Heat and Power (CHP): Cogeneration Parallel Cycle

## Absorption Chiller (Cooling)

Cooling applications via absorption chillers are supported, providing a nominal Levelized Cost of Cooling (LCOC) in
$/MMBTU. Cooling revenue is modeled as capacity payment revenue and included as the `Cooling revenue ($)` cash flow line item.
Like Direct-Use Heat, parasitic electricity requirements are factored into the baseline OPEX prior to
SAM execution.

### Examples:

1. [example_SAM-single-owner-PPA-9_cooling](https://gtp.scientificwebservices.com/geophires?geophires-example-id=example_SAM-single-owner-PPA-9_cooling): Cooling (Direct-Use Heat with Absorption Chiller Surface Application)

## Heat pumps, district heating and storage

Set `Economic Model, 5` and `End-Use Option, 2`. GEOPHIRES simulates the equipment and passes annual sales and expenses to SAM Single Owner. The heat tariff applies to heat delivered to customers. The same customer deliveries form the denominator of nominal LCOH, including in a year with a zero sale price. Selecting `Royalty Revenue Basis, Heat` applies the contract to the eligible deliveries below. The heat production credit appears separately. For district heating it uses geothermal deliveries under either royalty election.

| Application | Customer sales | Heat eligible for royalties | Operating purchases |
|---|---|---|---|
| Heat pump (type 6) | Useful heat at the outlet of the heat pump | Useful outlet heat | Compressor electricity and well-pumping electricity, each at the purchase tariff |
| District heating (type 7) | All heat supplied to meet network demand | Geothermal deliveries by default, or all customer heat under the contract election | Well-pumping electricity and boiler fuel. Boiler fuel input is the peaker's useful output divided by its efficiency. Network capital and maintenance remain in the project costs. |
| Reservoir thermal energy storage (type 8, reservoir model 7) | Heat supplied to meet positive SUTRA customer demand | Recovered storage heat delivered to customers | Charging heat, well-pumping electricity and auxiliary boiler fuel |

When `Royalty Revenue Basis` includes heat, set `District Heating Royalty Basis` to the number or label in the table. It applies only to district heating. A district selling 100 GWh at $50/MWh earns $5 million under either election. With 80 GWh of geothermal deliveries, 20 GWh from an auxiliary boiler, and a 4% royalty, the annual payments are:

| District Heating Royalty Basis | Eligible sales | Annual royalty |
|---|---:|---:|
| 1 (Geothermal heat, default) | $4,000,000 | $160,000 |
| 2 (All customer heat) | $5,000,000 | $200,000 |

Set `District Heating Royalty Basis, All customer heat` to include boiler deliveries. The SAM cash-flow report shows annual deliveries by source and the purchases included in fixed O&M. The component rows are explanatory and already included in the SAM totals.

### Storage charging and discharge

`Storage Charging Heat Price` specifies the purchase price of heat injected, in USD/kWh. Its default is zero. Each SUTRA heat-budget interval contributes its actual charging energy and its pump electricity to operating costs. In a discharge interval, the customer buys recovered heat up to the requested load. The auxiliary boiler meets any remaining load. Surplus recovery and injected heat earn no sales revenue or royalty. The model uses the supplied SUTRA simulation and a single heat-sale tariff. The operating profile must span the financing lifetime.

The native SUTRA LCOH calculation also uses metered customer deliveries. It converts both capital and annual operating costs to dollars before discounting. This corrects a historical scale error in which annual operating costs expressed in thousands of dollars were added to capital expressed in millions. Boiler capacity uses peak useful thermal power. The original SUTRA example now reports 6.96 cents/kWh.

### Worked examples

- [Heat-pump royalty input](../tests/examples/example_SAM_heat_pump_royalties.txt) and [case report](../tests/examples/example_SAM_heat_pump_royalties.out).
- [District-heating royalty input](../tests/examples/example_SAM_district_heating_royalties.txt) and [case report](../tests/examples/example_SAM_district_heating_royalties.out).
- [SUTRA storage royalty input](../tests/examples/example_SAM_storage_royalties.txt) and [case report](../tests/examples/example_SAM_storage_royalties.out).
