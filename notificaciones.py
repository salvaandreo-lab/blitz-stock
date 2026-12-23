import os
import re
import time
import json
import csv
import shutil
import html
from datetime import datetime
import urllib.request
import urllib.parse
import urllib.error
from win11toast import toast
import functools

print = functools.partial(print, flush=True)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXTENSIONES_ALBARAN = ('.png', '.jpg', '.jpeg', '.webp', '.pdf')

MAPA_CENTROS = {
    "Entrada_Juan_Borbon": "Blitz Juan de Borbón",
    "Entrada_Ronda_Sur": "Blitz Ronda Sur",
    "Entrada_FoodTruck_1": "Food Truck Grande",
    "Entrada_FoodTruck_2": "Food Truck Pequeña",
    "Albaranes_Pendientes": "Albaranes Pendientes"
}

CARPETAS_ENTRADA = [os.path.join(BASE_DIR, k) for k in MAPA_CENTROS.keys()]

def cargar_configuracion():
    secrets_file = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    cfg = {}
    if os.path.exists(secrets_file):
        try:
            import tomllib
            with open(secrets_file, "rb") as f:
                cfg = tomllib.load(f)
        except Exception:
            pass
    return cfg

def enviar_telegram(texto):
    try:
        from sync_repo import enviar_telegram_seguro
        return enviar_telegram_seguro(texto, parse_mode="HTML", timeout=5)
    except Exception as e:
        print(f"[Telegram] Error: {e}")
        return False

def _log_vigilante(msg):
    try:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(BASE_DIR, "notificaciones.log"), "a", encoding="utf-8") as f_log:
            f_log.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def _resolver_nombre_libre_colision(carpeta, nom_archivo, nombres_ocupados_gh):
    """Genera un nombre libre estilo '(1)', '(2)' si otro archivo distinto ocupa nom_archivo."""
    base, ext = os.path.splitext(nom_archivo)
    base_limpio = re.sub(r"\s*\(\d+\)$", "", base).strip() or base
    for k in range(1, 50):
        cand = f"{base_limpio} ({k}){ext}"
        if cand not in nombres_ocupados_gh and not os.path.exists(os.path.join(carpeta, cand)):
            return cand
    return f"{base_limpio}_{int(time.time())}{ext}"


