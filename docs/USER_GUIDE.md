**English** | [Türkçe](tr/KULLANIM_KILAVUZU.md)

# Brickin User Guide

**Brickin** is a self-hosted, multi-brand building-brick inventory platform for tracking parts, sets, missing pieces, acquisition sources, loans, valuations, and buildability. The default UI branding is fully customizable in **Settings → Branding & Appearance**.

---

## 1. Navigation & Main Views

Brickin uses a single-page tab layout with URL hash routing so you can bookmark or share any view directly:

| Navigation Item | Hash | Purpose |
|---|---|---|
| **Summary** | `#summary` | KPI dashboard, multi-currency portfolio summary, brand breakdown, Quick Guide, and Community News (RSS). |
| **Parts** | `#parts` | Loose, set-linked, and unknown-set part inventory, photos, provenance/FX, and bulk label printing. |
| **Sets** | `#sets` | Registered sets, completeness, EoL lifecycle, PDF manuals, set comparison, and linked part breakdown. |
| **Missing** | `#missing` | Missing part tracking, compatible spare substitutes, and BrickLink Wanted List XML export. |
| **Tracking** | `#tracking` | Three sub-tabs: **Loans** (`#tracking/loans`), **Calendar** (`#tracking/calendar`), and **Removal / Archive History** (`#tracking/removals`). |
| **Reports** | `#reports` | Four built-in reports: **Purchases**, **Set Valuation**, **Inventory**, and **Loans & Removals**. |
| **LDraw / Studio** | `#ldraw` | Full-page `.ldr`, `.mpd`, and Studio `.io` BOM analyzer with interactive 3D preview and tray export. |
| **Settings** | `#settings` | Full-page Settings Console (opened via the **Settings** button in the top bar). |

### Top Bar Controls
- **Brand Logo / Title:** Click to return to **Summary** (`#summary`).
- **Language Switcher (`TR` / `EN`):** Switches the active session language immediately.
- **Install App:** Appears when your browser supports PWA installation.
- **Active Warehouse Switcher:** Switch between warehouses you belong to (visible when multiple warehouses exist or in Multi-User mode).
- **Account Button & Sign Out:** Shown in Multi-User mode to jump to **Account & Profile** or sign out.
- **Settings:** Opens the full-page Settings Console (`#settings`).

---

## 2. Summary (`#summary`)

The **Summary** tab gives an interactive overview of your active warehouse:

- **KPI Cards:** Displays counts for **Part Entries**, **Total Parts in Stock** (showing *on hand · on loan* when items are loaned out), **Total Registered Sets**, **Complete Sets**, **Incomplete Sets**, **Unknown-Set Entries**, **Unknown-Set Part Qty**, **Open Missing Parts**, and **Items on Loan** (highlighting overdue loans). Clicking any KPI card jumps directly to the corresponding tab with the matching filter applied.
- **Portfolio Summary** *(visible to roles with `View Prices, Sales & Invoices` permission)*:
  - Shows **Total Cost**, **Current Value**, **Profit / Loss**, **Avg. / Piece**, **Parts Cost**, and **Lifecycle (EoL)** breakdown pills.
  - **Dual-Value FX Hint:** When items were purchased in foreign currencies with a recorded purchase exchange rate, Brickin displays both the value at the current exchange rate and a **Recorded rate** sub-line (`Recorded rate: ...`) for **Total Cost** and **Profit / Loss**.
  - Click **Refresh Rates** to fetch the latest rates from your configured provider.
- **Summary by Brand & Part Quantity by Brand:** Dynamically calculated table and bar chart grouped by brand.
- **Quick Guide & Community News (RSS):** Collapsible accordions at the bottom of the page. When RSS is enabled in **Settings → Integrations**, **Community News (RSS)** lets you search headlines, filter by source, **Refresh**, or click **Manage Feeds**.

---

## 3. Parts (`#parts`)

Manage individual brick entries in the **Parts** tab.

