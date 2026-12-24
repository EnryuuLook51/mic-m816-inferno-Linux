#!/usr/bin/env python3
"""inferno-dpi: lee y cambia el DPI del Micronics Inferno MIC M816 (30fa:1040)."""

import argparse
import contextlib
import ctypes
import fcntl
import glob
import json
import os
import select
import socket
import subprocess
import sys
import time

HID_ID = "000030FA:00001040"
ID_BYTES = bytes([0x40, 0x10, 0xFA, 0x30])  # PID y VID, tal como están en la memoria
HIDIOCSFEAT = 0xC0084806  # informe de 8 bytes
HIDIOCGFEAT = 0xC0084807
STAGES = 6
DPI_PAGE = 0x10  # [3] quinto bit de cada código, [5..7] dos códigos de 4 bits por byte
CUSTOM = 6  # nivel reservado para los DPI que no están en los niveles 1 a 5
CHOICES = [400, 800, 1000, 1200, 1400, 1600, 1800, 2000, 2200]
PAGE = 0x18  # [0] nivel activo, [1] máscara de niveles habilitados
DUMP_SIZE = 0x40

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "inferno-dpi")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or CONFIG


class MouseError(Exception):
    pass


def find_device():
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(node + "/device/uevent") as f:
                if HID_ID not in f.read().upper():
                    continue
            with open(node + "/device/report_descriptor", "rb") as f:
                if b"\x85\x07" in f.read():  # solo la interfaz con el informe 7
                    return "/dev/" + os.path.basename(node)
        except OSError:
            continue
    raise MouseError("No encuentro el mouse 30fa:1040. ¿Está conectado?")


class HidTransport:
    def __init__(self, path=None):
        self.path = path or find_device()
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise MouseError(f"Sin permiso para {self.path}. Instala la regla udev (ver README).") from None

    def set_feature(self, data):
        fcntl.ioctl(self.fd, HIDIOCSFEAT, bytearray(data), True)

    def get_feature(self):
        buf = bytearray([7] + [0] * 7)
        fcntl.ioctl(self.fd, HIDIOCGFEAT, buf, True)
        return bytes(buf)

    def close(self):
        os.close(self.fd)