def procesar_nuevo_albaran(ruta_completa, notificar=True):
    carpeta_dir = os.path.dirname(ruta_completa)
    nom_archivo = os.path.basename(ruta_completa)
    nom_carpeta = os.path.basename(carpeta_dir)
    centro = MAPA_CENTROS.get(nom_carpeta, nom_carpeta)
    rel_path = os.path.join(nom_carpeta, nom_archivo)
    
    print(f"\n[ALBARÁN DETECTADO] {nom_archivo} en {centro}")
    _log_vigilante(f"Detectado {rel_path}")

    ya_en_nube = False
    try:
        import sync_repo
        with open(ruta_completa, "rb") as _f_b:
            local_bytes = _f_b.read()
        info_gh = sync_repo.obtener_info_github(rel_path)
        if info_gh.get("exists"):
            local_sha = sync_repo.git_blob_sha(local_bytes)
            if info_gh.get("size") == len(local_bytes) and info_gh.get("sha") == local_sha:
                ya_en_nube = True
            else:
                # Colisión de mismo nombre (p.ej. 2 hojas escaneadas en el mismo minuto HH:MM)
                url_dir = f"https://api.github.com/repos/{sync_repo.REPO}/contents/{nom_carpeta}"
                req_d = urllib.request.Request(url_dir, headers=sync_repo.headers, method="GET")
                en_gh_map = {}
                try:
                    with urllib.request.urlopen(req_d, timeout=8) as r_d:
                        items_d = json.loads(r_d.read().decode("utf-8"))
                    if isinstance(items_d, list):
                        en_gh_map = {it.get("name"): it.get("sha") for it in items_d if it.get("type") == "file"}
                except Exception:
                    pass
                if local_sha in set(en_gh_map.values()):
                    ya_en_nube = True
                else:
                    nuevo_nom = _resolver_nombre_libre_colision(carpeta_dir, nom_archivo, set(en_gh_map.keys()))
                    nueva_ruta = os.path.join(carpeta_dir, nuevo_nom)
                    try:
                        os.rename(ruta_completa, nueva_ruta)
                        _log_vigilante(f"Colisión mismo nombre resuelta: {nom_archivo} -> {nuevo_nom}")
                        ruta_completa = nueva_ruta
                        nom_archivo = nuevo_nom
                        rel_path = os.path.join(nom_carpeta, nom_archivo)
                    except Exception as e_ren:
                        _log_vigilante(f"No se pudo renombrar colisión {nom_archivo}: {e_ren}")
    except Exception:
        pass
    
    if notificar:
        if not ya_en_nube:
            # 1. ENVIAR AVISO INMEDIATO A TELEGRAM (HTML escapado y UTF-8)
            mensaje = (
                f"🔔 <b>¡TIENES UN ALBARÁN PENDIENTE!</b>\n\n"
                f"📍 <b>Centro:</b> {html.escape(str(centro))}\n"
                f"📄 <b>Archivo:</b> <code>{html.escape(str(nom_archivo))}</code>\n\n"
                f"👀 <i>Albarán subido desde el centro. Ya disponible en Blitz Stock para revisar y archivar.</i>"
            )
            enviar_telegram(mensaje)
            
            # 2. Notificación local en Windows (no bloqueante)
            try:
                import threading
                threading.Thread(target=lambda: toast("🍔 Blitz Stock", f"Nuevo albarán en {centro}: {nom_archivo}", icon="🍔", duration="short"), daemon=True).start()
            except Exception:
                pass
        else:
            _log_vigilante(f"Ya estaba en GitHub, se omite Telegram duplicado para {rel_path}")
            return True
        
    # 3. Sincronizar de inmediato a GitHub para que aparezca en Streamlit Cloud
    try:
        from sync_repo import sync_file
        ok = bool(sync_file(rel_path, f"Nuevo albarán en {centro}: {nom_archivo}"))
        _log_vigilante(f"Sync GitHub {rel_path} -> {ok}")
        return ok
    except Exception as e:
        print(f"[GitHub Sync] Error: {e}")
        _log_vigilante(f"Error Sync GitHub {rel_path}: {e}")
        return False


