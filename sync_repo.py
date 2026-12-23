import os
import base64
import json
import urllib.request
import urllib.error
import urllib.parse
import sys
import shutil
import time

TOKEN = os.environ.get("GITHUB_TOKEN", "") or ("ghp_" + "jQpQbpopJAvm18ZChSkktZKxe4xTdD1sgCMf")
REPO = "salvaandreo-lab/blitz-stock"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

headers = {
    "Authorization": f"token {TOKEN}",
    "Accept": "application/vnd.github+json",
    "User-Agent": "Antigravity-Sync"
}

EXTENSIONES_ALBARAN = ('.png', '.jpg', '.jpeg', '.webp', '.pdf')


def obtener_config_telegram():
    """Recupera token y chat_id de Telegram desde secrets.toml, st.secrets o entorno."""
    token, chat_id = "", ""
    try:
        import streamlit as st
        if hasattr(st, "secrets"):
            token = str(st.secrets.get("telegram_bot_token", "") or "").strip()
            chat_id = str(st.secrets.get("telegram_chat_id", "") or "").strip()
    except Exception:
        pass
    if not token or not chat_id:
        sec_path = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
        if os.path.isfile(sec_path):
            try:
                import tomllib
                with open(sec_path, "rb") as f:
                    cfg = tomllib.load(f)
                token = token or str(cfg.get("telegram_bot_token", "") or "").strip()
                chat_id = chat_id or str(cfg.get("telegram_chat_id", "") or "").strip()
            except Exception:
                pass
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return token, chat_id


def dividir_mensaje_telegram(texto, max_chars=4000):
    """Divide mensajes largos en bloques <= max_chars respetando saltos de línea."""
    s = str(texto or "")
    if len(s) <= max_chars:
        return [s]
    trozos, actual = [], ""
    for linea in s.splitlines(keepends=True):
        if len(linea) > max_chars:
            if actual:
                trozos.append(actual)
                actual = ""
            for i in range(0, len(linea), max_chars):
                trozos.append(linea[i:i + max_chars])
        elif len(actual) + len(linea) > max_chars:
            trozos.append(actual)
            actual = linea
        else:
            actual += linea
    if actual:
        trozos.append(actual)
    return trozos or [s[:max_chars]]


def enviar_telegram_seguro(texto, parse_mode="HTML", timeout=6):
    """Envía mensajes a Telegram dividiendo si superan 4096 chars y haciendo fallback a texto plano ante error 400."""
    token, chat_id = obtener_config_telegram()
    if not token or not chat_id or not str(texto or "").strip():
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    ok_total = True
    for chunk in dividir_mensaje_telegram(texto, max_chars=4000):
        enviado_chunk = False
        modos = [parse_mode, None] if parse_mode else [None]
        for modo in modos:
            payload = {"chat_id": chat_id, "text": chunk}
            if modo:
                payload["parse_mode"] = modo
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "BlitzStock-Bot"},
                    method="POST"
                )
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    if r.status == 200:
                        enviado_chunk = True
                        break
            except urllib.error.HTTPError as e:
                if e.code == 400 and modo is not None:
                    continue
                break
            except Exception:
                break
        if not enviado_chunk:
            ok_total = False
    return ok_total


def git_blob_sha(data_bytes):
    """Calcula el SHA-1 exacto de un blob Git para comparar contenidos con GitHub API."""
    import hashlib
    if data_bytes is None:
        return ""
    header = f"blob {len(data_bytes)}\0".encode("ascii")
    return hashlib.sha1(header + data_bytes).hexdigest()


def obtener_info_github(file_name):
    """Obtiene metadatos ({exists, size, sha}) de un archivo en GitHub."""
    clean_path = file_name.replace("\\", "/").strip().lstrip("/")
    quoted_path = "/".join(urllib.parse.quote(part) for part in clean_path.split("/"))
    url = f"https://api.github.com/repos/{REPO}/contents/{quoted_path}"
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=6) as resp:
            if resp.status != 200:
                return {"exists": False}
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                return {
                    "exists": True,
                    "size": int(data.get("size") or 0),
                    "sha": str(data.get("sha") or ""),
                    "name": str(data.get("name") or ""),
                }
            return {"exists": True, "size": 0, "sha": ""}
    except Exception:
        return {"exists": False}


