"""Graba el contenido de cada diapositiva de presentacion.py en ppt_contenido.json (para hacer el .pptx)."""
import json
from pathlib import Path

from PIL import Image

import presentacion as P

AQUI = Path(__file__).parent


class Grabadora:
    def __init__(self, _):
        self.s = []
        self.n = 0

    def portada(self, titulo, sub, linea):
        self.s.append({"tipo": "portada", "titulo": titulo, "sub": sub, "linea": linea})

    def separador(self, numero, titulo, sub):
        self.s.append({"tipo": "separador", "numero": numero, "titulo": titulo, "sub": sub})

    def grafico(self, titulo, img, seccion="", puntos=None, fuente="", lado=0):
        w, h = Image.open(img).size
        self.s.append({"tipo": "grafico", "titulo": titulo, "seccion": seccion, "img": str(Path(img).resolve()),
                       "iw": w, "ih": h, "puntos": puntos or [], "fuente": fuente, "lado": lado})

    def texto(self, titulo, items, seccion="", fuente=""):
        self.s.append({"tipo": "texto", "titulo": titulo, "seccion": seccion,
                       "puntos": [i[1] if isinstance(i, tuple) else i for i in items], "fuente": fuente})

    def tabla(self, titulo, filas, anchos, seccion="", fuente="", nota="", resaltar=()):
        self.s.append({"tipo": "tabla", "titulo": titulo, "seccion": seccion, "filas": filas, "anchos": anchos,
                       "fuente": fuente, "nota": nota})

    def guardar(self):
        json.dump(self.s, open(AQUI / "ppt_contenido.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(len(self.s), "diapositivas grabadas")


P.Deck = Grabadora
P.main = P.main  # noqa
if __name__ == "__main__":
    try:
        P.main()
    except AttributeError:
        raise