def sincronizar_pendientes_con_github():
    """Limpia lo ya archivado/descartado y sube cualquier foto/PDF local que falte en GitHub."""
    try:
        import sync_repo
        carpetas_con_archivos = []
        for carpeta in CARPETAS_ENTRADA:
            if not os.path.isdir(carpeta):
                continue
            try:
                locales = [
                    f for f in sorted(os.listdir(carpeta))
                    if f.lower().endswith(EXTENSIONES_ALBARAN)
                    and os.path.isfile(os.path.join(carpeta, f))
                    and os.path.getsize(os.path.join(carpeta, f)) > 0
                ]
            except OSError:
                continue
            if locales:
                carpetas_con_archivos.append((carpeta, locales))

        if not carpetas_con_archivos:
            return

        carpeta_proc = os.path.join(BASE_DIR, "Albaranes_Procesados")
        os.makedirs(carpeta_proc, exist_ok=True)
        archivados_gh = None

        for carpeta, locales in carpetas_con_archivos:
            nom_carpeta = os.path.basename(carpeta)
            url = f"https://api.github.com/repos/{sync_repo.REPO}/contents/{nom_carpeta}"
            en_gh = {}
            try:
                req = urllib.request.Request(url, headers=sync_repo.headers, method="GET")
                with urllib.request.urlopen(req, timeout=8) as r:
                    items = json.loads(r.read().decode("utf-8"))
                if isinstance(items, list):
                    en_gh = {it.get("name"): str(it.get("sha") or "") for it in items if it.get("type") == "file"}
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    continue
            except Exception:
                continue

            shas_gh = set(en_gh.values())
            faltantes = []
            for f in list(locales):
                if f not in en_gh:
                    faltantes.append(f)
                    continue
                ruta_f = os.path.join(carpeta, f)
                try:
                    with open(ruta_f, "rb") as _fb:
                        sha_loc = sync_repo.git_blob_sha(_fb.read())
                except Exception:
                    continue
                if sha_loc != en_gh[f] and sha_loc not in shas_gh:
                    # Archivo distinto en disco con el mismo nombre que otro ya en GitHub -> renombrar y subir sin machacar
                    nuevo_f = _resolver_nombre_libre_colision(carpeta, f, set(en_gh.keys()))
                    try:
                        os.rename(ruta_f, os.path.join(carpeta, nuevo_f))
                        _log_vigilante(f"Resuelta colisión en reconciliación: {nom_carpeta}/{f} -> {nuevo_f}")
                        en_gh[nuevo_f] = sha_loc
                        shas_gh.add(sha_loc)
                        faltantes.append(nuevo_f)
                    except Exception:
                        pass

            if not faltantes:
                continue

            if archivados_gh is None:
                archivados_gh = set()
                try:
                    sync_repo.refrescar_csv_desde_github("Registro_Albaranes_Compras.csv", ttl_segundos=25)
                except Exception:
                    pass
                compras_csv = os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv")
                if os.path.isfile(compras_csv):
                    try:
                        with open(compras_csv, mode='r', encoding='utf-8-sig') as f_c:
                            for row_c in csv.DictReader(f_c):
                                arch_c = row_c.get("Archivo", "").strip()
                                if arch_c:
                                    for a_c in arch_c.split("+"):
                                        if a_c.strip():
                                            archivados_gh.add(a_c.strip())
                    except Exception:
                        pass
                try:
                    for page in (1, 2):
                        u_c = f"https://api.github.com/repos/{sync_repo.REPO}/commits?per_page=100&page={page}"
                        req_c = urllib.request.Request(u_c, headers=sync_repo.headers, method="GET")
                        with urllib.request.urlopen(req_c, timeout=8) as rc:
                            for c in json.loads(rc.read().decode("utf-8")):
                                msg = c.get("commit", {}).get("message", "")
                                if msg.startswith("Archivar ") or msg.startswith("Descartar ") or msg.startswith("Eliminar "):
                                    part = msg.split(":", 1)[-1].replace("Archivar ", "").replace("Descartar ", "").replace("Eliminar ", "").strip()
                                    for p_item in part.split("+"):
                                        p_clean = p_item.strip()
                                        if p_clean:
                                            archivados_gh.add(p_clean)
                except Exception:
                    pass

            for f in faltantes:
                rel = f"{nom_carpeta}/{f}"
                ruta = os.path.join(carpeta, f)
                if rel in archivados_gh or f in archivados_gh:
                    try:
                        dst = os.path.join(carpeta_proc, f)
                        if os.path.exists(dst):
                            b, e = os.path.splitext(f)
                            dst = os.path.join(carpeta_proc, f"{b}_{int(time.time())}{e}")
                        shutil.move(ruta, dst)
                        _log_vigilante(f"Limpiado (ya archivado en GH): {rel}")
                    except Exception:
                        pass
                else:
                    procesar_nuevo_albaran(ruta, notificar=False)
    except Exception as e:
        _log_vigilante(f"Error en sincronizar_pendientes_con_github: {e}")

