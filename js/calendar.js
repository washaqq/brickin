import { state, t, tVal } from "./state.js";
import { getBrandFileSlug, showToast } from "./utils.js";

const UTF8_ENCODER = new TextEncoder();

export function escapeIcsText(val) {
  return String(val ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/\r\n|\r|\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");
}

export function foldIcsLine(line) {
  const raw = String(line ?? "").replace(/\r?\n/g, "");
  if (UTF8_ENCODER.encode(raw).length <= 75) return raw;

  const chunks = [];
  let current = "";
  let currentBytes = 0;

  for (const ch of raw) {
    const chBytes = UTF8_ENCODER.encode(ch).length;
    const limit = chunks.length === 0 ? 75 : 74; // Continuation lines start with 1 space byte
    if (currentBytes + chBytes > limit && current) {
      chunks.push(current);
      current = ch;
      currentBytes = chBytes;
    } else {
      current += ch;
      currentBytes += chBytes;
    }
  }
  if (current) chunks.push(current);

  return chunks.map((chunk, idx) => (idx === 0 ? chunk : ` ${chunk}`)).join("\r\n");
}

function parseStrictIsoDate(isoDate) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(isoDate || "").trim());
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const dt = new Date(Date.UTC(year, month - 1, day));
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() !== month - 1 ||
    dt.getUTCDate() !== day
  ) {
    return null;
  }
  return dt;
}

export function formatIcsDate(isoDate) {
  const dt = parseStrictIsoDate(isoDate);
  if (!dt) return null;
  const y = String(dt.getUTCFullYear()).padStart(4, "0");
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}${m}${d}`;
}

export function nextIsoDate(isoDate) {
  const dt = parseStrictIsoDate(isoDate);
  if (!dt) return null;
  dt.setUTCDate(dt.getUTCDate() + 1);
  const y = String(dt.getUTCFullYear()).padStart(4, "0");
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}${m}${d}`;
}

function formatUtcStamp(dateObj) {
  const d = dateObj instanceof Date && !Number.isNaN(dateObj.getTime()) ? dateObj : new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${String(d.getUTCFullYear()).padStart(4, "0")}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}` +
    `T${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())}Z`
  );
}

function sanitizeIcsId(val) {
  return String(val ?? "item")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "") || "item";
}

export function buildLoanIcsFilename(loan, brandSlug = "inventory") {
  const slug = sanitizeIcsId(brandSlug);
  const idPart = sanitizeIcsId(loan?.id);
  const due = formatIcsDate(loan?.expected_return_date) || "event";
  return `${slug}_loan_${idPart}_${due}.ics`;
}

export function buildLoanIcs(loan, opts = {}) {
  const dtStart = formatIcsDate(loan?.expected_return_date);
  const dtEnd = nextIsoDate(loan?.expected_return_date);
  if (!dtStart || !dtEnd) {
    throw new Error("INVALID_DUE_DATE");
  }

  const slug = sanitizeIcsId(opts.brandSlug || "inventory");
  const dtStamp = formatUtcStamp(opts.nowDate);
  const uid = `loan-${sanitizeIcsId(loan?.id)}-${dtStart}@${slug}.local`;
  const summary = String(opts.summary || `${loan?.item_name || loan?.item_id || "Loan"}`).trim();
  const description = String(opts.description || "").trim();
  const alarmDesc = String(opts.alarmDescription || summary).trim();

  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    `PRODID:-//${slug.toUpperCase()}//Loan Calendar//EN`,
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    "BEGIN:VEVENT",
    `UID:${uid}`,
    `DTSTAMP:${dtStamp}`,
    `DTSTART;VALUE=DATE:${dtStart}`,
    `DTEND;VALUE=DATE:${dtEnd}`,
    `SUMMARY:${escapeIcsText(summary)}`,
    ...(description ? [`DESCRIPTION:${escapeIcsText(description)}`] : []),
    "BEGIN:VALARM",
    "ACTION:DISPLAY",
    "TRIGGER:-P1D",
    `DESCRIPTION:${escapeIcsText(alarmDesc)}`,
    "END:VALARM",
    "END:VEVENT",
    "END:VCALENDAR",
  ];

  return `${lines.map(foldIcsLine).join("\r\n")}\r\n`;
}

export function downloadLoanIcs(loanId) {
  const loan = state.loans.find((l) => String(l.id) === String(loanId));
  if (!loan || !formatIcsDate(loan.expected_return_date)) {
    showToast(t("calendar.noDueDate"), true);
    return;
  }

  const itemLabel = loan.item_name || loan.item_id;
  const typeLabel = loan.item_type === "set" ? t("common.set") : t("common.part");
  const descLines = [
    `${typeLabel}: ${itemLabel} (${loan.item_id})`,
    `${t("loans.col_qty")}: ${loan.quantity}`,
    `${t("loans.col_type_target")}: ${tVal(loan.loan_type)} - ${loan.recipient_or_location}`,
    loan.contact ? `${t("calendar.contactLabel")}: ${loan.contact}` : "",
    loan.loan_date ? `${t("loans.given_prefix")}: ${loan.loan_date}` : "",
    loan.notes ? `${t("calendar.notesLabel")}: ${loan.notes}` : "",
  ].filter(Boolean);

  const brandSlug = getBrandFileSlug();
  const icsText = buildLoanIcs(loan, {
    brandSlug,
    summary: t("calendar.eventSummary", {
      item: itemLabel,
      target: loan.recipient_or_location,
    }),
    description: descLines.join("\n"),
    alarmDescription: t("calendar.alarmText", { item: itemLabel }),
  });

  const blob = new Blob([icsText], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = buildLoanIcsFilename(loan, brandSlug);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(t("calendar.downloadedToast"));
}