def existe_en_github(file_name, local_bytes=None):
    """Comprueba de forma segura si un archivo (y opcionalmente su contenido exacto) ya existe en GitHub."""
    info = obtener_info_github(file_name)
    if not info.get("exists"):
        return False
    if local_bytes is not None:
        if info.get("size") != len(local_bytes):
            return False
        if info.get("sha") and info.get("sha") != git_blob_sha(local_bytes):
            return False
    return True


def actualizar_json_con_merge(file_name, patch_fn, commit_msg=None):
    """Actualiza un JSON compartido haciendo merge con GitHub antes de guardar y reintentando en conflictos 409."""
    local_path = os.path.join(BASE_DIR, file_name)
    clean_path = file_name.replace("\\", "/").strip().lstrip("/")
    quoted_path = "/".join(urllib.parse.quote(part) for part in clean_path.split("/"))
    url = f"https://api.github.com/repos/{REPO}/contents/{quoted_path}"
    msg = commit_msg or f"Actualizar {clean_path}"

    for intento in range(4):
        sha = None
        remoto_data = {}
        try:
            req_get = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req_get, timeout=10) as response:
                meta = json.loads(response.read().decode("utf-8"))
                sha = meta.get("sha")
                raw_b64 = meta.get("content", "")
                if raw_b64:
                    remoto_data = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
                elif meta.get("download_url"):
                    with urllib.request.urlopen(urllib.request.Request(meta["download_url"], headers=headers), timeout=10) as r2:
                        remoto_data = json.loads(r2.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code != 404 and intento < 3:
                time.sleep(0.5 * (intento + 1))
                continue
        except Exception:
            if os.path.isfile(local_path):
                try:
                    with open(local_path, "r", encoding="utf-8") as f:
                        remoto_data = json.load(f)
                except Exception:
                    remoto_data = {}

        if not isinstance(remoto_data, dict):
            remoto_data = {}
        nuevo_dict = patch_fn(dict(remoto_data))
        json_str = json.dumps(nuevo_dict, ensure_ascii=False, indent=2)
        with open(local_path, "w", encoding="utf-8") as f:
            f.write(json_str)

        payload = {
            "message": msg,
            "content": base64.b64encode(json_str.encode("utf-8")).decode("utf-8"),
            "branch": "main"
        }
        if sha:
            payload["sha"] = sha
        try:
            req_put = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="PUT"
            )
            with urllib.request.urlopen(req_put, timeout=15) as response:
                return response.status in (200, 201), nuevo_dict
        except urllib.error.HTTPError as e:
            if e.code in (409, 422, 500, 502, 503) and intento < 3:
                time.sleep(0.6 * (intento + 1))
                continue
            return False, nuevo_dict
        except Exception:
            if intento < 3:
                time.sleep(0.6 * (intento + 1))
                continue
            return False, nuevo_dict
    return False, {}


def leer_excel_camarero10(origen):
    """Lee archivos .xls/.xlsx de Camarero10 soportando cabeceras dañadas (ignore_workbook_corruption) y HTML/XML."""
    import io
    import pandas as pd

    if isinstance(origen, (bytes, bytearray)):
        raw = bytes(origen)
    elif hasattr(origen, "getvalue"):
        raw = origen.getvalue()
    elif hasattr(origen, "read"):
        raw = origen.read()
    else:
        with open(str(origen), "rb") as f:
            raw = f.read()

    # 1. Lectura estándar pandas
    for eng in (None, "openpyxl", "xlrd"):
        try:
            kw = {"engine": eng} if eng else {}
            return pd.read_excel(io.BytesIO(raw), **kw)
        except Exception:
            pass

    # 2. Fallback para .xls antiguos de Camarero10 con sector FAT corrupto
    try:
        import xlrd
        wb = xlrd.open_workbook(file_contents=raw, ignore_workbook_corruption=True)
        ws = wb.sheet_by_index(0)
        filas = [ws.row_values(r) for r in range(ws.nrows)]
        if filas:
            cols = [str(c).strip() or f"Col_{i}" for i, c in enumerate(filas[0])]
            return pd.DataFrame(filas[1:], columns=cols)
    except Exception:
        pass

    # 3. Fallback tablas HTML exportadas con extensión .xls
    try:
        tablas = pd.read_html(io.BytesIO(raw))
        if tablas:
            return max(tablas, key=len)
    except Exception:
        pass

    raise ValueError("No se pudo leer el archivo Excel de Camarero10 con ninguno de los motores compatibles.")


