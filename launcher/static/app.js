"use strict";

/* ================================================================== state */
const S = {
  boot: null,
  lang: "ru",
  dict: {},
  view: "profiles",
  accentTarget: "right",
  versions: null,
  loaderCache: new Map(),
  profiles: [],
  accounts: [],
  running: {},
  tasks: new Map(),
  skinPreview: null,
  pollTimer: null,
  modalCleanup: null,
  hintPending: false,
  hintVisible: false,
  importBusy: false,
  packs: {
    provider: "modrinth",
    query: "",
    sort: "relevance",
    category: "",
    offset: 0,
    hits: [],
    total: 0,
    loading: false,
    map: new Map(),
    categoryCache: {},
  },
  dismissed: new Set(),
  dockMinimized: false,
  update: null,
  updateBusy: false,
  updateToast: null,
  mods: {
    profileId: null,
    provider: "modrinth",
    kind: "mod",
    query: "",
    sort: "relevance",
    category: "",
    hits: [],
    total: 0,
    offset: 0,
    installed: [],
    icons: {},
    updates: {},
    updatesChecked: false,
    updatesLoading: false,
    loading: false,
    categoryCache: {},
  },
  backupProfileId: null,
};

const ICONS = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  package: '<path d="M21 8.5 12 3 3 8.5v7L12 21l9-5.5z"/><path d="m3 8.5 9 5.5 9-5.5"/><path d="M12 21v-7"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/>',
  users: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.2 2.8-5 6-5s6 1.8 6 5"/><circle cx="17" cy="9" r="2.5"/><path d="M15.6 14.4c2.7-.3 5.4 1.2 5.4 4.1"/>',
  archive: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v11h14V9"/><path d="M10 13h4"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 8 19.36a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 3.64 15a1.7 1.7 0 0 0-1.55-1H2a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 3.64 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 8 4.64a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.36 9a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51 1z"/>',
  play: '<path d="M7 4.5 20 12 7 19.5z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="1.5"/>',
  download: '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 20h16"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v5M14 11v5"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3"/><path d="M13 15h4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/>',
  check: '<path d="m5 12 5 5 9-9"/>',
  alert: '<path d="M12 3 2 21h20z"/><path d="M12 9v5M12 17h.01"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  external: '<path d="M14 4h6v6"/><path d="M20 4 10 14"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  dots: '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
  upload: '<path d="M12 21V9"/><path d="m7 14 5-5 5 5"/><path d="M4 4h16"/>',
  box: '<path d="M12 3 3 8v8l9 5 9-5V8z"/><path d="m3 8 9 5 9-5"/><path d="M12 21v-8"/>',
  spark: '<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/>',
  "chevron-down": '<path d="m6 9 6 6 6-6"/>',
  "chevron-up": '<path d="m18 15-6-6-6 6"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
};

function svg(name, size = 18) {
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
}

const PALETTES = [
  {
    id: "emerald", accent: "#34d399", strong: "#10b981", light: "#6ee7b7",
    dark: "#059669", ink: "#032019", rgb: "52, 211, 153",
    strongRgb: "16, 185, 129", lightRgb: "94, 234, 190", glow: "139, 92, 246",
  },
  {
    id: "ocean", accent: "#38bdf8", strong: "#0ea5e9", light: "#7dd3fc",
    dark: "#0284c7", ink: "#041e2b", rgb: "56, 189, 248",
    strongRgb: "14, 165, 233", lightRgb: "125, 211, 252", glow: "99, 102, 241",
  },
  {
    id: "violet", accent: "#a78bfa", strong: "#8b5cf6", light: "#c4b5fd",
    dark: "#7c3aed", ink: "#1a1030", rgb: "167, 139, 250",
    strongRgb: "139, 92, 246", lightRgb: "196, 181, 253", glow: "56, 189, 248",
  },
  {
    id: "rose", accent: "#fb7185", strong: "#f43f5e", light: "#fda4af",
    dark: "#e11d48", ink: "#2b0710", rgb: "251, 113, 133",
    strongRgb: "244, 63, 94", lightRgb: "253, 164, 175", glow: "168, 85, 247",
  },
  {
    id: "amber", accent: "#fbbf24", strong: "#f59e0b", light: "#fde68a",
    dark: "#d97706", ink: "#2a1a02", rgb: "251, 191, 36",
    strongRgb: "245, 158, 11", lightRgb: "253, 230, 138", glow: "251, 113, 133",
  },
  {
    id: "sunset", accent: "#fb923c", strong: "#f97316", light: "#fdba74",
    dark: "#ea580c", ink: "#2b1304", rgb: "251, 146, 60",
    strongRgb: "249, 115, 22", lightRgb: "253, 186, 116", glow: "239, 68, 68",
  },
  {
    id: "crimson", accent: "#f87171", strong: "#ef4444", light: "#fca5a5",
    dark: "#dc2626", ink: "#2b0808", rgb: "248, 113, 113",
    strongRgb: "239, 68, 68", lightRgb: "252, 165, 165", glow: "245, 158, 11",
  },
  {
    id: "slate", accent: "#94a3b8", strong: "#64748b", light: "#cbd5e1",
    dark: "#475569", ink: "#0b1220", rgb: "148, 163, 184",
    strongRgb: "100, 116, 139", lightRgb: "203, 213, 225", glow: "56, 189, 248",
  },
];

function normalizeHex(value) {
  let text = String(value || "").trim().replace(/^#/, "");
  if (/^[0-9a-f]{3}$/i.test(text)) {
    text = text.split("").map((char) => char + char).join("");
  }
  if (!/^[0-9a-f]{6}$/i.test(text)) return "";
  return `#${text.toLowerCase()}`;
}

function hexToRgb(hex) {
  const value = normalizeHex(hex) || "#34d399";
  return {
    r: parseInt(value.slice(1, 3), 16),
    g: parseInt(value.slice(3, 5), 16),
    b: parseInt(value.slice(5, 7), 16),
  };
}

function rgbToHex(r, g, b) {
  const part = (value) => Math.max(0, Math.min(255, Math.round(value)))
    .toString(16).padStart(2, "0");
  return `#${part(r)}${part(g)}${part(b)}`;
}

function rgbToHsl(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h;
  if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
  else if (max === g) h = ((b - r) / d + 2) / 6;
  else h = ((r - g) / d + 4) / 6;
  return [h * 360, s, l];
}

function hslToRgb(h, s, l) {
  h = ((h % 360) + 360) % 360 / 360;
  if (s === 0) return { r: l * 255, g: l * 255, b: l * 255 };
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const channel = (t) => {
    if (t < 0) t += 1;
    if (t > 1) t -= 1;
    if (t < 1 / 6) return p + (q - p) * 6 * t;
    if (t < 1 / 2) return q;
    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
    return p;
  };
  return {
    r: channel(h + 1 / 3) * 255,
    g: channel(h) * 255,
    b: channel(h - 1 / 3) * 255,
  };
}

function hslToHex(h, s, l) {
  const rgb = hslToRgb(h, s, l);
  return rgbToHex(rgb.r, rgb.g, rgb.b);
}

function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d !== 0) {
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
    else if (max === g) h = ((b - r) / d + 2) / 6;
    else h = ((r - g) / d + 4) / 6;
  }
  return [h * 360, max === 0 ? 0 : d / max, max];
}

function hsvToRgb(h, s, v) {
  h = ((h % 360) + 360) % 360 / 60;
  const c = v * s;
  const x = c * (1 - Math.abs((h % 2) - 1));
  const m = v - c;
  const sector = Math.floor(h) % 6;
  const table = [
    [c, x, 0], [x, c, 0], [0, c, x],
    [0, x, c], [x, 0, c], [c, 0, x],
  ][sector];
  return {
    r: (table[0] + m) * 255,
    g: (table[1] + m) * 255,
    b: (table[2] + m) * 255,
  };
}

function hsvToHex(h, s, v) {
  const rgb = hsvToRgb(h, s, v);
  return rgbToHex(rgb.r, rgb.g, rgb.b);
}

function derivePalette(hex) {
  const accent = normalizeHex(hex) || "#34d399";
  const { r, g, b } = hexToRgb(accent);
  const [h, s, l] = rgbToHsl(r, g, b);
  const strong = hslToHex(h, Math.min(1, s + 0.06), Math.max(0, l - 0.08));
  const light = hslToHex(h, Math.max(0, s - 0.06), Math.min(1, l + 0.14));
  const dark = hslToHex(h, Math.min(1, s + 0.04), Math.max(0, l - 0.18));
  const glow = hslToHex(h + 55, Math.min(1, Math.max(0.4, s - 0.05)),
    Math.min(0.7, Math.max(0.35, l + 0.05)));
  const rgbText = (value) => {
    const color = hexToRgb(value);
    return `${color.r}, ${color.g}, ${color.b}`;
  };
  const luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return {
    id: "custom",
    accent,
    strong,
    light,
    dark,
    ink: luminance > 0.62 ? "#06130f" : "#f8fafc",
    rgb: `${r}, ${g}, ${b}`,
    strongRgb: rgbText(strong),
    lightRgb: rgbText(light),
    glow: rgbText(glow),
  };
}

function accentsFromUi(ui = {}) {
  const legacy = normalizeHex(ui.accent)
    || (PALETTES.find((item) => item.id === ui.palette) || PALETTES[0]).accent;
  return {
    left: normalizeHex(ui.accent_left) || legacy,
    right: normalizeHex(ui.accent_right) || legacy,
  };
}

function applyAccentVars(palette, side) {
  const root = document.documentElement;
  const base = side === "left" ? "--accent-left" : "--accent";
  root.dataset.paletteId = "dual";
  root.style.setProperty(base, palette.accent);
  root.style.setProperty(`${base}-strong`, palette.strong);
  root.style.setProperty(`${base}-light`, palette.light);
  root.style.setProperty(`${base}-dark`, palette.dark);
  root.style.setProperty(`${base}-ink`, palette.ink);
  root.style.setProperty(`${base}-rgb`, palette.rgb);
  root.style.setProperty(`${base}-strong-rgb`, palette.strongRgb);
  root.style.setProperty(`${base}-light-rgb`, palette.lightRgb);
  root.style.setProperty(
    side === "left" ? "--accent-left-glow-rgb" : "--glow-rgb",
    palette.glow,
  );
}

/* ================================================================== utils */
/* Описание сборок: Markdown + безопасный HTML (marked + DOMPurify). */
const FRAME_ATTRS = new Set([
  "src", "width", "height", "title", "allow", "allowfullscreen",
  "frameborder", "loading", "referrerpolicy",
]);

function isYouTubeEmbed(src) {
  try {
    const url = new URL(String(src || ""), location.origin);
    if (!/^https?:$/.test(url.protocol)) return false;
    const host = url.hostname.toLowerCase().replace(/^www\./, "");
    if (!["youtube.com", "youtube-nocookie.com", "m.youtube.com"].includes(host)) return false;
    return url.pathname.startsWith("/embed/");
  } catch (err) {
    return false;
  }
}

if (window.DOMPurify) {
  window.DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A") {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noreferrer noopener");
    }
    if (node.tagName === "IFRAME") {
      if (!isYouTubeEmbed(node.getAttribute("src"))) {
        node.remove();
        return;
      }
      Array.from(node.attributes).forEach((attr) => {
        if (!FRAME_ATTRS.has(attr.name.toLowerCase())) node.removeAttribute(attr.name);
      });
      node.setAttribute("allowfullscreen", "");
      node.setAttribute("loading", "lazy");
      node.setAttribute("referrerpolicy", "strict-origin-when-cross-origin");
    }
  });
}

function renderDescription(text) {
  const raw = String(text || "").trim();
  if (!raw) return "";
  if (window.marked && window.DOMPurify) {
    try {
      const html = window.marked.parse(raw, { gfm: true, breaks: false, async: false });
      return window.DOMPurify.sanitize(html, {
        ADD_TAGS: ["iframe"],
        ADD_ATTR: ["allowfullscreen", "frameborder", "allow", "loading", "referrerpolicy"],
        FORBID_TAGS: ["script", "style", "form", "input", "button", "object", "embed"],
        FORBID_ATTR: ["style", "onerror", "onload", "srcdoc"],
      });
    } catch (err) { /* ниже — безопасный текстовый фолбэк */ }
  }
  return `<div class="plain">${esc(raw)}</div>`;
}

