# Centinela TKA 🛡️

Vigía privado de Brandon: sustituye a ORA TKA reutilizando su app/token de Discord (#7990).
No canjea códigos ni toca el registro 127 — TKA bot sigue siendo el principal.

## Qué hace
- `/centinela estado|salud|resumen|codigos|codigos publicar|codigo agregar|concierge|novedades|svs|respaldo|ayuda` — solo dueño, ephemeral.
- Vigía presencia de TKA bot, VoxBot/Emilia, Lingua, Cadena, Whiteout/Magnus en TKA;
  DM solo si uno cae +10 min y cuando vuelve. Health checks HTTP opcionales por env.
- **Colector de códigos multi-fuente gratuita:** WOSLand gift-code API, wiki Sneak Peek,
  lectura de `#gifts-db` si tiene acceso, entrada manual. Dedupe, expiración, marca
  VIP/Chief Concierge 👑, historial SQLite, aviso DM y publicación de códigos nuevos
  en `#alliance-log` (`CODE_LOG_CHANNEL_ID`, default 1334924748819267685), con dedupe
  persistente y línea base sin publicar viejos. `/centinela codigos publicar` manda
  recientes no publicados. Si falta permiso en el log, avisa por DM y no cae.
- **Chief Concierge + novedades Whiteout:** vigila Sneak Peek/wiki (`NEWS_SOURCES`);
  bloque/código VIP, fechas, requisitos, actualización, eventos, héroes/generaciones,
  transferencias o SvS nuevos se publican en `#alliance-log` y DM, con fuente/enlace.
  Dedupe por hash de líneas relevantes en SQLite, línea base sin viejos, sin spam por
  formato. `/centinela concierge` y `/centinela novedades` muestran lo último conocido.
- Salida para TKA bot futuro: `codigos.json` local + API HTTP `127.0.0.1:8791/codigos`
  con `Authorization: Bearer $CENTINELA_API_TOKEN` (apagada sin token).
- Respaldo diario + comando: estado propio e inventario, últimos 7, **sin tokens/.env**.
- Resumen diario `SUMMARY_HOUR` America/Mexico_City: bots, miembros TKA en línea, códigos 24 h/sin publicar, SvS/eventos de la fuente, commits, disco, uptime.
- Aviso de código nuevo con fuente y hora de detección (CDMX en DM, Mexico City en #alliance-log).
- `/centinela salud` (y `estado`): panel bots vigilados, miembros en línea, códigos, estado de fuentes, health checks HTTP si están configurados, disco/uptime mini-1.
- `/centinela svs`: líneas SvS/eventos del último conocido de las fuentes, sin inventar fechas.

## Despliegue en Oracle mini-1 (sustituye ORA, con rollback)
```bash
# 1) Respaldo ORA y parar su servicio (código/repo ora-tka queda intacto)
cp -a /home/ubuntu/ia-tka /home/ubuntu/ia-tka.respaldo-$(date +%Y%m%d-%H%M)
sudo systemctl stop ora-tka && sudo systemctl disable ora-tka
# 2) Centinela
git clone https://github.com/zakponeck/centinela-tka /home/ubuntu/centinela-tka
cd /home/ubuntu/centinela-tka
python3 -m venv venv && venv/bin/pip install -r requirements.txt
# 3) .env reutilizando SOLO el token de ia-tka, sin imprimirlo
grep '^DISCORD_TOKEN=' /home/ubuntu/ia-tka/.env > .env
cat >> .env <<'EOF'
GUILD_ID=1325826176991887500
SUMMARY_HOUR=9
EOF
chmod 600 .env
# 4) Servicio
sudo cp centinela-tka.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now centinela-tka
journalctl -u centinela-tka -n 50 --no-pager
```
Verificar en Discord: `/centinela salud`, `/centinela svs`, `/centinela codigos`, `/centinela concierge`, `/centinela novedades`, `/centinela resumen`. Actualizar en mini-1: `git pull`, reiniciar `centinela-tka`, revisar journal; la DB migra sola (columnas published/requirement) y la primera revisión crea líneas base.
La primera revisión de códigos crea línea base sin avisar códigos viejos.

> Borrado de ORA: Centinela reutiliza su app/token, así que **no borrar la app de Discord**
> o Centinela muere. Lo que se retira es el servicio/código en mini-1, tras respaldo.

## Rollback a ORA
```bash
sudo systemctl stop centinela-tka && sudo systemctl disable centinela-tka
sudo systemctl enable --now ora-tka   # o restaurar ia-tka.respaldo-*
```

## Límites honestos
- Presencia depende del intent de presencias y de que los bots estén en TKA.
- Fuentes de códigos gratuitas pueden cambiar/caer; se registra y se sigue, sin inventar códigos.
- `#gifts-db` solo si el canal existe y el bot tiene permiso de lectura.
- No canjea ni toca registro. Publica códigos/Concierge/novedades en #alliance-log en inglés por orden de Brandon; DM/comandos en español.