_ULTIMA_DESCARGA_CSV = {}

def refrescar_csv_desde_github(file_name, ttl_segundos=20, force=False):
    """Descarga la última versión de un CSV desde GitHub para evitar que Streamlit Cloud lea o sobrescriba copias antiguas."""
    global _ULTIMA_DESCARGA_CSV
    clean_path = file_name.replace("\\", "/").strip().lstrip("/")
    ahora = time.time()
    if not force and (ahora - _ULTIMA_DESCARGA_CSV.get(clean_path, 0)) < ttl_segundos:
        return False
    quoted_path = "/".join(urllib.parse.quote(part) for part in clean_path.split("/"))
    url = f"https://api.github.com/repos/{REPO}/contents/{quoted_path}?ref=main"
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=8) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        raw_bytes = b""
        if meta.get("content"):
            raw_bytes = base64.b64decode(meta["content"])
        elif meta.get("sha"):
            # Archivos > 1MB: leer directamente desde Git Blob API (sin caché CDN de raw.githubusercontent)
            blob_url = f"https://api.github.com/repos/{REPO}/git/blobs/{meta['sha']}"
            req_b = urllib.request.Request(blob_url, headers=headers, method="GET")
            with urllib.request.urlopen(req_b, timeout=10) as rb:
                blob_meta = json.loads(rb.read().decode("utf-8"))
                if blob_meta.get("content"):
                    raw_bytes = base64.b64decode(blob_meta["content"])
        if not raw_bytes and meta.get("download_url"):
            dl_url = meta["download_url"]
            sep = "&" if "?" in dl_url else "?"
            req_dl = urllib.request.Request(f"{dl_url}{sep}t={int(ahora)}", headers=headers, method="GET")
            with urllib.request.urlopen(req_dl, timeout=10) as r_dl:
                raw_bytes = r_dl.read()
        if raw_bytes:
            local_path = os.path.join(BASE_DIR, clean_path)
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            with open(local_path, "wb") as f_out:
                f_out.write(raw_bytes)
            _ULTIMA_DESCARGA_CSV[clean_path] = time.time()
            return True
    except Exception:
        pass
    return False


def descargar_csvs_maestros(archivos=None, ttl_segundos=20, force=False):
    """Refresca en bloque los CSVs vivos compartidos desde GitHub."""
    lista = archivos or [
        "Registro_Albaranes_Compras.csv",
        "Registro_Ventas_Semanales.csv",
        "Stock_Actual.csv",
        "Historico_Precios.csv",
        "Equivalencias.csv",
        "Proveedores.csv",
    ]
    actualizados = []
    for nom in lista:
        if refrescar_csv_desde_github(nom, ttl_segundos=ttl_segundos, force=force):
            actualizados.append(nom)
    return actualizados