async function copyText(text) {  const value = String(text || "");
  if (!value) return false;
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch (err) {
    try {
      const area = document.createElement("textarea");
      area.value = value;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch (err2) {
      return false;
    }
  }
}

function t(key, params) {
  let text = (S.dict && S.dict[key]) || key;
  if (params) {
    text = text.replace(/\{(\w+)\}/g, (m, name) => (params[name] !== undefined ? params[name] : m));
  }
  return text;
}

function esc(value) {
  return String(value === undefined || value === null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} Б`;
  const units = ["КБ", "МБ", "ГБ", "ТБ"];
  let value = n / 1024;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[i]}`;
}

function fmtDate(iso) {
  if (!iso) return t("profiles.never");
  const date = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  return date.toLocaleString(S.lang === "ru" ? "ru-RU" : "en-US", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

function fmtPlay(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  if (total < 60) return `${total} ${t("common.seconds")}`;
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return hours ? `${hours} ${t("common.hours")} ${minutes} ${t("common.minutes")}` : `${minutes} ${t("common.minutes")}`;
}

function loaderLabel(loader) {
  return t(`loader.${loader || "vanilla"}`);
}

async function api(path, options = {}) {
  const opts = { method: options.method || "GET", headers: {} };
  if (options.body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(options.body);
  }
  if (options.headers) Object.assign(opts.headers, options.headers);
  const response = await fetch(path, opts);
  let data = null;
  try {
    data = await response.json();
  } catch (err) {
    data = null;
  }
  if (!response.ok) {
    // Ошибка сервера часто означает недоступный официальный CDN:
    // проверяем, не пора ли предложить зеркало.
    if (response.status >= 500) checkNetworkHint();
    throw new Error((data && data.error) || `HTTP ${response.status}`);
  }
  return data;
}

function el(id) {
  return document.getElementById(id);
}

function qs(sel, root = document) {
  return root.querySelector(sel);
}

function qsa(sel, root = document) {
  return Array.from(root.querySelectorAll(sel));
}

/* ================================================================== toasts */
function fillToast(node, kind, title, message = "", actionHtml = "", iconUrl = "") {
  node.className = `toast ${kind}`;
  const icon = kind === "error" ? "alert" : kind === "success" ? "check" : "spark";
  const custom = String(iconUrl || "").trim();
  let iconHtml = `<div class="t-icon">${svg(icon, 17)}</div>`;
  if (/^https?:\/\//i.test(custom)) {
    iconHtml = `<div class="t-icon has-image"><img src="${esc(custom)}" alt="" loading="lazy" referrerpolicy="no-referrer"></div>`;
  } else if (custom) {
    iconHtml = `<div class="t-icon emoji">${esc(custom)}</div>`;
  }
  node.innerHTML = `
    ${iconHtml}
    <div class="t-body"><strong>${esc(title)}</strong>${message ? `<span>${esc(message)}</span>` : ""}${actionHtml}</div>
    <button class="toast-close" type="button" aria-label="${esc(t("common.close"))}" title="${esc(t("common.close"))}">×</button>`;
  node.querySelector(".toast-close")?.addEventListener("click", () => node.remove());
}

function toast(kind, title, message = "", actionHtml = "", iconUrl = "", options = {}) {
  const host = el("toasts");
  const node = document.createElement("div");
  fillToast(node, kind, title, message, actionHtml, iconUrl);
  host.appendChild(node);
  if (!options.persistent) {
    const timeout = Number(options.timeout ?? (kind === "error" ? 7000 : actionHtml ? 10000 : 4200));
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity .25s";
      setTimeout(() => node.remove(), 260);
    }, timeout);
  }
  return node;
}

/* ================================================================== modal */
function openModal({ title, body = "", footer = "", wide = false, narrow = false, onMount, onClose }) {
  const root = el("modalRoot");
  if (S.modalCleanup) {
    try { S.modalCleanup(); } catch (err) { /* ignore */ }
    S.modalCleanup = null;
  }
  root.hidden = false;
  root.innerHTML = `
    <div class="modal ${wide ? "wide" : ""} ${narrow ? "narrow" : ""}" role="dialog" aria-modal="true">
      <div class="modal-head">
        <h2>${esc(title)}</h2>
        <button class="modal-close" data-modal-close aria-label="close">×</button>
      </div>
      <div class="modal-body">${body}</div>
      ${footer ? `<div class="modal-foot">${footer}</div>` : ""}
    </div>`;
  S.modalCleanup = onClose || null;
  const close = () => closeModal();
  qsa("[data-modal-close]", root).forEach((b) => b.addEventListener("click", close));
  root.addEventListener("click", (event) => {
    if (event.target === root) close();
  });
  const onKey = (event) => {
    if (event.key === "Escape") {
      close();
      document.removeEventListener("keydown", onKey);
    }
  };
  document.addEventListener("keydown", onKey);
  if (onMount) onMount(root, close);
  enhanceSegmented(root);
  return root;
}

function closeModal() {
  if (S.modalCleanup) {
    try { S.modalCleanup(); } catch (err) { /* ignore */ }
    S.modalCleanup = null;
  }
  const root = el("modalRoot");
  root.hidden = true;
  root.innerHTML = "";
}

function confirmDialog(message, onConfirm, danger = true) {
  openModal({
    title: t("common.confirm"),
    narrow: true,
    body: `<p style="color:var(--muted);font-size:13px;line-height:1.6">${esc(message)}</p>`,
    footer: `<button class="btn" data-modal-close>${esc(t("common.cancel"))}</button>
             <button class="btn ${danger ? "btn-danger" : "btn-primary"}" id="confirmBtn">${esc(t("common.confirm"))}</button>`,
    onMount(root, close) {
      qs("#confirmBtn", root).addEventListener("click", () => {
        close();
        onConfirm();
      });
    },
  });
}

/* ============================================================ mirror hint */
/* После нескольких отказов официальных серверов предлагаем перейти на зеркало. */
async function checkNetworkHint() {
  if (S.hintPending || S.hintVisible) return;
  S.hintPending = true;
  try {
    const data = await api("/api/network/hint");
    if (data && data.suggestion) showMirrorHint(data.suggestion);
  } catch (err) {
    /* подсказка не критична для работы */
  } finally {
    S.hintPending = false;
  }
}

function showMirrorHint(suggestion) {
  if (S.hintVisible || !suggestion) return;
  S.hintVisible = true;
  const mirror = String(suggestion.mirror || "");
  openModal({
    title: t("network.hint_title"),
    narrow: true,
    body: `
      <p class="hint" style="line-height:1.7">${esc(t("network.hint_body", { count: suggestion.failures || 0 }))}</p>
      <div class="kv"><span>${esc(t("settings.mirror"))}</span><span class="filename">${esc(mirror)}</span></div>`,
    footer: `<button class="btn" id="mirrorHintLater">${esc(t("network.hint_later"))}</button>
             <button class="btn btn-primary" id="mirrorHintAccept">${esc(t("network.hint_switch"))}</button>`,
    onMount(root, close) {
      qs("#mirrorHintLater", root).addEventListener("click", async () => {
        close();
        try {
          await api("/api/network/hint", { method: "POST", body: { action: "dismiss" } });
        } catch (err) { /* ignore */ }
      });
      qs("#mirrorHintAccept", root).addEventListener("click", async () => {
        close();
        await applyMirrorSource(mirror);
      });
    },
    onClose() {
      S.hintVisible = false;
    },
  });
}

async function applyMirrorSource(mirror) {
  const network = { download_source: "mirror" };
  if (mirror) network.mirror = mirror;
  try {
    const result = await api("/api/settings", { method: "POST", body: { network } });
    S.boot.config = result.config;
    syncSourceFields(result.config);
    toast("success", t("network.hint_switched"), mirror || "");
  } catch (err) {
    toast("error", t("common.error"), err.message);
  }
}

/* Обновляет карточку сети, если она открыта, не сбрасывая остальную форму. */
function syncSourceFields(config) {
  const net = (config && config.network) || {};
  const select = el("downloadSource");
  if (select) select.value = net.download_source || "official";
  const hint = el("sourceHint");
  if (hint) {
    const suffix = net.download_source === "auto" ? "_auto" : net.download_source === "mirror" ? "_mirror" : "";
    hint.textContent = t(`settings.source_hint${suffix}`);
  }
  if (net.mirror) {
    const input = el("mirrorUrl");
    if (input) input.value = net.mirror;
    const preset = el("mirrorPreset");
    if (preset) {
      const match = (S.boot.mirrors || []).find(
        (item) => normalizeMirror(item.url) === normalizeMirror(net.mirror)
      );
      preset.value = match ? match.url : "custom";
    }
  }
}

/* ================================================================== tasks */
function trackTask(task) {
  if (!task || !task.id) return;
  S.tasks.set(task.id, { ...task, handled: false });
  startPolling();
  renderDock();
}

function startPolling() {
  if (S.pollTimer) return;
  S.pollTimer = setInterval(pollTasks, 850);
}

function stopPolling() {
  if (S.pollTimer) {
    clearInterval(S.pollTimer);
    S.pollTimer = null;
  }
}

async function pollTasks() {
  const pending = Array.from(S.tasks.values()).filter((task) => task.status === "queued" || task.status === "running");
  if (!pending.length) {
    stopPolling();
    renderDock();
    return;
  }
  await Promise.all(pending.map(async (task) => {
    try {
      const data = await api(`/api/tasks/${task.id}`);
      const fresh = data.task;
      const old = S.tasks.get(task.id);
      const merged = {
        ...fresh,
        handled: old ? old.handled : false,
        clientName: old ? old.clientName : "",
        clientIcon: old ? old.clientIcon : "",
        clientFile: old ? old.clientFile : "",
      };
      S.tasks.set(task.id, merged);
      if (fresh.status !== "running" && fresh.status !== "queued") {
        handleTaskFinished(merged);
      }
    } catch (err) {
      /* задача могла исчезнуть — не критично */
    }
  }));
  renderDock();
}

/* Окно с живым логом: обновляет текст, пока открыто. */
function openLiveLog({ title, load, active, emptyText }) {
  let timer = null;
  let stopped = false;
  const stop = () => {
    stopped = true;
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
  };
  openModal({
    title,
    wide: true,
    body: `<div class="log-box" data-live-log>${esc(emptyText || "…")}</div>`,
    onMount(root) {
      const box = qs("[data-live-log]", root);
      let last = null;
      const tick = async () => {
        if (stopped) return;
        try {
          const text = String((await load()) || "");
          if (stopped) return;
          if (text !== last) {
            const stick = box.scrollTop + box.clientHeight >= box.scrollHeight - 32;
            box.textContent = text || emptyText || "";
            last = text;
            if (stick) box.scrollTop = box.scrollHeight;
          }
        } catch (err) {
          if (last === null) box.textContent = err.message || String(err);
        }
        if (stopped) return;
        if (active && !active()) {
          stop();
          return;
        }
        timer = setTimeout(tick, 450);
      };
      tick();
    },
    onClose: stop,
  });
}

function openTaskLog(taskId) {
  const task = S.tasks.get(taskId);
  openLiveLog({
    title: task ? task.title : t("tasks.log"),
    emptyText: "…",
    load: async () => {
      const data = await api(`/api/tasks/${taskId}`);
      const fresh = data.task;
      const old = S.tasks.get(taskId);
      const merged = {
        ...fresh,
        handled: old ? old.handled : false,
        clientName: old ? old.clientName : "",
        clientIcon: old ? old.clientIcon : "",
        clientFile: old ? old.clientFile : "",
      };
      S.tasks.set(taskId, merged);
      if (fresh.status !== "running" && fresh.status !== "queued") {
        handleTaskFinished(merged);
      }
      const logs = (fresh.logs || []).slice();
      if (fresh.status === "error" && fresh.error && !logs.some((line) => line.includes(fresh.error))) {
        logs.push(fresh.error);
      }
      if (fresh.status === "cancelled" && !logs.includes(t("tasks.cancelled"))) {
        logs.push(t("tasks.cancelled"));
      }
      if (!logs.length && fresh.status !== "running" && fresh.status !== "queued") {
        logs.push(t("common.success"));
      }
      return logs.join("\n");
    },
    active: () => {
      const current = S.tasks.get(taskId);
      return !!current && (current.status === "running" || current.status === "queued");
    },
  });
}

function handleTaskFinished(task) {
  const current = S.tasks.get(task.id);
  if (current && current.handled) return;
  S.tasks.set(task.id, { ...task, handled: true });

  if (task.status === "error") {
    toast("error", t("toast.task_error", { title: task.clientName || task.title }), task.error || "");
    if (task.kind === "update" && S.updateToast?.isConnected) {
      S.updateToast = showUpdateNotification(currentUpdate(), S.updateToast);
    }
    checkNetworkHint();
    if (task.kind === "mods-update" && S.view === "mods" && S.mods.provider === "local") {
      checkModUpdates(true);
    }
  } else if (task.status === "cancelled") {
    toast("info", t("tasks.cancelled"), task.clientName || task.title, "",
      task.clientIcon || "");
    if (task.kind === "update" && S.updateToast?.isConnected) {
      S.updateToast = showUpdateNotification(currentUpdate(), S.updateToast);
    }
    if (task.kind === "mods-update" && S.view === "mods" && S.mods.provider === "local") {
      checkModUpdates(true);
    }
  } else if (task.status === "done") {
    if (task.kind === "export" && task.result && task.result.filename) {
      const file = encodeURIComponent(task.result.filename);
      toast("success", t("backups.exported"), task.result.filename,
        `<div style="margin-top:6px"><a class="btn btn-sm" href="/api/export/download?file=${file}">${esc(t("backups.download"))}</a></div>`);
    } else if (task.kind === "auth") {
      toast("success", t("accounts.auth_success"), (task.result && task.result.username) || "");
    } else if (task.kind === "import") {
      const result = task.result || {};
      const pack = (result.pack && result.pack.title) || result.profile_name || task.clientName || "";
      const icon = (result.pack && result.pack.icon) || result.icon || task.clientIcon || "";
      toast("success", t("backups.imported"), pack, "", icon);
    } else if (task.kind === "steam-prepare") {
      const result = task.result || {};
      toast("success", t("steam.install_done"), result.profile_name || task.clientName || "");
    } else if (task.kind === "pack-code") {
      const result = task.result || {};
      const name = result.profile_name || task.clientName || "";
      const skipped = (result.skipped || []).length;
      toast("success", t("backups.code_done"), name, skipped
        ? t("backups.code_skipped", { count: skipped }) : "", task.clientIcon || "");
    } else if (task.kind === "mods-update") {
      toast("success", t("mods.updated_done"), task.clientName || "", "",
        task.clientIcon || "");
      if (task.clientFile && S.mods.updates) {
        delete S.mods.updates[task.clientFile];
      } else {
        S.mods.updates = {};
      }
      S.mods.updatesChecked = false;
      if (S.view === "mods" && S.mods.provider === "local") checkModUpdates(true);
    } else if (String(task.kind || "").startsWith("mods-")) {
      toast("success", t("mods.installed_done"), task.clientName || "", "",
        task.clientIcon || "");
    } else if (task.kind === "update") {
      const version = (task.result && task.result.version) || "";
      const optimistic = {
        ...currentUpdate(),
        pending: true,
        pending_version: version || currentUpdate().pending_version || "",
        latest: version || currentUpdate().latest || "",
      };
      S.update = optimistic;
      if (S.boot) S.boot.update = optimistic;
      S.updateToast = showUpdateNotification(optimistic, S.updateToast);
      refreshUpdateStatus().then((fresh) => {
        S.update = fresh;
        if (S.boot) S.boot.update = fresh;
        S.updateToast = showUpdateNotification(fresh, S.updateToast);
        if (S.view === "settings") renderUpdateBox(fresh);
      });
    } else {
      toast("success", task.title, t("common.success"));
    }
  }
  refreshProfiles();
  if (task.kind === "auth") refreshAccounts();
  if (S.view === "mods") loadInstalled(S.mods.profileId);
  if (S.view === "backups") loadExports();
}

function renderDock() {
  const dock = el("taskDock");
  const tasks = Array.from(S.tasks.values())
    .filter((task) => (task.status === "running" || task.status === "queued" || task.status === "error")
      && !S.dismissed.has(task.id))
    .slice(0, 3);
  if (!tasks.length) {
    dock.hidden = true;
    dock.innerHTML = "";
    return;
  }
  dock.hidden = false;
  const minimized = !!S.dockMinimized;
  const head = `
    <div class="dock-head">
      <span class="dock-title">${svg("spark", 14)} ${esc(t("tasks.dock"))} <span class="badge">${tasks.length}</span></span>
      <span class="dock-buttons">
        <button class="dock-btn" type="button" data-dock-toggle
          title="${esc(minimized ? t("tasks.expand") : t("tasks.collapse"))}"
          aria-label="${esc(minimized ? t("tasks.expand") : t("tasks.collapse"))}">${svg(minimized ? "chevron-up" : "chevron-down", 15)}</button>
        ${minimized ? "" : `<button class="dock-btn" type="button" data-dock-hide
          title="${esc(t("tasks.hide_all"))}" aria-label="${esc(t("tasks.hide_all"))}">${svg("x", 15)}</button>`}
      </span>
    </div>`;
  const cards = tasks.map((task) => {
    const statusKey = task.status === "error" ? "tasks.error" : task.status === "queued" ? "tasks.queued" : "tasks.active";
    const stage = task.stage ? t(`stage.${task.stage}`) : "";
    const detail = task.detail || "";
    const percent = Math.max(0, Math.min(100, Number(task.percent) || 0));
    const title = task.clientName || task.title;
    const iconUrl = String(task.clientIcon || "").trim();
    return `
      <div class="task-card ${task.status === "error" ? "error" : ""}">
        <div class="t-head">
          <div class="t-title-wrap">
            ${iconUrl ? `<span class="task-icon"><img src="${esc(iconUrl)}" alt="" loading="lazy" referrerpolicy="no-referrer"></span>` : ""}
            <div class="t-title" title="${esc(title)}">${esc(title)}</div>
          </div>
          <div class="t-head-right">
            <span class="badge ${task.status === "error" ? "red" : "green"}">${esc(t(statusKey))}</span>
            <button class="dock-btn" type="button" data-task-dismiss="${esc(task.id)}"
              title="${esc(t("common.close"))}" aria-label="${esc(t("common.close"))}">${svg("x", 13)}</button>
          </div>
        </div>
        <div class="t-stage"><span>${esc(stage)}</span><span>${percent.toFixed(0)}%</span></div>
        <div class="progress ${task.status === "error" ? "error" : ""}"><div style="width:${percent}%"></div></div>
        ${detail ? `<div class="t-stage" style="margin-top:6px"><span>${esc(detail)}</span></div>` : ""}
        ${task.status === "error" && task.error ? `<div class="t-error">${esc(task.error)}</div>` : ""}
        <div style="display:flex;justify-content:flex-end;gap:10px;margin-top:8px">
          ${task.logs && task.logs.length ? `<button class="link-btn" data-task-log="${esc(task.id)}">${esc(t("tasks.log"))}</button>` : ""}
          ${task.status === "running" || task.status === "queued" ? `<button class="link-btn" style="color:var(--danger)" data-task-cancel="${esc(task.id)}">${esc(t("tasks.cancel"))}</button>` : ""}
        </div>
      </div>`;
  }).join("");

  dock.innerHTML = minimized
    ? `<div class="dock-pill">${head}</div>`
    : `<div class="dock-panel">${head}${cards}</div>`;

  qsa("[data-dock-toggle]", dock).forEach((btn) => {
    btn.addEventListener("click", () => {
      S.dockMinimized = !S.dockMinimized;
      try { localStorage.setItem("ml.dock.minimized", S.dockMinimized ? "1" : "0"); } catch (err) { /* ignore */ }
      renderDock();
    });
  });
  qsa("[data-dock-hide]", dock).forEach((btn) => {
    btn.addEventListener("click", () => {
      tasks.forEach((task) => S.dismissed.add(task.id));
      renderDock();
    });
  });
  qsa("[data-task-dismiss]", dock).forEach((btn) => {
    btn.addEventListener("click", () => {
      S.dismissed.add(btn.dataset.taskDismiss);
      renderDock();
    });
  });
  qsa("[data-task-cancel]", dock).forEach((btn) => {
    btn.addEventListener("click", async () => {
      try { await api(`/api/tasks/${btn.dataset.taskCancel}/cancel`, { method: "POST" }); } catch (err) { /* ignore */ }
    });
  });
  qsa("[data-task-log]", dock).forEach((btn) => {
    btn.addEventListener("click", () => openTaskLog(btn.dataset.taskLog));
  });
}

/* ================================================================== data */
async function refreshProfiles() {
  try {
    const [data, running] = await Promise.all([
      api("/api/profiles"),
      api("/api/running").catch(() => ({ running: {} })),
    ]);
    S.profiles = data.profiles || [];
    S.running = running.running || {};
    if (S.view === "profiles") renderView();
    if (S.view === "mods") renderModsProfileSelect();
  } catch (err) { /* ignore */ }
}

/* Пока лаунчер открыт, следим за запущенными играми: если игрок закрыл игру
   сам, сервер уберёт процесс из /api/running, и карточка снова покажет
   «Играть» вместо устаревшей кнопки «Остановить». */
let runningPoll = null;

function startRunningPoll() {
  if (runningPoll) return;
  runningPoll = setInterval(pollRunning, 2500);
}

async function pollRunning() {
  try {
    const data = await api("/api/running");
    const running = data.running || {};
    if (JSON.stringify(S.running) === JSON.stringify(running)) return;
    const stopped = Object.keys(S.running).filter((id) => !(id in running));
    S.running = running;
    if (stopped.length) {
      const stoppedProfiles = stopped
        .map((id) => S.profiles.find((item) => item.id === id) || {})
        .filter((profile) => profile.name);
      const names = stoppedProfiles.map((profile) => profile.name);
      toast("info", t("profiles.game_stopped"), names.join(", "), "",
        (stoppedProfiles[0] || {}).icon || "");
      await refreshProfiles();
      return;
    }
    if (S.view === "profiles") renderView();
  } catch (err) {
    /* сервер занят — проверим на следующем тике */
  }
}

async function refreshAccounts() {
  try {
    const data = await api("/api/accounts");
    S.accounts = data.accounts || [];
    renderBrandAccount();
    if (S.view === "accounts") renderView();
  } catch (err) { /* ignore */ }
}

async function loadVersions() {
  if (S.versions) return S.versions;
  const data = await api("/api/versions");
  S.versions = data.versions || [];
  return S.versions;
}

/* ================================================================== routing */
function navigate(view) {
  S.view = view;
  qsa(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  renderView();
}

function renderView() {
  disposeSkinPreview();
  const host = el("view");
  if (S.view === "profiles") renderProfiles(host);
  else if (S.view === "mods") renderMods(host);
  else if (S.view === "accounts") renderAccounts(host);
  else if (S.view === "settings") renderSettings(host);
  else if (S.view === "backups") renderBackups(host);
  enhanceSegmented(host);
}

/* Плавное переключение сегментов: под кнопками ездит «стеклянный» бегунок. */
function placeSegThumb(group) {
  const thumb = group.querySelector(":scope > .seg-thumb");
  if (!thumb) return;
  const active = group.querySelector("button.active");
  if (!active) {
    thumb.style.opacity = "0";
    return;
  }
  thumb.style.opacity = "1";
  thumb.style.width = `${active.offsetWidth}px`;
  thumb.style.height = `${active.offsetHeight}px`;
  thumb.style.transform = `translate(${active.offsetLeft}px, ${active.offsetTop}px)`;
}

function enhanceSegmented(root = document) {
  qsa(".segmented, .lang-switch", root).forEach((group) => {
    if (!group.querySelector("button")) return;
    group.classList.add("has-thumb");
    if (!group.querySelector(":scope > .seg-thumb")) {
      const thumb = document.createElement("span");
      thumb.className = "seg-thumb";
      thumb.setAttribute("aria-hidden", "true");
      group.appendChild(thumb);
    }
    if (!group.dataset.segBound) {
      group.dataset.segBound = "1";
      group.addEventListener("click", (event) => {
        if (!event.target.closest("button")) return;
        requestAnimationFrame(() => placeSegThumb(group));
      });
    }
    placeSegThumb(group);
  });
}

window.addEventListener("resize", () => {
  qsa(".segmented, .lang-switch").forEach(placeSegThumb);
});

/* ================================================================== profiles */
function renderProfiles(host) {
  const profiles = S.profiles || [];
  host.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${esc(t("profiles.title"))}</h1>
        <p class="sub">${esc(t("profiles.subtitle"))} · ${esc(t("profiles.count", { count: profiles.length }))}</p>
      </div>
      <div class="head-actions">
        <button class="btn btn-primary" id="newProfileBtn">${svg("plus", 16)} ${esc(t("profiles.new"))}</button>
      </div>
    </div>
    ${profiles.length ? `<div class="profile-grid">${profiles.map(profileCard).join("")}</div>` : `
      <div class="empty">
        <div class="empty-icon">${svg("box", 34)}</div>
        <h3>${esc(t("profiles.empty"))}</h3>
        <p>${esc(t("profiles.empty_hint"))}</p>
        <button class="btn btn-primary" id="emptyNewBtn">${svg("plus", 16)} ${esc(t("profiles.new"))}</button>
      </div>`}`;

  el("newProfileBtn")?.addEventListener("click", () => openProfileModal());
  el("emptyNewBtn")?.addEventListener("click", () => openProfileModal());

  qsa("[data-profile-action]", host).forEach((btn) => {
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      handleProfileAction(btn.dataset.profileAction, btn.dataset.id);
    });
  });

  qsa("[data-menu-toggle]", host).forEach((btn) => {
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      const wrap = btn.closest(".menu-wrap");
      const existing = qs(".dropdown", wrap);
      qsa(".dropdown", host).forEach((d) => d.remove());
      qsa(".profile-card.menu-open", host).forEach((card) => card.classList.remove("menu-open"));
      if (existing) return;
      const card = btn.closest(".profile-card");
      if (card) card.classList.add("menu-open");
      const menu = document.createElement("div");
      menu.className = "dropdown";
      menu.innerHTML = `
        <button data-profile-action="edit" data-id="${esc(btn.dataset.id)}">${svg("edit", 15)} ${esc(t("profiles.edit"))}</button>
        <button data-profile-action="clone" data-id="${esc(btn.dataset.id)}">${svg("copy", 15)} ${esc(t("profiles.clone"))}</button>
        <button data-profile-action="export" data-id="${esc(btn.dataset.id)}">${svg("archive", 15)} ${esc(t("profiles.export"))}</button>
        <button data-profile-action="share" data-id="${esc(btn.dataset.id)}">${svg("users", 15)} ${esc(t("profiles.share"))}</button>
        <button data-profile-action="steam" data-id="${esc(btn.dataset.id)}">${svg("play", 15)} ${esc(t("profiles.steam"))}</button>
        <button data-profile-action="logs" data-id="${esc(btn.dataset.id)}">${svg("terminal", 15)} ${esc(t("profiles.logs"))}</button>
        <button data-profile-action="folder" data-id="${esc(btn.dataset.id)}">${svg("folder", 15)} ${esc(t("profiles.open_folder"))}</button>
        <button class="danger" data-profile-action="delete" data-id="${esc(btn.dataset.id)}">${svg("trash", 15)} ${esc(t("profiles.delete"))}</button>`;
      wrap.appendChild(menu);
      // Меню по умолчанию раскрывается вверх. Для первого ряда места сверху
      // не хватает — тогда раскрываем вниз и ограничиваем высоту экраном.
      const rect = btn.getBoundingClientRect();
      const above = rect.top - 12;
      const below = window.innerHeight - rect.bottom - 12;
      const menuHeight = menu.offsetHeight;
      const openDown = below >= menuHeight || below > above;
      if (openDown) menu.classList.add("dropdown-down");
      const available = openDown ? below : above;
      if (available < menuHeight) {
        menu.style.maxHeight = `${Math.max(120, available)}px`;
        menu.style.overflowY = "auto";
      }
      qsa("[data-profile-action]", menu).forEach((item) => {
        item.addEventListener("click", (ev) => {
          ev.stopPropagation();
          menu.remove();
          card?.classList.remove("menu-open");
          handleProfileAction(item.dataset.profileAction, item.dataset.id);
        });
      });
    });
  });

  // Недоступная иконка сборки не должна оставлять пустой квадрат.
  qsa(".profile-icon.has-image img", host).forEach((img) => {
    img.addEventListener("error", () => {
      const box = img.parentElement;
      if (!box) return;
      box.classList.remove("has-image");
      box.textContent = box.dataset.initials || "?";
    });
  });
}

const PROFILE_ICONS = ["🌿", "💎", "⛏️", "⚔️", "🛡️", "🧪", "🔥", "⭐", "🧭", "🍀", "🌙", "⚡"];

function profileInitials(profile) {
  return (profile.name || "?").trim().slice(0, 2).toUpperCase();
}

function profileIconHtml(profile, extra = "") {
  const icon = String(profile.icon || "").trim();
  const loader = profile.loader || "vanilla";
  const initials = profileInitials(profile);
  const cls = `profile-icon loader-${esc(loader)}${extra ? ` ${extra}` : ""}`;
  if (/^https?:\/\//i.test(icon)) {
    return `<div class="${cls} has-image" data-initials="${esc(initials)}"><img src="${esc(icon)}" alt="" loading="lazy" referrerpolicy="no-referrer"></div>`;
  }
  if (icon) return `<div class="${cls} emoji" data-initials="${esc(initials)}">${esc(icon)}</div>`;
  return `<div class="${cls}" data-initials="${esc(initials)}">${esc(initials)}</div>`;
}

function profileCard(profile) {
  const running = !!S.running[profile.id];
  const loader = profile.loader || "vanilla";
  const status = running
    ? `<span class="badge green"><span class="dot"></span>${esc(t("profiles.running"))}</span>`
    : profile.ready
      ? `<span class="badge green"><span class="dot"></span>${esc(t("profiles.ready"))}</span>`
      : `<span class="badge amber"><span class="dot"></span>${esc(t("profiles.not_installed"))}</span>`;
  return `
    <article class="profile-card">
      <div class="profile-top">
        ${profileIconHtml(profile)}
        <div style="flex:1;min-width:0">
          <div class="profile-name">${esc(profile.name)}</div>
          <div class="profile-badges">
            <span class="badge">${esc(profile.mc_version)}</span>
            <span class="badge violet">${esc(loaderLabel(loader))}${profile.loader_version ? ` ${esc(profile.loader_version)}` : ""}</span>
            ${status}
          </div>
        </div>
      </div>
      <div class="profile-meta">
        <span>${esc(t("profiles.last_played"))}: ${esc(fmtDate(profile.last_played))}</span>
        <span>${esc(t("profiles.play_time"))}: ${esc(fmtPlay(profile.play_time))}</span>
      </div>
      <div class="profile-actions">
        ${running
          ? `<button class="btn btn-danger" data-profile-action="stop" data-id="${esc(profile.id)}">${svg("stop", 15)} ${esc(t("profiles.stop"))}</button>`
          : profile.ready
            ? `<button class="btn btn-primary" data-profile-action="launch" data-id="${esc(profile.id)}">${svg("play", 15)} ${esc(t("profiles.launch"))}</button>`
            : `<button class="btn btn-primary" data-profile-action="install" data-id="${esc(profile.id)}">${svg("download", 15)} ${esc(t("profiles.install"))}</button>`}
        <button class="btn btn-ghost" data-profile-action="edit" data-id="${esc(profile.id)}">${esc(t("profiles.edit"))}</button>
        <div class="menu-wrap">
          <button class="btn btn-icon" data-menu-toggle data-id="${esc(profile.id)}" aria-label="menu">${svg("dots", 16)}</button>
        </div>
      </div>
    </article>`;
}

async function handleProfileAction(action, id) {
  const profile = S.profiles.find((item) => item.id === id);
  if (!profile) return;
  if (action === "launch") return launchProfile(id);
  if (action === "stop") return stopProfile(id);
  if (action === "install") return installProfile(id);
  if (action === "edit") return openProfileModal(profile);
  if (action === "clone") {
    try {
      await api(`/api/profiles/${id}/clone`, { method: "POST", body: {} });
      toast("success", t("profiles.cloned"), profile.name, "", profile.icon || "");
      refreshProfiles();
    } catch (err) { toast("error", t("common.error"), err.message); }
    return;
  }
  if (action === "export") return exportProfile(id);
  if (action === "share") return shareProfileCode(id);
  if (action === "steam") return openSteamModal(profile);
  if (action === "logs") return showLogs(id);
  if (action === "folder") {
    try {
      await api("/api/folder", { method: "POST", body: { profile: id } });
    } catch (err) { toast("error", t("common.error"), err.message); }
    return;
  }
  if (action === "delete") {
    confirmDialog(t("profiles.delete_confirm", { name: profile.name }), async () => {
      try {
        await api(`/api/profiles/${id}`, { method: "DELETE" });
        toast("success", t("profiles.deleted"), profile.name, "", profile.icon || "");
        refreshProfiles();
      } catch (err) { toast("error", t("common.error"), err.message); }
    });
  }
}

async function launchProfile(id) {
  try {
    await api(`/api/profiles/${id}/launch`, { method: "POST" });
    const profile = (S.profiles || []).find((item) => item.id === id) || {};
    S.running[id] = true;
    toast("success", t("profiles.launch_started"), profile.name || "", "",
      profile.icon || "");
    showLogs(id);
    setTimeout(refreshProfiles, 1500);
  } catch (err) {
    toast("error", t("profiles.launch_failed"), err.message);
  }
}

async function stopProfile(id) {
  try {
    await api(`/api/profiles/${id}/stop`, { method: "POST" });
    delete S.running[id];
    refreshProfiles();
  } catch (err) { toast("error", t("common.error"), err.message); }
}

async function installProfile(id) {
  try {
    const profile = (S.profiles || []).find((item) => item.id === id) || {};
    const data = await api(`/api/profiles/${id}/install`, { method: "POST" });
    trackTask(data.task);
    toast("success", t("profiles.install_started"), profile.name || "", "",
      profile.icon || "");
    openTaskLog(data.task.id);
  } catch (err) { toast("error", t("common.error"), err.message); }
}

async function exportProfile(id) {
  try {
    const data = await api(`/api/profiles/${id}/export`, { method: "POST", body: {} });
    trackTask(data.task);
    toast("success", t("backups.export_started"));
  } catch (err) { toast("error", t("common.error"), err.message); }
}

function showLogs(id) {
  openLiveLog({
    title: t("profiles.logs_title"),
    emptyText: t("profiles.logs_empty"),
    load: async () => {
      const data = await api(`/api/profiles/${id}/logs?lines=400`);
      return data.log || "";
    },
    active: () => true,
  });
}

/* ============================================================ profile modal */
async function openProfileModal(profile = null) {
  const editing = !!profile;
  const draft = {
    loader: profile ? profile.loader || "vanilla" : "vanilla",
    mc: profile ? profile.mc_version : "",
    icon: profile ? profile.icon || "" : "",
  };
  const memory = (profile && profile.memory) || { inherit: true, xms: "", xmx: "", jvm_args: "" };
  const inheritedIcon = /^https?:\/\//i.test(draft.icon) ? draft.icon : "";

  openModal({
    title: editing ? t("profiles.edit_title") : t("profiles.new_title"),
    wide: true,
    body: `
      <form id="profileForm" autocomplete="off">
        <div class="field">
          <label>${esc(t("profiles.field_name"))}</label>
          <div class="profile-icon-row">
            <div id="profileIconPreview">${profileIconHtml({ name: profile ? profile.name : "", icon: draft.icon, loader: draft.loader }, "sm")}</div>
            <input class="input" name="name" required maxlength="80" placeholder="${esc(t("profiles.field_name_ph"))}" value="${esc(profile ? profile.name : "")}">
            <button type="button" class="btn btn-sm" id="profileIconToggle">${svg("edit", 14)} ${esc(t("profiles.icon"))}</button>
            <div class="profile-icon-pop" id="profileIconPop" hidden>
              <div class="profile-icon-grid" id="profileIconGrid">
                ${inheritedIcon ? `<button type="button" class="profile-icon-choice pack ${draft.icon === inheritedIcon ? "active" : ""}" data-profile-icon="${esc(inheritedIcon)}" title="${esc(t("profiles.icon_from_pack"))}"><img src="${esc(inheritedIcon)}" alt="" referrerpolicy="no-referrer"></button>` : ""}
                ${PROFILE_ICONS.map((icon) => `<button type="button" class="profile-icon-choice ${draft.icon === icon ? "active" : ""}" data-profile-icon="${esc(icon)}">${icon}</button>`).join("")}
                <button type="button" class="profile-icon-choice reset ${draft.icon ? "" : "active"}" data-profile-icon="" title="${esc(t("profiles.icon_reset"))}">${svg("refresh", 14)}</button>
              </div>
              <div class="hint">${esc(t("profiles.icon_hint"))}</div>
            </div>
          </div>
        </div>
        <div class="row">
          <div class="field">
            <label>${esc(t("profiles.field_mc"))}</label>
            <select class="select" name="mc_version" id="mcSelect"><option>${esc(t("common.loading"))}</option></select>
          </div>
          <div class="field">
            <label>${esc(t("profiles.field_loader"))}</label>
            <div class="segmented" id="loaderSeg">
              ${["vanilla", "fabric", "forge", "neoforge"].map((key) => `
                <button type="button" data-loader="${key}" class="${draft.loader === key ? "active" : ""}">${esc(loaderLabel(key))}</button>`).join("")}
            </div>
          </div>
        </div>
        <div class="field">
          <label>${esc(t("profiles.field_loader_version"))}</label>
          <select class="select" name="loader_version" id="loaderSelect" disabled><option value="">—</option></select>
          <div class="hint" id="loaderHint"></div>
        </div>
        <div class="divider"></div>
        <div class="field">
          <label class="check"><input type="checkbox" name="mem_inherit" id="memInherit" ${memory.inherit ? "checked" : ""}> ${esc(t("profiles.field_inherit"))} — ${esc(t("profiles.field_memory"))}</label>
        </div>
        <div class="row" id="memRow" ${memory.inherit ? 'style="opacity:.5"' : ""}>
          <div class="field"><label>${esc(t("profiles.field_xms"))}</label><input class="input" name="xms" placeholder="2G" value="${esc(memory.xms || "")}"></div>
          <div class="field"><label>${esc(t("profiles.field_xmx"))}</label><input class="input" name="xmx" placeholder="4G" value="${esc(memory.xmx || "")}"></div>
        </div>
        <div class="field">
          <label>${esc(t("profiles.field_jvm"))} <span class="tiny muted">(${esc(t("common.optional"))})</span></label>
          <textarea class="textarea" name="jvm_args" placeholder="-XX:+UseG1GC">${esc(memory.jvm_args || "")}</textarea>
          <div class="hint">${esc(t("profiles.field_memory_hint"))}</div>
        </div>
      </form>`,
    footer: `
      <button class="btn" data-modal-close>${esc(t("common.cancel"))}</button>
      <button class="btn btn-primary" id="saveProfileBtn">${esc(editing ? t("common.save") : t("profiles.create_and_install"))}</button>`,
    onMount(root, close) {
      const form = qs("#profileForm", root);
      const mcSelect = qs("#mcSelect", root);
      const loaderSelect = qs("#loaderSelect", root);
      const loaderHint = qs("#loaderHint", root);
      const seg = qs("#loaderSeg", root);
      const nameInput = qs('input[name="name"]', form);
      const iconPreview = qs("#profileIconPreview", root);
      const iconGrid = qs("#profileIconGrid", root);
      const iconPop = qs("#profileIconPop", root);
      const iconToggle = qs("#profileIconToggle", root);
      iconToggle.addEventListener("click", (event) => {
        event.stopPropagation();
        iconPop.hidden = !iconPop.hidden;
      });
      const closeIconPopover = (event) => {
        if (iconPop.hidden) return;
        if (event.target.closest("#profileIconPop") || event.target.closest("#profileIconToggle")) return;
        iconPop.hidden = true;
      };
      document.addEventListener("click", closeIconPopover);
      S.modalCleanup = () => document.removeEventListener("click", closeIconPopover);

      const paintIconPreview = () => {
        iconPreview.innerHTML = profileIconHtml({
          name: nameInput.value.trim() || (profile ? profile.name : ""),
          icon: draft.icon,
          loader: draft.loader,
        }, "sm");
        const image = qs("img", iconPreview);
        if (image) {
          image.addEventListener("error", () => {
            const box = image.parentElement;
            if (!box) return;
            box.classList.remove("has-image");
            box.textContent = box.dataset.initials || "?";
          });
        }
      };
      const syncIconChoices = () => {
        qsa("[data-profile-icon]", iconGrid).forEach((btn) => {
          btn.classList.toggle("active", btn.dataset.profileIcon === draft.icon);
        });
      };
      qsa("[data-profile-icon]", iconGrid).forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.icon = btn.dataset.profileIcon || "";
          syncIconChoices();
          paintIconPreview();
          iconPop.hidden = true;
        });
      });
      nameInput.addEventListener("input", paintIconPreview);

      const syncMemory = () => {
        const inherit = qs("#memInherit", root).checked;
        qs("#memRow", root).style.opacity = inherit ? "0.5" : "1";
        qsa("input", qs("#memRow", root)).forEach((i) => (i.disabled = inherit));
      };
      qs("#memInherit", root).addEventListener("change", syncMemory);
      syncMemory();

      loadVersions().then((versions) => {
        mcSelect.innerHTML = versions.map((v) => `<option value="${esc(v.id)}">${esc(v.id)}</option>`).join("");
        if (draft.mc) mcSelect.value = draft.mc;
        draft.mc = mcSelect.value;
        loadLoaderVersions();
      }).catch((err) => {
        mcSelect.innerHTML = `<option value="">${esc(t("common.error"))}</option>`;
        loaderHint.textContent = err.message;
      });

      mcSelect.addEventListener("change", () => {
        draft.mc = mcSelect.value;
        loadLoaderVersions();
      });

      qsa("[data-loader]", seg).forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.loader = btn.dataset.loader;
          qsa("[data-loader]", seg).forEach((b) => b.classList.toggle("active", b === btn));
          paintIconPreview();
          loadLoaderVersions();
        });
      });

      let requestId = 0;
      async function loadLoaderVersions() {
        requestId += 1;
        const myRequest = requestId;
        const loader = draft.loader;
        const mc = draft.mc;
        loaderSelect.innerHTML = "";
        loaderSelect.disabled = true;
        if (loader === "vanilla" || !mc) {
          loaderSelect.innerHTML = `<option value="">—</option>`;
          loaderHint.textContent = "";
          return;
        }
        loaderHint.textContent = t("loader.loading");
        try {
          const data = await api(`/api/loaders?mc=${encodeURIComponent(mc)}&loader=${encodeURIComponent(loader)}`);
          if (myRequest !== requestId) return;
          const versions = data.versions || [];
          if (!versions.length) {
            loaderHint.textContent = t("loader.no_versions");
            loaderSelect.innerHTML = `<option value="">—</option>`;
            return;
          }
          const recommended = (data.promotions && data.promotions.recommended) || "";
          loaderSelect.innerHTML = versions.map((item) => {
            const marks = [];
            if (item.id === recommended) marks.push(t("loader.recommended"));
            if (item.stable) marks.push(t("loader.latest"));
            return `<option value="${esc(item.version)}">${esc(item.version)}${marks.length ? ` — ${esc([...new Set(marks)].join(", "))}` : ""}</option>`;
          }).join("");
          const preferred = (profile && profile.loader === loader && profile.mc_version === mc && profile.loader_version)
            || (recommended && versions.some((v) => v.version === recommended) ? recommended : "")
            || (versions.find((v) => v.stable) || versions[0]).version;
          if (preferred) loaderSelect.value = preferred;
          loaderSelect.disabled = false;
          loaderHint.textContent = t("mods.dependencies_note");
        } catch (err) {
          if (myRequest !== requestId) return;
          loaderHint.textContent = err.message;
          loaderSelect.innerHTML = `<option value="">—</option>`;
        }
      }

      const saveBtn = qs("#saveProfileBtn", root);
      saveBtn.addEventListener("click", async () => {
        const data = new FormData(form);
        const payload = {
          name: String(data.get("name") || "").trim(),
          mc_version: String(data.get("mc_version") || ""),
          loader: draft.loader,
          loader_version: draft.loader === "vanilla" ? "" : String(data.get("loader_version") || ""),
          icon: draft.icon,
          memory: {
            inherit: !!data.get("mem_inherit"),
            xms: String(data.get("xms") || ""),
            xmx: String(data.get("xmx") || ""),
            jvm_args: String(data.get("jvm_args") || ""),
          },
        };
        if (!payload.name) { toast("error", t("common.error"), t("profiles.field_name")); return; }
        if (!payload.mc_version) { toast("error", t("common.error"), t("profiles.field_mc")); return; }
        if (payload.loader !== "vanilla" && !payload.loader_version) {
          toast("error", t("common.error"), t("profiles.field_loader_version"));
          return;
        }
        saveBtn.disabled = true;
        let newTaskId = null;
        try {
          if (editing) {
            await api(`/api/profiles/${profile.id}`, { method: "PUT", body: payload });
            toast("success", t("profiles.saved"), payload.name, "", payload.icon);
          } else {
            const result = await api("/api/profiles", { method: "POST", body: payload });
            if (result.task) {
              trackTask(result.task);
              newTaskId = result.task.id;
            }
            toast("success", t("profiles.created"), payload.name, "", payload.icon);
          }
          close();
          if (newTaskId) openTaskLog(newTaskId);
          refreshProfiles();
        } catch (err) {
          toast("error", t("common.error"), err.message);
          saveBtn.disabled = false;
        }
      });
    },
  });
}

/* ================================================================== mods */
const MOD_FOLDER_KIND = {
  mods: "mod",
  resourcepacks: "resourcepack",
  shaderpacks: "shader",
};

const SORT_OPTIONS = [
  ["relevance", "mods.sort.relevance"],
  ["downloads", "mods.sort.downloads"],
  ["follows", "mods.sort.follows"],
  ["newest", "mods.sort.newest"],
  ["updated", "mods.sort.updated"],
];

function sortOptionsHtml(current) {
  return SORT_OPTIONS.map(([value, key]) =>
    `<option value="${value}" ${value === current ? "selected" : ""}>${esc(t(key))}</option>`
  ).join("");
}

async function loadCategories(kind, store) {
  if (store[kind]) return store[kind];
  try {
    const data = await api(`/api/mods/categories?kind=${encodeURIComponent(kind)}`);
    store[kind] = Array.isArray(data.categories) ? data.categories : [];
  } catch (err) {
    store[kind] = [];
  }
  return store[kind];
}

async function fillCategorySelect(select, kind, selected, store) {
  if (!select) return;
  const list = await loadCategories(kind, store);
  if (!select.isConnected) return;
  const current = selected || "";
  select.innerHTML = `<option value="">${esc(t("mods.all_categories"))}</option>` +
    list.map((item) => `<option value="${esc(item.name)}">${esc(item.name)}</option>`).join("");
  select.value = list.some((item) => item.name === current) ? current : "";
}

function syncModFilters() {
  const isModrinth = S.mods.provider === "modrinth";
  const sortField = el("modsSortField");
  const categoryField = el("modsCategoryField");
  if (sortField) sortField.hidden = !isModrinth;
  if (categoryField) categoryField.hidden = !isModrinth;
  if (!isModrinth) return;
  const select = el("modsCategory");
  fillCategorySelect(select, S.mods.kind, S.mods.category, S.mods.categoryCache).then(() => {
    if (select && select.isConnected && select.value !== S.mods.category) {
      S.mods.category = select.value || "";
    }
  });
}

function currentModsProfile() {
  return (S.profiles || []).find((p) => p.id === S.mods.profileId) || null;
}

function updateModsToolbar() {
  const input = el("modsQuery");
  const button = el("modsSearchBtn");
  const local = S.mods.provider === "local";
  if (input) input.placeholder = local ? t("mods.filter_ph") : t("mods.search_ph");
  if (button) {
    button.innerHTML = `${svg("search", 16)} ${esc(local ? t("mods.filter_btn") : t("mods.search_btn"))}`;
  }
}

function paintModResults() {
  const box = el("modsResults");
  if (!box) return;
  box.innerHTML = renderModResults();
  bindModActions(box);
}

function renderMods(host) {
  const profile = currentModsProfile();
  if (!profile && S.profiles.length) S.mods.profileId = S.profiles[0].id;
  host.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${esc(t("mods.title"))}</h1>
        <p class="sub">${esc(t("mods.subtitle"))}</p>
      </div>
      <div class="head-actions">
        <div class="segmented" id="providerSeg">
          <button data-provider="modrinth" class="${S.mods.provider === "modrinth" ? "active" : ""}">${esc(t("mods.source.modrinth"))}</button>
          <button data-provider="curseforge" class="${S.mods.provider === "curseforge" ? "active" : ""}">${esc(t("mods.source.curseforge"))}</button>
          <button data-provider="local" class="${S.mods.provider === "local" ? "active" : ""}">${esc(t("mods.source.local"))}</button>
        </div>
      </div>
    </div>
    ${S.profiles.length ? `
      <div class="mods-toolbar">
        <div class="field" style="margin:0;min-width:200px">
          <label>${esc(t("mods.profile"))}</label>
          <select class="select" id="modsProfile"><option value="">${esc(t("mods.select_profile"))}</option>
            ${S.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === S.mods.profileId ? "selected" : ""}>${esc(p.name)} · ${esc(p.mc_version)}</option>`).join("")}
          </select>
        </div>
        <div class="segmented" id="kindSeg">
          <button data-kind="mod" class="${S.mods.kind === "mod" ? "active" : ""}">${esc(t("mods.kind.mod"))}</button>
          <button data-kind="resourcepack" class="${S.mods.kind === "resourcepack" ? "active" : ""}">${esc(t("mods.kind.resourcepack"))}</button>
          <button data-kind="shader" class="${S.mods.kind === "shader" ? "active" : ""}">${esc(t("mods.kind.shader"))}</button>
        </div>
        <div class="search">
          <input class="input" id="modsQuery" placeholder="${esc(S.mods.provider === "local" ? t("mods.filter_ph") : t("mods.search_ph"))}" value="${esc(S.mods.query)}">
          <button class="btn btn-primary" id="modsSearchBtn">${svg("search", 16)} ${esc(S.mods.provider === "local" ? t("mods.filter_btn") : t("mods.search_btn"))}</button>
        </div>
        <div class="field" id="modsSortField" style="margin:0;min-width:150px" ${S.mods.provider === "modrinth" ? "" : "hidden"}>
          <label>${esc(t("mods.sort"))}</label>
          <select class="select" id="modsSort">${sortOptionsHtml(S.mods.sort)}</select>
        </div>
        <div class="field" id="modsCategoryField" style="margin:0;min-width:160px" ${S.mods.provider === "modrinth" ? "" : "hidden"}>
          <label>${esc(t("mods.category"))}</label>
          <select class="select" id="modsCategory"><option value="">${esc(t("mods.all_categories"))}</option></select>
        </div>
        <button class="btn btn-icon" id="modsReload" title="${esc(t("common.refresh"))}">${svg("refresh", 16)}</button>
      </div>
      <div id="cfKeyHint" class="hint" style="margin-bottom:12px" ${S.mods.provider === "curseforge" && !S.boot.config.curseforge_api_key_set ? "" : "hidden"}>${esc(t("mods.cf_key_hint"))} <button class="link-btn" id="goSettings">${esc(t("nav.settings"))}</button></div>
      <div id="modsResults">${renderModResults()}</div>` : `
      <div class="empty">
        <div class="empty-icon">${svg("package", 34)}</div>
        <h3>${esc(t("profiles.empty"))}</h3>
        <p>${esc(t("profiles.empty_hint"))}</p>
        <button class="btn btn-primary" id="modsGoProfiles">${esc(t("nav.profiles"))}</button>
      </div>`}`;

  el("modsGoProfiles")?.addEventListener("click", () => navigate("profiles"));

  el("providerSeg") && qsa("button", el("providerSeg")).forEach((btn) => {
    btn.addEventListener("click", () => {
      if (S.mods.provider === btn.dataset.provider) return;
      S.mods.provider = btn.dataset.provider;
      qsa("button", el("providerSeg")).forEach((b) => b.classList.toggle("active", b === btn));
      const hint = el("cfKeyHint");
      if (hint) hint.hidden = !(S.mods.provider === "curseforge" && !S.boot.config.curseforge_api_key_set);
      updateModsToolbar();
      syncModFilters();
      S.mods.hits = [];
      S.mods.total = 0;
      S.mods.offset = 0;
      if (S.mods.provider === "local") {
        paintModResults();
        // Список мог устареть, пока открыт каталог: после установки файла
        // обновляем его при каждом переходе на «Установленные».
        loadInstalled(S.mods.profileId);
        if (S.mods.profileId && !S.mods.updatesChecked && !S.mods.updatesLoading) {
          checkModUpdates(true);
        }
      } else {
        doSearch(true);
      }
    });
  });
  el("kindSeg") && qsa("button", el("kindSeg")).forEach((btn) => {
    btn.addEventListener("click", () => {
      if (S.mods.kind === btn.dataset.kind) return;
      S.mods.kind = btn.dataset.kind;
      qsa("button", el("kindSeg")).forEach((b) => b.classList.toggle("active", b === btn));
      S.mods.hits = [];
      S.mods.total = 0;
      S.mods.offset = 0;
      S.mods.category = "";
      if (el("modsCategory")) el("modsCategory").value = "";
      if (S.mods.provider === "local") paintModResults();
      else {
        syncModFilters();
        doSearch(true);
      }
    });
  });
  el("modsSort")?.addEventListener("change", (event) => {
    S.mods.sort = event.target.value;
    if (S.mods.provider === "modrinth") doSearch(true);
  });
  el("modsCategory")?.addEventListener("change", (event) => {
    S.mods.category = event.target.value;
    if (S.mods.provider === "modrinth") doSearch(true);
  });
  el("modsProfile")?.addEventListener("change", (event) => {
    S.mods.profileId = event.target.value;
    S.mods.updates = {};
    S.mods.updatesChecked = false;
    S.mods.updatesLoading = false;
    loadInstalled(S.mods.profileId);
    if (S.mods.provider === "local" && S.mods.profileId) checkModUpdates(true);
  });
  el("modsSearchBtn")?.addEventListener("click", () => doSearch(true));
  el("modsQuery")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") doSearch(true);
  });
  el("modsReload")?.addEventListener("click", () => {
    renderView();
    loadInstalled(S.mods.profileId);
    if (S.mods.query) doSearch(true);
  });
  el("goSettings")?.addEventListener("click", () => navigate("settings"));
  syncModFilters();

  bindModActions(host);
  if (S.mods.profileId) {
    loadInstalled(S.mods.profileId);
    // Пустой каталог при входе выглядел как ошибка: сразу показываем
    // популярные проекты, как только открыта вкладка.
    if (S.mods.provider !== "local" && !S.mods.hits.length && !S.mods.loading) {
      doSearch(true);
    }
    if (S.mods.provider === "local" && !S.mods.updatesChecked && !S.mods.updatesLoading) {
      checkModUpdates(true);
    }
  }
}

function renderModResults() {
  if (S.mods.provider === "local") return renderLocalResults();
  if (S.mods.loading) {
    return `<div class="empty" style="padding:34px"><span class="spin"></span><p style="margin-top:10px">${esc(t("common.loading"))}</p></div>`;
  }
  if (!S.mods.hits.length) {
    return `<div class="empty" style="padding:34px"><div class="empty-icon">${svg("search", 30)}</div><p>${esc(S.mods.query ? t("mods.no_results") : t("mods.search_ph"))}</p></div>`;
  }
  return `
    <div class="result-list">${S.mods.hits.map((item) => `
      <div class="mod-card" data-open-mod="${esc(item.provider + ":" + item.id)}">
        <div class="mod-icon">${item.icon ? `<img src="${esc(item.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : svg("package", 22)}</div>
        <div class="mod-body">
          <div class="mod-title">${esc(item.name)} ${S.mods.kind === "mod" ? "" : `<span class="badge">${esc(item.provider)}</span>`}</div>
          <div class="mod-desc">${esc(item.description || "")}</div>
          <div class="mod-tags">
            <span>${Number(item.downloads || 0).toLocaleString()} ${esc(t("mods.downloads"))}</span>
            ${item.author ? `<span>· ${esc(t("mods.by_author"))} ${esc(item.author)}</span>` : ""}
          </div>
          <div class="mod-foot">
            <span class="tiny muted">${esc((item.categories || []).slice(0, 3).join(", "))}</span>
            <button class="btn btn-sm btn-primary" data-install-mod="${esc(item.id)}" data-name="${esc(item.name)}" data-icon="${esc(item.icon || "")}">${svg("download", 14)} ${esc(t("mods.install"))}</button>
          </div>
        </div>
      </div>`).join("")}</div>
    ${S.mods.hits.length < S.mods.total ? `<div style="text-align:center;margin-top:14px"><button class="btn" id="modsMore">${esc(t("mods.more"))}</button></div>` : ""}`;
}

function renderLocalResults() {
  const folder = Object.keys(MOD_FOLDER_KIND).find(
    (key) => MOD_FOLDER_KIND[key] === S.mods.kind
  ) || "mods";
  const query = String(S.mods.query || "").trim().toLowerCase();
  const updates = S.mods.updates || {};
  const updateCount = Object.keys(updates).length;
  const items = (S.mods.installed || []).filter((item) => {
    if (item.folder !== folder) return false;
    if (!query) return true;
    return `${item.name} ${item.filename} ${item.project_id || ""}`
      .toLowerCase()
      .includes(query);
  });
  const toolbar = `
    <div class="local-toolbar">
      <button class="btn btn-sm" type="button" data-check-updates ${S.mods.updatesLoading ? "disabled" : ""}>
        ${svg("refresh", 14)} ${esc(t("mods.check_updates"))}
      </button>
      ${S.mods.updatesLoading ? `<span class="spin"></span>` : ""}
      ${S.mods.updatesChecked && !S.mods.updatesLoading
        ? (updateCount
          ? `<span class="badge amber">${esc(t("mods.updates_count", { count: updateCount }))}</span>`
          : `<span class="tiny muted">${esc(t("mods.up_to_date"))}</span>`)
        : ""}
      ${updateCount ? `<button class="btn btn-sm btn-primary" type="button" data-update-all>
        ${svg("download", 14)} ${esc(t("mods.update_all", { count: updateCount }))}
      </button>` : ""}
    </div>`;
  if (!items.length) {
    return `${toolbar}<div class="empty" style="padding:28px"><div class="empty-icon">${svg("package", 30)}</div><p>${esc(query ? t("mods.no_results") : t("mods.local_empty"))}</p></div>`;
  }
  return `${toolbar}<div class="result-list">${items.map((item) => {
    const key = item.provider && item.project_id
      ? `${item.provider}:${item.project_id}`
      : "";
    const icon = key ? S.mods.icons[key] || "" : "";
    const update = updates[item.file];
    const providerLabel = item.provider === "modrinth"
      ? "Modrinth"
      : item.provider === "curseforge" ? "CurseForge" : "";
    return `
      <div class="mod-card local-card" ${key ? `data-open-local="${esc(key)}"` : ""}>
        <div class="mod-icon">${icon ? `<img src="${esc(icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : svg("package", 22)}</div>
        <div class="mod-body">
          <div class="mod-title">${esc(item.name)}
            ${providerLabel ? `<span class="badge">${esc(providerLabel)}</span>` : ""}
            ${update ? `<span class="badge amber">${esc(t("mods.update_badge"))}</span>` : ""}</div>
          <div class="mod-desc">${esc(item.filename)}</div>
          <div class="mod-tags">
            <span>${esc(fmtSize(item.size))}</span>
            <span>· ${esc(item.folder)}</span>
          </div>
        </div>
        <div class="mod-card-actions">
          ${update ? `<button class="btn btn-sm btn-primary" data-update-mod="${esc(item.file)}" data-name="${esc(item.name)}" data-icon="${esc(icon)}">${svg("download", 14)} ${esc(t("mods.update"))}</button>` : ""}
          ${key ? `<button class="btn btn-sm" data-local-details="${esc(key)}">${svg("info", 14)} ${esc(t("mods.details"))}</button>` : ""}
          <button class="btn btn-sm btn-danger" data-remove-mod="${esc(item.file)}" data-name="${esc(item.name)}">${esc(t("mods.remove"))}</button>
        </div>
      </div>`;
  }).join("")}</div>`;
}

async function doSearch(reset = true) {
  const input = el("modsQuery");
  if (input) S.mods.query = input.value.trim();
  if (S.mods.provider === "local") {
    paintModResults();
    return;
  }
  if (S.mods.provider === "curseforge" && !S.boot.config.curseforge_api_key_set) {
    S.mods.hits = [];
    S.mods.total = 0;
    paintModResults();
    return;
  }
  const profile = currentModsProfile();
  if (!profile) {
    toast("error", t("error.no_profile"), t("mods.select_profile"));
    return;
  }
  if (reset) {
    S.mods.offset = 0;
    S.mods.hits = [];
  }
  S.mods.loading = true;
  const box = el("modsResults");
  if (box) box.innerHTML = renderModResults();
  try {
    const params = new URLSearchParams({
      provider: S.mods.provider,
      kind: S.mods.kind,
      q: S.mods.query,
      mc: profile.mc_version || "",
      loader: profile.loader || "vanilla",
      offset: String(S.mods.offset),
      limit: "24",
      sort: S.mods.sort,
      category: S.mods.category,
    });
    const data = await api(`/api/mods/search?${params.toString()}`);
    S.mods.hits = reset ? data.hits : S.mods.hits.concat(data.hits);
    S.mods.total = data.total || S.mods.hits.length;
    S.mods.offset = S.mods.hits.length;
  } catch (err) {
    S.mods.hits = [];
    toast("error", t("common.error"), err.message);
  }
  S.mods.loading = false;
  if (el("modsResults")) {
    el("modsResults").innerHTML = renderModResults();
    bindModActions(el("modsResults"));
    el("modsMore")?.addEventListener("click", () => doSearch(false));
  }
}

function bindModActions(root) {
  qsa("[data-install-mod]", root).forEach((btn) => {
    btn.addEventListener("click", () => installMod(
      btn.dataset.installMod, btn.dataset.name, S.mods.provider, S.mods.kind, btn.dataset.icon || ""
    ));
  });
  qsa("[data-open-mod]", root).forEach((card) => {
    card.addEventListener("click", (event) => {
      if (event.target.closest("[data-install-mod]")) return;
      const item = S.mods.hits.find(
        (hit) => `${hit.provider}:${hit.id}` === card.dataset.openMod
      );
      if (item) openProjectDetails(item, S.mods.kind);
    });
  });

  const localMap = new Map();
  (S.mods.installed || []).forEach((item) => {
    if (item.provider && item.project_id) {
      localMap.set(`${item.provider}:${item.project_id}`, item);
    }
  });
  const openLocal = (key) => {
    const item = localMap.get(key);
    if (!item) return;
    openProjectDetails({
      provider: item.provider,
      id: item.project_id,
      name: item.name,
      icon: S.mods.icons[key] || "",
      downloads: 0,
      categories: [],
      description: "",
    }, MOD_FOLDER_KIND[item.folder] || "mod", {
      canInstall: false,
      installedVersionId: item.version_id || "",
    });
  };
  qsa("[data-open-local]", root).forEach((card) => {
    card.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      openLocal(card.dataset.openLocal);
    });
  });
  qsa("[data-local-details]", root).forEach((btn) => {
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      openLocal(btn.dataset.localDetails);
    });
  });
  qsa("[data-check-updates]", root).forEach((btn) => {
    btn.addEventListener("click", () => checkModUpdates(false));
  });
  qsa("[data-update-all]", root).forEach((btn) => {
    btn.addEventListener("click", () => updateAllMods());
  });
  qsa("[data-update-mod]", root).forEach((btn) => {
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      updateOneMod(btn);
    });
  });

  bindRemoveMods(root, S.mods.profileId);
}

async function checkModUpdates(silent = false) {
  const profile = currentModsProfile();
  if (!profile || S.mods.updatesLoading) return;
  S.mods.updatesLoading = true;
  if (S.mods.provider === "local") paintModResults();
  try {
    const data = await api(`/api/profiles/${profile.id}/mods/updates`);
    if (S.mods.profileId !== profile.id) return;
    S.mods.updates = {};
    (data.updates || []).forEach((update) => {
      if (update.file) S.mods.updates[update.file] = update;
    });
    S.mods.updatesChecked = true;
    if (!silent) {
      const count = Object.keys(S.mods.updates).length;
      if (count) toast("info", t("mods.updates_count", { count }));
      else toast("success", t("mods.up_to_date"));
    }
  } catch (err) {
    if (!silent) toast("error", t("common.error"), err.message);
  } finally {
    S.mods.updatesLoading = false;
    if (S.mods.profileId === profile.id && S.mods.provider === "local") {
      paintModResults();
    }
  }
}

async function updateOneMod(btn) {
  const profile = currentModsProfile();
  if (!profile) return;
  btn.disabled = true;
  try {
    const data = await api(`/api/profiles/${profile.id}/mods/update`, {
      method: "POST",
      body: { file: btn.dataset.updateMod, name: btn.dataset.name },
    });
    trackTask({
      ...data.task,
      clientName: btn.dataset.name || "",
      clientIcon: btn.dataset.icon || "",
      clientFile: btn.dataset.updateMod,
    });
    toast("success", t("mods.update_started"), btn.dataset.name || "", "",
      btn.dataset.icon || "");
  } catch (err) {
    toast("error", t("common.error"), err.message);
    btn.disabled = false;
  }
}

async function updateAllMods() {
  const profile = currentModsProfile();
  if (!profile) return;
  const count = Object.keys(S.mods.updates || {}).length;
  try {
    const data = await api(`/api/profiles/${profile.id}/mods/update-all`, {
      method: "POST",
      body: {},
    });
    trackTask({
      ...data.task,
      clientName: t("mods.updates_count", { count }),
    });
    toast("success", t("mods.update_started"), t("mods.updates_count", { count }));
  } catch (err) {
    toast("error", t("common.error"), err.message);
  }
}

function bindRemoveMods(root, profileId) {
  if (!profileId) return;
  qsa("[data-remove-mod]", root).forEach((btn) => {
    if (btn.dataset.removeBound) return;
    btn.dataset.removeBound = "1";
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      confirmDialog(t("mods.remove_confirm", { name: btn.dataset.name }), async () => {
        try {
          const entry = (S.mods.installed || []).find(
            (item) => item.file === btn.dataset.removeMod
          ) || {};
          const key = entry.provider && entry.project_id
            ? `${entry.provider}:${entry.project_id}`
            : "";
          await api(`/api/profiles/${profileId}/mods`, {
            method: "DELETE",
            body: { file: btn.dataset.removeMod },
          });
          if (S.mods.updates) delete S.mods.updates[btn.dataset.removeMod];
          toast("success", t("mods.removed"), btn.dataset.name || "", "",
            (key && S.mods.icons[key]) || "");
          loadInstalled(profileId);
        } catch (err) { toast("error", t("common.error"), err.message); }
      });
    });
  });
}

async function installMod(projectId, name, provider = S.mods.provider, kind = S.mods.kind, icon = "", versionId = "") {
  const profile = currentModsProfile();
  if (!profile) {
    toast("error", t("error.no_profile"), t("mods.select_profile"));
    return false;
  }
  try {
    const payload = { provider, project_id: projectId, kind };
    if (versionId) payload.version_id = versionId;
    const data = await api(`/api/profiles/${profile.id}/mods/install`, {
      method: "POST",
      body: payload,
    });
    trackTask({ ...data.task, clientName: name, clientIcon: icon });
    const startedKey = kind === "resourcepack"
      ? "mods.install_started_resourcepack"
      : kind === "shader" ? "mods.install_started_shader" : "mods.install_started";
    toast("success", t(startedKey), name, "", icon);
    return true;
  } catch (err) {
    toast("error", t("common.error"), err.message);
    return false;
  }
}

async function loadInstalled(profileId) {
  if (!profileId) return;
  try {
    const data = await api(`/api/profiles/${profileId}/mods`);
    if (S.mods.profileId !== profileId) return;
    S.mods.installed = data.mods || [];
    S.mods.icons = {};
    if (S.mods.provider === "local") paintModResults();

    // Иконки подгружаются отдельно (сервер кэширует их пачками), чтобы
    // список не ждал сетевых запросов.
    api(`/api/profiles/${profileId}/mods/icons`).then((result) => {
      if (S.mods.profileId !== profileId) return;
      S.mods.icons = (result && result.icons) || {};
      if (S.mods.provider === "local") paintModResults();
    }).catch(() => { /* без иконок */ });
  } catch (err) { /* ignore */ }
}

function renderModsProfileSelect() {
  const select = el("modsProfile");
  if (!select) return;
  select.innerHTML = `<option value="">${esc(t("mods.select_profile"))}</option>` +
    S.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === S.mods.profileId ? "selected" : ""}>${esc(p.name)} · ${esc(p.mc_version)}</option>`).join("");
}

