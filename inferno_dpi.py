#!/usr/bin/env python3
"""inferno-dpi: lee y cambia el nivel de DPI del Micronics Inferno MIC M816 (30fa:1040)."""

import argparse
import contextlib
import fcntl
import glob
import json
import os
import select
import sys
import time

HID_ID = "000030FA:00001040"
ID_BYTES = bytes([0x40, 0x10, 0xFA, 0x30])  # PID y VID, tal como están en la memoria
HIDIOCSFEAT = 0xC0084806  # informe de 8 bytes
HIDIOCGFEAT = 0xC0084807
STAGES = 6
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
    def __init__(self, transport, delay=0.003):
        self.t = transport
        self.delay = delay

    def _mem(self, flags, addr, index=0, value=0, tail=0):
        self.t.set_feature([7, 0x18, flags, index, addr & 0xFF, addr >> 8, value, tail])
        time.sleep(self.delay)

    def read(self, addr, count=1):
        out = bytearray()
        for a in range(addr, addr + count):
            self._mem(0x03, a)
            self._mem(0x00, a)
            self._mem(0x05, a)
            out.append(self.t.get_feature()[1])
            self._mem(0x00, a)
        return bytes(out)

    def check(self):
        """Confirma que la memoria tiene el formato esperado antes de escribir."""
        if (self.t.get_feature()[6] >> 2) & 3:
            raise MouseError("El mouse usa un perfil distinto del 1; no está soportado.")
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
        return {
            "stage": (page[0] & 7) + 1,
            "enabled": [i + 1 for i in range(STAGES) if page[1] >> i & 1],
            "raw_dpi": list(self.read(0x10, 8)),
        }

    def set_stage(self, stage):
        page = self.check()
        if not 1 <= stage <= STAGES or not page[1] >> (stage - 1) & 1:
            raise MouseError(f"El nivel {stage} no existe o está deshabilitado.")
        if (page[0] & 7) + 1 == stage:
            return
        new = bytes([0x18 | stage - 1]) + page[1:]
        for i, value in enumerate(new):
            self._mem(0x03, PAGE, i, value, 7)
        time.sleep(self.delay * 2)
        self._mem(0x09, PAGE, tail=7)
        time.sleep(self.delay * 2)
        self._mem(0x00, PAGE)
        time.sleep(self.delay * 2)
        got = self.read(PAGE, 8)
        if got != new:
            raise MouseError(f"Verificación fallida: esperaba {new.hex(' ')}, leí {got.hex(' ')}.")
        self._mem(0x10, 0)
        self._mem(0x00, 0)
        self.t.set_feature([7, 0x20, 0, 0, 0, 0, 0, 0])
        time.sleep(self.delay * 7)


def parse_event(data):
    """Informe 6: nivel activo que avisa el mouse al pulsar un botón de DPI."""
    if len(data) >= 3 and data[0] == 6 and data[2] & 7 < STAGES:
        return (data[2] & 7) + 1
    return None


def step(current, enabled, delta):
    if current not in enabled:
        return enabled[0]
    return enabled[(enabled.index(current) + delta) % len(enabled)]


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


def config_path():
    return os.path.join(CONFIG, "config.json")


def state_path():
    return os.path.join(RUNTIME, "inferno-dpi.json")


def label(stage):
    """DPI medido por el usuario; si no lo ha medido, solo el número de nivel."""
    dpi = load_json(config_path()).get("dpi", {}).get(str(stage))
    return str(dpi) if dpi else f"N{stage}"


def waybar_line(stage):
    if stage is None:
        return json.dumps({"text": "", "class": "disconnected"})
    return json.dumps({"text": label(stage), "tooltip": f"Nivel {stage} de {STAGES} · DPI {label(stage)}",
                       "class": f"stage-{stage}"}, ensure_ascii=False)


def emit(line):
    print(line, flush=True)


def waybar():
    """Emite una línea JSON cada vez que cambia el nivel; se recupera si se desconecta el mouse."""
    last = None
    while True:
        transport = None
        try:
            with lock():
                transport = HidTransport()
                stage = Mouse(transport).status()["stage"]
            save_json(state_path(), {"stage": stage})
            while True:
                line = waybar_line(stage)
                if line != last:
                    emit(line)
                    last = line
                ready, _, _ = select.select([transport.fd], [], [], 0.4)
                event = parse_event(os.read(transport.fd, 64)) if ready else None
                if event and event != stage:
                    stage = event
                    save_json(state_path(), {"stage": stage})
                else:
                    stage = load_json(state_path()).get("stage", stage)
        except BrokenPipeError:
            return
        except (MouseError, OSError):
            line = waybar_line(None)
            if line != last:
                emit(line)
                last = line
            time.sleep(3)
        finally:
            if transport:
                transport.close()


def main(argv=None):
    p = argparse.ArgumentParser(prog="inferno-dpi", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="muestra el nivel guardado en el mouse")
    sub.add_parser("backup", help="guarda una copia de los primeros 64 bytes de su memoria")
    sub.add_parser("next", help="pasa al nivel siguiente")
    sub.add_parser("prev", help="pasa al nivel anterior")
    sub.add_parser("waybar", help="salida continua para Waybar")
    s = sub.add_parser("set", help="elige un nivel")
    s.add_argument("stage", type=int)
    s = sub.add_parser("label", help="anota el DPI medido de un nivel")
    s.add_argument("stage", type=int, choices=range(1, STAGES + 1))
    s.add_argument("dpi", type=int)
    a = p.parse_args(argv)

    if a.cmd == "waybar":
        return waybar()
    if a.cmd == "label":
        cfg = load_json(config_path())
        cfg.setdefault("dpi", {})[str(a.stage)] = a.dpi
        return save_json(config_path(), cfg)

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
            st = mouse.status()
            if a.cmd == "status":
                print(f"Nivel {st['stage']} ({label(st['stage'])})")
                print("Habilitados:", *st["enabled"])
                print("Valores internos:", bytes(st["raw_dpi"]).hex(" "))
                return
            if not glob.glob(os.path.join(CONFIG, "backup-*.json")):
                raise MouseError("Primero crea una copia de seguridad: inferno-dpi backup")
            live = load_json(state_path()).get("stage", st["stage"])
            target = a.stage if a.cmd == "set" else step(live, st["enabled"], 1 if a.cmd == "next" else -1)
            mouse.set_stage(target)
            save_json(state_path(), {"stage": target})
            print(f"Nivel {target} ({label(target)})")
        finally:
            transport.close()


if __name__ == "__main__":
    try:
        main()
    except (MouseError, OSError) as e:
        sys.exit(f"inferno-dpi: {e}")
    except KeyboardInterrupt:
        sys.exit(130)
