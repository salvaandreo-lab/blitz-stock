/**
 * =========================================================================
 * BLITZ FOOD - VIGILANTE DE ALBARANES EN LA NUBE (GOOGLE APPS SCRIPT)
 * =========================================================================
 * Este script corre 24/7 en los servidores de Google Drive.
 * No requiere que ningún ordenador o portátil esté encendido.
 * 
 * Funciones:
 * 1. Monitorea las carpetas de Entrada en Google Drive cada 1 minuto.
 * 2. Si entra un albarán nuevo, envía notificación instantánea a Telegram.
 * 3. Lo sube automáticamente a GitHub para que aparezca en blitzstock.streamlit.app
 * =========================================================================
 */

/**
 * IMPORTANTE DE SEGURIDAD:
 * Configura las credenciales en Google Apps Script -> Configuración del proyecto -> Propiedades de secuencia de comandos:
 *   - TELEGRAM_BOT_TOKEN
 *   - TELEGRAM_CHAT_ID
 *   - GITHUB_TOKEN
 * Nunca guardes tokens en texto plano dentro del código fuente.
 */
function obtenerConfig() {
  const props = PropertiesService.getScriptProperties();
  return {
    TELEGRAM_BOT_TOKEN: props.getProperty("TELEGRAM_BOT_TOKEN") || "",
    TELEGRAM_CHAT_ID: props.getProperty("TELEGRAM_CHAT_ID") || "",
    GITHUB_TOKEN: props.getProperty("GITHUB_TOKEN") || "",
    GITHUB_REPO: props.getProperty("GITHUB_REPO") || "salvaandreo-lab/blitz-stock",
    BRANCH: props.getProperty("BRANCH") || "main"
  };
}

const CENTROS = {
  "Entrada_Juan_Borbon": "Blitz Juan de Borbón",
  "Entrada_Ronda_Sur": "Blitz Ronda Sur",
  "Entrada_FoodTruck_1": "Food Truck Grande",
  "Entrada_FoodTruck_2": "Food Truck Pequeña",
  "Albaranes_Pendientes": "Albaranes Pendientes"
};

function vigilarAlbaranes() {
  const CONFIG = obtenerConfig();
  if (!CONFIG.GITHUB_TOKEN) {
    Logger.log("Falta GITHUB_TOKEN en Propiedades del Script de Apps Script.");
    return;
  }
  const props = PropertiesService.getScriptProperties();
  let processedIds = (props.getProperty("PROCESSED_FILE_IDS") || "").split(",").filter(Boolean);

  // Filtro de seguridad: solo procesar archivos de las últimas 18 horas (del día de hoy)
  const limiteAntiguedad = Date.now() - (18 * 60 * 60 * 1000);

  for (const [folderName, centroNombre] of Object.entries(CENTROS)) {
    const folders = DriveApp.getFoldersByName(folderName);
    while (folders.hasNext()) {
      const folder = folders.next();
      const files = folder.getFiles();
      
      while (files.hasNext()) {
        const file = files.next();
        const fileId = file.getId();
        const fileName = file.getName();
        
        // 1. Procesar imágenes y PDFs
        const ext = fileName.toLowerCase();
        if (!ext.endsWith(".jpg") && !ext.endsWith(".jpeg") && !ext.endsWith(".png") && !ext.endsWith(".webp") && !ext.endsWith(".pdf")) {
          continue;
        }

        // 2. Si el archivo es antiguo (más de 18 horas), ignorarlo siempre
        if (file.getDateCreated().getTime() < limiteAntiguedad) {
          continue;
        }

        // 3. Si ya lo procesamos en ciclos anteriores, saltar
        if (processedIds.includes(fileId)) {
          continue;
        }

        // 4. Evitar duplicar avisos si el vigilante local ya subió el archivo exacto a GitHub
        const originalPath = `${folderName}/${fileName}`;
        if (comprobarExisteEnGithub(originalPath, CONFIG)) {
          Logger.log(`Ya presente en GitHub (omitido para no duplicar Telegram): ${originalPath}`);
          processedIds.push(fileId);
          continue;
        }

        const lock = LockService.getScriptLock();
        lock.waitLock(10000);
        try {
          let githubPath = originalPath;
          let nombreFinal = fileName;
          if (comprobarExisteEnGithub(githubPath, CONFIG)) {
            processedIds.push(fileId);
            continue;
          }

          Logger.log(`Nuevo albarán detectado: ${nombreFinal} en ${centroNombre}`);
          const subido = subirAGithub(file, githubPath, `Nuevo albarán en ${centroNombre}: ${nombreFinal}`, CONFIG);
          if (subido) {
            enviarTelegram(centroNombre, nombreFinal, CONFIG);
            Logger.log(`Subido con éxito a GitHub: ${githubPath}`);
            processedIds.push(fileId);
          } else {
            Logger.log(`Reintentará en el próximo ciclo: ${githubPath}`);
          }
        } finally {
          lock.releaseLock();
        }
      }
    }
  }

  // Mantener solo los últimos 300 IDs para optimizar espacio
  if (processedIds.length > 300) {
    processedIds = processedIds.slice(-300);
  }
  props.setProperty("PROCESSED_FILE_IDS", processedIds.join(","));
}