/* ================================================================== accounts */
function currentAccount() {
  const accounts = S.accounts || [];
  return accounts.find((account) => account.selected) || accounts[0] || null;
}

function accountAvatar(account, extra = "") {
  const isMsa = account.type === "msa";
  const letter = esc((account.username || "?").slice(0, 1).toUpperCase());
  const img = account.id
    ? `<img class="avatar-img" alt="" loading="lazy" decoding="async" src="/api/accounts/${encodeURIComponent(account.id)}/avatar">`
    : "";
  return `<span class="avatar ${isMsa ? "msa" : ""} ${extra}">
    <span class="avatar-letter">${letter}</span>${img}
  </span>`;
}

function renderBrandAccount() {
  const mark = el("brandMark");
  if (!mark) return;
  const account = currentAccount();
  const name = account ? account.username : t("accounts.guest_name");
  const letter = (name || "?").slice(0, 1).toUpperCase();
  mark.className = `brand-mark ${account ? (account.type === "msa" ? "msa" : "") : "guest"}`.trim();
  mark.innerHTML = `<span class="brand-letter">${esc(letter)}</span>` +
    (account ? `<img class="brand-avatar" alt="" src="/api/accounts/${encodeURIComponent(account.id)}/avatar">` : "");
  mark.title = t("accounts.switch_current", { name });
  mark.setAttribute("aria-label", mark.title);
  const nameNode = el("brandName");
  if (nameNode) nameNode.textContent = name;
  const img = qs(".brand-avatar", mark);
  if (img) img.addEventListener("error", () => img.remove());
}

