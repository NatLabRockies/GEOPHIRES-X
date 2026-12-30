
Changelog
=========

GEOPHIRES v3 (2023-2026)
------------------------

3.22
^^^^
3.22: `Coupled Wellbore Model (beta) <https://github.com/NatLabRockies/GEOPHIRES-X/pull/566>`__ | documentation: `Coupled Wellbore Model <https://softwareengineerprogrammer.github.io/GEOPHIRES/Coupled-Wellbore-Model.html>`__; `Gringarten Reservoir Model with Variable Heat Capacity <https://softwareengineerprogrammer.github.io/GEOPHIRES/Gringarten-Variable-Heat-Capacity-Reservoir-Model.html>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.22.5>`__

3.21
^^^^

3.21.5: `Speed up Multiple Parallel Fractures reservoir model (Reservoir Model 1) by computing Stehfest weights once per run <https://github.com/NREL/GEOPHIRES-X/pull/562>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.21.5>`__

3.21.2: `Add optional Calendar Year parameter for SAM-EM cash flow profile <https://github.com/NatLabRockies/GEOPHIRES-X/pull/546>`__; `Warn if non-boolean value given for boolean parameter <https://github.com/NatLabRockies/GEOPHIRES-X/pull/547>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.21.2>`__

3.21: `Rename Debt interest payment [construction] cash flow row to Capitalized interest [construction] <https://github.com/NatLabRockies/GEOPHIRES-X/pull/542>`__; `Construction Loan Up-Front Fee <https://github.com/NatLabRockies/GEOPHIRES-X/pull/540>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.21.0>`__ | **Changed:** The SAM Economic Models construction cash flow row ``Debt interest payment [construction] ($)`` has been renamed ``Capitalized interest [construction] ($)``, since it is interest capitalized into the debt balance and installed cost, not a cash payment. Code that reads cash flow rows by name must use the new name. See `the tracking issue <https://github.com/NatLabRockies/GEOPHIRES-X/issues/529>`__ for details. The new ``Construction Loan Up-Front Fee`` parameter's fee is paid by equity during construction (``Construction loan up-front fee [construction] ($)``) and capitalized into installed cost.

3.20
^^^^

3.20: `Fervo_Project_Cape-7 (500 MW EGS) and Fervo_Project_Cape-8 (100 MW) public release; Redrilling Learning Rate; Salvage Value Rate <https://github.com/NREL/GEOPHIRES-X/pull/535>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.20.1>`__ | **Changed:** SAM Economic Models default salvage value rate has been updated from 0.5 to 0.1.

3.19
^^^^

3.19: `Apply Surface Plant Capital Cost Adjustment Factor to provided Capital Cost for Power Plant for Electricity Generation <https://github.com/NatLabRockies/GEOPHIRES-X/pull/532>`__; `500 MW EGS Case Study Update (Fervo_Project_Cape-7); Depreciation Schedule (5-year MACRS) <https://github.com/NREL/GEOPHIRES-X/pull/531>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.19.0>`__  | **Changed:** Surface Plant Capital Cost Adjustment Factor is now applied when Capital Cost for Power Plant for Electricity Generation is provided, consistent with drilling and stimulation cost handling. See `the tracking issue <https://github.com/NatLabRockies/GEOPHIRES-X/issues/435>`__ for details.

3.18
^^^^

3.18: `Support Debt Tenor parameter <https://github.com/NatLabRockies/GEOPHIRES-X/pull/528>`__; `Ignore default Ending {End-Use} Sale Price if not provided <https://github.com/NatLabRockies/GEOPHIRES-X/pull/525>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.18.3>`__ | **Changed:** An ending sale price that is not explicitly provided no longer caps price escalation. See `the tracking issue <https://github.com/NatLabRockies/GEOPHIRES-X/issues/449>`__ for details.

3.17
^^^^

3.17: `Warn user if ORC is used with production temperature greater than 200 degrees C <https://github.com/NatLabRockies/GEOPHIRES-X/pull/517>`__; `Include indirect costs in vertical and lateral (non-vertical) section drilling costs <https://github.com/NatLabRockies/GEOPHIRES-X/pull/520>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.17.0>`__

3.16
^^^^

