# inferno-dpi

Lee y cambia en Linux el nivel de DPI del mouse **Micronics Inferno MIC M816** (USB `30fa:1040`).
Un solo archivo de Python, sin dependencias.

> **Estado: experimental.** En un M816 real funcionan la lectura, la copia de seguridad y la grabación
> del nivel en su memoria. Falta confirmar que la velocidad cambia al instante; los avisos de los botones
> y la salida para Waybar solo se han probado con un mouse simulado.
> Escribe en la memoria del mouse: úsalo bajo tu responsabilidad.

## Permisos

```bash
sudo cp udev/70-inferno-dpi.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
```

## Uso

```bash
./inferno_dpi.py status        # nivel guardado
./inferno_dpi.py backup        # copia de seguridad, obligatoria antes de cambiar nada
./inferno_dpi.py next          # nivel siguiente (también prev)
./inferno_dpi.py set 3         # nivel concreto
./inferno_dpi.py label 3 1600  # anota el DPI que mediste en ese nivel
./inferno_dpi.py waybar        # salida JSON continua para Waybar
```

Sin una medición anotada, el nivel aparece como `N3`: el programa no adivina el DPI.

## Protecciones

Antes de escribir comprueba el identificador guardado en la memoria y el formato del bloque de DPI,
y exige una copia de seguridad. Solo cambia el nivel activo, y verifica el resultado antes de confirmarlo.

## Pruebas

```bash
python3 -m unittest discover -s tests
```

## Créditos

Protocolo documentado por [Fantech-Kanata-S-VX9S-RE](https://github.com/froyoandroid/Fantech-Kanata-S-VX9S-RE),
para un mouse con el mismo identificador USB. Este código es una implementación independiente.
Proyecto no oficial, sin relación con Micronics.