function openAccountSwitcher() {
  const accounts = S.accounts || [];
  const rows = accounts.map((account) => `
    <button class="account-pick ${account.selected ? "active" : ""}" data-pick="${esc(account.id)}">
      ${accountAvatar(account, "sm")}
      <span class="account-pick-text">
        <strong>${esc(account.username)}</strong>
        <span>${esc(t(`accounts.type.${account.type}`))}</span>
      </span>
      ${account.selected ? `<span class="badge green">${esc(t("accounts.selected"))}</span>` : `<span class="pick-arrow">→</span>`}
    </button>`).join("");
  openModal({
    title: t("accounts.switch"),
    narrow: true,
    body: accounts.length
      ? `<div class="account-picker">${rows}</div>
         <p class="hint" style="margin-top:12px">${esc(t("accounts.switch_hint"))}</p>`
      : `<p class="hint">${esc(t("accounts.guest_note"))}</p>`,
    footer: `<button class="btn" data-modal-close>${esc(t("common.cancel"))}</button>
             <button class="btn btn-primary" id="manageAccountsBtn">${esc(t("accounts.manage"))}</button>`,
    onMount(root, close) {
      qsa("[data-pick]", root).forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            const data = await api(`/api/accounts/${encodeURIComponent(btn.dataset.pick)}/select`, { method: "POST" });
            S.accounts = data.accounts || [];
            renderBrandAccount();
            close();
            if (S.view === "accounts") renderView();
            toast("success", t("accounts.selected"));
          } catch (err) { toast("error", t("common.error"), err.message); }
        });
      });
      qs("#manageAccountsBtn", root).addEventListener("click", () => {
        close();
        navigate("accounts");
      });
      qsa(".avatar-img", root).forEach((img) => {
        img.addEventListener("error", () => img.remove());
      });
    },
  });
}

