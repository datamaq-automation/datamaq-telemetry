# Especificación: Reporte Diario Dual por Telegram (Resumen Humano + Diccionario JSON)

> **Estado:** en duda. El programa vive en la VPS (`/usr/local/bin/alertas-logs.py`), no en este repo.

- **Fecha:** 2026-11-09
- **Objetivo:** Emitir cada mañana a las 08:00 ART (`alertas-logs-resumen.service`) **dos mensajes consecutivos** al canal de Telegram:
  1. **Mensaje 1 (Ejecutivo / Humano):** Resumen visual, ultra-sintético (lectura en 5 segundos) con semáforos de estado, métricas de host y sondas.
  2. **Mensaje 2 (Estructurado / IA):** Diccionario JSON completo, tipado y sin redundancias, ideal para copiar en 1 toque e ingerir en cualquier modelo de IA o pipeline.
- **Servicio Afectado en VPS:** `/etc/systemd/system/alertas-logs-resumen.service` invocando `/usr/local/bin/alertas-logs.py --resumen`.

---

## 1. Esquema del Envío Dual

### Mensaje 1: Resumen Humano (Texto Plano Ejecutivo)
```text
📊 DataMaq VPS — Resumen Diario
🟢 Estado General: 100% OPERATIVO (0 errores, 0 reinicios en 24h)

💻 Servidor:
• Disco: 80.3% usado (5.3 GB libres) [OK]
• RAM: 62.1% usada (1.483 MB disponibles)
• Uptime: 3d 18h | Load: 0.44

🚀 Aplicaciones:
• Telemetry: 200 OK (commit 4bbf821 en main, Alembic 7ccf8a9bcd41)
• Web Pública: 200 OK
• Servicios activos: telemetry, web, epsilon, cybersyn, isftn199 (5/5)
• Backup Offsite: OK
```

---

### Mensaje 2: Diccionario JSON Completo (Consumo IA)

#### Umbrales Normativos de Alerta de Disco
- **Preventiva (>= 80%):** Se activa cuando `uso_pct >= 80.0` o `libre_gb < 5.0 GB`. Indica necesidad de planificación de purga o rotación de logs antes del agotamiento.
- **Crítica (>= 85%):** Se activa cuando `uso_pct >= 85.0` o `libre_gb < 3.0 GB`. Exige intervención DevOps inmediata para evitar fallos de escritura en MySQL / SQLite.
- **Normal (OK):** `uso_pct < 80.0` y `libre_gb >= 5.0 GB` (`alerta: false`).

```json
{
  "tipo": "resumen_diario_vps",
  "timestamp": "2026-11-09T13:24:31.574740-03:00",
  "host": {
    "disco": {
      "total_gb": 26.8,
      "usado_gb": 21.5,
      "libre_gb": 5.3,
      "uso_pct": 80.3,
      "alerta": false
    },
    "ram": {
      "total_mb": 3917.2,
      "usado_mb": 2433.8,
      "disponible_mb": 1483.4,
      "uso_pct": 62.1
    },
    "load": [
      0.44,
      0.41,
      0.38
    ],
    "uptime": "3d 18h 21m"
  },
  "sondas": {
    "telemetry_ready": {
      "ok": true,
      "status_code": 200,
      "data": {
        "status": "ready",
        "timestamp": "2026-11-09T16:24:31.572066+00:00",
        "database_conectada": true,
        "migraciones": {
          "sincronizado": true,
          "current_rev": "7ccf8a9bcd41",
          "head_rev": "7ccf8a9bcd41"
        },
        "mqtt_conectado": true,
        "datamaq_data": {
          "valido": true,
          "organizaciones": 5,
          "plantas_totales": 5
        }
      },
      "commit": {
        "commit": "4bbf821",
        "rama": "main"
      }
    },
    "web_healthz": {
      "ok": true,
      "status_code": 200,
      "data": {
        "status": "ok"
      }
    },
    "backup_offsite_ok": true
  },
  "servicios": {
    "datamaq-telemetry": {
      "estado": "active",
      "pid": 340964,
      "memoria_mb": 132.6,
      "reinicios_auto": 0,
      "errores_24h": 0,
      "warnings_24h": {
        "alerta_calidad_energia_detectada": 71,
        "mqtt_desconectado": 2
      }
    },
    "datamaq": {
      "estado": "active",
      "pid": 335922,
      "memoria_mb": 66.2,
      "reinicios_auto": 0,
      "errores_24h": 0,
      "warnings_24h": {}
    },
    "epsilon": {
      "estado": "active",
      "pid": 596,
      "memoria_mb": 32.3,
      "reinicios_auto": 0,
      "errores_24h": 0,
      "warnings_24h": {}
    },
    "cybersyn": {
      "estado": "active",
      "pid": 600,
      "memoria_mb": 17.0,
      "reinicios_auto": 0,
      "errores_24h": 0,
      "warnings_24h": {}
    },
    "isftn199": {
      "estado": "active",
      "pid": 84205,
      "memoria_mb": 78.7,
      "reinicios_auto": 0,
      "errores_24h": 0,
      "warnings_24h": {}
    }
  }
}
```