@contextlib.contextmanager
def lock():
    """Evita que dos procesos mezclen sus órdenes."""
    os.makedirs(RUNTIME, exist_ok=True)
    with open(os.path.join(RUNTIME, "inferno-dpi.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


class Mouse:
    def __init__(self, transport, delay=0.003, read_delay=0.001):
        self.t = transport
        self.delay = delay
        self.read_delay = min(delay, read_delay)  # medido: 0,5 ms aún lee bien, 0 ms falla

    def _mem(self, flags, addr, index=0, value=0, tail=0, delay=None):
        self.t.set_feature([7, 0x18, flags, index, addr & 0xFF, addr >> 8, value, tail])
        time.sleep(self.delay if delay is None else delay)

    def read(self, addr, count=1):
        out = bytearray()
        for a in range(addr, addr + count):
            for flags in (0x03, 0x00, 0x05):
                self._mem(flags, a, delay=self.read_delay)
            out.append(self.t.get_feature()[1])
            self._mem(0x00, a, delay=self.read_delay)
        return bytes(out)

    def check(self):
        """Confirma que la memoria tiene el formato esperado antes de escribir."""
        header = self.read(0, 8)
        if header[0] >> 4 != 0x5 or ID_BYTES not in header:
            raise MouseError(f"Memoria no reconocida ({header.hex(' ')}). No escribo nada.")
        page = self.read(PAGE, 8)
        if page[0] & 0xF8 != 0x18 or page[0] & 7 >= STAGES or not page[1] & 0x3F:
            raise MouseError(f"Bloque de DPI no reconocido ({page.hex(' ')}). No escribo nada.")
        if self.read(PAGE, 8) != page:
            raise MouseError("Dos lecturas seguidas no coinciden. No escribo nada.")
        return page

    def status(self):
        page = self.check()
        codes = decode(self.read(DPI_PAGE, 8))
        stage = (page[0] & 7) + 1
        return {
            "stage": stage,
            "dpi": to_dpi(codes[stage - 1]),
            "stages": [to_dpi(c) for c in codes],
            "enabled": [i + 1 for i in range(STAGES) if page[1] >> i & 1],
        }

    def _write_page(self, addr, old, new):
        if new == old:
            return
        for i, value in enumerate(new):
            self._mem(0x03, addr, i, value, 7)
        time.sleep(self.delay * 2)
        self._mem(0x09, addr, tail=7)
        time.sleep(self.delay * 2)
        self._mem(0x00, addr)
        time.sleep(self.delay * 2)
        got = self.read(addr, 8)
        if got != new:
            raise MouseError(f"Verificación fallida: esperaba {new.hex(' ')}, leí {got.hex(' ')}.")

    def set_dpi(self, dpi):
        if dpi not in CHOICES:
            raise MouseError(f"DPI no disponible. Opciones: {', '.join(map(str, CHOICES))}")
        page = self.check()
        values = self.read(DPI_PAGE, 8)
        fixed = [to_dpi(c) for c in decode(values)[:CUSTOM - 1]]
        stage = next((i + 1 for i, d in enumerate(fixed) if d == dpi and page[1] >> i & 1), CUSTOM)
        mask = page[1] & ~(1 << CUSTOM - 1)
        if stage == CUSTOM:
            if self.read(DPI_PAGE, 8) != values:
                raise MouseError("Dos lecturas seguidas no coinciden. No escribo nada.")
            mask |= 1 << CUSTOM - 1
            new = bytearray(values)
            new[3] &= ~(1 << CUSTOM - 1)
            new[7] = new[7] & 0xF0 | dpi // 200
            self._write_page(DPI_PAGE, values, bytes(new))
            values = bytes(new)
        self._write_page(PAGE, page, bytes([0x18 | stage - 1, mask]) + page[2:])
        # Se confirma siempre: los botones pueden haber cambiado el nivel sin tocar la memoria.
        self._mem(0x10, 0)
        self._mem(0x00, 0)
        self.t.set_feature([7, 0x20, 0, 0, 0, 0, 0, 0])
        time.sleep(self.delay * 7)
        return {"stage": stage, "dpi": dpi, "stages": [to_dpi(c) for c in decode(values)]}


def decode(b):
    low = [b[5] >> 4, b[5] & 15, b[6] >> 4, b[6] & 15, b[7] >> 4, b[7] & 15]
    return [c | (b[3] >> i & 1) << 4 for i, c in enumerate(low)]


def to_dpi(code):
    """Códigos 1 a 12: pasos de 200. None si no se conoce."""
    return code * 200 if 1 <= code <= 12 else {13: 3200, 14: 4000, 15: 4800}.get(code)


def parse_event(data):
    """Informe 6: nivel activo que avisa el mouse al pulsar un botón de DPI."""
    if len(data) >= 3 and data[0] == 6 and data[2] & 7 < STAGES:
        return (data[2] & 7) + 1
    return None


def step(current, delta):
    if current not in CHOICES:
        return CHOICES[0]
    return CHOICES[(CHOICES.index(current) + delta) % len(CHOICES)]


def load_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def state_path():
    return os.path.join(RUNTIME, "inferno-dpi", "state.json")


def waybar_line(state):
    if state is None:
        return json.dumps({"text": "", "class": "disconnected"})
    dpi = state.get("dpi")
    text = str(dpi) if dpi else f"N{state.get('stage')}"
    return json.dumps({"text": text, "tooltip": f"Mouse: {text} DPI\nClic: elegir · Derecho: siguiente · Central: anterior",
                       "class": "connected"}, ensure_ascii=False)


def emit(line):
    print(line, flush=True)


def wait(*fds):
    """Duerme, sin gastar CPU, hasta que haya datos. Avisa si Waybar se cerró."""
    p = select.poll()
    p.register(sys.stdout.fileno(), 0)
    for fd in fds:
        p.register(fd, select.POLLIN)
    ready = {fd for fd, _ in p.poll()}
    if sys.stdout.fileno() in ready:
        raise BrokenPipeError
    return ready


def watch_state():
    """inotify sobre la carpeta del estado: despierta cuando otro proceso cambia el DPI."""
    folder = os.path.dirname(state_path())
    os.makedirs(folder, exist_ok=True)
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0 or libc.inotify_add_watch(fd, os.fsencode(folder), 0x80) < 0:  # IN_MOVED_TO
        raise OSError(ctypes.get_errno(), "inotify no disponible")
    return fd


def watch_devices():
    """Avisos del kernel al conectar o desconectar dispositivos."""
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK, 15)
    s.bind((0, 1))
    return s


def drain(sock):
    while True:
        try:
            sock.recv(65536)
        except BlockingIOError:
            return
        except OSError:  # cola desbordada: hubo muchos avisos
            continue


def follow(transport, changes, show):
    """Muestra el DPI mientras el mouse siga conectado."""
    with lock():
        st = Mouse(transport).status()
    state = {k: st[k] for k in ("stage", "dpi", "stages")}
    while True:
        show(state)
        ready = wait(transport.fd, changes)
        if changes in ready:
            os.read(changes, 4096)
            state = load_json(state_path()) or state
        if transport.fd in ready:
            event = parse_event(os.read(transport.fd, 64))
            if event and event != state["stage"]:
                state = {**state, "stage": event, "dpi": state["stages"][event - 1]}
                save_json(state_path(), state)


def waybar():
    """Emite una línea JSON cuando cambia el DPI; vacía si el mouse no está conectado."""
    last = None

    def show(state):
        nonlocal last
        line = waybar_line(state)
        if line != last:
            emit(line)
            last = line

    changes, devices = watch_state(), watch_devices()
    while True:
        transport = None
        drain(devices)
        try:
            transport = HidTransport()
            follow(transport, changes, show)
        except BrokenPipeError:
            os._exit(0)
        except (MouseError, OSError):
            if transport:
                transport.close()
            show(None)
            try:
                wait(devices.fileno())
            except BrokenPipeError:
                os._exit(0)
            time.sleep(1)  # deja que udev termine de dar los permisos


def ask(current):
    """Menú de rofi; devuelve None si se cancela."""
    row = str(CHOICES.index(current)) if current in CHOICES else "0"
    r = subprocess.run(["rofi", "-dmenu", "-p", "DPI", "-no-custom", "-l", str(len(CHOICES)),
                        "-a", row, "-selected-row", row],
                       input="\n".join(map(str, CHOICES)), capture_output=True, text=True)
    return int(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def main(argv=None):
    p = argparse.ArgumentParser(prog="inferno-dpi", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="muestra el DPI guardado en el mouse")
    sub.add_parser("backup", help="guarda una copia de los primeros 64 bytes de su memoria")
    sub.add_parser("next", help="pasa al DPI siguiente")
    sub.add_parser("prev", help="pasa al DPI anterior")
    sub.add_parser("menu", help="elige el DPI en un menú de rofi")
    sub.add_parser("waybar", help="salida continua para Waybar")
    s = sub.add_parser("set", help="elige un DPI")
    s.add_argument("dpi", type=int, choices=CHOICES)
    a = p.parse_args(argv)

    if a.cmd == "waybar":
        return waybar()
    target = getattr(a, "dpi", None)
    if a.cmd == "menu":
        target = ask(load_json(state_path()).get("dpi"))
        if target is None:
            return

    with lock():
        transport = HidTransport()
        try:
            mouse = Mouse(transport)
            if a.cmd == "backup":
                mouse.check()
                data = mouse.read(0, DUMP_SIZE)
                path = os.path.join(CONFIG, time.strftime("backup-%Y%m%d-%H%M%S.json"))
                save_json(path, {"bytes": data.hex(" ")})
                print(path)
                return
            if a.cmd == "status":
                st = mouse.status()
                print(f"DPI {st['dpi'] or 'desconocido'} (nivel {st['stage']})")
                print("Niveles activos:", *(f"{i}={st['stages'][i - 1]}" for i in st["enabled"]))
                return
            if not glob.glob(os.path.join(CONFIG, "backup-*.json")):
                raise MouseError("Primero crea una copia de seguridad: inferno-dpi backup")
            if target is None:
                live = load_json(state_path()).get("dpi") or mouse.status()["dpi"]
                target = step(live, 1 if a.cmd == "next" else -1)
            st = mouse.set_dpi(target)
            save_json(state_path(), st)
            print(f"DPI {st['dpi']}")
        finally:
            transport.close()


if __name__ == "__main__":
    try:
        main()
    except (MouseError, OSError) as e:
        sys.exit(f"inferno-dpi: {e}")
    except KeyboardInterrupt:
        sys.exit(130)
