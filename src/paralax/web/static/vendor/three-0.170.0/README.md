# three.js 0.170.0 (vendored)

Used only by the Home office view (`static/office/office.js`). Core module only, no add-ons.

- Source: https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.min.js (npm package `three@0.170.0`)
- SHA-256: `08fd7545d13d2c7fb65ab691530a802dafefd638596501854f267d0fb13c39e7`
- Licence: MIT (`LICENSE` in this folder)
- 0.170.0 is the last single-file module build (later versions split into `three.core.js` + `three.module.js`).

Vendored rather than loaded from a CDN: the dashboard's Content-Security-Policy allows scripts from `'self'` only,
and the office must work offline and in tests. To upgrade, replace the file, update the hash above and the import
path in `office.js`.