function renderAccounts(host) {
  const accounts = S.accounts || [];
  const account = currentAccount();
  const canEditSkin = !!account && account.type === "msa";
  const previewName = account ? account.username : t("accounts.guest_name");
  const previewType = account ? t(`accounts.type.${account.type}`) : t("accounts.preview_guest");
  host.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${esc(t("accounts.title"))}</h1>
        <p class="sub">${esc(t("accounts.subtitle"))}</p>
      </div>
    </div>
    <div class="accounts-layout">
      <div class="accounts-main">
        <div class="card">
          <div class="card-title">${esc(t("accounts.add_title"))}</div>
          <div class="accounts-add-grid">
            <div class="accounts-add-col">
              <div class="card-sub">${esc(t("accounts.offline"))}</div>
              <input class="input" id="offlineName" maxlength="16" placeholder="${esc(t("accounts.offline_ph"))}">
              <p class="hint">${esc(t("accounts.guest_note"))}</p>
              <button class="btn btn-primary" id="addOfflineBtn">${svg("plus", 16)} ${esc(t("accounts.add_offline"))}</button>
            </div>
            <div class="accounts-add-col">
              <div class="card-sub">${esc(t("accounts.microsoft"))}</div>
              <p class="hint">${esc(t("accounts.microsoft_hint"))}</p>
              <button class="btn btn-violet" id="msLoginBtn">${svg("user", 16)} ${esc(t("accounts.microsoft_start"))}</button>
            </div>
          </div>
        </div>
        <div class="card">
          <div class="card-title"><span>${esc(t("nav.accounts"))}</span><span class="badge">${accounts.length}</span></div>
          ${accounts.length ? `<div class="account-list">${accounts.map(accountRow).join("")}</div>` : `<p class="muted" style="font-size:12.5px">${esc(t("accounts.no_accounts"))}</p>`}
        </div>
      </div>
      <aside class="card skin-card accounts-side">
        <div class="card-title">
          <span>${esc(t("accounts.preview_title"))}</span>
          <span class="badge green">${esc(t("accounts.preview_current"))}</span>
        </div>
        <div class="skin-stage" id="skinStage">
          <canvas id="skinCanvas"></canvas>
          <div class="skin-fallback" id="skinFallback" hidden>${esc(t("accounts.preview_unavailable"))}</div>
        </div>
        <div class="skin-meta">
          <div class="skin-who">
            <strong>${esc(previewName)}</strong>
            <span>${esc(previewType)}</span>
          </div>
          <span class="badge" id="capeBadge">${esc(t("accounts.preview_checking"))}</span>
        </div>
        <p class="hint">${esc(t("accounts.preview_hint"))}</p>
        <div class="skin-actions">
          <button class="btn btn-sm" id="changeSkinBtn" ${canEditSkin ? "" : "disabled"}>${svg("edit", 14)} ${esc(t("accounts.change_skin"))}</button>
        </div>
        ${account && !canEditSkin ? `<p class="hint">${esc(t("accounts.skin_msa_only"))}</p>` : ""}
      </aside>
    </div>`;

  el("addOfflineBtn")?.addEventListener("click", async () => {
    const name = (el("offlineName")?.value || "").trim();
    try {
      await api("/api/accounts/offline", { method: "POST", body: { username: name } });
      toast("success", t("accounts.added"), name);
      refreshAccounts();
      refreshBootstrapAccounts();
    } catch (err) { toast("error", t("common.error"), err.message); }
  });

  el("msLoginBtn")?.addEventListener("click", startMicrosoftLogin);
  el("changeSkinBtn")?.addEventListener("click", () => openSkinEditor(account));

  qsa("[data-account-action]", host).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.id;
      if (btn.dataset.accountAction === "select") {
        try {
          const data = await api(`/api/accounts/${id}/select`, { method: "POST" });
          S.accounts = data.accounts;
          renderBrandAccount();
          renderView();
          toast("success", t("accounts.selected"));
        } catch (err) { toast("error", t("common.error"), err.message); }
      }
      if (btn.dataset.accountAction === "remove") {
        confirmDialog(t("accounts.remove_confirm", { name: btn.dataset.name }), async () => {
          try {
            const data = await api(`/api/accounts/${id}`, { method: "DELETE" });
            S.accounts = data.accounts;
            renderBrandAccount();
            renderView();
            toast("success", t("accounts.removed"));
          } catch (err) { toast("error", t("common.error"), err.message); }
        });
      }
    });
  });
  qsa(".avatar-img", host).forEach((img) => {
    img.addEventListener("error", () => img.remove());
  });
  mountSkinPreview();
}

function openSkinEditor(account) {
  if (!account || account.type !== "msa") return;
  let payload = "";
  let variant = "classic";
  let variantTouched = false;
  let capeSelection = "";
  let capeTouched = false;
  let viewer = null;
  const accountId = encodeURIComponent(account.id);
  const skinUrl = `/api/accounts/${accountId}/skin?t=${Date.now()}`;
  const modal = openModal({
    title: t("accounts.skin_title"),
    wide: true,
    onClose() {
      try { viewer?.dispose(); } catch (err) { /* ignore */ }
      viewer = null;
    },
    body: `
      <div class="skin-editor">
        <div class="skin-editor-preview">
          <canvas id="skinEditorCanvas"></canvas>
          <img id="skinUploadPreview" src="${skinUrl}" alt="" hidden>
          <div class="skin-fallback" id="skinEditorFallback" hidden>${esc(t("accounts.preview_unavailable"))}</div>
          <div class="skin-drag-hint">${svg("refresh", 13)} ${esc(t("accounts.drag_rotate"))}</div>
        </div>
        <div class="skin-editor-fields">
          <div class="field">
            <label>${esc(t("accounts.texture"))}</label>
            <label class="btn btn-sm skin-texture-btn" for="skinFile">${svg("upload", 14)} ${esc(t("accounts.replace_texture"))}</label>
            <input type="file" id="skinFile" accept="image/png" hidden>
            <div class="hint">${esc(t("accounts.skin_hint"))}</div>
          </div>
          <div class="field">
            <label>${esc(t("accounts.arms"))}</label>
            <div class="segmented" id="skinVariant">
              <button type="button" data-skin-variant="classic" class="active">${esc(t("accounts.arms_wide"))}</button>
              <button type="button" data-skin-variant="slim">${esc(t("accounts.arms_slim"))}</button>
            </div>
          </div>
          <div class="field">
            <label>${esc(t("accounts.cape_label"))}</label>
            <div id="skinCapeList" class="cape-list compact"><span class="spin"></span> ${esc(t("common.loading"))}</div>
          </div>
        </div>
      </div>`,
    footer: `
      <button class="btn" data-modal-close>${esc(t("common.cancel"))}</button>
      <button class="btn btn-primary" id="saveSkinBtn">${svg("check", 16)} ${esc(t("accounts.save_skin"))}</button>`,
  });

  const fileInput = qs("#skinFile", modal);
  const preview = qs("#skinUploadPreview", modal);
  const canvas = qs("#skinEditorCanvas", modal);
  const fallback = qs("#skinEditorFallback", modal);
  const capeBox = qs("#skinCapeList", modal);
  const saveButton = qs("#saveSkinBtn", modal);

  if (typeof skinview3d !== "undefined" && window.WebGLRenderingContext) {
    try {
      viewer = new skinview3d.SkinViewer({
        canvas,
        width: 240,
        height: 450,
        skin: skinUrl,
      });
      viewer.animation = new skinview3d.IdleAnimation();
      viewer.controls.enableZoom = false;
    } catch (err) {
      viewer = null;
    }
  }
  if (!viewer) {
    if (canvas) canvas.hidden = true;
    if (preview) preview.hidden = false;
    if (fallback) fallback.hidden = true;
  }

  const paintSkinPreview = () => {
    if (!viewer) return;
    try {
      viewer.loadSkin(payload || skinUrl, {
        model: variantTouched ? variant : "auto-detect",
      });
    } catch (err) { /* ignore */ }
  };

  const paintCapes = (capes) => {
    if (!capeBox) return;
    const active = capes.find((cape) => cape.active);
    capeSelection = active ? active.id : "";
    capeBox.innerHTML = `
      <button type="button" class="cape-option ${active ? "" : "active"}" data-cape-id=""
        data-name="${esc(t("accounts.cape_none"))}" title="${esc(t("accounts.cape_none"))}"
        aria-label="${esc(t("accounts.cape_none"))}">
        <span class="cape-thumb none">${svg("x", 16)}<span>${esc(t("accounts.cape_none"))}</span></span>
      </button>
      ${capes.map((cape) => {
        const name = cape.alias || cape.id;
        return `
          <button type="button" class="cape-option ${cape.active ? "active" : ""}" data-cape-id="${esc(cape.id)}"
            data-name="${esc(name)}" title="${esc(name)}" aria-label="${esc(name)}">
            ${cape.url
              ? `<span class="cape-thumb"><img src="${esc(cape.url)}" alt="" loading="lazy" referrerpolicy="no-referrer"></span>`
              : `<span class="cape-thumb none">${svg("x", 16)}</span>`}
          </button>`;
      }).join("")}`;
    if (!capes.length) {
      capeBox.insertAdjacentHTML("beforeend", `<p class="hint" style="grid-column:1/-1">${esc(t("accounts.cape_empty"))}</p>`);
    }
    if (active && active.url && viewer) {
      try { viewer.loadCape(active.url); } catch (err) { /* ignore */ }
    }
    qsa("[data-cape-id]", capeBox).forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.capeId || "";
        const cape = capes.find((item) => item.id === id);
        capeSelection = id;
        capeTouched = true;
        qsa("[data-cape-id]", capeBox).forEach((item) => {
          item.classList.toggle("active", item === btn);
        });
        if (viewer) {
          try { viewer.loadCape(cape?.url || null); } catch (err) { /* ignore */ }
        }
      });
    });
  };

  api(`/api/accounts/${accountId}/capes`)
    .then((data) => paintCapes(data.capes || []))
    .catch((err) => {
      if (capeBox) capeBox.innerHTML = `<span class="badge red">${esc(err.message)}</span>`;
    });

  fileInput?.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      toast("error", t("common.error"), t("accounts.skin_too_big"));
      fileInput.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      payload = String(reader.result || "");
      if (preview) preview.src = payload;
      paintSkinPreview();
    };
    reader.readAsDataURL(file);
  });

  qsa("[data-skin-variant]", modal).forEach((btn) => {
    btn.addEventListener("click", () => {
      variant = btn.dataset.skinVariant;
      variantTouched = true;
      qsa("[data-skin-variant]", modal).forEach((item) => {
        item.classList.toggle("active", item === btn);
      });
      paintSkinPreview();
    });
  });

  const uploadSkin = (base64) => api(`/api/accounts/${accountId}/skin`, {
    method: "POST",
    body: { image: base64, variant },
  });

  saveButton?.addEventListener("click", async () => {
    if (!payload && !variantTouched && !capeTouched) {
      closeModal();
      return;
    }
    saveButton.disabled = true;
    try {
      if (payload) {
        await uploadSkin(payload.split(",").pop());
      } else if (variantTouched) {
        const response = await fetch(`/api/accounts/${accountId}/skin?t=${Date.now()}`);
        if (!response.ok) throw new Error(t("accounts.preview_unavailable"));
        const blob = await response.blob();
        const dataUrl = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ""));
          reader.onerror = () => reject(new Error("read"));
          reader.readAsDataURL(blob);
        });
        await uploadSkin(dataUrl.split(",").pop());
      }
      if (capeTouched) {
        await api(`/api/accounts/${accountId}/cape`, {
          method: "POST",
          body: { cape_id: capeSelection || null },
        });
      }
      toast("success", t(payload || variantTouched ? "accounts.skin_updated" : "accounts.cape_updated"));
      closeModal();
      renderView();
    } catch (err) {
      toast("error", t("common.error"), err.message);
      saveButton.disabled = false;
    }
  });
}

/* ------------------------------------------------------------ 3D skin preview */
function disposeSkinPreview() {
  const preview = S.skinPreview;
  if (!preview) return;
  S.skinPreview = null;
  try { preview.observer.disconnect(); } catch (err) { /* ignore */ }
  try { preview.viewer.dispose(); } catch (err) { /* ignore */ }
}

async function textureAvailable(url) {
  try {
    const res = await fetch(url, { cache: "force-cache" });
    return res.ok;
  } catch (err) {
    return false;
  }
}

async function mountSkinPreview() {
  const canvas = el("skinCanvas");
  const stage = el("skinStage");
  if (!canvas || !stage) return;

  const fail = () => {
    const fallback = el("skinFallback");
    if (fallback) fallback.hidden = false;
    canvas.style.display = "none";
    const badge = el("capeBadge");
    if (badge) badge.textContent = t("accounts.preview_no_cape");
  };

  if (typeof skinview3d === "undefined" || !window.WebGLRenderingContext) {
    fail();
    return;
  }

  const account = currentAccount();
  const textureStamp = Date.now();
  const skinUrl = account
    ? `/api/accounts/${encodeURIComponent(account.id)}/skin?t=${textureStamp}`
    : "/static/vendor/default.png";
  const capeUrl = account
    ? `/api/accounts/${encodeURIComponent(account.id)}/cape?t=${textureStamp}`
    : null;
  const [skinOk, capeOk] = await Promise.all([
    textureAvailable(skinUrl),
    capeUrl ? textureAvailable(capeUrl) : Promise.resolve(false),
  ]);
  if (S.view !== "accounts" || !canvas.isConnected) return;

  const width = Math.max(200, Math.round(stage.clientWidth || 320));
  const height = Math.max(240, Math.round(stage.clientHeight || 320));
  let viewer;
  try {
    viewer = new skinview3d.SkinViewer({
      canvas,
      width,
      height,
      skin: skinOk ? skinUrl : "/static/vendor/default.png",
      cape: capeOk ? capeUrl : undefined,
      model: "auto-detect",
      zoom: 0.82,
      fov: 40,
      background: null,
      animation: new skinview3d.IdleAnimation(),
    });
  } catch (err) {
    fail();
    return;
  }

  viewer.autoRotate = true;
  viewer.autoRotateSpeed = 0.7;
  const badge = el("capeBadge");
  if (badge) {
    badge.textContent = t(capeOk ? "accounts.preview_cape" : "accounts.preview_no_cape");
    badge.className = `badge ${capeOk ? "green" : ""}`.trim();
  }
  const observer = new ResizeObserver(() => {
    if (!canvas.isConnected) return;
    viewer.width = Math.max(200, Math.round(stage.clientWidth || width));
    viewer.height = Math.max(240, Math.round(stage.clientHeight || height));
  });
  observer.observe(stage);
  S.skinPreview = { viewer, observer };
}

function accountRow(account) {
  const isMsa = account.type === "msa";
  return `
    <div class="account-row ${account.selected ? "selected" : ""}">
      ${accountAvatar(account)}
      <div class="account-info">
        <strong>${esc(account.username)} <span class="badge ${isMsa ? "violet" : ""}">${esc(t(`accounts.type.${account.type}`))}</span></strong>
        <span>${esc(t("accounts.uuid"))}: ${esc(account.uuid || "—")}${account.expires_at && isMsa ? ` · ${esc(t("accounts.expires"))} ${esc(fmtDate(account.expires_at))}` : ""}</span>
      </div>
      ${account.selected ? `<span class="badge green">${esc(t("accounts.selected"))}</span>` : `<button class="btn btn-sm" data-account-action="select" data-id="${esc(account.id)}">${esc(t("accounts.select"))}</button>`}
      <button class="btn btn-sm btn-danger" data-account-action="remove" data-id="${esc(account.id)}" data-name="${esc(account.username)}">${esc(t("accounts.remove"))}</button>
    </div>`;
}

async function refreshBootstrapAccounts() {
  try {
    const data = await api("/api/bootstrap");
    S.boot = data;
    S.accounts = data.accounts || [];
    renderBrandAccount();
  } catch (err) { /* ignore */ }
}

async function startMicrosoftLogin() {
  try {
    const data = await api("/api/accounts/microsoft", { method: "POST" });
    openModal({
      title: t("accounts.device_title"),
      narrow: true,
      body: `
        <div class="device-box">
          <p class="hint">${esc(t("accounts.device_hint"))}</p>
          <div class="device-code" id="deviceCode" role="button" tabindex="0"
            title="${esc(t("accounts.device_copy"))}">${esc(data.user_code)}</div>
          <div class="device-actions">
            <button type="button" class="btn btn-sm btn-primary" id="copyDeviceCode">${svg("copy", 14)} ${esc(t("accounts.device_copy"))}</button>
            <a class="btn btn-sm" href="${esc(data.verification_uri)}" target="_blank" rel="noreferrer">${svg("external", 14)} ${esc(t("accounts.device_open"))}</a>
          </div>
          <div id="msStatus" class="muted ms-status"><span class="spin"></span><span id="msStatusText">${esc(t("accounts.waiting"))}</span></div>
        </div>`,
    });
    const copyCode = async () => {
      const ok = await copyText(data.user_code);
      if (ok) toast("success", t("accounts.code_copied"), data.user_code);
      else toast("error", t("common.error"), t("accounts.copy_failed"));
    };
    el("copyDeviceCode")?.addEventListener("click", copyCode);
    const codeNode = el("deviceCode");
    codeNode?.addEventListener("click", copyCode);
    codeNode?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        copyCode();
      }
    });
    const task = { ...data.task, user_code: data.user_code };
    trackTask(task);
    const timer = setInterval(() => {
      const current = S.tasks.get(task.id);
      if (!current) return;
      if (current.status === "done") {
        clearInterval(timer);
        closeModal();
        refreshAccounts();
        toast("success", t("accounts.auth_success"), (current.result && current.result.username) || "");
      } else if (current.status === "error") {
        clearInterval(timer);
        closeModal();
        toast("error", t("accounts.auth_failed"), current.error || "");
      } else {
        // Обновляем только текст: пересоздание спиннера перезапускало
        // CSS-анимацию, и ожидание «дёргалось».
        const label = el("msStatusText");
        if (label) {
          const key = current.stage && current.stage !== "auth.waiting"
            ? `stage.${current.stage}`
            : "accounts.waiting";
          label.textContent = t(key);
        }
      }
    }, 900);
  } catch (err) {
    toast("error", t("accounts.auth_failed"), err.message);
  }
}

/* ================================================================== settings */
function normalizeMirror(value) {
  return String(value || "").trim().replace(/\/+$/, "");
}

function mirrorLabel(item) {
  const key = `settings.mirror_${item.id}`;
  const translated = t(key);
  return translated === key ? (item.name || item.url) : translated;
}

function initColorPicker(host) {
  const canvas = qs("#colorWheel", host);
  if (!canvas) return;
  const hexInput = qs("#colorHex", host);
  const preview = qs("#colorPreview", host);
  const ranges = {};
  const outputs = {};
  qsa("[data-color-channel]", host).forEach((input) => {
    ranges[input.dataset.colorChannel] = input;
  });
  qsa("[data-color-value]", host).forEach((node) => {
    outputs[node.dataset.colorValue] = node;
  });
  const presets = qsa("[data-palette]", host);
  const targetButtons = qsa("[data-accent-target]", host);
  const dots = qsa("[data-accent-dot]", host);
  const inlineInputs = qsa("[data-accent-input]", host);
  const ui = () => (S.boot.config && S.boot.config.ui) || {};
  let target = S.accentTarget === "left" ? "left" : "right";
  const accentKey = () => target === "left" ? "accent_left" : "accent_right";
  let hex = accentsFromUi(ui())[target];
  let rgb = hexToRgb(hex);
  let [h, s, v] = rgbToHsv(rgb.r, rgb.g, rgb.b);

  const size = 150;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(size * dpr);
  canvas.height = Math.round(size * dpr);
  canvas.style.width = `${size}px`;
  canvas.style.height = `${size}px`;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const cx = size / 2;
  const cy = size / 2;
  const outerR = size / 2 - 5;
  const innerR = outerR - 22;
  const diamondR = innerR - 11;
  const halfSide = diamondR / Math.SQRT2;

  const marker = (x, y, radius) => {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(0, 0, 0, 0.28)";
    ctx.fill();
    ctx.beginPath();
    ctx.arc(x, y, radius - 2, 0, Math.PI * 2);
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 2;
    ctx.stroke();
  };

  const draw = () => {
    ctx.clearRect(0, 0, size, size);
    for (let deg = 0; deg < 360; deg += 2) {
      const from = (deg - 0.8) * Math.PI / 180;
      const to = (deg + 2.8) * Math.PI / 180;
      ctx.beginPath();
      ctx.arc(cx, cy, outerR, from, to);
      ctx.arc(cx, cy, innerR, to, from, true);
      ctx.closePath();
      ctx.fillStyle = hslToHex(deg, 1, 0.5);
      ctx.fill();
    }

    ctx.save();
    ctx.beginPath();
    ctx.moveTo(cx, cy - diamondR);
    ctx.lineTo(cx + diamondR, cy);
    ctx.lineTo(cx, cy + diamondR);
    ctx.lineTo(cx - diamondR, cy);
    ctx.closePath();
    ctx.clip();
    const horizontal = ctx.createLinearGradient(cx - diamondR, cy, cx + diamondR, cy);
    horizontal.addColorStop(0, "#ffffff");
    horizontal.addColorStop(1, hslToHex(h, 1, 0.5));
    ctx.fillStyle = horizontal;
    ctx.fillRect(cx - diamondR, cy - diamondR, diamondR * 2, diamondR * 2);
    const vertical = ctx.createLinearGradient(cx, cy - diamondR, cx, cy + diamondR);
    vertical.addColorStop(0, "rgba(0, 0, 0, 0)");
    vertical.addColorStop(1, "#000000");
    ctx.fillStyle = vertical;
    ctx.fillRect(cx - diamondR, cy - diamondR, diamondR * 2, diamondR * 2);
    ctx.restore();

    const angle = h * Math.PI / 180;
    const ringRadius = (outerR + innerR) / 2;
    marker(cx + Math.cos(angle) * ringRadius, cy + Math.sin(angle) * ringRadius, 8);
    const localX = halfSide * (2 * s - 1);
    const localY = halfSide * (1 - 2 * v);
    marker(
      cx + (localX - localY) / Math.SQRT2,
      cy + (localX + localY) / Math.SQRT2,
      7,
    );
  };

  const persist = () => {
    api("/api/settings", {
      method: "POST",
      body: { ui: { [accentKey()]: hex } },
    }).catch((err) => toast("error", t("common.error"), err.message));
  };

  const sync = () => {
    if (preview) preview.style.setProperty("--preview", hex);
    if (hexInput && document.activeElement !== hexInput) hexInput.value = hex;
    Object.entries(ranges).forEach(([channel, input]) => {
      input.value = String(rgb[channel]);
      if (outputs[channel]) outputs[channel].textContent = String(rgb[channel]);
    });
    const accents = accentsFromUi(ui());
    targetButtons.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.accentTarget === target);
    });
    dots.forEach((dot) => {
      const side = dot.dataset.accentDot;
      dot.style.setProperty("--dot", accents[side] || accents.right);
    });
    inlineInputs.forEach((input) => {
      const side = input.dataset.accentInput;
      if (document.activeElement !== input) input.value = accents[side] || accents.right;
    });
    presets.forEach((btn) => {
      const preset = PALETTES.find((item) => item.id === btn.dataset.palette);
      btn.classList.toggle(
        "active",
        !!preset && preset.accent.toLowerCase() === hex.toLowerCase(),
      );
    });
  };

  const updateColor = (value, save = false) => {
    const parsed = normalizeHex(value);
    if (!parsed) return false;
    hex = parsed;
    rgb = hexToRgb(hex);
    [h, s, v] = rgbToHsv(rgb.r, rgb.g, rgb.b);
    S.boot.config = {
      ...(S.boot.config || {}),
      ui: { ...ui(), [accentKey()]: hex },
    };
    applyTheme();
    sync();
    draw();
    if (save) persist();
    return true;
  };

  const switchTarget = (next) => {
    if (target === next) return;
    target = next;
    S.accentTarget = next;
    hex = accentsFromUi(ui())[target];
    rgb = hexToRgb(hex);
    [h, s, v] = rgbToHsv(rgb.r, rgb.g, rgb.b);
    sync();
    draw();
  };
  targetButtons.forEach((btn) => {
    btn.addEventListener("click", () => switchTarget(btn.dataset.accentTarget));
  });
  inlineInputs.forEach((input) => {
    input.addEventListener("focus", () => switchTarget(input.dataset.accentInput));
    input.addEventListener("change", () => {
      const side = input.dataset.accentInput;
      const parsed = normalizeHex(input.value);
      if (!parsed) {
        input.value = accentsFromUi(ui())[side];
        return;
      }
      switchTarget(side);
      updateColor(parsed, true);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        input.blur();
      }
    });
  });

  const point = (event) => {
    const rect = canvas.getBoundingClientRect();
    return {
      x: (event.clientX - rect.left) * size / rect.width,
      y: (event.clientY - rect.top) * size / rect.height,
    };
  };

  const pick = (x, y) => {
    const dx = x - cx;
    const dy = y - cy;
    const distance = Math.hypot(dx, dy);
    if (distance >= innerR - 2 && distance <= outerR + 6) {
      h = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
    } else if (Math.abs(dx) + Math.abs(dy) <= diamondR + 5) {
      const rotatedX = (dx + dy) / Math.SQRT2;
      const rotatedY = (dy - dx) / Math.SQRT2;
      const xClamped = Math.max(-halfSide, Math.min(halfSide, rotatedX));
      const yClamped = Math.max(-halfSide, Math.min(halfSide, rotatedY));
      s = (xClamped + halfSide) / (2 * halfSide);
      v = (halfSide - yClamped) / (2 * halfSide);
    } else {
      return false;
    }
    updateColor(hsvToHex(h, s, v));
    return true;
  };

  let dragging = false;
  canvas.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    const { x, y } = point(event);
    dragging = pick(x, y);
    if (dragging) {
      try { canvas.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
    }
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    const { x, y } = point(event);
    pick(x, y);
  });
  const endDrag = (event) => {
    if (!dragging) return;
    dragging = false;
    try {
      if (canvas.hasPointerCapture(event.pointerId)) {
        canvas.releasePointerCapture(event.pointerId);
      }
    } catch (err) { /* ignore */ }
    persist();
  };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);

  Object.entries(ranges).forEach(([channel, input]) => {
    input.addEventListener("input", () => {
      const next = {
        r: Number(ranges.r.value),
        g: Number(ranges.g.value),
        b: Number(ranges.b.value),
      };
      updateColor(rgbToHex(next.r, next.g, next.b));
    });
    input.addEventListener("change", persist);
  });

  hexInput?.addEventListener("change", () => {
    if (!updateColor(hexInput.value, true)) hexInput.value = hex;
  });
  hexInput?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      hexInput.blur();
    }
  });

  presets.forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = PALETTES.find((item) => item.id === btn.dataset.palette);
      if (!preset) return;
      updateColor(preset.accent, true);
    });
  });
  el("colorReset")?.addEventListener("click", () => {
    updateColor(PALETTES[0].accent, true);
  });

  sync();
  draw();
}

function discordStatusText(status) {
  if (!status || !status.enabled) return t("settings.discord_off");
  if (status.connected) return t("settings.discord_connected");
  if (status.error) return status.error;
  if (!status.configured) return t("settings.discord_no_id");
  return t("settings.discord_waiting");
}

async function refreshDiscordStatus() {
  try {
    const data = await api("/api/rich-presence");
    if (S.boot) S.boot.rich_presence = data;
    const status = el("discordStatus");
    if (status) status.textContent = discordStatusText(data);
    return data;
  } catch (err) {
    toast("error", t("common.error"), err.message);
    return null;
  }
}

function renderSettings(host) {
  const config = (S.boot && S.boot.config) || {};
  const memory = config.memory || {};
  const windowCfg = config.window || {};
  const downloads = config.downloads || {};
  const network = config.network || {};
  const updates = config.updates || {};
  const discord = config.discord || {};
  const presence = (S.boot && S.boot.rich_presence) || {};
  const ui = config.ui || {};
  const accents = accentsFromUi(ui);
  const accentTarget = S.accentTarget === "left" ? "left" : "right";
  const accentHex = accents[accentTarget];
  const accentRgb = hexToRgb(accentHex);
  const activePreset = PALETTES.find(
    (item) => item.accent.toLowerCase() === accentHex.toLowerCase()
  );
  const updateInfo = (S.boot && S.boot.update) || {};
  const mirrors = (S.boot && S.boot.mirrors) || [];
  const configuredMirror = normalizeMirror(
    network.mirror || (mirrors[0] && mirrors[0].url) || "https://api.millida.net/v2"
  );
  const activeMirror = mirrors.find((item) => normalizeMirror(item.url) === configuredMirror);
  host.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${esc(t("settings.title"))}</h1>
        <p class="sub">${esc(t("settings.subtitle"))}</p>
      </div>
      <div class="head-actions">
        <button class="btn btn-primary" id="saveSettings">${svg("check", 16)} ${esc(t("common.save"))}</button>
      </div>
    </div>
    <form id="settingsForm">
      <div class="settings-layout">
        <div class="settings-col">
        <div class="card">
          <div class="card-title">${esc(t("settings.appearance"))}</div>
          <div class="segmented" id="themeSwitch">
            <button type="button" data-theme-choice="classic" class="${ui.glass ? "" : "active"}">${esc(t("settings.theme_classic"))}</button>
            <button type="button" data-theme-choice="glass" class="${ui.glass ? "active" : ""}">${esc(t("settings.theme_glass"))}</button>
          </div>
          <p class="hint" style="margin-top:8px">${esc(t("settings.theme_hint"))}</p>
          <div class="field" style="margin-top:12px">
            <label>${esc(t("settings.color"))}</label>
            <div class="accent-cards" id="accentTarget">
              ${["left", "right"].map((side) => `
                <div class="accent-card ${accentTarget === side ? "active" : ""}" data-accent-target="${side}">
                  <span class="accent-dot" data-accent-dot="${side}" style="--dot:${accents[side]}"></span>
                  <div class="accent-card-main">
                    <span class="accent-card-label">${esc(t(`settings.color_${side}`))}</span>
                    <input class="input accent-hex" data-accent-input="${side}"
                      value="${accents[side]}" maxlength="7" spellcheck="false">
                  </div>
                </div>`).join("")}
            </div>
            <details class="color-details">
              <summary>${esc(t("settings.color_advanced"))}</summary>
              <div class="color-picker">
              <canvas id="colorWheel" class="color-wheel" width="380" height="380"
                aria-label="${esc(t("settings.color_wheel"))}"></canvas>
              <div class="color-picker-controls">
                <div class="color-preview-row">
                  <span class="color-preview" id="colorPreview" style="--preview:${accentHex}"></span>
                  <input class="input color-hex" id="colorHex" maxlength="7" spellcheck="false" value="${accentHex}">
                </div>
                <div class="color-sliders">
                  ${[["r", accentRgb.r], ["g", accentRgb.g], ["b", accentRgb.b]].map(([channel, value]) => `
                    <label class="color-slider">
                      <span>${channel.toUpperCase()}</span>
                      <input type="range" min="0" max="255" value="${value}" data-color-channel="${channel}">
                      <b data-color-value="${channel}">${value}</b>
                    </label>`).join("")}
                </div>
                <div class="palette-grid" id="paletteSwitch">
                  ${PALETTES.map((item) => `
                    <button type="button" class="palette-swatch ${activePreset && activePreset.id === item.id ? "active" : ""}"
                      data-palette="${item.id}" title="${esc(t(`settings.palette.${item.id}`))}"
                      style="--swatch-a:${item.accent};--swatch-b:${item.strong}"></button>`).join("")}
                </div>
                <button type="button" class="link-btn" id="colorReset">${esc(t("settings.color_reset"))}</button>
              </div>
              </div>
              <p class="hint" style="margin-top:8px">${esc(t("settings.palette_hint"))}</p>
            </details>
          </div>
        </div>
        <div class="card">
          <div class="card-title">${esc(t("settings.general"))}</div>
          <div class="field">
            <label>${esc(t("settings.language"))}</label>
            <select class="select" name="language">
              ${(S.boot.languages || []).map((l) => `<option value="${esc(l.code)}" ${l.code === S.lang ? "selected" : ""}>${esc(l.native)} (${esc(l.code)})</option>`).join("")}
            </select>
            <div class="hint">${esc(t("settings.language_hint"))}</div>
          </div>
          <div class="divider"></div>
          <div class="field">
            <label>${esc(t("settings.root"))}</label>
            <div class="path-box" title="${esc((S.boot.app && S.boot.app.root) || "")}">${esc((S.boot.app && S.boot.app.root) || "")}</div>
            <div class="hint">${esc(t("settings.root_hint"))}</div>
          </div>
          <div class="settings-actions">
            <button type="button" class="btn btn-sm" id="openRootBtn">${svg("folder", 14)} ${esc(t("common.open_folder"))}</button>
            <button type="button" class="btn btn-sm" id="reloadLocales">${svg("refresh", 14)} ${esc(t("settings.reload_locales"))}</button>
          </div>
        </div>

        <div class="card">
          <div class="card-title">${esc(t("settings.memory_window"))}</div>
          <div class="row">
            <div class="field"><label>${esc(t("settings.xms"))}</label><input class="input" name="xms" value="${esc(memory.xms || "2G")}"></div>
            <div class="field"><label>${esc(t("settings.xmx"))}</label><input class="input" name="xmx" value="${esc(memory.xmx || "4G")}"></div>
          </div>
          <div class="field">
            <label>${esc(t("settings.jvm_args"))}</label>
            <textarea class="textarea compact" name="jvm_args" rows="3">${esc(memory.jvm_args || "")}</textarea>
          </div>
          <div class="divider"></div>
          <div class="card-sub">${esc(t("settings.window"))}</div>
          <div class="row">
            <div class="field"><label>${esc(t("settings.width"))}</label><input class="input" type="number" name="width" min="0" max="10000" value="${esc(windowCfg.width || 0)}"></div>
            <div class="field"><label>${esc(t("settings.height"))}</label><input class="input" type="number" name="height" min="0" max="10000" value="${esc(windowCfg.height || 0)}"></div>
          </div>
        </div>

        </div>
        <div class="settings-col">
        <details class="card settings-details">
          <summary class="card-title">${esc(t("settings.downloads_java"))}</summary>
          <div class="settings-details-body">
          <div class="row">
            <div class="field"><label>${esc(t("settings.concurrency"))}</label><input class="input" type="number" name="concurrency" min="1" max="16" value="${esc(downloads.concurrency || 8)}"></div>
            <div class="field"><label>${esc(t("settings.retries"))}</label><input class="input" type="number" name="retries" min="1" max="6" value="${esc(downloads.retries || 3)}"></div>
          </div>
          <div class="divider"></div>
          <div class="card-sub">${esc(t("settings.java"))}</div>
          <div class="field">
            <label>${esc(t("settings.java_path"))}</label>
            <input class="input" name="java_path" value="${esc(config.java_path || "")}" placeholder="runtimes/java-21/bin/javaw.exe">
            <div class="hint">${esc(t("settings.java_hint"))}</div>
          </div>
          </div>
        </details>

        <details class="card settings-details">
          <summary class="card-title">${esc(t("settings.integrations"))}</summary>
          <div class="settings-details-body">
          <div class="field">
            <label>${esc(t("settings.cf_key"))}</label>
            <input class="input" type="password" name="curseforge_api_key" placeholder="${config.curseforge_api_key_set ? "••••••••" : "$2a$10$..."}">
            <div class="hint">${esc(t("settings.cf_hint"))}</div>
          </div>
          <div class="divider"></div>
          <div class="card-sub">${esc(t("settings.ms"))}</div>
          <div class="field">
            <label>${esc(t("settings.ms_client_id"))}</label>
            <input class="input" name="microsoft_client_id" value="${esc(config.microsoft_client_id || "")}" placeholder="c36a9fb6-4f2a-41ff-90bd-ae7cc92031eb">
            <div class="hint">${esc(t("settings.ms_hint"))}</div>
          </div>
          <div class="divider"></div>
          <div class="card-sub">${esc(t("settings.discord"))}</div>
          <label class="check"><input type="checkbox" name="discord_enabled" ${discord.enabled !== false ? "checked" : ""}> ${esc(t("settings.discord_enabled"))}</label>
          <div class="field">
            <label>${esc(t("settings.discord_client_id"))}</label>
            <input class="input" name="discord_client_id" value="${esc(discord.client_id || "")}" placeholder="123456789012345678" spellcheck="false">
            <div class="hint">${esc(t("settings.discord_client_id_hint"))}</div>
          </div>
          <div class="field">
            <label>${esc(t("settings.discord_large_image"))}</label>
            <input class="input" name="discord_large_image" value="${esc(discord.large_image || "")}" placeholder="ml_launcher" spellcheck="false">
            <div class="hint">${esc(t("settings.discord_large_image_hint"))}</div>
          </div>
          <div class="kv"><span>${esc(t("settings.discord_status"))}</span><span id="discordStatus" class="muted">${esc(discordStatusText(presence))}</span></div>
          <div class="settings-actions">
            <button type="button" class="btn btn-sm" id="discordCheck">${svg("refresh", 14)} ${esc(t("settings.discord_check"))}</button>
          </div>
          </div>
        </details>

        <div class="card">
          <div class="card-title">${esc(t("settings.network"))}</div>
          <div class="field">
            <label>${esc(t("settings.source"))}</label>
            <select class="select" name="download_source" id="downloadSource">
              <option value="official" ${(network.download_source || "official") === "official" ? "selected" : ""}>${esc(t("settings.source_official"))}</option>
              <option value="auto" ${network.download_source === "auto" ? "selected" : ""}>${esc(t("settings.source_auto"))}</option>
              <option value="mirror" ${network.download_source === "mirror" ? "selected" : ""}>${esc(t("settings.source_mirror"))}</option>
            </select>
            <div class="hint" id="sourceHint">${esc(t("settings.source_hint"))}</div>
          </div>
          <div class="field">
            <label>${esc(t("settings.mirror_preset"))}</label>
            <select class="select" id="mirrorPreset">
              ${mirrors.map((item) => `<option value="${esc(item.url)}" ${activeMirror && activeMirror.id === item.id ? "selected" : ""}>${esc(mirrorLabel(item))}</option>`).join("")}
              <option value="custom" ${activeMirror ? "" : "selected"}>${esc(t("settings.mirror_custom"))}</option>
            </select>
            <input class="input" name="mirror" id="mirrorUrl" value="${esc(configuredMirror)}">
            <div class="hint">${esc(t("settings.mirror_hint"))}</div>
          </div>
          <div class="field">
            <label>${esc(t("settings.proxy"))}</label>
            <input class="input" name="proxy" value="${esc(network.proxy || "")}" placeholder="http://127.0.0.1:8080">
            <div class="hint">${esc(t("settings.proxy_hint"))}</div>
          </div>
          <div class="field">
            <button type="button" class="btn btn-sm" id="testNetworkBtn">${svg("refresh", 14)} ${esc(t("settings.test"))}</button>
            <div id="netResult" class="net-result" hidden></div>
          </div>
        </div>

        <div class="card">
          <div class="card-title">${esc(t("settings.updates"))}</div>
          <div class="kv"><span>${esc(t("settings.updates_current"))}</span><span class="filename">${esc((S.boot.app && S.boot.app.version) || "")}</span></div>
          <div class="field">
            <label>${esc(t("settings.updates_repo"))}</label>
            <input class="input" name="update_repo" value="${esc(updates.repo || "")}" placeholder="owner/ml-launcher">
            <div class="hint">${esc(t("settings.updates_repo_hint"))}</div>
          </div>
          <div class="field">
            <label>${esc(t("settings.updates_token"))}</label>
            <input class="input" type="password" name="update_token" placeholder="${(updateInfo.token_set || updates.token_set) ? "••••••••" : esc(t("settings.updates_token_ph"))}">
            <div class="hint">${esc(t("settings.updates_token_hint"))}</div>
          </div>
          <label class="check"><input type="checkbox" name="update_auto" ${updates.auto_check !== false ? "checked" : ""}> ${esc(t("settings.updates_auto"))}</label>
          <div class="update-actions">
            <button type="button" class="btn btn-sm" id="checkUpdateBtn">${svg("refresh", 14)} ${esc(t("settings.updates_check"))}</button>
            <button type="button" class="btn btn-sm" id="downloadUpdateBtn" hidden>${svg("download", 14)} ${esc(t("settings.updates_download"))}</button>
            <button type="button" class="btn btn-primary btn-sm" id="applyUpdateBtn" hidden>${svg("refresh", 14)} ${esc(t("settings.updates_apply"))}</button>
          </div>
          <div id="updateResult" class="net-result" hidden></div>
          <div class="hint" id="updateHint">${updateInfo.supported === false ? esc(t("settings.updates_exe_only")) : ""}</div>
        </div>

        <details class="card settings-details">
          <summary class="card-title">${esc(t("settings.about"))}</summary>
          <div class="settings-details-body">
          <div class="about-app">
            <img class="about-icon" src="/static/icon.png" alt="ML Launcher" width="54" height="54">
            <div class="about-meta">
              <strong>${esc(t("app.name"))}</strong>
              <span>${esc(t("settings.version", { version: (S.boot.app && S.boot.app.version) || "" }))}</span>
            </div>
          </div>
          <p class="hint" style="line-height:1.7">${esc(t("settings.about_text"))}</p>
          <div class="divider"></div>
          <div class="kv"><span>Mojang</span><span class="muted">piston-meta.mojang.com</span></div>
          <div class="kv"><span>Modrinth</span><span class="muted">api.modrinth.com</span></div>
          <div class="kv"><span>CurseForge</span><span class="muted">api.curseforge.com</span></div>
          <div class="kv"><span>Java</span><span class="muted">launchermeta.mojang.com · Adoptium</span></div>
          </div>
        </details>
        </div>
      </div>
    </form>`;

  el("openRootBtn")?.addEventListener("click", async () => {
    try { await api("/api/folder", { method: "POST", body: {} }); } catch (err) { /* ignore */ }
  });
  el("reloadLocales")?.addEventListener("click", async () => {
    try {
      const data = await api("/api/settings", { method: "POST", body: { reload_i18n: true } });
      applyLanguage(data.language, data.translations, data.languages);
      toast("success", t("settings.saved"));
    } catch (err) { toast("error", t("common.error"), err.message); }
  });
  el("testNetworkBtn")?.addEventListener("click", testNetwork);
  el("discordCheck")?.addEventListener("click", refreshDiscordStatus);
  const sourceSelect = el("downloadSource");
  const updateSourceHint = () => {
    const mode = String(sourceSelect?.value || "official");
    const key = mode === "auto"
      ? "settings.source_hint_auto"
      : mode === "mirror"
        ? "settings.source_hint_mirror"
        : "settings.source_hint";
    const hint = el("sourceHint");
    if (hint) hint.textContent = t(key);
  };
  sourceSelect?.addEventListener("change", updateSourceHint);
  updateSourceHint();
  const mirrorPreset = el("mirrorPreset");
  const mirrorInput = el("mirrorUrl");
  mirrorPreset?.addEventListener("change", () => {
    if (mirrorPreset.value !== "custom" && mirrorInput) mirrorInput.value = mirrorPreset.value;
  });
  mirrorInput?.addEventListener("input", () => {
    const value = normalizeMirror(mirrorInput.value);
    const match = mirrors.find((item) => normalizeMirror(item.url) === value);
    if (mirrorPreset) mirrorPreset.value = match ? match.url : "custom";
  });
  el("saveSettings")?.addEventListener("click", () => saveSettings());
  qsa("[data-theme-choice]", host).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const glass = btn.dataset.themeChoice === "glass";
      S.boot.config = {
        ...(S.boot.config || {}),
        ui: { ...((S.boot.config && S.boot.config.ui) || {}), glass },
      };
      applyTheme();
      qsa("[data-theme-choice]", host).forEach((item) => item.classList.toggle("active", item === btn));
      try {
        await api("/api/settings", { method: "POST", body: { ui: { glass } } });
      } catch (err) {
        toast("error", t("common.error"), err.message);
      }
    });
  });
  initColorPicker(host);
  el("checkUpdateBtn")?.addEventListener("click", () => checkForUpdates(true));
  el("downloadUpdateBtn")?.addEventListener("click", () => downloadUpdate());
  el("applyUpdateBtn")?.addEventListener("click", () => applyUpdate());
  if (updateInfo.latest) renderUpdateBox(updateInfo);
}

