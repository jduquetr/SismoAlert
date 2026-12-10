// Arma SismoAlert_presentacion.pptx desde ppt_contenido.json (lo graba ppt_contenido.py).
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");

const AQUI = __dirname;
const S = JSON.parse(fs.readFileSync(path.join(AQUI, "ppt_contenido.json"), "utf8"));
const SALIDA = path.join(AQUI, "SismoAlert_presentacion.pptx");

const THEME = {
  name: "SismoAlert",
  headFontFace: "Arial",
  bodyFontFace: "Arial",
  colors: {
    dk1: "191919", lt1: "FFFFFF", dk2: "0F4A96", lt2: "F3F7FC",
    accent1: "257DE0", accent2: "F47230", accent3: "00B894", accent4: "F2A600",
    accent5: "666666", accent6: "006C10", hlink: "1B64BE", folHlink: "6A4CE2",
  },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13,333 × 7,5 in
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "SismoAlert: lo que hemos hecho (oct–dic 2026)";
pres.author = "SismoAlert";
const C = pres.SchemeColor;
const W = 13.333, H = 7.5, M = 0.5;

// ------------------------------------------------------------------ diseños
pres.defineSlideMaster({
  title: "PORTADA",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M + 0.3, y: 2.6, w: 11.5, h: 1.1, fontSize: 54, bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "sub", type: "body", x: M + 0.3, y: 3.8, w: 11.5, h: 0.7, fontSize: 24, color: C.background1, valign: "top", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "linea", type: "body", x: M + 0.3, y: 6.3, w: 11.5, h: 0.5, fontSize: 14, color: "CCE3FD", valign: "middle", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "SEPARADOR",
  background: { color: C.background2 },
  objects: [
    { placeholder: { options: { name: "numero", type: "body", x: M + 0.3, y: 1.9, w: 3, h: 1.3, fontSize: 80, bold: true, color: C.accent1, valign: "bottom", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: M + 0.3, y: 3.3, w: 12, h: 1.3, fontSize: 36, bold: true, color: C.text1, valign: "top", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "sub", type: "body", x: M + 0.3, y: 4.75, w: 10.5, h: 1.4, fontSize: 18, color: C.accent5, valign: "top", margin: 0 }, text: "" } },
  ],
  slideNumber: { x: W - M - 0.6, y: H - 0.42, w: 0.6, h: 0.3, fontSize: 9, color: C.accent5, align: "right" },
});
pres.defineSlideMaster({
  title: "CONTENIDO",
  background: { color: C.background1 },
  objects: [
    { placeholder: { options: { name: "seccion", type: "body", x: M, y: 0.32, w: 12, h: 0.3, fontSize: 11, bold: true, color: C.accent1, valign: "middle", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: M, y: 0.62, w: W - 2 * M, h: 0.6, fontSize: 28, bold: true, color: C.text1, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: "SismoAlert · lo que hemos hecho · diciembre de 2026", options: { x: M, y: H - 0.42, w: 8, h: 0.3, fontSize: 9, color: C.accent5, margin: 0 } } },
  ],
  slideNumber: { x: W - M - 0.6, y: H - 0.42, w: 0.6, h: 0.3, fontSize: 9, color: C.accent5, align: "right" },
});

// ------------------------------------------------------------------ texto con <b>, <i>, <font color>
function corridas(html, base = {}) {
  const out = [];
  const pila = [{ ...base }];
  const re = /<(\/?)(b|i|font)([^>]*)>/g;
  let k = 0, m;
  const empujar = (t) => { if (t) out.push({ text: t.replace(/&amp;/g, "&"), options: { ...pila[pila.length - 1] } }); };
  while ((m = re.exec(html))) {
    empujar(html.slice(k, m.index));
    k = re.lastIndex;
    if (m[1]) { if (pila.length > 1) pila.pop(); continue; }
    const top = { ...pila[pila.length - 1] };
    if (m[2] === "b") top.bold = true;
    if (m[2] === "i") top.italic = true;
    if (m[2] === "font") { const c = /color='#?([0-9a-fA-F]{6})'/.exec(m[3]); if (c) top.color = c[1].toUpperCase(); }
    pila.push(top);
  }
  empujar(html.slice(k));
  return out;
}

function vinetas(puntos, tam) {
  const runs = [];
  puntos.forEach((p, i) => {
    const r = corridas(p);
    r[0].options = { ...r[0].options, bullet: { indent: 14 }, paraSpaceAfter: 6 };
    if (i < puntos.length - 1) r[r.length - 1].options = { ...r[r.length - 1].options, breakLine: true };
    runs.push(...r);
  });
  return runs;
}

// líneas aproximadas que ocupa un texto a cierto ancho (Arial, promedio 0,52 em por carácter)
function lineas(txt, anchoIn, pt) {
  const limpio = txt.replace(/<[^>]+>/g, "");
  const porLinea = Math.floor(anchoIn * 72 / (pt * 0.5));
  return Math.max(1, Math.ceil(limpio.length / porLinea));
}

function imagen(sl, it, x, y, w, h) {
  const s = Math.min(w / it.iw, h / it.ih);
  const dw = it.iw * s, dh = it.ih * s;
  sl.addImage({ path: it.img, x: x + (w - dw) / 2, y: y + (h - dh) / 2, w: dw, h: dh, altText: it.titulo });
}

function fuente(sl, it) {
  if (it.fuente) sl.addText("Fuente: " + it.fuente, { x: M, y: H - 0.78, w: W - 2 * M, h: 0.3, fontSize: 10, color: C.accent5, margin: 0, isTextBox: true, valign: "middle" });
}

// ------------------------------------------------------------------ anexo: tablas largas en páginas de 19 filas
const POR = 19;
const S2 = [];
for (const it of S) {
  if (it.tipo !== "tabla") { S2.push(it); continue; }
  const base = it.titulo.split(" · ")[0];
  const prev = S2[S2.length - 1];
  if (prev && prev.tipo === "tabla" && prev.base === base) prev.filas.push(...it.filas.slice(1));
  else S2.push({ ...it, base, filas: [...it.filas] });
}
const S3 = [];
for (const it of S2) {
  if (it.tipo !== "tabla" || it.filas.length - 1 <= 21) { if (it.base) it.titulo = it.base; S3.push(it); continue; }
  const cab = it.filas[0], cuerpo = it.filas.slice(1), n = Math.ceil(cuerpo.length / POR);
  for (let i = 0; i < n; i++) S3.push({ ...it, titulo: `${it.base} · ${i + 1}/${n}`, filas: [cab, ...cuerpo.slice(i * POR, (i + 1) * POR)] });
}

// ------------------------------------------------------------------ diapositivas
let seccion = "Inicio";
pres.addSection({ title: seccion });
const ARRIBA = 1.4, ABAJO_F = H - 0.85, ABAJO = H - 0.5;

for (const it of S3) {
  if (it.tipo === "portada") {
    const sl = pres.addSlide({ masterName: "PORTADA", sectionTitle: seccion });
    sl.addText(it.titulo, { placeholder: "title" });
    sl.addText(it.sub, { placeholder: "sub" });
    sl.addText(it.linea, { placeholder: "linea" });
    continue;
  }
  if (it.tipo === "separador") {
    seccion = `${it.numero}. ${it.titulo}`;
    pres.addSection({ title: seccion });
    const sl = pres.addSlide({ masterName: "SEPARADOR", sectionTitle: seccion });
    sl.addText(it.numero, { placeholder: "numero" });
    sl.addText(it.titulo, { placeholder: "title" });
    sl.addText(corridas(it.sub), { placeholder: "sub" });
    continue;
  }
  if (it.seccion && /^(Resumen|Próximos pasos|Anexo)/.test(it.seccion) && seccion !== it.seccion.split(" ·")[0]) {
    seccion = it.seccion.split(" ·")[0];
    pres.addSection({ title: seccion });
  }
  const sl = pres.addSlide({ masterName: "CONTENIDO", sectionTitle: seccion });
  if (it.seccion) sl.addText(it.seccion.toUpperCase(), { placeholder: "seccion" });
  sl.addText(it.titulo, { placeholder: "title" });
  const fin = it.fuente ? ABAJO_F : ABAJO;

  if (it.tipo === "grafico") {
    const pts = it.puntos || [];
    if (pts.length && it.lado) {
      const wt = W * 0.3;
      imagen(sl, it, M, ARRIBA, W - 2 * M - wt - 0.3, fin - ARRIBA - 0.1);
      sl.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: W - M - wt, y: ARRIBA, w: wt, h: fin - ARRIBA - 0.1, fill: { color: C.background2 }, line: { type: "none" }, rectRadius: 0.12, objectName: "Comentario" });
      sl.addText(vinetas(pts), { x: W - M - wt + 0.2, y: ARRIBA + 0.2, w: wt - 0.4, h: fin - ARRIBA - 0.5, fontSize: 14, color: C.text1, valign: "top", isTextBox: true, margin: 0 });
    } else if (pts.length) {
      const ht = pts.reduce((a, p) => a + lineas(p, W - 2 * M - 0.3, 14) * 0.25 + 0.09, 0) + 0.12;
      imagen(sl, it, M, ARRIBA, W - 2 * M, fin - ARRIBA - ht - 0.12);
      sl.addText(vinetas(pts), { x: M, y: fin - ht, w: W - 2 * M, h: ht, fontSize: 14, color: C.text1, valign: "top", isTextBox: true, margin: 0 });
    } else {
      imagen(sl, it, M, ARRIBA, W - 2 * M, fin - ARRIBA - 0.1);
    }
  } else if (it.tipo === "texto") {
    const n = it.puntos.length, gap = 0.18, alto = (fin - ARRIBA - 0.2 - gap * (n - 1)) / n;
    it.puntos.forEach((p, i) => {
      const y = ARRIBA + 0.1 + i * (alto + gap);
      sl.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: M, y, w: W - 2 * M, h: alto, fill: { color: C.background2 }, line: { type: "none" }, rectRadius: 0.1, objectName: `Paso ${i + 1}` });
      sl.addShape(pres.shapes.OVAL, { x: M + 0.2, y: y + (alto - 0.48) / 2, w: 0.48, h: 0.48, fill: { color: C.accent1 }, line: { type: "none" }, objectName: `Número ${i + 1}` });
      sl.addText(String(i + 1), { x: M + 0.2, y: y + (alto - 0.48) / 2, w: 0.48, h: 0.48, fontSize: 16, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true });
      sl.addText(corridas(p), { x: M + 0.9, y, w: W - 2 * M - 1.1, h: alto, fontSize: 16, color: C.text1, valign: "middle", margin: 0, isTextBox: true });
    });
  } else if (it.tipo === "tabla") {
    const total = it.anchos.reduce((a, b) => a + b, 0);
    const colW = it.anchos.map((a) => (a / total) * (W - 2 * M));
    const filas = it.filas.map((f, i) => f.map((c) => ({
      text: corridas(String(c), i === 0 ? { bold: true } : {}),
      options: i === 0 ? { fill: { color: C.background2 }, bold: true } : {},
    })));
    const altoFila = 0.235;
    sl.addTable(filas, { x: M, y: ARRIBA, w: W - 2 * M, colW, rowH: altoFila, fontSize: 10, color: C.text1, valign: "middle", margin: [1, 4, 1, 4], border: { type: "solid", pt: 0.5, color: "E7E7E7" } });
    if (it.nota) sl.addText(corridas(it.nota), { x: M, y: ARRIBA + altoFila * it.filas.length + 0.12, w: W - 2 * M, h: 0.5, fontSize: 10, color: C.accent5, valign: "top", margin: 0, isTextBox: true });
  }
  fuente(sl, it);
}

(async () => {
  await pres.writeFile({ fileName: SALIDA });
  await applyTheme(SALIDA, THEME);
  console.log("->", SALIDA);
})();
