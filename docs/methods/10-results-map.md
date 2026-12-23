# 10. Results map

One map of the layers a study stored. It computes nothing.

The site outline and the grid near it, buildings by type, homesteads, meters,
public facilities, water points, roads, mapped power lines, survey sections,
businesses, demand by 100 m square, candidate plots, the power house, the
medium-voltage line, low-voltage feeders, service drops, pole transformers, the
buildings the network leaves out and hazards can be shown, faded or hidden,
along with the background layers of step 2. Pointing at a feature shows one
line on what it is. A list under the map gives, for each layer, what it holds,
where it comes from and the page that explains it. The source is given for the
layer, not for each figure.

Poles, voltage, losses, and demand by building or by class are not layers of
this map.

There are two sets of supply and network layers, one for each view, and the page
says which one is drawn.

Only the layers the study holds are listed. A layer the study couldn't make is
left off, and no reason is shown. Layers the study stored that the map does not
draw are listed apart, each with the step that wrote it and its file.

## Code

`packages/web/src/pages/resultsMap.tsx` (`RESULT_LAYERS`, `available`),
`packages/web/src/pages/storedLayers.tsx` (`useStoredLayers`, `notDrawn`),
`packages/api/src/gisele/api/layer_index.py` (`manifest`)