async function testNetwork() {
  const box = el("netResult");
  if (!box) return;
  box.hidden = false;
  box.innerHTML = `<span class="badge">${esc(t("settings.testing"))}</span>`;
  try {
    // Проверяем именно то, что сейчас введено в форме, даже до сохранения.
    const form = el("settingsForm");
    const data = form ? new FormData(form) : null;
    const network = data ? {
      download_source: String(data.get("download_source") || "official"),
      mirror: String(data.get("mirror") || ""),
      proxy: String(data.get("proxy") || ""),
    } : undefined;
    const result = await api("/api/network/test", network ? { method: "POST", body: { network } } : {});
    const item = (label, result) => {
      const ok = !!(result && result.ok);
      const detail = ok
        ? t("settings.net_ms", { ms: result.ms })
        : `${t("settings.net_fail")}${result && result.status ? ` · HTTP ${result.status}` : ""}`;
      return `<span class="badge ${ok ? "green" : "red"}" title="${esc((result && result.error) || "")}">${esc(label)}: ${esc(detail)}</span>`;
    };
    const authLabel = (id) => t(`settings.net_auth_${id}`);
    let html = item(t("settings.net_official"), result.official) +
      (result.mirrors || []).map((entry) => item(mirrorLabel(entry), entry.result)).join("") +
      (result.auth || []).map((entry) => item(authLabel(entry.id), entry.result)).join("");
    const liveMirror = (result.mirrors || []).find((entry) => entry.result && entry.result.ok);
    if (!(result.official && result.official.ok) && liveMirror) {
      html += `<div class="hint" style="margin-top:10px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <span>${esc(t("network.hint_inline", { mirror: mirrorLabel(liveMirror) }))}</span>
        <button type="button" class="btn btn-sm" id="netSwitchMirror">${svg("refresh", 14)} ${esc(t("network.hint_switch"))}</button>
      </div>`;
    }
    box.innerHTML = html;
    el("netSwitchMirror")?.addEventListener("click", () => applyMirrorSource(liveMirror.url));
  } catch (err) {
    box.innerHTML = `<span class="badge red">${esc(err.message)}</span>`;
  }
}

/* ================================================================ updates */
function currentUpdate() {
  return S.update || (S.boot && S.boot.update) || {};
}

async function refreshUpdateStatus() {
  try {
    const data = await api("/api/update");
    S.update = data.update || {};
    if (S.boot) S.boot.update = S.update;
  } catch (err) {
    /* статус не критичен */
  }
  return currentUpdate();
}

function updatePendingReady(info) {
  if (!info || !info.pending) return false;
  const pendingVersion = String(info.pending_version || "").trim();
  const latest = String(info.latest || "").trim();
  if (!pendingVersion || !latest) return true;
  return pendingVersion === latest;
}

function renderUpdateBox(info) {
  const box = el("updateResult");
  if (!box) return;
  if (!info) {
    box.hidden = true;
    box.innerHTML = "";
    return;
  }
  box.hidden = false;
  if (info.error) {
    box.innerHTML = `<span class="badge red">${esc(info.error)}</span>`;
    return;
  }
  const pendingReady = updatePendingReady(info);
  const rows = [];
  if (info.latest) {
    rows.push(`<div class="kv"><span>${esc(t("settings.updates_latest"))}</span><span class="filename">${esc(info.latest)}</span></div>`);
  }
  if (info.available) {
    rows.push(`<span class="badge green">${esc(t("settings.updates_available", { version: info.latest || "" }))}</span>`);
    if (info.notes) rows.push(`<div class="update-notes">${esc(info.notes)}</div>`);
  }
  if (pendingReady) {
    rows.push(`<span class="badge">${esc(t("settings.updates_pending"))}</span>`);
  } else if (!info.available && info.latest) {
    rows.push(`<span class="badge">${esc(t("settings.updates_latest_ok"))}</span>`);
  }
  box.innerHTML = rows.join("");
  const download = el("downloadUpdateBtn");
  if (download) download.hidden = !info.available || pendingReady;
  const apply = el("applyUpdateBtn");
  if (apply) apply.hidden = !pendingReady;
  const hint = el("updateHint");
  if (hint) hint.textContent = info.supported ? "" : t("settings.updates_exe_only");
}

function updateToastContent(info) {
  const pending = updatePendingReady(info);
  const version = info.latest || "";
  if (pending) {
    return {
      title: version
        ? t("settings.updates_ready", { version })
        : t("settings.updates_downloaded"),
      message: t("settings.updates_ready_hint"),
      actionHtml: `<div class="toast-action">
        <button class="btn btn-sm btn-primary" type="button" data-toast-apply>
          ${svg("refresh", 14)} ${esc(t("settings.updates_apply"))}
        </button>
      </div>`,
    };
  }
  return {
    title: t("settings.updates_found", { version }),
    message: t("settings.updates_found_hint"),
    actionHtml: `<div class="toast-action">
      <button class="btn btn-sm btn-primary" type="button" data-toast-update>
        ${svg("download", 14)} ${esc(t("settings.updates_download"))}
      </button>
    </div>`,
  };
}

function showUpdateNotification(info, reuse = null) {
  if (!info) return null;
  const pending = updatePendingReady(info);
  if (!pending && !info.available) return null;
  const content = updateToastContent(info);
  let node = reuse && reuse.isConnected ? reuse : null;
  if (node) {
    fillToast(node, "info", content.title, content.message, content.actionHtml);
  } else {
    node = toast("info", content.title, content.message, content.actionHtml, "", { persistent: true });
  }
  S.updateToast = node;
  node.querySelector("[data-toast-update]")?.addEventListener("click", async (event) => {
    event.stopPropagation();
    const button = event.currentTarget;
    button.disabled = true;
    button.innerHTML = `${svg("download", 14)} ${esc(t("settings.updates_downloading"))}`;
    const ok = await downloadUpdate(true);
    if (!ok && node.isConnected) {
      S.updateToast = showUpdateNotification(currentUpdate(), node);
    }
  });
  node.querySelector("[data-toast-apply]")?.addEventListener("click", async (event) => {
    event.stopPropagation();
    const button = event.currentTarget;
    button.disabled = true;
    const ok = await applyUpdate();
    if (!ok && node.isConnected) button.disabled = false;
  });
  return node;
}

async function checkForUpdates(manual) {
  if (S.updateBusy) return;
  S.updateBusy = true;
  let box = el("updateResult");
  let button = el("checkUpdateBtn");
  try {
    if (manual) {
      if (button) button.disabled = true;
      // Проверяем именно введённые репозиторий и токен, а не сохранённые.
      // Сохранение перерисовывает настройки, поэтому элементы берём заново.
      await saveSettings(true);
      box = el("updateResult");
      button = el("checkUpdateBtn");
      if (button) button.disabled = true;
      if (box) {
        box.hidden = false;
        box.innerHTML = `<span class="badge">${esc(t("settings.testing"))}</span>`;
      }
    }
    const data = await api("/api/update/check", { method: "POST", body: {} });
    S.update = { ...currentUpdate(), ...data.update };
    if (S.boot) S.boot.update = S.update;
    renderUpdateBox(S.update);
    if (!manual && (S.update.available || updatePendingReady(S.update))) {
      S.updateToast = showUpdateNotification(S.update, S.updateToast);
    }
  } catch (err) {
    if (manual) renderUpdateBox({ ...currentUpdate(), error: err.message });
  } finally {
    S.updateBusy = false;
    const fresh = el("checkUpdateBtn");
    if (fresh) fresh.disabled = false;
  }
}

async function downloadUpdate(quiet = false) {
  const info = currentUpdate();
  try {
    const data = await api("/api/update/download", { method: "POST", body: { version: info.latest || "" } });
    trackTask(data.task);
    if (!quiet) toast("success", t("settings.updates_download_started"));
    return true;
  } catch (err) {
    toast("error", t("common.error"), err.message);
    return false;
  }
}

async function applyUpdate() {
  if (S.updateBusy) return false;
  S.updateBusy = true;
  try {
    await api("/api/update/apply", { method: "POST", body: {} });
    toast("info", t("settings.updates_restarting"));
    return true;
  } catch (err) {
    S.updateBusy = false;
    toast("error", t("common.error"), err.message);
    return false;
  }
}

async function saveSettings(silent = false) {
  const form = el("settingsForm");
  if (!form) return;
  const data = new FormData(form);
  const payload = {
    language: String(data.get("language") || S.lang),
    memory: {
      xms: String(data.get("xms") || ""),
      xmx: String(data.get("xmx") || ""),
      jvm_args: String(data.get("jvm_args") || ""),
    },
    window: {
      width: Number(data.get("width") || 0),
      height: Number(data.get("height") || 0),
    },
    downloads: {
      concurrency: Number(data.get("concurrency") || 8),
      retries: Number(data.get("retries") || 3),
    },
    network: {
      download_source: String(data.get("download_source") || "official"),
      mirror: String(data.get("mirror") || ""),
      proxy: String(data.get("proxy") || ""),
    },
    java_path: String(data.get("java_path") || ""),
    microsoft_client_id: String(data.get("microsoft_client_id") || ""),
    discord: {
      enabled: data.get("discord_enabled") === "on",
      client_id: String(data.get("discord_client_id") || "").trim(),
      large_image: String(data.get("discord_large_image") || "").trim(),
    },
    updates: {
      repo: String(data.get("update_repo") || ""),
      auto_check: data.get("update_auto") === "on",
    },
  };
  const cfKey = String(data.get("curseforge_api_key") || "");
  if (cfKey) payload.curseforge_api_key = cfKey;
  const updateToken = String(data.get("update_token") || "").trim();
  if (updateToken) payload.updates.token = updateToken;
  try {
    const result = await api("/api/settings", { method: "POST", body: payload });
    S.boot.config = result.config;
    applyLanguage(result.language, result.translations, result.languages);
    if (S.boot.config && S.boot.config.updates) {
      S.update = { ...currentUpdate(), ...S.boot.config.updates };
      if (S.boot) S.boot.update = S.update;
    }
    if (!silent) toast("success", t("settings.saved"));
    setTimeout(refreshDiscordStatus, 700);
    return true;
  } catch (err) {
    if (silent) throw err;
    toast("error", t("common.error"), err.message);
    return false;
  }
}

