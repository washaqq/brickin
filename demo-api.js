(function (globalScope) {
  "use strict";

  var STORAGE_KEY = "brickin_demo_db_v1";
  var DEFAULT_BASE_RATES = {
    USD: 1.0,
    EUR: 0.92,
    GBP: 0.79,
    TRY: 36.5,
  };

  var COLOR_FAMILIES = [
    "white",
    "black",
    "gray",
    "red",
    "orange",
    "yellow",
    "green",
    "blue",
    "purple",
    "pink",
    "brown_tan",
    "transparent",
    "metallic_pearl",
    "multicolor_other",
  ];

  var DEFAULT_LOOKUPS_RAW = {
    Brands: [
      "LEGO",
      "Unico",
      "Mega Bloks",
      "Mega Construx",
      "Sluban",
      "Cobi",
      "CaDA",
      "Mould King",
      "BlueBrixx",
      "Wange",
      "Qman",
      "Xingbao",
      "Kazi",
      "Other",
    ],
    "Compatibility System": [
      "Standard / System",
      "Duplo / Large Block",
      "Mini / Micro",
      "Technic",
      "Other",
    ],
    Categories: [
      "Brick",
      "Plate",
      "Tile",
      "Slope",
      "Technic",
      "Minifigure",
      "Window / Door",
      "Wheel / Vehicle",
      "Plant / Accessory",
      "Other",
    ],
    "Set Connection": [
      "Belongs to Set",
      "Loose / Single Part",
      "Unknown (Unspecified Set)",
    ],
    Condition: ["Very Good", "Good", "Worn", "Broken / Damaged"],
    "Set Completeness": [
      "Complete",
      "Missing Parts",
      "Built",
      "Disassembled / Mixed Parts",
      "Sealed Box",
    ],
    "Box / Manual": ["Box + Manual", "Manual Only", "Box Only", "None"],
    "Procurement Status": [
      "Missing / Searching",
      "Ordered",
      "Found / Completed",
      "Substituted with Spare",
    ],
    Priority: ["High", "Medium", "Low"],
    "Source Type": ["Purchase", "Gift", "Found", "Trade", "Other"],
    "Removal Reason": [
      "Broken / Discarded",
      "Gifted",
      "Lost / Missing",
      "Sold",
      "Traded",
      "Other",
    ],
    "Loan Type": ["Loaned to Person", "Temporary Location"],
  };

  var PROTECTED_LOOKUPS = {
    "Set Connection": {
      "Belongs to Set": true,
      "Loose / Single Part": true,
      "Unknown (Unspecified Set)": true,
    },
    "Set Completeness": {
      Complete: true,
      "Missing Parts": true,
    },
    "Procurement Status": {
      "Missing / Searching": true,
      Ordered: true,
      "Found / Completed": true,
    },
  };

  var DEFAULT_RSS_FEEDS = [
    {
      id: "newelementary",
      name: "New Elementary",
      url: "https://follow.it/newelementary/rss",
      enabled: true,
    },
    {
      id: "brothersbrick",
      name: "The Brothers Brick",
      url: "https://www.brothers-brick.com/feed/",
      enabled: true,
    },
    {
      id: "jaysbrickblog",
      name: "Jay's Brick Blog",
      url: "https://jaysbrickblog.com/feed/",
      enabled: true,
    },
    {
      id: "thebrickfan",
      name: "The Brick Fan",
      url: "https://www.thebrickfan.com/feed/",
      enabled: true,
    },
  ];

  var DEFAULT_SEARCH_PROVIDERS = [
    {
      id: "bricklink_part",
      name: "BrickLink",
      url_template: "https://www.bricklink.com/v2/catalog/catalogitem.page?P={code}",
      scope: "part",
      builtin: true,
      enabled: true,
    },
    {
      id: "bricklink_set",
      name: "BrickLink",
      url_template: "https://www.bricklink.com/v2/catalog/catalogitem.page?S={set_num}",
      scope: "set",
      builtin: true,
      enabled: true,
    },
    {
      id: "brickowl",
      name: "BrickOwl",
      url_template: "https://www.brickowl.com/search/catalog?query={query}",
      scope: "both",
      builtin: true,
      enabled: true,
    },
    {
      id: "rebrickable_part",
      name: "Rebrickable",
      url_template: "https://rebrickable.com/parts/{code}/",
      scope: "part",
      builtin: true,
      enabled: true,
    },
    {
      id: "rebrickable_set",
      name: "Rebrickable",
      url_template: "https://rebrickable.com/sets/{set_num}/",
      scope: "set",
      builtin: true,
      enabled: true,
    },
    {
      id: "brickset_part",
      name: "Brickset",
      url_template: "https://brickset.com/parts/design-{code}",
      scope: "part",
      builtin: true,
      enabled: true,
    },
    {
      id: "brickset_set",
      name: "Brickset",
      url_template: "https://brickset.com/sets/{set_num}",
      scope: "set",
      builtin: true,
      enabled: true,
    },
  ];

  var DEFAULT_LABEL_TEMPLATES = [
    {
      id: "tanex_tw2024",
      name: "Tanex TW-2024 (A4 3x8 · 70x37 mm)",
      paper_mode: "sheet",
      page_width_mm: 210.0,
      page_height_mm: 297.0,
      label_width_mm: 70.0,
      label_height_mm: 37.0,
      columns: 3,
      rows: 8,
      margin_top_mm: 0.5,
      margin_left_mm: 0.0,
      gap_x_mm: 0.0,
      gap_y_mm: 0.0,
      font_size_pt: 8.5,
      show_border: true,
      barcode_type: "qr",
      show_qr: true,
      qr_size_mm: 16.0,
      fields: {
        brand_header: false,
        photo: true,
        brand_code: true,
        name: true,
        color: true,
        qty: true,
        storage: true,
        category: false,
        custom_text: false,
      },
      custom_text: "",
      is_default: true,
    },
    {
      id: "thermal_62x29",
      name: "Thermal 62x29 mm",
      paper_mode: "roll",
      page_width_mm: 62.0,
      page_height_mm: 29.0,
      label_width_mm: 62.0,
      label_height_mm: 29.0,
      columns: 1,
      rows: 1,
      margin_top_mm: 1.0,
      margin_left_mm: 1.0,
      gap_x_mm: 0.0,
      gap_y_mm: 2.0,
      font_size_pt: 8.0,
      show_border: true,
      barcode_type: "qr",
      show_qr: true,
      qr_size_mm: 14.0,
      fields: {
        brand_header: false,
        photo: false,
        brand_code: true,
        name: true,
        color: true,
        qty: true,
        storage: true,
        category: false,
        custom_text: false,
      },
      custom_text: "",
      is_default: false,
    },
  ];

  var DEFAULT_BRANDING = {
    brand_name: "Brickin Demo",
    tagline_tr: "LEGO, Unico ve diğer yapı blokları için parça, set, eksik parça, kaynak ve emanet yönetimi",
    tagline_en: "Parts, sets, missing pieces, acquisition sources, and loan tracking for LEGO, Unico, and other building blocks",
    taglines: {
      en: "Parts, sets, missing pieces, acquisition sources, and loan tracking for LEGO, Unico, and other building blocks",
      tr: "LEGO, Unico ve diğer yapı blokları için parça, set, eksik parça, kaynak ve emanet yönetimi",
    },
    theme_color: "#d92323",
    logo_photo_id: "",
    logo_url: "",
    operator_name: "Brickin Interactive Demo",
    contact_email: "",
    social_url: "https://github.com/washaqq/brickin",
    disclaimer_tr: "LEGO®, Unico, Sluban, Mega Bloks ve diğer tüm marka adları ilgili sahiplerinin tescilli markalarıdır. Bu platform bağımsızdır ve söz konusu markalarla resmi bir bağlantısı yoktur.",
    disclaimer_en: "LEGO®, Unico, Sluban, Mega Bloks, and all other brand names are registered trademarks of their respective owners. This platform is independent and not affiliated with or endorsed by them.",
    disclaimers: {
      en: "LEGO®, Unico, Sluban, Mega Bloks, and all other brand names are registered trademarks of their respective owners. This platform is independent and not affiliated with or endorsed by them.",
      tr: "LEGO®, Unico, Sluban, Mega Bloks ve diğer tüm marka adları ilgili sahiplerinin tescilli markalarıdır. Bu platform bağımsızdır ve söz konusu markalarla resmi bir bağlantısı yoktur.",
    },
  };

  var ALL_PERMISSIONS = {
    view_prices_invoices: true,
    manage_inventory: true,
    manage_loans: true,
    export_data: true,
    import_data: true,
    print_labels: true,
    manage_lookups: true,
    manage_integrations: true,
  };

  var LDRAW_COLORS = {
    0: { name: "Black", hex: "#05131D", alpha: 1, family: "black" },
    1: { name: "Blue", hex: "#0055BF", alpha: 1, family: "blue" },
    2: { name: "Green", hex: "#237841", alpha: 1, family: "green" },
    3: { name: "Dark Turquoise", hex: "#008F9B", alpha: 1, family: "blue" },
    4: { name: "Red", hex: "#C91A09", alpha: 1, family: "red" },
    5: { name: "Dark Pink", hex: "#C870A0", alpha: 1, family: "pink" },
    6: { name: "Brown", hex: "#583927", alpha: 1, family: "brown_tan" },
    7: { name: "Light Gray", hex: "#9BA19D", alpha: 1, family: "gray" },
    8: { name: "Dark Gray", hex: "#6D6E5C", alpha: 1, family: "gray" },
    9: { name: "Light Blue", hex: "#B4D2E3", alpha: 1, family: "blue" },
    10: { name: "Bright Green", hex: "#4B9F4A", alpha: 1, family: "green" },
    14: { name: "Yellow", hex: "#F2CD37", alpha: 1, family: "yellow" },
    15: { name: "White", hex: "#FFFFFF", alpha: 1, family: "white" },
    19: { name: "Tan", hex: "#E4CD9E", alpha: 1, family: "brown_tan" },
    25: { name: "Orange", hex: "#FE8A18", alpha: 1, family: "orange" },
    27: { name: "Lime", hex: "#BBE90B", alpha: 1, family: "green" },
    36: { name: "Trans-Red", hex: "#C91A09", alpha: 0.65, family: "transparent" },
    41: { name: "Trans-Light Blue", hex: "#AEEFEC", alpha: 0.65, family: "transparent" },
    46: { name: "Trans-Yellow", hex: "#F5CD2F", alpha: 0.65, family: "transparent" },
    47: { name: "Trans-Clear", hex: "#FCFCFC", alpha: 0.55, family: "transparent" },
    70: { name: "Reddish Brown", hex: "#582A12", alpha: 1, family: "brown_tan" },
    71: { name: "Light Bluish Gray", hex: "#A0A5A9", alpha: 1, family: "gray" },
    72: { name: "Dark Bluish Gray", hex: "#6C6E68", alpha: 1, family: "gray" },
    272: { name: "Dark Blue", hex: "#0A3463", alpha: 1, family: "blue" },
    297: { name: "Pearl Gold", hex: "#AA7F2E", alpha: 1, family: "metallic_pearl" },
    320: { name: "Dark Red", hex: "#720E0F", alpha: 1, family: "red" },
  };

  var LDRAW_PART_DIMS = {
    "3001": { name: "Brick 2 x 4", dims: [80, 24, 40], studs: true },
    "3002": { name: "Brick 2 x 3", dims: [60, 24, 40], studs: true },
    "3003": { name: "Brick 2 x 2", dims: [40, 24, 40], studs: true },
    "3004": { name: "Brick 1 x 2", dims: [40, 24, 20], studs: true },
    "3005": { name: "Brick 1 x 1", dims: [20, 24, 20], studs: true },
    "3010": { name: "Brick 1 x 4", dims: [80, 24, 20], studs: true },
    "3020": { name: "Plate 2 x 4", dims: [80, 8, 40], studs: true },
    "3021": { name: "Plate 2 x 3", dims: [60, 8, 40], studs: true },
    "3022": { name: "Plate 2 x 2", dims: [40, 8, 40], studs: true },
    "3023": { name: "Plate 1 x 2", dims: [40, 8, 20], studs: true },
    "3024": { name: "Plate 1 x 1", dims: [20, 8, 20], studs: true },
    "3068": { name: "Tile 2 x 2", dims: [40, 8, 40], studs: false },
    "3069": { name: "Tile 1 x 2", dims: [40, 8, 20], studs: false },
    "3070": { name: "Tile 1 x 1", dims: [20, 8, 20], studs: false },
    "3039": { name: "Slope 45 2 x 2", dims: [40, 24, 40], studs: true },
    "3040": { name: "Slope 45 2 x 1", dims: [20, 24, 40], studs: true },
    "6141": { name: "Plate Round 1 x 1", dims: [20, 8, 20], studs: true },
    "4073": { name: "Plate Round 1 x 1", dims: [20, 8, 20], studs: true },
  };

  var SAMPLE_LDRAW_MODEL = [
    "0 Brickin Demo Watchtower",
    "0 Name: demo_watchtower.ldr",
    "0 Author: Brickin Demo",
    "0 // Step 1: Foundation Plates",
    "1 71 0 -8 0 1 0 0 0 1 0 0 0 1 3020.dat",
    "1 71 0 -8 -40 1 0 0 0 1 0 0 0 1 3020.dat",
    "0 STEP",
    "0 // Step 2: Lower Walls (Red & Yellow Bricks)",
    "1 4 0 -32 0 1 0 0 0 1 0 0 0 1 3001.dat",
    "1 14 -20 -32 -40 1 0 0 0 1 0 0 0 1 3003.dat",
    "1 4 20 -32 -40 1 0 0 0 1 0 0 0 1 3003.dat",
    "0 STEP",
    "0 // Step 3: Upper Turret & Slopes",
    "1 14 -20 -56 0 1 0 0 0 1 0 0 0 1 3003.dat",
    "1 4 20 -56 0 1 0 0 0 1 0 0 0 1 3003.dat",
    "1 71 0 -56 -40 1 0 0 0 1 0 0 0 1 3001.dat",
    "1 4 -20 -80 -20 1 0 0 0 1 0 0 0 1 3039.dat",
    "1 4 20 -80 -20 1 0 0 0 1 0 0 0 1 3039.dat",
    "0 STEP",
    "0 // Step 4: Smooth Tiles & Beacon",
    "1 71 0 -64 0 1 0 0 0 1 0 0 0 1 3069.dat",
    "1 36 0 -88 -20 1 0 0 0 1 0 0 0 1 6141.dat",
    "0 NOFILE",
  ].join("\n");

  var memoryStorage = {};

  function safeClone(val) {
    return JSON.parse(JSON.stringify(val));
  }

  function escapeXml(val) {
    var s = val === null || val === undefined ? "" : String(val);
    return s
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&apos;");
  }

  function safeInt(val, fallback, minVal) {
    var n = parseInt(val, 10);
    if (!Number.isFinite(n)) return fallback;
    if (minVal !== undefined && n < minVal) return minVal;
    return n;
  }

  function safeFloat(val, fallback, minVal) {
    var n = Number(val);
    if (!Number.isFinite(n)) return fallback;
    if (minVal !== undefined && n < minVal) return minVal;
    return n;
  }

  function safeStr(val, fallback) {
    if (val === null || val === undefined) return fallback !== undefined ? fallback : "";
    return String(val);
  }

  function sanitizeInputObj(obj) {
    var clean = {};
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) return clean;
    Object.keys(obj).forEach(function (k) {
      if (k === "__proto__" || k === "constructor" || k === "prototype") return;
      clean[k] = obj[k];
    });
    return clean;
  }

  function todayISO(offsetDays) {
    var d = new Date();
    if (offsetDays) {
      d.setDate(d.getDate() + offsetDays);
    }
    var y = d.getFullYear();
    var m = String(d.getMonth() + 1).padStart(2, "0");
    var day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
  }

  function nowISO() {
    return new Date().toISOString();
  }

  function getActiveLang() {
    try {
      if (typeof localStorage !== "undefined") {
        var stored = localStorage.getItem("app_lang");
        if (stored === "tr" || stored === "en") return stored;
      }
    } catch (_e) {
      // ignore
    }
    if (typeof document !== "undefined" && document.documentElement) {
      var docLang = document.documentElement.lang;
      if (docLang === "tr" || docLang === "en") return docLang;
    }
    return "en";
  }

  function readStoreRaw() {
    try {
      if (typeof localStorage !== "undefined") {
        return localStorage.getItem(STORAGE_KEY);
      }
    } catch (_e) {
      // ignore
    }
    return Object.prototype.hasOwnProperty.call(memoryStorage, STORAGE_KEY)
      ? memoryStorage[STORAGE_KEY]
      : null;
  }

  function writeStoreRaw(jsonStr) {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(STORAGE_KEY, jsonStr);
        return;
      }
    } catch (_e) {
      // ignore
    }
    memoryStorage[STORAGE_KEY] = jsonStr;
  }

  function computeEan13CheckDigit(twelveDigits) {
    var sum = 0;
    for (var i = 0; i < 12; i += 1) {
      var d = parseInt(twelveDigits.charAt(i), 10) || 0;
      sum += i % 2 === 0 ? d : d * 3;
    }
    return String((10 - (sum % 10)) % 10);
  }

  function makeValidEan13(seedNum) {
    var body = "200" + String(seedNum).padStart(9, "0").slice(0, 9);
    return body + computeEan13CheckDigit(body);
  }

  function inferColorFamily(color) {
    var clean = String(color || "").trim().toLowerCase();
    if (!clean) return "multicolor_other";
    if (COLOR_FAMILIES.indexOf(clean) >= 0) return clean;
    if (/trans|transparent|şeffaf|seffaf/.test(clean)) return "transparent";
    if (/pearl|metallic|chrome|gold|silver|copper|gunmetal/.test(clean)) return "metallic_pearl";
    if (/green|lime|olive|yeşil|yesil/.test(clean)) return "green";
    if (/blue|cyan|turquoise|mavi/.test(clean)) return "blue";
    if (/brown|tan|beige|nougat|sand|kahve|bej/.test(clean)) return "brown_tan";
    if (/gray|grey|gri|füme/.test(clean)) return "gray";
    if (/pink|rose|pembe/.test(clean)) return "pink";
    if (/purple|lavender|magenta|lilac|violet|mor/.test(clean)) return "purple";
    if (/orange|peach|turuncu/.test(clean)) return "orange";
    if (/yellow|mustard|sarı|sari/.test(clean)) return "yellow";
    if (/red|crimson|coral|kırmızı|kirmizi/.test(clean)) return "red";
    if (/white|glow|beyaz/.test(clean)) return "white";
    if (/black|siyah/.test(clean)) return "black";
    return "multicolor_other";
  }

  function buildInitialLookups() {
    var out = {};
    var nextId = 1;
    Object.keys(DEFAULT_LOOKUPS_RAW).forEach(function (cat) {
      var prot = PROTECTED_LOOKUPS[cat] || {};
      out[cat] = DEFAULT_LOOKUPS_RAW[cat].map(function (val, idx) {
        return {
          id: nextId++,
          category: cat,
          value: val,
          sort_order: idx + 1,
          protected: Boolean(prot[val]),
          parent_key: "",
        };
      });
    });
    out["Color Shades"] = [];
    return out;
  }

  function createSeedState() {
    var today = todayISO(0);
    var yesterday = todayISO(-12);
    var overdueDate = todayISO(-5);
    var upcomingDate = todayISO(14);
    var lastMonth = todayISO(-35);

    return {
      version: 1,
      active_warehouse_id: 1,
      next_ids: {
        warehouse: 3,
        location: 6,
        part: 8,
        missing: 4,
        loan: 3,
        removal: 2,
        lookup: 200,
        photo: 1,
      },
      warehouses: [
        {
          id: 1,
          name: "Main Warehouse",
          slug: "main-warehouse",
          role: "owner",
          created_at: lastMonth,
        },
        {
          id: 2,
          name: "Exhibition Shelf",
          slug: "exhibition-shelf",
          role: "owner",
          created_at: lastMonth,
        },
      ],
      locations: [
        { id: 1, warehouse_id: 1, code: "RACK-A1", name: "Shelf A1 — Standard Bricks", description: "Sorted bins for 2x bricks & sets" },
        { id: 2, warehouse_id: 1, code: "DRAWER-B2", name: "Drawer B2 — Plates & Tiles", description: "Shallow organizer drawers" },
        { id: 3, warehouse_id: 1, code: "BOX-U1", name: "Bin U1 — Duplo & Large Blocks", description: "Large modular storage tub" },
        { id: 4, warehouse_id: 1, code: "UNKNOWN-BIN", name: "Sorting Bin — Unassigned", description: "Unidentified mixed parts" },
        { id: 5, warehouse_id: 2, code: "CASE-01", name: "Display Case 01 — Showcase Sets", description: "Dust-free acrylic cabinet" },
      ],
      lookups: buildInitialLookups(),
      settings: {
        default_language: "en",
        base_currency: "USD",
        active_currencies: ["USD", "EUR", "GBP", "TRY"],
        active_currencies_json: JSON.stringify(["USD", "EUR", "GBP", "TRY"]),
        exchange_rate_provider: "frankfurter",
        manual_exchange_rates_json: "{}",
        lego_deep_links_enabled: true,
        bricklink_xml_export_enabled: true,
        rebrickable_enabled: false,
        rebrickable_api_key: "",
        brickset_enabled: false,
        brickset_api_key: "",
        brickognize_enabled: false,
        rss_news_enabled: false,
        rss_sources: ["newelementary", "brothersbrick", "jaysbrickblog", "thebrickfan"],
        rss_feeds: safeClone(DEFAULT_RSS_FEEDS),
        custom_search_providers: safeClone(DEFAULT_SEARCH_PROVIDERS),
        label_templates: safeClone(DEFAULT_LABEL_TEMPLATES),
        print_labels_enabled: true,
        webhooks_enabled: false,
        webhook_on_missing: true,
        webhook_on_loan_overdue: true,
        discord_webhook_url: "",
        telegram_bot_token: "",
        telegram_chat_id: "",
        allow_public_registration: false,
      },
      branding: safeClone(DEFAULT_BRANDING),
      parts: [
        {
          warehouse_id: 1,
          part_id: "P-001",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3001",
          part_name: "Brick 2 x 4",
          color: "Bright Red",
          color_family: "red",
          category: "Brick",
          set_connection: "Belongs to Set",
          linked_set_code: "10698",
          quantity: 24,
          target_quantity: 24,
          storage_location: "RACK-A1 - Shelf A1 — Standard Bricks",
          location_id: 1,
          condition: "Very Good",
          barcode: makeValidEan13(1),
          source_type: "Purchase",
          source_date: lastMonth,
          source_person_place: "BrickLink Studio Shop",
          purchase_price: 12.5,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          notes: "Core structural 2x4 red bricks",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          part_id: "P-002",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3003",
          part_name: "Brick 2 x 2",
          color: "Bright Yellow",
          color_family: "yellow",
          category: "Brick",
          set_connection: "Belongs to Set",
          linked_set_code: "10698",
          quantity: 18,
          target_quantity: 18,
          storage_location: "RACK-A1 - Shelf A1 — Standard Bricks",
          location_id: 1,
          condition: "Very Good",
          barcode: makeValidEan13(2),
          source_type: "Purchase",
          source_date: lastMonth,
          source_person_place: "BrickLink Studio Shop",
          purchase_price: 8.0,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          notes: "",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          part_id: "P-003",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3020",
          part_name: "Plate 2 x 4",
          color: "Light Bluish Gray",
          color_family: "gray",
          category: "Plate",
          set_connection: "Loose / Single Part",
          linked_set_code: "",
          quantity: 42,
          target_quantity: 42,
          storage_location: "DRAWER-B2 - Drawer B2 — Plates & Tiles",
          location_id: 2,
          condition: "Good",
          barcode: makeValidEan13(3),
          source_type: "Purchase",
          source_date: yesterday,
          source_person_place: "Pick a Brick Wall",
          purchase_price: 9.4,
          currency: "EUR",
          purchase_exchange_rate: 1.087,
          purchase_rate_base: "USD",
          notes: "Loose baseplates & structural plates",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          part_id: "P-004",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "6141",
          part_name: "Plate Round 1 x 1",
          color: "Trans-Red",
          color_family: "transparent",
          category: "Plate",
          set_connection: "Unknown (Unspecified Set)",
          linked_set_code: "",
          quantity: 30,
          target_quantity: 30,
          storage_location: "UNKNOWN-BIN - Sorting Bin — Unassigned",
          location_id: 4,
          condition: "Very Good",
          barcode: makeValidEan13(4),
          source_type: "Found",
          source_date: yesterday,
          source_person_place: "Bulk Lot #4",
          purchase_price: 4.5,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          notes: "Translucent beacon studs",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          part_id: "P-005",
          brand: "Unico",
          compatibility_system: "Duplo / Large Block",
          part_code: "U-24",
          part_name: "Duplo-Compatible Brick 2 x 4",
          color: "Bright Blue",
          color_family: "blue",
          category: "Brick",
          set_connection: "Loose / Single Part",
          linked_set_code: "",
          quantity: 16,
          target_quantity: 16,
          storage_location: "BOX-U1 - Bin U1 — Duplo & Large Blocks",
          location_id: 3,
          condition: "Very Good",
          barcode: makeValidEan13(5),
          source_type: "Purchase",
          source_date: lastMonth,
          source_person_place: "Local Toy Store",
          purchase_price: 11.0,
          currency: "EUR",
          purchase_exchange_rate: 1.087,
          purchase_rate_base: "USD",
          notes: "Compatible with Duplo-scale builds",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          part_id: "P-006",
          brand: "CaDA",
          compatibility_system: "Technic",
          part_code: "JV1010",
          part_name: "Technic Friction Pin",
          color: "Black",
          color_family: "black",
          category: "Technic",
          set_connection: "Loose / Single Part",
          linked_set_code: "",
          quantity: 60,
          target_quantity: 60,
          storage_location: "DRAWER-B2 - Drawer B2 — Plates & Tiles",
          location_id: 2,
          condition: "Very Good",
          barcode: makeValidEan13(6),
          source_type: "Purchase",
          source_date: yesterday,
          source_person_place: "CaDA Official Store",
          purchase_price: 6.2,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          notes: "Spare technic connectors",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 2,
          part_id: "P-007",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3069",
          part_name: "Tile 1 x 2",
          color: "Light Bluish Gray",
          color_family: "gray",
          category: "Tile",
          set_connection: "Loose / Single Part",
          linked_set_code: "",
          quantity: 12,
          target_quantity: 12,
          storage_location: "CASE-01 - Display Case 01 — Showcase Sets",
          location_id: 5,
          condition: "Very Good",
          barcode: makeValidEan13(7),
          source_type: "Purchase",
          source_date: today,
          source_person_place: "Display Spare",
          purchase_price: 3.0,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          notes: "",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
      ],
      sets: [
        {
          warehouse_id: 1,
          set_code: "10698",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          set_name: "Classic Large Creative Brick Box",
          release_year: 2015,
          part_count: 790,
          catalog_part_count: 790,
          completeness_status: "Missing Parts",
          box_manual_status: "Box + Manual",
          storage_location: "RACK-A1 - Shelf A1 — Standard Bricks",
          location_id: 1,
          barcode: makeValidEan13(10698),
          source_type: "Purchase",
          source_date: lastMonth,
          source_person_place: "Retail Store",
          purchase_price: 49.99,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          current_value: 54.0,
          eol_status: "active",
          notes: "Family creative starter box",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          set_code: "21330",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          set_name: "Home Alone",
          release_year: 2021,
          part_count: 3955,
          catalog_part_count: 3955,
          completeness_status: "Complete",
          box_manual_status: "Box + Manual",
          storage_location: "RACK-A1 - Shelf A1 — Standard Bricks",
          location_id: 1,
          barcode: makeValidEan13(21330),
          source_type: "Purchase",
          source_date: lastMonth,
          source_person_place: "LEGO Online Store",
          purchase_price: 279.99,
          currency: "EUR",
          purchase_exchange_rate: 1.087,
          purchase_rate_base: "USD",
          current_value: 325.0,
          eol_status: "retiring_soon",
          notes: "Ideas display centerpiece",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
        {
          warehouse_id: 1,
          set_code: "8502",
          brand: "Unico",
          compatibility_system: "Duplo / Large Block",
          set_name: "Plus Farm Play Set",
          release_year: 2020,
          part_count: 85,
          catalog_part_count: 85,
          completeness_status: "Complete",
          box_manual_status: "Manual Only",
          storage_location: "BOX-U1 - Bin U1 — Duplo & Large Blocks",
          location_id: 3,
          barcode: makeValidEan13(8502),
          source_type: "Gift",
          source_date: yesterday,
          source_person_place: "Family Gift",
          purchase_price: 24.5,
          currency: "USD",
          purchase_exchange_rate: 1.0,
          purchase_rate_base: "USD",
          current_value: 26.0,
          eol_status: "active",
          notes: "Currently loaned out",
          inventory_status: "Active",
          photo_id: "",
          receipt_photo_id: "",
        },
      ],
      missing: [
        {
          warehouse_id: 1,
          missing_id: "M-001",
          related_set_code: "10698",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3004",
          part_name: "Brick 1 x 2",
          color: "Bright Green",
          color_family: "green",
          missing_quantity: 2,
          procurement_status: "Missing / Searching",
          priority: "High",
          detected_date: yesterday,
          notes: "Needed for window frame section",
        },
        {
          warehouse_id: 1,
          missing_id: "M-002",
          related_set_code: "10698",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3023",
          part_name: "Plate 1 x 2",
          color: "White",
          color_family: "white",
          missing_quantity: 4,
          procurement_status: "Ordered",
          priority: "Medium",
          detected_date: yesterday,
          notes: "Ordered via BrickLink",
        },
        {
          warehouse_id: 1,
          missing_id: "M-003",
          related_set_code: "UNKNOWN",
          brand: "LEGO",
          compatibility_system: "Standard / System",
          part_code: "3001",
          part_name: "Brick 2 x 4",
          color: "Bright Red",
          color_family: "red",
          missing_quantity: 1,
          procurement_status: "Missing / Searching",
          priority: "Low",
          detected_date: today,
          notes: "Can be substituted from spare P-001",
        },
      ],
      loans: [
        {
          warehouse_id: 1,
          loan_id: "L-001",
          item_type: "part",
          item_id: "P-003",
          item_name: "Plate 2 x 4",
          brand: "LEGO",
          loan_type: "Loaned to Person",
          borrower_name: "Alex Mercer",
          quantity: 6,
          loan_date: lastMonth,
          expected_return_date: overdueDate,
          return_date: "",
          status: "On Loan",
          notes: "Borrowed for MOC bridge prototype",
        },
        {
          warehouse_id: 1,
          loan_id: "L-002",
          item_type: "set",
          item_id: "8502",
          item_name: "Plus Farm Play Set",
          brand: "Unico",
          loan_type: "Loaned to Person",
          borrower_name: "Maya Lin",
          quantity: 1,
          loan_date: yesterday,
          expected_return_date: upcomingDate,
          return_date: "",
          status: "On Loan",
          notes: "Weekend playdate",
        },
      ],
      removals: [
        {
          warehouse_id: 1,
          removal_id: 1,
          item_type: "part",
          item_id: "P-099",
          item_name: "Slope 45 2 x 2",
          brand: "LEGO",
          quantity: 10,
          reason: "Sold",
          person: "Samira K.",
          removal_date: lastMonth,
          sale_price: 5.5,
          currency: "USD",
          is_trade: 0,
          trade_counterpart: "",
          is_restored: 0,
          notes: "Sold surplus slopes from bulk haul",
          snapshot_json: JSON.stringify({
            part_id: "P-099",
            brand: "LEGO",
            part_code: "3039",
            part_name: "Slope 45 2 x 2",
            color: "Dark Bluish Gray",
            color_family: "gray",
            category: "Slope",
            set_connection: "Loose / Single Part",
            quantity: 10,
            storage_location: "RACK-A1 - Shelf A1 — Standard Bricks",
            condition: "Good",
          }),
        },
      ],
      photos: {},
    };
  }

  function loadDB() {
    var raw = readStoreRaw();
    if (raw) {
      try {
        var parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object" && Array.isArray(parsed.parts)) {
          return parsed;
        }
      } catch (_e) {
        // fallback to seed
      }
    }
    var seeded = createSeedState();
    writeStoreRaw(JSON.stringify(seeded));
    return seeded;
  }

  function saveDB(db) {
    writeStoreRaw(JSON.stringify(db));
  }

  function resetDemo() {
    var fresh = createSeedState();
    saveDB(fresh);
    try {
      if (typeof localStorage !== "undefined" && localStorage) {
        localStorage.setItem("app_lang", "en");
      }
    } catch (_e) {
      // ignore storage errors
    }
    if (typeof window !== "undefined" && window.location && typeof window.location.reload === "function") {
      window.location.reload();
    }
    return fresh;
  }

  function getRatesForBase(baseCurrency) {
    var base = String(baseCurrency || "USD").toUpperCase();
    var usdPerBase = DEFAULT_BASE_RATES[base] || 1.0;
    var rates = {};
    Object.keys(DEFAULT_BASE_RATES).forEach(function (cur) {
      rates[cur] = Number((DEFAULT_BASE_RATES[cur] / usdPerBase).toFixed(6));
    });
    return rates;
  }

  function convertAmount(amount, fromCur, toCur, rates) {
    var num = Number(amount);
    if (!Number.isFinite(num)) return null;
    var from = String(fromCur || toCur || "USD").toUpperCase();
    var to = String(toCur || "USD").toUpperCase();
    if (from === to) return num;
    var rFrom = rates[from];
    if (!rFrom || !Number.isFinite(rFrom)) return null;
    return num / rFrom;
  }

  function enrichPart(db, p) {
    var copy = safeClone(p);
    var wid = Number(copy.warehouse_id || db.active_warehouse_id || 1);
    var loaned = 0;
    (db.loans || []).forEach(function (l) {
      if (Number(l.warehouse_id) === wid && l.status === "On Loan" && l.item_type === "part" && l.item_id === copy.part_id) {
        loaned += Number(l.quantity || 0);
      }
    });
    copy.loaned_quantity = loaned;
    copy.on_hand_quantity = Math.max(0, Number(copy.quantity || 0) - loaned);
    copy.photo_url = copy.photo_id ? "/api/photos/" + copy.photo_id : "";
    copy.receipt_photo_url = copy.receipt_photo_id ? "/api/photos/" + copy.receipt_photo_id : "";

    var setName = "";
    if (copy.set_connection === "Unknown (Unspecified Set)") {
      setName = "Unknown Set";
    } else if (copy.set_connection === "Loose / Single Part") {
      setName = "Loose / Single Part";
    } else if (copy.linked_set_code) {
      var foundSet = (db.sets || []).find(function (s) {
        return Number(s.warehouse_id) === wid && s.set_code === copy.linked_set_code && s.inventory_status === "Active";
      });
      setName = foundSet ? foundSet.set_name : "Not in Sets";
    }
    copy.linked_set_name = setName;
    copy.color_family = copy.color_family || inferColorFamily(copy.color);
    return copy;
  }

  function enrichSet(db, s) {
    var copy = safeClone(s);
    var wid = Number(copy.warehouse_id || db.active_warehouse_id || 1);
    var price = Number.isFinite(Number(copy.purchase_price)) && copy.purchase_price !== null && copy.purchase_price !== ""
      ? Number(copy.purchase_price)
      : null;
    var currentVal = Number.isFinite(Number(copy.current_value)) && copy.current_value !== null && copy.current_value !== ""
      ? Number(copy.current_value)
      : null;
    var pieces = Number(copy.catalog_part_count || copy.part_count || 0) || null;
    copy.eol_status = copy.eol_status || "unknown";
    copy.current_value = currentVal;
    copy.cost_per_piece = price !== null && pieces ? Number((price / pieces).toFixed(4)) : null;
    copy.profit_loss = currentVal !== null && price !== null ? Number((currentVal - price).toFixed(2)) : null;
    copy.profit_loss_pct = currentVal !== null && price !== null && price > 0 ? Number((((currentVal - price) / price) * 100).toFixed(2)) : null;
    copy.photo_url = copy.photo_id ? "/api/photos/" + copy.photo_id : "";
    copy.receipt_photo_url = copy.receipt_photo_id ? "/api/photos/" + copy.receipt_photo_id : "";

    var linkedParts = (db.parts || []).filter(function (p) {
      return Number(p.warehouse_id) === wid && p.inventory_status === "Active" && p.linked_set_code === copy.set_code;
    });
    copy.linked_part_entries = linkedParts.length;
    copy.linked_part_quantity = linkedParts.reduce(function (acc, p) {
      return acc + Number(p.quantity || 0);
    }, 0);
    var openMissing = (db.missing || []).filter(function (m) {
      return (
        Number(m.warehouse_id) === wid &&
        m.related_set_code === copy.set_code &&
        (m.procurement_status === "Missing / Searching" || m.procurement_status === "Ordered")
      );
    });
    copy.open_missing_count = openMissing.reduce(function (acc, m) {
      return acc + Number(m.missing_quantity || 0);
    }, 0);
    return copy;
  }

  function enrichMissing(db, m) {
    var copy = safeClone(m);
    var wid = Number(copy.warehouse_id || db.active_warehouse_id || 1);
    var code = String(copy.related_set_code || "").trim();
    if (!code || code === "-" || code.toLowerCase() === "unknown") {
      copy.related_set_name = "Unknown Set (General)";
    } else {
      var foundSet = (db.sets || []).find(function (s) {
        return Number(s.warehouse_id) === wid && s.set_code === code && s.inventory_status === "Active";
      });
      copy.related_set_name = foundSet ? foundSet.set_name : "Not in Sets";
    }
    copy.color_family = copy.color_family || inferColorFamily(copy.color);

    var subs = [];
    var targetCode = String(copy.part_code || "").trim().toLowerCase();
    (db.parts || []).forEach(function (p) {
      if (Number(p.warehouse_id) !== wid || p.inventory_status !== "Active") return;
      if (Number(p.quantity || 0) <= 0) return;
      var pCode = String(p.part_code || "").trim().toLowerCase();
      var codeMatch = targetCode && pCode === targetCode;
      if (codeMatch) {
        subs.push({
          part_id: p.part_id,
          part_code: p.part_code,
          part_name: p.part_name,
          brand: p.brand,
          color: p.color,
          color_family: p.color_family,
          quantity: p.quantity,
          storage_location: p.storage_location,
          match_quality: p.color_family === copy.color_family ? "exact_color" : "same_part",
        });
      }
    });
    copy.substitute_suggestions = subs;
    return copy;
  }

  function enrichLoan(l) {
    var copy = safeClone(l);
    var today = todayISO(0);
    copy.is_overdue = Boolean(copy.status === "On Loan" && copy.expected_return_date && copy.expected_return_date < today);
    return copy;
  }

  function computeSummary(db, wid) {
    var parts = (db.parts || []).filter(function (p) {
      return Number(p.warehouse_id) === wid && p.inventory_status === "Active";
    });
    var sets = (db.sets || []).filter(function (s) {
      return Number(s.warehouse_id) === wid && s.inventory_status === "Active";
    });
    var missing = (db.missing || []).filter(function (m) {
      return (
        Number(m.warehouse_id) === wid &&
        (m.procurement_status === "Missing / Searching" || m.procurement_status === "Ordered")
      );
    });
    var loans = (db.loans || []).filter(function (l) {
      return Number(l.warehouse_id) === wid && l.status === "On Loan";
    });
    var removals = (db.removals || []).filter(function (r) {
      return Number(r.warehouse_id) === wid && !r.is_restored;
    });

    var totalParts = parts.reduce(function (acc, p) {
      return acc + Number(p.quantity || 0);
    }, 0);
    var loanedParts = 0;
    loans.forEach(function (l) {
      if (l.item_type === "part") loanedParts += Number(l.quantity || 0);
    });
    var today = todayISO(0);
    var overdueLoans = loans.filter(function (l) {
      return l.expected_return_date && l.expected_return_date < today;
    }).length;
    var salesTotals = {};
    var soldCount = 0;
    removals.forEach(function (r) {
      if (r.reason === "Sold") {
        soldCount += 1;
        if (r.sale_price !== null && r.sale_price !== undefined) {
          var cur = r.currency || "USD";
          salesTotals[cur] = Number(((salesTotals[cur] || 0) + Number(r.sale_price || 0)).toFixed(2));
        }
      }
    });

    var brands = (db.lookups.Brands || []).map(function (b) {
      return b.value;
    });
    var brandMap = {};
    brands.forEach(function (b) {
      brandMap[b] = { brand: b, part_quantity: 0, set_count: 0, open_missing_count: 0 };
    });
    parts.forEach(function (p) {
      if (!brandMap[p.brand]) brandMap[p.brand] = { brand: p.brand, part_quantity: 0, set_count: 0, open_missing_count: 0 };
      brandMap[p.brand].part_quantity += Number(p.quantity || 0);
    });
    sets.forEach(function (s) {
      if (!brandMap[s.brand]) brandMap[s.brand] = { brand: s.brand, part_quantity: 0, set_count: 0, open_missing_count: 0 };
      brandMap[s.brand].set_count += 1;
    });
    missing.forEach(function (m) {
      if (!brandMap[m.brand]) brandMap[m.brand] = { brand: m.brand, part_quantity: 0, set_count: 0, open_missing_count: 0 };
      brandMap[m.brand].open_missing_count += Number(m.missing_quantity || 0);
    });

    var brandBreakdown = Object.keys(brandMap).map(function (k) {
      return brandMap[k];
    });
    return {
      kpis: {
        part_entries: parts.length,
        total_parts_in_stock: totalParts,
        on_hand_parts: Math.max(0, totalParts - loanedParts),
        loaned_parts: loanedParts,
        total_sets: sets.length,
        complete_sets: sets.filter(function (s) {
          return s.completeness_status === "Complete";
        }).length,
        incomplete_sets: sets.filter(function (s) {
          return s.completeness_status === "Missing Parts";
        }).length,
        unknown_set_entries: parts.filter(function (p) {
          return p.set_connection === "Unknown (Unspecified Set)";
        }).length,
        unknown_set_part_qty: parts
          .filter(function (p) {
            return p.set_connection === "Unknown (Unspecified Set)";
          })
          .reduce(function (a, p) {
            return a + Number(p.quantity || 0);
          }, 0),
        open_missing_parts: missing.reduce(function (a, m) {
          return a + Number(m.missing_quantity || 0);
        }, 0),
        active_loans: loans.length,
        total_loaned_quantity: loans.reduce(function (a, l) {
          return a + Number(l.quantity || 0);
        }, 0),
        overdue_loans: overdueLoans,
        removed_records: removals.length,
        sold_records: soldCount,
        sales_totals: salesTotals,
      },
      brand_breakdown: brandBreakdown,
      brand_totals: {
        part_quantity: totalParts,
        set_count: sets.length,
        open_missing_count: missing.reduce(function (a, m) {
          return a + Number(m.missing_quantity || 0);
        }, 0),
      },
    };
  }

  function computePortfolio(db, wid) {
    var baseCur = String(db.settings?.base_currency || "USD").toUpperCase();
    var rates = getRatesForBase(baseCur);
    var sets = (db.sets || []).filter(function (s) {
      return Number(s.warehouse_id) === wid && s.inventory_status === "Active";
    });
    var parts = (db.parts || []).filter(function (p) {
      return Number(p.warehouse_id) === wid && p.inventory_status === "Active" && p.purchase_price !== null && p.purchase_price !== undefined;
    });

    var totalPurchase = 0;
    var totalCurrent = 0;
    var setsValued = 0;
    var valuedCost = 0;
    var valuedCurrent = 0;
    var pieceCostSum = 0;
    var pieceCountSum = 0;
    var eolCounts = { "": 0, active: 0, retiring_soon: 0, retired: 0, rumored: 0, unknown: 0 };

    sets.forEach(function (s) {
      var eol = String(s.eol_status || "unknown").toLowerCase();
      if (!Object.prototype.hasOwnProperty.call(eolCounts, eol)) eol = "unknown";
      eolCounts[eol] += 1;

      var cur = String(s.currency || baseCur).toUpperCase();
      var cost = s.purchase_price !== null && s.purchase_price !== undefined ? convertAmount(s.purchase_price, cur, baseCur, rates) : null;
      var val = s.current_value !== null && s.current_value !== undefined ? convertAmount(s.current_value, cur, baseCur, rates) : null;
      var pieces = Number(s.catalog_part_count || s.part_count || 0);

      if (cost !== null) {
        totalPurchase += cost;
        if (pieces > 0) {
          pieceCostSum += cost;
          pieceCountSum += pieces;
        }
      }
      if (val !== null) {
        totalCurrent += val;
        setsValued += 1;
        if (cost !== null) {
          valuedCurrent += val;
          valuedCost += cost;
        }
      }
    });

    var partsCost = 0;
    parts.forEach(function (p) {
      var cur = String(p.currency || baseCur).toUpperCase();
      var c = convertAmount(p.purchase_price, cur, baseCur, rates);
      if (c !== null) partsCost += c;
    });

    var pnl = setsValued > 0 && valuedCost > 0 ? Number((valuedCurrent - valuedCost).toFixed(2)) : null;
    var pnlPct = pnl !== null && valuedCost > 0 ? Number(((pnl / valuedCost) * 100).toFixed(2)) : null;

    return {
      base_currency: baseCur,
      total_purchase_cost: Number(totalPurchase.toFixed(2)),
      total_current_value: Number(totalCurrent.toFixed(2)),
      total_profit_loss: pnl,
      total_profit_loss_pct: pnlPct,
      sets_total_count: sets.length,
      sets_valued_count: setsValued,
      parts_cost_total: Number(partsCost.toFixed(2)),
      recorded_purchase_cost: Number(totalPurchase.toFixed(2)),
      recorded_parts_cost_total: Number(partsCost.toFixed(2)),
      recorded_profit_loss: pnl,
      recorded_profit_loss_pct: pnlPct,
      recorded_rates_used_count: 0,
      avg_price_per_piece: pieceCountSum > 0 ? Number((pieceCostSum / pieceCountSum).toFixed(4)) : null,
      eol_counts: eolCounts,
      unconverted_currencies: [],
      rates_meta: {
        base: baseCur,
        rates: rates,
        provider: db.settings?.exchange_rate_provider || "frankfurter",
        fetched_at: nowISO(),
        source: "Demo ECB Reference Rates",
        cached: true,
        stale: false,
        offline_fallback: false,
      },
    };
  }

  function decodeBase64ToText(b64) {
    var clean = String(b64 || "").replace(/^data:[^;]+;base64,/, "").replace(/\s+/g, "");
    if (typeof Buffer !== "undefined") {
      return Buffer.from(clean, "base64").toString("utf8");
    }
    if (typeof atob === "function") {
      var bin = atob(clean);
      var bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i += 1) {
        bytes[i] = bin.charCodeAt(i);
      }
      if (typeof TextDecoder !== "undefined") {
        return new TextDecoder("utf-8").decode(bytes);
      }
      return bin;
    }
    return clean;
  }

  function normalizePartCode(raw) {
    return String(raw || "")
      .trim()
      .replace(/^.*[\\/]/, "")
      .replace(/\.(dat|ldr|mpd)$/i, "")
      .trim();
  }

  function analyzeLDrawContent(db, wid, text, matchMode) {
    var lines = String(text || "").split(/\r?\n/);
    var currentStep = 1;
    var stepCount = 1;
    var instances = [];
    var bomMap = {};
    var warnings = [];

    for (var i = 0; i < lines.length; i += 1) {
      var line = lines[i].trim();
      if (!line) continue;
      if (/^0\s+STEP\b/i.test(line)) {
        currentStep += 1;
        stepCount = Math.max(stepCount, currentStep);
        continue;
      }
      if (line.charAt(0) !== "1") continue;
      var tokens = line.split(/\s+/);
      if (tokens.length < 15) continue;

      var colorCode = parseInt(tokens[1], 10);
      if (!Number.isFinite(colorCode)) colorCode = 16;
      var pos = [
        parseFloat(tokens[2]) || 0,
        parseFloat(tokens[3]) || 0,
        parseFloat(tokens[4]) || 0,
      ];
      var rot = tokens.slice(5, 14).map(function (v) {
        var n = parseFloat(v);
        return Number.isFinite(n) ? n : 0;
      });
      var partFile = tokens.slice(14).join(" ");
      var partCode = normalizePartCode(partFile);
      if (!partCode) continue;

      var colorInfo = LDRAW_COLORS[colorCode] || {
        name: "Color #" + colorCode,
        hex: "#94a3b8",
        alpha: 1,
        family: "multicolor_other",
      };
      var partSpec = LDRAW_PART_DIMS[partCode] || {
        name: "Part " + partCode,
        dims: [40, 24, 40],
        studs: true,
      };

      var key = partCode + "::" + colorCode;
      if (!bomMap[key]) {
        bomMap[key] = {
          part_code: partCode,
          part_name: partSpec.name,
          ldraw_color: colorCode,
          color_name: colorInfo.name,
          color_family: colorInfo.family,
          required: 0,
        };
      }
      bomMap[key].required += 1;

      instances.push({
        part_code: partCode,
        ldraw_color: colorCode,
        pos: pos,
        rot: rot,
        dims: partSpec.dims,
        studs: partSpec.studs,
        hex: colorInfo.hex,
        alpha: colorInfo.alpha,
        step: currentStep,
        status: "missing",
      });
    }

    var activeParts = (db.parts || []).filter(function (p) {
      return Number(p.warehouse_id) === wid && p.inventory_status === "Active" && Number(p.quantity || 0) > 0;
    });

    var items = [];
    var missingItems = [];
    var totalReq = 0;
    var totalAvail = 0;
    var totalMissing = 0;
    var statusMap = {};

    Object.keys(bomMap).forEach(function (k) {
      var entry = bomMap[k];
      var matchingParts = activeParts.filter(function (p) {
        if (String(p.part_code || "").trim().toLowerCase() !== entry.part_code.toLowerCase()) {
          return false;
        }
        if (matchMode === "any_color") return true;
        if (matchMode === "color_family") return p.color_family === entry.color_family;
        return (
          p.color_family === entry.color_family ||
          String(p.color || "").toLowerCase().indexOf(entry.color_name.toLowerCase()) >= 0
        );
      });
      var stockQty = matchingParts.reduce(function (acc, p) {
        return acc + Number(p.quantity || 0);
      }, 0);
      var req = entry.required;
      var avail = Math.min(req, stockQty);
      var miss = Math.max(0, req - avail);
      var status = miss === 0 ? "ok" : avail > 0 ? "partial" : "missing";

      totalReq += req;
      totalAvail += avail;
      totalMissing += miss;
      statusMap[k] = status;

      var row = {
        part_code: entry.part_code,
        part_name: entry.part_name,
        ldraw_color: entry.ldraw_color,
        color_name: entry.color_name,
        color_family: entry.color_family,
        required: req,
        available: avail,
        missing: miss,
        status: status,
      };
      items.push(row);
      if (miss > 0) missingItems.push(row);
    });

    instances.forEach(function (inst) {
      var k = inst.part_code + "::" + inst.ldraw_color;
      inst.status = statusMap[k] || "missing";
    });

    var pct = totalReq > 0 ? Number(((totalAvail / totalReq) * 100).toFixed(1)) : 0;

    return {
      buildability_pct: pct,
      total_required: totalReq,
      total_available: totalAvail,
      total_missing: totalMissing,
      items: items,
      missing_items: missingItems,
      warnings: warnings,
      scene: {
        instance_count: instances.length,
        primitive_count: 0,
        instances: instances,
        primitives: [],
        step_count: stepCount,
        truncated: false,
      },
    };
  }

  function toCsv(headers, rows) {
    var escapeCell = function (val) {
      var s = val === null || val === undefined ? "" : String(val);
      if (/[",\r\n]/.test(s)) {
        return '"' + s.replace(/"/g, '""') + '"';
      }
      return s;
    };
    var lines = [headers.map(escapeCell).join(",")];
    rows.forEach(function (r) {
      lines.push(r.map(escapeCell).join(","));
    });
    return "\uFEFF" + lines.join("\r\n");
  }

  function buildReportPurchases(db, wid, params) {
    var baseCur = String(db.settings?.base_currency || "USD").toUpperCase();
    var rates = getRatesForBase(baseCur);
    var rows = [];

    var pushItem = function (itemType, code, name, item) {
      if (params.get("brand") && item.brand !== params.get("brand")) return;
      if (params.get("item_type") && itemType !== params.get("item_type")) return;
      if (params.get("currency") && (item.currency || baseCur) !== params.get("currency")) return;
      if (params.get("date_from") && item.source_date && item.source_date < params.get("date_from")) return;
      if (params.get("date_to") && item.source_date && item.source_date > params.get("date_to")) return;

      var qty = itemType === "set" ? 1 : Number(item.quantity || 1);
      var cur = String(item.currency || baseCur).toUpperCase();
      var price = Number(item.purchase_price || 0);
      var currBase = convertAmount(price, cur, baseCur, rates) || 0;
      var recRate = Number(item.purchase_exchange_rate || 0);
      var usedRec = cur !== baseCur && recRate > 0;
      var recBase = usedRec ? price * recRate : currBase;

      rows.push({
        item_type: itemType,
        code: code,
        name: name,
        brand: item.brand,
        quantity: qty,
        purchase_date: item.source_date || "",
        seller: item.source_person_place || "",
        source_type: item.source_type || "",
        has_invoice: Boolean(item.receipt_photo_id),
        price: price,
        currency: cur,
        purchase_rate: usedRec ? recRate : rates[cur] || 1,
        used_recorded_rate: usedRec,
        recorded_base_total: Number(recBase.toFixed(2)),
        current_base_total: Number(currBase.toFixed(2)),
      });
    };

    (db.parts || []).forEach(function (p) {
      if (Number(p.warehouse_id) === wid && p.inventory_status === "Active" && p.purchase_price !== null) {
        pushItem("part", p.part_code || p.part_id, p.part_name, p);
      }
    });
    (db.sets || []).forEach(function (s) {
      if (Number(s.warehouse_id) === wid && s.inventory_status === "Active" && s.purchase_price !== null) {
        pushItem("set", s.set_code, s.set_name, s);
      }
    });

    var byCurrencyMap = {};
    var byBrandMap = {};
    var totalQty = 0;
    var totalRecBase = 0;
    var totalCurrBase = 0;

    rows.forEach(function (r) {
      totalQty += r.quantity;
      totalRecBase += r.recorded_base_total;
      totalCurrBase += r.current_base_total;

      if (!byCurrencyMap[r.currency]) {
        byCurrencyMap[r.currency] = { currency: r.currency, count: 0, original_total: 0 };
      }
      byCurrencyMap[r.currency].count += 1;
      byCurrencyMap[r.currency].original_total = Number((byCurrencyMap[r.currency].original_total + r.price).toFixed(2));

      if (!byBrandMap[r.brand]) {
        byBrandMap[r.brand] = { brand: r.brand, count: 0, total_quantity: 0, recorded_total_base: 0, current_total_base: 0 };
      }
      byBrandMap[r.brand].count += 1;
      byBrandMap[r.brand].total_quantity += r.quantity;
      byBrandMap[r.brand].recorded_total_base = Number((byBrandMap[r.brand].recorded_total_base + r.recorded_base_total).toFixed(2));
      byBrandMap[r.brand].current_total_base = Number((byBrandMap[r.brand].current_total_base + r.current_base_total).toFixed(2));
    });

    return {
      base_currency: baseCur,
      summary: {
        base_currency: baseCur,
        row_count: rows.length,
        total_quantity: totalQty,
        recorded_total_base: Number(totalRecBase.toFixed(2)),
        current_total_base: Number(totalCurrBase.toFixed(2)),
        rates_source: "Demo ECB Reference Rates",
        rates_fetched_at: nowISO(),
        unconverted_currencies: [],
        by_currency: Object.keys(byCurrencyMap).map(function (k) { return byCurrencyMap[k]; }),
        by_brand: Object.keys(byBrandMap).map(function (k) { return byBrandMap[k]; }),
      },
      rows: rows,
    };
  }

  function buildReportValuation(db, wid, params) {
    var baseCur = String(db.settings?.base_currency || "USD").toUpperCase();
    var rates = getRatesForBase(baseCur);
    var sets = (db.sets || []).filter(function (s) {
      if (Number(s.warehouse_id) !== wid || s.inventory_status !== "Active") return false;
      if (params.get("brand") && s.brand !== params.get("brand")) return false;
      if (params.get("eol_status") && (s.eol_status || "unknown") !== params.get("eol_status")) return false;
      return true;
    });

    var rows = [];
    var eolMap = {};
    var totalPurchase = 0;
    var totalCurrent = 0;
    var valuedCount = 0;
    var pieceCostSum = 0;
    var pieceCountSum = 0;

    sets.forEach(function (s) {
      var cur = String(s.currency || baseCur).toUpperCase();
      var pBase = s.purchase_price !== null ? convertAmount(s.purchase_price, cur, baseCur, rates) : null;
      var cBase = s.current_value !== null ? convertAmount(s.current_value, cur, baseCur, rates) : null;
      var pieces = Number(s.catalog_part_count || s.part_count || 0);
      var pnl = pBase !== null && cBase !== null ? Number((cBase - pBase).toFixed(2)) : null;
      var pnlPct = pnl !== null && pBase > 0 ? Number(((pnl / pBase) * 100).toFixed(2)) : null;
      var cpp = pBase !== null && pieces > 0 ? Number((pBase / pieces).toFixed(4)) : null;
      var eol = s.eol_status || "unknown";

      if (pBase !== null) {
        totalPurchase += pBase;
        if (pieces > 0) {
          pieceCostSum += pBase;
          pieceCountSum += pieces;
        }
      }
      if (cBase !== null) {
        totalCurrent += cBase;
        valuedCount += 1;
      }
      if (!eolMap[eol]) {
        eolMap[eol] = { eol_status: eol, set_count: 0, valued_count: 0, total_purchase_base: 0, total_current_base: 0 };
      }
      eolMap[eol].set_count += 1;
      if (cBase !== null) {
        eolMap[eol].valued_count += 1;
        eolMap[eol].total_current_base = Number((eolMap[eol].total_current_base + cBase).toFixed(2));
      }
      if (pBase !== null) {
        eolMap[eol].total_purchase_base = Number((eolMap[eol].total_purchase_base + pBase).toFixed(2));
      }

      rows.push({
        set_code: s.set_code,
        set_name: s.set_name,
        brand: s.brand,
        part_count: pieces,
        eol_status: eol,
        purchase_price: s.purchase_price,
        currency: cur,
        purchase_base: pBase !== null ? Number(pBase.toFixed(2)) : null,
        current_value: s.current_value,
        current_value_base: cBase !== null ? Number(cBase.toFixed(2)) : null,
        profit_loss_base: pnl,
        profit_loss_pct: pnlPct,
        cost_per_piece_base: cpp,
      });
    });

    var totalPnl = valuedCount > 0 ? Number((totalCurrent - totalPurchase).toFixed(2)) : null;
    var totalPnlPct = totalPnl !== null && totalPurchase > 0 ? Number(((totalPnl / totalPurchase) * 100).toFixed(2)) : null;

    return {
      base_currency: baseCur,
      summary: {
        base_currency: baseCur,
        set_count: sets.length,
        valued_count: valuedCount,
        total_purchase_base: Number(totalPurchase.toFixed(2)),
        total_current_base: Number(totalCurrent.toFixed(2)),
        total_profit_loss_base: totalPnl,
        total_profit_loss_pct: totalPnlPct,
        avg_cost_per_piece_base: pieceCountSum > 0 ? Number((pieceCostSum / pieceCountSum).toFixed(4)) : null,
        rates_source: "Demo ECB Reference Rates",
        rates_fetched_at: nowISO(),
        unconverted_currencies: [],
        eol_breakdown: Object.keys(eolMap).map(function (k) { return eolMap[k]; }),
      },
      rows: rows,
    };
  }

  function buildReportInventory(db, wid, params) {
    var brandFilter = params.get("brand") || "";
    var locFilter = params.get("location_id") || "";
    var locs = (db.locations || []).filter(function (l) {
      return Number(l.warehouse_id) === wid;
    });
    var parts = (db.parts || []).filter(function (p) {
      if (Number(p.warehouse_id) !== wid || p.inventory_status !== "Active") return false;
      if (brandFilter && p.brand !== brandFilter) return false;
      if (locFilter === "unassigned" && p.location_id) return false;
      if (locFilter && locFilter !== "unassigned" && String(p.location_id || "") !== locFilter) return false;
      return true;
    });
    var sets = (db.sets || []).filter(function (s) {
      if (Number(s.warehouse_id) !== wid || s.inventory_status !== "Active") return false;
      if (brandFilter && s.brand !== brandFilter) return false;
      if (locFilter === "unassigned" && s.location_id) return false;
      if (locFilter && locFilter !== "unassigned" && String(s.location_id || "") !== locFilter) return false;
      return true;
    });
    var openMissing = (db.missing || []).filter(function (m) {
      if (Number(m.warehouse_id) !== wid) return false;
      if (m.procurement_status !== "Missing / Searching" && m.procurement_status !== "Ordered") return false;
      if (brandFilter && m.brand !== brandFilter) return false;
      return true;
    });

    var byLocMap = {};
    locs.forEach(function (l) {
      byLocMap[String(l.id)] = {
        location_id: l.id,
        location_code: l.code,
        location_name: l.name,
        part_lots: 0,
        part_qty: 0,
        set_count: 0,
      };
    });
    parts.forEach(function (p) {
      var k = p.location_id ? String(p.location_id) : "unassigned";
      if (!byLocMap[k]) byLocMap[k] = { location_id: null, location_code: "", location_name: "", part_lots: 0, part_qty: 0, set_count: 0 };
      byLocMap[k].part_lots += 1;
      byLocMap[k].part_qty += Number(p.quantity || 0);
    });
    sets.forEach(function (s) {
      var k = s.location_id ? String(s.location_id) : "unassigned";
      if (!byLocMap[k]) byLocMap[k] = { location_id: null, location_code: "", location_name: "", part_lots: 0, part_qty: 0, set_count: 0 };
      byLocMap[k].set_count += 1;
    });

    var byBrandMap = {};
    parts.forEach(function (p) {
      if (!byBrandMap[p.brand]) byBrandMap[p.brand] = { brand: p.brand, part_lots: 0, part_qty: 0, set_count: 0, open_missing: 0 };
      byBrandMap[p.brand].part_lots += 1;
      byBrandMap[p.brand].part_qty += Number(p.quantity || 0);
    });
    sets.forEach(function (s) {
      if (!byBrandMap[s.brand]) byBrandMap[s.brand] = { brand: s.brand, part_lots: 0, part_qty: 0, set_count: 0, open_missing: 0 };
      byBrandMap[s.brand].set_count += 1;
    });
    openMissing.forEach(function (m) {
      if (!byBrandMap[m.brand]) byBrandMap[m.brand] = { brand: m.brand, part_lots: 0, part_qty: 0, set_count: 0, open_missing: 0 };
      byBrandMap[m.brand].open_missing += Number(m.missing_quantity || 0);
    });

    var missingSetsMap = {};
    openMissing.forEach(function (m) {
      var code = m.related_set_code || "UNKNOWN";
      if (!missingSetsMap[code]) {
        var found = sets.find(function (s) { return s.set_code === code; });
        missingSetsMap[code] = {
          set_code: code,
          set_name: found ? found.set_name : code === "UNKNOWN" ? "Unknown Set" : code,
          brand: m.brand,
          open_missing_rows: 0,
          open_missing_count: 0,
        };
      }
      missingSetsMap[code].open_missing_rows += 1;
      missingSetsMap[code].open_missing_count += Number(m.missing_quantity || 0);
    });

    return {
      summary: {
        total_part_lots: parts.length,
        total_part_qty: parts.reduce(function (a, p) { return a + Number(p.quantity || 0); }, 0),
        total_sets: sets.length,
        open_missing_count: openMissing.reduce(function (a, m) { return a + Number(m.missing_quantity || 0); }, 0),
        open_missing_rows: openMissing.length,
        defined_locations_count: locs.length,
      },
      by_location: Object.keys(byLocMap).map(function (k) { return byLocMap[k]; }),
      by_brand: Object.keys(byBrandMap).map(function (k) { return byBrandMap[k]; }),
      missing_sets: Object.keys(missingSetsMap).map(function (k) { return missingSetsMap[k]; }),
    };
  }

  function buildReportLoans(db, wid, params) {
    var statusFilter = params.get("status") || "";
    var dateFrom = params.get("date_from") || "";
    var dateTo = params.get("date_to") || "";

    var loans = (db.loans || [])
      .filter(function (l) {
        return Number(l.warehouse_id) === wid;
      })
      .map(enrichLoan)
      .filter(function (l) {
        if (statusFilter === "active" && l.status !== "On Loan") return false;
        if (statusFilter === "overdue" && !l.is_overdue) return false;
        if (statusFilter === "returned" && l.status !== "Returned") return false;
        if (dateFrom && l.loan_date < dateFrom) return false;
        if (dateTo && l.loan_date > dateTo) return false;
        return true;
      })
      .map(function (l) {
        return {
          item_type: l.item_type,
          item_name: l.item_name,
          brand: l.brand,
          borrower: l.borrower_name,
          quantity: l.quantity,
          loan_date: l.loan_date,
          due_date: l.expected_return_date,
          return_date: l.return_date,
          status: l.status === "Returned" ? "returned" : l.is_overdue ? "overdue" : "active",
          is_overdue: l.is_overdue,
          notes: l.notes,
        };
      });

    var removals = (db.removals || [])
      .filter(function (r) {
        if (Number(r.warehouse_id) !== wid) return false;
        if (dateFrom && r.removal_date < dateFrom) return false;
        if (dateTo && r.removal_date > dateTo) return false;
        return true;
      })
      .map(function (r) {
        return {
          item_type: r.item_type,
          item_name: r.item_name,
          brand: r.brand,
          quantity: r.quantity,
          reason: r.reason,
          person: r.person,
          date: r.removal_date,
          is_trade: Boolean(r.is_trade),
          trade_counterpart: r.trade_counterpart,
          is_restored: Boolean(r.is_restored),
          notes: r.notes,
        };
      });

    return {
      summary: {
        active_loans: loans.filter(function (l) { return l.status !== "returned"; }).length,
        overdue_loans: loans.filter(function (l) { return l.is_overdue; }).length,
        returned_loans: loans.filter(function (l) { return l.status === "returned"; }).length,
        total_removals: removals.length,
        trade_count: removals.filter(function (r) { return r.is_trade; }).length,
      },
      loans: loans,
      removals: removals,
    };
  }

  function makeJsonResponse(status, payload) {
    return {
      status: status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
      body: JSON.stringify(payload),
    };
  }

  function makeTextResponse(status, text, contentType, filename) {
    var headers = { "Content-Type": contentType || "text/plain; charset=utf-8" };
    if (filename) {
      var safeFilename = safeStr(filename, "download.txt").replace(/["\r\n]/g, "_");
      headers["Content-Disposition"] = 'attachment; filename="' + safeFilename + '"';
    }
    return {
      status: status,
      headers: headers,
      body: String(text || ""),
    };
  }

  function restrictedSettingsError(lang) {
    if (lang === "tr") {
      return "Tarayıcı demosunda ayarlar değiştirilemez. Ayarları özelleştirmek için Brickin'i kendi bilgisayarınızda (python server.py veya Docker) çalıştırın.";
    }
    return "Settings cannot be modified in the browser demo. Self-host Brickin locally (python server.py or Docker) to customize settings.";
  }

  function isLockedDemoSettingsMutation(path, method) {
    if (method === "GET" || method === "HEAD") return false;
    if (path === "/api/settings" && method === "PUT") return true;
    if (path === "/api/branding" && method === "PUT") return true;
    if (path === "/api/branding/reset" && method === "POST") return true;
    if (path === "/api/auth/profile" && method === "PUT") return true;
    if (path === "/api/warehouses" && method === "POST") return true;
    if (/^\/api\/warehouses\/[^/]+$/.test(path) && (method === "PUT" || method === "DELETE")) return true;
    if (path === "/api/locations" && method === "POST") return true;
    if (/^\/api\/locations\/[^/]+$/.test(path) && (method === "PUT" || method === "DELETE")) return true;
    if (path === "/api/lookups" && method === "POST") return true;
    if (/^\/api\/lookups\/[^/]+$/.test(path) && (method === "PUT" || method === "DELETE")) return true;
    if (path === "/api/label-templates" && method === "POST") return true;
    if (path === "/api/label-templates/reset" && method === "POST") return true;
    if (/^\/api\/label-templates\/[^/]+$/.test(path) && (method === "PUT" || method === "DELETE")) return true;
    if (path === "/api/search-providers" && method === "POST") return true;
    if (/^\/api\/search-providers\/[^/]+$/.test(path) && (method === "PUT" || method === "DELETE")) return true;
    if (path === "/api/rss-feeds" && method === "POST") return true;
    if (/^\/api\/rss-feeds\/[^/]+$/.test(path) && (method === "PUT" || method === "DELETE")) return true;
    return false;
  }

  function restrictedDemoError(lang) {
    if (lang === "tr") {
      return "Bu özellik etkileşimli tarayıcı demosunda devre dışıdır. SQLite yedekleme, harici API'ler (Rebrickable/Brickset/Brickognize) ve dosya içe aktarma için uygulamayı kendi bilgisayarınızda (python server.py veya Docker) çalıştırın.";
    }
    return "This feature is disabled in the interactive browser demo. Self-host locally (python server.py or Docker) for SQLite backups, external APIs (Rebrickable/Brickset/Brickognize), and file imports.";
  }

  function parseBody(options) {
    if (!options || options.body === undefined || options.body === null) return {};
    var parsed = options.body;
    if (typeof options.body === "string") {
      try {
        parsed = JSON.parse(options.body);
      } catch (_e) {
        return {};
      }
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    return parsed;
  }

  function handleDemoRequest(rawUrl, options) {
    var method = String((options && options.method) || "GET").toUpperCase();
    var parsedUrl = new URL(String(rawUrl || "/"), "https://demo.local");
    var path = parsedUrl.pathname.replace(/^\/+/, "/");
    if (path.indexOf("./api/") === 0) path = path.slice(1);
    var params = parsedUrl.searchParams;
    var db = loadDB();
    var reqWid = null;
    if (options && options.headers) {
      if (typeof options.headers.get === "function") {
        reqWid = options.headers.get("X-Warehouse-Id") || options.headers.get("x-warehouse-id");
      } else {
        Object.keys(options.headers).forEach(function (k) {
          if (k.toLowerCase() === "x-warehouse-id") reqWid = options.headers[k];
        });
      }
    }
    if (!reqWid && params.get("warehouse_id")) reqWid = params.get("warehouse_id");
    var parsedWid = reqWid ? parseInt(reqWid, 10) : NaN;
    var wid = Number.isFinite(parsedWid) && parsedWid > 0 ? parsedWid : Number(db.active_warehouse_id || 1);
    var lang = params.get("lang") || getActiveLang();

    // Restricted server-only endpoints
    if (
      path === "/api/admin/backup" ||
      path === "/api/admin/restore" ||
      path === "/api/integrations/lookup" ||
      path === "/api/integrations/brickognize" ||
      path === "/api/integrations/rss" ||
      path === "/api/import/xlsx" ||
      path === "/api/import/external" ||
      path === "/api/manuals" ||
      path === "/api/templates/import.xlsx"
    ) {
      return makeJsonResponse(400, { error: restrictedDemoError(lang) });
    }

    // Lock settings/configuration mutations in browser demo (keep warehouse switch & EN/TR toggle interactive)
    if (isLockedDemoSettingsMutation(path, method)) {
      return makeJsonResponse(400, { error: restrictedSettingsError(lang) });
    }

    if (path === "/api/health" && method === "GET") {
      return makeJsonResponse(200, { ok: true, mode: "demo", version: "1.0.0" });
    }

    if (path === "/api/auth/status" || path === "/api/auth/me") {
      var activeWh = db.warehouses.find(function (w) { return w.id === wid; }) || db.warehouses[0];
      return makeJsonResponse(200, {
        auth_mode: "local",
        authenticated: true,
        needs_setup: false,
        allow_public_registration: false,
        user: {
          id: 1,
          username: "demo",
          display_name: "Demo User",
          role: "owner",
        },
        role: "owner",
        warehouse_id: activeWh.id,
        warehouse: activeWh,
        warehouses: db.warehouses,
        permissions: ALL_PERMISSIONS,
      });
    }

    if (path === "/api/auth/setup-local" && method === "POST") {
      return makeJsonResponse(200, { ok: true, auth_mode: "local" });
    }

    if (path === "/api/admin/overview" && method === "GET") {
      return makeJsonResponse(200, {
        auth_mode: "local",
        users_count: 1,
        warehouses_count: db.warehouses.length,
        demo_mode: true,
      });
    }
    if (path === "/api/admin/users" && method === "GET") {
      return makeJsonResponse(200, {
        users: [{ id: 1, username: "demo", display_name: "Demo User", is_admin: true, is_active: true }],
      });
    }
    if (path === "/api/admin/warehouses" && method === "GET") {
      return makeJsonResponse(200, { warehouses: db.warehouses });
    }

    // Warehouses
    if (path === "/api/warehouses") {
      if (method === "GET") return makeJsonResponse(200, { items: db.warehouses });
      if (method === "POST") {
        var whBody = parseBody(options);
        var whName = String(whBody.name || "").trim();
        if (!whName) return makeJsonResponse(400, { error: "Warehouse name is required" });
        var newWh = {
          id: db.next_ids.warehouse++,
          name: whName,
          slug: whName.toLowerCase().replace(/[^a-z0-9]+/g, "-"),
          role: "owner",
          created_at: todayISO(0),
        };
        db.warehouses.push(newWh);
        saveDB(db);
        return makeJsonResponse(201, newWh);
      }
    }
    var whSwitchMatch = path.match(/^\/api\/warehouses\/(\d+)\/switch$/);
    if (whSwitchMatch && method === "POST") {
      var targetWid = parseInt(whSwitchMatch[1], 10);
      var targetWh = db.warehouses.find(function (w) { return w.id === targetWid; });
      if (!targetWh) return makeJsonResponse(404, { error: "Warehouse not found" });
      db.active_warehouse_id = targetWh.id;
      saveDB(db);
      return makeJsonResponse(200, { ok: true, warehouse_id: targetWh.id, warehouse: targetWh });
    }
    var whIdMatch = path.match(/^\/api\/warehouses\/(\d+)$/);
    if (whIdMatch) {
      var wId = parseInt(whIdMatch[1], 10);
      if (method === "PUT") {
        var updWh = parseBody(options);
        var wh = db.warehouses.find(function (w) { return w.id === wId; });
        if (!wh) return makeJsonResponse(404, { error: "Warehouse not found" });
        if (updWh.name) wh.name = String(updWh.name).trim();
        saveDB(db);
        return makeJsonResponse(200, wh);
      }
      if (method === "DELETE") {
        if (db.warehouses.length <= 1) return makeJsonResponse(400, { error: "Cannot delete the last warehouse" });
        db.warehouses = db.warehouses.filter(function (w) { return w.id !== wId; });
        if (db.active_warehouse_id === wId) db.active_warehouse_id = db.warehouses[0].id;
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Locations
    if (path === "/api/locations") {
      if (method === "GET") {
        return makeJsonResponse(200, {
          items: db.locations.filter(function (l) { return Number(l.warehouse_id) === wid; }),
        });
      }
      if (method === "POST") {
        var locBody = parseBody(options);
        var newLoc = {
          id: db.next_ids.location++,
          warehouse_id: wid,
          code: String(locBody.code || "").trim(),
          name: String(locBody.name || "").trim(),
          description: String(locBody.description || "").trim(),
        };
        db.locations.push(newLoc);
        saveDB(db);
        return makeJsonResponse(201, newLoc);
      }
    }
    var locIdMatch = path.match(/^\/api\/locations\/(\d+)$/);
    if (locIdMatch) {
      var lid = parseInt(locIdMatch[1], 10);
      if (method === "PUT") {
        var locUpd = parseBody(options);
        var loc = db.locations.find(function (l) { return l.id === lid && Number(l.warehouse_id) === wid; });
        if (!loc) return makeJsonResponse(404, { error: "Location not found" });
        if (locUpd.code !== undefined) loc.code = String(locUpd.code).trim();
        if (locUpd.name !== undefined) loc.name = String(locUpd.name).trim();
        if (locUpd.description !== undefined) loc.description = String(locUpd.description).trim();
        saveDB(db);
        return makeJsonResponse(200, loc);
      }
      if (method === "DELETE") {
        db.locations = db.locations.filter(function (l) { return !(l.id === lid && Number(l.warehouse_id) === wid); });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Summary & Portfolio
    if (path === "/api/summary" && method === "GET") {
      return makeJsonResponse(200, computeSummary(db, wid));
    }
    if (path === "/api/portfolio" && method === "GET") {
      return makeJsonResponse(200, computePortfolio(db, wid));
    }

    // Currency
    if (path === "/api/currency/rates" && method === "GET") {
      var base = String(params.get("base") || db.settings?.base_currency || "USD").toUpperCase();
      return makeJsonResponse(200, {
        base: base,
        rates: getRatesForBase(base),
        provider: db.settings?.exchange_rate_provider || "frankfurter",
        fetched_at: nowISO(),
        source: "Demo ECB Reference Rates",
      });
    }
    if (path === "/api/currency/verify-historical" && method === "GET") {
      var cur = String(params.get("currency") || "EUR").toUpperCase();
      var baseCur = String(params.get("base") || db.settings?.base_currency || "USD").toUpperCase();
      var rates = getRatesForBase(baseCur);
      var rate = rates[cur] ? Number((1 / rates[cur]).toFixed(4)) : 1.0;
      return makeJsonResponse(200, {
        currency: cur,
        base: baseCur,
        date: params.get("date") || todayISO(0),
        rate: rate,
        source: "Demo ECB Reference Rates",
      });
    }

    // Parts
    if (path === "/api/parts") {
      if (method === "GET") {
        var partItems = db.parts
          .filter(function (p) { return Number(p.warehouse_id) === wid && p.inventory_status === "Active"; })
          .map(function (p) { return enrichPart(db, p); });
        return makeJsonResponse(200, { items: partItems });
      }
      if (method === "POST") {
        var pb = sanitizeInputObj(parseBody(options));
        var pid = "P-" + String(db.next_ids.part++).padStart(3, "0");
        var qty = safeInt(pb.quantity, 0, 0);
        var newPart = Object.assign({}, pb, {
          warehouse_id: wid,
          part_id: pid,
          part_code: safeStr(pb.part_code, "").trim(),
          part_name: safeStr(pb.part_name, "").trim(),
          brand: safeStr(pb.brand, "LEGO").trim() || "LEGO",
          color: safeStr(pb.color, "").trim(),
          category: safeStr(pb.category, "").trim(),
          color_family: pb.color_family || inferColorFamily(pb.color),
          quantity: qty,
          target_quantity: pb.target_quantity !== undefined ? safeInt(pb.target_quantity, qty, 0) : qty,
          inventory_status: "Active",
        });
        db.parts.push(newPart);
        saveDB(db);
        return makeJsonResponse(201, enrichPart(db, newPart));
      }
    }
    var partSubMatch = path.match(/^\/api\/parts\/([^/]+)\/substitutes$/);
    if (partSubMatch && method === "GET") {
      var subPid = decodeURIComponent(partSubMatch[1]);
      var targetPart = db.parts.find(function (p) { return Number(p.warehouse_id) === wid && p.part_id === subPid; });
      if (!targetPart) return makeJsonResponse(404, { error: "Part not found" });
      var subs = db.parts.filter(function (p) {
        return Number(p.warehouse_id) === wid && p.inventory_status === "Active" && p.part_id !== subPid && p.part_code === targetPart.part_code;
      }).map(function (p) { return enrichPart(db, p); });
      return makeJsonResponse(200, { items: subs });
    }
    var partRemoveMatch = path.match(/^\/api\/parts\/([^/]+)\/remove$/);
    if (partRemoveMatch && method === "POST") {
      var remPid = decodeURIComponent(partRemoveMatch[1]);
      var remBody = parseBody(options);
      var remPart = db.parts.find(function (p) { return Number(p.warehouse_id) === wid && p.part_id === remPid && p.inventory_status === "Active"; });
      if (!remPart) return makeJsonResponse(404, { error: "Part not found" });
      var remQty = Math.min(safeInt(remPart.quantity, 0, 0), Math.max(1, safeInt(remBody.quantity, 1, 1)));
      remPart.quantity = Math.max(0, safeInt(remPart.quantity, 0, 0) - remQty);
      if (remPart.quantity === 0) remPart.inventory_status = "Removed";
      db.removals.push({
        warehouse_id: wid,
        removal_id: db.next_ids.removal++,
        item_type: "part",
        item_id: remPart.part_id,
        item_name: remPart.part_name,
        brand: remPart.brand,
        quantity: remQty,
        reason: remBody.reason || "Other",
        person: remBody.person || "",
        removal_date: remBody.removal_date || todayISO(0),
        sale_price: remBody.sale_price !== undefined ? remBody.sale_price : null,
        currency: remBody.currency || "USD",
        is_trade: remBody.is_trade ? 1 : 0,
        trade_counterpart: remBody.trade_counterpart || "",
        is_restored: 0,
        notes: remBody.notes || "",
        snapshot_json: JSON.stringify(remPart),
      });
      saveDB(db);
      return makeJsonResponse(200, { ok: true });
    }
    var partIdMatch = path.match(/^\/api\/parts\/([^/]+)$/);
    if (partIdMatch) {
      var pId = decodeURIComponent(partIdMatch[1]);
      var partObj = db.parts.find(function (p) { return Number(p.warehouse_id) === wid && p.part_id === pId; });
      if (!partObj) return makeJsonResponse(404, { error: "Part not found" });
      if (method === "GET") {
        var partLoans = db.loans.filter(function (l) {
          return Number(l.warehouse_id) === wid && l.item_type === "part" && l.item_id === pId;
        }).map(enrichLoan);
        var partRemovals = db.removals.filter(function (r) {
          return Number(r.warehouse_id) === wid && r.item_type === "part" && r.item_id === pId;
        });
        return makeJsonResponse(200, { part: enrichPart(db, partObj), loans: partLoans, removals: partRemovals });
      }
      if (method === "PUT") {
        var pUpd = sanitizeInputObj(parseBody(options));
        if (pUpd.quantity !== undefined) pUpd.quantity = safeInt(pUpd.quantity, safeInt(partObj.quantity, 0, 0), 0);
        if (pUpd.target_quantity !== undefined) pUpd.target_quantity = safeInt(pUpd.target_quantity, safeInt(partObj.target_quantity, 0, 0), 0);
        if (pUpd.part_name !== undefined) pUpd.part_name = safeStr(pUpd.part_name, "").trim();
        if (pUpd.part_code !== undefined) pUpd.part_code = safeStr(pUpd.part_code, "").trim();
        delete pUpd.warehouse_id;
        delete pUpd.part_id;
        Object.assign(partObj, pUpd);
        if (pUpd.color && !pUpd.color_family) partObj.color_family = inferColorFamily(pUpd.color);
        saveDB(db);
        return makeJsonResponse(200, enrichPart(db, partObj));
      }
      if (method === "DELETE") {
        db.parts = db.parts.filter(function (p) { return !(Number(p.warehouse_id) === wid && p.part_id === pId); });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Sets
    if (path === "/api/sets") {
      if (method === "GET") {
        var setItems = db.sets
          .filter(function (s) { return Number(s.warehouse_id) === wid && s.inventory_status === "Active"; })
          .map(function (s) { return enrichSet(db, s); });
        return makeJsonResponse(200, { items: setItems });
      }
      if (method === "POST") {
        var sb = sanitizeInputObj(parseBody(options));
        var newSet = Object.assign({}, sb, {
          warehouse_id: wid,
          set_code: safeStr(sb.set_code, "").trim(),
          set_name: safeStr(sb.set_name, "").trim(),
          brand: safeStr(sb.brand, "LEGO").trim() || "LEGO",
          part_count: sb.part_count !== undefined ? safeInt(sb.part_count, 0, 0) : safeInt(sb.piece_count, 0, 0),
          inventory_status: "Active",
        });
        db.sets.push(newSet);
        saveDB(db);
        return makeJsonResponse(201, enrichSet(db, newSet));
      }
    }
    var setPartsMatch = path.match(/^\/api\/sets\/([^/]+)\/parts$/);
    if (setPartsMatch && method === "GET") {
      var spCode = decodeURIComponent(setPartsMatch[1]);
      var linked = db.parts.filter(function (p) {
        return Number(p.warehouse_id) === wid && p.inventory_status === "Active" && p.linked_set_code === spCode;
      }).map(function (p) { return enrichPart(db, p); });
      return makeJsonResponse(200, { items: linked });
    }
    var setRemoveMatch = path.match(/^\/api\/sets\/([^/]+)\/remove$/);
    if (setRemoveMatch && method === "POST") {
      var remSetCode = decodeURIComponent(setRemoveMatch[1]);
      var remSetBody = parseBody(options);
      var remSet = db.sets.find(function (s) { return Number(s.warehouse_id) === wid && s.set_code === remSetCode && s.inventory_status === "Active"; });
      if (!remSet) return makeJsonResponse(404, { error: "Set not found" });
      remSet.inventory_status = "Removed";
      db.removals.push({
        warehouse_id: wid,
        removal_id: db.next_ids.removal++,
        item_type: "set",
        item_id: remSet.set_code,
        item_name: remSet.set_name,
        brand: remSet.brand,
        quantity: 1,
        reason: remSetBody.reason || "Other",
        person: remSetBody.person || "",
        removal_date: remSetBody.removal_date || todayISO(0),
        sale_price: remSetBody.sale_price !== undefined ? remSetBody.sale_price : null,
        currency: remSetBody.currency || "USD",
        is_trade: remSetBody.is_trade ? 1 : 0,
        trade_counterpart: remSetBody.trade_counterpart || "",
        is_restored: 0,
        notes: remSetBody.notes || "",
        snapshot_json: JSON.stringify(remSet),
      });
      saveDB(db);
      return makeJsonResponse(200, { ok: true });
    }
    var setIdMatch = path.match(/^\/api\/sets\/([^/]+)$/);
    if (setIdMatch) {
      var sCode = decodeURIComponent(setIdMatch[1]);
      var setObj = db.sets.find(function (s) { return Number(s.warehouse_id) === wid && s.set_code === sCode; });
      if (!setObj) return makeJsonResponse(404, { error: "Set not found" });
      if (method === "GET") {
        var sParts = db.parts.filter(function (p) {
          return Number(p.warehouse_id) === wid && p.inventory_status === "Active" && p.linked_set_code === sCode;
        }).map(function (p) { return enrichPart(db, p); });
        var sMissing = db.missing.filter(function (m) {
          return Number(m.warehouse_id) === wid && m.related_set_code === sCode;
        }).map(function (m) { return enrichMissing(db, m); });
        var sLoans = db.loans.filter(function (l) {
          return Number(l.warehouse_id) === wid && l.item_type === "set" && l.item_id === sCode;
        }).map(enrichLoan);
        var sRemovals = db.removals.filter(function (r) {
          return Number(r.warehouse_id) === wid && r.item_type === "set" && r.item_id === sCode;
        });
        return makeJsonResponse(200, {
          set: enrichSet(db, setObj),
          parts: sParts,
          missing: sMissing,
          loans: sLoans,
          removals: sRemovals,
        });
      }
      if (method === "PUT") {
        var sUpd = sanitizeInputObj(parseBody(options));
        if (sUpd.set_name !== undefined) sUpd.set_name = safeStr(sUpd.set_name, "").trim();
        if (sUpd.part_count !== undefined) sUpd.part_count = safeInt(sUpd.part_count, safeInt(setObj.part_count, 0, 0), 0);
        delete sUpd.warehouse_id;
        delete sUpd.set_code;
        Object.assign(setObj, sUpd);
        saveDB(db);
        return makeJsonResponse(200, enrichSet(db, setObj));
      }
      if (method === "DELETE") {
        db.sets = db.sets.filter(function (s) { return !(Number(s.warehouse_id) === wid && s.set_code === sCode); });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Missing
    if (path === "/api/missing") {
      if (method === "GET") {
        var mItems = db.missing
          .filter(function (m) { return Number(m.warehouse_id) === wid; })
          .map(function (m) { return enrichMissing(db, m); });
        return makeJsonResponse(200, { items: mItems });
      }
      if (method === "POST") {
        var mb = sanitizeInputObj(parseBody(options));
        var mid = "M-" + String(db.next_ids.missing++).padStart(3, "0");
        var rawMissQty = mb.missing_quantity !== undefined ? mb.missing_quantity : mb.quantity;
        var newMissing = Object.assign({}, mb, {
          warehouse_id: wid,
          missing_id: mid,
          part_code: safeStr(mb.part_code, "").trim(),
          part_name: safeStr(mb.part_name, "").trim(),
          brand: safeStr(mb.brand, "LEGO").trim() || "LEGO",
          color: safeStr(mb.color, "").trim(),
          color_family: mb.color_family || inferColorFamily(mb.color),
          missing_quantity: safeInt(rawMissQty, 1, 1),
          procurement_status: safeStr(mb.procurement_status || mb.status, "Missing / Searching"),
          priority: safeStr(mb.priority, "Medium"),
          detected_date: safeStr(mb.detected_date, todayISO(0)),
        });
        db.missing.push(newMissing);
        saveDB(db);
        return makeJsonResponse(201, enrichMissing(db, newMissing));
      }
    }
    var missingIdMatch = path.match(/^\/api\/missing\/([^/]+)$/);
    if (missingIdMatch) {
      var mId = decodeURIComponent(missingIdMatch[1]);
      var mObj = db.missing.find(function (m) { return Number(m.warehouse_id) === wid && m.missing_id === mId; });
      if (!mObj) return makeJsonResponse(404, { error: "Missing record not found" });
      if (method === "PUT") {
        var mUpd = sanitizeInputObj(parseBody(options));
        if (mUpd.missing_quantity !== undefined) mUpd.missing_quantity = safeInt(mUpd.missing_quantity, safeInt(mObj.missing_quantity, 1, 1), 1);
        if (mUpd.quantity !== undefined) mUpd.quantity = safeInt(mUpd.quantity, safeInt(mObj.quantity, 1, 1), 1);
        delete mUpd.warehouse_id;
        delete mUpd.missing_id;
        Object.assign(mObj, mUpd);
        saveDB(db);
        return makeJsonResponse(200, enrichMissing(db, mObj));
      }
      if (method === "DELETE") {
        db.missing = db.missing.filter(function (m) { return !(Number(m.warehouse_id) === wid && m.missing_id === mId); });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Loans
    if (path === "/api/loans") {
      if (method === "GET") {
        var loanItems = db.loans
          .filter(function (l) { return Number(l.warehouse_id) === wid; })
          .map(enrichLoan);
        return makeJsonResponse(200, { items: loanItems });
      }
      if (method === "POST") {
        var lb = parseBody(options);
        var lidNew = "L-" + String(db.next_ids.loan++).padStart(3, "0");
        var itemObj = lb.item_type === "set"
          ? db.sets.find(function (s) { return Number(s.warehouse_id) === wid && s.set_code === lb.item_id; })
          : db.parts.find(function (p) { return Number(p.warehouse_id) === wid && p.part_id === lb.item_id; });
        var newLoan = {
          warehouse_id: wid,
          loan_id: lidNew,
          item_type: lb.item_type || "part",
          item_id: lb.item_id || "",
          item_name: lb.item_name || (itemObj ? itemObj.part_name || itemObj.set_name : lb.item_id),
          brand: lb.brand || (itemObj ? itemObj.brand : "LEGO"),
          loan_type: lb.loan_type || "Loaned to Person",
          borrower_name: lb.borrower_name || "",
          quantity: safeInt(lb.quantity, 1, 1),
          loan_date: lb.loan_date || todayISO(0),
          expected_return_date: lb.expected_return_date || "",
          return_date: "",
          status: "On Loan",
          notes: lb.notes || "",
        };
        db.loans.push(newLoan);
        saveDB(db);
        return makeJsonResponse(201, enrichLoan(newLoan));
      }
    }
    var loanReturnMatch = path.match(/^\/api\/loans\/([^/]+)\/return$/);
    if (loanReturnMatch && method === "POST") {
      var retLid = decodeURIComponent(loanReturnMatch[1]);
      var loanObj = db.loans.find(function (l) { return Number(l.warehouse_id) === wid && l.loan_id === retLid; });
      if (!loanObj) return makeJsonResponse(404, { error: "Loan not found" });
      loanObj.status = "Returned";
      loanObj.return_date = todayISO(0);
      saveDB(db);
      return makeJsonResponse(200, enrichLoan(loanObj));
    }
    var loanIdMatch = path.match(/^\/api\/loans\/([^/]+)$/);
    if (loanIdMatch && method === "DELETE") {
      var delLid = decodeURIComponent(loanIdMatch[1]);
      db.loans = db.loans.filter(function (l) { return !(Number(l.warehouse_id) === wid && l.loan_id === delLid); });
      saveDB(db);
      return makeJsonResponse(200, { ok: true });
    }

    // Removals
    if (path === "/api/removals" && method === "GET") {
      var remList = db.removals.filter(function (r) { return Number(r.warehouse_id) === wid; });
      return makeJsonResponse(200, { items: remList });
    }
    var remRestoreMatch = path.match(/^\/api\/removals\/(\d+)\/restore$/);
    if (remRestoreMatch && method === "POST") {
      var rId = parseInt(remRestoreMatch[1], 10);
      var remObj = db.removals.find(function (r) { return Number(r.warehouse_id) === wid && Number(r.removal_id) === rId; });
      if (!remObj) return makeJsonResponse(404, { error: "Removal not found" });
      remObj.is_restored = 1;
      if (remObj.item_type === "part") {
        var existingP = db.parts.find(function (p) { return Number(p.warehouse_id) === wid && p.part_id === remObj.item_id; });
        if (existingP) {
          existingP.quantity = Number(existingP.quantity || 0) + Number(remObj.quantity || 0);
          existingP.inventory_status = "Active";
        } else if (remObj.snapshot_json) {
          try {
            var snapP = JSON.parse(remObj.snapshot_json);
            snapP.warehouse_id = wid;
            snapP.inventory_status = "Active";
            db.parts.push(snapP);
          } catch (_e) {
            // ignore
          }
        }
      } else if (remObj.item_type === "set") {
        var existingS = db.sets.find(function (s) { return Number(s.warehouse_id) === wid && s.set_code === remObj.item_id; });
        if (existingS) existingS.inventory_status = "Active";
      }
      saveDB(db);
      return makeJsonResponse(200, { ok: true });
    }

    // Lookups
    if (path === "/api/lookups") {
      if (method === "GET") return makeJsonResponse(200, db.lookups);
      if (method === "POST") {
        var lkBody = parseBody(options);
        var cat = String(lkBody.category || "").trim();
        var val = String(lkBody.value || "").trim();
        if (!cat || !val) return makeJsonResponse(400, { error: "Category and value are required" });
        if (!db.lookups[cat]) db.lookups[cat] = [];
        var newItem = {
          id: db.next_ids.lookup++,
          category: cat,
          value: val,
          sort_order: db.lookups[cat].length + 1,
          protected: false,
          parent_key: String(lkBody.parent_key || ""),
        };
        db.lookups[cat].push(newItem);
        saveDB(db);
        return makeJsonResponse(201, newItem);
      }
    }
    var lkIdMatch = path.match(/^\/api\/lookups\/(\d+)$/);
    if (lkIdMatch) {
      var lkId = parseInt(lkIdMatch[1], 10);
      var foundCat = null;
      var foundLk = null;
      Object.keys(db.lookups).forEach(function (c) {
        var hit = (db.lookups[c] || []).find(function (x) { return x.id === lkId; });
        if (hit) {
          foundCat = c;
          foundLk = hit;
        }
      });
      if (!foundLk) return makeJsonResponse(404, { error: "Lookup item not found" });
      if (method === "PUT") {
        var lkUpd = parseBody(options);
        if (lkUpd.value !== undefined) foundLk.value = String(lkUpd.value).trim();
        saveDB(db);
        return makeJsonResponse(200, foundLk);
      }
      if (method === "DELETE") {
        if (foundLk.protected) return makeJsonResponse(400, { error: "Protected option cannot be deleted" });
        db.lookups[foundCat] = db.lookups[foundCat].filter(function (x) { return x.id !== lkId; });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Settings & Branding
    if (path === "/api/settings") {
      if (method === "GET") return makeJsonResponse(200, db.settings);
      if (method === "PUT") {
        var stUpd = parseBody(options);
        Object.assign(db.settings, stUpd);
        if (Array.isArray(stUpd.active_currencies)) {
          db.settings.active_currencies_json = JSON.stringify(stUpd.active_currencies);
        }
        saveDB(db);
        return makeJsonResponse(200, db.settings);
      }
    }
    if (path === "/api/branding") {
      if (method === "GET") return makeJsonResponse(200, db.branding);
      if (method === "PUT") {
        var brUpd = parseBody(options);
        Object.assign(db.branding, brUpd);
        saveDB(db);
        return makeJsonResponse(200, db.branding);
      }
    }
    if (path === "/api/branding/reset" && method === "POST") {
      db.branding = safeClone(DEFAULT_BRANDING);
      saveDB(db);
      return makeJsonResponse(200, db.branding);
    }

    // Label Templates, Search Providers, RSS Feeds
    if (path === "/api/label-templates") {
      if (method === "GET") return makeJsonResponse(200, { items: db.settings.label_templates });
      if (method === "POST") {
        var tplBody = parseBody(options);
        var newTpl = Object.assign({}, tplBody, { id: tplBody.id || "tpl_" + Date.now() });
        db.settings.label_templates.push(newTpl);
        saveDB(db);
        return makeJsonResponse(201, newTpl);
      }
    }
    if (path === "/api/label-templates/reset" && method === "POST") {
      db.settings.label_templates = safeClone(DEFAULT_LABEL_TEMPLATES);
      saveDB(db);
      return makeJsonResponse(200, { items: db.settings.label_templates });
    }
    var tplMatch = path.match(/^\/api\/label-templates\/([^/]+)$/);
    if (tplMatch) {
      var tplId = decodeURIComponent(tplMatch[1]);
      if (method === "PUT") {
        var tplUpd = parseBody(options);
        var tplObj = db.settings.label_templates.find(function (t) { return t.id === tplId; });
        if (!tplObj) return makeJsonResponse(404, { error: "Template not found" });
        Object.assign(tplObj, tplUpd);
        saveDB(db);
        return makeJsonResponse(200, tplObj);
      }
      if (method === "DELETE") {
        db.settings.label_templates = db.settings.label_templates.filter(function (t) { return t.id !== tplId; });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    if (path === "/api/search-providers") {
      if (method === "GET") return makeJsonResponse(200, { items: db.settings.custom_search_providers });
      if (method === "POST") {
        var spBody = parseBody(options);
        var newSp = Object.assign({}, spBody, { id: spBody.id || "sp_" + Date.now(), builtin: false });
        db.settings.custom_search_providers.push(newSp);
        saveDB(db);
        return makeJsonResponse(201, newSp);
      }
    }
    var spMatch = path.match(/^\/api\/search-providers\/([^/]+)$/);
    if (spMatch) {
      var spId = decodeURIComponent(spMatch[1]);
      if (method === "PUT") {
        var spUpd = parseBody(options);
        var spObj = db.settings.custom_search_providers.find(function (s) { return s.id === spId; });
        if (!spObj) return makeJsonResponse(404, { error: "Provider not found" });
        Object.assign(spObj, spUpd);
        saveDB(db);
        return makeJsonResponse(200, spObj);
      }
      if (method === "DELETE") {
        db.settings.custom_search_providers = db.settings.custom_search_providers.filter(function (s) { return s.id !== spId; });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    if (path === "/api/rss-feeds") {
      if (method === "GET") return makeJsonResponse(200, { items: db.settings.rss_feeds });
      if (method === "POST") {
        var rssBody = parseBody(options);
        var newFeed = Object.assign({}, rssBody, { id: rssBody.id || "rss_" + Date.now() });
        db.settings.rss_feeds.push(newFeed);
        saveDB(db);
        return makeJsonResponse(201, newFeed);
      }
    }
    var rssMatch = path.match(/^\/api\/rss-feeds\/([^/]+)$/);
    if (rssMatch) {
      var rssId = decodeURIComponent(rssMatch[1]);
      if (method === "PUT") {
        var rssUpd = parseBody(options);
        var rssObj = db.settings.rss_feeds.find(function (f) { return f.id === rssId; });
        if (!rssObj) return makeJsonResponse(404, { error: "Feed not found" });
        Object.assign(rssObj, rssUpd);
        saveDB(db);
        return makeJsonResponse(200, rssObj);
      }
      if (method === "DELETE") {
        db.settings.rss_feeds = db.settings.rss_feeds.filter(function (f) { return f.id !== rssId; });
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
    }

    // Barcodes
    if (path === "/api/barcodes/generate" && method === "POST") {
      var bcBody = parseBody(options);
      var scope = bcBody.scope || "parts";
      var ids = Array.isArray(bcBody.ids) ? bcBody.ids : [];
      var count = 0;
      if (scope === "parts") {
        db.parts.forEach(function (p) {
          if (Number(p.warehouse_id) === wid && (!ids.length || ids.indexOf(p.part_id) >= 0) && !p.barcode) {
            p.barcode = makeValidEan13(db.next_ids.part + count + 100);
            count += 1;
          }
        });
      } else {
        db.sets.forEach(function (s) {
          if (Number(s.warehouse_id) === wid && (!ids.length || ids.indexOf(s.set_code) >= 0) && !s.barcode) {
            s.barcode = makeValidEan13(parseInt(s.set_code, 10) || db.next_ids.part + count + 500);
            count += 1;
          }
        });
      }
      saveDB(db);
      return makeJsonResponse(200, { ok: true, count: count });
    }

    // Reports
    var repMatch = path.match(/^\/api\/reports\/(purchases|valuation|inventory|loans)$/);
    if (repMatch && method === "GET") {
      var subtab = repMatch[1];
      var repData =
        subtab === "purchases"
          ? buildReportPurchases(db, wid, params)
          : subtab === "valuation"
          ? buildReportValuation(db, wid, params)
          : subtab === "inventory"
          ? buildReportInventory(db, wid, params)
          : buildReportLoans(db, wid, params);

      if (params.get("format") === "csv") {
        var csvBody = "";
        if (subtab === "purchases") {
          csvBody = toCsv(
            ["Type", "Code", "Name", "Brand", "Qty", "Date", "Price", "Currency", "Current Base"],
            repData.rows.map(function (r) {
              return [r.item_type, r.code, r.name, r.brand, r.quantity, r.purchase_date, r.price, r.currency, r.current_base_total];
            })
          );
        } else if (subtab === "valuation") {
          csvBody = toCsv(
            ["Set Code", "Name", "Brand", "Pieces", "EOL", "Purchase Base", "Current Base", "P&L Base"],
            repData.rows.map(function (r) {
              return [r.set_code, r.set_name, r.brand, r.part_count, r.eol_status, r.purchase_base, r.current_value_base, r.profit_loss_base];
            })
          );
        } else if (subtab === "inventory") {
          csvBody = toCsv(
            ["Location", "Part Lots", "Part Qty", "Set Count"],
            repData.by_location.map(function (r) {
              return [r.location_code + " - " + r.location_name, r.part_lots, r.part_qty, r.set_count];
            })
          );
        } else {
          csvBody = toCsv(
            ["Type", "Name", "Brand", "Borrower", "Qty", "Loan Date", "Due Date", "Status"],
            repData.loans.map(function (r) {
              return [r.item_type, r.item_name, r.brand, r.borrower, r.quantity, r.loan_date, r.due_date, r.status];
            })
          );
        }
        return makeTextResponse(200, csvBody, "text/csv; charset=utf-8", "report_" + subtab + ".csv");
      }
      return makeJsonResponse(200, repData);
    }

    // Exports
    if (path === "/api/export/parts.csv" && method === "GET") {
      var expParts = db.parts.filter(function (p) { return Number(p.warehouse_id) === wid && p.inventory_status === "Active"; });
      return makeTextResponse(
        200,
        toCsv(
          ["part_id", "brand", "part_code", "part_name", "color", "category", "quantity", "storage_location", "barcode"],
          expParts.map(function (p) {
            return [p.part_id, p.brand, p.part_code, p.part_name, p.color, p.category, p.quantity, p.storage_location, p.barcode];
          })
        ),
        "text/csv; charset=utf-8",
        "parts.csv"
      );
    }
    if (path === "/api/export/sets.csv" && method === "GET") {
      var expSets = db.sets.filter(function (s) { return Number(s.warehouse_id) === wid && s.inventory_status === "Active"; });
      return makeTextResponse(
        200,
        toCsv(
          ["set_code", "brand", "set_name", "release_year", "part_count", "completeness_status", "storage_location", "barcode"],
          expSets.map(function (s) {
            return [s.set_code, s.brand, s.set_name, s.release_year, s.part_count, s.completeness_status, s.storage_location, s.barcode];
          })
        ),
        "text/csv; charset=utf-8",
        "sets.csv"
      );
    }
    if (path === "/api/export/missing.csv" && method === "GET") {
      var expMiss = db.missing.filter(function (m) { return Number(m.warehouse_id) === wid; });
      return makeTextResponse(
        200,
        toCsv(
          ["missing_id", "related_set_code", "brand", "part_code", "part_name", "color", "missing_quantity", "procurement_status", "priority"],
          expMiss.map(function (m) {
            return [m.missing_id, m.related_set_code, m.brand, m.part_code, m.part_name, m.color, m.missing_quantity, m.procurement_status, m.priority];
          })
        ),
        "text/csv; charset=utf-8",
        "missing.csv"
      );
    }
    if (path === "/api/export/missing_bricklink.xml" && method === "GET") {
      var blMiss = db.missing.filter(function (m) {
        return Number(m.warehouse_id) === wid && (m.procurement_status === "Missing / Searching" || m.procurement_status === "Ordered");
      });
      var xmlItems = blMiss
        .map(function (m) {
          var itemId = escapeXml(safeStr(m.part_code, "").trim());
          var minQty = safeInt(m.missing_quantity, 1, 1);
          return "  <ITEM>\n    <ITEMTYPE>P</ITEMTYPE>\n    <ITEMID>" + itemId + "</ITEMID>\n    <MINQTY>" + minQty + "</MINQTY>\n  </ITEM>";
        })
        .join("\n");
      var xml = "<INVENTORY>\n" + xmlItems + "\n</INVENTORY>";
      return makeTextResponse(200, xml, "application/xml; charset=utf-8", "missing_bricklink.xml");
    }

    // Legal docs
    if (path === "/api/legal/license" && method === "GET") {
      return makeTextResponse(200, "MIT License — Brickin Interactive Browser Demo", "text/plain; charset=utf-8");
    }
    if (path === "/api/legal/notices" && method === "GET") {
      return makeTextResponse(200, "Third-Party Notices — Brickin Interactive Browser Demo", "text/plain; charset=utf-8");
    }

    // LDraw
    if (path === "/api/ldraw/analyze" && method === "POST") {
      var ldBody = parseBody(options);
      if (!ldBody.data) return makeJsonResponse(400, { error: "Missing LDraw file data" });
      var ldText = decodeBase64ToText(ldBody.data);
      var matchMode = String(ldBody.match_mode || "exact").toLowerCase();
      return makeJsonResponse(200, analyzeLDrawContent(db, wid, ldText, matchMode));
    }
    if (path === "/api/ldraw/add-missing" && method === "POST") {
      var amBody = parseBody(options);
      var rawItems = Array.isArray(amBody.items) ? amBody.items : [];
      if (!rawItems.length) return makeJsonResponse(400, { error: "No missing items provided" });
      var addedIds = [];
      rawItems.forEach(function (entry) {
        var qty = parseInt(entry.missing, 10);
        if (!qty || qty <= 0) return;
        var midNew = "M-" + String(db.next_ids.missing++).padStart(3, "0");
        db.missing.push({
          warehouse_id: wid,
          missing_id: midNew,
          related_set_code: amBody.related_set_code || "UNKNOWN",
          brand: entry.brand || "LEGO",
          compatibility_system: "Standard / System",
          part_code: entry.part_code || "",
          part_name: entry.part_name || entry.part_code || "",
          color: entry.color_name || "",
          color_family: entry.color_family || inferColorFamily(entry.color_name),
          missing_quantity: qty,
          procurement_status: "Missing / Searching",
          priority: entry.priority || "Medium",
          detected_date: todayISO(0),
          notes: "LDraw BOM",
        });
        addedIds.push(midNew);
      });
      saveDB(db);
      return makeJsonResponse(201, { added: addedIds.length, ids: addedIds });
    }
    if (path === "/api/ldraw/export-tray" && method === "POST") {
      var trayParts = db.parts.filter(function (p) { return Number(p.warehouse_id) === wid && p.inventory_status === "Active"; });
      var trayLines = ["0 Parts Tray", "0 Name: parts_tray.ldr"];
      trayParts.forEach(function (p, idx) {
        var x = (idx % 5) * 100;
        var z = Math.floor(idx / 5) * 80;
        var safeCode = safeStr(p.part_code, "3001").replace(/[\r\n]+/g, "").trim() || "3001";
        trayLines.push("1 16 " + x + " 0 " + z + " 1 0 0 0 1 0 0 0 1 " + safeCode + ".dat");
      });
      trayLines.push("0 NOFILE");
      return makeTextResponse(200, trayLines.join("\n"), "text/plain; charset=utf-8", "parts_tray.ldr");
    }

    // Photos
    if (path === "/api/photos" && method === "POST") {
      var phBody = parseBody(options);
      var phId = "ph_" + String(db.next_ids.photo++);
      db.photos[phId] = phBody.data || phBody.data_url || "";
      saveDB(db);
      return makeJsonResponse(201, { photo_id: phId, url: "/api/photos/" + phId });
    }
    var photoMatch = path.match(/^\/api\/photos\/([^/]+)$/);
    if (photoMatch) {
      var phKey = decodeURIComponent(photoMatch[1]);
      if (method === "DELETE") {
        delete db.photos[phKey];
        saveDB(db);
        return makeJsonResponse(200, { ok: true });
      }
      if (method === "GET") {
        return makeTextResponse(200, db.photos[phKey] || "", "text/plain; charset=utf-8");
      }
    }

    return makeJsonResponse(404, { error: "Demo endpoint not found: " + path });
  }

  function buildRealResponse(result) {
    var headers = new Headers(result.headers || {});
    return new Response(result.body, {
      status: result.status,
      headers: headers,
    });
  }

  function initBrowserDemo() {
    if (typeof window === "undefined" || typeof document === "undefined") return;

    // 0. Always default demo language to English on first visit (visitors can still switch to TR)
    try {
      if (typeof localStorage !== "undefined" && localStorage && !localStorage.getItem("app_lang")) {
        localStorage.setItem("app_lang", "en");
      }
    } catch (_e) {
      // ignore storage errors
    }

    // 1. Neutralize serviceWorker registration
    if (typeof navigator !== "undefined" && navigator.serviceWorker) {
      try {
        navigator.serviceWorker.register = function () {
          return Promise.resolve({ scope: "./" });
        };
      } catch (_e) {
        // ignore
      }
    }

    // 2. Intercept window.fetch
    var originalFetch = typeof window.fetch === "function" ? window.fetch.bind(window) : null;
    if (originalFetch) {
      window.fetch = function (input, init) {
        var urlStr = typeof input === "string" ? input : input && input.url ? input.url : "";
        if (/^(\.\/|\/)?api\//.test(urlStr)) {
          if (urlStr === "/api/legal/license" || urlStr === "./api/legal/license") {
            return originalFetch("./legal/LICENSE").catch(function () {
              return buildRealResponse(handleDemoRequest(urlStr, init));
            });
          }
          if (urlStr === "/api/legal/notices" || urlStr === "./api/legal/notices") {
            return originalFetch("./legal/THIRD_PARTY_NOTICES.md").catch(function () {
              return buildRealResponse(handleDemoRequest(urlStr, init));
            });
          }
          return Promise.resolve(buildRealResponse(handleDemoRequest(urlStr, init)));
        }

        if (/^\/(locales|icons|legal|css|js|styles|manifest\.webmanifest|i18n\.js)/.test(urlStr)) {
          var rewritten = "." + urlStr;
          if (typeof input === "string") {
            return originalFetch(rewritten, init);
          }
          return originalFetch(new Request(rewritten, input), init);
        }

        return originalFetch(input, init);
      };
    }

    // 3. Intercept <a href="/api/export/..."> clicks
    document.addEventListener("click", function (ev) {
      var target = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
      if (!target) return;
      var href = target.getAttribute("href") || "";
      if (/^(\.\/|\/)?api\/export\//.test(href)) {
        ev.preventDefault();
        var res = handleDemoRequest(href, { method: "GET" });
        var blob = new Blob([res.body], { type: res.headers["Content-Type"] || "text/plain" });
        var objUrl = URL.createObjectURL(blob);
        var a = document.createElement("a");
        a.href = objUrl;
        var match = href.match(/\/([^/?]+)(?:\?|$)/);
        a.download = match ? match[1] : "export.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () {
          URL.revokeObjectURL(objUrl);
        }, 1000);
      }
    });

    // 4. Demo Limitation Banner
    var BANNER_ID = "brickin-demo-banner";
    var setTextIfChanged = function (el, nextText) {
      if (el && el.textContent !== nextText) {
        el.textContent = nextText;
      }
    };
    var updateBannerText = function () {
      var banner = document.getElementById(BANNER_ID);
      if (!banner) return;
      var lang = getActiveLang();
      var textEl = banner.querySelector(".demo-banner-text");
      var resetEl = banner.querySelector(".demo-banner-reset");
      var linkEl = banner.querySelector(".demo-banner-link");
      if (lang === "tr") {
        setTextIfChanged(
          textEl,
          "Etkileşimli Tarayıcı Demosu — Veriler yalnızca tarayıcınızda saklanır. SQLite yedekleme, harici API'ler (Rebrickable/Brickset/Brickognize) ve Çok Kullanıcılı RBAC için kendi bilgisayarınızda kurun."
        );
        setTextIfChanged(resetEl, "Demoyu Sıfırla");
        setTextIfChanged(linkEl, "GitHub'da Kur →");
      } else {
        setTextIfChanged(
          textEl,
          "Interactive Browser Demo — Data stays in your browser only. SQLite backups, external APIs (Rebrickable/Brickset/Brickognize), and Multi-User RBAC require self-hosting locally."
        );
        setTextIfChanged(resetEl, "Reset Demo");
        setTextIfChanged(linkEl, "Self-Host on GitHub →");
      }
    };

    var injectBanner = function () {
      if (!document.body || document.getElementById(BANNER_ID)) return;
      var banner = document.createElement("div");
      banner.id = BANNER_ID;
      banner.setAttribute(
        "style",
        "background:#1e293b;color:#f8fafc;padding:8px 16px;font-size:13px;line-height:1.4;display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:10px;border-bottom:2px solid #d92323;z-index:9999;position:relative;"
      );
      banner.innerHTML =
        '<span class="demo-banner-text"></span>' +
        '<span style="display:inline-flex;align-items:center;gap:8px;">' +
        '<button type="button" class="demo-banner-reset" style="background:#334155;color:#fff;border:1px solid #475569;border-radius:6px;padding:3px 10px;font-size:12px;cursor:pointer;"></button>' +
        '<a class="demo-banner-link" href="https://github.com/washaqq/brickin#quick-start" target="_blank" rel="noopener noreferrer" style="color:#fca5a5;font-weight:600;text-decoration:none;font-size:12px;"></a>' +
        "</span>";
      banner.querySelector(".demo-banner-reset").addEventListener("click", function () {
        resetDemo();
      });
      document.body.insertBefore(banner, document.body.firstChild);
      updateBannerText();
    };

    // 5. Inject 1-click "Load Sample 3D Model" button inside #tab-ldraw
    var SAMPLE_BTN_ID = "demo-load-sample-ldraw";
    var updateSampleBtnText = function () {
      var btn = document.getElementById(SAMPLE_BTN_ID);
      if (!btn) return;
      setTextIfChanged(
        btn,
        getActiveLang() === "tr" ? "Örnek 3B Modeli Yükle" : "Load Sample 3D Model"
      );
    };

    var injectSampleLDrawBtn = function () {
      var tab = document.getElementById("tab-ldraw");
      if (!tab) return;
      var actionsRow = tab.querySelector(".ldraw-actions-row");
      if (!actionsRow || document.getElementById(SAMPLE_BTN_ID)) {
        updateSampleBtnText();
        return;
      }
      var btn = document.createElement("button");
      btn.type = "button";
      btn.id = SAMPLE_BTN_ID;
      btn.className = "btn btn-secondary btn-sm";
      btn.addEventListener("click", function () {
        var input = tab.querySelector("#ldraw-file-input");
        var analyzeBtn = tab.querySelector("#ldraw-btn-analyze");
        if (!input || !analyzeBtn) return;
        try {
          var file = new File([SAMPLE_LDRAW_MODEL], "demo_watchtower.ldr", { type: "text/plain" });
          var dt = new DataTransfer();
          dt.items.add(file);
          input.files = dt.files;
          input.dispatchEvent(new Event("change", { bubbles: true }));
          analyzeBtn.click();
        } catch (_e) {
          // ignore
        }
      });
      actionsRow.appendChild(btn);
      updateSampleBtnText();
    };

    var onReady = function () {
      injectBanner();
      injectSampleLDrawBtn();
      if (typeof MutationObserver !== "undefined") {
        var langObs = new MutationObserver(function () {
          updateBannerText();
          updateSampleBtnText();
        });
        langObs.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ["lang"],
        });

        var ldrawTab = document.getElementById("tab-ldraw");
        if (ldrawTab) {
          var ldrawObs = new MutationObserver(function () {
            if (!document.getElementById(SAMPLE_BTN_ID)) {
              injectSampleLDrawBtn();
            }
          });
          ldrawObs.observe(ldrawTab, {
            childList: true,
            subtree: true,
          });
        }
      }
    };

    document.addEventListener("click", function (ev) {
      if (ev.target && ev.target.closest && ev.target.closest('[data-action="set-lang"]')) {
        setTimeout(function () {
          updateBannerText();
          updateSampleBtnText();
        }, 0);
      }
    });

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", onReady);
    } else {
      onReady();
    }
  }

  var apiExports = {
    resetDemo: resetDemo,
    handleDemoRequest: handleDemoRequest,
  };

  globalScope.__BRICKIN_DEMO__ = apiExports;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = apiExports;
  }

  initBrowserDemo();
})(typeof globalThis !== "undefined" ? globalThis : window);