function comprobarExisteEnGithub(path, CONFIG) {
  const cleanPath = path.split("/").map(encodeURIComponent).join("/");
  const url = `https://api.github.com/repos/${CONFIG.GITHUB_REPO}/contents/${cleanPath}`;
  const options = {
    method: "get",
    headers: {
      "Authorization": `token ${CONFIG.GITHUB_TOKEN}`,
      "Accept": "application/vnd.github+json",
      "User-Agent": "Blitz-AppsScript-Watchdog"
    },
    muteHttpExceptions: true
  };
  try {
    const resp = UrlFetchApp.fetch(url, options);
    return resp.getResponseCode() === 200;
  } catch (e) {
    return false;
  }
}

function subirAGithub(file, path, commitMessage, CONFIG) {
  const cleanPath = path.split("/").map(encodeURIComponent).join("/");
  const url = `https://api.github.com/repos/${CONFIG.GITHUB_REPO}/contents/${cleanPath}`;
  
  const blob = file.getBlob();
  const base64Content = Utilities.base64Encode(blob.getBytes());
  
  const payload = {
    message: commitMessage,
    content: base64Content,
    branch: CONFIG.BRANCH
  };
  
  const options = {
    method: "put",
    contentType: "application/json",
    headers: {
      "Authorization": `token ${CONFIG.GITHUB_TOKEN}`,
      "Accept": "application/vnd.github+json",
      "User-Agent": "Blitz-AppsScript-Watchdog"
    },
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  };
  
  try {
    const resp = UrlFetchApp.fetch(url, options);
    const code = resp.getResponseCode();
    return code === 200 || code === 201;
  } catch (e) {
    Logger.log(`Error al subir a GitHub: ${e}`);
    return false;
  }
}

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function enviarTelegram(centro, nombreArchivo, CONFIG) {
  if (!CONFIG || !CONFIG.TELEGRAM_BOT_TOKEN || !CONFIG.TELEGRAM_CHAT_ID) {
    return false;
  }
  const url = `https://api.telegram.org/bot${CONFIG.TELEGRAM_BOT_TOKEN}/sendMessage`;
  const texto = 
    `🔔 <b>¡TIENES UN ALBARÁN PENDIENTE!</b>\n\n` +
    `📍 <b>Centro:</b> ${escapeHtml(centro)}\n` +
    `📄 <b>Archivo:</b> <code>${escapeHtml(nombreArchivo)}</code>\n\n` +
    `👀 <i>Albarán subido desde el centro. Ya disponible en Blitz Stock para revisar y archivar.</i>`;

  const payload = {
    chat_id: CONFIG.TELEGRAM_CHAT_ID,
    text: texto,
    parse_mode: "HTML"
  };

  const options = {
    method: "post",
    contentType: "application/json; charset=utf-8",
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  };

  try {
    const resp = UrlFetchApp.fetch(url, options);
    return resp.getResponseCode() === 200;
  } catch (e) {
    Logger.log(`Error Telegram: ${e}`);
    return false;
  }
}
