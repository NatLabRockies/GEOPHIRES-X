# Campus heating and absorption cooling

Use End-Use Option 2 and Power Plant Type 10 with the native project economics. Heat Allocation to Chiller accepts 0 to 100 percent and defaults to 50. The allocation stays constant while the wellfield's heat production varies over time.

At each modeled time point, the chiller receives the specified share of extracted heat and direct heating receives the remainder. Direct delivery equals its allocation times End-Use Efficiency Factor. Cooling equals the chiller allocation times Absorption Chiller COP times End-Use Efficiency Factor. Both annual deliveries use the existing time-series integration and Utilization Factor. The production profiles show extraction, both allocations, and both useful products in MW and GWh/year.

Set Starting and Ending Heat Sale Price and Starting and Ending Cooling Sale Price in dollars per kWh. Use the same starting and ending price for a fixed tariff or avoided purchase cost. Each operating year earns the two tariffs on useful deliveries. The cash flow charges common exploration, wells, gathering, and pumping once. The existing thermal equipment correlation applies to the peak heat handled by both branches, including heat supplied to the chiller. Incremental chiller capital and maintenance costs follow the installed cooling capacity unless entered explicitly. For the reported product levelized costs, project costs are allocated in proportion to each branch's share of geothermal heat. SAM Single Owner financing does not currently model this combined plant.

The single-lateral tabulated AGS surface plant supports heat or electricity as its product. Select a reservoir and surface plant that support the combined split when modeling a heating and cooling project. S-DAC-GT requires on-site electricity generation for its capture process, so thermal-only inputs with capture enabled raise an input error.

In the campus example, 60% of the heat drives a chiller with a COP of 0.70. Year one supplies 32.3328 GWh of heating and 33.9494 GWh of cooling. At $40/MWh and $60/MWh the combined gross value is approximately $3.33 million. The revenue and cash flow profile lists the two revenue streams and project expenses.

Run the example from the repository root with GEOPHIRES-X installed. Supply absolute paths to the simulator module. In PowerShell:

~~~powershell
python -m geophires_x.GEOPHIRESv3 (Resolve-Path tests/examples/example_campus_heating_cooling.txt) "$PWD/campus.out"
~~~
