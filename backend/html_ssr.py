"""Server-side HTML shell hydration for active language, dynamic branding, and UI state."""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from typing import Any

import i18n

def _safe_json_for_script(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )

VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{6})$")
SAFE_HTTP_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def adjust_hex_color(hex_str: str, factor: float) -> str:
    """Adjust a 6-digit hex color darker (factor < 0) or lighter (factor > 0)."""
    m = HEX_COLOR_RE.match(str(hex_str or "").strip())
    if not m:
        return "#b91c1c"
    num = int(m.group(1), 16)
    r = (num >> 16) & 255
    g = (num >> 8) & 255
    b = num & 255

    def _clamp(v: float) -> int:
        return max(0, min(255, int(round(v))))

    if factor < 0:
        k = 1.0 + factor
        r, g, b = _clamp(r * k), _clamp(g * k), _clamp(b * k)
    else:
        r = _clamp(r + (255 - r) * factor)
        g = _clamp(g + (255 - g) * factor)
        b = _clamp(b + (255 - b) * factor)
    return f"#{r:02x}{g:02x}{b:02x}"


def _update_class_attr(raw_cls: str, add: str | None = None, remove: str | None = None) -> str:
    tokens = [tok for tok in raw_cls.split() if tok]
    if remove:
        tokens = [tok for tok in tokens if tok != remove]
    if add and add not in tokens:
        tokens.append(add)
    return " ".join(tokens)


def _format_attrs(attrs: list[tuple[str, str | None]]) -> str:
    parts: list[str] = []
    for key, val in attrs:
        if val is None:
            parts.append(key)
        else:
            parts.append(f'{key}="{html.escape(val, quote=True)}"')
    return (" " + " ".join(parts)) if parts else ""


def _set_attr(attrs: list[tuple[str, str | None]], key: str, value: str) -> None:
    low = key.lower()
    for idx, (k, _) in enumerate(attrs):
        if k.lower() == low:
            attrs[idx] = (k, value)
            return
    attrs.append((key, value))


def _del_attr(attrs: list[tuple[str, str | None]], key: str) -> None:
    low = key.lower()
    attrs[:] = [(k, v) for k, v in attrs if k.lower() != low]


def _get_attr(attrs: list[tuple[str, str | None]], key: str) -> str:
    low = key.lower()
    for k, v in attrs:
        if k.lower() == low and v is not None:
            return v
    return ""


def _pick_localized_brand_text(
    branding: dict[str, Any],
    map_key: str,
    tr_key: str,
    en_key: str,
    lang: str,
    default_lang: str = "en",
) -> str:
    localized = branding.get(map_key)
    if isinstance(localized, dict):
        order: list[str] = [lang]
        if default_lang and default_lang not in order:
            order.append(default_lang)
        for sl in i18n.SUPPORTED_LANGS:
            if sl not in order:
                order.append(sl)
        for lc in order:
            val = str(localized.get(lc) or "").strip()
            if val:
                return val
        for val in localized.values():
            clean = str(val or "").strip()
            if clean:
                return clean
        return ""
    v_tr = str(branding.get(tr_key) or "").strip()
    v_en = str(branding.get(en_key) or "").strip()
    return (v_en or v_tr) if lang == "en" else (v_tr or v_en)


def _build_ssr_footer(
    lang: str,
    branding: dict[str, Any],
    brand_name: str,
    default_title: str,
    default_lang: str = "en",
) -> tuple[bool, str]:
    op_name = str(branding.get("operator_name") or "").strip()
    email = str(branding.get("contact_email") or "").strip()
    social_raw = str(branding.get("social_url") or "").strip()
    safe_social = social_raw if SAFE_HTTP_URL_RE.match(social_raw) else ""
    disclaimer = _pick_localized_brand_text(
        branding, "disclaimers", "disclaimer_tr", "disclaimer_en", lang, default_lang=default_lang
    )

    meta_left = f"<span>{html.escape(op_name or brand_name or default_title, quote=False)}</span>"
    link_parts: list[str] = [
        f'<a href="#settings/about">{html.escape(i18n.t("about.footerLink", lang), quote=False)}</a>'
    ]
    if email:
        lbl = html.escape(i18n.t("branding.contactLinkLabel", lang), quote=False)
        esc_email = html.escape(email, quote=True)
        link_parts.append(f'<a href="mailto:{esc_email}">{lbl}: {html.escape(email, quote=False)}</a>')
    if safe_social:
        lbl = html.escape(i18n.t("branding.websiteLinkLabel", lang), quote=False)
        esc_social = html.escape(safe_social, quote=True)
        link_parts.append(f'<a href="{esc_social}" target="_blank" rel="noopener noreferrer">{lbl}</a>')

    links_html = f'<div class="app-footer-links">{"".join(link_parts)}</div>'
    disc_html = f'<div class="app-footer-disclaimer">{html.escape(disclaimer, quote=False)}</div>' if disclaimer else ""
    inner = (
        f'<div class="app-footer-inner">'
        f'<div class="app-footer-meta">{meta_left}{links_html}</div>'
        f"{disc_html}"
        f"</div>"
    )
    return True, inner


