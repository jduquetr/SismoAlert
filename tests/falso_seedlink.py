"""Servidor SeedLink falso para las pruebas (prueba_seedlink.py, prueba_acceso.py)."""
import io
import socket
import threading
import time

import numpy as np
from obspy import Trace, UTCDateTime


def registro(sta, canal, t, n=100):
    tr = Trace(np.arange(n, dtype="int32"))
    tr.stats.update({"network": "CM", "station": sta, "location": "00", "channel": canal,
                     "sampling_rate": 100.0, "starttime": t})
    b = io.BytesIO()
    tr.write(b, format="MSEED", reclen=512, encoding="STEIM2")
    return b.getvalue()[:512]


class Falso:
    """Servidor SeedLink de mentira: acepta solo las estaciones de `conocidas` y, tras END,
    manda `n` paquetes por estación y cierra. Guarda las órdenes que recibió en cada conexión."""

    def __init__(self, conocidas, n=3):
        self.conocidas, self.n = set(conocidas), n
        self.conexiones = []     # lista de listas de órdenes
        self.seq_inicial = 1     # el primer número de secuencia que manda
        self.rechaza_seq = False  # responde ERROR a "DATA <seq>"
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.addr = "127.0.0.1:%d" % self.srv.getsockname()[1]
        threading.Thread(target=self._aceptar, daemon=True).start()

    def _aceptar(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._atender, args=(c,), daemon=True).start()

    def _linea(self, f):
        return f.readline().decode().strip()

    def _atender(self, c):
        f = c.makefile("rb")
        ordenes, estaciones, actual = [], [], None
        self.conexiones.append(ordenes)
        try:
            while True:
                o = self._linea(f)
                if not o:
                    return
                ordenes.append(o)
                p = o.split()
                if p[0] == "HELLO":
                    c.sendall(b"SeedLink v3.1 (falso)\r\nPrueba\r\n")
                elif p[0] == "STATION":
                    actual = p[1] if p[1] in self.conocidas else None
                    c.sendall(b"OK\r\n" if actual else b"ERROR\r\n")
                elif p[0] == "SELECT":
                    c.sendall(b"OK\r\n" if actual and "ZZZ" not in p[1] else b"ERROR\r\n")
                elif p[0] == "DATA":
                    if len(p) > 1 and self.rechaza_seq:
                        c.sendall(b"ERROR\r\n")
                        continue
                    estaciones.append(actual)
                    c.sendall(b"OK\r\n")
                elif p[0] == "END":
                    seq = self.seq_inicial
                    t = UTCDateTime(2026, 12, 12)
                    for k in range(self.n):
                        for s in estaciones:
                            c.sendall(b"SL%06X" % seq + registro(s, "HHZ", t + k))
                            seq += 1
                    time.sleep(0.2)
                    c.close()
                    return
        except OSError:
            return