### Adding & Editing Parts (`+ New Part` / `Edit`)
- **Set Connection:** Choose one of three modes:
  - **Belongs to Set:** Links the part to a registered set under **Linked Set**. If the part's brand differs from the linked set's brand, Brickin displays a cross-brand mismatch warning and asks for confirmation before saving.
  - **Loose / Single Part:** Independent spare or bulk parts.
  - **Unknown (Unspecified Set):** Parts whose origin set has not been identified yet.
- **Identification & Classification:** Enter **Record ID** (auto-generated if blank), **Brand**, **Part Code**, **Part Name / Description**, **Barcode (EAN-13 / SKU)** (with **Generate Barcode** for a unique local EAN-13), **Color Family** & **Color Detail / Shade**, **Compatibility System**, **Category**, **Current Qty**, **Target Qty**, **Storage Location**, and **Condition**.
- **Catalog Auto-Fill:** If Rebrickable or Brickset is enabled in **Settings → Integrations**, click **Auto-Fill** next to **Part Code** to populate metadata automatically.
- **Photos & AI Recognition:** Upload a **Part Photo (Optional)** (compressed client-side to WebP or JPEG). If **Brickognize AI Part Recognition** is enabled, click **Identify from Photo** to detect the part code and name and click **Apply** on a candidate.
- **Source / Acquisition Info & FX Details:** Optionally record **Source Type** (`Purchase`, `Gift`, `Found`, `Trade`), **Acquisition Date**, seller/person, **Purchase Price**, **Currency**, **Purchase Rate** (when currency differs from your **Base Currency**), **Verify Historical Rate**, **Source Notes**, and a **Receipt / Invoice Image (Optional)**.

### Filtering, Bulk Actions & `Tools ▾`
- Press `/` anywhere outside an input field to focus the search box (`Search part code, barcode, name, color, or location...`).
- Filter by **All Brands**, **All Color Families**, **All Categories**, and **All Set Connections**.
- Use row checkboxes to select parts; open **Tools ▾** to **Print Label** (in **Label Printing Studio**) or **Export CSV** (`/api/export/parts.csv`). Click **Clear Selection** to deselect.
- Click **Remove / Loan** on a row to either record a temporary loan or remove/archive units (including permanent deletion with `DELETE` confirmation).

---

## 4. Sets (`#sets`)

Track complete or partial building-brick sets in the **Sets** tab.

- **Adding & Editing Sets (`+ New Set` / `Edit`):** Record **Set Code**, **Brand**, **Barcode (EAN-13)**, **Set Name**, **Theme / Series**, **Year**, **Catalog Part Count**, **Completeness** (`Complete`, `Missing Parts`, `Built`, `Disassembled / Mixed Parts`), **Box / Manual** status, **Compatibility System**, **Storage Location**, **Current Value**, **Lifecycle (EoL)** (`Active`, `Retiring Soon`, `Retired (EoL)`, `Rumored`, `Unknown`), and **Source / Acquisition Info**.
- **Digital Building Manual:** Under **Digital Building Manual (Optional)**, upload a PDF manual (up to 7 MB) or provide an **External Manual URL**.
- **Set Details (`Details`):** View full set metadata, open the PDF or external manual, inspect **Linked Parts** and **Related Missing Parts** breakdowns, and access **External Ecosystem Links** (when enabled).
- **Set Comparison (`Compare`):** Select **2 to 4** sets using the row checkboxes and click **Compare** to view a side-by-side table of photos, brand, theme, piece counts, completeness, EoL status, purchase price, current value, profit/loss, and price per piece.
- **`Tools ▾` Menu:** **Print Label** for selected sets or **Export CSV** (`/api/export/sets.csv`).

---

## 5. Missing (`#missing`)

Track missing pieces for sets or general builds in the **Missing** tab.

