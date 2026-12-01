# Third-party files

| File | Version | Source | License | sha256 (base64) |
|---|---|---|---|---|
| `model-viewer.min.js` | @google/model-viewer 4.4.0 | https://unpkg.com/@google/model-viewer@4.4.0/dist/model-viewer.min.js | Apache-2.0 (bundles Lit, BSD-3-Clause, and three.js, MIT) | `GLLnEQNapHBe4oFTClXcIzj/Be7T1wrhbVQQUoKnXtU=` |

Kept in the repo so Home's 3D car works offline at the demo. The script is inlined into
the component's HTML, because Streamlit's static serving sends `.js` as `text/plain`.
