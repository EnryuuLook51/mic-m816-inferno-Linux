# inferno-dpi — Micronics Inferno MIC M816 en Linux

![Módulo de DPI en Waybar](docs/waybar.png)

**English:** Change the DPI of the **Micronics Inferno MIC M816** gaming mouse (USB `30fa:1040`,
"INSTANT USB GAMING MOUSE") on Linux, from the command line, a rofi menu or Waybar. No Windows software
needed. Experimental: it writes to the mouse's onboard memory, so use it at your own risk.

**Español:**

Lee y cambia en Linux el DPI del mouse **Micronics Inferno MIC M816** (USB `30fa:1040`).
Un solo archivo de Python, sin dependencias.

> **Estado: experimental.** Funciona en un M816 real. Los DPI son los nominales, deducidos del software
> oficial; no se han medido. Escribe en la memoria del mouse: úsalo bajo tu responsabilidad.

## Compatibilidad

Solo actúa sobre el identificador USB `30fa:1040`; ignora cualquier otro mouse. Otras marcas usan ese
mismo identificador (por ejemplo, Fantech Kanata S) y no se han probado. Hay M816 de otra revisión
(`30fa:1440`) que no están soportados. Compruébalo con `lsusb`.

## Instalación

Necesitas Python 3. `rofi` solo hace falta para el menú.

```bash
git clone https://github.com/EnryuuLook51/mic-m816-inferno-Linux.git
cd mic-m816-inferno-Linux
mkdir -p ~/.local/bin
ln -s "$PWD/inferno_dpi.py" ~/.local/bin/inferno-dpi
```

No muevas la carpeta después: el comando apunta a ella. `~/.local/bin` debe estar en tu `PATH`.

Da permiso de acceso al mouse:

```bash
sudo cp udev/70-inferno-dpi.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
```

## Uso

```bash
inferno-dpi backup     # copia de seguridad, obligatoria antes de cambiar nada
inferno-dpi status     # DPI actual
inferno-dpi set 1600   # 400, 800, 1000, 1200, 1400, 1600, 1800, 2000 o 2200
inferno-dpi next       # siguiente (también prev)
inferno-dpi menu       # menú de rofi
inferno-dpi waybar     # salida JSON continua
```

Para Waybar, copia [`waybar/module.jsonc`](waybar/module.jsonc): clic abre el menú, clic derecho pasa al
siguiente y clic central al anterior. El módulo se oculta si el mouse no está conectado, y el proceso duerme
hasta que cambia el DPI o se conecta o desconecta un dispositivo.

## Adáptalo a tu gusto

Este proyecto nació para un uso personal, así que lo recomendable es que cada uno lo modifique según su
necesidad. Lo más fácil de cambiar:

- **Valores de DPI:** la lista `CHOICES` en `inferno_dpi.py`. Usa múltiplos de 200, entre 200 y 2400.
- **Clics, icono y posición:** el bloque de `waybar/module.jsonc` en tu configuración de Waybar.

Si tienes otro mouse, no cambies solo el identificador USB: su memoria puede ser distinta.

*English: this started as a personal tool, so feel free to fork it and adapt it to your needs.*

## Cómo funciona

El mouse guarda 6 niveles y cada uno tiene un código: DPI = código × 200, del 1 al 12.
Los niveles 1 a 5 no se modifican. Si el DPI elegido no está en ellos, se usa el nivel 6, que solo queda
habilitado mientras está en uso. El software oficial no ofrece 2200 (código 11), aunque el mouse lo guarda.

## Protecciones

Antes de escribir comprueba el identificador guardado en la memoria y el formato del bloque de DPI,
y exige una copia de seguridad. Verifica cada escritura antes de confirmarla.

## Pruebas

```bash
python3 -m unittest discover -s tests
```

## Créditos

Protocolo documentado por [Fantech-Kanata-S-VX9S-RE](https://github.com/froyoandroid/Fantech-Kanata-S-VX9S-RE),
para un mouse con el mismo identificador USB. Este código es una implementación independiente.
Proyecto no oficial, sin relación con Micronics.

## Licencia

[MIT](LICENSE)
