# claude-quota-meter

[English](README.md)

Herramienta de línea de comandos que mide cuánto de tu suscripción de Claude has gastado (la ventana de 5 horas y la
semanal), guarda un historial, compara el uso semanal con una curva y dice a una tarea automática si debe correr ahora
o esperar.

Es una herramienta no oficial, escrita para uso personal con la cuenta propia. No está afiliada ni respaldada por
Anthropic. Lee las [Limitaciones](#limitaciones) antes de depender de ella.

## El problema

Las tareas programadas que llaman a `claude` (resúmenes nocturnos, trabajo por lotes, agentes) compiten con tu uso
interactivo por los mismos límites de la suscripción. Si corren a ciegas pueden gastar la semana pronto y bloquearte
cuando necesitas Claude, o dejar mucha cuota sin usar. Esta herramienta da a esas tareas una respuesta barata y
scriptable a «¿hay hueco ahora?»:

```sh
claude-quota gate && ./mi-tarea-nocturna.sh
```

## Requisitos e instalación

- Python 3.10 o superior. Sin dependencias de terceros.
- La CLI de Claude Code (`claude`), con la sesión iniciada en la cuenta de suscripción que quieres medir.

```sh
git clone https://github.com/josuulpz/claude-quota-meter.git
cd claude-quota-meter
pipx install .          # o: python -m venv .venv && .venv/bin/pip install .
claude-quota --help
```

Para ejecutar los tests (usan un `claude` falso; sin red y sin gastar cuota):

```sh
python -m unittest discover -v
```

## Uso

Todos los comandos aceptan `--data-dir DIR` y `--tz ZONA`. `measure` acepta además `--claude-bin RUTA` y
`--timeout SEGUNDOS`. Los mensajes de la herramienta están en inglés.

### `measure [--json]`

Hace una medida y la apunta (los fallos también se apuntan).

```console
$ claude-quota measure
Measured:   2027-01-20 20:00 (0 min ago)
5 h window: 63.0 %, resets 2027-01-20 23:20
7 d window: 37.0 %, resets 2027-01-24 08:00
Cost:       0.00068 USD
```

Código de salida 0 si se leyó y se apuntó el uso, 1 en caso contrario (el motivo sale por stderr).

### `status [--json]`

Muestra la última medida buena del historial. No mide ni gasta nada. Código 2 si el historial no tiene ninguna medida
utilizable.

```console
$ claude-quota status
Measured:   2027-01-20 20:00 (20 min ago)
5 h window: 63.0 %, resets 2027-01-20 23:20
7 d window: 37.0 %, resets 2027-01-24 08:00
Cost:       0.00068 USD
```

Si el último intento falló, se añade una línea `Last attempt ... failed: <motivo>`.

### `gate [--max-5h P] [--curve linear|history] [--margin P] [--max-age MIN]`

Decide a partir del historial; no mide. Códigos de salida:

| Código | Significado |
|---|---|
| 0 | puede correr |
| 1 | esperar |
| 2 | sin datos utilizables: historial vacío, última medida más antigua que `--max-age`, o la ventana semanal se ha reiniciado desde entonces |

El motivo se imprime por stdout.

```console
$ claude-quota gate
run: 5 h window at 63.0 % (limit 80 %); weekly usage 37.0 %, ceiling 52.2 % (linear curve 50.2 % + margin 2, cap 98 %), 83.7 h to reset

$ claude-quota gate --max-5h 60
wait: 5 h window at 63.0 %, limit 60 %
```

Umbrales:

| Opción | Por defecto | Significado |
|---|---|---|
| `--max-5h P` | 80 | esperar si la ventana de 5 h está en P % o más |
| `--curve` | `linear` | uso semanal esperado: una recta de 0 % a 100 % a lo largo de la semana, o la media de tus últimas semanas completas |
| `--margin P` | 2 | puntos porcentuales permitidos por encima de la curva |
| `--max-age MIN` | 60 | código 2 si la última medida tiene más de MIN minutos |

La tarea puede correr si el uso semanal es igual o menor que `min(98, curva(ahora) + margen)`. El tope del 98 % es fijo:
la puerta nunca planea gastar la semana entera. Si la ventana de 5 h ya se ha reiniciado desde la última medida, su uso
cuenta como 0 %.

### `history [--weeks N]`

Cierre de cada día (en %, el mayor uso semanal visto), una fila por semana, y la curva que usaría
`gate --curve history`. Los números del ejemplo son inventados.

```console
$ claude-quota history
Week start         Sun  Mon  Tue  Wed  Thu  Fri  Sat
2026-12-20 08:00     8   19   31   44   52   63   78
2026-12-27 08:00    12   22   30   41   55   66   81
2027-01-03 08:00     6   18   29   43   57   71   86
2027-01-10 08:00    10   21   35   47   58   69   84
2027-01-17 08:00     9   20   33   37    -    -    -  (in progress)
curve                9   20   31   44   56   67   82  (mean of 4 weeks)
```

Todas las salidas de este README son ejemplos con números inventados.

## Configuración

| Qué | Cómo |
|---|---|
| Directorio del historial | `--data-dir`, si no `$CLAUDE_QUOTA_DIR`, si no `$XDG_STATE_HOME/claude-quota`, si no `~/.local/state/claude-quota` |
| Ejecutable de `claude` | `--claude-bin`, si no `$CLAUDE_QUOTA_CLAUDE_BIN`, si no `claude` del `PATH` |
| Zona horaria (solo al mostrar) | `--tz`, si no `$CLAUDE_QUOTA_TZ`, si no la del sistema |

El directorio contiene `history.jsonl` (un objeto JSON por intento) y `latest.json` (el último intento, reescrito de
forma atómica, útil para otros scripts). Los usos se guardan como fracciones (0..1) y los reinicios como segundos epoch
(UTC).

## Programación

`measure` debe correr periódicamente para que `gate` tenga datos recientes. Recuerda que cada medida abre la ventana de
5 h si no hay ninguna abierta (ver Limitaciones), así que elige el intervalo con cuidado.

### systemd (unidades de usuario)

`~/.config/systemd/user/claude-quota.service`:

```ini
[Unit]
Description=Measure Claude subscription usage

[Service]
Type=oneshot
Environment=CLAUDE_QUOTA_CLAUDE_BIN=%h/.local/bin/claude
ExecStart=%h/.local/bin/claude-quota measure
```

`~/.config/systemd/user/claude-quota.timer`:

```ini
[Unit]
Description=Measure Claude subscription usage every 30 minutes

[Timer]
OnCalendar=*:0/30
Persistent=true

[Install]
WantedBy=timers.target
```

```sh
systemctl --user enable --now claude-quota.timer
```

Para que otro servicio corra solo cuando la puerta lo permita, añade `ExecCondition=` (los códigos 1 a 254 saltan la
unidad sin marcarla como fallida, así que tanto «esperar» como «sin datos» la saltan):

```ini
[Service]
ExecCondition=%h/.local/bin/claude-quota gate --curve history --margin 3
ExecStart=%h/bin/mi-tarea-nocturna.sh
```

### cron

cron tiene un `PATH` mínimo, así que usa rutas absolutas:

```cron
*/30 * * * * CLAUDE_QUOTA_CLAUDE_BIN=$HOME/.local/bin/claude $HOME/.local/bin/claude-quota measure >/dev/null 2>&1
15 3 * * *   $HOME/.local/bin/claude-quota gate && $HOME/bin/mi-tarea-nocturna.sh
```

## Cómo funciona

1. `measure` lanza una llamada mínima: `claude -p "Reply only: OK" --model haiku --max-turns 1
   --no-session-persistence --tools "" --strict-mcp-config --output-format stream-json --verbose`, en un directorio
   temporal vacío y con los hooks desactivados.
2. Con `--output-format stream-json --verbose` la CLI emite un `rate_limit_event` que contiene
   `rate_limit_info.unifiedWindows.five_hour` y `.seven_day`, cada uno con `utilization` (una fracción de 0 a 1) y
   `resetsAt` (segundos epoch). Esos cuatro números son lo que se apunta, junto con el coste que la CLI informa para la
   llamada.
3. La semana se divide en 7 bloques de exactamente 24 h contados desde `reinicio - 7 días`. El cierre de un día es el
   mayor uso semanal medido en su bloque.
4. La curva lineal es `100 * transcurrido / 7 días`. La curva de historial es, para cada día, la media de los cierres de
   las últimas 8 semanas completas (hacen falta al menos 3, cada una con una medida en todos los días; si no, vuelve a
   la recta y el motivo lo dice), sin decrecer e interpolada linealmente dentro de cada bloque de 24 h.
5. `gate` aplica las reglas anteriores a la última medida buena.

Si falta el evento, está mal formado, fuera de rango, o la llamada agota el tiempo, `measure` apunta el fallo con su motivo
y sale con 1. Nunca se inventa nada a partir de datos que faltan.

## Limitaciones

- No es oficial ni está afiliada a Anthropic. Lee una salida de la CLI `claude` que no es una interfaz documentada ni
  estable. Una actualización de la CLI puede cambiar o quitar el `rate_limit_event`; la herramienta valida lo que lee y
  falla con un error explícito, pero dejará de funcionar hasta que se adapte.
- Medir no es gratis: cada `measure` es una llamada real (mínima) que cuenta en tu uso. En una llamada de prueba la CLI
  informó de un coste equivalente de API de unos 0,0007 USD. Además **abre la ventana de 5 h** si no hay ninguna abierta,
  lo que inicia su cuenta atrás. No midas más a menudo de lo necesario.
- `gate` solo conoce el uso en el momento de la última medida. El uso desde otros clientes desde entonces es invisible
  hasta el siguiente `measure`.
- Las curvas son heurísticas simples, no una predicción. La curva de historial necesita varias semanas completas y sin
  huecos; un día sin medida invalida su semana.
- Los bloques de 24 h ignoran los cambios de hora de verano; la zona horaria solo afecta a cómo se muestran las horas.
- La mecánica de los límites (ventanas, cómo se calcula el uso) es de Anthropic y puede cambiar en cualquier momento.
- Solo probada en Linux, con un `claude` falso en los tests más una llamada real usada para registrar el formato de la
  salida de ejemplo.
- Pensada para uso personal con la cuenta propia. La herramienta solo lee el uso; no intenta saltarse ningún límite.
  Revisa las condiciones de tu plan antes de automatizar nada.

## Licencia

MIT, ver [LICENSE](LICENSE).
