# Third-party components

The project's own code and assets are under the MIT License (`LICENSE`). These bundled parts keep
their own licenses:

| Component | Files | License |
|-----------|-------|---------|
| Watch Face Format validator ([google/watchface](https://github.com/google/watchface)) | `tools/wff-validator.jar` | Apache License 2.0 (`LICENSE-APACHE-2.0.txt`) |
| Roboto font (Google) | `tools/fonts/Roboto-*.ttf` | Apache License 2.0 (`LICENSE-APACHE-2.0.txt`) |
| Gradle wrapper | `gradle/wrapper/`, `gradlew`, `gradlew.bat` | Apache License 2.0 (`LICENSE-APACHE-2.0.txt`) |
| Aurebesh AF Canon font ([AurekFonts](https://aurekfonts.github.io)) | `src/main/res/font/aurebesh_canon.otf` | CC0 1.0 (public domain) |

`tools/wff-validator.jar` is the unmodified validator build and bundles these libraries, whose license
and notice texts it carries inside (`META-INF/LICENSE`, `META-INF/NOTICE`, `license/`, `license.html`,
`unicode-license.txt`):

| Library | License |
|---------|---------|
| Apache Xerces, Apache XML Commons (including W3C DOM and SAX APIs) | Apache License 2.0; W3C Software License; SAX public domain |
| ICU4J (IBM) | ICU License; Unicode License |
| Eclipse Web Tools Platform (XPath 2.0 processor) | Eclipse Public License, source at [eclipse.org/webtools](https://www.eclipse.org/webtools/) |
| CUP parser runtime (`java_cup`) | CUP License (permissive, MIT-style) |

## Trademarks

This is an unofficial fan project. It is not affiliated with, endorsed or sponsored by Lucasfilm Ltd.
or The Walt Disney Company. Star Wars and related names are trademarks of Lucasfilm Ltd.
