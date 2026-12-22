# Third-party software

The OpenSing installers bundle these programs, unchanged. Each keeps its own licence.

| Program | Licence | Source |
|---|---|---|
| Python 3.13 (python-build-standalone) | PSF License | https://github.com/astral-sh/python-build-standalone |
| Electron, with the Node.js inside it | MIT | https://github.com/electron/electron, https://github.com/nodejs/node |
| Wrangler and workerd | MIT / Apache-2.0 | https://github.com/cloudflare/workers-sdk |
| FFmpeg 9.1, Windows (FFmpeg-Builds, LGPL shared build: ffmpeg.exe, ffprobe.exe and the FFmpeg libraries, `*.dll`, beside them, with its LICENSE.txt) | LGPL-3.0-or-later (built with --enable-version3) | https://github.com/BtbN/FFmpeg-Builds, https://ffmpeg.org/download.html |
| FFmpeg 9.1, Mac (Martin Riedl's build) | GPL-3.0-or-later | https://ffmpeg.martin-riedl.de, https://git.martin-riedl.de/ffmpeg/build-script, https://ffmpeg.org/download.html |
| Microsoft Visual C++ runtime (Windows) | Microsoft redistributable licence | https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist |

The pages use uqr (MIT, `public/uqr.js`) for the join code and intl-messageformat (BSD-3-Clause, with MIT parts, `public/intl-messageformat.js`) for their messages.

FFmpeg is a separate program that OpenSing runs; it is not part of OpenSing's own code. Its full licence texts are at https://ffmpeg.org/legal.html. On request, we provide the exact FFmpeg source used for a release.

On first start, OpenSing installs Python packages (PyTorch, audio-separator and others) from PyPI and downloads models from their authors' pages. Those keep their own licences. One of them, sounddevice (MIT), carries PortAudio (MIT) built with Steinberg's ASIO interface, which the voice mix uses to reach sound cards on Windows. ASIO is a trademark of Steinberg Media Technologies GmbH.