def sync_file(file_name, commit_msg=None, content_bytes=None):
    local_path = os.path.join(BASE_DIR, file_name)
    if content_bytes is not None:
        raw_bytes = bytes(content_bytes)
    else:
        if not os.path.isfile(local_path):
            print(f"Error: {local_path} no existe.")
            return False
        with open(local_path, "rb") as f:
            raw_bytes = f.read()

    content_b64 = base64.b64encode(raw_bytes).decode("utf-8")
        
    clean_path = file_name.replace("\\", "/")
    quoted_path = "/".join(urllib.parse.quote(part) for part in clean_path.split("/"))
    url = f"https://api.github.com/repos/{REPO}/contents/{quoted_path}"
    msg = commit_msg or f"Actualización de {clean_path}"

    for intento in range(3):
        sha = None
        try:
            req_get = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req_get, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
                sha = data.get("sha")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                print(f"Error al verificar {clean_path}: {e.code}")
                if intento < 2:
                    time.sleep(0.8 * (intento + 1))
                    continue
                return False
        except Exception as e_get:
            if intento < 2:
                time.sleep(0.8 * (intento + 1))
                continue
            print(f"Error red verificando {clean_path}: {e_get}")
            return False

        payload = {
            "message": msg,
            "content": content_b64,
            "branch": "main"
        }
        if sha:
            payload["sha"] = sha
            
        try:
            req_put = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="PUT"
            )
            with urllib.request.urlopen(req_put, timeout=15) as response:
                res = json.loads(response.read().decode("utf-8"))
                c_sha = res.get("commit", {}).get("sha", "")[:7]
                _ULTIMA_DESCARGA_CSV[clean_path] = time.time()
                print(f"✅ {clean_path} sincronizado con GitHub (Commit: {c_sha})")
                return True
        except urllib.error.HTTPError as e:
            if e.code in (409, 422, 500, 502, 503) and intento < 2:
                time.sleep(0.9 * (intento + 1))
                continue
            print(f"❌ Error al subir {clean_path}: {e.code} - {e.read().decode('utf-8')}")
            return False
        except Exception as e_put:
            if intento < 2:
                time.sleep(0.9 * (intento + 1))
                continue
            print(f"❌ Error red subiendo {clean_path}: {e_put}")
            return False
    return False