3.16.2: `Add Number of Multilateral Sections per Vertical Section parameter; Output Annual License Fees Etc in OPEX <https://github.com/NatLabRockies/GEOPHIRES-X/pull/518>`__  | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.16.2>`__

3.16: `Fix Beckers_et_al_2023_Tabulated_Database_Coaxial_sCO2_heat and CLGS Pump Power unit display <https://github.com/NREL/GEOPHIRES-X/pull/515>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.16.0>`__

3.15
^^^^

3.15.3: `Acre unit support (HIP-RA-X Reservoir Area) <https://github.com/NatLabRockies/GEOPHIRES-X/pull/512>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.15.3>`__

3.15: `Calculate S-DAC carbon revenue (BICYCLE); Reservoir Stimulation Capital Cost per Fracture Surface Area <https://github.com/NREL/GEOPHIRES-X/pull/510>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.15.2>`__ | **Changed:** S-DAC carbon revenue is now calculated. See `the tracking issue <https://github.com/NatLabRockies/GEOPHIRES-X/issues/341>`__ for details.

3.14
^^^^

3.14: `Well integrity parameterization to trigger redrilling; Drawdown Parameter Schedule; Input params CSV unit and comment parsing; State ITC Amount; SAM-EM Other Incentives and One-time Grants fix; Stimulation costs per well outputs <https://github.com/NatLabRockies/GEOPHIRES-X/pull/502>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.14.1>`__ | **Changed:** SAM Economic Models inputs with Other Incentives and One-time Grants Etc parameters now calculate Overnight Capital Cost and Total CAPEX correctly. See `the tracking issue <https://github.com/NatLabRockies/GEOPHIRES-X/issues/504>`__ for details.


3.13
^^^^

3.13.9: `Add hip-ra-x-result.json schema and HipRaXResult <https://github.com/NatLabRockies/GEOPHIRES-X/pull/499>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.13.9>`__

3.13.8: `Fix drilling cost types output unit conversion issue; Project Location (Latitude & Longitude); SHR Example 3 update <https://github.com/NatLabRockies/GEOPHIRES-X/pull/497>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.13.8>`__

3.13.5: `Fix CHP Electrical Plant Cost Allocation Ratio check for non-cogen end-use option with fixed Surface Plant Capital Cost. Add example_SHR-3. <https://github.com/NatLabRockies/GEOPHIRES-X/pull/496>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.13.5>`__

3.13: `SAM-EM: Support all End-Use Options (Direct-Use Heat and CHP/Cogeneration) and Absorption Chiller Surface Application <https://github.com/NatLabRockies/GEOPHIRES-X/pull/478>`__; `documentation <https://softwareengineerprogrammer.github.io/GEOPHIRES/SAM-EM_End-Uses-and-Surface-Applications.html>`__ |  `Project Red 2026 Update <https://github.com/softwareengineerprogrammer/GEOPHIRES/pull/145>`__; `documentation <https://softwareengineerprogrammer.github.io/GEOPHIRES/Fervo_Project_Red.html>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.13.4>`__

3.12
^^^^

3.12: `SAM Economic Models Carbon Credit Support <https://github.com/NatLabRockies/GEOPHIRES-X/pull/474>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.12.1>`__ | `documentation <https://softwareengineerprogrammer.github.io/GEOPHIRES/SAM-Economic-Models.html#carbon-revenue>`__ | **Changed:** Note that inputs with SAM Economic Models and carbon price/credit parameters will now calculate carbon revenue instead of ignoring carbon parameters. See documentation for details.


3.11
^^^^

3.11.27: `Data Center example; Output additional CAPEX modifiers <https://github.com/NatLabRockies/GEOPHIRES-X/pull/474>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.11.27>`__

3.11.25: `Royalty Rate Schedule & Royalty Supplemental Payments <https://github.com/NatLabRockies/GEOPHIRES-X/pull/472>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.11.25>`__ |  `documentation <https://softwareengineerprogrammer.github.io/GEOPHIRES/SAM-Economic-Models.html#royalties>`__ | **Changed:** The calculation for Royalty Holder Average Annual Revenue now averages over the entire project timeline (construction + operations) rather than just the operational phase. For projects with multi-year construction periods, this will result in a lower average value than in previous versions. See documentation for further details.

