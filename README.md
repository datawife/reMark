# Remarkable

### A Fully Featured Markdown Editor for Linux

Remarkable is an open source Markdown Editor for Linux.
You can download the latest version from the [project site](https://remarkableapp.github.io/linux.html).
It is also available on the [AUR](https://aur.archlinux.org/packages/remarkable/).

![Remarkable](http://remarkableapp.github.io/images/main_screenshot.png)
![Remarkable Syntax Highlighting](http://remarkableapp.github.io/images/syntax_highlighting.png)

### Features

Remarkable has many features including:

- Live Preview with Synchronized Scrolling
- Syntax Highlighting
- GitHub Flavored Markdown Support
- HTML and PDF Export
- MathJax Support
- Dialogs for adding images, links and tables
- Styles
- Custom CSS Support
- Keyboard Shortcuts

Check out the [homepage](https://remarkableapp.github.io/linux.html) for more details and [screenshots](https://remarkableapp.github.io/linux/screenshots.html).

### Linux Mint 22.3 / Ubuntu Noble

The `1.97` fork keeps GTK 3, GtkSourceView 3, WebKitGTK 4.1 and Python 3.
Documents are held in independent `Gtk.Notebook` tabs and command-line/file
manager requests are forwarded through a single `Gtk.Application` instance.
Rendered blocks carry source-line metadata: throttled editor scrolling follows
those blocks in WebKit, and clicking the preview locates and highlights source.
The toolbar uses theme symbolic icons, while the generated application logo is
flat neon green (`#39FF14`) and black.
Settings and the ten most recent files are JSON in
`$XDG_CONFIG_HOME/remarkable/settings.json` (normally
`~/.config/remarkable/settings.json`). Legacy `~/.remarkable` settings are
migrated once with `ast.literal_eval`; application data is never parsed with
`eval`.

Remarkable does not create or color title-bar controls. It uses the standard
GTK window decoration supplied by Muffin/Cinnamon, so minimize, maximize,
close controls and their colors follow the active Linux Mint theme.

#### Build the native `.deb`

On Linux Mint 22.3 or Ubuntu 24.04:

```sh
sudo apt update
sudo apt install python3 python3-bs4 python3-gi python3-lxml python3-markdown \
  python3-pdfkit gir1.2-gtk-3.0 gir1.2-gtksource-3.0 \
  gir1.2-webkit2-4.1 wkhtmltopdf
SOURCE_DATE_EPOCH=1753880400 ./debian/build-deb.sh
```

The result is `dist/remarkable_1.97_all.deb`. Install and remove it with:

```sh
sudo apt install ./dist/remarkable_1.97_all.deb
sudo apt remove remarkable
```

The package builder stages only Remarkable-owned paths below `/usr/bin`,
`/usr/lib/python3/dist-packages`, `/usr/share/remarkable`, and the standard
application/icon locations. No Snap is built.

### Keyboard Shortcuts


|Action|Key|
|--|--|
|Bold|Ctrl+B|
|Copy|Ctrl+C|
|Cut|Ctrl+X|
|Export HTML|Ctrl+Shift+E|
|Export PDF|Ctrl+E|
|Find|Ctrl+F|
|Fullscreen|F11|
|Heading 1|Ctrl+1|
|Heading 2|Ctrl+2|
|Heading 3|Ctrl+3|
|Heading 4|Ctrl+4|
|Highlight|Ctrl+Shift+H|
|Insert Horizontal Rule|Ctrl+H|
|Insert Image|Ctrl+Shift+I|
|Insert Link|Ctrl+L|
|Insert Table|Ctrl+Shift+T|
|Insert Timestamp|Ctrl+T|
|Italic|Ctrl+I|
|New File|Ctrl+N|
|Open File|Ctrl+O|
|Paste|Ctrl+V|
|Quit|Ctrl+Q|
|Redo|Ctrl+Shift+Z|
|Save File|Ctrl+S|
|Save File As|Ctrl+Shift+S|
|Strikethrough|Ctrl+D|
|Undo|Ctrl+Z|
|Zoom In|Ctrl+Plus|
|Zoom Out|Ctrl+Minus|