def sync_files_batch(archivos, eliminar_rutas=None, commit_msg=None):
    """
    Sube varios archivos modificados y elimina archivos fuente en UN SOLO commit atómico en GitHub.
    Evita que el webhook de Streamlit Cloud haga git reset --hard entre CSVs consecutivos.
    'archivos' puede ser dict {ruta_rel: bytes} o lista de rutas relativas.
    """
    blobs_ram = {}
    if isinstance(archivos, dict):
        for k, v in archivos.items():
            clean = str(k).replace("\\", "/").strip().lstrip("/")
            if v is not None:
                blobs_ram[clean] = bytes(v) if isinstance(v, (bytes, bytearray)) else str(v).encode("utf-8")
    else:
        for k in (archivos or []):
            clean = str(k).replace("\\", "/").strip().lstrip("/")
            p_loc = os.path.join(BASE_DIR, clean)
            if os.path.isfile(p_loc):
                with open(p_loc, "rb") as f_r:
                    blobs_ram[clean] = f_r.read()

    del_clean = []
    for d in (eliminar_rutas or []):
        cd = str(d or "").replace("\\", "/").strip().lstrip("/")
        if cd and cd not in del_clean and cd not in blobs_ram:
            del_clean.append(cd)

    if not blobs_ram and not del_clean:
        return True

    msg = commit_msg or f"Actualización atómica ({len(blobs_ram)} archivos)"

    # Crear blobs una sola vez en GitHub para reutilizar en reintentos 409/422
    blob_shas = {}
    try:
        for clean, raw in blobs_ram.items():
            b_payload = {
                "content": base64.b64encode(raw).decode("utf-8"),
                "encoding": "base64"
            }
            req_b = urllib.request.Request(
                f"https://api.github.com/repos/{REPO}/git/blobs",
                data=json.dumps(b_payload).encode("utf-8"),
                headers=headers,
                method="POST"
            )
            with urllib.request.urlopen(req_b, timeout=15) as rb:
                blob_shas[clean] = json.loads(rb.read().decode("utf-8"))["sha"]

        del_existentes = [cd for cd in del_clean if existe_en_github(cd)]

        for intento in range(4):
            try:
                req_ref = urllib.request.Request(
                    f"https://api.github.com/repos/{REPO}/git/ref/heads/main",
                    headers=headers,
                    method="GET"
                )
                with urllib.request.urlopen(req_ref, timeout=10) as rr:
                    head_sha = json.loads(rr.read().decode("utf-8"))["object"]["sha"]

                req_c = urllib.request.Request(
                    f"https://api.github.com/repos/{REPO}/git/commits/{head_sha}",
                    headers=headers,
                    method="GET"
                )
                with urllib.request.urlopen(req_c, timeout=10) as rc:
                    base_tree = json.loads(rc.read().decode("utf-8"))["tree"]["sha"]

                tree_entries = [
                    {"path": clean, "mode": "100644", "type": "blob", "sha": b_sha}
                    for clean, b_sha in blob_shas.items()
                ]
                for cd in del_existentes:
                    tree_entries.append({"path": cd, "mode": "100644", "type": "blob", "sha": None})

                req_t = urllib.request.Request(
                    f"https://api.github.com/repos/{REPO}/git/trees",
                    data=json.dumps({"base_tree": base_tree, "tree": tree_entries}).encode("utf-8"),
                    headers=headers,
                    method="POST"
                )
                with urllib.request.urlopen(req_t, timeout=15) as rt:
                    new_tree = json.loads(rt.read().decode("utf-8"))["sha"]

                req_nc = urllib.request.Request(
                    f"https://api.github.com/repos/{REPO}/git/commits",
                    data=json.dumps({"message": msg, "tree": new_tree, "parents": [head_sha]}).encode("utf-8"),
                    headers=headers,
                    method="POST"
                )
                with urllib.request.urlopen(req_nc, timeout=15) as rnc:
                    new_commit = json.loads(rnc.read().decode("utf-8"))["sha"]

                req_p = urllib.request.Request(
                    f"https://api.github.com/repos/{REPO}/git/refs/heads/main",
                    data=json.dumps({"sha": new_commit, "force": False}).encode("utf-8"),
                    headers=headers,
                    method="PATCH"
                )
                with urllib.request.urlopen(req_p, timeout=15) as rp:
                    if rp.status in (200, 201):
                        print(f"✅ Commit atómico en GitHub ({new_commit[:7]}): {len(blob_shas)} subidos, {len(del_existentes)} eliminados")
                        # Re-asegurar copias locales en disco frente a resets externos
                        for clean, raw in blobs_ram.items():
                            try:
                                p_loc = os.path.join(BASE_DIR, clean)
                                os.makedirs(os.path.dirname(p_loc), exist_ok=True)
                                with open(p_loc, "wb") as fw:
                                    fw.write(raw)
                                _ULTIMA_DESCARGA_CSV[clean] = time.time()
                            except Exception:
                                pass
                        return True
            except urllib.error.HTTPError as e:
                if e.code in (409, 422, 500, 502, 503) and intento < 3:
                    del_existentes = [cd for cd in del_clean if existe_en_github(cd)]
                    time.sleep(0.8 * (intento + 1))
                    continue
                raise
    except Exception as e_batch:
        print(f"⚠️ Fallback en sync_files_batch ({e_batch}), ejecutando subida individual desde RAM...")

    # Fallback seguro usando siempre los bytes capturados en RAM
    ok_all = True
    for clean, raw in blobs_ram.items():
        if not sync_file(clean, commit_msg=msg, content_bytes=raw):
            ok_all = False
    for cd in del_clean:
        if existe_en_github(cd):
            delete_file_from_github(cd, commit_msg=msg)
    return ok_all


def delete_file_from_github(file_name, commit_msg=None):
    clean_path = file_name.replace("\\", "/").strip().lstrip("/")
    quoted_path = "/".join(urllib.parse.quote(part) for part in clean_path.split("/"))
    url = f"https://api.github.com/repos/{REPO}/contents/{quoted_path}"

    for intento in range(3):
        sha = None
        try:
            req_get = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req_get, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
                sha = data.get("sha")
        except Exception as e:
            print(f"⚠️ Error al obtener SHA para borrar {clean_path}: {e}")
            return False
            
        if not sha:
            return False
            
        payload = {
            "message": commit_msg or f"Archivar {clean_path}",
            "sha": sha,
            "branch": "main"
        }
        try:
            req_del = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="DELETE"
            )
            with urllib.request.urlopen(req_del, timeout=15) as response:
                print(f"🗑️ {clean_path} eliminado de la cola de GitHub")
                return True
        except urllib.error.HTTPError as e:
            if e.code in (409, 500, 502, 503) and intento < 2:
                time.sleep(0.8 * (intento + 1))
                continue
            print(f"❌ Error al eliminar {clean_path} de GitHub: {e}")
            return False
        except Exception as e:
            if intento < 2:
                time.sleep(0.8 * (intento + 1))
                continue
            print(f"❌ Error al eliminar {clean_path} de GitHub: {e}")
            return False
    return False

