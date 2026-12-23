/**
 * =========================================================================
 * BLITZ FOOD - VIGILANTE DE ALBARANES EN LA NUBE (GOOGLE APPS SCRIPT)
 * =========================================================================
 * Este script corre 24/7 en los servidores de Google Drive.
 * No requiere que ningún ordenador o portátil esté encendido.
 * 
 * Funciones:
 * 1. vigilarAlbaranes(): Monitorea las carpetas de Entrada en Google Drive cada 1 minuto.
 * 2. vigilarCorreosFacturas(): Monitorea Gmail con la etiqueta Facturas_Blitz cada 5 minutos
 *    y sube PDFs/imágenes/ZIPs adjuntos a Entrada_Facturas/ en GitHub (Paso 2B Piloto).
 * 3. Notifica al instante por Telegram sin depender de tener ningún PC encendido.
 * =========================================================================
 */

/**
 * IMPORTANTE DE SEGURIDAD:
 * Configura las credenciales en Google Apps Script -> Configuración del proyecto -> Propiedades de secuencia de comandos:
 *   - TELEGRAM_BOT_TOKEN
 *   - TELEGRAM_CHAT_ID
 *   - GITHUB_TOKEN
 *   - (Opcional) FACTURAS_GMAIL_QUERY (por defecto: "label:Facturas_Blitz has:attachment newer_than:14d")
 * Nunca guardes tokens en texto plano dentro del código fuente.
 */
function obtenerConfig() {
  const props = PropertiesService.getScriptProperties();
  return {
    TELEGRAM_BOT_TOKEN: props.getProperty("TELEGRAM_BOT_TOKEN") || "",
    TELEGRAM_CHAT_ID: props.getProperty("TELEGRAM_CHAT_ID") || "",
    GITHUB_TOKEN: props.getProperty("GITHUB_TOKEN") || "",
    GITHUB_REPO: props.getProperty("GITHUB_REPO") || "salvaandreo-lab/blitz-stock",
    BRANCH: props.getProperty("BRANCH") || "main",
    FACTURAS_GMAIL_QUERY: props.getProperty("FACTURAS_GMAIL_QUERY") || "label:Facturas_Blitz has:attachment newer_than:14d"
  };
}

const CENTROS = {
  "Entrada_Juan_Borbon": "Blitz Juan de Borbón",
  "Entrada_Ronda_Sur": "Blitz Ronda Sur",
  "Entrada_FoodTruck_1": "Food Truck Grande",
  "Entrada_FoodTruck_2": "Food Truck Pequeña",
  "Albaranes_Pendientes": "Albaranes Pendientes"
};

function notificarFalloCritico(mensaje, CONFIG) {
  const props = PropertiesService.getScriptProperties();
  const ahora = Date.now();
  const ultimoAviso = Number(props.getProperty("LAST_ERROR_ALERT_TS") || "0");
  if ((ahora - ultimoAviso) >= (6 * 60 * 60 * 1000) && CONFIG && CONFIG.TELEGRAM_BOT_TOKEN && CONFIG.TELEGRAM_CHAT_ID) {
    try {
      const url = `https://api.telegram.org/bot${CONFIG.TELEGRAM_BOT_TOKEN}/sendMessage`;
      UrlFetchApp.fetch(url, {
        method: "post",
        contentType: "application/json; charset=utf-8",
        payload: JSON.stringify({
          chat_id: CONFIG.TELEGRAM_CHAT_ID,
          text: `⚠️ <b>ERROR EN VIGILANTE APPS SCRIPT</b>\n\n${escapeHtml(mensaje)}`,
          parse_mode: "HTML"
        }),
        muteHttpExceptions: true
      });
      props.setProperty("LAST_ERROR_ALERT_TS", String(ahora));
    } catch (eTg) {
      Logger.log(`Error enviando alerta Telegram: ${eTg}`);
    }
  }
  throw new Error(mensaje);
}

