// After packaging, before signing: workerd's own bin folder goes (#135). On the Mac, workerd's installer makes
// bin/workerd a hardlink to the 151 MB program, and the packager copies it as a second file, which files' "!" patterns
// can't stop. OpenSing never runs it: Wrangler finds the program in the platform's package (workerd/lib/main.js).
const fs = require('node:fs');
const path = require('node:path');

exports.default = async ({ appOutDir, electronPlatformName, packager }) => {
  const resources = electronPlatformName === 'darwin'
    ? path.join(appOutDir, `${packager.appInfo.productFilename}.app`, 'Contents', 'Resources')
    : path.join(appOutDir, 'resources');
  const bin = path.join(resources, 'app', 'node_modules', 'workerd', 'bin');
  if (!fs.existsSync(path.join(resources, 'app', 'node_modules', 'workerd', 'lib', 'main.js'))) throw new Error(`workerd isn't where after-pack.cjs looks: ${bin}`);
  fs.rmSync(bin, { recursive: true, force: true });
};