/* ---------------------------------------------------------- build codes */
async function shareProfileCode(profileId) {
  const profile = (S.profiles || []).find((item) => item.id === profileId) || {};
  try {
    const data = await api(`/api/profiles/${profileId}/pack-code`);
    const manifest = data.manifest || {};
    const skipped = (data.skipped || []).length;
    const root = openModal({
      title: t("backups.code_share_title", { name: profile.name || manifest.name || "" }),
      wide: true,
      body: `
        <p class="hint">${esc(t("backups.code_share_hint"))}</p>
        <textarea class="input pack-code-box" id="sharePackCode" rows="6" readonly>${esc(data.code || "")}</textarea>
        <div class="pack-code-summary">
          <span>${esc(t("backups.code_summary", {
            name: manifest.name || profile.name || "",
            mods: manifest.mods || 0,
            mc: manifest.mc || "",
            loader: manifest.loader || "",
          }))}</span>
        </div>
        ${skipped ? `<p class="hint">${esc(t("backups.code_skipped", { count: skipped }))}</p>` : ""}`,
      footer: `<button class="btn" data-modal-close>${esc(t("common.close"))}</button>
        <button class="btn btn-primary" id="sharePackCopy">${svg("copy", 15)} ${esc(t("backups.code_share_copy"))}</button>`,
    });
    root.querySelector("#sharePackCopy")?.addEventListener("click", async () => {
      if (await copyText(data.code || "")) toast("success", t("backups.code_share_copied"));
      else toast("error", t("common.error"), t("accounts.copy_failed"));
    });
  } catch (err) {
    toast("error", t("common.error"), err.message);
  }
}

async function installPackCode(code, name = "") {
  const trimmed = String(code || "").trim();
  if (!trimmed) return false;
  try {
    const data = await api("/api/pack-code/install", {
      method: "POST",
      body: { code: trimmed, name: name || "" },
    });
    trackTask(data.task);
    toast("success", t("backups.code_started"));
    return true;
  } catch (err) {
    toast("error", t("backups.code_invalid"), err.message);
    return false;
  }
}

async function previewPackCode(code) {
  const trimmed = String(code || "").trim();
  if (!trimmed) return;
  try {
    const data = await api("/api/pack-code/preview", {
      method: "POST",
      body: { code: trimmed },
    });
    const manifest = data.manifest || {};
    const mods = data.mods || [];
    const skipped = data.skipped || manifest.skipped || [];
    const name = manifest.name || t("backups.code_preview_title");
    const loader = [manifest.loader || "vanilla", manifest.loader_version]
      .filter(Boolean).join(" ");
    const icon = /^https?:\/\//i.test(manifest.icon || "")
      ? `<div class="mod-icon"><img src="${esc(manifest.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer"></div>`
      : `<div class="mod-icon">${svg("package", 22)}</div>`;
    const kinds = ["mod", "resourcepack", "shader"];
    const groups = kinds.map((kind) => ({
      kind,
      items: mods.filter((item) => (item.kind || "mod") === kind),
    })).filter((group) => group.items.length);
    const list = groups.map((group) => `
      <div class="pack-code-preview-group">
        <div class="pack-code-preview-group-title">
          ${esc(t(`mods.kind.${group.kind}`))}
          <span class="badge">${group.items.length}</span>
        </div>
        ${group.items.map((item) => {
          const provider = item.provider === "curseforge" ? "CurseForge"
            : item.provider === "modrinth" ? "Modrinth" : (item.provider || "");
          const version = item.version_id || t("backups.code_latest_version");
          return `<div class="pack-code-preview-item">
            <span class="pack-code-preview-name">${esc(item.filename || item.project_id || "")}</span>
            <span class="pack-code-preview-meta">${esc(provider)} · ${esc(version)}</span>
          </div>`;
        }).join("")}
      </div>`).join("");
    const root = openModal({
      title: t("backups.code_preview_title"),
      wide: true,
      body: `
        <div class="pack-detail-head">
          ${icon}
          <div style="min-width:0">
            <h3>${esc(name)}</h3>
            <div class="pack-badges">
              <span class="badge">MC ${esc(manifest.mc || "")}</span>
              <span class="badge">${esc(loader)}</span>
              <span class="badge">${esc(t("backups.code_files"))}: ${Number(manifest.mods || mods.length)}</span>
            </div>
          </div>
        </div>
        <p class="hint">${esc(t("backups.code_preview_hint"))}</p>
        ${list ? `<div class="pack-code-preview-list">${list}</div>`
          : `<p class="hint">${esc(t("backups.code_empty"))}</p>`}
        ${skipped.length ? `<p class="hint">${esc(t("backups.code_skipped_names", { names: skipped.join(", ") }))}</p>` : ""}`,
      footer: `<button class="btn" data-modal-close>${esc(t("common.close"))}</button>
        <button class="btn btn-primary" id="packPreviewInstall">${svg("download", 15)} ${esc(t("backups.code_install_this"))}</button>`,
    });
    root.querySelector("#packPreviewInstall")?.addEventListener("click", () => {
      closeModal();
      installPackCode(trimmed);
    });
  } catch (err) {
    toast("error", t("backups.code_invalid"), err.message);
  }
}

/* ================================================================== steam */
function steamCheck(label, value, tone = "ok") {
  const mark = tone === "ok" ? "✓" : tone === "danger" ? "×" : tone === "warn" ? "!" : "–";
  return `<div class="steam-check ${tone}">
    <span class="steam-mark">${mark}</span>
    <span class="steam-check-label">${esc(label)}</span>
    <span class="steam-check-value">${esc(value)}</span>
  </div>`;
}

async function openSteamModal(profile) {
  let data;
  try {
    data = await api(`/api/profiles/${profile.id}/steam`);
  } catch (err) {
    toast("error", t("steam.error"), err.message);
    return;
  }
  const steam = data.steam || {};
  const loader = (data.profile && data.profile.loader) || profile.loader || "vanilla";
  const mc = (data.profile && data.profile.mc_version) || profile.mc_version || "";
  const loaderName = loaderLabel(loader);
  const loaderOk = !!data.loader_supported;
  const compatible = data.e4steam_compatible !== false;
  const supported = loaderOk && compatible;
  const ready = supported && !!data.ready;
  const profileReady = !!data.profile_ready;
  const playReady = supported && ready && profileReady && !!steam.running;
  const steamFound = !!steam.path;

  const needs = [];
  if (supported) {
    if (!data.e4steam) needs.push(t("steam.item_e4steam"));
    if (data.requires_fabric_api && !data.fabric_api) needs.push(t("steam.item_fabric"));
    if (!profileReady) needs.push(t("steam.item_profile"));
    if (!steam.running) needs.push(t("steam.item_steam"));
  }

  let tone = "ok";
  let title = t("steam.summary_ready_title");
  let text = t("steam.summary_ready_text");
  if (!loaderOk) {
    tone = "danger";
    title = t("steam.summary_unsupported_title");
    text = t("steam.summary_unsupported_text", { loader: loaderName });
  } else if (!compatible) {
    tone = "danger";
    title = t("steam.summary_incompatible_title");
    text = t("steam.summary_incompatible_text", { mc, loader: loaderName });
  } else if (!ready) {
    tone = "warn";
    title = t("steam.summary_missing_title");
    text = t("steam.summary_missing_text", { items: needs.join(", ") });
  } else if (!profileReady) {
    tone = "warn";
    title = t("steam.summary_profile_title");
    text = t("steam.summary_profile_text");
  } else if (!steam.running) {
    tone = steamFound ? "warn" : "danger";
    title = steamFound ? t("steam.summary_steam_title") : t("steam.summary_not_found_title");
    text = steamFound ? t("steam.summary_steam_text") : t("steam.summary_not_found_text");
  }

  const steamState = steam.running
    ? t("steam.state_running")
    : (steamFound ? t("steam.state_off") : t("steam.state_not_found"));
  const steamTone = steam.running ? "ok" : (steamFound ? "warn" : "danger");
  const e4Tone = !loaderOk || !compatible ? "danger" : (data.e4steam ? "ok" : "warn");
  const e4State = !loaderOk
    ? t("steam.unavailable")
    : !compatible
      ? t("steam.state_no_version", { mc })
      : (data.e4steam ? t("steam.state_installed") : t("steam.not_installed"));
  const fabricTone = !data.requires_fabric_api ? "muted" : (data.fabric_api ? "ok" : "warn");
  const fabricState = !data.requires_fabric_api
    ? t("steam.state_not_required")
    : (data.fabric_api ? t("steam.state_installed") : t("steam.not_installed"));

  const installNeeded = supported && !ready;
  const profileNeeded = supported && !profileReady;
  const playHint = !supported
    ? t("steam.unavailable")
    : !ready ? t("steam.install_required")
      : !profileReady ? t("steam.profile_not_ready")
        : !steam.running ? t("steam.need_steam") : t("steam.play");
  let footer = `<button class="btn" data-modal-close>${esc(t("common.close"))}</button>
    <button class="btn" id="steamRecheck">${svg("refresh", 15)} ${esc(t("steam.recheck"))}</button>`;
  if (!supported) {
    footer += `<button class="btn" disabled>${esc(t("steam.unavailable"))}</button>`;
  } else {
    if (!steam.running && steamFound) {
      footer += `<button class="btn" id="steamLaunchBtn">${svg("play", 15)} ${esc(t("steam.launch"))}</button>`;
    }
    if (installNeeded) {
      footer += `<button class="btn btn-primary" id="steamInstallBtn">${svg("download", 15)} ${esc(t("steam.install_missing"))}</button>`;
    }
    if (profileNeeded) {
      footer += `<button class="btn ${installNeeded ? "" : "btn-primary"}" id="steamInstallProfileBtn">${svg("download", 15)} ${esc(t("steam.install_profile"))}</button>`;
    }
    footer += `<button class="btn btn-primary" id="steamPlayBtn" ${playReady ? "" : "disabled"}
      title="${esc(playHint)}">
      ${svg("play", 15)} ${esc(t("steam.play"))}
    </button>`;
  }

  const root = openModal({
    title: t("steam.title"),
    wide: true,
    body: `
      <p class="hint">${esc(t("steam.subtitle"))}</p>
      <div class="steam-summary ${tone}">
        <div class="steam-summary-title">${esc(title)}</div>
        <div class="steam-summary-text">${esc(text)}</div>
      </div>
      <div class="steam-check-title">${esc(t("steam.checklist"))}</div>
      <div class="steam-checklist">
        ${steamCheck(t("steam.check_loader"), loaderOk
          ? loaderName
          : t("steam.loader_unsupported", { loader: loaderName }),
          loaderOk ? "ok" : "danger")}
        ${steamCheck(t("steam.check_steam"), steamState, steamTone)}
        ${steamCheck(t("steam.check_e4steam"), e4State, e4Tone)}
        ${steamCheck(t("steam.check_fabric"), fabricState, fabricTone)}
        ${steamCheck(t("steam.check_profile"), profileReady
          ? t("steam.state_ok") : t("steam.state_not_installed"),
          profileReady ? "ok" : "warn")}
      </div>
      ${supported ? `<ol class="steam-steps">
        <li>${esc(t("steam.step1"))}</li>
        <li>${esc(t("steam.step2"))}</li>
        <li>${esc(t("steam.step3"))}</li>
        <li>${esc(t("steam.step4"))}</li>
      </ol>` : ""}
      <p class="hint">${esc(t("steam.same_pack"))}</p>
      ${!supported ? `<p class="hint">${esc(t("steam.need_loader"))}</p>` : ""}
      <p class="hint">${esc(t("steam.appid"))}</p>
      <p class="hint">${esc(t("steam.third_party"))}</p>
      ${steam.supported ? "" : `<p class="hint">${esc(t("steam.windows"))}</p>`}`,
    footer,
  });

  root.querySelector("#steamRecheck")?.addEventListener("click", () => {
    openSteamModal(profile);
  });

  root.querySelector("#steamLaunchBtn")?.addEventListener("click", async () => {
    try {
      await api("/api/steam/launch", { method: "POST" });
      closeModal();
      toast("success", t("steam.launch"), t("steam.launch_hint"));
    } catch (err) {
      toast("error", t("steam.error"), err.message);
    }
  });

  root.querySelector("#steamInstallBtn")?.addEventListener("click", async () => {
    try {
      const result = await api(`/api/profiles/${profile.id}/steam/prepare`, {
        method: "POST",
      });
      trackTask({ ...result.task, clientName: "e4steam" });
      toast("success", t("steam.install_started"), profile.name || "");
      closeModal();
    } catch (err) {
      toast("error", t("steam.error"), err.message);
    }
  });

  root.querySelector("#steamInstallProfileBtn")?.addEventListener("click", () => {
    installProfile(profile.id);
    closeModal();
  });

  root.querySelector("#steamPlayBtn")?.addEventListener("click", async () => {
    if (!supported) {
      toast("error", t("steam.error"), t("steam.unavailable"));
      return;
    }
    if (!ready) {
      toast("error", t("steam.error"), t("steam.install_required"));
      return;
    }
    if (!profileReady) {
      toast("error", t("steam.error"), t("steam.profile_not_ready"));
      return;
    }
    if (!steam.running) {
      toast("info", t("steam.not_running"), t("steam.need_steam"));
      return;
    }
    closeModal();
    launchProfile(profile.id);
  });
}

/* ================================================================== backups */
function renderBackups(host) {
  if (!S.backupProfileId && S.profiles.length) S.backupProfileId = S.profiles[0].id;
  host.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${esc(t("backups.title"))}</h1>
        <p class="sub">${esc(t("backups.subtitle"))}</p>
      </div>
    </div>
    <div class="card builds-catalog">
      <div class="card-title">
        <span>${esc(t("backups.catalog"))}</span>
        <div class="segmented" id="packProviderSeg">
          <button type="button" data-pack-provider="modrinth" class="${S.packs.provider === "modrinth" ? "active" : ""}">Modrinth</button>
          <button type="button" data-pack-provider="curseforge" class="${S.packs.provider === "curseforge" ? "active" : ""}">CurseForge</button>
        </div>
      </div>
      <div id="packCfHint" class="hint" style="margin-bottom:10px" ${S.packs.provider === "curseforge" && !S.boot.config.curseforge_api_key_set ? "" : "hidden"}>
        ${esc(t("mods.cf_key_hint"))}
        <button class="link-btn" id="packGoSettings">${esc(t("nav.settings"))}</button>
      </div>
      <div class="builds-catalog-toolbar">
        <div class="search builds-pack-search">
          <input class="input" id="packQuery" placeholder="${esc(t("backups.catalog_ph"))}" value="${esc(S.packs.query)}">
          <button class="btn btn-primary" id="packSearchBtn">${svg("search", 16)} ${esc(t("mods.search_btn"))}</button>
        </div>
        <div class="field" id="packSortField" style="margin:0;min-width:150px" ${S.packs.provider === "modrinth" ? "" : "hidden"}>
          <label>${esc(t("mods.sort"))}</label>
          <select class="select" id="packSort">${sortOptionsHtml(S.packs.sort)}</select>
        </div>
        <div class="field" id="packCategoryField" style="margin:0;min-width:160px" ${S.packs.provider === "modrinth" ? "" : "hidden"}>
          <label>${esc(t("mods.category"))}</label>
          <select class="select" id="packCategory"><option value="">${esc(t("mods.all_categories"))}</option></select>
        </div>
        <input type="file" id="importFile" accept=".zip,.mrpack" class="hidden">
        <button class="btn" id="doImportBtn">${svg("upload", 16)} ${esc(t("backups.import_file"))}</button>
      </div>
      <div id="packResults">${renderPackResults()}</div>
    </div>
    <div class="section-gap"></div>
    <div class="card">
      <div class="card-title"><span>${esc(t("backups.code_title"))}</span></div>
      <p class="hint">${esc(t("backups.code_hint"))}</p>
      <textarea class="input pack-code-box" id="packCodeInput" rows="4" placeholder="${esc(t("backups.code_ph"))}"></textarea>
      <div class="pack-code-actions">
        <button class="btn btn-primary" id="packCodeInstall">${svg("download", 15)} ${esc(t("backups.code_btn"))}</button>
        <button class="btn" id="packCodePreview">${esc(t("backups.code_check"))}</button>
      </div>
    </div>
    <div class="section-gap"></div>
    <div class="card">
      <div class="card-title"><span>${esc(t("backups.exports"))}</span><button class="btn btn-sm" id="refreshExports">${svg("refresh", 14)}</button></div>
      ${S.profiles.length ? `
        <div class="archives-export">
          <select class="select" id="exportProfile">
            ${S.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === S.backupProfileId ? "selected" : ""}>${esc(p.name)} · ${esc(p.mc_version)}</option>`).join("")}
          </select>
          <label class="check"><input type="checkbox" id="exportSaves"> ${esc(t("backups.include_saves"))}</label>
          <button class="btn btn-sm btn-primary" id="doExportBtn">${svg("archive", 14)} ${esc(t("backups.export_btn"))}</button>
          <button class="btn btn-sm" id="doExportMrpackBtn" title="Modrinth .mrpack">${svg("download", 14)} ${esc(t("backups.export_mrpack_btn"))}</button>
        </div>` : `<p class="hint">${esc(t("profiles.empty"))}</p>`}
      <div id="exportsBox"><p class="muted" style="font-size:12.5px">${esc(t("common.loading"))}</p></div>
    </div>`;

  const startExport = async (format) => {
    const profileId = el("exportProfile")?.value || S.backupProfileId;
    if (!profileId) return;
    try {
      const data = await api(`/api/profiles/${profileId}/export`, {
        method: "POST",
        body: { include_saves: !!el("exportSaves")?.checked, format },
      });
      trackTask(data.task);
      toast("success", t(format === "mrpack" ? "backups.export_mrpack_started" : "backups.export_started"));
    } catch (err) { toast("error", t("common.error"), err.message); }
  };
  el("doExportBtn")?.addEventListener("click", () => startExport("zip"));
  el("doExportMrpackBtn")?.addEventListener("click", () => startExport("mrpack"));

  el("doImportBtn")?.addEventListener("click", () => el("importFile")?.click());
  el("importFile")?.addEventListener("change", async (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file || S.importBusy) {
      event.target.value = "";
      return;
    }
    S.importBusy = true;
    const button = el("doImportBtn");
    if (button) button.disabled = true;
    try {
      const result = await fetch("/api/import", {
        method: "POST",
        headers: { "X-Filename": file.name, "Content-Type": "application/zip" },
        body: file,
      });
      const data = await result.json();
      if (!result.ok) throw new Error(data.error || `HTTP ${result.status}`);
      trackTask(data.task);
      toast("success", t("backups.import_started"), file.name);
    } catch (err) { toast("error", t("common.error"), err.message); }
    finally {
      S.importBusy = false;
      if (button) button.disabled = false;
    }
    event.target.value = "";
  });

  el("packCodeInstall")?.addEventListener("click", () => {
    installPackCode(el("packCodeInput")?.value || "");
  });
  el("packCodePreview")?.addEventListener("click", () => {
    previewPackCode(el("packCodeInput")?.value || "");
  });
  el("refreshExports")?.addEventListener("click", loadExports);
  el("packSearchBtn")?.addEventListener("click", () => searchPacks());
  el("packQuery")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") searchPacks();
  });
  el("packGoSettings")?.addEventListener("click", () => navigate("settings"));
  el("packSort")?.addEventListener("change", (event) => {
    S.packs.sort = event.target.value;
    if (S.packs.provider === "modrinth") searchPacks(true);
  });
  el("packCategory")?.addEventListener("change", (event) => {
    S.packs.category = event.target.value;
    if (S.packs.provider === "modrinth") searchPacks(true);
  });
  qsa("[data-pack-provider]", host).forEach((btn) => {
    btn.addEventListener("click", () => {
      if (S.packs.provider === btn.dataset.packProvider) return;
      S.packs.provider = btn.dataset.packProvider;
      qsa("[data-pack-provider]", host).forEach((item) => item.classList.toggle("active", item === btn));
      const hint = el("packCfHint");
      if (hint) hint.hidden = !(S.packs.provider === "curseforge" && !S.boot.config.curseforge_api_key_set);
      S.packs.hits = [];
      S.packs.total = 0;
      S.packs.offset = 0;
      S.packs.category = "";
      if (el("packCategory")) el("packCategory").value = "";
      syncPackFilters();
      searchPacks(true);
    });
  });
  paintPackResults();
  loadExports();
  syncPackFilters();
  if (!S.packs.hits.length && !S.packs.loading) searchPacks();
}

function syncPackFilters() {
  const isModrinth = S.packs.provider === "modrinth";
  const sortField = el("packSortField");
  const categoryField = el("packCategoryField");
  if (sortField) sortField.hidden = !isModrinth;
  if (categoryField) categoryField.hidden = !isModrinth;
  if (!isModrinth) return;
  const select = el("packCategory");
  fillCategorySelect(select, "modpack", S.packs.category, S.packs.categoryCache).then(() => {
    if (select && select.isConnected && select.value !== S.packs.category) {
      S.packs.category = select.value || "";
    }
  });
}

