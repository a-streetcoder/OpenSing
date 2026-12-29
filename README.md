<h1 align="center">OpenSing</h1>

<p align="center">
  <a href="https://github.com/a-streetcoder/OpenSing/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/a-streetcoder/OpenSing?color=f5b82e&label=release"></a>
  <a href="https://github.com/a-streetcoder/OpenSing/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/a-streetcoder/OpenSing/total?color=f5b82e&label=downloads"></a>
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/github/license/a-streetcoder/OpenSing?color=f5b82e"></a>
  <img alt="Windows and macOS" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-142520">
  <a href="https://github.com/a-streetcoder/OpenSing/stargazers"><img alt="Bananas" src="https://img.shields.io/github/stars/a-streetcoder/OpenSing?color=f5b82e&amp;label=&amp;logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI+PHBhdGggZD0iTTIwIDIuNWwxLjYuNi0uNyAyLjFDMjIuOCA5IDIyIDE0LjYgMTguMiAxOC40IDE0LjYgMjIgOSAyMyA0LjIgMjEuMmwtMS43LS43LjYtMS41YzUuNi43IDEwLjQtMSAxMy4zLTQuMiAyLjgtMy4xIDMuNi03LjQgMi40LTExLjJ6IiBmaWxsPSIjZjViODJlIiBzdHJva2U9IiM3YTUyMDAiIHN0cm9rZS13aWR0aD0iMSIgc3Ryb2tlLWxpbmVqb2luPSJyb3VuZCIvPjxwYXRoIGQ9Ik0yMCAyLjVsMS42LjYtLjYgMS42LTEuNC0uNXoiIGZpbGw9IiM1YjNkMDAiLz48L3N2Zz4K"></a>
</p>

<p align="center"><b><a href="https://opensing.app">opensing.app</a></b></p>

<p align="center">
  <a href="https://opensing.app"><img src="docs/images/opensing-banner.png" width="820" alt="OpenSing. Open source. Open mic. Priya and Dave sing into bananas while Milo and Bea use microphones. Banana’s sold separately."></a>
  <br><a href="https://opensing.app">▶ Watch the 60-second video</a>
</p>

Karaoke parties from your own music. OpenSing turns the songs in your music folder into karaoke songs: it takes out the lead vocal, finds the lyrics and times every word. Guests join from their phones on the same Wi-Fi, and the words show on your TV.

## Download

Get the newest version from [Releases](https://github.com/a-streetcoder/OpenSing/releases/latest).

- **Windows 10 or 11** (64-bit). An NVIDIA graphics card, GTX 10 series or newer (RTX 50 series included), makes songs much faster.
- **Mac with Apple silicon.** Open the download and drag OpenSing to Applications.

The party opens in a minute or so on the first start, while what makes songs downloads in the background. If the download stops, it carries on where it was:

| Computer | First download |
|---|---|
| Mac with Apple silicon | about 3.3 GB |
| Windows, no NVIDIA card | about 3.5 GB |
| Windows, NVIDIA card | about 6.2 GB (RTX 50 series 6.7 GB) |

About 3.1 GB of that is the models, which OpenSing then shrinks to about half that on your disk. It happens once: OpenSing updates itself, on Windows and on a Mac.

## Add-ons

Most of OpenSing can be extended with add-ons, and none is installed to begin with. The Add-ons tab offers the ones in the [`addons`](addons) folder. There you can also add marketplaces you trust, or load an add-on from a folder while you build it.

**Ready for a party**

- [modal-maker](addons/modal-maker): makes songs on Modal's graphics cards instead of your computer, for a few cents a song
- [party-link](addons/party-link): guests join from anywhere, not only your Wi-Fi
- [live-reactions](addons/live-reactions): guests tap an emoji and it floats up the TV
- [lrc-songs](addons/lrc-songs): plays and writes songs with `.lrc` files of words
- 23 languages for admin, the TV and guests' phones, translated by an AI and marked Beta

**Examples to try, and to copy**

Each one is a small working add-on that shows a part of OpenSing you can build on. They are mostly bananas 🍌

| Part of OpenSing | Examples |
|---|---|
| Start here | [hello](examples/addons/hello), the smallest one that does something |
| No code, only data | [banana-pack](addons/banana-pack) (microphone presets, a song list), [banana-desk](addons/banana-desk) (a sound card's layout), [banana-language](addons/banana-language) (a language) |
| Finding and keeping songs | [banana-crate](addons/banana-crate) (a shared folder of finished songs), [banana-words](addons/banana-words) (a file type), [banana-twins](addons/banana-twins) (finds songs saved twice, with a library of its own) |
| Making songs | [banana-split](addons/banana-split) (separating the voices), [banana-credits](addons/banana-credits) (titles and singers), [banana-smoothie](addons/banana-smoothie) (cleaning up the tracks) |
| Microphones and sound | [tremolo](addons/tremolo) and [banana-tune](addons/banana-tune) (voice effects), [banana-limiter](addons/banana-limiter) (the whole mix), [banana-pitch](addons/banana-pitch) (scores the singers), [banana-room](addons/banana-room) (another room's speakers), [banana-mic](addons/banana-mic) (a pretend microphone) |
| The queue | [banana-bouncer](addons/banana-bouncer) (a rule for requests), [banana-votes](addons/banana-votes) (guests vote songs up), [banana-key](addons/banana-key) (a song's key), [banana-skip](addons/banana-skip) (a payment, in test money) |
| The TV | [banana-party](addons/banana-party) (a look, and ratings), [fireworks](addons/fireworks), [banana-welcome](addons/banana-welcome) (new singers), [banana-lounge](addons/banana-lounge) (music between songs), [banana-trivia](addons/banana-trivia) (the next song's artist, using the internet permission) |
| Guests' phones | [banana-catch](addons/banana-catch) (a game with pages of its own), [banana-bar](addons/banana-bar) (orders, behind a PIN) |
| The host's admin | [banana-folders](addons/banana-folders) (a card with settings), [banana-peel](addons/banana-peel) (a button on saved songs) |

- [How to build an add-on](docs/addons.md), or [the same on one page](docs/addons-for-assistants.md) to give an AI assistant
- [The roadmap](docs/addons-roadmap.md): what is built and what comes next

## Build

Node 22, then `npm install` and `npm run dist` (Windows) or `npm run dist:mac` (on a Mac).

## Licence

MIT, see [LICENSE](LICENSE). The bundled programs keep their own licences: see [THIRD_PARTY.md](THIRD_PARTY.md).

---

<p align="center">Made with 🍌 while bored</p>