- **Adding Missing Parts (`+ New Missing Part`):** Link to a **Related Set** (or `UNKNOWN — Unknown Set / General`), specify **Brand**, **Part Code**, **Part Name / Description**, **Color Family** & **Color Detail / Shade**, **Missing Qty**, **Procurement Status** (`Missing / Searching`, `Ordered`, `Found / Completed`, `Substituted with Spare`), **Priority** (`High`, `Medium`, `Low`), and **Notes**. Brickognize photo identification is also available in the modal.
- **Compatible Substitutes:** When matching spare parts exist in your inventory (including **Cross-Brand Compatible** matches), a **Substitutes (N)** button appears. Click it to inspect compatible parts in stock and optionally click **Mark as Substituted with Spare**.
- **Quick Actions:** Click **Found** to mark a missing part as `Found / Completed` with today's date, **Edit**, or **Delete**.
- **BrickLink Wanted List XML:** Open **Tools ▾** and click **Export BrickLink XML** (`/api/export/missing_bricklink.xml`, enabled via **Settings → Integrations**) or **Export CSV** (`/api/export/missing.csv`).

---

## 6. Tracking (`#tracking`)

The **Tracking** tab organizes temporary movements and permanent removals across three sub-tabs:

1. **Loans (`#tracking/loans`):**
   - Lists active and returned loans for parts and sets, showing **Loan Type** (`Loaned to Person` or `Temporary Location`), **Quantity**, **Loan Date**, **Expected Return Date**, **Return Date**, and status badges (**On Loan**, **Overdue**, **Returned**).
   - Click **Mark Returned** to return items to available stock, **Delete** to remove the loan record, or **.ics Calendar** to download an RFC 5545 calendar reminder (with a 1-day prior alarm) for loans with an expected return date.
2. **Calendar (`#tracking/calendar`):**
   - Displays a Monday-first monthly calendar grid color-coded by **Overdue**, **Expected Return**, and **Returned**, alongside an **Upcoming & Overdue Returns** agenda with quick **Details**, **Mark Returned**, and `.ics` download buttons.
3. **Removal / Archive History (`#tracking/removals`):**
   - Records items removed from active inventory (`Broken / Discarded`, `Gifted`, `Lost / Missing`, `Sold`, `Traded`).
   - For **Traded** removals, Brickin supports **Trade Counterpart (Out <-> In)** links to incoming inventory records.
   - Click **Restore to Inventory** on an archived removal to return the item to active stock.

---

## 7. Reports (`#reports`)

The **Reports** tab provides four built-in, filterable reports with **Refresh**, **Export CSV**, and **Print** actions:

1. **Purchases (`#reports/purchases`):** *(Requires `View Prices, Sales & Invoices` permission)* Filter by **From Date**, **To Date**, **Brand**, **Item Type** (`Set` / `Part`), and **Currency**. Displays **Summary by Currency**, **Summary by Brand**, and a detailed **Purchases List** comparing **Recorded Base** vs. **Current Base** totals.
2. **Set Valuation (`#reports/valuation`):** *(Requires `View Prices, Sales & Invoices` permission)* Filter by **Brand** and **EOL Status**. Displays **Breakdown by EOL Status** and **Set Valuation List** with **Purchase (Base)**, **Current Value (Base)**, **Profit / Loss**, **Profit / Loss %**, and **Cost / Piece**.
3. **Inventory (`#reports/inventory`):** Filter by **Brand** and **Location** (including `Unassigned`). Displays **Inventory by Location** and **Sets with Missing Parts**.
4. **Loans & Removals (`#reports/loans`):** Filter by **Status** (`Active`, `Overdue`, `Returned`), **From Date**, and **To Date**. Displays **Loans List** and **Removals List** (including trade indicators).

---

## 8. LDraw / Studio (`#ldraw`)

Analyze buildability of digital models against your active warehouse inventory in the full-page **LDraw / Studio** workspace (`#ldraw`):