function vigilarAlbaranes() {
  const CONFIG = obtenerConfig();
  if (!CONFIG.GITHUB_TOKEN) {
    notificarFalloCritico("Falta GITHUB_TOKEN en Propiedades de secuencia de comandos de Apps Script.", CONFIG);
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

        // 4. Evitar duplicar avisos SOLO si el contenido exacto ya está en GitHub; si es otro escaneo en el mismo minuto, renombrar
        const blob = file.getBlob();
        const bytes = blob.getBytes();
        const resolucionPre = resolverDestinoUnicoGithub(folderName, fileName, bytes, CONFIG);
        if (resolucionPre.status === "duplicate") {
          Logger.log(`Ya presente en GitHub con mismo contenido (omitido): ${resolucionPre.path}`);
          processedIds.push(fileId);
          continue;
        }

        const lock = LockService.getScriptLock();
        lock.waitLock(10000);
        try {
          const resolucion = resolverDestinoUnicoGithub(folderName, fileName, bytes, CONFIG);
          if (resolucion.status === "duplicate") {
            processedIds.push(fileId);
            continue;
          }
          const githubPath = resolucion.path;
          const nombreFinal = resolucion.nombre;

          Logger.log(`Nuevo albarán detectado: ${nombreFinal} en ${centroNombre}`);
          const subido = subirAGithub(blob, githubPath, `Nuevo albarán en ${centroNombre}: ${nombreFinal}`, CONFIG);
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

function obtenerInfoGithub(path, CONFIG) {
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
    const code = resp.getResponseCode();
    if (code === 401 || code === 403) {
      notificarFalloCritico(`GitHub rechazó GITHUB_TOKEN (HTTP ${code}) en obtenerInfoGithub.`, CONFIG);
    }
    if (code === 200) {
      const data = JSON.parse(resp.getContentText() || "{}");
      return {
        exists: true,
        size: Number(data.size || 0),
        sha: String(data.sha || "")
      };
    }
    return { exists: false, size: 0, sha: "" };
  } catch (e) {
    if (e && String(e.message || e).indexOf("GITHUB_TOKEN") !== -1) {
      throw e;
    }
    return { exists: false, size: 0, sha: "" };
  }
}

function calcularGitBlobSha(bytes) {
  const header = Utilities.newBlob(`blob ${bytes.length}\0`).getBytes();
  const combinado = header.concat(bytes);
  const digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_1, combinado);
  return digest.map(b => ((b < 0 ? b + 256 : b).toString(16)).padStart(2, "0")).join("");
}

function _mismoContenidoGithub(info, bytes, shaCache) {
  if (!info || !info.exists) return false;
  if (info.size !== bytes.length) return false;
  if (!info.sha) return true;
  if (!shaCache.val) {
    shaCache.val = calcularGitBlobSha(bytes);
  }
  return info.sha === shaCache.val;
}

function resolverDestinoUnicoGithub(folderName, fileName, bytes, CONFIG) {
  const shaCache = { val: "" };
  const originalPath = `${folderName}/${fileName}`;
  const info0 = obtenerInfoGithub(originalPath, CONFIG);
  if (!info0.exists) {
    return { status: "upload", path: originalPath, nombre: fileName };
  }
  if (_mismoContenidoGithub(info0, bytes, shaCache)) {
    return { status: "duplicate", path: originalPath, nombre: fileName };
  }

  const dotIdx = fileName.lastIndexOf(".");
  const baseRaw = dotIdx > 0 ? fileName.slice(0, dotIdx) : fileName;
  const ext = dotIdx > 0 ? fileName.slice(dotIdx) : "";
  const base = baseRaw.replace(/\s*\(\d+\)$/, "").trim() || baseRaw;

  for (let k = 1; k <= 20; k++) {
    const candNom = `${base} (${k})${ext}`;
    const candPath = `${folderName}/${candNom}`;
    const infoK = obtenerInfoGithub(candPath, CONFIG);
    if (!infoK.exists) {
      return { status: "upload", path: candPath, nombre: candNom };
    }
    if (_mismoContenidoGithub(infoK, bytes, shaCache)) {
      return { status: "duplicate", path: candPath, nombre: candNom };
    }
  }
  return { status: "upload", path: `${folderName}/${base}_${Date.now()}${ext}`, nombre: `${base}_${Date.now()}${ext}` };
}

function comprobarExisteEnGithub(path, CONFIG) {
  return obtenerInfoGithub(path, CONFIG).exists;
}

function subirAGithub(fileOrBlob, path, commitMessage, CONFIG) {
  const cleanPath = path.split("/").map(encodeURIComponent).join("/");
  const url = `https://api.github.com/repos/${CONFIG.GITHUB_REPO}/contents/${cleanPath}`;
  
  const blob = (fileOrBlob && typeof fileOrBlob.getBlob === "function") ? fileOrBlob.getBlob() : fileOrBlob;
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
    if (code === 401 || code === 403) {
      notificarFalloCritico(`GitHub rechazó GITHUB_TOKEN (HTTP ${code}) al subir ${path}.`, CONFIG);
    }
    return code === 200 || code === 201;
  } catch (e) {
    if (e && String(e.message || e).indexOf("GITHUB_TOKEN") !== -1) {
      throw e;
    }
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

/**
 * =========================================================================
 * PASO 2B: VIGILANTE DE FACTURAS EN GMAIL -> Entrada_Facturas/ (GITHUB)
 * =========================================================================
 * Busca hilos que cumplan FACTURAS_GMAIL_QUERY (por defecto label:Facturas_Blitz
 * has:attachment newer_than:14d), extrae PDFs/imágenes (incluso dentro de .zip),
 * los sube a Entrada_Facturas/ en GitHub y avisa por Telegram.
 */
function _limpiarNombreArchivo(nombre) {
  return String(nombre || "factura.pdf")
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9._-]/g, "_")
    .replace(/_+/g, "_");
}

function _esArchivoFacturaValido(nombre, sizeBytes) {
  const low = String(nombre || "").toLowerCase();
  if (!low || low.indexOf("__macosx") !== -1 || low.indexOf("._") === 0) {
    return false;
  }
  const esPdf = low.endsWith(".pdf");
  const esImg = low.endsWith(".jpg") || low.endsWith(".jpeg") || low.endsWith(".png") || low.endsWith(".webp");
  if (!esPdf && !esImg) {
    return false;
  }
  // Filtrar iconos/firmas diminutas en imágenes (< 10 KB), permitiendo PDFs compactos
  if (esImg && Number(sizeBytes || 0) < 10240) {
    return false;
  }
  return true;
}

