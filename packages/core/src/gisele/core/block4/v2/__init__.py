"""Productive use v2: the catalogue of about thirty activities, the geography engine that scores
what a place could support, the seven community archetypes and a business case per activity.

A preview behind a switch on the productive page, default off. It reads block 2's twin,
block 3's households and block 4's layer one through their stored outputs and changes
none of them: with the switch off a run is byte-identical to one without v2. Every
figure it returns is a potential, never a forecast, and carries the PRODUSE sentence.
"""

CODE_VERSION = "block4v2/6"

POTENTIAL = "potential"
PRODUSE_SENTENCE = (
    '"Altogether, in the three studies electricity usage did hardly translate into higher '
    'firm profits in a measurable way" (PRODUSE, GIZ and ESMAP 2013, p.10, Benin, Ghana '
    "and Uganda)."
)
PRODUSE_COUNTERWEIGHT = (
    'The same page finds "some evidence indicating that electrification can lead to the '
    'creation of new firms", while "it is premature to claim that such firm creation occurs '
    'systematically".'
)