1. **Upload & Settings:** Choose a `.ldr`, `.mpd`, or Studio `.io` file (up to 5 MB), select **Color Match Mode** (**Exact Color**, **Color Family**, or **Any Color**), and click **Analyze**.
2. **2-Column Workspace:**
   - **Left Column — 3D Preview:** Interactive offline-first WebGL 1.0 renderer (with automatic 2D `<canvas>` fallback). Drag to orbit, scroll to zoom, use `+` / `-` / **Reset**, toggle **Original** vs. **Stock** availability colors, and scrub the **Layer** slider to inspect build layers step by step.
   - **Right Column — BOM & Buildability:** Displays the **Buildability** percentage bar, **Required** / **Available** / **Missing** KPIs, **Warnings**, a **Show missing only** filter, and the part-by-part BOM table.
3. **Actions:**
   - Click **Add Missing to List** to batch-add all missing BOM parts to the **Missing** tab.
   - Click **Export Inventory .ldr Tray** to download an `.ldr` tray file of your inventory parts.

---

## 9. Multi-Warehouse & Storage Locations

Manage multiple isolated inventories and storage locations under **Settings → Warehouse & RBAC** (`#settings/warehouse`):

- **My Warehouses:** View all warehouses you belong to, **Switch** the active warehouse, or **Create New Warehouse** (name + optional description). Owners can rename or delete a warehouse (as long as more than one warehouse remains).
- **Storage Locations Accordion:** Inside the active warehouse row, expand the **Storage Locations** accordion to add flat shelf, bin, or slot codes (e.g., `RACK-A1` — `Red Parts`). Selecting a saved location on a part or set automatically syncs its **Storage Location** text; updating a location name/code syncs all linked records.
- **Warehouse Members & RBAC (Multi-User Mode):** Owners can add existing users or create accounts inline with **Owner**, **Editor**, or **Viewer** roles, and configure the **Role × Feature Visibility Matrix** across 8 permissions (`View Prices, Sales & Invoices`, `Manage Parts, Sets, Missing & Photos`, `Create, Return & Delete Loans`, `Export CSV & BrickLink XML`, `Import Excel (.xlsx)`, `Print Labels Studio`, `Manage Lookups & Custom Color Shades`, `Manage Integrations, RSS & Label Templates`).

---

## 10. Label & Barcode/QR Studio

Print custom box, drawer, and item labels using native SVG graphics—no external services required.

- **Label Printing Studio:** Select rows in **Parts** or **Sets** and click **Tools ▾ → Print Label**. Choose **Item Label** or **Box / Drawer Label**, pick a **Label Template**, set **Copies** and **Skip Stickers** (for partially used A4 sheets), toggle **Visible Fields**, customize **Custom Text Content** using tokens (`{code}`, `{id}`, `{storage}`, `{brand}`, `{qty}`, `{name}`), and click **Print**.
- **Supported Barcode Symbologies:**
  - **QR Code (2D):** Encodes hybrid lookup tokens (`part:...`, `set:...`, `box:...`).
  - **Code 128 (USB Alphanumeric):** Compact 1D barcode ideal for USB scanners.
  - **Code 39 (Industrial):** Standard alphanumeric 1D barcode.
  - **EAN-13 (13-Digit):** 13-digit retail/local barcode. If selected items lack a valid EAN-13, use **Generate Missing Barcodes** directly in the studio.
  - **No Barcode:** Text/photo-only labels.
- **Managing Templates:** Configure A4/US Letter sheets (e.g., Tanex TW-2024 3×8) or thermal rolls (`62×29 mm`, `100×50 mm`) under **Settings → Label Templates**.
- **USB Barcode Scanner Support:** Brickin listens for rapid keyboard-wedge scanner input ending with `Enter` when no input field is focused, automatically opening the matching part/set details or filtering the matching box.

---

## 11. Excel & External Imports (`#settings/data`)

Manage bulk data in **Settings → Data & Import**:

- **Excel (`.xlsx`) Template & Import:**
  1. Click **Download Sample Excel Template (.xlsx)** to get a clean, formula-free workbook with **Sets**, **Parts Inventory**, and **Missing Parts** sheets.
  2. Choose **Import Mode**: **Merge with existing inventory (Recommended)** or **Overwrite all existing data** (requires acknowledging the warning and typing `RESET`).
  3. Select your `.xlsx` file and click **Upload & Import**.