class _SsrShellParser(HTMLParser):
    def __init__(
        self,
        lang: str,
        branding: dict[str, Any],
        settings: dict[str, Any] | None = None,
        counts: dict[str, int] | None = None,
        initial_data: dict[str, Any] | None = None,
        auth_gate_active: bool | None = None,
    ) -> None:
        super().__init__(convert_charrefs=False)
        self.lang = lang
        self.settings = settings
        self.counts = counts or {}
        self.initial_data = initial_data
        if auth_gate_active is None:
            auth_info = (initial_data or {}).get("auth") if isinstance(initial_data, dict) else None
            self.auth_gate_active = bool(
                isinstance(auth_info, dict)
                and auth_info.get("auth_mode") == "auth"
                and (
                    not auth_info.get("authenticated")
                    or int(auth_info.get("warehouse_id") or 0) <= 0
                )
            )
        else:
            self.auth_gate_active = bool(auth_gate_active)
        self.out: list[str] = []
        self._suppress_stack: list[str] = []

        brand_name = str(branding.get("brand_name") or "").strip()
        default_title = i18n.t("app.title", lang)
        effective_brand = brand_name or default_title
        self.page_title = effective_brand
        self.heading_text = effective_brand.upper()
        self.apple_title = effective_brand

        default_lang = str((settings or {}).get("default_language") or i18n.DEFAULT_LANG)
        raw_tagline = _pick_localized_brand_text(
            branding, "taglines", "tagline_tr", "tagline_en", lang, default_lang=default_lang
        )
        self.subtitle_text = raw_tagline or i18n.t("app.subtitle", lang)

        raw_color = str(branding.get("theme_color") or "").strip()
        self.theme_color = raw_color.lower() if HEX_COLOR_RE.match(raw_color) else "#d92323"
        self.theme_hover = adjust_hex_color(self.theme_color, -0.15)
        self.theme_light = adjust_hex_color(self.theme_color, 0.25)
        self.logo_url = str(branding.get("logo_url") or "").strip()
        self.show_footer, self.footer_html = _build_ssr_footer(
            lang, branding, brand_name, default_title, default_lang=default_lang
        )

    def _transform_start_tag(
        self, tag: str, raw_attrs: list[tuple[str, str | None]], self_closing: bool
    ) -> tuple[str | None, bool]:
        tag_low = tag.lower()
        attrs = list(raw_attrs)
        el_id = _get_attr(attrs, "id")

        if tag_low == "html":
            _set_attr(attrs, "lang", self.lang)
        elif tag_low == "body" and self.auth_gate_active:
            cls = _update_class_attr(_get_attr(attrs, "class"), add="auth-gate-active")
            _set_attr(attrs, "class", cls)
        elif el_id == "auth-gate-root":
            if self.auth_gate_active:
                cls = _update_class_attr(_get_attr(attrs, "class"), remove="hidden")
                _set_attr(attrs, "class", cls)
        elif tag_low == "meta":
            if el_id == "meta-theme-color":
                _set_attr(attrs, "content", self.theme_color)
            elif el_id == "meta-apple-title":
                _set_attr(attrs, "content", self.apple_title)
        elif tag_low == "link" and self.logo_url:
            if el_id == "app-favicon":
                _set_attr(attrs, "href", self.logo_url)
                _del_attr(attrs, "type")
            elif el_id == "app-apple-icon":
                _set_attr(attrs, "href", self.logo_url)
        elif el_id == "brand-logo-default":
            cls = _update_class_attr(
                _get_attr(attrs, "class"),
                add="hidden" if self.logo_url else None,
                remove=None if self.logo_url else "hidden",
            )
            _set_attr(attrs, "class", cls)
        elif el_id == "brand-logo-img":
            cls = _update_class_attr(
                _get_attr(attrs, "class"),
                add=None if self.logo_url else "hidden",
                remove="hidden" if self.logo_url else None,
            )
            _set_attr(attrs, "class", cls)
            if self.logo_url:
                _set_attr(attrs, "src", self.logo_url)
                _set_attr(attrs, "alt", self.apple_title)
        elif el_id == "app-footer":
            cls = _update_class_attr(
                _get_attr(attrs, "class"),
                add=None if self.show_footer else "hidden",
                remove="hidden" if self.show_footer else None,
            )
            _set_attr(attrs, "class", cls)
        elif tag_low == "button" and _get_attr(attrs, "data-action") == "set-lang":
            btn_lang = _get_attr(attrs, "data-lang")
            is_active = btn_lang == self.lang
            cls = _update_class_attr(
                _get_attr(attrs, "class"),
                add="active" if is_active else None,
                remove=None if is_active else "active",
            )
            _set_attr(attrs, "class", cls)
            _set_attr(attrs, "aria-pressed", "true" if is_active else "false")

        if self.settings is not None:
            labels_on = bool(self.settings.get("print_labels_enabled"))
            if el_id in ("btn-print-parts-labels", "btn-print-sets-labels"):
                cls = _update_class_attr(
                    _get_attr(attrs, "class"),
                    add=None if labels_on else "hidden",
                    remove="hidden" if labels_on else None,
                )
                _set_attr(attrs, "class", cls)
            elif el_id in ("parts-table", "sets-table"):
                cls = _update_class_attr(
                    _get_attr(attrs, "class"),
                    add=None if labels_on else "labels-disabled",
                    remove="labels-disabled" if labels_on else None,
                )
                _set_attr(attrs, "class", cls)
            elif el_id == "export-missing-bricklink":
                xml_on = bool(self.settings.get("bricklink_xml_export_enabled"))
                cls = _update_class_attr(
                    _get_attr(attrs, "class"),
                    add=None if xml_on else "hidden",
                    remove="hidden" if xml_on else None,
                )
                _set_attr(attrs, "class", cls)
            elif el_id == "rss-news-card":
                rss_on = bool(self.settings.get("rss_news_enabled"))
                cls = _update_class_attr(
                    _get_attr(attrs, "class"),
                    add=None if rss_on else "hidden",
                    remove="hidden" if rss_on else None,
                )
                _set_attr(attrs, "class", cls)

        for i18n_attr, target_attr in (
            ("data-i18n-placeholder", "placeholder"),
            ("data-i18n-title", "title"),
            ("data-i18n-aria-label", "aria-label"),
        ):
            key = _get_attr(attrs, i18n_attr)
            if key:
                _set_attr(attrs, target_attr, i18n.t(key, self.lang))

        suffix = " /" if self_closing else ""
        self.out.append(f"<{tag}{_format_attrs(attrs)}{suffix}>")

        if self_closing or tag_low in VOID_TAGS:
            return None, False

        if el_id == "app-footer":
            return self.footer_html, True
        if el_id == "brand-heading":
            return self.heading_text, False
        if el_id == "brand-subtitle":
            return self.subtitle_text, False
        if tag_low == "title":
            return self.page_title, False
        if el_id in self.counts:
            return str(self.counts[el_id]), False
        text_key = _get_attr(attrs, "data-i18n")
        if text_key:
            return i18n.t(text_key, self.lang), False
        return None, False

    def handle_decl(self, decl: str) -> None:
        self.out.append(f"<!{decl}>")

    def handle_comment(self, data: str) -> None:
        if not self._suppress_stack:
            self.out.append(f"<!--{data}-->")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._suppress_stack:
            return
        self._transform_start_tag(tag, attrs, self_closing=True)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._suppress_stack:
            return
        override, is_raw_html = self._transform_start_tag(tag, attrs, self_closing=False)
        if override is not None:
            self.out.append(override if is_raw_html else html.escape(override, quote=False))
            self._suppress_stack.append(tag.lower())

    def handle_endtag(self, tag: str) -> None:
        tag_low = tag.lower()
        if self._suppress_stack:
            if self._suppress_stack[-1] == tag_low:
                self._suppress_stack.pop()
                self.out.append(f"</{tag}>")
            return
        if tag_low == "head":
            css_vars = (
                f":root{{--primary:{self.theme_color};"
                f"--primary-hover:{self.theme_hover};"
                f"--primary-light:{self.theme_light};}}"
            )
            self.out.append(f'  <style id="ssr-brand-vars">{css_vars}</style>\n')
        elif tag_low == "body" and self.initial_data is not None:
            boot_json = _safe_json_for_script(self.initial_data)
            self.out.append(f'  <script id="ssr-initial-data" type="application/json">{boot_json}</script>\n')
        self.out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self._suppress_stack:
            self.out.append(data)

    def handle_entityref(self, name: str) -> None:
        if not self._suppress_stack:
            self.out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self._suppress_stack:
            self.out.append(f"&#{name};")


def hydrate_index_html(
    template_html: str,
    lang: str,
    branding: dict[str, Any],
    settings: dict[str, Any] | None = None,
    counts: dict[str, int] | None = None,
    initial_data: dict[str, Any] | None = None,
    auth_gate_active: bool | None = None,
) -> str:
    """Hydrate index.html server-side with i18n, branding, settings visibility, counts, and bootstrap state."""
    safe_lang = lang if lang in i18n.SUPPORTED_LANGS else i18n.DEFAULT_LANG
    parser = _SsrShellParser(
        safe_lang,
        branding or {},
        settings=settings,
        counts=counts,
        initial_data=initial_data,
        auth_gate_active=auth_gate_active,
    )
    parser.feed(template_html)
    parser.close()
    return "".join(parser.out)