function _extraerAdjuntosFactura(att) {
  const out = [];
  const rawName = String(att.getName() || "adjunto");
  const low = rawName.toLowerCase();
  if (low.endsWith(".zip")) {
    try {
      const blobs = Utilities.unzip(att.copyBlob());
      for (const b of blobs) {
        const bName = String(b.getName() || "factura.pdf").split("/").pop();
        const bytes = b.getBytes();
        if (_esArchivoFacturaValido(bName, bytes ? bytes.length : 0)) {
          out.push({ nombre: bName, blob: b });
        }
      }
    } catch (eZip) {
      Logger.log(`No se pudo descomprimir ZIP '${rawName}': ${eZip}`);
    }
    return out;
  }
  if (_esArchivoFacturaValido(rawName, att.getSize())) {
    out.push({ nombre: rawName, blob: att.copyBlob() });
  }
  return out;
}

function vigilarCorreosFacturas() {
  const CONFIG = obtenerConfig();
  if (!CONFIG.GITHUB_TOKEN) {
    notificarFalloCritico("Falta GITHUB_TOKEN en Propiedades de secuencia de comandos de Apps Script.", CONFIG);
  }
  const props = PropertiesService.getScriptProperties();
  let processedIds = (props.getProperty("PROCESSED_GMAIL_ATTACH_IDS") || "").split(",").filter(Boolean);
  const tz = Session.getScriptTimeZone() || "Europe/Madrid";

  const threads = GmailApp.search(CONFIG.FACTURAS_GMAIL_QUERY, 0, 20);
  if (!threads || threads.length === 0) {
    return;
  }

  for (const thread of threads) {
    const messages = thread.getMessages();
    for (const msg of messages) {
      const msgId = msg.getId();
      const fechaStr = Utilities.formatDate(msg.getDate(), tz, "yyyyMMdd");
      const remitente = msg.getFrom() || "Desconocido";
      const asunto = msg.getSubject() || "(Sin asunto)";
      const attachments = msg.getAttachments({ includeInlineImages: false, includeAttachments: true }) || [];

      for (const att of attachments) {
        const candidatos = _extraerAdjuntosFactura(att);
        for (const item of candidatos) {
          const cleanName = _limpiarNombreArchivo(item.nombre);
          const attachKey = `${msgId}::${cleanName}`;
          if (processedIds.includes(attachKey)) {
            continue;
          }

          const shortMsgId = String(msgId || "").slice(-4);
          const repoFileName = `${fechaStr}_${shortMsgId}_${cleanName}`;
          const repoPath = `Entrada_Facturas/${repoFileName}`;
          const yaEnGithub = comprobarExisteEnGithub(repoPath, CONFIG);
          let ok = true;
          if (!yaEnGithub) {
            ok = subirAGithub(
              item.blob,
              repoPath,
              `Auto-sync Gmail factura (${repoFileName})`,
              CONFIG
            );
          }

          if (ok) {
            processedIds.push(attachKey);
            if (!yaEnGithub) {
              enviarTelegramFactura(remitente, asunto, repoFileName, CONFIG);
            }
          }
        }
      }
    }
  }

  if (processedIds.length > 400) {
    processedIds = processedIds.slice(-400);
  }
  props.setProperty("PROCESSED_GMAIL_ATTACH_IDS", processedIds.join(","));
}

function enviarTelegramFactura(remitente, asunto, nombreArchivo, CONFIG) {
  if (!CONFIG || !CONFIG.TELEGRAM_BOT_TOKEN || !CONFIG.TELEGRAM_CHAT_ID) {
    return false;
  }
  const url = `https://api.telegram.org/bot${CONFIG.TELEGRAM_BOT_TOKEN}/sendMessage`;
  const texto =
    `🧾 <b>¡FACTURA RECIBIDA DESDE GMAIL!</b>\n\n` +
    `👤 <b>De:</b> ${escapeHtml(remitente)}\n` +
    `✉️ <b>Asunto:</b> ${escapeHtml(asunto)}\n` +
    `📄 <b>Archivo:</b> <code>${escapeHtml(nombreArchivo)}</code>\n\n` +
    `👀 <i>Ya en Entrada_Facturas. Abre la pestaña 🧾 Facturas en Blitz Stock para cruzarla.</i>`;

  const options = {
    method: "post",
    contentType: "application/json; charset=utf-8",
    payload: JSON.stringify({
      chat_id: CONFIG.TELEGRAM_CHAT_ID,
      text: texto,
      parse_mode: "HTML"
    }),
    muteHttpExceptions: true
  };

  try {
    const resp = UrlFetchApp.fetch(url, options);
    return resp.getResponseCode() === 200;
  } catch (e) {
    Logger.log(`Error Telegram Factura: ${e}`);
    return false;
  }
}