3.11.17: `Add Total CAPEX ($/kW) output for SAM-EM in Summary of Results category <https://github.com/NREL/GEOPHIRES-X/pull/470>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.11.17>`__

3.11.15: `SBT fixes + ULoop support <https://github.com/NatLabRockies/GEOPHIRES-X/pull/464>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.11.15>`__

3.11.13: `Fervo_Project_Cape-5: 500 MW EGS Modeled on Fervo Cape Station (2026 Update Public Release) <https://github.com/NatLabRockies/GEOPHIRES-X/pull/464>`__ | `documentation <https://softwareengineerprogrammer.github.io/GEOPHIRES/Fervo_Project_Cape-5.html>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.11.13>`__

3.11: `Fervo_Project_Cape-5: Multi-Year Construction & Reservoir Engineering (2026 Update Preview); SAM-EM Payback Period; SAM-EM ITC; User-Provided Reservoir Profile updates; SAM-EM MCY Levelized Metrics update <https://github.com/NatLabRockies/GEOPHIRES-X/pull/457>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.11.12>`__


3.10
^^^^

3.10.25: `Add Number of Injection Wells per Production Well parameter <https://github.com/softwareengineerprogrammer/GEOPHIRES/pull/119>`__

3.10: `SAM Economic Models: Multiple Construction Years; Number of Fractures per Stimulated Well parameter; Royalty Rate Escalation Start Year parameter <https://github.com/NREL/GEOPHIRES-X/pull/440>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.10.24>`__

3.9
^^^
3.9.65: `GEOPHIRES v3 User Manual, GEOPHIRES Project Tenets, example_SAM-Single-Owner-PPA PI/II pumping power <https://github.com/NREL/GEOPHIRES-X/pull/432>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.65>`__

3.9.64: `Update tooltip texts from theoretical basis <https://github.com/NREL/GEOPHIRES-X/pull/430>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.64>`__

3.9.62: `Change notifications, typo fixes, royalties example PI/II <https://github.com/NREL/GEOPHIRES-X/pull/429>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.62>`__

3.9.61: `Royalties <https://github.com/NREL/GEOPHIRES-X/pull/425>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.61>`__

3.9.54: `List parameter read fix <https://github.com/NREL/GEOPHIRES-X/pull/418>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.54>`__

3.9.53: `Gringarten-Stehfest Precision <https://github.com/NREL/GEOPHIRES-X/pull/417>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.53>`__

3.9.50: `HIP-RA-X Print Output to Console parameter <https://github.com/NREL/GEOPHIRES-X/pull/416>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.50>`__

3.9.49: `Fervo_Project_Cape-4 Stimulation Costs Update <https://github.com/NREL/GEOPHIRES-X/pull/414>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.49>`__

3.9.48: `Well diameter outputs, surface plant cost, non-SAM-EM Inflation costs during construction <https://github.com/NREL/GEOPHIRES-X/pull/412>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.48>`__

3.9.47: `Add-Ons support for SAM Economic Models <https://softwareengineerprogrammer.github.io/GEOPHIRES/SAM-Economic-Models.html#add-ons>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.47>`__

3.9.43: `Inflation costs <https://github.com/NREL/GEOPHIRES-X/pull/409>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.43>`__

3.9.40: `Redrilling costs fixup; Don't display incorrect SAM-EM ITC <https://github.com/NREL/GEOPHIRES-X/pull/405>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.40>`__

3.9.36: `Increase max exploration cost <https://github.com/NREL/GEOPHIRES-X/pull/403>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.36>`__

3.39.35: `Parameterize contingency <https://github.com/NREL/GEOPHIRES-X/pull/402>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.35>`__

3.9.34: `Parameterize indirect costs <https://github.com/NREL/GEOPHIRES-X/pull/401>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.34>`__

3.9.33: `Parameterize Reservoir Stimulation Capital Cost per well <https://github.com/NREL/GEOPHIRES-X/pull/399>`__, `Allow input parameters in CSV <https://github.com/NREL/GEOPHIRES-X/pull/398>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.33>`__

3.9.31: `Fix client cwd stashing regression <https://github.com/NREL/GEOPHIRES-X/pull/397>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.31>`__