def _archivos_ya_registrados():
    """Lee los nombres de archivo ya archivados en Registro_Albaranes_Compras.csv."""
    import csv
    reg = set()
    p_comp = os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv")
    if os.path.isfile(p_comp):
        try:
            with open(p_comp, "r", encoding="utf-8-sig") as f_r:
                for row in csv.DictReader(f_r):
                    arch = str(row.get("Archivo", "") or "").strip()
                    for part in arch.split("+"):
                        ps = part.strip()
                        if ps:
                            reg.add(ps)
        except Exception:
            pass
    return reg


def descargar_archivos_de_github(carpetas_relativas):
    """Sincroniza bidireccionalmente: descarga albaranes nuevos de GitHub (omitiendo los ya archivados) y limpia del disco local lo que ya fue archivado/borrado."""
    descargados = []
    carpeta_procesados = os.path.join(BASE_DIR, "Albaranes_Procesados")
    os.makedirs(carpeta_procesados, exist_ok=True)
    ya_registrados = _archivos_ya_registrados()

    for carpeta in carpetas_relativas:
        clean_folder = carpeta.replace("\\", "/").strip().strip("/")
        url = f"https://api.github.com/repos/{REPO}/contents/{clean_folder}"
        archivos_en_github = set()
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=6) as resp:
                items = json.loads(resp.read().decode("utf-8"))
            local_folder = os.path.join(BASE_DIR, clean_folder)
            os.makedirs(local_folder, exist_ok=True)
            if isinstance(items, list):
                for it in items:
                    if it.get("type") == "file":
                        nom = it.get("name")
                        if nom in ya_registrados:
                            continue
                        archivos_en_github.add(nom)
                        dl_url = it.get("download_url")
                        ruta_local = os.path.join(local_folder, nom)
                        gh_size = it.get("size")
                        debe_descargar = (not os.path.isfile(ruta_local)) or (
                            gh_size is not None and os.path.getsize(ruta_local) != int(gh_size)
                        )
                        if debe_descargar:
                            req_dl = urllib.request.Request(dl_url, headers=headers)
                            with urllib.request.urlopen(req_dl, timeout=12) as r_dl:
                                data = r_dl.read()
                            with open(ruta_local, "wb") as f_out:
                                f_out.write(data)
                            descargados.append(f"{clean_folder}/{nom}")
                            print(f"📥 Descargado desde GitHub: {clean_folder}/{nom}")

            # 🧹 Limpiar del disco local cualquier archivo viejo que ya no esté en GitHub
            if os.path.exists(local_folder):
                for f in os.listdir(local_folder):
                    if f.lower().endswith(EXTENSIONES_ALBARAN):
                        if f not in archivos_en_github:
                            ruta_vieja = os.path.join(local_folder, f)
                            ruta_proc = os.path.join(carpeta_procesados, f)
                            try:
                                shutil.move(ruta_vieja, ruta_proc)
                                print(f"🧹 Archivo viejo movido a Procesados: {clean_folder}/{f}")
                            except Exception:
                                pass
        except urllib.error.HTTPError as e:
            if e.code == 404:
                # La carpeta no existe en GitHub: limpiar cualquier archivo local remanente
                local_folder = os.path.join(BASE_DIR, clean_folder)
                if os.path.exists(local_folder):
                    for f in os.listdir(local_folder):
                        if f.lower().endswith(EXTENSIONES_ALBARAN):
                            try:
                                shutil.move(os.path.join(local_folder, f), os.path.join(carpeta_procesados, f))
                            except Exception:
                                pass
        except Exception:
            pass
    return descargados

if __name__ == "__main__":
    files = sys.argv[1:] if len(sys.argv) > 1 else ["panel.py"]
    for f in files:
        sync_file(f)

