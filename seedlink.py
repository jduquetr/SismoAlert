"""Cliente SeedLink 3.1 mínimo (el de ObsPy falla con servidores RingServer 4).

Pensado para una red grande (la del SGC, ~180 estaciones, por una sola conexión):
- Una estación o un canal que el servidor rechaza no tumba la conexión: se anota en
  `rechazadas` y se sigue con las demás. Si el servidor no acepta ninguna, sí falla.
- Al reconectar se pide a cada estación desde el número de secuencia siguiente al último que
  llegó, así un corte corto no deja hueco (un hueco hace que el detector descarte su señal y
  tarde ~35 s en volver a estar listo). Si el corte duró más de RESUME_MAX_S o el servidor ya
  no tiene ese paquete, se pide en vivo, para no reprocesar minutos de señal vieja como si
  fueran de ahora.
Por eso el cliente debe vivir entre reconexiones: se crea una vez y se vuelve a llamar run().
"""
import io
import logging
import socket
import time

from obspy import read

log = logging.getLogger("sismos")

SEQ_MODULO = 0x1000000  # el número de secuencia son 6 dígitos hexadecimales
RESUME_MAX_S = 120      # más de este corte: no se reanuda, se pide en vivo


class SeedLinkClient:
    RECORD = 512
    HEADER = 8  # "SL" + número de secuencia en hexadecimal

    def __init__(self, server, streams, on_trace, timeout=120, on_estado=None):
        host, port = server.split(":")
        self.addr = (host, int(port))
        self.streams = streams  # [(red, estación, selector)]
        self.on_trace = on_trace
        self.on_estado = on_estado or (lambda msg: log.info(msg))
        self.timeout = timeout
        self.sock = None
        self.seq = {}            # (red, estación) -> último número de secuencia recibido
        self.rechazadas = {}     # (red, estación) -> motivo, de la última negociación
        self.aceptadas = []      # estaciones que el servidor aceptó, de la última negociación
        self.ultimo_dato = None  # hora (reloj local) del último paquete recibido

    def _cmd(self, text, expect_ok=True):
        self.sock.sendall(text.encode("ascii") + b"\r\n")
        if not expect_ok:
            return None
        resp = self._readline()
        if resp not in ("OK",):
            raise ConnectionError(f"'{text}' -> {resp}")
        return resp

    def _intentar(self, text):
        """Manda una orden y devuelve (True, "") si el servidor dice OK, o (False, respuesta)."""
        try:
            self._cmd(text)
            return True, ""
        except ConnectionError as e:
            if "conexión cerrada" in str(e):
                raise
            return False, str(e)

    def _readline(self):
        buf = b""
        while not buf.endswith(b"\r\n"):
            c = self.sock.recv(1)
            if not c:
                raise ConnectionError("conexión cerrada")
            buf += c
        return buf.decode("ascii", "replace").strip()

    def _recv_exact(self, n):
        data = bytearray()
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("conexión cerrada por el servidor")
            data.extend(chunk)
        return bytes(data)

    def _reanuda(self, clave):
        """Número de secuencia desde el que pedir esa estación, o None para pedirla en vivo."""
        if clave not in self.seq or self.ultimo_dato is None:
            return None
        if time.time() - self.ultimo_dato > RESUME_MAX_S:
            return None
        return (self.seq[clave] + 1) % SEQ_MODULO

    def _negociar(self):
        self.rechazadas, self.aceptadas = {}, []
        for net, sta, sel in self.streams:
            clave = (net, sta)
            ok, motivo = self._intentar(f"STATION {sta} {net}")
            if ok:
                ok, motivo = self._intentar(f"SELECT {sel}.D")
            if not ok:
                self.rechazadas[clave] = motivo
                continue
            seq = self._reanuda(clave)
            ok = False
            if seq is not None:
                ok, _ = self._intentar(f"DATA {seq:06X}")
            if not ok:  # primera vez, corte largo o el servidor ya no tiene ese paquete
                self.seq.pop(clave, None)
                ok, motivo = self._intentar("DATA")
            if ok:
                self.aceptadas.append(sta)
            else:
                self.rechazadas[clave] = motivo
        if not self.aceptadas:
            raise ConnectionError(f"el servidor no aceptó ninguna de las {len(self.streams)} estaciones")
        if self.rechazadas:
            lista = ", ".join(f"{s}" for _, s in sorted(self.rechazadas))
            self.on_estado(f"SeedLink {self.addr[0]}: {len(self.aceptadas)} estaciones aceptadas y "
                           f"{len(self.rechazadas)} rechazadas ({lista})")
        self._cmd("END", expect_ok=False)

    def run(self):
        self.sock = socket.create_connection(self.addr, timeout=30)
        self.sock.settimeout(self.timeout)
        try:
            self.sock.sendall(b"HELLO\r\n")
            banner = [self._readline(), self._readline()]
            log.info("SeedLink: %s", " / ".join(banner))
            self._negociar()
            while True:
                head = self._recv_exact(self.HEADER)
                if head[:2] != b"SL":
                    raise ConnectionError(f"encabezado inesperado {head!r}")
                rec = self._recv_exact(self.RECORD)
                if head[2:6] == b"INFO":
                    continue
                self.ultimo_dato = time.time()
                try:
                    st = read(io.BytesIO(rec), format="MSEED")
                    seq = int(head[2:8], 16)
                except Exception as e:
                    log.debug("registro no legible: %s", e)
                    continue
                for tr in st:
                    self.seq[(tr.stats.network, tr.stats.station)] = seq
                    self.on_trace(tr)
        finally:
            try:
                self.sock.sendall(b"BYE\r\n")
            except OSError:
                pass
            self.sock.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    t0 = time.time()
    n = {}

    def show(tr):
        n[tr.stats.station] = n.get(tr.stats.station, 0) + 1
        print(tr.id, tr.stats.endtime, f"{tr.stats.npts} muestras")
        if time.time() - t0 > 20:
            raise SystemExit(f"paquetes por estación: {n}")

    SeedLinkClient("rtserve.earthscope.org:18000",
                   [("CM", "HEL", "00HHZ"), ("CM", "RUS", "00HHZ")], show).run()
