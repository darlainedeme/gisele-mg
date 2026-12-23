# Calibration scripts

Scripts that produce or check defaults the engine carries: block 3's take-up curve and service
levels, who connects in a recorded study, and the productive-use catalogue and its criteria.

Block 3 reads household attributes through an interface
(`gisele.core.block3.households.HouseholdSource`), so a household library built from survey data can
be plugged in without touching the decision code. No survey microdata is in this repository.