3.9.29: `Move Getting Started to separate documentation page; MPF Gringarten name <https://github.com/NREL/GEOPHIRES-X/pull/396>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.29>`__

3.9.28: `Peaking Boiler Cost per kW; Increase allowed fractures; Honor Capital Cost for Power Plant; Client caching fix; Cape-4 laterals & res. vol.; Doublets parameter <https://github.com/NREL/GEOPHIRES-X/pull/394>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.28>`__

3.9.16: `Fervo Cape Station 500 MWe Update + 50 MWe SAM Example <https://github.com/NREL/GEOPHIRES-X/pull/389>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.16>`__

3.9.8: `Missing percent unit fixes <https://github.com/NREL/GEOPHIRES-X/pull/388>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.8>`__

3.9: `SAM Single Owner PPA Economic Model <https://softwareengineerprogrammer.github.io/GEOPHIRES/SAM-Economic-Models.html>`__ | `release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.9.7>`__

3.8
^^^

`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.8.14>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.7.23...v3.8.14>`__

Revenue & Cashflow Profile period output aligned with NREL convention used to calculate NPV.
See https://github.com/NREL/GEOPHIRES-X/discussions/344

3.8.6: Baseline well drilling cost curves updated to NREL's 2025 cost curve update:
Akindipe, D. and Witter. E. 2025. "2025 Geothermal Drilling Cost Curves Update". https://pangea.stanford.edu/ERE/db/GeoConf/papers/SGW/2025/Akindipe.pdf?t=1740084555.

Intermediate and ideal correlations retain existing values from GeoVision:
DOE 2019. "GeoVision" p. 163. https://www.energy.gov/sites/prod/files/2019/06/f63/GeoVision-full-report-opt.pdf.

3.7
^^^

`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.7.23>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.6.9...v3.7.23>`__

"Well depth (or total length, if not vertical)" output field renamed to "Well depth" per https://github.com/NREL/GEOPHIRES-X/issues/321

3.7.3: Heat to Power Conversion Efficiency output added.

3.7.5: Injection Well Drilling and Completion Capital Cost Adjustment Factor, if not provided, is now automatically set to the provided value of Well Drilling and Completion Capital Cost Adjustment Factor.

3.7.6: Fixes bugs pertaining to specifying non-CLGS laterals and display of per-lateral costs.

3.7.21:

1. Carbon Revenue Profile (CCUS Profile `replacement <https://github.com/NREL/GEOPHIRES-X/issues/141>`__) added to client result.

2. Electricity annual revenue profile data `issue <https://github.com/NREL/GEOPHIRES-X/issues/342>`__ resolved.

3.7.23: Surface Plant time series integration `fix <https://github.com/NREL/GEOPHIRES-X/pull/353>`__: production and revenue in the final year of project lifetime are now fully accounted for in results.

3.6
^^^

`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.6.9>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.5.7...v3.6.9>`__

Changes default output file path to the original working directory instead of the the GEOPHIRES module source directory (usually ``geophires-x`` or ``src/geophires_x``, depending on package installation type).
This affects:

1. Users who call GEOPHIRES as a script from a working directory outside of the module source directory and pass no output file argument or a non-absolute output file argument e.g. ``python ./geophires-x/GEOPHIRESv3.py my-input.txt``. In prior versions, the output file would have been generated at ``./geophires_x/HDR.out``; in v.3.6 it is generated at ``./HDR.out`` instead. (Users who call GEOPHIRES as a module – ``python -m geophires_x my-input.txt`` – will see no change since the module has always output relative to the working directory.)

2. Inputs with ``HTML Output File`` and/or ``Improved Text Output File`` parameters specified as non-absolute paths. The associated output files will now be generated relative to the working directory instead of the GEOPHIRES module source directory.


Affected users who do not want the new behavior can specify absolute output paths instead of relative ones e.g. ``python ./geophires-x/GEOPHIRESv3.py my-input.txt /home/user/my-geophires-project/geophires-x/HDR.out``
(Most users are expected to be unaffected.)

3.6.1: Fixed Internal Rate default value changed to 7% from 6.25% per https://github.com/NREL/GEOPHIRES-X/issues/301