function renderPackResults() {
  if (S.packs.loading) {
    return `<div class="empty" style="padding:24px"><span class="spin"></span><p style="margin-top:10px">${esc(t("common.loading"))}</p></div>`;
  }
  if (!S.packs.hits.length) {
    return `<p class="muted" style="font-size:12.5px">${esc(t("backups.catalog_empty"))}</p>`;
  }
  return `<div class="result-list">${S.packs.hits.map((item) => `
    <div class="mod-card" data-open-pack="${esc(item.provider + ":" + item.id)}">
      <div class="mod-icon">${item.icon ? `<img src="${esc(item.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : svg("package", 22)}</div>
      <div class="mod-body">
        <div class="mod-title">${esc(item.name)} <span class="badge">${esc(item.provider === "modrinth" ? "Modrinth" : "CurseForge")}</span></div>
        <div class="mod-desc">${esc(item.description || "")}</div>
        <div class="mod-tags">
          <span>${Number(item.downloads || 0).toLocaleString()} ${esc(t("mods.downloads"))}</span>
          ${item.mc ? `<span>MC ${esc(item.mc)}</span>` : ""}
          ${(item.categories || []).slice(0, 3).map((category) => `<span>${esc(category)}</span>`).join("")}
        </div>
        <div class="mod-foot">
          <span class="tiny muted">${esc(item.author || "")}</span>
          <button class="btn btn-sm btn-primary" data-install-pack="${esc(item.id)}"
            data-pack-provider="${esc(item.provider)}"
            data-pack-name="${esc(item.name || "")}"
            data-pack-icon="${esc(item.icon || "")}"
            data-file-id="${esc(item.file_id || "")}"
            data-slug="${esc(item.slug || "")}">${svg("download", 14)} ${esc(t("backups.install_pack"))}</button>
        </div>
      </div>
    </div>`).join("")}</div>
    ${S.packs.hits.length < S.packs.total ? `<div style="text-align:center;margin-top:14px"><button class="btn" id="packsMore">${esc(t("mods.more"))}</button></div>` : ""}`;
}

function paintPackResults() {
  const box = el("packResults");
  if (!box) return;
  box.innerHTML = renderPackResults();
  S.packs.map = new Map(S.packs.hits.map((item) => [`${item.provider}:${item.id}`, item]));
  qsa("[data-install-pack]", box).forEach((btn) => {
    btn.addEventListener("click", () => installPack(btn));
  });
  qsa("[data-open-pack]", box).forEach((card) => {
    card.addEventListener("click", (event) => {
      if (event.target.closest("[data-install-pack]")) return;
      const item = S.packs.map.get(card.dataset.openPack);
      if (item) openPackDetails(item);
    });
  });
  el("packsMore")?.addEventListener("click", () => searchPacks(false));
}

async function searchPacks(reset = true) {
  const input = el("packQuery");
  if (input) S.packs.query = input.value.trim();
  if (S.packs.provider === "curseforge" && !S.boot.config.curseforge_api_key_set) {
    // Без ключа запрос всё равно вернёт 403 — достаточно подсказки в карточке.
    S.packs.hits = [];
    S.packs.total = 0;
    paintPackResults();
    return;
  }
  if (reset) {
    S.packs.offset = 0;
    S.packs.hits = [];
  }
  S.packs.loading = true;
  paintPackResults();
  try {
    const params = new URLSearchParams({
      provider: S.packs.provider,
      kind: "modpack",
      q: S.packs.query,
      limit: "20",
      offset: String(S.packs.offset),
      sort: S.packs.sort,
      category: S.packs.category,
    });
    const data = await api(`/api/mods/search?${params.toString()}`);
    S.packs.hits = reset ? (data.hits || []) : S.packs.hits.concat(data.hits || []);
    S.packs.total = data.total || S.packs.hits.length;
    S.packs.offset = S.packs.hits.length;
  } catch (err) {
    if (reset) S.packs.hits = [];
    toast("error", t("common.error"), err.message);
  } finally {
    S.packs.loading = false;
    paintPackResults();
  }
}

async function installPack(btn) {
  if (S.importBusy) return false;
  S.importBusy = true;
  btn.disabled = true;
  try {
    const provider = btn.dataset.packProvider;
    let data;
    if (provider === "modrinth") {
      const body = { url: btn.dataset.slug || btn.dataset.installPack };
      if (btn.dataset.versionId) body.version_id = btn.dataset.versionId;
      data = await api("/api/import/modrinth", {
        method: "POST",
        body,
      });
    } else {
      data = await api("/api/import/curseforge", {
        method: "POST",
        body: { project_id: btn.dataset.installPack, file_id: btn.dataset.fileId || null },
      });
    }
    trackTask({
      ...data.task,
      clientName: btn.dataset.packName || "",
      clientIcon: btn.dataset.packIcon || "",
    });
    toast("success", t("backups.pack_started"), btn.dataset.packName || "", "",
      btn.dataset.packIcon || "");
    return true;
  } catch (err) {
    toast("error", t("common.error"), err.message);
    return false;
  } finally {
    S.importBusy = false;
    btn.disabled = false;
  }
}

function openPackDetails(item) {
  return openProjectDetails(item, "modpack");
}

function versionTypeLabel(type) {
  const key = `mods.version_type.${type || "release"}`;
  const label = t(key);
  return label === key ? String(type || "") : label;
}

function versionOptionLabel(version, installedId) {
  const parts = [version.version_number || version.name || version.id];
  const type = versionTypeLabel(version.version_type);
  if (type) parts.push(type);
  const gameVersions = (version.game_versions || []).slice(0, 2).join(", ");
  if (gameVersions) parts.push(gameVersions);
  if ((version.loaders || []).length) parts.push(version.loaders.join("/"));
  if (installedId && version.id === installedId) parts.push(t("mods.installed_version"));
  return parts.join(" · ");
}

async function openProjectDetails(item, kind = "modpack", options = {}) {
  const isPack = kind === "modpack" || kind === "pack";
  const canInstall = options.canInstall !== false;
  const provider = item.provider;
  const projectId = item.id;
  const title = item.name || projectId || t("backups.catalog");
  const installLabel = isPack ? t("backups.install_pack") : t("mods.install");
  const installedVersionId = options.installedVersionId || "";
  const root = openModal({
    title,
    wide: true,
    body: `
      <div class="pack-detail-head">
        <div class="mod-icon" id="packDetailIcon">${item.icon ? `<img src="${esc(item.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : svg("package", 22)}</div>
        <div style="min-width:0">
          <h3>${esc(title)}</h3>
          <div class="pack-badges" id="packDetailBadges">
            <span class="badge">${esc(provider === "modrinth" ? "Modrinth" : "CurseForge")}</span>
            <span class="badge">${Number(item.downloads || 0).toLocaleString()} ${esc(t("mods.downloads"))}</span>
            ${(item.categories || []).slice(0, 4).map((category) => `<span class="badge">${esc(category)}</span>`).join("")}
          </div>
        </div>
      </div>
      <p class="hint" id="packDetailSummary">${esc(item.description || "")}</p>
      <div id="packVersions" class="pack-versions" hidden></div>
      <div id="packDetailBody" class="pack-detail-body"><span class="spin"></span> ${esc(t("common.loading"))}</div>`,
    footer: `
      <button class="btn" data-modal-close>${esc(t("common.close"))}</button>
      ${canInstall ? `<button class="btn btn-primary" data-detail-install
        data-pack-provider="${esc(provider)}"
        data-install-pack="${esc(projectId)}"
        data-pack-name="${esc(item.name || "")}"
        data-pack-icon="${esc(item.icon || "")}"
        data-file-id="${esc(item.file_id || "")}"
        data-slug="${esc(item.slug || "")}"
        data-version-id="">${svg("download", 16)} ${esc(installLabel)}</button>` : ""}`,
  });

  const installBtn = root.querySelector("[data-detail-install]");
  let selectedVersionId = "";
  let versionsRequest = 0;
  let versionsData = null;
  const profile = !isPack ? currentModsProfile() : null;
  const hasContext = !!profile;
  const contextMc = profile && profile.mc_version ? profile.mc_version : "";
  const contextLoader = profile && profile.loader ? profile.loader : "vanilla";
  let compatibleOnly = hasContext;

  function paintVersionInfo() {
    const host = el("packVersionInfo");
    if (!host || !versionsData) return;
    const version = (versionsData.versions || []).find((entry) => entry.id === selectedVersionId);
    if (!version) { host.innerHTML = ""; return; }
    const titles = versionsData.dependency_titles || {};
    const deps = version.dependencies || [];
    const depHtml = deps.length
      ? `<div class="pack-version-deps"><span class="muted">${esc(t("mods.dependencies"))}:</span> ${deps.map((dep) => {
        const titleText = titles[dep.project_id] || dep.project_id;
        const kindKey = dep.dependency_type === "optional" ? "mods.dep_optional"
          : dep.dependency_type === "incompatible" ? "mods.dep_incompatible" : "mods.dep_required";
        const tone = dep.dependency_type === "optional" ? "amber"
          : dep.dependency_type === "incompatible" ? "red" : "";
        return `<span class="badge ${tone}" title="${esc(dep.project_id)}">${esc(titleText)} · ${esc(t(kindKey))}</span>`;
      }).join(" ")}</div>`
      : "";
    const meta = [
      version.filename,
      version.file_size ? fmtSize(version.file_size) : "",
      version.date_published ? fmtDate(version.date_published) : "",
      version.version_type ? versionTypeLabel(version.version_type) : "",
    ].filter(Boolean).map((value) => esc(value)).join(" · ");
    const installedBadge = installedVersionId && version.id === installedVersionId
      ? ` <span class="badge">${esc(t("mods.installed_version"))}</span>` : "";
    host.innerHTML = `
      <div class="pack-version-meta tiny muted">${meta}${installedBadge}</div>
      ${depHtml}
      <div class="pack-description pack-version-changelog">${version.changelog ? renderDescription(version.changelog) : `<p class="hint">${esc(t("mods.no_changelog"))}</p>`}</div>`;
    wirePackImages(host);
  }

  function renderVersions() {
    const box = el("packVersions");
    if (!box || !versionsData) return;
    const versions = versionsData.versions || [];
    if (!versions.length) {
      box.hidden = false;
      const canShowAll = hasContext && compatibleOnly;
      box.innerHTML = `<div class="pack-versions-head">
          <span class="badge amber">${esc(t("mods.no_compatible_versions"))}</span>
          ${canShowAll ? `<button type="button" class="btn btn-sm" data-versions-all>${esc(t("mods.show_all_versions"))}</button>` : ""}
        </div>`;
      qs("[data-versions-all]", box)?.addEventListener("click", () => {
        compatibleOnly = false;
        loadVersions();
      });
      selectedVersionId = "";
      if (installBtn) {
        installBtn.dataset.versionId = "";
        if (canInstall) installBtn.disabled = true;
      }
      return;
    }
    const current = versions.find((entry) => entry.id === selectedVersionId) || versions[0];
    selectedVersionId = current.id;
    if (installBtn) {
      installBtn.dataset.versionId = selectedVersionId;
      if (canInstall) installBtn.disabled = false;
    }
    const shown = versions.length;
    const total = Math.max(Number(versionsData.total || shown), shown);
    box.hidden = false;
    box.innerHTML = `
      <div class="pack-versions-head">
        <label class="pack-versions-label" for="packVersionSelect">${esc(t("mods.version"))}</label>
        <select class="select" id="packVersionSelect">${versions.map((version) =>
          `<option value="${esc(version.id)}" ${version.id === selectedVersionId ? "selected" : ""}>${esc(versionOptionLabel(version, installedVersionId))}</option>`
        ).join("")}</select>
        ${hasContext ? `<label class="check"><input type="checkbox" id="versionsCompatible" ${compatibleOnly ? "checked" : ""}> ${esc(t("mods.compatible_only"))}</label>` : ""}
      </div>
      <div id="packVersionInfo" class="pack-version-info"></div>
      ${total > shown ? `<p class="hint" style="margin:6px 0 0">${esc(t("mods.versions_shown", { shown, total }))}</p>` : ""}`;
    qs("#packVersionSelect", box)?.addEventListener("change", (event) => {
      selectedVersionId = event.target.value;
      if (installBtn) installBtn.dataset.versionId = selectedVersionId;
      paintVersionInfo();
    });
    qs("#versionsCompatible", box)?.addEventListener("change", (event) => {
      compatibleOnly = event.target.checked;
      selectedVersionId = "";
      loadVersions();
    });
    paintVersionInfo();
  }

  async function loadVersions() {
    const box = el("packVersions");
    if (!box) return;
    const request = ++versionsRequest;
    if (installBtn && canInstall) installBtn.disabled = true;
    box.hidden = false;
    box.innerHTML = `<div class="pack-versions-head"><span class="spin"></span> ${esc(t("mods.versions_loading"))}</div>`;
    const params = new URLSearchParams({ kind: kind === "pack" ? "modpack" : kind, limit: "40" });
    if (compatibleOnly && hasContext) {
      params.set("mc", contextMc);
      params.set("loader", contextLoader);
      params.set("compatible", "1");
    }
    try {
      const data = await api(`/api/mods/modrinth/${encodeURIComponent(projectId)}/versions?${params.toString()}`);
      if (request !== versionsRequest || !box.isConnected) return;
      versionsData = data;
      selectedVersionId = "";
      renderVersions();
    } catch (err) {
      if (request !== versionsRequest || !box.isConnected) return;
      box.hidden = true;
      if (installBtn && canInstall) installBtn.disabled = false;
    }
  }

  installBtn?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    if (!isPack) btn.disabled = true;
    const ok = isPack
      ? await installPack(btn)
      : await installMod(projectId, title, provider, kind, item.icon || "", selectedVersionId || "");
    if (ok) closeModal();
    else if (!isPack) btn.disabled = false;
  });

  try {
    const data = await api(`/api/packs/${encodeURIComponent(provider)}/${encodeURIComponent(projectId)}`);
    const pack = data.pack || {};
    renderPackDetailBody(pack);
    updateDetailHeader(pack, provider);
  } catch (err) {
    const box = el("packDetailBody");
    if (box) box.innerHTML = `<span class="badge red">${esc(err.message)}</span>`;
  }
  if (provider === "modrinth") loadVersions();
}

function updateDetailHeader(pack, provider) {
  const icon = el("packDetailIcon");
  if (icon && pack.icon) {
    icon.innerHTML = `<img src="${esc(pack.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">`;
  }
  const badges = el("packDetailBadges");
  if (badges) {
    const items = [`<span class="badge">${esc(provider === "modrinth" ? "Modrinth" : "CurseForge")}</span>`];
    if (Number(pack.downloads || 0) > 0) {
      items.push(`<span class="badge">${Number(pack.downloads).toLocaleString()} ${esc(t("mods.downloads"))}</span>`);
    }
    (pack.categories || []).slice(0, 4).forEach((category) => {
      items.push(`<span class="badge">${esc(category)}</span>`);
    });
    badges.innerHTML = items.join("");
  }
  const summary = el("packDetailSummary");
  if (summary && pack.summary) summary.textContent = pack.summary;
}

function renderPackDetailBody(pack) {
  const box = el("packDetailBody");
  if (!box) return;
  const rows = [];
  if ((pack.game_versions || []).length) {
    rows.push(`<div class="kv"><span>${esc(t("packs.mc_versions"))}</span><span>${esc((pack.game_versions || []).slice(0, 8).join(", "))}</span></div>`);
  }
  if ((pack.loaders || []).length) {
    rows.push(`<div class="kv"><span>${esc(t("packs.loaders"))}</span><span>${esc((pack.loaders || []).join(", "))}</span></div>`);
  }
  if (pack.license) {
    rows.push(`<div class="kv"><span>${esc(t("packs.license"))}</span><span>${esc(pack.license)}</span></div>`);
  }
  if (pack.updated) {
    rows.push(`<div class="kv"><span>${esc(t("packs.updated"))}</span><span>${esc(String(pack.updated).slice(0, 10))}</span></div>`);
  }
  const links = pack.links || {};
  const linkButtons = [
    ["website", t("packs.website")],
    ["source", t("packs.source")],
    ["issues", t("packs.issues")],
  ].filter(([key]) => links[key]).map(([key, label]) =>
    `<a class="btn btn-sm" href="${esc(links[key])}" target="_blank" rel="noreferrer">${svg("external", 13)} ${esc(label)}</a>`
  ).join("");
  const gallery = (pack.gallery || []).slice(0, 6).map((image) =>
    `<button type="button" class="pack-gallery-item"><img src="${esc(image.url)}" alt="${esc(image.title || "")}" loading="lazy" referrerpolicy="no-referrer"></button>`
  ).join("");
  box.innerHTML = `
    ${pack.description
      ? `<div class="pack-description">${renderDescription(pack.description)}</div>`
      : `<p class="hint">${esc(t("packs.no_description"))}</p>`}
    ${rows.length ? `<div class="pack-meta">${rows.join("")}</div>` : ""}
    ${gallery ? `<div class="pack-gallery">${gallery}</div>` : ""}
    ${linkButtons ? `<div class="pack-links">${linkButtons}</div>` : ""}`;
  wirePackImages(box);
}

/* ============================================================== lightbox */
function wirePackImages(box) {
  const nodes = qsa(".pack-gallery img, .pack-description img", box);
  const images = nodes
    .map((node) => ({ url: node.getAttribute("src") || "", title: node.getAttribute("alt") || "" }))
    .filter((item) => item.url);
  nodes.forEach((node, index) => {
    const url = node.getAttribute("src") || "";
    if (!url) return;
    // Картинка-ссылка должна открывать ссылку, а не лайтбокс.
    if (node.closest("a")) {
      node.classList.add("linked-image");
      return;
    }
    node.classList.add("zoomable");
    node.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const position = images.findIndex((item) => item.url === url);
      openLightbox(images, position < 0 ? index : position);
    });
  });
}

function openLightbox(images, start = 0) {
  const list = (images || []).filter((item) => item && item.url);
  if (!list.length) return;
  el("lightbox")?.remove();
  let index = Math.max(0, Math.min(start, list.length - 1));

  const node = document.createElement("div");
  node.id = "lightbox";
  node.className = "lightbox";
  node.innerHTML = `
    <button type="button" class="lightbox-close" aria-label="${esc(t("common.close"))}">×</button>
    ${list.length > 1 ? `<button type="button" class="lightbox-nav prev" aria-label="${esc(t("common.previous"))}">‹</button>
    <button type="button" class="lightbox-nav next" aria-label="${esc(t("common.next"))}">›</button>` : ""}
    <figure class="lightbox-figure">
      <img alt="">
      <figcaption></figcaption>
      <div class="lightbox-count"></div>
    </figure>`;
  document.body.appendChild(node);

  const image = qs("img", node);
  const caption = qs("figcaption", node);
  const counter = qs(".lightbox-count", node);
  const previous = qs(".lightbox-nav.prev", node);
  const next = qs(".lightbox-nav.next", node);

  image.addEventListener("load", () => {
    // Мелкие превью Modrinth (350 px) растягиваем умеренно, иначе окно пустует.
    image.classList.toggle("upscale", image.naturalWidth > 0 && image.naturalWidth < 720);
  });
  const paint = () => {
    const item = list[index];
    image.src = item.url;
    image.alt = item.title || "";
    caption.textContent = item.title || "";
    caption.hidden = !item.title;
    counter.textContent = list.length > 1 ? `${index + 1} / ${list.length}` : "";
    if (previous) previous.disabled = index === 0;
    if (next) next.disabled = index === list.length - 1;
  };
  const step = (delta) => {
    index = (index + delta + list.length) % list.length;
    paint();
  };
  const onKey = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      close();
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      event.stopImmediatePropagation();
      step(-1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      event.stopImmediatePropagation();
      step(1);
    }
  };
  const close = () => {
    node.remove();
    document.removeEventListener("keydown", onKey, true);
  };

  qs(".lightbox-close", node).addEventListener("click", close);
  previous?.addEventListener("click", () => step(-1));
  next?.addEventListener("click", () => step(1));
  node.addEventListener("click", (event) => {
    if (event.target === node || event.target.classList.contains("lightbox-figure")) close();
  });
  document.addEventListener("keydown", onKey, true);
  paint();
}

async function loadExports() {
  const box = el("exportsBox");
  if (!box) return;
  try {
    const data = await api("/api/exports");
    const exports = data.exports || [];
    if (!exports.length) {
      box.innerHTML = `<p class="muted" style="font-size:12.5px">${esc(t("backups.no_exports"))}</p>`;
      return;
    }
    box.innerHTML = `
      <table class="installed-table">
        <thead><tr><th>${esc(t("common.name"))}</th><th>${esc(t("backups.size"))}</th><th>${esc(t("backups.created"))}</th><th></th></tr></thead>
        <tbody>${exports.map((item) => `
          <tr>
            <td class="filename">${esc(item.file)}</td>
            <td class="muted">${esc(fmtSize(item.size))}</td>
            <td class="muted">${esc(fmtDate(item.modified))}</td>
            <td style="text-align:right"><a class="btn btn-sm" href="/api/export/download?file=${encodeURIComponent(item.file)}">${esc(t("backups.download"))}</a></td>
          </tr>`).join("")}</tbody>
      </table>`;
  } catch (err) {
    box.innerHTML = `<p class="hint">${esc(err.message)}</p>`;
  }
}

/* ================================================================== language */
function applyTheme() {
  const ui = (S.boot && S.boot.config && S.boot.config.ui) || {};
  document.documentElement.dataset.theme = ui.glass ? "glass" : "classic";
  const accents = accentsFromUi(ui);
  applyAccentVars(derivePalette(accents.left), "left");
  applyAccentVars(derivePalette(accents.right), "right");
}

function applyLanguage(lang, translations, languages) {
  S.lang = lang;
  S.dict = translations || {};
  if (languages) S.boot.languages = languages;
  document.documentElement.lang = lang;
  document.title = t("app.name");
  applyTheme();
  applyStaticTranslations();
  renderBrandAccount();
  renderLangSwitch();
  renderView();
  renderDock();
}

function applyStaticTranslations() {
  qsa("[data-i18n]").forEach((node) => {
    const key = node.getAttribute("data-i18n");
    const text = t(key);
    if (text && text !== key) node.textContent = text;
  });
  qsa("[data-icon]").forEach((node) => {
    if (!node.innerHTML.trim()) node.innerHTML = svg(node.dataset.icon, 18);
  });
}

function renderLangSwitch() {
  const host = el("langSwitch");
  if (!host) return;
  const languages = (S.boot && S.boot.languages) || [];
  const signature = languages.map((lang) => lang.code).join("|");
  if (host.dataset.signature !== signature) {
    // Пересоздаём кнопки только при смене набора языков: иначе бегунок
    // темы не сможет плавно переехать на выбранный язык.
    host.dataset.signature = signature;
    host.innerHTML = languages.map((lang) => `
      <button data-lang="${esc(lang.code)}" title="${esc(lang.native)}">${esc(lang.code)}</button>`).join("");
    qsa("[data-lang]", host).forEach((btn) => {
      btn.addEventListener("click", async () => {
        const code = btn.dataset.lang;
        if (code === S.lang) return;
        try {
          const data = await api("/api/settings/language", { method: "POST", body: { language: code } });
          applyLanguage(data.language, data.translations, data.languages);
        } catch (err) { toast("error", t("common.error"), err.message); }
      });
    });
  }
  qsa("[data-lang]", host).forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.lang === S.lang);
  });
  enhanceSegmented(document);
}

/* ================================================================== boot */
async function init() {
  applyStaticTranslations();
  try { S.dockMinimized = localStorage.getItem("ml.dock.minimized") === "1"; } catch (err) { /* ignore */ }
  qsa(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => navigate(btn.dataset.view));
  });
  document.addEventListener("click", () => {
  qsa(".dropdown").forEach((d) => d.remove());
  qsa(".profile-card.menu-open").forEach((card) => card.classList.remove("menu-open"));
});
  el("brandMark")?.addEventListener("click", openAccountSwitcher);

  try {
    const boot = await api("/api/bootstrap");
    S.boot = boot;
    S.lang = boot.language;
    S.dict = boot.translations || {};
    applyTheme();
    S.profiles = boot.profiles || [];
    S.accounts = boot.accounts || [];
    S.running = boot.running || {};
    document.documentElement.lang = boot.language;
    document.title = boot.app ? boot.app.name : "ML Launcher";

    el("rootPath").textContent = boot.app.root;
    el("rootPath").title = boot.app.root;
    el("rootPath").addEventListener("click", async () => {
      try { await api("/api/folder", { method: "POST", body: {} }); } catch (err) { /* ignore */ }
    });

    applyStaticTranslations();
    renderBrandAccount();
    renderLangSwitch();
    navigate("profiles");
    (boot.tasks || []).forEach(trackTask);
    startPolling();
    startRunningPoll();
    S.update = boot.update || {};
    if (S.update.supported && S.update.auto_check && S.update.repo) {
      // Не задерживаем старт: проверяем релиз через секунду после отрисовки.
      setTimeout(() => checkForUpdates(false), 1500);
    }
  } catch (err) {
    el("view").innerHTML = `<div class="empty"><div class="empty-icon">${svg("alert", 34)}</div>
      <h3>${esc(t("common.error"))}</h3><p>${esc(err.message)}</p></div>`;
  }
}

document.addEventListener("DOMContentLoaded", init);
