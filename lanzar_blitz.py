import os
import sys
import time
import urllib.request
import subprocess
import webbrowser

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)

def is_server_ready():
    try:
        with urllib.request.urlopen("http://localhost:8501", timeout=1) as resp:
            return resp.status == 200
    except Exception:
        return False

# 1. Usar entorno virtual con dependencias o python.exe real
venv_python = r"C:\Users\BLITZFOOD\.blitz_venv\Scripts\python.exe"
if os.path.exists(venv_python):
    python_exe = venv_python
else:
    python_exe = sys.executable.lower().replace("pythonw.exe", "python.exe")

# Flags para proceso en segundo plano 100% independiente (DETACHED + NO_WINDOW)
DETACHED_FLAGS = 0x00000008 | 0x00000200 | 0x08000000

# 2. Si el servidor Streamlit no está corriendo, arrancarlo
if not is_server_ready():
    try:
        import threading
        from win11toast import toast
        def _toast_inicio():
            try:
                toast("🍔 Blitz Stock", "Iniciando Centro de Mando en segundo plano...", duration="short")
            except Exception:
                pass
        threading.Thread(target=_toast_inicio, daemon=True).start()
    except Exception:
        pass

    # Arrancar Streamlit en segundo plano permanente
    log_streamlit = open(os.path.join(BASE_DIR, "streamlit.log"), "a", encoding="utf-8")
    subprocess.Popen(
        [python_exe, "-m", "streamlit", "run", "panel.py", "--server.port", "8501", "--server.headless", "true"],
        cwd=BASE_DIR,
        stdin=subprocess.DEVNULL,
        stdout=log_streamlit,
        stderr=subprocess.STDOUT,
        creationflags=DETACHED_FLAGS
    )
    
    # Arrancar vigilante de notificaciones si no está
    try:
        log_notif = open(os.path.join(BASE_DIR, "notificaciones.log"), "a", encoding="utf-8")
        subprocess.Popen(
            [python_exe, "notificaciones.py"], 
            cwd=BASE_DIR, 
            stdin=subprocess.DEVNULL,
            stdout=log_notif,
            stderr=subprocess.STDOUT,
            creationflags=DETACHED_FLAGS
        )
    except Exception:
        pass

    # Esperar activamente hasta que el servidor esté listo (hasta 60 seg)
    for _ in range(120):
        time.sleep(0.5)
        if is_server_ready():
            break

# Si se ejecuta en modo inicio silencioso (al arrancar Windows), salimos aquí sin abrir navegador
if "--no-browser" in sys.argv or "--silent" in sys.argv:
    sys.exit(0)

# 3. Abrir en Chrome directamente o navegador por defecto
chrome_path = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
url = "http://localhost:8501"

opened = False
if os.path.exists(chrome_path):
    try:
        subprocess.Popen([chrome_path, url])
        opened = True
    except Exception:
        pass

if not opened:
    try:
        os.startfile(url)
        opened = True
    except Exception:
        pass

if not opened:
    webbrowser.open(url)
