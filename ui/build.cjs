const fs = require('node:fs')
require('esbuild').buildSync({
  entryPoints: ['src/main.jsx'], bundle: true, minify: true,
  legalComments: 'external', outfile: 'dist/panel.js'
})
fs.copyFileSync('src/index.html', 'dist/index.html')