def limpiar_albaranes_archivados_local():
    """Mueve a Albaranes_Procesados cualquier archivo local que ya haya sido registrado en compras."""
    archivos_procesados = set()
    compras_csv = os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv")
    if os.path.exists(compras_csv):
        try:
            with open(compras_csv, mode='r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for r in reader:
                    arch = r.get("Archivo", "").strip()
                    if arch:
                        for a in arch.split("+"):
                            archivos_procesados.add(a.strip())
        except Exception:
            pass
            
    carpeta_procesados = os.path.join(BASE_DIR, "Albaranes_Procesados")
    for carpeta in CARPETAS_ENTRADA:
        if os.path.exists(carpeta):
            for f in os.listdir(carpeta):
                if f in archivos_procesados:
                    ruta_src = os.path.join(carpeta, f)
                    ruta_dst = os.path.join(carpeta_procesados, f)
                    if os.path.exists(ruta_dst):
                        base_n, ext_n = os.path.splitext(f)
                        ruta_dst = os.path.join(carpeta_procesados, f"{base_n}_{int(time.time())}{ext_n}")
                    try:
                        shutil.move(ruta_src, ruta_dst)
                        print(f"[Vigilante] Movido albarán ya archivado a Procesados: {f}")
                    except Exception:
                        pass

def limpiar_albaranes_antiguos(dias=75, carpetas=None):
    """Elimina imágenes y PDFs archivados o descartados con más de `dias` días de antigüedad.
    Nunca toca carpetas de entrada pendientes, desktop.ini, subcarpetas ni CSV/JSON."""
    if carpetas is None:
        carpetas = [
            os.path.join(BASE_DIR, "Albaranes_Procesados"),
            os.path.join(BASE_DIR, "Albaranes_Descartados"),
        ]
    ahora = time.time()
    hoy = datetime.now()
    limite_seg = float(dias) * 86400.0
    eliminados = []

    for carpeta in carpetas:
        if not os.path.isdir(carpeta):
            continue
        try:
            nombres = os.listdir(carpeta)
        except OSError:
            continue
        nom_carpeta = os.path.basename(carpeta)
        for nombre in nombres:
            if not nombre.lower().endswith(EXTENSIONES_ALBARAN):
                continue
            ruta = os.path.join(carpeta, nombre)
            try:
                if not os.path.isfile(ruta):
                    continue
                if (ahora - os.path.getmtime(ruta)) <= limite_seg:
                    continue
                m_fecha = re.search(r'(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])', nombre)
                if m_fecha:
                    try:
                        fecha_nombre = datetime(int(m_fecha.group(1)), int(m_fecha.group(2)), int(m_fecha.group(3)))
                        if (hoy - fecha_nombre).days <= dias:
                            continue
                    except ValueError:
                        pass
                os.remove(ruta)
                eliminados.append(f"{nom_carpeta}/{nombre}")
            except Exception as e_del:
                _log_vigilante(f"Error eliminando albarán antiguo {nom_carpeta}/{nombre}: {e_del}")

    if eliminados:
        resumen = ", ".join(eliminados[:5]) + ("..." if len(eliminados) > 5 else "")
        _log_vigilante(f"Auto-limpieza (>{dias}d): {len(eliminados)} albaranes eliminados ({resumen})")
        print(f"[Auto-limpieza >{dias}d] Eliminados {len(eliminados)} archivos antiguos.")
    return eliminados

def vigilar_carpetas():
    import threading
    print("==================================================")
    print("   VIGILANTE BLITZ STOCK ACTIVO (AVISOS TELEGRAM)")
    print("==================================================")
    _log_vigilante(f"Vigilante iniciado (PID={os.getpid()})")
    archivos_conocidos = set()
    
    # Lectura inicial de lo que ya está en cola para no duplicar avisos al arrancar
    for carpeta in CARPETAS_ENTRADA:
        if os.path.exists(carpeta):
            try:
                for f in os.listdir(carpeta):
                    if f.lower().endswith(EXTENSIONES_ALBARAN):
                        archivos_conocidos.add(os.path.join(carpeta, f))
            except OSError:
                pass
                    
    print(f"Estado inicial: {len(archivos_conocidos)} albaranes existentes monitorizados.")
    
    # Comprobación inicial: limpiar archivados y asegurar que todo pendiente local esté en GitHub
    try:
        limpiar_albaranes_archivados_local()
        sincronizar_pendientes_con_github()
    except Exception as e:
        _log_vigilante(f"Error arranque sync: {e}")

    # Comprobación de copia de seguridad semanal y auto-limpieza (>75 días) al arrancar
    def _backup_inicial():
        try:
            limpiar_albaranes_antiguos(dias=75)
        except Exception as e_clean:
            _log_vigilante(f"Error auto-limpieza arranque: {e_clean}")
        try:
            from copia_seguridad import verificar_y_ejecutar_semanal
            verificar_y_ejecutar_semanal()
        except Exception as e:
            print(f"[Backup] Error: {e}")
        try:
            import modulo_facturas
            res_f = modulo_facturas.sincronizar_buzon_facturas_con_github(notificar_telegram=False)
            if res_f.get("descargados") or res_f.get("subidos_github"):
                _log_vigilante(f"Facturas arranque sync: desc={res_f.get('descargados')} gh={res_f.get('subidos_github')}")
        except Exception as e_fac0:
            _log_vigilante(f"Error facturas arranque: {e_fac0}")
        try:
            import modulo_eventos
            cant_ev0, msg_ev0 = modulo_eventos.sincronizar_carpeta_eventos()
            if cant_ev0 > 0:
                _log_vigilante(f"Eventos arranque sync: {msg_ev0}")
        except Exception as e_ev0:
            _log_vigilante(f"Error eventos arranque: {e_ev0}")
    threading.Thread(target=_backup_inicial, daemon=True).start()
        
    ciclo_backup = 0
    pendientes_reintento = set()
    _lock_horarias = threading.Lock()
    _lock_facturas = threading.Lock()
    _lock_eventos = threading.Lock()
    while True:
        time.sleep(3) # Comprobar cada 3 segundos
        try:
            archivos_actuales = set()
            for carpeta in CARPETAS_ENTRADA:
                if os.path.exists(carpeta):
                    try:
                        nombres = os.listdir(carpeta)
                    except OSError:
                        continue
                    for f in nombres:
                        if f.lower().endswith(EXTENSIONES_ALBARAN):
                            ruta_p = os.path.join(carpeta, f)
                            try:
                                if os.path.isfile(ruta_p) and os.path.getsize(ruta_p) > 0:
                                    archivos_actuales.add(ruta_p)
                            except OSError:
                                pass
                            
            nuevos = sorted(archivos_actuales - archivos_conocidos)
            
            for ruta_nueva in nuevos:
                try:
                    ok = procesar_nuevo_albaran(ruta_nueva, notificar=True)
                    if ok:
                        archivos_conocidos.add(ruta_nueva)
                    else:
                        pendientes_reintento.add(ruta_nueva)
                        archivos_conocidos.add(ruta_nueva)
                except Exception as e:
                    print(f"Error procesando {ruta_nueva}: {e}")
                    _log_vigilante(f"Error procesando {ruta_nueva}: {e}")
                    pendientes_reintento.add(ruta_nueva)

            # Reintentar cualquier subida a GitHub que hubiera fallado (sin reenviar Telegram)
            if pendientes_reintento:
                a_reintentar = list(pendientes_reintento)
                for ruta_retry in a_reintentar:
                    try:
                        if not os.path.isfile(ruta_retry):
                            pendientes_reintento.discard(ruta_retry)
                            continue
                        if procesar_nuevo_albaran(ruta_retry, notificar=False):
                            pendientes_reintento.discard(ruta_retry)
                    except Exception as e_retry:
                        _log_vigilante(f"Error reintento {ruta_retry}: {e_retry}")

            archivos_conocidos &= archivos_actuales
            
            # Limpiar albaranes archivados localmente cada ~15 s
            if ciclo_backup % 5 == 0:
                try:
                    limpiar_albaranes_archivados_local()
                except Exception:
                    pass

            # Reconciliación periódica cada ~45 s: si hay algún archivo local no archivado que falte en GitHub, subirlo
            if ciclo_backup % 15 == 0 and archivos_actuales:
                try:
                    sincronizar_pendientes_con_github()
                except Exception as e_rec:
                    _log_vigilante(f"Error reconciliación periódica: {e_rec}")

            # Buzón de Facturas IMAP -> Entrada_Facturas + GitHub cada ~3 min en segundo plano (no bloqueante)
            if ciclo_backup % 60 == 0:
                def _reconciliar_facturas_bg():
                    if not _lock_facturas.acquire(blocking=False):
                        return
                    try:
                        import modulo_facturas
                        res_f = modulo_facturas.sincronizar_buzon_facturas_con_github(notificar_telegram=True)
                        if res_f.get("descargados") or res_f.get("subidos_github"):
                            _log_vigilante(f"Facturas IMAP/GH sync: desc={res_f.get('descargados')} gh={res_f.get('subidos_github')}")
                        elif res_f.get("error"):
                            _log_vigilante(f"Facturas IMAP aviso: {res_f.get('error')}")
                    except Exception as e_fac:
                        _log_vigilante(f"Error facturas background: {e_fac}")
                    finally:
                        _lock_facturas.release()
                try:
                    threading.Thread(target=_reconciliar_facturas_bg, daemon=True).start()
                except Exception as e_thf:
                    _log_vigilante(f"Error lanzando hilo facturas: {e_thf}")

            # Carpeta local de Eventos Food Truck -> Registro_Eventos_FoodTruck.csv + GitHub cada ~10 min (no bloqueante)
            if ciclo_backup > 0 and ciclo_backup % 200 == 0:
                def _reconciliar_eventos_bg():
                    if not _lock_eventos.acquire(blocking=False):
                        return
                    try:
                        import modulo_eventos
                        cant_ev, msg_ev = modulo_eventos.sincronizar_carpeta_eventos()
                        if cant_ev > 0:
                            _log_vigilante(f"Eventos auto-sync: {msg_ev}")
                    except Exception as e_ev:
                        _log_vigilante(f"Error eventos background: {e_ev}")
                    finally:
                        _lock_eventos.release()
                try:
                    threading.Thread(target=_reconciliar_eventos_bg, daemon=True).start()
                except Exception as e_thev:
                    _log_vigilante(f"Error lanzando hilo eventos: {e_thev}")
            
            ciclo_backup += 1
            if ciclo_backup >= 1200: # ~1 hora
                ciclo_backup = 0
                def _tareas_horarias():
                    if not _lock_horarias.acquire(blocking=False):
                        return
                    try:
                        try:
                            limpiar_albaranes_antiguos(dias=75)
                        except Exception as e_clean:
                            _log_vigilante(f"Error auto-limpieza horaria: {e_clean}")
                        try:
                            from copia_seguridad import verificar_y_ejecutar_semanal
                            verificar_y_ejecutar_semanal()
                        except Exception:
                            pass
                        try:
                            import modulo_alertas_stock
                            modulo_alertas_stock.disparar_alertas_externas_si_corresponde(minutos_cooldown=120)
                        except Exception as e:
                            print(f"[Alertas Stock Background] Error: {e}")
                    finally:
                        _lock_horarias.release()
                try:
                    threading.Thread(target=_tareas_horarias, daemon=True).start()
                except Exception as e:
                    _log_vigilante(f"Error lanzando tareas horarias: {e}")
        except Exception as e_loop:
            _log_vigilante(f"Error recuperado en bucle principal: {e_loop}")

if __name__ == "__main__":
    vigilar_carpetas()
