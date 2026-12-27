# Third-Party Notices and Acknowledgments

This software is an independent, self-hostable open-source application licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**. See [LICENSE](LICENSE) for the full license text.

---

## 1. Zero Third-Party Runtime Dependencies

This project is designed to operate with **zero third-party runtime dependencies** and requires no external package manager, bundler, or framework runtime:

- **Python Standard Library**: Backend HTTP server, routing, authentication, cryptography helpers, file handling, XML/JSON parsing, and RSS/Atom feed parsing rely exclusively on the Python standard library.
- **SQLite (WAL mode)**: Local persistence uses Python's built-in `sqlite3` module configured in Write-Ahead Logging (WAL) mode.
- **Native ES Modules**: The browser frontend is written in standard HTML, CSS, and native ES module JavaScript with no third-party frontend framework or build-time bundler runtime.
- **Built-In Pure-Code Generators**:
  - Pure-code SVG QR code generator
  - Pure-code SVG 1D barcode generator
  - Pure-code RFC 5545 `.ics` calendar feed/export generator

No third-party runtime libraries are bundled in this repository.

---

## 2. Optional External Data and API Ecosystem

This software supports optional, user-configured integrations and format compatibility with external services and community standards. None of these integrations are required for core operation, and each is governed by its respective provider's terms of service, rate limits, and privacy policies:

- **Rebrickable API v3**: Optional set, part, color, and catalog metadata synchronization. Users must supply their own API key where required and comply with Rebrickable's Terms of Service and attribution requirements.
- **Brickset API v3**: Optional set metadata, release information, and catalog lookup. Users must supply their own API key and comply with Brickset's Terms of Service.
- **Brickognize**: Optional image-based part recognition integration. Images submitted by users are processed according to Brickognize's service terms and privacy policy.
- **BrickLink XML Format Compatibility**: Import and export support for BrickLink-compatible XML wanted lists and inventory formats. This software is not affiliated with BrickLink.
- **RSS / Atom Feeds**: Optional user-configured external news and release feed aggregation using standard RSS and Atom syndication formats.

---

## 3. Trademark Disclaimer

All product names, logos, brands, and trademarks referenced in this software, its documentation, or user-imported catalogs are the property of their respective owners:

- **LEGO®** is a registered trademark of the LEGO Group.
- **Unico**, **Sluban**, **Mega Bloks**, **CaDA**, **Cobi**, **Mould King**, and any other referenced construction-toy brand names, set numbers, or marks are trademarks or registered trademarks of their respective owners.

This software is an **independent, self-hostable open-source project**. It is **not affiliated with, sponsored by, authorized by, or endorsed by** the LEGO Group or any other trademark owner. References to brands and formats are solely for identification, cataloging, and interoperability purposes.
