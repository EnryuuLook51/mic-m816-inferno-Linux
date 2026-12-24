# inferno-dpi

Lee y cambia en Linux el DPI del mouse **Micronics Inferno MIC M816** (USB `30fa:1040`).
Un solo archivo de Python, sin dependencias.

> **Estado: experimental.** Funciona en un M816 real. Los DPI son los nominales, deducidos del software
> oficial; no se han medido. Escribe en la memoria del mouse: úsalo bajo tu responsabilidad.

## Compatibilidad

Solo actúa sobre el identificador USB `30fa:1040`; ignora cualquier otro mouse. Otras marcas usan ese
mismo identificador (por ejemplo, Fantech Kanata S) y no se han probado. Hay M816 de otra revisión
(`30fa:1440`) que no están soportados. Compruébalo con `lsusb`.

## Permisos

```bash
sudo cp udev/70-inferno-dpi.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
```

## Uso

```bash
ln -s "$PWD/inferno_dpi.py" ~/.local/bin/inferno-dpi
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