3.6.3: Discount Rate and Fixed Internal Rate are now synonymous. If one is provided, the other's value will be automatically set to the same value.

3.5
^^^

`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.5.7>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.4.0...v3.5.7>`__

Milestone version for case studies, SHR temperatures, and other changes since 3.0.
An overview is given in the July 2024 NREL GEOPHIRES Workshop `Version 3.5 Announcement session recording <https://youtu.be/Bi_l6y6_LQk>`__.

3.5.3: SBT Reservoir Model (Slender Body Theory)

3.4
^^^

`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.4.0>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.3.0...v3.4.0>`__

Monte Carlo moved to dedicated module

3.3
^^^

`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.3.0>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.2.0...v3.3.0>`__

- Surface plant objectification. Note: some input values of ``End-Use Option`` will need to be updated to ``Plant Type``, see `SUTRAExample1.txt update for example <https://github.com/softwareengineerprogrammer/GEOPHIRES-X/commit/c7ded3dbf01577d9f92fe39ee8cc921e0cf4b9e2#diff-2defdec554de21ee27fb205f3418b138d8c55fa74ea49281f536e9453df4c973R30-R32>`__
- Introduction of HIP-RA-X



3.2
^^^
`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.2.0>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.1.0...v3.2.0>`__

Bug fixes

3.1
^^^
`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.1.0>`__ | `diff <https://github.com/NREL/GEOPHIRES-X/compare/v3.0.0...v3.1.0>`__

Internal changes to support unit testing


3.0: GEOPHIRES-X
^^^^^^^^^^^^^^^^
`release <https://github.com/NREL/GEOPHIRES-X/releases/tag/v3.0.0>`__

- New repository: https://github.com/NREL/GEOPHIRES-X (Originally https://github.com/NREL/python-geophires-x, renamed to GEOPHIRES-X 2023-12-15 per https://github.com/NREL/GEOPHIRES-X/issues/48.)
- Ported from `malcolm-dsider/GEOPHIRES-X <https://github.com/malcolm-dsider/GEOPHIRES-X>`__ and `softwareengineerprogrammer/python-geophires-x <https://github.com/softwareengineerprogrammer/python-geophires-x>`__ using `ionelmc/cookiecutter-pylibrary <https://github.com/ionelmc/cookiecutter-pylibrary/>`__.
- Releases now marked with tags/version metadata generated with ``bumpversion``

2.0 (2019)
----------

* `GEOPHIRES v2.0 </References/Beckers%202019%20GEOPHIRES%20v2.pdf>`__
* https://github.com/NREL/GEOPHIRES-v2
* https://www.nrel.gov/docs/fy18osti/70856.pdf


1.0 (2013)
------------

* `GEOPHIRES v1 </References/Beckers%202013%20GEOPHIRES%20v1.pdf>`__


Versioning Notes
----------------

GEOPHIRES 3.0 (GEOPHIRES-X) and subsequent releases use `semantic versioning <https://en.wikipedia.org/wiki/Software_versioning#Semantic_versioning>`__.
Major, minor, and notable patch versions are documented above.
You may also be interested in viewing the list of all PRs merged into the repository `here <https://github.com/NREL/GEOPHIRES-X/pulls?q=is%3Apr+is%3Amerged+>`__.

Each semantic version has a corresponding tag, the full list of which can be viewed `here <https://github.com/NREL/GEOPHIRES-X/tags>`__.
The patch version displayed on the package badge in the README and patch versions explicitly mentioned in this changelog are always suitable for public consumption;
but note that not all patch version tags in the list are meant for public consumption
as intermediate internal-only patch versions are sometimes introduced during the development process.
(Improved designation and distribution of releases for public consumption may eventually be addressed by
`publishing to PyPI <https://github.com/NREL/GEOPHIRES-X/issues/117>`__ and/or use of
`GitHub releases <https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases>`__.)

Change Notifications
--------------------
To receive email notifications of changes:

1. Create or log in to your GitHub account.
2. Go to the `GEOPHIRES Change Announcements Discussion <https://github.com/NREL/GEOPHIRES-X/discussions/428>`__.
3. Click the Subscribe button in the Notifications section in the right panel.