- **Import from Other Platforms (One-Way Local Import):**
  - Supports **Auto-detect**, **BrickLink XML (.xml / .bsx)**, **Rebrickable CSV (Sets / Parts)**, **Brickset CSV**, and **Brickfact CSV** (up to 5 MB, processed locally).
  - Choose **Existing Record Strategy** (**Skip existing** or **Merge**), pick your file, click **Preview** to inspect counts and sample records, and then click **Import Now**.

---

## 12. Full-Page Settings Console (`#settings`)

The Settings Console is organized into 11 sections in the left sidebar (filtered by your role and permissions):

- **Account & Profile (`#settings/account`):** Update display name, email, and password (or upgrade from Local Mode to Multi-User Mode).
- **Warehouse & RBAC (`#settings/warehouse`):** Manage warehouses, **Storage Locations** accordion, members, and the RBAC matrix.
- **General (`#settings/general`):** Set **Primary / Default Language**, **Base Currency**, **Active Currencies (ISO 4217)**, **Exchange Rate Provider** (**Frankfurter / ECB**, **CBRT (Central Bank of Turkey)**, or **Manual (Fixed Rate)**), and **Public Registration** (in Multi-User mode).
- **Lists (`#settings/lists`, also `#lists`):** Manage dropdown reference values (`Brands`, `Categories`, `Set Connection`, `Condition`, `Set Completeness`, `Box / Manual`, `Procurement Status`, `Priority`, `Source Type`, `Removal Reason`, `Loan Type`, `Compatibility System`) and **Color Shades (Linked to Color Family)** via a category dropdown and live filter search. System defaults are locked (`System`); custom values support multi-language labels.
- **Branding & Appearance (`#settings/branding`):** *(Platform Admin)* Customize **Brand / Platform Name**, localized **Tagline / Subtitle** and **Trademark Disclaimer**, **Primary Theme Color**, **Custom Brand Logo / Icon**, and footer operator/contact links.
- **Admin & Backup (`#settings/admin`):** *(Platform Admin)* View system overview KPIs, manage users and warehouses, toggle **Allow Public Registration**, and perform **SQLite Backup** (**Download Backup (.db)** / **Restore from Backup** — *available on desktop view only*).
- **Integrations (`#settings/integrations`):** Toggle local tools (**LEGO / BrickLink / Rebrickable / Brickset Quick Links**, **BrickLink Wanted List (.xml) Export**, **Printable Box / Shelf Labels**) and external services (**Rebrickable v3**, **Brickset v3**, **Brickognize AI**, **Community News Feed (RSS / Atom)**) and configure API keys.
- **RSS & External Search (`#settings/feeds`):** Add/edit/toggle **RSS / Atom Feeds** and **External Search Providers** (with `{code}`, `{query}`, `{set_num}` placeholders).
- **Label Templates (`#settings/labels`):** Create, duplicate, preview, and set default sheet or roll label templates.
- **Data & Import (`#settings/data`):** Excel `.xlsx` template/import and external platform imports.
- **About & License (`#settings/about`):** View GNU AGPL-3.0 license, third-party notices, trademark disclaimers, and data portability formats.

---

## 13. Mobile & PWA Usage

- **Install as an App (PWA):** On supported mobile and desktop browsers, click **Install App** in the top bar (or use your browser's *Add to Home Screen* / *Install* menu) for a standalone app experience.
- **Offline Read-Only Mode:** Brickin's service worker caches core assets and API GET responses. When offline, an informational banner appears (*"You are offline — showing cached data in read-only mode. An internet connection is required to make changes."*). Viewing cached inventory continues to work; saving edits, uploads, or imports requires an active connection.
- **Desktop-Only Admin Backup/Restore:** For safety, **Download Backup (.db)** and **Restore from Backup** under **Settings → Admin & Backup** are restricted to desktop viewports; mobile viewports display a notice instead.