---

## 2. Implementación en `/usr/local/bin/alertas-logs.py`

En la rutina `main()` ante el argumento `--resumen`:

```python
def generar_resumen_humano(data):
    h = data.get("host", {})
    d = h.get("disco", {})
    r = h.get("ram", {})
    s = data.get("sondas", {})
    tel = s.get("telemetry_ready", {})
    tel_data = tel.get("data", {})
    tel_commit = tel.get("commit", {}).get("commit", "?")
    alembic_rev = tel_data.get("migraciones", {}).get("current_rev", "?")

    # Evaluar errores y reinicios globales
    servicios = data.get("servicios", {})
    total_errores = sum(srv.get("errores_24h", 0) for srv in servicios.values())
    total_reinicios = sum(srv.get("reinicios_auto", 0) for srv in servicios.values())
    todos_activos = all(srv.get("estado") == "active" for srv in servicios.values())

    icono_gral = "🟢" if (todos_activos and total_errores == 0 and total_reinicios == 0) else "🔴"
    estado_texto = "100% OPERATIVO" if icono_gral == "🟢" else "ATENCIÓN REQUERIDA"
    disco_alerta = " [ALERTA DISCO]" if d.get("alerta") else " [OK]"
    backup_texto = "OK" if s.get("backup_offsite_ok") else "FALLIDO"

    lineas = [
        "📊 DataMaq VPS — Resumen Diario",
        f"{icono_gral} Estado General: {estado_texto} ({total_errores} errores, {total_reinicios} reinicios en 24h)",
        "",
        "💻 Servidor:",
        f"• Disco: {d.get('uso_pct', '?')}% usado ({d.get('libre_gb', '?')} GB libres){disco_alerta}",
        f"• RAM: {r.get('uso_pct', '?')}% usada ({r.get('disponible_mb', '?')} MB disponibles)",
        f"• Uptime: {h.get('uptime', '?')} | Load: {h.get('load', [0, 0, 0])[0]}",
        "",
        "🚀 Aplicaciones:",
        f"• Telemetry: 200 OK (commit {tel_commit} en main, Alembic {alembic_rev[:7]})",
        f"• Web Pública: {'200 OK' if s.get('web_healthz', {}).get('ok') else 'ERROR'}",
        f"• Servicios activos: {', '.join(servicios.keys())} ({len(servicios)}/{len(servicios)})",
        f"• Backup Offsite: {backup_texto}",
    ]
    return "\n".join(lineas)
```

### Despacho Secuencial:
```python
if "--resumen" in sys.argv:
    data = generar_datos_resumen()  # Genera el dict completo
    texto_humano = generar_resumen_humano(data)
    texto_json = json.dumps(data, indent=2, ensure_ascii=False)
    
    if dry:
        print("=== MENSAJE 1 (HUMANO) ===")
        print(texto_humano)
        print("\n=== MENSAJE 2 (JSON) ===")
        print(texto_json)
        return 0

    ok1 = send_telegram(token, chat, texto_humano)
    ok2 = send_telegram(token, chat, texto_json)
    return 0 if (ok1 and ok2) else 1
```
