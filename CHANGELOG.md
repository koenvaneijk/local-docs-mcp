# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.2] - 2026-11-27

### Fixed
- **Black console window on background sync (Windows):** Tesseract no longer flashes a terminal window when the tray runs OCR in the background. Both Tesseract invocations now launch with `CREATE_NO_WINDOW` (via a shared `_run_tesseract` helper).

## [0.4.1] - 2026-11-27

### Changed
- Docs: setup instructions now target **Local Chat** (⚙ Settings → MCP Servers → + Add Server) instead of Goose Desktop; intro, requirements, tray notes and the upgrading note updated to match.

### Added
- `local_docs_mcp.__version__` (0.4.1), mirroring the other local-search toolkits.
