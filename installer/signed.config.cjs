// The Windows installer, signed as STREETCODING LTD with Azure Artifact Signing (the account and certificate profile
// Code Meter uses: the owner's choice, 2026-12-02). No key or password: Microsoft signs each build for whoever is
// signed in, so first, in a shell:
//   az login --tenant 55b9578e-7dd7-44a3-8883-635e5bc944af --scope "https://codesigning.azure.net/.default"
// Needs the TrustedSigning PowerShell module and a .NET SDK. npm run dist stays unsigned, for quick builds and tests.
//   npm run dist:signed
const { build } = require('../package.json');

module.exports = {
  ...build,
  win: {
    ...build.win,
    azureSignOptions: {
      endpoint: 'https://neu.codesigning.azure.net/',
      codeSigningAccountName: 'codemeter-signing',
      certificateProfileName: 'codemeter-profile',
      timestampRfc3161: 'http://timestamp.acs.microsoft.com',
      publisherName: 'CN=STREETCODING LTD, O=STREETCODING LTD, L=London, C=GB',
    },
  },
};
