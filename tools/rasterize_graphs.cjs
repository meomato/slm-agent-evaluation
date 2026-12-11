/* Convert only the requested generated SVG figures; no installation or report generation. */
const path = require('node:path');
const modulePath = process.argv[2];
const files = process.argv.slice(3);
if (!modulePath || !files.length) throw Error('Usage: node rasterize_graphs.cjs SHARP_MODULE SVG_FILE...');
const sharp = require(modulePath);
(async () => {
  for (const file of files) {
    if (path.extname(file).toLowerCase() !== '.svg') throw Error('Expected generated SVG figure');
    const target = file.slice(0, -4) + '.png';
    await sharp(file, {density: 144}).png().toFile(target);
  }
  console.log(JSON.stringify({png_figures: files.length}));
})().catch(error => {console.error(error); process.exit(1);});
