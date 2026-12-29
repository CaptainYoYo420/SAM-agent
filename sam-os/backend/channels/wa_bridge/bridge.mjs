import fs from 'node:fs'
import path from 'node:path'
import readline from 'node:readline'
import * as baileysMod from '@whiskeysockets/baileys'
import pino from 'pino'
import QRCode from 'qrcode'

const makeWASocket =
  baileysMod.default?.default || baileysMod.default || baileysMod.makeWASocket
const {
  useMultiFileAuthState,
  DisconnectReason,
  fetchLatestBaileysVersion,
  downloadMediaMessage,
} = baileysMod

const authDir = process.argv[2] || path.join(process.cwd(), 'auth_state')
const mediaRoot = process.argv[3] || path.join(process.cwd(), 'media')
let allowGroups = process.argv[4] === '1'
let allowSelfChat = process.argv[5] === '1'

fs.mkdirSync(authDir, { recursive: true })
fs.mkdirSync(mediaRoot, { recursive: true })

const sentIds = new Set()
function rememberSentId(id) {
  if (!id) return
  sentIds.add(id)
  if (sentIds.size > 4000) {
    const first = sentIds.values().next().value
    if (first) sentIds.delete(first)
  }
}

function emit(obj) {
  try {
    process.stdout.write(JSON.stringify(obj) + '\n')
  } catch {
    // ignore closed pipe
  }
}

function extractText(message) {
  if (!message) return ''
  if (message.conversation) return message.conversation
  if (message.extendedTextMessage?.text) return message.extendedTextMessage.text
  if (message.imageMessage?.caption) return message.imageMessage.caption
  if (message.videoMessage?.caption) return message.videoMessage.caption
  if (message.documentMessage?.caption) return message.documentMessage.caption
  if (message.buttonsResponseMessage?.selectedDisplayText)
    return message.buttonsResponseMessage.selectedDisplayText
  if (message.listResponseMessage?.title) return message.listResponseMessage.title
  return ''
}

function extForMime(mimeType) {
  const m = String(mimeType || '').toLowerCase()
  if (m.includes('png')) return '.png'
  if (m.includes('jpeg') || m.includes('jpg')) return '.jpg'
  if (m.includes('webp')) return '.webp'
  if (m.includes('ogg')) return '.ogg'
  if (m.includes('mpeg') || m.includes('mp3')) return '.mp3'
  if (m.includes('mp4')) return '.mp4'
  if (m.includes('pdf')) return '.pdf'
  return '.bin'
}

function _digitsOnly(jidOrNum) {
  return String(jidOrNum || '').split(':')[0].split('@')[0].replace(/[^\d]/g, '')
}

async function resolvePhoneDigitsFromJid(jid, altJid, sock) {
  const candidates = [altJid, jid]
  for (const cand of candidates) {
    const raw = String(cand || '').trim()
    if (!raw) continue
    if (!raw.endsWith('@lid')) {
      const d = _digitsOnly(raw)
      if (d) return d
    }
  }
  const lidBase = String(jid || '').split(':')[0].split('@')[0].trim()
  if (lidBase) {
    try {
      const pn = await sock?.signalRepository?.lidMapping?.getPNForLID?.(String(jid))
      const d = _digitsOnly(pn)
      if (d) return d
    } catch {
      // ignore signalRepository lookup failure
    }
    try {
      const revFile = path.join(authDir, `lid-mapping-${lidBase}_reverse.json`)
      if (fs.existsSync(revFile)) {
        const pn = JSON.parse(fs.readFileSync(revFile, 'utf8'))
        const d = _digitsOnly(pn)
        if (d) return d
      }
    } catch {
      // ignore reverse mapping file error
    }
  }
  return ''
}

let activeSock = null
let stopping = false
let reconnectTimer = null

