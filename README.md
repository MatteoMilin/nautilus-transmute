# nautilus-transmute

Right-click convert, compress and combine files in GNOME Files (Nautilus): images, video, audio, PDF and Office documents. Originals are never touched.

Select one or more files, right-click, and pick:

- **Convert to** another format
- **Reduce size**: Light, Medium or Strong
- **Combine into one PDF**, when several images or PDFs are selected

<p align="center">
  <img src="docs/menu.png" width="60%" alt="Right-click menu of a photo, with Convert to and Reduce size at the bottom">
  <img src="docs/convert-to.png" width="38%" alt="The Convert to submenu of a photo: PNG, WebP, AVIF, GIF, PDF">
</p>

The new file appears next to the original. Nothing is ever overwritten or deleted: if the name is taken, you get `photo (1).png`. The work runs in the background with a progress notification: Nautilus never freezes, and closing it doesn't stop the work.

## Convert to

| From                                           | To                                |
| ---------------------------------------------- | --------------------------------- |
| Images                                         | JPG, PNG, WebP, AVIF, GIF, PDF    |
| Animated GIFs                                  | the same, plus MP4 or WebM video  |
| Video                                          | MP4, WebM, MKV, MOV, GIF, MP3     |
| Audio                                          | MP3, M4A, Opus, OGG, FLAC, WAV    |
| Word, Excel, PowerPoint, LibreOffice, RTF, CSV | PDF, and the other office formats |
| PDF                                            | Word, PNG or JPG, text            |

Video and audio streams that already fit the new container are copied as they are: instant and lossless. Recording date and GPS position, album art and tags are kept.

PDF to Word rebuilds real paragraphs and tables, so the document can be edited. Scanned PDFs, being pictures of pages, come out as pictures.

## Reduce size

Makes a smaller copy named `name (reduced).ext`:

|                                      | Light                                         | Medium                                           | Strong                      |
| ------------------------------------ | --------------------------------------------- | ------------------------------------------------ | --------------------------- |
| Photos (JPG, WebP, AVIF)             | quality 85, at most 4096 px                   | quality 78, at most 2560 px                      | quality 70, at most 1600 px |
| PNG                                  | lossless                                      | 256 colours when it looks the same (screenshots) | same, at most 1920 px       |
| PDF                                  | images at 300 dpi                             | 150 dpi                                          | 100 dpi                     |
| Video                                | H.265, same resolution                        | H.265, at most 1080p                             | H.265, at most 720p         |
| Audio (MP3, M4A, OGG, Opus)          | 192 kbit/s                                    | 128 kbit/s                                       | 96 kbit/s                   |
| Word, Excel, PowerPoint, LibreOffice | the pictures inside, as photos and PNGs above |                                                  |                             |


- A copy that wouldn't be at least 5% smaller isn't kept: you get a notification saying the file is already as small as it gets.
- A JPEG already compressed more than the level asks for, and no bigger than its size limit, isn't re-encoded: it's only repacked losslessly.
- Photos keep their EXIF data: date, camera, **GPS position**. Videos keep their recording date and place, HDR, and their subtitles when the format stays the same. Mind the position before sharing.
- WebM videos become AV1 instead of H.265; video formats other than MP4, MOV, MKV and WebM become MP4.
- WAV and FLAC aren't **offered**: "Convert to" MP3 or Opus makes them several times smaller.
- Reducing a PDF invalidates its digital signatures.

## Installation

Needs GNOME Files 43 or later with nautilus-python, plus the programs behind the features you want. A menu entry whose program is missing just doesn't show up.

| What for                        | Arch                                                                          | Debian, Ubuntu                            | Fedora                                    |
| ------------------------------- | ----------------------------------------------------------------------------- | ----------------------------------------- | ----------------------------------------- |
| The extension itself (required) | `nautilus-python`                                                             | `python3-nautilus`                        | `nautilus-python`                         |
| Images                          | `imagemagick`                                                                 | `imagemagick`                             | `ImageMagick`                             |
| Video and audio                 | `ffmpeg`                                                                      | `ffmpeg`                                  | `ffmpeg` from RPM Fusion¹                 |
| Office documents                | `libreoffice-fresh`                                                           | `libreoffice`                             | `libreoffice`                             |
| PDF                             | `poppler` `ghostscript`                                                       | `poppler-utils` `ghostscript`             | `poppler-utils` `ghostscript`             |
| Better JPEG and PNG reduction   | `libjpeg-turbo` `pngquant` `oxipng`                                           | `libjpeg-turbo-progs` `pngquant` `oxipng` | `libjpeg-turbo-utils` `pngquant` `oxipng` |
| Notifications                   | `libnotify`                                                                   | `libnotify-bin`                           | `libnotify`                               |
| PDF to Word                     | `uv tool install pdf2docx` (or `pipx install pdf2docx`) on every distribution |                                           |                                           |

¹ Fedora's own `ffmpeg-free` lacks the x264 and x265 encoders used for MP4 and MOV video.

Then:

```sh
git clone https://github.com/MatteoMilin/nautilus-transmute.git
cd nautilus-transmute
./install.sh
nautilus -q
```

`install.sh` copies the extension into `~/.local/share/nautilus-python/extensions` and lists what's missing, with the command to install it.

Nautilus only loads extensions when it starts: `nautilus -q` closes it, and the menu entries are there the next time you open it. It closes every Nautilus window and may stop copies in progress, so let those finish first.

To update, `git pull`, run `./install.sh` again, then `nautilus -q`.

To remove it: `./install.sh --uninstall`, then `nautilus -q`.

## Command line

The menu runs these commands, which also work in a terminal:

```sh
cd ~/.local/share/nautilus-python/extensions
python3 -m nautilus_transmute convert webp ~/Pictures/*.png
python3 -m nautilus_transmute shrink medium ~/Videos/holidays.mp4
python3 -m nautilus_transmute combine ~/Documents/scan*.jpg
python3 -m nautilus_transmute check    # what works, what to install
```

## When something goes wrong

The notification shows the error. The full output of the failing tool is in `~/.cache/nautilus-transmute/errors.log`.

## License

[GPL-3.0](LICENSE)
