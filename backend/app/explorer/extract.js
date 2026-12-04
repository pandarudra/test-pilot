// Runs inside the page under test. Returns a JSON string inventory of the page.
// Selectors are generated here so the execution engine can target elements later
// without relying on snapshot refs (which go stale after navigation).
(() => {
  const MAX = 60;
  const clean = (s, n = 200) => (s || "").replace(/\s+/g, " ").trim().slice(0, n);
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== "hidden" && st.display !== "none";
  };
  const cssEscape = (v) => (window.CSS && CSS.escape ? CSS.escape(v) : v.replace(/[^\w-]/g, "\\$&"));
  const selectorFor = (el) => {
    if (el.id && document.querySelectorAll("#" + cssEscape(el.id)).length === 1) return "#" + cssEscape(el.id);
    const tag = el.tagName.toLowerCase();
    for (const attr of ["data-testid", "name", "aria-label", "href", "type"]) {
      const v = el.getAttribute(attr);
      if (!v || v.length > 120) continue;
      const sel = `${tag}[${attr}="${v.replace(/"/g, '\\"')}"]`;
      if (document.querySelectorAll(sel).length === 1) return sel;
    }
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== document.body && parts.length < 6) {
      const t = node.tagName.toLowerCase();
      const sibs = Array.from(node.parentElement ? node.parentElement.children : []).filter((c) => c.tagName === node.tagName);
      parts.unshift(sibs.length > 1 ? `${t}:nth-of-type(${sibs.indexOf(node) + 1})` : t);
      if (node.id) { parts[0] = "#" + cssEscape(node.id); break; }
      node = node.parentElement;
    }
    return parts.join(" > ");
  };
  const labelFor = (el) => {
    if (el.labels && el.labels.length) return clean(el.labels[0].innerText, 120);
    return clean(el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.name || "", 120);
  };
  const field = (el) => ({
    selector: selectorFor(el),
    tag: el.tagName.toLowerCase(),
    type: (el.getAttribute("type") || (el.tagName === "SELECT" ? "select" : el.tagName === "TEXTAREA" ? "textarea" : "text")).toLowerCase(),
    name: el.name || "",
    label: labelFor(el),
    required: !!el.required,
    minlength: el.minLength > 0 ? el.minLength : null,
    maxlength: el.maxLength > 0 ? el.maxLength : null,
    pattern: el.getAttribute("pattern"),
    min: el.getAttribute("min"),
    max: el.getAttribute("max"),
    visible: visible(el),
  });
  const FIELD_SEL = "input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=image]), textarea, select";

  const headings = Array.from(document.querySelectorAll("h1,h2,h3")).slice(0, MAX)
    .map((h) => ({ level: Number(h.tagName[1]), text: clean(h.innerText) })).filter((h) => h.text);

  const links = Array.from(document.querySelectorAll("a[href]")).slice(0, 1000).map((a) => ({
    href: a.href, text: clean(a.innerText || a.getAttribute("aria-label") || "", 120),
    selector: selectorFor(a), visible: visible(a),
    in_nav: !!a.closest("nav,header,[role=navigation]"),
  })).filter((l) => /^https?:/.test(l.href));

  const forms = Array.from(document.querySelectorAll("form")).slice(0, 20).map((f) => {
    const submit = f.querySelector("button[type=submit], input[type=submit], button:not([type])");
    return {
      selector: selectorFor(f),
      action: f.getAttribute("action") || "",
      method: (f.getAttribute("method") || "get").toLowerCase(),
      novalidate: f.noValidate,
      fields: Array.from(f.querySelectorAll(FIELD_SEL)).slice(0, 30).map(field),
      submit: submit ? { selector: selectorFor(submit), text: clean(submit.innerText || submit.value, 80) } : null,
    };
  });

  const buttons = Array.from(document.querySelectorAll("button, [role=button], input[type=submit], input[type=button]"))
    .slice(0, MAX).map((b) => ({
      selector: selectorFor(b), text: clean(b.innerText || b.value || b.getAttribute("aria-label"), 80),
      type: (b.getAttribute("type") || "button").toLowerCase(), disabled: !!b.disabled,
      visible: visible(b), in_form: !!b.closest("form"), in_nav: !!b.closest("nav,header,aside,[role=navigation],[role=menu],[role=menubar],[role=tablist]"),
    }));

  const inputs = Array.from(document.querySelectorAll(FIELD_SEL)).filter((el) => !el.closest("form"))
    .slice(0, MAX).map(field);

  const navs = Array.from(document.querySelectorAll("nav,[role=navigation],[role=menu],[role=menubar]")).slice(0, 10)
    .map((n) => ({ selector: selectorFor(n), label: clean(n.getAttribute("aria-label") || "", 80), items: n.querySelectorAll("a,button").length }));

  return JSON.stringify({
    url: location.href,
    title: document.title,
    lang: document.documentElement.lang || "",
    headings, links, forms, buttons, inputs, navs,
    text_sample: clean(document.body ? document.body.innerText : "", 1500),
    overflow_x: document.documentElement.scrollWidth > window.innerWidth + 1,
  });
})()
