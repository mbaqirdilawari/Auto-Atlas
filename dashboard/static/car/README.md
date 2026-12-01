# Home's 3D car

`suv.glb` is the SUV from Kenney's Car Kit 3.1 (https://kenney.nl/assets/car-kit),
CC0 (see `Kenney-License.txt`), copied unchanged. It refers to an outside texture
(`Textures/colormap.png`) that isn't kept here: `components.clay_glb` removes the
texture references when the model is loaded and makes every material one clay color
(#D3D1C7), as docs/dashboard_design.md asks ("drop the color textures").

`suv-poster.png` is the first frame of the same view (rendered by model-viewer, 1232 x 680),
shown while the 3D car loads.