async function connectSocket() {
  if (stopping) return
  emit({ type: 'status', status: 'connecting' })

  const { state, saveCreds } = await useMultiFileAuthState(authDir)
  let versionInfo
  try {
    versionInfo = await fetchLatestBaileysVersion()
  } catch {
    versionInfo = undefined
  }

  const logger = pino({ level: 'silent' })
  const sock = makeWASocket({
    ...(versionInfo?.version ? { version: versionInfo.version } : {}),
    auth: state,
    logger,
    printQRInTerminal: false,
    markOnlineOnConnect: false,
    syncFullHistory: false,
  })
  activeSock = sock

  sock.ev.on('creds.update', saveCreds)

  sock.ev.on('connection.update', async (update) => {
    const { connection, lastDisconnect, qr } = update
    if (qr) {
      let dataUrl = ''
      try {
        dataUrl = await QRCode.toDataURL(qr, { width: 280, margin: 1 })
      } catch {
        dataUrl = ''
      }
      emit({ type: 'qr', qr, data_url: dataUrl })
      emit({ type: 'status', status: 'qr_ready' })
    }

    if (connection === 'open') {
      const meId = String(sock.user?.id || '').split(':')[0].split('@')[0]
      emit({
        type: 'status',
        status: 'connected',
        phone: meId,
        name: sock.user?.name || '',
      })
    } else if (connection === 'close') {
      const statusCode = lastDisconnect?.error?.output?.statusCode
      const loggedOut = statusCode === DisconnectReason.loggedOut
      emit({
        type: 'status',
        status: loggedOut ? 'logged_out' : 'reconnecting',
        code: statusCode || 0,
      })
      if (loggedOut) {
        try {
          fs.rmSync(authDir, { recursive: true, force: true })
          fs.mkdirSync(authDir, { recursive: true })
        } catch {
          // ignore
        }
      }
      if (!stopping) {
        if (reconnectTimer) clearTimeout(reconnectTimer)
        reconnectTimer = setTimeout(() => {
          connectSocket().catch((err) => {
            emit({ type: 'error', error: String(err?.message || err) })
          })
        }, loggedOut ? 1500 : 3000)
      }
    }
  })

  sock.ev.on('messages.upsert', async (evt) => {
    if (!evt || evt.type !== 'notify') return
    for (const msg of evt.messages || []) {
      try {
        const key = msg?.key || {}
        const msgId = String(key.id || '')
        const remoteJid = String(key.remoteJid || '')
        if (!remoteJid || remoteJid === 'status@broadcast' || remoteJid.endsWith('@newsletter')) {
          continue
        }
        if (sentIds.has(msgId)) continue

        const isGroup = remoteJid.endsWith('@g.us')
        if (isGroup && !allowGroups) continue

        const fromMe = Boolean(key.fromMe)
        const remoteAltJid = String(key.remoteJidAlt || '')
        const participant = String(key.participant || remoteJid)
        const participantAlt = String(key.participantAlt || remoteAltJid || '')

        const myPhoneDigits = _digitsOnly(sock.user?.id)
        const myLidDigits = _digitsOnly(sock.user?.lid)
        const resolvedRemoteDigits = await resolvePhoneDigitsFromJid(remoteJid, remoteAltJid, sock)
        const remoteRawDigits = _digitsOnly(remoteJid)

        const isSelfNoteChat =
          fromMe &&
          Boolean(
            (myPhoneDigits && (resolvedRemoteDigits === myPhoneDigits || remoteRawDigits === myPhoneDigits)) ||
              (myLidDigits && remoteRawDigits === myLidDigits)
          )

        // Ignore our own outbound messages to other contacts unless Note-to-Self
        if (fromMe && !(allowSelfChat && isSelfNoteChat)) {
          continue
        }

        const resolvedSenderDigits = await resolvePhoneDigitsFromJid(participant, participantAlt, sock)
        const lidDigits = participant.endsWith('@lid') ? _digitsOnly(participant) : ''
        const senderId = resolvedSenderDigits || _digitsOnly(participant) || participant
        const preferredReplyJid =
          resolvedSenderDigits && !isGroup && remoteAltJid.includes('@s.whatsapp.net')
            ? remoteAltJid
            : remoteJid

        let text = extractText(msg.message).trim()
        const mediaPaths = []

        const contextInfos = [
          msg.message?.extendedTextMessage?.contextInfo,
          msg.message?.imageMessage?.contextInfo,
          msg.message?.videoMessage?.contextInfo,
          msg.message?.documentMessage?.contextInfo,
        ]
        const mentionedSet = new Set()
        for (const ci of contextInfos) {
          for (const jid of ci?.mentionedJid || []) {
            if (jid) mentionedSet.add(String(jid))
          }
        }
        const mentionedJids = Array.from(mentionedSet)
        const isMentionedMe = mentionedJids.some((jid) => {
          const d = _digitsOnly(jid)
          if (!d) return false
          return Boolean((myPhoneDigits && d === myPhoneDigits) || (myLidDigits && d === myLidDigits))
        })

        const mediaNode =
          msg.message?.imageMessage ||
          msg.message?.audioMessage ||
          msg.message?.videoMessage ||
          msg.message?.documentMessage
        if (mediaNode) {
          try {
            const buf = await downloadMediaMessage(msg, 'buffer', {})
            const safeSid = String(senderId).replace(/[^a-zA-Z0-9_-]/g, '') || 'user'
            const dir = path.join(mediaRoot, safeSid)
            fs.mkdirSync(dir, { recursive: true })
            const fn =
              mediaNode.fileName ||
              `wa_${msgId.slice(0, 10)}${extForMime(mediaNode.mimetype)}`
            const outPath = path.join(dir, fn)
            fs.writeFileSync(outPath, buf)
            mediaPaths.push(outPath)
          } catch {
            // media download failed gracefully
          }
        }

        if (!text && mediaPaths.length === 0) continue
        if (!text && mediaPaths.length > 0) {
          text = `[Sent WhatsApp attachment: ${mediaPaths.map((p) => path.basename(p)).join(', ')}]`
        }

        emit({
          type: 'inbound',
          message_id: msgId || `waqr_${Date.now()}`,
          sender_id: senderId,
          lid_id: lidDigits,
          raw_jid: participant,
          resolved_phone: resolvedSenderDigits,
          sender_name: msg.pushName || senderId,
          chat_id: remoteJid,
          reply_to_id: preferredReplyJid,
          text,
          media_paths: mediaPaths,
          is_group: isGroup,
          is_from_self: fromMe,
          group_id: isGroup ? remoteJid : '',
          mentioned_jids: mentionedJids,
          is_mentioned_me: isMentionedMe,
        })
      } catch (err) {
        emit({ type: 'error', error: String(err?.message || err) })
      }
    }
  })
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity })
rl.on('line', async (line) => {
  const clean = line.trim()
  if (!clean) return
  let cmd
  try {
    cmd = JSON.parse(clean)
  } catch {
    return
  }

  if (cmd.cmd === 'stop') {
    stopping = true
    try {
      activeSock?.end(undefined)
    } catch {
      // ignore
    }
    process.exit(0)
  }

  if (cmd.cmd === 'logout') {
    try {
      await activeSock?.logout()
    } catch {
      // ignore
    }
    try {
      fs.rmSync(authDir, { recursive: true, force: true })
      fs.mkdirSync(authDir, { recursive: true })
    } catch {
      // ignore
    }
    emit({ type: 'status', status: 'logged_out' })
    return
  }

  if (cmd.cmd === 'set_options') {
    if (typeof cmd.allow_groups === 'boolean') allowGroups = cmd.allow_groups
    if (typeof cmd.allow_self_chat === 'boolean') allowSelfChat = cmd.allow_self_chat
    return
  }

  if (cmd.cmd === 'list_groups') {
    const reqId = cmd.req_id || ''
    if (!activeSock) {
      emit({ type: 'groups_list', req_id: reqId, ok: false, error: 'WhatsApp socket not connected', groups: [] })
      return
    }
    try {
      const participating = await activeSock.groupFetchAllParticipating()
      const groups = Object.values(participating || {})
        .map((g) => ({
          id: String(g?.id || ''),
          subject: String(g?.subject || g?.id || ''),
          size: Array.isArray(g?.participants) ? g.participants.length : 0,
        }))
        .filter((g) => g.id.endsWith('@g.us'))
        .sort((a, b) => a.subject.localeCompare(b.subject))
      emit({ type: 'groups_list', req_id: reqId, ok: true, groups })
    } catch (err) {
      emit({ type: 'groups_list', req_id: reqId, ok: false, error: String(err?.message || err), groups: [] })
    }
    return
  }

  if (cmd.cmd === 'send' && activeSock) {
    const reqId = cmd.req_id || ''
    try {
      let jid = String(cmd.to || '').trim()
      if (!jid.includes('@')) {
        const digits = jid.replace(/[^\d]/g, '')
        jid = `${digits}@s.whatsapp.net`
      }
      const sentRecord = []
      if (cmd.text) {
        const sent = await activeSock.sendMessage(jid, { text: String(cmd.text) })
        if (sent?.key?.id) {
          rememberSentId(sent.key.id)
          sentRecord.push(sent.key.id)
        }
      }
      for (const fpath of cmd.attachments || []) {
        if (!fpath || !fs.existsSync(fpath)) continue
        const buf = fs.readFileSync(fpath)
        const ext = path.extname(fpath).toLowerCase()
        const name = path.basename(fpath)
        let payload
        if (['.jpg', '.jpeg', '.png', '.webp'].includes(ext)) {
          payload = { image: buf, caption: name }
        } else if (['.mp4', '.mov', '.webm'].includes(ext)) {
          payload = { video: buf, caption: name }
        } else if (['.ogg', '.mp3', '.m4a', '.wav'].includes(ext)) {
          payload = { audio: buf, mimetype: ext === '.ogg' ? 'audio/ogg; codecs=opus' : 'audio/mpeg' }
        } else {
          payload = { document: buf, fileName: name, mimetype: 'application/octet-stream' }
        }
        const sent = await activeSock.sendMessage(jid, payload)
        if (sent?.key?.id) {
          rememberSentId(sent.key.id)
          sentRecord.push(sent.key.id)
        }
      }
      emit({ type: 'send_result', req_id: reqId, ok: true, message_ids: sentRecord })
    } catch (err) {
      emit({ type: 'send_result', req_id: reqId, ok: false, error: String(err?.message || err) })
    }
  }
})

connectSocket().catch((err) => {
  emit({ type: 'error', error: String(err?.message || err) })
})
