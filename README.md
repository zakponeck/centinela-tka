# Centinela TKA 🛡️

Vigía privado de Brandon: sustituye a ORA TKA reutilizando su app/token de Discord (#7990).
No canjea códigos ni toca el registro 127 — TKA bot sigue siendo el principal.

## Qué hace
- `/centinela estado|resumen|codigos|codigo agregar|respaldo|ayuda` — solo dueño, ephemeral.
- Vigía presencia de TKA bot, VoxBot/Emilia, Lingua, Cadena, Whiteout/Magnus en TKA;
  DM solo si uno cae +10 min y cuando vuelve. Health checks HTTP opcionales por env.
- **Colector de códigos multi-fuente gratuita:** WOSLand gift-code API, wiki Sneak Peek,
  lectura de `#gifts-db` si tiene acceso, entrada manual. Dedupe, expiración, marca
  VIP/Chief Concierge 👑, historial SQLite, aviso DM. Publicación solo en canal privado
  si Brandon lo autoriza (`CENTINELA_PRIVATE_CHANNEL_ID`).
- Salida para TKA bot futuro: `codigos.json` local + API HTTP `127.0.0.1:8791/codigos`
  con `Authorization: Bearer $CENTINELA_API_TOKEN` (apagada sin token).
- Respaldo diario + comando: estado propio e inventario, últimos 7, **sin tokens/.env**.
- Resumen diario `SUMMARY_HOUR` America/Mexico_City: bots, códigos, commits, disco, uptime.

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
Verificar en Discord: `/centinela estado`, `/centinela codigos`, `/centinela resumen`.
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
- No canjea, no toca registro, no publica en canales públicos.
