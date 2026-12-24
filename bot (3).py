# -*- coding: utf-8 -*-
"""
Bot de gestão de grupos WhatsApp (versão Python) — passagem do botwa (Baileys) para Python.
Ficheiros: config.json e db.json (o MESMO formato do bot em JavaScript), sessao.db (sessão do WhatsApp).
FASE 1: ligação, emparelhamento, gestão de grupos, proteções, boas-vindas/saída, agenda, aluguel, nanos.
SESSÕES (passadas): .conectar, .sessoes, .limparsessoes (um ficheiro sessao_<número>.db por número).
FASE 2 (passada): comprovativos, carteira, .ok/.compra, preços, beneficiários, ranking.
Ainda por passar: API da Entrega Auto (app), IA, relatórios. (Já passados: .auto, .fantasmas, stickers, .antistatus.)
Toda a ligação ao WhatsApp está na classe WA (mais abaixo): se a biblioteca mudar, só se mexe ali.
"""
# --- Tudo num só ficheiro: números e correção da libmagic ---
import os as _os, sys as _sys, types as _types
_os.environ.setdefault('BOT_NUMERO', '258878789608')
_os.environ.setdefault('BOT_DONO', '258858917480')
_magic = _types.ModuleType('magic')
exec('# Substitui o python-magic em servidores sem a biblioteca libmagic.\n# Basta ficar na mesma pasta do bot.\nimport mimetypes\n\n\ndef _tipo(d):\n    d = bytes(d[:64])\n    if d.startswith(b"\\xff\\xd8\\xff"):\n        return "image/jpeg"\n    if d.startswith(b"\\x89PNG"):\n        return "image/png"\n    if d.startswith(b"GIF8"):\n        return "image/gif"\n    if d[:4] == b"RIFF" and d[8:12] == b"WEBP":\n        return "image/webp"\n    if d[4:8] == b"ftyp":\n        return "video/mp4"\n    if d.startswith(b"OggS"):\n        return "audio/ogg"\n    if d.startswith(b"ID3") or d.startswith(b"\\xff\\xfb"):\n        return "audio/mpeg"\n    if d.startswith(b"%PDF"):\n        return "application/pdf"\n    return "application/octet-stream"\n\n\ndef from_buffer(buffer, mime=False):\n    return _tipo(buffer)\n\n\ndef from_file(filename, mime=False):\n    with open(filename, "rb") as f:\n        tipo = _tipo(f.read(64))\n    if tipo == "application/octet-stream":\n        tipo = mimetypes.guess_type(str(filename))[0] or tipo\n    return tipo\n\n\nclass Magic:\n    def __init__(self, *args, **kwargs):\n        pass\n\n    def from_buffer(self, buffer):\n        return from_buffer(buffer)\n\n    def from_file(self, filename):\n        return from_file(filename)\n', _magic.__dict__)
_sys.modules['magic'] = _magic

import os, sys, re, json, time, random, threading, traceback, unicodedata, shutil, platform, subprocess, signal, atexit, glob
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))     # nunca criar ficheiros "core" (cópias da memória quando algo falha): chegam a ter centenas de MB
except Exception:
    pass
os.environ.setdefault('GOMAXPROCS', '1')          # tem de ser antes de carregar o neonize: usa menos processos/fios do servidor
os.environ.setdefault('GODEBUG', 'madvdontneed=1')
try:
    threading.stack_size(512 * 1024)      # fios mais leves: cada fio novo reserva bem menos memória (ajuda planos pequenos, como 256 MB)
except Exception:
    pass
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

ASSETS = os.path.dirname(os.path.abspath(__file__))        # onde estão o bot.py e as imagens
BASE = os.environ.get('BOT_BASE') or ASSETS                 # onde ficam os dados (nas sessões: a pasta da sessão)
ROOT = os.environ.get('BOT_ROOT') or BASE                  # pasta do bot principal (onde ficam as sessões)
SESSAO_NUM = re.sub(r'\D', '', os.environ.get('BOT_SESSAO', ''))   # só preenchido nos processos das sessões
CONFIG_FILE = os.path.join(BASE, 'config.json')
DB_FILE = os.path.join(BASE, 'db.json')
SESSAO_FILE = os.path.join(BASE, 'sessao.db')
STICKERS_DIR = os.path.join(BASE, 'stickers_grupo')
BOT_STARTED_AT = time.time()

def agora_ms():
    return int(time.time() * 1000)

def log(*a):
    print(*a, flush=True)

# ---------------------------------------------------------------- Configuração e base de dados
config = {
    'numeroBot': '', 'donos': [], 'prefixo': '.', 'codigoPais': '258', 'fusoMinutos': 120,
    'maxAvisos': 3, 'modoSeguro': True, 'relatorioHora': '21:00', 'lembreteMin': 10,
    'planosTexto': '', 'backupHora': '22:00', 'ia': {}
}
PALAVROES_PADRAO = [
    'puta', 'puto', 'caralho', 'merda', 'foda', 'foder', 'fodido', 'foda-se', 'fodase',
    'cabrao', 'corno', 'cona', 'buceta', 'porra', 'fdp', 'filho da puta', 'vai te foder',
    'vtnc', 'arrombado', 'viado', 'cu', 'paneleiro', 'otario', 'cabra'
]
db = {
    'comprovativos': {}, 'grupos': {}, 'concorrentes': [], 'whitelist': [], 'burladores': {},
    'compras': [], 'agendados': [], 'palavroes': None, 'pendentes': [], 'relatorioUlt': '',
    'backupUlt': '', 'seq': 0
}
_lock_db = threading.RLock()
_ultimo_backup = [0.0]
_save_timer = [None]

def _ler_json(path):
    with open(path, 'r', encoding='utf8') as f:
        return json.load(f)

BACKUPS_DIR = os.path.join(BASE, 'backups')

def _grupos_em(path):
    """Quantos grupos tem esse ficheiro (-1 se não der para ler)."""
    try:
        return len(_ler_json(path).get('grupos') or {})
    except Exception:
        return -1

def _escrever_json(path, obj, **kw):
    """Grava sem nunca deixar o ficheiro a meio: escreve num temporário, força para o disco e só depois troca."""
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, **kw)
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:
            pass
    os.replace(tmp, path)

def _copias_db():
    """Cópias de segurança por ordem: a mais recente primeiro."""
    return [DB_FILE + '.bak'] + sorted(glob.glob(os.path.join(BACKUPS_DIR, 'db-*.json')), reverse=True)

def load_all():
    try:
        config.update(_ler_json(CONFIG_FILE))
    except Exception as e:
        if os.path.exists(CONFIG_FILE):
            log('⚠️ config.json ilegível (%s). A tentar a cópia de segurança…' % e)
        try:
            config.update(_ler_json(CONFIG_FILE + '.bak')); log('✅ Configuração recuperada da cópia de segurança.')
        except Exception:
            pass
    ler = None
    try:
        ler = _ler_json(DB_FILE)
    except Exception as e:
        if os.path.exists(DB_FILE):
            log('⚠️ db.json ilegível (%s). A tentar as cópias de segurança…' % e)
    n = len((ler or {}).get('grupos') or {})
    if ler is None or n == 0:        # ficheiro em falta/estragado ou sem grupos: vê se há uma cópia melhor
        for c in _copias_db():
            k = _grupos_em(c)
            if k > n:
                try:
                    ler = _ler_json(c); n = k
                    log('✅ Dados recuperados da cópia %s (%d grupos).' % (os.path.basename(c), k))
                    break
                except Exception:
                    continue
    if ler is None:
        log('ℹ️ Sem dados anteriores: a começar com a base vazia.')
    else:
        db.update(ler)
    log('📚 %d grupo(s) com configuração carregada.' % len(db.get('grupos') or {}))
    if not isinstance(db.get('palavroes'), list):
        db['palavroes'] = list(PALAVROES_PADRAO)
    for k, v in (('agendados', []), ('concorrentes', []), ('whitelist', []), ('pendentes', []), ('grupos', {})):
        if not isinstance(db.get(k), type(v)):
            db[k] = v
    # variáveis de ambiente (úteis em apps de alojamento): BOT_NUMERO e BOT_DONO
    if not config.get('numeroBot') and os.environ.get('BOT_NUMERO'):
        config['numeroBot'] = re.sub(r'\D', '', os.environ['BOT_NUMERO'])
    if not config.get('donos') and os.environ.get('BOT_DONO'):
        config['donos'] = [re.sub(r'\D', '', x) for x in os.environ['BOT_DONO'].split(',') if re.sub(r'\D', '', x)]

def save_config():
    with _lock_db:
        try:
            if os.path.exists(CONFIG_FILE) and _ler_json(CONFIG_FILE):
                shutil.copyfile(CONFIG_FILE, CONFIG_FILE + '.bak')       # a última configuração boa
        except Exception:
            pass
        _escrever_json(CONFIG_FILE, config, indent=2)

def save_now():
    with _lock_db:
        try:
            # nunca deixa uma base vazia apagar uma que já tem grupos
            if not db.get('grupos') and os.path.exists(DB_FILE) and _grupos_em(DB_FILE) > 0:
                log('⚠️ Não gravei: a base está vazia e o db.json atual tem grupos (os dados ficam protegidos).')
                return
            agora = time.time()
            if agora - _ultimo_backup[0] > 600 and os.path.exists(DB_FILE) and _grupos_em(DB_FILE) > 0:
                try:
                    shutil.copyfile(DB_FILE, DB_FILE + '.bak')       # a cópia só guarda dados bons
                except Exception:
                    pass
                _ultimo_backup[0] = agora
            _escrever_json(DB_FILE, db, separators=(',', ':'))
            hoje = os.path.join(BACKUPS_DIR, 'db-%s.json' % time.strftime('%Y%m%d'))
            if db.get('grupos') and not os.path.exists(hoje):          # uma cópia por dia, guarda as últimas 7
                try:
                    os.makedirs(BACKUPS_DIR, exist_ok=True)
                    shutil.copyfile(DB_FILE, hoje)
                    for velho in sorted(glob.glob(os.path.join(BACKUPS_DIR, 'db-*.json')))[:-7]:
                        os.remove(velho)
                except Exception:
                    pass
        except Exception as e:
            log('Erro ao gravar db.json:', e)

def save():
    with _lock_db:
        if _save_timer[0]:
            return
        def _f():
            _save_timer[0] = None
            save_now()
        t = threading.Timer(0.5, _f); t.daemon = True; _save_timer[0] = t; t.start()

def instalar_saida_segura():
    """Quando o servidor manda parar (ou o bot fecha), grava tudo antes de sair."""
    def _sair(sig=None, frm=None):
        try:
            log('💾 A guardar os dados antes de sair…')
            save_now(); save_config()
        except Exception:
            pass
        os._exit(0)
    for sg in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sg, _sair)
        except Exception:
            pass
    atexit.register(lambda: (save_now(), None))

FEATURES = {
    'bemvindo': 'Boas-vindas automáticas', 'saida': 'Aviso de saída (foto + cartão)',
    'entregaauto': 'Entrega automática de megas', 'anticoncorrencia': 'Bloqueio de concorrentes',
    'antipalavra': 'Bloqueio de palavrões', 'antilink': 'Bloqueio de links',
    'antiboton': 'Antifurtivo (anti-botões)', 'antifoto': 'Bloqueio de fotos',
    'antivideo': 'Bloqueio de vídeos', 'antiaudio': 'Bloqueio de áudios',
    'antidoc': 'Bloqueio de documentos', 'antimidia': 'Bloqueio de qualquer mídia',
    'antistatus': 'Bloqueio de status', 'nanoativar': 'Nano comandos',
    'antiflood': 'Anti-flood (spam repetido)'
}

def group_defaults():
    d = {'msgBemvindo': None, 'avisos': {}, 'nanos': {}, 'compras': {'ativos': []}, 'agendaGrupo': None,
         'detecta': False, 'destinos': [], 'comprasDesde': 0, 'silenciado': False, 'exigeAluguel': False,
         'aluguelAte': 0, 'aluguelTotal': 0, 'aluguelAviso': False, 'aluguelFim': False, 'precos': [],
         'assistenteIA': False, 'auto': None}
    for k in FEATURES:
        d[k] = False
    d['saida'] = True
    return d

def G(jid):
    with _lock_db:
        d = group_defaults()
        if jid not in db['grupos']:
            db['grupos'][jid] = d
            d['exigeAluguel'] = True      # grupo NOVO: só funciona com aluguel ativo
        g = db['grupos'][jid]
        for k, v in d.items():
            if k not in g:
                g[k] = v
        return g

# ---------------------------------------------------------------- Utilitários
def norm(s):
    s = unicodedata.normalize('NFD', str(s or '').lower())
    return ''.join(ch for ch in s if unicodedata.category(ch) != 'Mn')

def norm_jid(j):
    if not j:
        return ''
    u, _, s = str(j).partition('@')
    return u.split(':')[0] + '@' + s

def num_of(j):
    return re.sub(r'\D', '', str(j or '').split('@')[0].split(':')[0])

def norm_phone(d):
    d = re.sub(r'\D', '', str(d))
    if d.startswith('00'):
        d = d[2:]
    if len(d) == 9 and config.get('codigoPais'):
        d = config['codigoPais'] + d
    return d

def is_phone_tok(t):
    return bool(re.match(r'^\+?[\d\s\-()]+$', t)) and len(re.sub(r'\D', '', t)) >= 9

def parse_on_off(s):
    s = norm(s)
    if s in ('on', 'ligar', 'ativar', 'ativo', '1', 'sim'):
        return True
    if s in ('off', 'desligar', 'desativar', '0', 'nao'):
        return False
    return None

def pad(n):
    return str(int(n)).zfill(2)

def local_parts(ts=None):
    ts = agora_ms() if ts is None else ts
    d = datetime.fromtimestamp((ts + config['fusoMinutos'] * 60000) / 1000, tz=timezone.utc)
    return {'y': d.year, 'm': d.month, 'd': d.day, 'H': d.hour, 'M': d.minute}

def to_ts(y, m, d, H, M):
    base = datetime(y, m, d, H, M, tzinfo=timezone.utc)
    return int(base.timestamp() * 1000) - config['fusoMinutos'] * 60000

def fmt_local(ts):
    p = local_parts(ts)
    return '%s/%s/%s %s:%s' % (pad(p['d']), pad(p['m']), p['y'], pad(p['H']), pad(p['M']))

def saudacao(ts=None):
    """Cumprimento certo para a hora local: Bom dia (5h-11h59), Boa tarde (12h-17h59) ou Boa noite (resto)."""
    h = local_parts(ts)['H']
    return 'Bom dia' if 5 <= h < 12 else ('Boa tarde' if 12 <= h < 18 else 'Boa noite')

def msg_grupo_aberto_agenda(s, ts=None):
    """Mensagem quando o agendamento ABRE o grupo: cumprimento certo para a hora + horário de hoje (abre às X, fecha às Y)."""
    return '\n'.join([
        '🔓 *GRUPO ABERTO*', '━━━━━━━━━━━━━━', '',
        '🙌 %s! O atendimento já está aberto. Podem enviar os vossos pedidos.' % saudacao(ts), '',
        '⏰ Horário de hoje: *%s às %s*' % (s['abrir'], s['fechar']),
        '📦 Escreve *tabela* para ver os pacotes',
        '💳 Paga e envia o comprovativo aqui no grupo',
        'Obrigado pela preferência! 🙏'])

def msg_grupo_fechado_agenda(s):
    """Mensagem quando o agendamento FECHA o grupo: diz a que horas voltamos (a hora de abrir do agendamento)."""
    amanha = s['abrir'] <= s['fechar']      # 'HH:MM': se a hora de abrir já passou hoje, abre amanhã
    return '\n'.join([
        '🔒 *GRUPO FECHADO*', '━━━━━━━━━━━━━━', '',
        '🌙 Por agora terminamos o atendimento. Obrigado a todos pela preferência!', '',
        '⏰ Voltamos %sàs *%s*' % ('amanhã ' if amanha else '', s['abrir']),
        'Descansem bem e até já! 🙏'])

def date_key(ts=None):
    p = local_parts(ts)
    return '%s-%s-%s' % (p['y'], pad(p['m']), pad(p['d']))

def hm_now(ts=None):
    p = local_parts(ts)
    return '%s:%s' % (pad(p['H']), pad(p['M']))

def parse_hm(s):
    m = re.match(r'^(\d{1,2})(?:[:h](\d{2})|h)$', str(s or '').strip().lower())
    if not m:
        return None
    H, M = int(m.group(1)), int(m.group(2) or 0)
    if H > 23 or M > 59:
        return None
    return '%s:%s' % (pad(H), pad(M))

def parse_when(text):
    text = str(text or '').strip()
    m = re.match(r'^(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s+(\d{1,2})[:h](\d{2})\s*([\s\S]*)$', text, re.I)
    if m:
        y = int(m.group(3)) if m.group(3) else local_parts()['y']
        if y < 100:
            y += 2000
        d, mo, H, M = int(m.group(1)), int(m.group(2)), int(m.group(4)), int(m.group(5))
        if mo < 1 or mo > 12 or d < 1 or d > 31 or H > 23 or M > 59:
            return None
        try:
            ts = to_ts(y, mo, d, H, M)
        except ValueError:
            return None
        p = local_parts(ts)
        if p['d'] != d or p['m'] != mo:
            return None
        return {'ts': ts, 'rest': m.group(6).strip(), 'comData': True}
    m = re.match(r'^(\d{1,2})[:h](\d{2})\s*([\s\S]*)$', text, re.I)
    if m:
        H, M = int(m.group(1)), int(m.group(2))
        if H > 23 or M > 59:
            return None
        n = local_parts()
        ts = to_ts(n['y'], n['m'], n['d'], H, M)
        if ts <= agora_ms():
            ts += 86400000
        return {'ts': ts, 'rest': m.group(3).strip(), 'comData': False}
    return None

def parse_agenda_grupo(t):
    T = r'(\d{1,2}(?:[:h]\d{2}|h))'
    ab = re.search(r'abr\w*\s*(?:as|às|a)?\s*' + T, t, re.I)
    fe = re.search(r'fech\w*\s*(?:as|às|a)?\s*' + T, t, re.I)
    a = parse_hm(ab.group(1)) if ab else None
    f = parse_hm(fe.group(1)) if fe else None
    if not a or not f:
        todos = [x for x in (parse_hm(h) for h in re.findall(r'\d{1,2}(?:[:h]\d{2}|h)\b', str(t), re.I)) if x]
        if len(todos) >= 2:
            a = a or todos[0]; f = f or todos[1]
    return {'abrir': a, 'fechar': f} if a and f and a != f else None

LINK_RE = re.compile(r'(https?://|www\.|chat\.whatsapp\.com/|wa\.me/|t\.me/|\b[a-z0-9-]{2,}\.(?:com|net|org|co|mz|info|me|io|xyz|ly|gl|site|online|link|app|club|top|vip|tv|biz|cc)\b)', re.I)

def has_bad_word(text):
    t = ' ' + re.sub(r'[^a-z0-9]+', ' ', norm(text)) + ' '
    for w in db['palavroes']:
        x = re.sub(r'[^a-z0-9]+', ' ', norm(w)).strip()
        if x and (' ' + x + ' ') in t:
            return True
    return False

def norm_trigger(s):
    return re.sub(r'^[.!/#]+', '', re.sub(r'\s+', ' ', norm(s).strip()))

def text_key(t):
    return ' ' + re.sub(r'[^a-z0-9]+', ' ', norm(t)).strip() + ' '

def trig_regex(trig):
    toks = [x for x in re.sub(r'[(){},]', ' ', norm(trig)).strip().split() if x]
    pats = []
    for t in toks:
        p = '[a-z0-9]*'.join(re.sub(r'[^a-z0-9]+', '', x) for x in t.split('*'))
        if p and p != '[a-z0-9]*':
            pats.append(p)
    if not pats:
        return None
    return re.compile('(?<= )' + ' '.join(pats) + '(?= )'), len(re.sub(r'\[a-z0-9\]\*', '', ''.join(pats)))

def match_nano(g, text):
    t = text_key(text)
    best = None
    for trig, resp in g['nanos'].items():
        r = trig_regex(trig)
        if not r or not r[0].search(t):
            continue
        if not best or r[1] > best['len']:
            best = {'trig': trig, 'resp': resp, 'len': r[1]}
    return best

def parse_duracao(t):
    total, achou = 0.0, False
    for m in re.finditer(r'(\d+(?:[.,]\d+)?)\s*([a-z]+)', norm(t)):
        n = float(m.group(1).replace(',', '.')); u = m.group(2)
        if re.match(r'^(min|menu|mn)', u): ms = 60000
        elif u.startswith('h'): ms = 3600000
        elif u.startswith('sem'): ms = 7 * 86400000
        elif u.startswith('mes'): ms = 30 * 86400000
        elif u.startswith('d'): ms = 86400000
        elif u.startswith('ano'): ms = 365 * 86400000
        else: return 0
        total += n * ms; achou = True
    if not achou or not total > 0:
        return 0
    return int(min(round(total), 3 * 365 * 86400000))

def fmt_dur(ms):
    ms = max(0, ms)
    d = int(ms // 86400000); h = int(ms % 86400000 // 3600000); mi = int(ms % 3600000 // 60000)
    partes = []
    if d: partes.append('%d %s' % (d, 'dia' if d == 1 else 'dias'))
    if h: partes.append('%d %s' % (h, 'hora' if h == 1 else 'horas'))
    if not d and (mi or not h):
        partes.append('%d %s' % (max(mi, 1 if ms > 0 else 0), 'minuto' if mi == 1 else 'minutos'))
    return ' e '.join(partes)

def sem_aluguel(g):
    return bool(g and g.get('exigeAluguel') and not (g.get('aluguelAte', 0) > agora_ms()))

def estado_aluguel(g):
    if not g.get('exigeAluguel'):
        return '♾️ *Aluguel livre* (sem limite).'
    if g.get('aluguelAte', 0) > agora_ms():
        return '✅ *Aluguel ativo* até %s\n⏳ Faltam: %s' % (fmt_local(g['aluguelAte']), fmt_dur(g['aluguelAte'] - agora_ms()))
    return ('⛔ *Aluguel terminou* em %s.' % fmt_local(g['aluguelAte'])) if g.get('aluguelAte') else '⛔ *Sem aluguel ativo.*'

# ---------------------------------------------------------------- ID do grupo e plano (aluguel) pelo ID
def mono(t):
    """Letras e números em estilo monoespaçado (𝙰𝚕𝚞𝚐𝚞𝚎𝚕 𝟷𝟸𝟹)."""
    out = []
    for ch in str(t):
        o = ord(ch)
        if 48 <= o <= 57: out.append(chr(0x1D7F6 + o - 48))
        elif 65 <= o <= 90: out.append(chr(0x1D670 + o - 65))
        elif 97 <= o <= 122: out.append(chr(0x1D68A + o - 97))
        else: out.append(ch)
    return ''.join(out)

_RE_ID_GRUPO = re.compile(r'(?<![\w@.-])(\d[\d-]{8,}@g\.us|\d{14,25})(?![\w@])', re.I)

def extrair_id_grupo(texto):
    """Procura um ID de grupo no texto (120363...@g.us ou só os números). Devolve (id completo, resto do texto) ou (None, texto)."""
    texto = str(texto or '')
    mt = _RE_ID_GRUPO.search(texto)
    if not mt:
        return None, texto
    gid = mt.group(1).lower()
    if '@' not in gid:
        gid += '@g.us'
    return gid, (texto[:mt.start()] + ' ' + texto[mt.end():]).replace('*', ' ').strip()

def msg_id_grupo(gid):
    return '🆔 *%s*:\n*%s*' % (mono('ID DESTE GRUPO'), gid)

def cartao_aluguel_renovado(nome, gid, ate, ms):
    return '\n'.join([
        '╭━━━〔 ✅ *%s* 〕━━━╮' % mono('ALUGUEL RENOVADO'),
        '┃ ✅ %s' % mono('Aluguel do grupo'),
        '┃ *%s*' % (nome or 'Grupo sem nome'),
        '┃ (%s)' % mono('ID: ' + gid),
        '┃',
        '┃ 📅 *%s alugamento:* %s' % (mono('Novo'), mono(fmt_local(ate).replace(' ', ', ', 1))),
        '┃ ⏳ *+%s*' % mono(fmt_dur(ms)),
        '╰━━━━━━━━━━━━━━━━━━━━━━━━━━╯'])

def _aluguel_aplicar_local(gid, acao, ms=0):
    """Muda o aluguel de um grupo que ESTE bot conhece. acao: 'somar' | 'off' | 'livre' | 'ver'. Devolve None se o grupo não é deste bot."""
    with _lock_db:
        g = db['grupos'].get(gid)
        if g is None:
            return None
        agora = agora_ms()
        if acao == 'somar':
            base = g['aluguelAte'] if (g.get('exigeAluguel') and g.get('aluguelAte', 0) > agora) else agora
            g['exigeAluguel'] = True; g['aluguelAte'] = base + ms; g['aluguelTotal'] = g['aluguelAte'] - agora
            g['aluguelAviso'] = False; g['aluguelFim'] = False
        elif acao == 'off':
            g.update(exigeAluguel=True, aluguelAte=0, aluguelAviso=False, aluguelFim=True)
        elif acao == 'livre':
            g['exigeAluguel'] = False
        if acao != 'ver':
            save()
        ate = g.get('aluguelAte', 0); visto = g.get('visto', 0); estado = estado_aluguel(g); nome = g.get('nome') or ''
    try:
        nome = (wa.meta(gid) or {}).get('subject') or nome
    except Exception:
        pass
    return {'ok': True, 'nome': nome, 'ate': ate, 'visto': visto, 'estado': estado, 'bot': SESSAO_NUM or 'principal'}

ALUGUEL_IPC = os.path.join(ROOT, 'ipc_aluguel')
_aluguel_vistos = set()

def _outros_bots_existem():
    if SESSAO_NUM:
        return True
    try:
        return any(re.match(r'^\d+$', d) for d in os.listdir(os.path.join(ROOT, 'sessoes')))
    except Exception:
        return False

def aluguel_ipc_tratar():
    """Corre em todos os processos (principal e sessões): atende pedidos de aluguel por ID vindos de outro bot."""
    try:
        nomes = os.listdir(ALUGUEL_IPC)
    except Exception:
        return
    quem = SESSAO_NUM or 'principal'
    for n in nomes:
        c = os.path.join(ALUGUEL_IPC, n)
        try:
            if time.time() - os.path.getmtime(c) > 600:       # lixo antigo
                os.remove(c)
                continue
            if not (n.startswith('req-') and n.endswith('.json')):
                continue
            rid = n[4:-5]
            if rid in _aluguel_vistos:
                continue
            _aluguel_vistos.add(rid)
            if len(_aluguel_vistos) > 500:
                _aluguel_vistos.clear()
            with open(c, encoding='utf8') as f:
                req = json.load(f)
            if str(req.get('de')) == quem:
                continue
            if str(req.get('gid')) not in db['grupos']:
                continue
            r = _aluguel_aplicar_local(str(req['gid']), str(req.get('acao') or 'ver'), int(req.get('ms') or 0))
            if r:
                destino = os.path.join(ALUGUEL_IPC, 'res-%s-%s.json' % (rid, quem))
                with open(destino + '.tmp', 'w', encoding='utf8') as f:
                    json.dump(r, f)
                os.replace(destino + '.tmp', destino)
        except Exception as e:
            log('Pedido de aluguel por ID:', e)

def aluguel_por_id(gid, acao, ms=0, so_local=False):
    """Põe/muda o plano de um grupo pelo ID, em QUALQUER bot do dono (principal ou número ligado com .conectar).
    Devolve o resultado do bot que realmente está no grupo, ou None se nenhum conhece este ID."""
    cands = []
    r = _aluguel_aplicar_local(gid, acao, ms)
    if r:
        cands.append(r)
    if not so_local and _outros_bots_existem():
        rid = '%d-%d' % (os.getpid(), int(time.time() * 1000))
        os.makedirs(ALUGUEL_IPC, exist_ok=True)
        req = os.path.join(ALUGUEL_IPC, 'req-%s.json' % rid)
        with open(req + '.tmp', 'w', encoding='utf8') as f:
            json.dump({'gid': gid, 'acao': acao, 'ms': int(ms or 0), 'de': SESSAO_NUM or 'principal'}, f)
        os.replace(req + '.tmp', req)
        fim = time.time() + (3.0 if cands else 12.0)
        lidos = set()
        while time.time() < fim:
            try:
                for n in os.listdir(ALUGUEL_IPC):
                    if n.startswith('res-%s-' % rid) and n not in lidos and n.endswith('.json'):
                        lidos.add(n)
                        try:
                            with open(os.path.join(ALUGUEL_IPC, n), encoding='utf8') as f:
                                cands.append(json.load(f))
                        except Exception:
                            lidos.discard(n)
                if lidos and not r:
                    fim = min(fim, time.time() + 1.2)       # achou: espera só um pouco por outro bot que também conheça o grupo
            except Exception:
                pass
            time.sleep(0.3)
        for n in [x for x in os.listdir(ALUGUEL_IPC) if rid in x]:
            try:
                os.remove(os.path.join(ALUGUEL_IPC, n))
            except Exception:
                pass
    if not cands:
        return None
    return max(cands, key=lambda c: c.get('visto', 0))      # vale o bot que viu mais recentemente mensagens do grupo

def aluguel_comando_por_id(cmd, gid, resto, dono, aqui):
    """.aluguel / .ativar / .cancelaraluguel com um ID de grupo. Devolve o texto a responder ao dono."""
    if not dono:
        return '⛔ Só o dono do bot pode ativar ou mudar o aluguel.'
    a = norm((resto.split() or [''])[0])
    ms = 0
    if cmd == 'cancelaraluguel' or a in ('off', 'cancelar', 'parar', 'terminar'):
        acao = 'off'
    elif a in ('livre', 'ilimitado', 'sempre', 'gratis'):
        acao = 'livre'
    elif not a:
        acao = 'ver'
    else:
        ms = parse_duracao(resto)
        if not ms:
            return 'Uso: *.aluguel 1d 120363433626109129@g.us*\nOutros: *1dia* · *2 horas* · *30 minutos* · *1 semana* · *1 mes*\n*.aluguel livre <ID>* · *.aluguel off <ID>* · *.aluguel <ID>* (ver)'
        acao = 'somar'
    r = aluguel_por_id(gid, acao, ms, so_local=aqui)
    if r is None:
        return ('❌ *Não encontrei este grupo* em nenhum dos seus bots.\n🆔 %s\n\nConfira o ID. No grupo, um admin escreve *.id* (o bot responde mesmo sem aluguel) e você copia o ID.' % gid)
    nome = r.get('nome') or 'Grupo sem nome'
    if acao == 'somar':
        return cartao_aluguel_renovado(nome, gid, r['ate'], ms)
    if acao == 'off':
        return '⛔ Aluguel terminado no grupo *%s*.\n🆔 %s' % (nome, gid)
    if acao == 'livre':
        return '♾️ O grupo *%s* ficou *livre* (sem limite de aluguel).\n🆔 %s' % (nome, gid)
    return '📋 *%s*\n🆔 %s\n\n%s' % (nome, gid, r.get('estado') or '')

def is_dono(phone):
    return bool(phone) and phone in [str(x) for x in config.get('donos', [])]

def _snd_dono(snd):
    """Dono = número em 'donos'. No bot principal, as mensagens do próprio número do bot também contam; numa sessão (cliente), não."""
    if not snd:
        return False
    return is_dono(snd.get('phone')) or (bool(snd.get('fromMe')) and not wa.num_sessao)

# ---------------------------------------------------------------- Menus (copiados do bot original)
# ---------------------------------------------------------------- Menus (organizados por categoria; só mostram comandos que funcionam)
def _nome_bot():
    return str(config.get('nomeBot') or 'BRENDON 😴').strip()

def _caixa(titulo, linhas):
    return '┏━━━%s━━━┓\n┃\n%s\n┃\n┗━━━━━━━━━━━━━━━━━━━━━━┛' % (titulo, '\n'.join('┣ ' + l for l in linhas))

def menu_texto():
    nome = _nome_bot()
    cab = '╭═══✦「 🤌 *%s* ✦═══╮\n│  🤖 *Gestão de grupos e vendas* 🇲🇿\n╰═══════════════════╯' % nome
    blocos = [
        _caixa('🛡️ *PROTEÇÕES* (on/off)', [
            '🔗 .antilink on/off', '🧼 .antipalavra on/off', '🌊 .antiflood on/off', '🚫 .anticoncorrencia on/off',
            '🔘 .antiboton / .antibotoff', '🖼️ .antifoto on/off', '🎬 .antivideo on/off', '🎧 .antiaudio on/off',
            '📄 .antidoc on/off', '📵 .antimidia on/off', '📢 .antistatus on/off',
            '🕊️ .perdoar → zera os avisos de um membro', '🛡️ .seguranca → estado das proteções']),
        _caixa('👥 *GESTÃO DO GRUPO*', [
            '🔓 .abrir / .gpa → todos podem falar', '🔒 .fechar / .gpf → só admins falam',
            '⬆️ .promover <número ou @>', '⬇️ .rebaixar <número ou @>', '🚫 .ban → remove o selecionado',
            '📣 .todos <texto> → marca todos', '🔗 .link → link de convite', '🔌 .bot on/off → liga/silencia o bot',
            '📜 .setregras <texto>', '🧾 .delregras', '📖 .regras',
            '🆔 .id → ID do grupo (o dono usa-o para pôr o plano)']),
        _caixa('🧹 *LIMPEZA*', [
            '🗑️ .apagar → apaga a mensagem respondida', '🧹 .limpa → limpeza visual',
            '🧹 .limpar 66 / 100 → apaga mensagens recentes',
            '👻 .fantasmas → quantos nunca falaram', '👻 .fantasmas 20 → remove 20 que nunca falaram']),
        _caixa('👋 *BOAS-VINDAS E SAÍDA*', [
            '👋 .bemvindo on/off', '🚪 .saida on/off', '🎉 .boasvindas → mensagem personalizada (@user)',
            '♻️ .boasvindasreset → volta à mensagem normal']),
        _caixa('⏰ *AGENDAMENTOS*', [
            '⏰ .agendargrupo → abrir/fechar o grupo à hora', '❎ .cancelaragendamento',
            '📅 .agendar → agendar uma mensagem', '🗓️ .agendados → ver as agendadas',
            '⏹️ .cancelarhora', '🗑️ .removeragendamento']),
        _caixa('🧠 *NANO COMANDOS*', [
            '🤖 .nanoativar on/off', '➕ .nanoadd,tabela,10mt', '➖ .nanodel', '📋 .nanolista', '🧹 .limparnanos']),
        _caixa('🛒 *VENDAS E COMPROVATIVOS*', [
            '▶️ .ativardetecta / ⏸️ .desativardetecta → ler comprovativos', '🛍️ .compra 500mb (responder ao cliente)',
            '✅ .ok → confirma o pedido pendente', '⏳ .pendentes → por entregar', '🛒 .compras (ontem/semana/mes/tudo)',
            '😴 .semcompras → membros sem compras', '👤 .cliente → compras de um cliente',
            '↩️ .desfazer → anula a última compra', '🏆 .ranking → melhores compradores', '♻️ .zerarcompras']),
        _caixa('🤖 *PEDIDOS AUTOMÁTICOS*', [
            '🤖 .auto 858917480 on → os pedidos vão para esse número aprovar',
            '✅ Nesse número: responda *A* (aprovar) ou *F* (recusar)',
            '⏹️ .auto off → tudo volta ao normal', 'ℹ️ .auto → ver o estado']),
        _caixa('💳 *PAGAMENTOS E PREÇOS*', [
            '📱 .mpesa <número> <nome>', '💳 .emola <número> <nome>', '📍 .destinos → ver beneficiários',
            '🚮 .removerdestino <número>', '🏷️ .preco 10MT 100MB', '💲 .precos → tabela de preços',
            '❌ .delpreco 10', '🧽 .limparprecos']),
        _caixa('🎨 *STICKERS DO GRUPO*', [
            '🎨 .setsticker → confirmação de compra (responder a um sticker)', '🔓 .setsticker_abrir · 🔒 .setsticker_fechar',
            '💰 .setsticker_pay · 🚷 .setsticker_ban', '🎭 .stickers → ver os stickers do grupo',
            '🗑️ .delsticker (e _abrir, _fechar, _pay, _ban) → apagar']),
        _caixa('🔤 *PALAVRÕES*', ['📝 .palavras → ver a lista', '➕ .addpalavra', '➖ .delpalavra']),
        _caixa('🙋 *PARA TODOS*', ['📋 .menu', '📡 .ping', '💲 .precos', '📖 .regras', '🔗 .link', '🤖 .bot → plano e estado']),
    ]
    return cab + '\n\n' + '\n\n'.join(blocos) + '\n\n⚙️ *%s ATIVO* 🤖\n👑 Dono do bot: *.menudono*\n🇲🇿 *Feito pra Moz, por Moz*' % nome

def menu_dono_texto():
    nome = _nome_bot()
    cab = '╭═══✦「 👑 *MENU DO DONO* ✦═══╮\n│  Só o número do dono usa estes comandos\n╰═══════════════════╯'
    blocos = [
        _caixa('👑 *DONOS DO BOT*', ['👑 .dono → cartão do dono (foto, nome e link; todos veem)', '👑 .dono <número> → define um dono único', '➕ .adddono <número>', '➖ .deldono <número>']),
        _caixa('📱 *NÚMEROS E SESSÕES*', [
            '🔗 .conectar <número> → gera o código de emparelhamento', '📂 .sessoes → números ligados ao servidor',
            '💤 Números sem aluguel ficam em pausa (guardados); .ligar <número> volta a ligá-los', '▶️ .ligar <número> → liga um número em pausa',
            '🧹 .limparsessoes → apaga todas as sessões (a configuração dos grupos fica guardada)', '🧹 .limparsessoes <número> → apaga só essa',
            '🗑️ .limparsessoes <número> tudo → apaga também a configuração dos grupos']),
        _caixa('⏳ *ALUGUEL* (no grupo do cliente)', [
            '🏠 .aluguel 1 dia / 2 horas / 30 minutos', '🏠 .aluguel 1 semana / 1 mes → ativa ou soma tempo',
            '🏠 .aluguel → ver até quando vai', '♾️ .aluguel livre → sem limite', '⛔ .aluguel off → terminar já',
            '🚪 .cancelaraluguel → terminar já', '🔑 .alugueis → lista de todos os grupos',
            '🏠 .ativar 1d → igual ao .aluguel 1d',
            '🆔 .aluguel 1d <ID do grupo> (ou .ativar 1d <ID>) → põe plano em qualquer grupo de qualquer bot seu, do privado ou de outro grupo',
            '🆔 O admin do grupo escreve .id e o bot dá o ID (funciona mesmo sem aluguel)']),
        _caixa('📲 *APK (entrega automática de megas)*', ['🔑 .gerarsessao <nome> <dias> → cria a chave (só no privado)', '🔑 .licencas → lista as chaves', '🔑 .revogar <chave> • .renovarsessao <chave> <dias>', '🔗 .apk <código> → liga o grupo do cliente (.apk off desliga)', '📲 .enviar <megas> <número> → envia já', '📊 .saldoapk → saldo e envios de hoje', '♻️ .reverterdia → contador de hoje volta a 0', '⚠️ .confirmarenvio <nº> sim|nao → resolve um envio incerto']),
        _caixa('📋 *MENUS*', ['📋 .menu → menu dos admins', '👑 .menudono → este menu']),
    ]
    return cab + '\n\n' + '\n\n'.join(blocos) + '\n\n⚙️ *%s ATIVO* 🤖\n🇲🇿 *Feito pra Moz, por Moz*' % nome

def enviar_menu(m, jid, texto, imagens, legenda):
    """Imagem do menu (banner) em cima e o menu todo por baixo, na mesma mensagem (legenda da imagem)."""
    for n in imagens:
        p = os.path.join(BASE, n)
        if not os.path.exists(p):
            p = os.path.join(ASSETS, n)
        if os.path.exists(p):
            try:
                return send(jid, texto, imagem=p, quoted=m)
            except Exception as e:
                log('Menu com legenda grande falhou, a enviar imagem e texto separados:', e)
                try:
                    send(jid, legenda, imagem=p, quoted=m)
                except Exception as e2:
                    log('Imagem do menu falhou:', e2)
            break
    return send(jid, texto, quoted=m)

# ---------------------------------------------------------------- Ligação ao WhatsApp (neonize) — TUDO o que toca na biblioteca fica aqui
try:
    from neonize.client import NewClient
    from neonize.events import ConnectedEv, MessageEv, PairStatusEv, DisconnectedEv, event as _neo_event
    try:
        from neonize.events import GroupInfoEv
    except Exception:
        GroupInfoEv = None
    try:
        from neonize.events import JoinedGroupEv
    except Exception:
        JoinedGroupEv = None
    try:
        from neonize.events import LoggedOutEv
    except Exception:
        LoggedOutEv = None
    from neonize.utils import build_jid
    from neonize.proto.waE2E.WAWebProtobufsE2E_pb2 import Message as WAMessage, ExtendedTextMessage, ContextInfo
    try:
        from neonize.utils.enum import ParticipantChange
    except Exception:
        ParticipantChange = None
    NEONIZE_OK = True
    NEONIZE_ERRO = ''
except Exception as _e:      # a app mostra este erro no registo se a biblioteca não instalou
    NEONIZE_OK = False
    NEONIZE_ERRO = repr(_e)
    LoggedOutEv = None

def jid_str(j):
    if j is None:
        return ''
    if isinstance(j, str):
        return norm_jid(j)
    u = getattr(j, 'User', '') or ''
    s = getattr(j, 'Server', '') or ''
    return (u + '@' + s) if u else ''

def to_jid(s):
    u, _, sv = str(s).partition('@')
    return build_jid(u.split(':')[0], sv or 's.whatsapp.net')

def _tem(msg, campo):
    try:
        return msg.HasField(campo)
    except Exception:
        return False

def unwrap(m):
    c = m
    for _ in range(6):
        if c is None:
            return None
        achou = False
        for campo in ('ephemeralMessage', 'viewOnceMessage', 'viewOnceMessageV2', 'viewOnceMessageV2Extension', 'documentWithCaptionMessage'):
            if _tem(c, campo):
                c = getattr(c, campo).message; achou = True; break
        if not achou:
            break
    return c

TIPOS = ['conversation', 'extendedTextMessage', 'imageMessage', 'videoMessage', 'audioMessage', 'documentMessage',
         'stickerMessage', 'buttonsMessage', 'listMessage', 'templateMessage', 'interactiveMessage',
         'highlyStructuredMessage', 'reactionMessage', 'protocolMessage', 'contactMessage', 'locationMessage', 'pollCreationMessage',
         'groupStatusMentionMessage', 'statusMentionMessage']

def tipo_de(c):
    if getattr(c, 'conversation', ''):
        return 'conversation'
    for t in TIPOS[1:]:
        if _tem(c, t):
            return t
    return ''

def texto_de(c):
    t = getattr(c, 'conversation', '') or ''
    if t:
        return t
    if _tem(c, 'extendedTextMessage'):
        return c.extendedTextMessage.text or ''
    for campo in ('imageMessage', 'videoMessage', 'documentMessage'):
        if _tem(c, campo):
            return getattr(c, campo).caption or ''
    return ''

def ctx_de(c, tipo):
    try:
        if tipo and tipo != 'conversation' and _tem(c, tipo):
            m = getattr(c, tipo)
            if _tem(m, 'contextInfo'):
                return m.contextInfo
    except Exception:
        pass
    return None

class Msg:
    """Mensagem já 'traduzida' para o que o resto do bot precisa."""
    pass

def normalizar(ev):
    try:
        info = ev.Info
        src = info.MessageSource
        m = Msg()
        m.ev = ev
        m.chat = jid_str(src.Chat)
        m.sender = jid_str(src.Sender)
        m.sender_alt = jid_str(getattr(src, 'SenderAlt', None))
        m.is_group = bool(src.IsGroup) or m.chat.endswith('@g.us')
        m.from_me = bool(src.IsFromMe)
        m.id = info.ID
        m.push_name = str(getattr(info, 'Pushname', '') or '')
        ts = float(getattr(info, 'Timestamp', 0) or 0)
        m.ts = ts / 1000.0 if ts > 1e12 else ts
        raw = ev.Message
        c = unwrap(raw)
        if c is None:
            return None
        m.raw = raw
        m.c = c
        m.tipo = tipo_de(c)
        m.text = texto_de(c)
        ctx = ctx_de(c, m.tipo)
        m.mentioned = [norm_jid(x) for x in (list(ctx.mentionedJID) if ctx is not None else [])]
        m.q_id = (ctx.stanzaID if ctx is not None else '') or ''
        m.q_participant = norm_jid(ctx.participant) if ctx is not None and ctx.participant else ''
        m.q_text = ''
        m.q_msg = None
        if ctx is not None and _tem(ctx, 'quotedMessage'):
            q = unwrap(ctx.quotedMessage)
            m.q_text = texto_de(q) if q is not None else ''
            m.q_msg = q
        return m
    except Exception:
        log('Erro a ler mensagem:', traceback.format_exc())
        return None

class WA:
    def __init__(self):
        self.client = None
        self.conectado = False
        self.me_ids = []
        self.me_phone = ''
        self.lid_tel = {}      # número do @lid -> telefone (aprendido nos grupos)
        self.meta_cache = {}
        self.ultima_msg = time.time()
        self.num_sessao = ''     # '' = bot principal; senão, o número da sessão (.conectar)

    # ----- identidade do próprio bot
    def descobrir_me(self):
        ids = []
        try:
            me = self.client.get_me()
            for campo in ('JID', 'LID'):
                j = jid_str(getattr(me, campo, None))
                if j:
                    ids.append(j)
        except Exception as e:
            log('Não consegui ler a identidade do bot:', e)
        proprio = self.num_sessao or config.get('numeroBot')
        if proprio:
            ids.append(proprio + '@s.whatsapp.net')
        self.me_ids = [norm_jid(i) for i in ids if i]
        for i in self.me_ids:
            if i.endswith('@s.whatsapp.net'):
                self.me_phone = num_of(i)
                break

    # ----- grupos
    def meta(self, gid, force=False):
        c = self.meta_cache.get(gid)
        if not force and c and time.time() - c[0] < 60:
            return c[1]
        info = self.client.get_group_info(to_jid(gid))
        m = {'subject': '', 'participants': [], 'announce': False}
        try:
            m['subject'] = info.GroupName.Name or ''
        except Exception:
            pass
        try:
            m['announce'] = bool(info.GroupAnnounce.IsAnnounce)
        except Exception:
            pass
        for p in info.Participants:
            ids = []
            jid_main = jid_str(getattr(p, 'JID', None))
            for campo in ('JID', 'LID', 'PhoneNumber'):
                j = jid_str(getattr(p, campo, None))
                if j and j not in ids:
                    ids.append(j)
            pj = next((i for i in ids if i.endswith('@s.whatsapp.net')), None)
            e = {'ids': ids, 'jid': jid_main or (ids[0] if ids else ''), 'phone': num_of(pj) if pj else None,
                 'admin': bool(getattr(p, 'IsAdmin', False) or getattr(p, 'IsSuperAdmin', False))}
            if e['phone']:
                for i in ids:
                    if i.endswith('@lid'):
                        self.lid_tel[num_of(i)] = e['phone']
            m['participants'].append(e)
        self.meta_cache[gid] = (time.time(), m)
        if m['subject'] and gid in db['grupos']:
            db['grupos'][gid]['nome'] = m['subject']
        return m

    def esquecer_meta(self, gid):
        self.meta_cache.pop(gid, None)

    # ----- envio
    def _ctx(self, mentions, quoted):
        ci = ContextInfo()
        for j in (mentions or []):
            ci.mentionedJID.append(j)
        if quoted is not None:
            ci.stanzaID = quoted.id
            ci.participant = quoted.sender
            try:
                ci.quotedMessage.CopyFrom(quoted.c)
            except Exception:
                pass
        return ci

    def texto(self, chat, text, mentions=None, quoted=None):
        to = to_jid(chat)
        if not mentions and quoted is None:
            return self.client.send_message(to, text)
        if not mentions and quoted is not None:
            try:
                return self.client.reply_message(text, quoted.ev)
            except Exception:
                pass
        msg = WAMessage(extendedTextMessage=ExtendedTextMessage(text=text, contextInfo=self._ctx(mentions, quoted)))
        return self.client.send_message(to, msg)

    def imagem(self, chat, caminho, legenda='', quoted=None, mentions=None):
        to = to_jid(chat)
        if mentions:
            # 1) monta a imagem e põe a menção na própria mensagem: a pessoa aparece com o NOME (clicável) e é avisada
            try:
                msg = self.client.build_image_message(caminho, caption=legenda, quoted=(quoted.ev if quoted is not None else None))
                msg.imageMessage.contextInfo.CopyFrom(self._ctx(mentions, quoted))
                return self.client.send_message(to, msg)
            except Exception as e:
                log('Imagem com menção (1.º método) falhou, a tentar o 2.º:', e)
        kw = {'caption': legenda}
        if quoted is not None:
            kw['quoted'] = quoted.ev
        if mentions:        # 2) menção "escondida" da biblioteca, se esta versão a tiver
            try:
                import inspect
                if 'ghost_mentions' in inspect.signature(self.client.send_image).parameters:
                    kw['ghost_mentions'] = ','.join(str(x) for x in mentions)
            except Exception:
                pass
        return self.client.send_image(to, caminho, **kw)

    def foto_url(self, jid):
        try:
            r = self.client.get_profile_picture(to_jid(jid))
            url = getattr(r, 'URL', '') or getattr(r, 'url', '')
            return str(url) if url else None
        except Exception:
            return None

    def sticker(self, chat, caminho, quoted=None):
        kw = {}
        if quoted is not None:
            kw['quoted'] = quoted.ev
        try:        # o ficheiro já é .webp: manda tal e qual (assim não precisa de ffmpeg)
            import inspect
            if 'passthrough' in inspect.signature(self.client.send_sticker).parameters:
                kw['passthrough'] = True
        except Exception:
            pass
        return self.client.send_sticker(to_jid(chat), caminho, **kw)

    def baixar(self, msg_proto):
        return self.client.download_any(msg_proto)

    def reagir(self, m, emoji):
        self.client.send_message(to_jid(m.chat), self.client.build_reaction(to_jid(m.chat), to_jid(m.sender), m.id, emoji))

    def apagar(self, chat, sender, msg_id):
        self.client.revoke_message(to_jid(chat), to_jid(sender), msg_id)

    def digitando(self, chat):
        pass

    # ----- administração de grupos
    def mudar_participantes(self, gid, jid, acao):     # acao: 'remove' | 'promote' | 'demote'
        alvo = getattr(ParticipantChange, acao.upper())
        self.client.update_group_participants(to_jid(gid), [to_jid(jid)], alvo)

    def fechar_grupo(self, gid, fechar):
        self.client.set_group_announce(to_jid(gid), bool(fechar))

    def link_convite(self, gid):
        r = self.client.get_group_invite_link(to_jid(gid), False)
        return str(r).strip().rsplit('/', 1)[-1]

    def todos_os_grupos(self):
        r = self.client.get_joined_groups()
        out = {}
        for gi in r:
            try:
                out[jid_str(gi.JID)] = gi.GroupName.Name
            except Exception:
                pass
        return out

wa_principal = WA()
_tl = threading.local()

def wa_atual():
    return getattr(_tl, 'wa', None) or wa_principal

class _WAProxy:
    """'wa' aponta sempre para o bot que está a tratar a mensagem (principal ou uma sessão do .conectar)."""
    def __getattr__(self, k):
        return getattr(wa_atual(), k)
    def __setattr__(self, k, v):
        setattr(wa_atual(), k, v)

wa = _WAProxy()

def _com_wa(w, fn, *a):
    _tl.wa = w
    try:
        return fn(*a)
    finally:
        _tl.wa = None

# ---------------------------------------------------------------- Envio
_sent_ids = []
_filas = {}
_filas_lock = threading.Lock()

def _lock_chat(chat):
    with _filas_lock:
        if chat not in _filas:
            if len(_filas) > 300:
                for k in list(_filas)[:100]:
                    _filas.pop(k, None)
            _filas[chat] = {'lock': threading.Lock(), 'ultimo': 0.0}
        return _filas[chat]

def send(chat, text=None, mentions=None, quoted=None, imagem=None, rapido=False):
    """Envia uma mensagem. Respostas (quoted) e avisos (rapido) saem logo; o resto leva uma pausa curta."""
    f = _lock_chat(chat)
    with f['lock']:
        if not (rapido or quoted is not None) and config.get('ritmo') is not False:
            falta = f['ultimo'] + random.uniform(0.15, 0.35) - time.time()
            if falta > 0:
                time.sleep(falta)
        try:
            if imagem:
                r = wa.imagem(chat, imagem, text or '', quoted, mentions)
            else:
                r = wa.texto(chat, text, mentions, quoted)
        finally:
            f['ultimo'] = time.time()
    try:
        i = getattr(getattr(r, 'ID', None), 'real', None) or getattr(r, 'ID', None)
        if isinstance(i, str):
            _sent_ids.append(i)
            if len(_sent_ids) > 1000:
                del _sent_ids[:200]
    except Exception:
        pass
    return r

def enviar_sticker(gid, tipo, quoted=None):
    pasta = os.path.join(STICKERS_DIR, re.sub(r'[^0-9a-zA-Z._-]', '_', str(gid)))
    ficheiro = os.path.join(pasta, tipo + '.webp')
    if not os.path.exists(ficheiro):
        return False
    try:
        wa.sticker(gid, ficheiro, quoted)
        return True
    except Exception as e:
        log('Sticker não enviado:', e)
        return False

def del_msg(m):
    try:
        wa.apagar(m.chat, m.sender, m.id)
    except Exception as e:
        log('Não consegui apagar a mensagem:', e)

def marcar_falou(g, snd):
    if not isinstance(g.get('falaram'), dict):
        g['falaram'] = {}
        g['falaramDesde'] = agora_ms()
    ks = [snd.get('phone'), snd.get('jid') and num_of(snd['jid'])] + [num_of(i) for i in ((snd.get('entry') or {}).get('ids') or [])]
    mudou = False
    for k in ks:
        if k and k not in g['falaram']:
            g['falaram'][k] = agora_ms(); mudou = True
    if mudou:
        save()

def remover_users(gid, jids):
    ok = 0
    for j in jids:
        try:
            wa.mudar_participantes(gid, j, 'remove'); ok += 1
        except Exception as e:
            log('Falha ao remover', j, e)
        time.sleep(0.8)
    wa.esquecer_meta(gid)
    return ok

# ---------------------------------------------------------------- Participantes / identidades
def find_p(lista, cands):
    s = set(norm_jid(c) for c in cands if c)
    for e in lista:
        if any(i in s for i in e['ids']):
            return e
    return None

def ids_digits(e, phone):
    s = set(x for x in [phone, e and e.get('phone')] + [num_of(i) for i in ((e or {}).get('ids') or [])] if x)
    return list(s)

def is_in(arr, e, phone):
    arr = [str(x) for x in arr]
    return any(d in arr for d in ids_digits(e, phone))

def sender_of(m, lista):
    if m.from_me:
        e = find_p(lista, wa.me_ids)
        return {'fromMe': True, 'entry': e, 'phone': wa.me_phone, 'jid': (e and e['jid']) or (wa.me_ids[0] if wa.me_ids else m.sender)}
    cands = [m.sender, m.sender_alt]
    e = find_p(lista, cands)
    pj = next((c for c in cands if c and c.endswith('@s.whatsapp.net')), None)
    phone = (e and e['phone']) or (num_of(pj) if pj else None)
    if not phone and m.sender.endswith('@lid'):
        phone = wa.lid_tel.get(num_of(m.sender))
    return {'fromMe': False, 'entry': e, 'phone': phone, 'jid': (e and e['jid']) or m.sender}

def targets_from(m, lista, text):
    out = {}
    def add(jid):
        e = find_p(lista, [jid])
        phone = (e and e['phone']) or (num_of(jid) if str(jid).endswith('@s.whatsapp.net') else None)
        key = phone or num_of(jid)
        if key not in out:
            out[key] = {'jid': (e and e['jid']) or jid, 'phone': phone, 'key': key, 'entry': e}
    for j in m.mentioned:
        add(j)
    if m.q_participant:
        add(m.q_participant)
    for tok in str(text or '').split():
        if not is_phone_tok(tok):
            continue
        ph = norm_phone(tok)
        e = next((x for x in lista if x['phone'] == ph), None)
        if e:
            add(e['jid'])
        elif ph not in out:
            out[ph] = {'jid': ph + '@s.whatsapp.net', 'phone': ph, 'key': ph, 'entry': None}
    return list(out.values())

def eh_bot(jid):
    return norm_jid(jid) in wa.me_ids

# ---------------------------------------------------------------- Avisos, anti-flood, proteções
def warn(m, gid, g, snd, motivo):
    del_msg(m)
    key = snd['phone'] or num_of(snd['jid'])
    g['avisos'][key] = g['avisos'].get(key, 0) + 1
    n = g['avisos'][key]
    tag = '@' + num_of(snd['jid'])
    mx = config.get('maxAvisos', 3)
    if n >= mx:
        g['avisos'][key] = 0
        save()
        send(gid, '🚫 %s chegou a %d avisos (%s) e foi removido.' % (tag, mx, motivo), mentions=[snd['jid']], rapido=True)
        remover_users(gid, [snd['jid']])
    else:
        save()
        send(gid, '⚠️ %s, %s.\n*Aviso %d/%d*' % (tag, motivo, n, mx), mentions=[snd['jid']], rapido=True)

_flood = {}
def flood_check(gid, snd, text):
    k = gid + '|' + (snd['phone'] or num_of(snd['jid']))
    now = time.time()
    e = _flood.get(k) or {'msgs': [], 'mudoAte': 0}
    e['msgs'] = [x for x in e['msgs'] if now - x[0] < 60]
    x = norm(text or '').strip()
    e['msgs'].append((now, x))
    _flood[k] = e
    if len(_flood) > 2000:
        _flood.pop(next(iter(_flood)), None)
    if e['mudoAte'] > now:
        return 'silencioso'
    rapidas = len([1 for t, _ in e['msgs'] if now - t < 10])
    iguais = len([1 for _, y in e['msgs'] if y == x]) if x else 0
    if rapidas >= 6:
        e['mudoAte'] = now + 20; return 'flood'
    if iguais >= 4:
        e['mudoAte'] = now + 20; return 'repetida'
    return None

BUTTON_TYPES = ('buttonsMessage', 'listMessage', 'templateMessage', 'interactiveMessage', 'highlyStructuredMessage')

def eh_status_mention(m):
    """Mensagem que marca o grupo num status do WhatsApp."""
    t = m.tipo or ''
    if re.search(r'statusmention', t, re.I):
        return True
    if t == 'protocolMessage':
        try:
            ty = m.c.protocolMessage.type
            return ty == 25 or str(ty) == 'STATUS_MENTION_MESSAGE'
        except Exception:
            return False
    return False

def enforce(m, X):
    jid, g, snd, tipo, text = X['jid'], X['g'], X['snd'], m.tipo, m.text
    def notice(o_que):
        del_msg(m)
        send(jid, '⚠️ @%s, %s não é permitido neste grupo.' % (num_of(snd['jid']), o_que), mentions=[snd['jid']], rapido=True)
    if g['anticoncorrencia'] and is_in(db['concorrentes'], snd['entry'], snd['phone']):
        del_msg(m)
        send(jid, '🚫 Concorrente detectado (@%s) — removido do grupo.' % num_of(snd['jid']), mentions=[snd['jid']], rapido=True)
        remover_users(jid, [snd['jid']])
        return True
    if g['antistatus'] and eh_status_mention(m):
        notice('marcar o grupo em status'); return True
    if tipo in ('protocolMessage', 'reactionMessage'):
        return False
    if g['antiboton'] and tipo in BUTTON_TYPES:
        notice('enviar botões/menus interativos'); return True
    img, vid, aud, doc, stk = (tipo == 'imageMessage', tipo == 'videoMessage', tipo == 'audioMessage',
                               tipo == 'documentMessage', tipo == 'stickerMessage')
    if g['antifoto'] and img: notice('enviar fotos'); return True
    if g['antivideo'] and vid: notice('enviar vídeos'); return True
    if g['antiaudio'] and aud: notice('enviar áudios'); return True
    if g['antidoc'] and doc: notice('enviar documentos'); return True
    if g['antimidia'] and (img or vid or aud or doc or stk): notice('enviar mídia'); return True
    if g['antiflood']:
        f = flood_check(jid, snd, text)
        if f == 'silencioso':
            del_msg(m); return True
        if f:
            warn(m, jid, g, snd, 'não envie mensagens tão depressa (spam)' if f == 'flood' else 'não repita a mesma mensagem (spam)')
            return True
    if text:
        if g['antilink'] and LINK_RE.search(text):
            warn(m, jid, g, snd, 'links não são permitidos'); return True
        if g['antipalavra'] and has_bad_word(text):
            warn(m, jid, g, snd, 'palavrões não são permitidos'); return True
    return False

# ---------------------------------------------------------------- Reações
EMO_CMD = {
    'compra': '✅', 'menudono': '👑', 'ok': '✅', 'preco': '💳', 'precos': '💳', 'delpreco': '🚫', 'limparprecos': '🚫',
    'relatorio': '📊', 'pendentes': '⏳', 'mpesa': '💳', 'emola': '💳', 'destinos': '💳', 'ativardetecta': '💳',
    'compras': '📊', 'ranking': '📊', 'nanolista': '📊', 'palavras': '📊', 'stickers': '📊', 'detectar': '📊', 'c': '📊',
    'agendar': '⏳', 'agendargrupo': '⏳', 'agendados': '⏳',
    'ban': '🚫', 'apagar': '🚫', 'limpa': '🚫', 'fechar': '🚫', 'removerdestino': '🚫', 'removeragendamento': '🚫',
    'cancelarhora': '🚫', 'cancelaragendamento': '🚫', 'removerfechamentos': '🚫', 'limparnanos': '🚫', 'nanodel': '🚫',
    'zerarcompras': '🚫', 'desativardetecta': '🚫', 'delburlador': '🚫', 'delpalavra': '🚫', 'removerconcorrentes': '🚫',
    'antibotoff': '🚫', 'id': '🆔'
}

def emoji_comando(cmd, arg):
    if not cmd or cmd == 'bot':
        return None
    sub = (str(arg or '').strip().split() or [''])[0].lower()
    if cmd in FEATURES:
        return '🚫' if sub == 'off' else '💡'
    if cmd.startswith('delsticker'):
        return '🚫'
    return EMO_CMD.get(cmd, '💡')

def emoji_nano(trig, resp):
    t = re.sub(r'[^a-z0-9]+', ' ', norm(str(trig) + ' ' + str(resp)))
    def has(p): return re.search(p, t) is not None
    if has(r'\b(tabela|tabelas|preco|precos|tarifa|tarifas|pacotes?|lista|ranking|planos?|valores)\b'): return '📊'
    if has(r'\b(espera\w*|aguard\w*|pendente|demora\w*|processando|minutos?|ja ja|calma|paciencia)\b'): return '⏳'
    if has(r'\b(pagamento|pagar|pague|paga|mpesa|m pesa|emola|e mola|conta|chave|comprovativo|comprovante|transfer\w*|deposit\w*|pix|nib|iban)\b'): return '💳'
    if has(r'\b(recebi|recebido|entreg\w*|enviado|confirmad\w*|megas?|dados|cadastrad\w*|feito|concluid\w*)\b'): return '📥'
    if has(r'\b(proibido|regras?|nao pode\w*|spam|golpe|burla\w*|ban\w*|link\w*|concorrent\w*|remov\w*)\b'): return '🚫'
    return '💡'

def reagir(m, emoji):
    try:
        if not emoji or config.get('reacoes') is False:
            return
        wa.reagir(m, emoji)
    except Exception:
        pass

# ---------------------------------------------------------------- Sessões de números (.conectar / .sessoes / .limparsessoes)
# Cada número extra corre num PROCESSO SEPARADO (pasta sessoes/<número>, com a sua própria sessão, config e dados).
# Assim, se um número falhar ou bloquear, o bot principal e os grupos dele nunca são afetados.
SESSOES_FILE = os.path.join(ROOT, 'sessoes.json')
SESSOES_DIR = os.path.join(ROOT, 'sessoes')
IPC_DIR = os.path.join(ROOT, 'ipc')
PAREAR_ESPERA = 60      # segundos à espera do código em cada tentativa (3 tentativas)
_sessoes = {}          # (só por compatibilidade; as ligações vivem nos processos filhos)
_sess_aviso = {}       # número -> função chamada quando o número ficar conectado
_lock_sess = threading.RLock()
_procs = {}            # número -> processo filho
_sess_reinicios = {}   # número -> instantes dos últimos reinícios
PIDS_MIN_LIVRES = 15   # processos/fios que têm de estar livres no servidor para abrir um número (protege o bot principal)
_sess_falhas = {}      # número -> [reinícios seguidos, instante a partir do qual pode tentar outra vez]

def _sess_pode_reiniciar(num, agora=None):
    """Espera crescente entre reinícios (30 s, 1 min, 2 min, 4 min, no máximo 5 min). Nunca desiste: tenta sempre outra vez."""
    agora = time.time() if agora is None else agora
    f = _sess_falhas.get(num)
    return f is None or agora >= f[1]

def _sess_registar_reinicio(num, agora=None):
    agora = time.time() if agora is None else agora
    f = _sess_falhas.get(num) or [0, 0]
    f[0] += 1
    f[1] = agora + min(300, 30 * (2 ** (f[0] - 1)))
    _sess_falhas[num] = f

def _sess_ordem(nums):
    """Números com aluguel (clientes a pagar) primeiro: se o servidor só aguentar alguns, são esses que ficam ligados."""
    return sorted(nums, key=lambda n: 0 if sess_tem_aluguel(n) else 1)

def pids_info():
    """(em uso, limite) de processos/threads que o servidor permite; None se não der para saber."""
    for base in ('/sys/fs/cgroup', '/sys/fs/cgroup/pids'):
        try:
            with open(os.path.join(base, 'pids.max')) as f:
                lim = f.read().strip()
            with open(os.path.join(base, 'pids.current')) as f:
                uso = int(f.read().strip())
            if lim.isdigit():
                return uso, int(lim)
        except Exception:
            continue
    return None

def _erro_sem_espaco(motivo):
    return 'pthread_create' in (motivo or '') or 'Resource temporarily unavailable' in (motivo or '') or 'can\'t start new thread' in (motivo or '')

def mem_livre_mb():
    """Memória livre (MB) que o plano ainda permite; None se não der para saber."""
    for lim_f, uso_f in (('/sys/fs/cgroup/memory.max', '/sys/fs/cgroup/memory.current'),
                         ('/sys/fs/cgroup/memory/memory.limit_in_bytes', '/sys/fs/cgroup/memory/memory.usage_in_bytes')):
        try:
            with open(lim_f) as f:
                lim = f.read().strip()
            with open(uso_f) as f:
                uso = int(f.read().strip())
            if lim.isdigit() and int(lim) < 1 << 50:
                return (int(lim) - uso) / 1048576.0
        except Exception:
            continue
    return None

def principal_estavel(seg=45):
    """True se o bot principal está ligado ao WhatsApp há pelo menos 'seg' segundos."""
    d = getattr(wa_principal, 'estavel_desde', 0)
    return bool(wa_principal.conectado and d and time.time() - d >= seg)

def limpar_core():
    """Apaga ficheiros 'core' (restos de falhas do servidor) no bot e nas pastas das sessões."""
    pastas = [BASE, ROOT]
    try:
        pastas += [os.path.join(SESSOES_DIR, d) for d in os.listdir(SESSOES_DIR)]
    except Exception:
        pass
    apagados = 0
    for p in set(pastas):
        try:
            for n in os.listdir(p):
                f = os.path.join(p, n)
                if re.match(r'^core(\.\d+)?$', n) and os.path.isfile(f):
                    os.remove(f)
                    apagados += 1
        except Exception:
            pass
    if apagados:
        log('🧹 Apagados %d ficheiro(s) "core" (restos de falhas do servidor).' % apagados)

ARQUIVO_DIR = os.path.join(ROOT, 'dados_numeros')     # configurações dos grupos de cada número: sobrevivem a limpar/reconectar sessões

def arquivar_sessao(num):
    """Guarda a configuração dos grupos (e os stickers) do número antes de apagar a pasta da sessão."""
    try:
        d = sess_dir(num); dest = os.path.join(ARQUIVO_DIR, num)
        if _grupos_em(os.path.join(d, 'db.json')) > 0:
            os.makedirs(dest, exist_ok=True)
            shutil.copyfile(os.path.join(d, 'db.json'), os.path.join(dest, 'db.json'))
        if os.path.isdir(os.path.join(d, 'stickers_grupo')):
            shutil.copytree(os.path.join(d, 'stickers_grupo'), os.path.join(dest, 'stickers_grupo'), dirs_exist_ok=True)
    except Exception as e:
        log('Arquivo da sessão %s: %s' % (num, e))

def restaurar_sessao(num):
    """Se o número já teve grupos configurados, devolve-lhe as configurações."""
    try:
        d = sess_dir(num); dest = os.path.join(ARQUIVO_DIR, num)
        if os.path.exists(os.path.join(dest, 'db.json')) and not os.path.exists(os.path.join(d, 'db.json')):
            shutil.copyfile(os.path.join(dest, 'db.json'), os.path.join(d, 'db.json'))
            log('♻️ Configuração dos grupos do número %s restaurada.' % num)
        if os.path.isdir(os.path.join(dest, 'stickers_grupo')) and not os.path.isdir(os.path.join(d, 'stickers_grupo')):
            shutil.copytree(os.path.join(dest, 'stickers_grupo'), os.path.join(d, 'stickers_grupo'))
    except Exception as e:
        log('Restauro da sessão %s: %s' % (num, e))

def sess_dir(num):
    return os.path.join(SESSOES_DIR, num)

def sess_arquivo(num):
    return os.path.join(sess_dir(num), 'sessao.db')

def sess_ler():
    try:
        x = _ler_json(SESSOES_FILE)
        if isinstance(x, dict) and isinstance(x.get('lista'), dict):
            return x
    except Exception:
        pass
    return {'seq': 0, 'lista': {}}

def sess_gravar(x):
    try:
        with open(SESSOES_FILE + '.tmp', 'w', encoding='utf8') as f:
            json.dump(x, f, ensure_ascii=False, indent=2)
        os.replace(SESSOES_FILE + '.tmp', SESSOES_FILE)
    except Exception as e:
        log('sessoes.json:', e)

GRACA_MS = 72 * 3600 * 1000     # um número novo (ou ligado com .ligar) fica ligado 72 h, para dar tempo de pôr o .aluguel
_aluguel_cache = {}

def sess_tem_aluguel(num):
    """True se algum grupo desse número tem aluguel ativo (lê os dados do próprio número)."""
    c = _aluguel_cache.get(num)
    if c and time.time() - c[0] < 300:
        return c[1]
    r = False
    try:
        d = _ler_json(os.path.join(sess_dir(num), 'db.json'))
        for g in (d.get('grupos') or {}).values():
            if not sem_aluguel(g):
                r = True
                break
    except Exception:
        r = False
    _aluguel_cache[num] = (time.time(), r)
    return r

def sess_deve_correr(num):
    # Um número ligado com .conectar nunca é desligado sozinho (nem por falta de aluguel, nem pelas 72 h).
    # Só termina se a própria pessoa sair do aparelho ou se o WhatsApp o desligar/bloquear (deslogado.flag),
    # ou se o dono usar .limparsessoes.
    return True

def sess_marcar_ligado(num):
    with _lock_sess:
        x = sess_ler()
        if num in x['lista']:
            x['lista'][num]['ligadoEm'] = agora_ms()
            sess_gravar(x)
    _aluguel_cache.pop(num, None)

def sess_id(num):
    with _lock_sess:
        x = sess_ler()
        if num not in x['lista']:
            x['seq'] = int(x.get('seq') or 0) + 1
            x['lista'][num] = {'id': 'session-%d' % x['seq'], 'criado': agora_ms(), 'ligadoEm': agora_ms()}
            sess_gravar(x)
        return x['lista'][num]['id']

def db_registada(caminho):
    """True se o ficheiro de sessão já tem um aparelho emparelhado."""
    if not os.path.exists(caminho):
        return False
    try:
        import sqlite3
        con = sqlite3.connect(caminho, timeout=3)
        try:
            return con.execute('SELECT COUNT(*) FROM whatsmeow_device').fetchone()[0] > 0
        finally:
            con.close()
    except Exception:
        return False

def sess_registada(num):
    return db_registada(sess_arquivo(num))

def sess_eh_cliente(c):
    return False

def _vivo(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False

def sess_estado(num):
    """Lê o 'batimento' que o processo da sessão escreve de 10 em 10 segundos."""
    try:
        x = _ler_json(os.path.join(sess_dir(num), 'estado.json'))
        vivo = time.time() - float(x.get('ts', 0)) < 45
        return {'vivo': vivo, 'online': bool(vivo and x.get('conectado')), 'pid': x.get('pid')}
    except Exception:
        return {'vivo': False, 'online': False, 'pid': None}

def sess_preparar(num):
    d = sess_dir(num)
    cfg = dict(config)
    cfg['numeroBot'] = num
    cfg['donos'] = list(config.get('donos') or [])
    erro = None
    for _ in range(5):
        try:
            os.makedirs(d, exist_ok=True)
            tmp = os.path.join(d, 'config.json.%d.%d.tmp' % (os.getpid(), threading.get_ident()))
            with open(tmp, 'w', encoding='utf8') as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, os.path.join(d, 'config.json'))
            restaurar_sessao(num)
            return
        except OSError as e:          # a pasta foi apagada/recriada no meio: tenta de novo
            erro = e
            time.sleep(0.4)
    raise erro

def sess_iniciar(num):
    with _lock_sess:
        p = _procs.get(num)
        if p is not None and p.poll() is None:
            return p
        pi = pids_info()
        if pi is not None and pi[1] - pi[0] < PIDS_MIN_LIVRES:     # sem processos livres: abrir mais um número faria o bot principal cair (erro "can't start new thread")
            raise RuntimeError('o servidor tem poucos processos livres (%d de %d em uso): o número espera a sua vez para não derrubar o bot principal.' % (pi[0], pi[1]))
        ml = mem_livre_mb()
        if ml is not None and ml < 90:         # sem memória livre: abrir mais um número faria o bot principal cair
            raise RuntimeError('o servidor só tem %.0f MB de memória livre (precisa de uns 90 MB para abrir um número). Apague números que não usa com *.limparsessoes <número>*.' % ml)
        est = sess_estado(num)       # sobra de uma execução anterior do bot? fecha-a antes de abrir outra
        if est['vivo'] and est['pid'] and _vivo(est['pid']) and (p is None or int(est['pid']) != p.pid):
            try:
                os.kill(int(est['pid']), 15)
            except Exception:
                pass
            time.sleep(2)
        sess_preparar(num)
        for f in ('sair.flag', 'deslogado.flag'):
            try:
                os.remove(os.path.join(sess_dir(num), f))
            except Exception:
                pass
        lf = os.path.join(sess_dir(num), 'bot.log')
        try:
            modo = 'wb' if os.path.exists(lf) and os.path.getsize(lf) > 2000000 else 'ab'
        except Exception:
            modo = 'ab'
        logf = open(lf, modo)
        env = dict(os.environ)
        env.update({'BOT_BASE': sess_dir(num), 'BOT_ROOT': ROOT, 'BOT_SESSAO': num, 'BOT_PAI': str(os.getpid()),
                    'GOMAXPROCS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MALLOC_ARENA_MAX': '2'})   # menos threads e menos memória por número (alguns servidores limitam)
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__)], cwd=sess_dir(num), env=env,
                             stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, close_fds=True)
        _procs[num] = p
        return p

def sess_parar(num, sair=False):
    with _lock_sess:
        p = _procs.pop(num, None)
    est = sess_estado(num)
    pid = p.pid if p is not None else (est['pid'] if est['vivo'] else None)
    if sair:           # pede ao processo para terminar também a sessão no WhatsApp da pessoa
        try:
            with open(os.path.join(sess_dir(num), 'sair.flag'), 'w') as f:
                f.write('1')
        except Exception:
            pass
        for _ in range(16):
            if (p is not None and p.poll() is not None) or (p is None and not (pid and _vivo(pid))):
                break
            time.sleep(0.5)
    if p is not None:
        if p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
    elif pid and _vivo(pid):
        try:
            os.kill(int(pid), 15)
        except Exception:
            pass
    try:                      # o batimento antigo não pode enganar: o número já não está ligado
        os.remove(os.path.join(sess_dir(num), 'estado.json'))
    except Exception:
        pass

def sess_fechar(num, apagar=False, sair=False, esquecer=False):
    """Fecha a sessão. apagar = apaga os ficheiros; sair = termina também a sessão no WhatsApp da pessoa."""
    with _lock_sess:
        _sess_aviso.pop(num, None)
    try:
        sess_parar(num, sair)
    except Exception as e:
        log('Sessão %s ao fechar: %s' % (num, e))
    if apagar:
        if esquecer:
            shutil.rmtree(os.path.join(ARQUIVO_DIR, num), ignore_errors=True)
        else:
            arquivar_sessao(num)
        shutil.rmtree(sess_dir(num), ignore_errors=True)
        with _lock_sess:
            x = sess_ler()
            if num in x['lista']:
                del x['lista'][num]
                sess_gravar(x)

def _sess_vigiar_emparelhamento(num):
    p0 = _procs.get(num)
    fim = time.time() + 180
    while time.time() < fim:
        time.sleep(3)
        if num not in _procs or _procs.get(num) is not p0:      # fechada ou já recomeçada por outro pedido
            return
        if sess_estado(num)['online']:
            cb = _sess_aviso.pop(num, None)
            if cb:
                try:
                    cb()
                except Exception:
                    pass
            return
    if _procs.get(num) is p0 and not sess_registada(num):        # ninguém usou o código: limpa a sessão pendente
        sess_fechar(num, apagar=True)

def _fim_log(num):
    """Última linha útil do log do processo da sessão (para dizer ao dono o que se passou)."""
    try:
        with open(os.path.join(sess_dir(num), 'bot.log'), encoding='utf8', errors='ignore') as f:
            linhas = [l.strip() for l in f.read().splitlines() if l.strip()]
        for l in reversed(linhas):
            if 'tentativa' in l or 'rro' in l or 'ailed' in l or 'Traceback' in l or '❌' in l:
                return l[:160]
        return linhas[-1][:160] if linhas else ''
    except Exception:
        return ''

_emp_em_curso = {}     # número -> pedido a decorrer

def sess_emparelhar(num):
    """Gera o código de um número. Se já houver um pedido a decorrer para o mesmo número, espera por ele e devolve o mesmo código."""
    with _lock_sess:
        cur = _emp_em_curso.get(num)
        dono = cur is None
        if dono:
            cur = {'ev': threading.Event(), 'res': None, 'err': None}
            _emp_em_curso[num] = cur
    if not dono:
        cur['ev'].wait(240)
        if cur['err']:
            raise RuntimeError(cur['err'])
        if cur['res']:
            return cur['res']
        raise RuntimeError('o pedido anterior ainda está a decorrer, aguarde um pouco')
    try:
        cur['res'] = _sess_emparelhar_real(num)
        return cur['res']
    except Exception as e:
        cur['err'] = str(e)
        raise
    finally:
        cur['ev'].set()
        with _lock_sess:
            _emp_em_curso.pop(num, None)

def _sess_emparelhar_real(num):
    """Abre um processo para o número e devolve o código de emparelhamento. Tenta até 3 vezes (o WhatsApp às vezes demora ou limita pedidos)."""
    motivo = ''
    codigo = ''
    pi = pids_info()
    if pi and pi[1] - pi[0] < 4:        # só protege o bot principal: sem 4 fios livres nem ele consegue trabalhar
        raise RuntimeError('o servidor está no limite (%d de %d processos). Apague um número que não usa com *.limparsessoes <número>*.' % (pi[0], pi[1]))
    for tentativa in range(3):
        sess_fechar(num, apagar=True)
        sess_preparar(num)
        ficheiro = os.path.join(sess_dir(num), 'codigo_pareamento.txt')
        try:
            p = sess_iniciar(num)
        except Exception as e:
            motivo = 'não consegui abrir o processo: %s' % e
            time.sleep(2)
            continue
        limite = time.time() + PAREAR_ESPERA
        while time.time() < limite:
            if os.path.exists(ficheiro):
                try:
                    with open(ficheiro, encoding='utf8') as f:
                        codigo = f.read().strip()
                except Exception:
                    codigo = ''
                if codigo:
                    break
            if p.poll() is not None:
                break
            time.sleep(1)
        if codigo:
            break
        motivo = _fim_log(num) or 'o WhatsApp não devolveu o código a tempo'
        log('Código para %s: tentativa %d sem resposta (%s)' % (num, tentativa + 1, motivo))
        if _erro_sem_espaco(motivo):
            motivo = 'o servidor não deixa abrir mais um número (acabaram os processos/memória do plano). Use *.sessoes* para ver os números ligados e *.limparsessoes <número>* para libertar espaço, e tente outra vez.'
            break
    if not codigo:
        sess_fechar(num, apagar=True)
        raise RuntimeError(motivo or 'o WhatsApp não devolveu o código a tempo')
    raw = re.sub(r'[^A-Za-z0-9]', '', codigo)
    codigo = (raw[:4] + '-' + raw[4:]) if len(raw) == 8 else codigo
    sid = sess_id(num)
    threading.Thread(target=_sess_vigiar_emparelhamento, args=(num,), daemon=True).start()
    return {'codigo': codigo, 'id': sid}

# ----- pedidos entre processos: qualquer número (principal ou sessão) pode usar .conectar / .sessoes / .limparsessoes;
# quem trata de tudo é o bot principal, que é o único a abrir e fechar processos.
def ipc_pedir(op, espera=230, **dados):
    os.makedirs(IPC_DIR, exist_ok=True)
    pid_ = '%d-%d' % (os.getpid(), int(time.time() * 1000))
    pedido = os.path.join(IPC_DIR, 'pedido-%s.json' % pid_)
    resp = os.path.join(IPC_DIR, 'resp-%s.json' % pid_)
    dados['op'] = op
    with open(pedido + '.tmp', 'w', encoding='utf8') as f:
        json.dump(dados, f)
    os.replace(pedido + '.tmp', pedido)
    fim = time.time() + espera
    while time.time() < fim:
        if os.path.exists(resp):
            try:
                with open(resp, encoding='utf8') as f:
                    x = json.load(f)
                os.remove(resp)
                if not x.get('ok'):
                    raise RuntimeError(x.get('erro') or 'erro')
                return x
            except (ValueError, OSError):
                pass
        time.sleep(0.5)
    try:
        os.remove(pedido)
    except Exception:
        pass
    raise RuntimeError('o bot principal não respondeu (está ligado?)')

def _limpar_sessoes(alvo, esquecer=False):
    lst = [s for s in sess_listar() if not alvo or s['num'] == alvo]
    for s in lst:
        try:
            sess_fechar(s['num'], True, True, esquecer)
        except Exception as e:
            log('Limpar sessão %s: %s' % (s['num'], e))
    if not alvo:
        with _lock_sess:
            x = sess_ler(); x['lista'] = {}; x['seq'] = 0; sess_gravar(x)
    return len(lst)

def _ligar_sessao(num):
    """Volta a ligar um número em pausa. Devolve 'ligado', 'ja' ou 'inexistente'."""
    if num not in sess_ler()['lista'] and not os.path.isdir(sess_dir(num)):
        return 'inexistente'
    if not sess_registada(num):
        return 'inexistente'
    sess_marcar_ligado(num)
    p = _procs.get(num)
    if (p is not None and p.poll() is None) or sess_estado(num)['online']:
        return 'ja'
    sess_iniciar(num)
    return 'ligado'

def _ipc_tratar(caminho):
    nome = os.path.basename(caminho)[len('pedido-'):-len('.json')]
    try:
        with open(caminho, encoding='utf8') as f:
            p = json.load(f)
        os.remove(caminho)
        op = p.get('op')
        if op == 'conectar':
            out = dict(sess_emparelhar(str(p['num'])), ok=True)
        elif op == 'listar':
            out = {'ok': True, 'lista': sess_listar(), 'principal': bool(wa_principal.conectado), 'numeroBot': config.get('numeroBot')}
        elif op == 'limpar':
            out = {'ok': True, 'n': _limpar_sessoes(str(p.get('alvo') or ''), bool(p.get('esquecer')))}
        elif op == 'ligar':
            out = {'ok': True, 'estado': _ligar_sessao(str(p['num']))}
        else:
            out = {'ok': False, 'erro': 'pedido desconhecido'}
    except Exception as e:
        out = {'ok': False, 'erro': str(e)}
    try:
        with open(os.path.join(IPC_DIR, 'resp-%s.json' % nome) + '.tmp', 'w', encoding='utf8') as f:
            json.dump(out, f)
        os.replace(os.path.join(IPC_DIR, 'resp-%s.json' % nome) + '.tmp', os.path.join(IPC_DIR, 'resp-%s.json' % nome))
    except Exception as e:
        log('Resposta ao pedido não gravada:', e)

def ipc_servir():
    os.makedirs(IPC_DIR, exist_ok=True)
    while True:
        time.sleep(1)
        aluguel_ipc_tratar()
        try:
            for n in os.listdir(IPC_DIR):
                c = os.path.join(IPC_DIR, n)
                if n.startswith('pedido-') and n.endswith('.json'):
                    threading.Thread(target=_ipc_tratar, args=(c,), daemon=True).start()
                elif time.time() - os.path.getmtime(c) > 900:       # lixo antigo
                    os.remove(c)
        except Exception as e:
            log('Pedidos entre processos:', e)

def api_emparelhar(num):
    return sess_emparelhar(num) if not SESSAO_NUM else ipc_pedir('conectar', num=num)

def api_listar():
    if not SESSAO_NUM:
        return {'lista': sess_listar(), 'principal': bool(wa_principal.conectado), 'numeroBot': config.get('numeroBot')}
    return ipc_pedir('listar', espera=20)

def api_ligar(num):
    return _ligar_sessao(num) if not SESSAO_NUM else ipc_pedir('ligar', espera=40, num=num)['estado']

def api_limpar(alvo, esquecer=False):
    return _limpar_sessoes(alvo, esquecer) if not SESSAO_NUM else ipc_pedir('limpar', espera=60, alvo=alvo, esquecer=esquecer)['n']

def sess_restaurar():
    time.sleep(10)
    while not principal_estavel(45):      # primeiro o bot principal tem de estar ligado e estável
        time.sleep(5)
    x = sess_ler()
    for num in _sess_ordem(list(x['lista'].keys())):
        try:
            if sess_registada(num) and sess_deve_correr(num):
                sess_iniciar(num)
                time.sleep(8)       # um número de cada vez, com pausa: abrir todos juntos esgotava os processos do servidor
        except Exception as e:
            log('Sessão %s não restaurada agora (volta a tentar sozinha): %s' % (num, e))

def sess_vigia():
    """Mantém as sessões ligadas: se um processo parar, abre-o outra vez, com espera crescente (30 s até 5 min) e sem nunca desistir."""
    while True:
        time.sleep(30)
        try:
            x = sess_ler()
            if not principal_estavel(45):      # com o principal em baixo, não abre nem reabre números extra
                continue
            for num in _sess_ordem(list(x['lista'].keys())):
                try:
                    if os.path.exists(os.path.join(sess_dir(num), 'deslogado.flag')):
                        log('ℹ️ Sessão %s terminada pela própria pessoa ou pelo WhatsApp.' % num)
                        sess_fechar(num, apagar=True)
                        continue
                    p = _procs.get(num)
                    if num in _sess_aviso or not sess_registada(num):
                        continue
                    if p is not None and p.poll() is None:
                        if sess_estado(num)['online']:      # ligado e estável: a espera crescente volta ao início
                            f = _sess_falhas.get(num)
                            if f and time.time() > f[1] + 600:
                                _sess_falhas.pop(num, None)
                        continue
                    if not sess_deve_correr(num) or not _sess_pode_reiniciar(num):
                        continue
                    _sess_registar_reinicio(num)       # nunca desiste: só espera mais (30 s, 1, 2, 4 e 5 min) entre tentativas
                    log('Sessão %s parada; a reiniciar…' % num)
                    sess_iniciar(num)
                    time.sleep(5)
                except Exception as e:       # um número com problema não pára o vigia dos outros
                    log('Vigia das sessões (%s):' % num, e)
        except Exception as e:
            log('Vigia das sessões:', e)

def sess_listar():
    x = sess_ler()
    nums = set(x['lista'].keys())
    try:
        for d in os.listdir(SESSOES_DIR):
            if re.match(r'^\d+$', d) and os.path.isdir(os.path.join(SESSOES_DIR, d)):
                nums.add(d)
    except Exception:
        pass
    out = []
    for num in nums:
        meta = x['lista'].get(num) or {}
        reg = sess_registada(num)
        est = sess_estado(num)
        out.append({'num': num, 'id': meta.get('id', '—'), 'criado': meta.get('criado'), 'reg': reg, 'online': est['online'],
                    'pausa': bool(reg and not est['vivo'] and not sess_deve_correr(num))})
    out.sort(key=lambda s: (int(re.sub(r'\D', '', str(s['id'])) or 0), s['num']))
    return out

def _filho_vigia():
    """Corre só nos processos das sessões: avisa que está vivo, obedece ao 'sair' e fecha se o bot principal parar."""
    pai = int(os.environ.get('BOT_PAI') or 0)
    ultimo = 0
    while True:
        time.sleep(2)
        aluguel_ipc_tratar()
        try:
            if pai and not _vivo(pai):
                log('O bot principal parou; esta sessão encerra.')
                os._exit(0)
            if os.path.exists(os.path.join(BASE, 'sair.flag')):
                try:
                    threading.Thread(target=lambda: wa_principal.client.logout(), daemon=True).start()
                except Exception:
                    pass
                time.sleep(5)
                os._exit(0)
            if time.time() - ultimo >= 10:
                ultimo = time.time()
                with open(os.path.join(BASE, 'estado.json.tmp'), 'w') as f:
                    json.dump({'ts': time.time(), 'conectado': bool(wa_principal.conectado), 'pid': os.getpid()}, f)
                os.replace(os.path.join(BASE, 'estado.json.tmp'), os.path.join(BASE, 'estado.json'))
        except Exception:
            pass

# ---------------------------------------------------------------- Comandos
KNOWN = set(list(FEATURES.keys()) + [
    'antibotoff', 'boasvindas', 'boasvindasreset', 'perdoar', 'removeragendamento', 'agendargrupo', 'cancelaragendamento',
    'removerfechamentos', 'agendar', 'agendados', 'cancelarhora', 'compras', 'semcompras', 'compra', 'nanoadd', 'nanodel',
    'limparnanos', 'nanolista', 'addconcorrentes', 'adminsall', 'detectar', 'removerconcorrentes', 'c', 'menu', 'comandos',
    'ajuda', 'addburlador', 'delburlador', 'addpalavra', 'delpalavra', 'palavras', 'abrir', 'fechar', 'gpa', 'gpf', 'promover',
    'rebaixar', 'apagar', 'limpa', 'limpar', 'ativardetecta', 'desativardetecta', 'enviar', 'entregas', 'apitoken', 'mpesa',
    'emola', 'destinos', 'removerdestino', 'ban', 'zerarcompras', 'ranking', 'bot', 'setsticker', 'setsticker_abrir',
    'setsticker_fechar', 'setsticker_pay', 'setsticker_ban', 'stickers', 'delsticker', 'delsticker_abrir', 'delsticker_fechar',
    'delsticker_pay', 'delsticker_ban', 'aluguel', 'alugueis', 'cancelaraluguel', 'dono', 'adddono', 'deldono', 'conectar', 'ligar',
    'sessoes', 'sessions', 'limparsessoes', 'fantasmas', 'relatorio', 'pendentes', 'planos', 'setplanos', 'delplanos',
    'menudono', 'ok', 'preco', 'precos', 'delpreco', 'limparprecos', 'assistente', 'iachave', 'difundir', 'backup',
    'desfazer', 'cliente', 'auto', 'meunivel', 'todos', 'regras', 'setregras', 'delregras', 'status', 'exportar', 'ping', 'link', 'seguranca', 'id'])
PUBLICOS = {'dono', 'bot', 'planos', 'precos', 'regras', 'meunivel', 'menu', 'comandos', 'ajuda', 'ping', 'link', 'seguranca'}
GLOBAL_OK = {'apitoken', 'status', 'exportar', 'menudono', 'iachave', 'difundir', 'backup', 'relatorio', 'planos', 'setplanos',
             'delplanos', 'dono', 'adddono', 'deldono', 'conectar', 'ligar', 'sessoes', 'sessions', 'limparsessoes', 'alugueis', 'menu',
             'comandos', 'ajuda', 'c', 'adminsall', 'addconcorrentes', 'addburlador', 'delburlador', 'addpalavra', 'delpalavra',
             'palavras', 'ping', 'aluguel', 'cancelaraluguel'}
ALIAS = {'sessões': 'sessoes', 'sessão': 'sessoes', 'sessao': 'sessoes', 'limparsessões': 'limparsessoes',
         'limpar-sessoes': 'limparsessoes', 'limparsessao': 'limparsessoes', 'limparsessão': 'limparsessoes', 'fantasma': 'fantasmas',
         'addmpesa': 'mpesa', 'addm_pesa': 'mpesa', 'add-mpesa': 'mpesa', 'addmola': 'emola', 'addemola': 'emola',
         'add-emola': 'emola', 'add-mola': 'emola', 'ativar': 'aluguel'}
PORTADOS = set(list(FEATURES.keys()) + [
    'antibotoff', 'boasvindas', 'boasvindasreset', 'perdoar', 'agendar', 'agendados', 'cancelarhora', 'removeragendamento',
    'agendargrupo', 'cancelaragendamento', 'todos', 'regras', 'setregras', 'delregras', 'aluguel', 'cancelaraluguel', 'alugueis',
    'dono', 'adddono', 'deldono', 'bot', 'abrir', 'fechar', 'gpa', 'gpf', 'promover', 'rebaixar', 'ban', 'apagar', 'limpa',
    'limpar', 'nanoadd', 'nanodel', 'limparnanos', 'nanolista', 'addpalavra', 'delpalavra', 'palavras', 'menu', 'comandos',
    'ajuda', 'menudono', 'ping', 'link', 'seguranca', 'conectar', 'ligar', 'sessoes', 'sessions', 'limparsessoes', 'id'])

def split_cmd(body):
    mt = re.match(r'^([^\s,]+)', body)
    cmd0 = mt.group(1).lower() if mt else ''
    cmd = ALIAS.get(cmd0, cmd0)
    rest = body[len(cmd0):]
    comma = bool(re.match(r'^\s*,', rest))
    if comma:
        rest = re.sub(r'^\s*,', '', rest, count=1)
    return cmd, rest.strip(), comma

def run_command(m, X):
    jid, is_group, g, lista, snd = X['jid'], X['isGroup'], X['g'], X['list'], X['snd']
    bot_admin, cmd, arg, args, comma = X['botAdmin'], X['cmd'], X['argText'], X['args'], X['comma']
    def R(text, mentions=None):
        return send(jid, text, mentions=mentions, quoted=m)
    dono = _snd_dono(snd)

    if not is_group and cmd not in GLOBAL_OK:
        return R('ℹ️ Este comando só funciona dentro de grupos.')
    if cmd not in PORTADOS:
        return R('⏳ O comando *.%s* ainda não foi passado para a versão Python do bot. Está na lista da próxima fase.' % cmd)

    # ----- ligar / desligar funções
    if cmd in FEATURES or cmd == 'antibotoff':
        feat = 'antiboton' if cmd == 'antibotoff' else cmd
        v = parse_on_off(args[0] if args else '')
        if cmd == 'antibotoff':
            v = False
        if cmd == 'antiboton' and v is None and not args:
            v = True
        if v is None:
            return R('ℹ️ *%s*: %s\nUso: *.%s on* ou *.%s off*' % (FEATURES[feat], 'ligado ✅' if g[feat] else 'desligado ❌', feat, feat))
        g[feat] = v
        save()
        t = '%s *%s* %s.' % ('✅' if v else '❌', FEATURES[feat], 'ligado' if v else 'desligado')
        if v and feat not in ('bemvindo', 'saida', 'entregaauto', 'nanoativar') and not bot_admin:
            t += '\n⚠️ Preciso de ser *admin* do grupo para apagar mensagens e remover membros.'
        return R(t)

    if cmd in ('menu', 'comandos', 'ajuda'):
        return enviar_menu(m, jid, menu_texto(), ['menu-banner.jpg'], '📋 *%s*\nMenu de comandos 👇' % _nome_bot())
    if cmd == 'menudono':
        if not dono:
            return R('⛔ Só o dono do bot pode ver este menu.')
        return enviar_menu(m, jid, menu_dono_texto(), ['menu-dono.jpg', 'menu-dono.png', 'menu-dono.jpeg', 'menu-banner.jpg'],
                           '👑 *MENU DO DONO*\n_Comandos exclusivos do dono do bot_')
    if cmd == 'ping':
        seg = int(time.time() - BOT_STARTED_AT)
        dur = '%dd %dh %dm %ds' % (seg // 86400, seg % 86400 // 3600, seg % 3600 // 60, seg % 60)
        lat = max(0, int((time.time() - m.ts) * 1000)) if m.ts else 0
        return R('╭━━━━━━━━━━━━━━━━━━━━╮\n   ✦ 📡 𝗣𝗜𝗡𝗚 ✦\n╰━━━━━━━━━━━━━━━━━━━━╯\n'
                 '│ ⚡ 𝗔𝘁𝗿𝗮𝘀𝗼 𝗲𝘀𝘁𝗶𝗺𝗮𝗱𝗼 𝗱𝗮 𝗺𝗲𝗻𝘀𝗮𝗴𝗲𝗺: %d ms\n│ 🚦 𝗘𝘀𝘁𝗮𝗱𝗼: %s\n│ ⏱️ 𝗧𝗲𝗺𝗽𝗼 𝗮𝘁𝗶𝘃𝗼: %s\n│ 🐍 𝗣𝘆𝘁𝗵𝗼𝗻: %s\n╰─────────────────\n'
                 'ℹ️ A latência é uma estimativa do tempo desde a mensagem; não é um teste de velocidade da internet.'
                 % (lat, '🟢 Ligado' if wa.conectado else '🔴 Desligado', dur, platform.python_version()))
    if cmd == 'link':
        if not is_group:
            return R('ℹ️ Use *.link* dentro do grupo.')
        if not bot_admin:
            return R('⚠️ Preciso ser administrador para obter o link de convite deste grupo.')
        try:
            code = wa.link_convite(jid)
            if not code:
                return R('❌ Não consegui obter o link agora.')
            return R('🔗 *LINK DE CONVITE DO GRUPO*\nhttps://chat.whatsapp.com/%s\n\nPartilhe apenas com pessoas que deseja convidar.' % code)
        except Exception:
            return R('❌ Não consegui obter o link. Confirme se continuo como administrador.')
    if cmd == 'seguranca':
        st = g or group_defaults()
        on = lambda k: '🟢 ON' if st.get(k) else '⚪ OFF'
        return R('╭━━━━━━━━━━━━━━━━━━━━╮\n   ✦ 🛡️ 𝗦𝗘𝗚𝗨𝗥𝗔𝗡𝗖̧𝗔 ✦\n╰━━━━━━━━━━━━━━━━━━━━╯\n'
                 '🌊 Anti-flood: %s\n🔗 Anti-link: %s\n🧼 Anti-palavra: %s\n📷 Anti-foto: %s\n🎬 Anti-vídeo: %s\n🎧 Anti-áudio: %s\n'
                 '📄 Anti-documento: %s\n📵 Anti-mídia: %s\n\n⚠️ Nenhum bot consegue garantir que uma conta nunca será restringida. '
                 'Evite spam, convites em massa, mensagens repetidas e denúncias; use apenas em grupos onde tens autorização.'
                 % (on('antiflood'), on('antilink'), on('antipalavra'), on('antifoto'), on('antivideo'), on('antiaudio'), on('antidoc'), on('antimidia')))

    if cmd == 'boasvindas':
        if not arg:
            return R('ℹ️ Mensagem atual:\n%s\n\nUso: *.boasvindas Olá @user, bem-vindo ao @grupo!*' % (g.get('msgBemvindo') or '(padrão)'))
        g['msgBemvindo'] = arg; save()
        return R('✅ Mensagem de boas-vindas guardada.\nLembre-se de ligar com *.bemvindo on*.')
    if cmd == 'boasvindasreset':
        g['msgBemvindo'] = None; save()
        return R('✅ Mensagem personalizada removida (volta à padrão).')
    if cmd == 'perdoar':
        if re.match(r'^todos$', arg, re.I):
            g['avisos'] = {}; save()
            return R('✅ Avisos de todos os membros foram zerados.')
        ts = targets_from(m, lista, arg)
        if not ts:
            return R('Uso: *.perdoar @membro* (ou respondendo à mensagem dele) | *.perdoar todos*')
        for t in ts:
            for d in ids_digits(t['entry'], t['phone']):
                g['avisos'].pop(d, None)
        save()
        return R('✅ Avisos zerados para %d membro(s).' % len(ts))

    # ----- agendamentos de mensagens
    if cmd == 'agendar':
        w = parse_when(arg)
        usage = 'Uso:\n*.agendar 25/12/2026 08:00 Feliz Natal!*\n*.agendar 18:30 Promoção termina hoje*\n(ou responda a uma mensagem com *.agendar 18:30*)'
        if not w:
            return R(usage)
        texto = w['rest'] or m.q_text
        if not texto:
            return R(usage)
        if w['ts'] <= agora_ms() + 5000:
            return R('❌ Essa data/hora já passou.')
        db['seq'] += 1
        db['agendados'].append({'id': db['seq'], 'grupo': jid, 'ts': w['ts'], 'texto': texto, 'status': 'pendente', 'por': snd['phone']})
        save()
        return R('✅ Mensagem agendada para *%s*.' % fmt_local(w['ts']))
    if cmd == 'agendados':
        l = sorted([a for a in db['agendados'] if a['grupo'] == jid and a['status'] == 'pendente'], key=lambda a: a['ts'])
        if not l:
            return R('📭 Não há mensagens agendadas neste grupo.')
        return R('🗓️ *Mensagens agendadas*\n\n' + '\n'.join(
            '%d. %s — %s%s' % (i + 1, fmt_local(a['ts']), a['texto'][:60].replace('\n', ' '), '…' if len(a['texto']) > 60 else '') for i, a in enumerate(l)))
    if cmd == 'cancelarhora':
        if not arg:
            return R('Uso: *.cancelarhora 18:30* ou *.cancelarhora 25/12/2026 08:00*')
        hm = parse_hm(arg)
        if hm:
            casa = lambda a: hm_now(a['ts']) == hm
        else:
            w = parse_when(arg)
            if not w or not w['comData']:
                return R('❌ Formato inválido. Ex: *.cancelarhora 18:30* ou *.cancelarhora 25/12/2026 08:00*')
            casa = lambda a: a['ts'] == w['ts']
        antes = len(db['agendados'])
        db['agendados'] = [a for a in db['agendados'] if not (a['grupo'] == jid and a['status'] == 'pendente' and casa(a))]
        n = antes - len(db['agendados']); save()
        return R('✅ %d mensagem(ns) agendada(s) cancelada(s).' % n if n else '❌ Não encontrei mensagem agendada nesse horário.')
    if cmd == 'removeragendamento':
        antes = len(db['agendados'])
        db['agendados'] = [a for a in db['agendados'] if not (a['grupo'] == jid and a['status'] != 'pendente')]
        save()
        return R('🧹 %d mensagem(ns) já executada(s) removida(s).' % (antes - len(db['agendados'])))
    if cmd == 'agendargrupo':
        s = parse_agenda_grupo(arg)
        if not s:
            return R('Uso: *.agendargrupo 06:00 22:00* (abre às 06:00 e fecha às 22:00)\nou *.agendargrupo abrir 06:00 fechar 22:00*')
        g['agendaGrupo'] = dict(s, ultAbrir=None, ultFechar=None); save()
        t = '✅ Agendamento criado: abre às *%s* e fecha às *%s* (todos os dias).' % (s['abrir'], s['fechar'])
        if not bot_admin:
            t += '\n⚠️ Preciso de ser *admin* para abrir/fechar o grupo.'
        return R(t)
    if cmd == 'cancelaragendamento':
        if not g.get('agendaGrupo'):
            return R('ℹ️ Este grupo não tem agendamento de abertura/fecho.')
        g['agendaGrupo'] = None; save()
        return R('✅ Agendamento de abertura/fecho cancelado.')

    # ----- avisos gerais, regras
    if cmd == 'todos':
        return send(jid, arg.strip() or '📢 Atenção, pessoal!', mentions=[e['jid'] for e in lista if e['jid']], quoted=m)
    if cmd == 'regras':
        return R('📜 *Regras do grupo*\n\n%s' % g['regras'] if g.get('regras') else '📜 Este grupo ainda não tem regras.\nAdmins: *.setregras <texto>*')
    if cmd == 'setregras':
        if not arg.strip():
            return R('Uso: *.setregras <texto das regras>* (pode ter várias linhas)')
        g['regras'] = arg.strip(); save()
        return R('✅ Regras guardadas. Todos podem ver com *.regras*.')
    if cmd == 'delregras':
        g.pop('regras', None); save()
        return R('🗑️ Regras apagadas.')

    # ----- aluguel
    if cmd == 'id':
        return R(msg_id_grupo(jid))
    if cmd in ('aluguel', 'cancelaraluguel'):
        alvo_id, resto_id = extrair_id_grupo(arg)
        if alvo_id:      # plano pelo ID: vale para qualquer grupo de qualquer bot do dono (do privado ou de outro grupo)
            return R(aluguel_comando_por_id(cmd, alvo_id, resto_id, dono, aqui=(is_group and alvo_id == jid)))
        if not is_group:
            return R('ℹ️ Fora do grupo use o ID do grupo:\n*.aluguel 1d 120363433626109129@g.us*\n(ou *.ativar 1d <ID>*). O admin do grupo escreve *.id* para ver o ID.')
        a = (args[0] if args else '').lower()
        if cmd == 'aluguel' and not args:
            return R(estado_aluguel(g))
        if not dono:
            return R('⛔ Só o dono do bot pode ativar ou mudar o aluguel.')
        if cmd == 'aluguel' and norm(a) in ('livre', 'ilimitado', 'sempre', 'gratis'):
            g['exigeAluguel'] = False; save()
            return R('♾️ Este grupo ficou *livre* (sem limite de aluguel).')
        if cmd == 'cancelaraluguel' or a in ('off', 'cancelar', 'parar', 'terminar'):
            g.update(exigeAluguel=True, aluguelAte=0, aluguelAviso=False, aluguelFim=True); save()
            return R('⛔ Aluguel terminado. O bot fica em silêncio neste grupo até o dono ativar de novo.')
        ms = parse_duracao(arg)
        if not ms:
            return R('Uso:\n*.aluguel 1 dia*\n*.aluguel 2 horas*\n*.aluguel 30 minutos*\n*.aluguel 1 semana* · *1 mes*\n*.aluguel livre* · *.aluguel off*')
        base = g['aluguelAte'] if (g['exigeAluguel'] and g['aluguelAte'] > agora_ms()) else agora_ms()
        g['exigeAluguel'] = True; g['aluguelAte'] = base + ms; g['aluguelTotal'] = g['aluguelAte'] - agora_ms()
        g['aluguelAviso'] = False; g['aluguelFim'] = False; save()
        return R('✅ *Aluguel ativo!*\n🗓️ Termina em: %s\n⏳ Faltam: %s\n\nO bot já pode ser usado neste grupo. Escreva *.menu* para ver os comandos.'
                 % (fmt_local(g['aluguelAte']), fmt_dur(g['aluguelAte'] - agora_ms())))
    if cmd == 'alugueis':
        if not dono:
            return R('⛔ Só o dono do bot pode ver a lista de aluguéis.')
        try:
            nomes = wa.todos_os_grupos()
        except Exception:
            nomes = {}
        linhas = []
        for gid, gg in db['grupos'].items():
            if nomes and gid not in nomes:
                continue
            nome = nomes.get(gid) or gg.get('nome') or gid
            if not gg.get('exigeAluguel'): est = '♾️ livre'
            elif gg.get('aluguelAte', 0) > agora_ms(): est = '✅ até %s (%s)' % (fmt_local(gg['aluguelAte']), fmt_dur(gg['aluguelAte'] - agora_ms()))
            else: est = '⛔ sem aluguel'
            linhas.append('• *%s*\n   %s' % (nome, est))
        return R('⏳ *ALUGUÉIS*\n\n' + '\n'.join(linhas) if linhas else 'Ainda não há grupos.')

    # ----- APK: entrega automática de megas
    if cmd in APK_CMDS:
        return apk_comando(m, X, R, cmd, arg, args, dono)

    # ----- donos
    if cmd == 'dono':
        if not arg:
            # cartão do dono: foto de perfil + nome + link wa.me (qualquer pessoa pode ver)
            donos_l = list(config['donos'])
            if not donos_l:
                return R('ℹ️ Ainda não há dono definido.')
            if dono and getattr(m, 'push_name', '') and not config.get('donoNome') and num_of(snd['jid']) == donos_l[0]:
                config['donoNome'] = m.push_name; save_config()      # guarda o seu nome na primeira vez que usar .dono
            nome_d = config.get('donoNome') or 'Dono do bot'
            txt = ('╭━━━━━━━━━━━━━━━━━━━━╮\n   ✦ 👑 𝗗𝗢𝗡𝗢 𝗗𝗢 𝗕𝗢𝗧 ✦\n╰━━━━━━━━━━━━━━━━━━━━╯\n'
                   '│ 👤 *Nome:* %s\n│ 📱 *Número:* +%s\n│ 💬 *Falar comigo:* https://wa.me/%s') % (nome_d, donos_l[0], donos_l[0])
            for extra in donos_l[1:]:
                txt += '\n│\n│ 👥 *Outro dono:* +%s\n│ 💬 https://wa.me/%s' % (extra, extra)
            txt += '\n╰━━━━━━━━━━━━━━━━━━━━╯\n🇲🇿 _Feito pra Moz, por Moz_'
            foto = None
            for pid_try in (donos_l[0] + '@s.whatsapp.net', donos_l[0]):     # foto de perfil atual do dono
                try:
                    foto = foto_membro(pid_try)
                except Exception:
                    foto = None
                if foto:
                    break
            if not foto:        # plano B: se o WhatsApp não deixar ver a foto, usa dono.jpg (ou dono.png) da pasta do bot
                for n in ('dono.jpg', 'dono.jpeg', 'dono.png'):
                    p = os.path.join(BASE, n)
                    if os.path.exists(p):
                        try:
                            with open(p, 'rb') as fh:
                                foto = fh.read()
                            break
                        except Exception:
                            pass
            if foto:
                try:
                    return send(jid, txt, quoted=m, imagem=foto)
                except Exception as e:
                    log('Foto do dono falhou, a enviar só texto:', e)
            else:
                log('ℹ️ .dono: não consegui a foto de perfil de +%s (privacidade, sem foto ou número banido).' % donos_l[0])
            return R(txt)
        if not dono:
            return R('⛔ Apenas os donos do bot podem gerir a lista de donos.')
        if False:
            lista_d = '\n'.join('%d. +%s' % (i + 1, x) for i, x in enumerate(config['donos'])) if config['donos'] else '(apenas o próprio número do bot)'
            return R('👑 *DONOS DO BOT*\n\n%s\n\n• Adicionar dono: *.adddono 258841234567*\n• Remover dono: *.deldono 258841234567*\n• Definir dono único: *.dono 258841234567*' % lista_d)
        novo = norm_phone(arg)
        if not re.match(r'^\d{11,15}$', novo):
            return R('❌ Número inválido. Exemplo: *.dono 258841234567*')
        config['donos'] = [novo]; save_config()
        return R('✅ Lista de donos redefinida apenas para *+%s*.' % novo)
    if cmd == 'adddono':
        if not dono:
            return R('⛔ Apenas um dono pode adicionar outros donos.')
        novo = norm_phone(arg)
        if not re.match(r'^\d{11,15}$', novo):
            return R('❌ Número inválido.\nUse: *.adddono 258841234567*')
        if novo in config['donos']:
            return R('ℹ️ O número *+%s* já está na lista de donos.' % novo)
        config['donos'].append(novo); save_config()
        return R('✅ *+%s* foi adicionado como dono do bot.\n\n👑 *Donos atuais (%d):*\n%s' % (novo, len(config['donos']), '\n'.join('• +' + x for x in config['donos'])))
    if cmd == 'deldono':
        if not dono:
            return R('⛔ Apenas um dono pode remover donos.')
        alvo = norm_phone(arg)
        if not alvo or alvo not in config['donos']:
            return R('❌ Esse número não está na lista de donos.\nUse *.dono* para ver a lista.')
        if len(config['donos']) <= 1:
            return R('⚠️ Não podes remover o último dono do bot.')
        config['donos'] = [x for x in config['donos'] if x != alvo]; save_config()
        return R('✅ *+%s* foi removido dos donos.\n\n👑 *Donos restantes:*\n%s' % (alvo, '\n'.join('• +' + x for x in config['donos'])))

    # ----- sessões de números (só o dono): .conectar / .sessoes / .limparsessoes (funcionam em qualquer número do bot)
    if cmd == 'conectar':
        if not dono:
            return R('⛔ Apenas o dono pode conectar novos números.')
        alvo = re.sub(r'^00', '', re.sub(r'\D', '', str(arg or '')))
        if re.match(r'^0?8\d{8}$', alvo):
            alvo = str(config.get('codigoPais') or '258') + re.sub(r'^0', '', alvo)
        if not re.match(r'^[1-9]\d{9,14}$', alvo):
            return R('❌ *Formato inválido.*\n\nEscreve o comando seguido do número com o código do país.\n*Exemplo:* `.conectar 258841234567`')
        if alvo == re.sub(r'\D', '', str(config.get('numeroBot') or '')):
            return R('⚠️ Esse é o número deste bot, já está conectado.')
        if sess_estado(alvo)['online']:
            return R('✅ O número *%s* já está conectado (%s).' % (alvo, sess_id(alvo)))
        R('🔄 *A CONECTAR...*\n\nNúmero:\n%s\n\nAguarde enquanto gero o código de parelhamento (pode demorar até 2 minutos)...' % alvo)
        try:
            r = api_emparelhar(alvo)
        except Exception as e:
            return R('❌ Não consegui gerar o código para *%s*.\n📋 Motivo: %s\n\nEscreva *.conectar %s* outra vez daqui a um minuto.' % (alvo, e, alvo))
        def _avisar_quando_online(n=alvo, sid=r['id']):
            fim = time.time() + 240
            while time.time() < fim:
                time.sleep(3)
                if sess_estado(n)['online']:
                    try:
                        R('✅ O número *%s* foi conectado com sucesso!\n📂 Sessão: %s\n\nPara ele responder num grupo, escreva lá: *.aluguel 1d*' % (n, sid))
                    except Exception:
                        pass
                    return
        threading.Thread(target=_avisar_quando_online, daemon=True).start()
        R('✅ *CÓDIGO DE PARELHAMENTO*\n\n📱 Número:\n%s\n\n🔐 Código:\n*%s*\n\n━━━━━━━━━━━━━━━━━━\nPara conectar:\n'
          '1. Abra o WhatsApp\n2. Vá em *Aparelhos conectados*\n3. Clique em *Conectar aparelho*\n'
          '4. Escolha conectar usando número\n5. Toque em *Copiar código* e cole no WhatsApp\n━━━━━━━━━━━━━━━━━━\n'
          '📂 Sessão:\n%s' % (alvo, r['codigo'], r['id']))
        return R(r['codigo'])     # o código sozinho numa mensagem: toca e segura para copiar

    if cmd == 'ligar':
        if not dono:
            return R('⛔ Só o dono do bot pode ligar números.')
        alvo = re.sub(r'\D', '', str(arg or ''))
        if re.match(r'^0?8\d{8}$', alvo):
            alvo = str(config.get('codigoPais') or '258') + re.sub(r'^0', '', alvo)
        if not alvo:
            return R('Escreva o comando seguido do número.\n*Exemplo:* `.ligar 258841234567`')
        try:
            e = api_ligar(alvo)
        except Exception as ex:
            return R('❌ Não consegui ligar *%s*: %s' % (alvo, ex))
        if e == 'inexistente':
            return R('ℹ️ O número *%s* não está nas sessões (use *.conectar %s*).' % (alvo, alvo))
        if e == 'ja':
            return R('✅ O número *%s* já está ligado.' % alvo)
        return R('✅ A ligar o número *%s*. Fica ligado 72 horas; para continuar, ponha *.aluguel* nos grupos dele.' % alvo)

    if cmd in ('sessoes', 'sessions'):
        if not dono:
            return R('⛔ Só o dono do bot pode ver as sessões.')
        try:
            d = api_listar()
        except Exception as e:
            return R('❌ Não consegui ler as sessões: %s' % e)
        lst = d['lista']
        on = len([x for x in lst if x['online']])
        pausa = len([x for x in lst if x.get('pausa')])
        PAG = 25
        try:
            pag = max(1, int(re.sub(r'\D', '', str(arg or '')) or 1))
        except Exception:
            pag = 1
        paginas = max(1, (len(lst) + PAG - 1) // PAG)
        pag = min(pag, paginas)
        linhas = ['📂 *SESSÕES LIGADAS AO SERVIDOR*', '', '🤖 Principal: *+%s* — %s' % (d.get('numeroBot') or '—', '🟢 Online' if d.get('principal') else '🔴 Offline'), '']
        if not lst:
            linhas.append('ℹ️ Nenhuma outra sessão. Use *.conectar <número>* para ligar um número.')
        else:
            linhas += ['Total: *%d* · Online: *%d* · Em pausa: *%d*' % (len(lst), on, pausa), '']
            for i, x in enumerate(lst[(pag - 1) * PAG: pag * PAG], (pag - 1) * PAG):
                est = '🟢 Online' if x['online'] else ('💤 Em pausa (sem aluguel)' if x.get('pausa') else ('🔴 Offline' if x['reg'] else '⏳ À espera do código'))
                linhas += ['*%d.* %s' % (i + 1, x['id']), '📱 %s' % x['num'],
                           '%s%s' % (est, (' · desde ' + fmt_local(x['criado'])) if x['criado'] else ''), '']
            if paginas > 1:
                linhas += ['📄 Página %d de %d (use *.sessoes %d* para a seguinte)' % (pag, paginas, min(pag + 1, paginas)), '']
            linhas += ['Para ligar um em pausa: *.ligar <número>*', 'Para apagar todas: *.limparsessoes*', 'Para apagar uma: *.limparsessoes <número>*']
        pi = pids_info()
        if pi:
            linhas += ['', '🖥️ Servidor: %d de %d processos em uso' % pi]
        return R('\n'.join(linhas).strip())

    if cmd == 'limparsessoes':
        if not dono:
            return R('⛔ Só o dono do bot pode limpar as sessões.')
        alvo = re.sub(r'\D', '', str(arg or ''))
        if re.match(r'^0?8\d{8}$', alvo):
            alvo = str(config.get('codigoPais') or '258') + re.sub(r'^0', '', alvo)
        esquecer = any(norm(t) in ('tudo', 'apagartudo') for t in args)
        R('🧹 A limpar...' + ('' if esquecer else '\n(a configuração dos grupos de cada número fica guardada; para apagá-la também use *.limparsessoes <número> tudo*)'))
        try:
            n = api_limpar(alvo, esquecer)
        except Exception as e:
            return R('❌ Não consegui limpar: %s' % e)
        if not n:
            return R('ℹ️ Não há nenhuma sessão do número *%s*.' % alvo if alvo else 'ℹ️ Não há sessões para limpar.')
        return R('✅ *%d* %s. Os números foram desligados do servidor.' % (n, 'sessão removida' if n == 1 else 'sessões removidas'))

    # ----- bot on/off e cartão do plano
    if cmd == 'bot':
        sub = (args[0] if args else '').lower()
        if sub in ('on', 'off') and not X['isAdm']:
            return R('⛔ Só admins podem ligar ou desligar o bot.')
        if sub == 'off':
            g['silenciado'] = True; save()
            return R('╭━━━━━━━━━━━━━━━━━━━━╮\n   ✦ 🔕 𝗕𝗢𝗧 𝗗𝗘𝗦𝗔𝗧𝗜𝗩𝗔𝗗𝗢 ✦\n╰━━━━━━━━━━━━━━━━━━━━╯\n\n⏸️ O bot ficou em modo silencioso neste grupo.\nPara voltar: *.bot on*')
        if sub == 'on':
            g['silenciado'] = False; save()
            return R('╭━━━━━━━━━━━━━━━━━━━━╮\n   ✦ 🟢 𝗕𝗢𝗧 𝗔𝗧𝗜𝗩𝗔𝗗𝗢 ✦\n╰━━━━━━━━━━━━━━━━━━━━╯\n\n⚡ O bot voltou a funcionar neste grupo!\n🤖 Comandos e funções automáticas ativos.')
        if sub:
            return R('Uso: *.bot* (ver o plano) · *.bot on* / *.bot off* (admins)')
        def dur_longa(ms):
            ms = max(0, ms); d = int(ms // 86400000); h = int(ms % 86400000 // 3600000); mi = int(ms % 3600000 // 60000); sg = int(ms % 60000 // 1000)
            return '%d %s, %d h, %d min e %d s' % (d, 'dia' if d == 1 else 'dias', h, mi, sg)
        nome_bot = str(config.get('nomeBot') or 'KURAMA BOT').upper()
        ativo, validade, expira = True, 'Sem limite ♾️', 'Nunca'
        if g['exigeAluguel']:
            ativo = g['aluguelAte'] > agora_ms()
            validade = dur_longa(g['aluguelAte'] - agora_ms()) if ativo else 'Expirado'
            expira = fmt_local(g['aluguelAte']).replace(' ', ' às ') if g['aluguelAte'] else '—'
        quem = '@' + num_of(snd['jid']) if snd and snd.get('jid') else ''
        return R('🇲🇿 *%s*\n\n💎 Plano Ativo: %s\n⏰ Validade: %s\n📆 Expira: %s\n✅ Status: %s\n\nObrigado por confiar %s!'
                 % (nome_bot, 'SIM' if ativo else 'NÃO', validade, expira, 'Online, rápido e confiável' if wa.conectado else 'A reconectar...', quem),
                 mentions=[snd['jid']] if quem else None)

    # ----- administração do grupo
    if cmd in ('abrir', 'fechar', 'gpa', 'gpf'):
        if not bot_admin:
            return R('⚠️ Preciso de ser *admin* do grupo.')
        abrir = cmd in ('abrir', 'gpa')
        wa.fechar_grupo(jid, not abrir)
        R('🤖 🔑 *Grupo aberto!*' if abrir else '🤖 🔑 *Grupo fechado!*')
        enviar_sticker(jid, 'abrir' if abrir else 'fechar')
        return
    if cmd in ('promover', 'rebaixar'):
        if not bot_admin:
            return R('⚠️ Preciso de ser *admin* do grupo.')
        ts = targets_from(m, lista, arg)
        if not ts:
            return R('Uso: *.%s @membro* (ou número, ou respondendo à mensagem dele)' % cmd)
        alvo = [t for t in ts if t['entry']]
        if not alvo:
            return R('❌ Esse membro não está no grupo.')
        acao = 'promote' if cmd == 'promover' else 'demote'
        ok = 0
        for t in alvo:
            if acao == 'promote' and t['entry']['admin']:
                continue
            if acao == 'demote' and (not t['entry']['admin'] or is_dono(t['phone']) or find_p([t['entry']], wa.me_ids)):
                continue
            try:
                wa.mudar_participantes(jid, t['jid'], acao); ok += 1
            except Exception as e:
                log('Falha ao', acao, e)
            time.sleep(0.5)
        wa.esquecer_meta(jid)
        return R('✅ %d membro(s) %s.' % (ok, 'promovido(s) a admin' if acao == 'promote' else 'rebaixado(s) a membro comum') if ok else 'ℹ️ Nada a alterar (já estava nesse estado, ou não é possível).')
    if cmd == 'ban':
        if not bot_admin:
            return R('⚠️ Preciso de ser *admin* do grupo para remover membros.')
        ts = targets_from(m, lista, arg)
        if not ts:
            return R('Uso: responda à mensagem do membro com *.ban* (ou *.ban @membro* / número)')
        alvo = [t for t in ts if t['entry'] and not t['entry']['admin'] and not is_dono(t['phone'])]
        ign = len(ts) - len(alvo)
        if not alvo:
            return R('❌ Não posso remover: o membro não está no grupo ou é admin.')
        enviar_sticker(jid, 'ban')
        if m.q_id and m.q_participant:
            try:
                wa.apagar(jid, m.q_participant, m.q_id)
            except Exception:
                pass
        ok = remover_users(jid, [t['jid'] for t in alvo])
        quem = (' ' + ' '.join('@' + num_of(t['jid']) for t in alvo)) if ok == len(alvo) else ''
        return R('🚫 Removido(s): *%d*%s%s' % (ok, quem, ('\n⚠️ %d ignorado(s) (admin ou fora do grupo).' % ign) if ign else ''),
                 mentions=[t['jid'] for t in alvo] if quem else None)
    if cmd == 'apagar':
        if not m.q_id:
            return R('Uso: responda à mensagem que quer apagar com *.apagar*')
        do_bot = eh_bot(m.q_participant) if m.q_participant else False
        if not bot_admin and not do_bot:
            return R('⚠️ Preciso de ser *admin* do grupo para apagar mensagens.')
        wa.apagar(jid, m.q_participant or wa.me_ids[0], m.q_id)
        del_msg(m)
        return
    if cmd == 'limpa':
        send(jid, '🧹 *Grupo limpo!*' + '\u200e\n' * 5000 + '✅ Limpeza concluída.', rapido=True)
        return
    if cmd == 'limpar':
        if not bot_admin:
            return R('⚠️ Preciso ser administrador do grupo para apagar mensagens de outros membros.')
        try:
            q = int(args[0])
        except Exception:
            q = 0
        if q < 1 or q > 100:
            return R('📌 *COMANDO DE LIMPEZA*\nUso: *.limpar 66* ou *.limpar 100*\nLimite: 100 mensagens recentes.')
        arr = _recentes.get(jid, [])
        alvo = [x for x in arr if x[0] != m.id][-q:][::-1]
        if not alvo:
            return R('ℹ️ Ainda não tenho mensagens recentes deste grupo em memória. O registo começa quando o bot está ligado.')
        apagadas = 0
        for mid, snd_j in alvo:
            try:
                wa.apagar(jid, snd_j, mid); apagadas += 1
            except Exception:
                pass
        ids_apagados = set(x[0] for x in alvo)
        _recentes[jid] = [x for x in arr if x[0] not in ids_apagados]
        return R('╭━━━━━━━━━━━━━━━━━━━━╮\n   ✦ 🧹 𝗟𝗜𝗠𝗣𝗘𝗭𝗔 𝗗𝗢 𝗚𝗥𝗨𝗣𝗢 ✦\n╰━━━━━━━━━━━━━━━━━━━━╯\n\n✅ Mensagens apagadas: *%d*\n📨 Mensagens solicitadas: *%d*' % (apagadas, q))

    # ----- nano comandos
    if cmd == 'nanoadd':
        mm = re.match(r'^\(([^)]*)\)\s*,?\s*([\s\S]*)$', arg)
        if mm:
            trig, resp = mm.group(1), mm.group(2).strip()
        elif '|' in arg:
            i = arg.index('|'); trig, resp = arg[:i], arg[i + 1:].strip()
        elif ',' in arg:          # o gatilho é tudo desde o começo até à primeira vírgula (pode ter várias palavras)
            i = arg.index(','); trig, resp = arg[:i], arg[i + 1:].strip()
        else:
            trig = args[0] if args else ''; resp = arg[len(trig):].strip()
        resp = re.sub(r'^,\s*', '', resp)
        if resp.startswith('{'):
            resp = re.sub(r'\s*\}$', '', re.sub(r'^\{\s*', '', resp))
        trig = norm_trigger(trig)
        if not resp:
            resp = m.q_text
        if not trig or not resp:
            return R('Uso (escolha a forma que preferir):\n*.nanoadd,tabela,10MB = 50MT*\n*.nanoadd tabela, 10MB = 50MT*\n*.nanoadd preço | Nossa tabela é...*\n*.nanoadd (confirmado*), {Olá @user, aguarde!}*\n(ou responda a uma mensagem com *.nanoadd gatilho*)')
        existia = trig in g['nanos']
        g['nanos'][trig] = resp
        extra = ''
        if not g['nanoativar']:
            g['nanoativar'] = True; extra = '\n🔛 Nano comandos ligados automaticamente neste grupo.'
        save()
        return R('✅ Nano "%s" %s.\nO bot responde quando alguém escrever essa palavra numa mensagem.%s' % (trig, 'atualizado' if existia else 'criado', extra))
    if cmd == 'nanodel':
        trig = norm_trigger(re.sub(r'^\(|\)\s*,?$', '', arg))
        if not trig:
            return R('Uso: *.nanodel gatilho*')
        if trig not in g['nanos']:
            return R('❌ Esse nano comando não existe.')
        del g['nanos'][trig]; save()
        return R('✅ Nano *%s* removido.' % trig)
    if cmd == 'limparnanos':
        n = len(g['nanos']); g['nanos'] = {}; save()
        return R('🧹 %d nano comando(s) removido(s).' % n)
    if cmd == 'nanolista':
        k = list(g['nanos'].keys())
        return R('📚 *Nano comandos (%d):*\n%s' % (len(k), '\n'.join('• ' + x for x in k)) if k else '📭 Não há nano comandos.')

    # ----- palavrões
    if cmd == 'addpalavra':
        w = arg.strip().lower()
        if not w:
            return R('Uso: *.addpalavra palavra*')
        if w not in db['palavroes']:
            db['palavroes'].append(w)
        save()
        return R('✅ Palavra adicionada. Total: %d' % len(db['palavroes']))
    if cmd == 'delpalavra':
        w = arg.strip().lower(); n = len(db['palavroes'])
        db['palavroes'] = [x for x in db['palavroes'] if x != w]; save()
        return R('✅ Palavra removida.' if n != len(db['palavroes']) else '❌ Essa palavra não está na lista.')
    if cmd == 'palavras':
        return R('🤬 *Lista de palavrões (%d):*\n%s' % (len(db['palavroes']), ', '.join(db['palavroes'])))
    return run_fase2(m, X, R)

# ---------------------------------------------------------------- FASE 2: comprovativos, carteira, compras
# (passado do bot em JavaScript botwa-final-39-29 — a mesma lógica, os mesmos cartões)
# Linha final do cartão "NÚMERO REGISTADO" (escrita exatamente como o dono pediu):
ASSINATURA_NUMERO = '🇲🇿 Kurama sem argumento'

NOME_PROIBIDO = set(['nome', 'conta', 'telefone', 'celular', 'destinatario', 'beneficiario', 'receber', 'consultar',
                     'numero', 'mim', 'ti', 'voce', 'si', 'o', 'a', 'saldo', 'agente', 'cliente', 'favor'])

def sem_pais(n):
    return re.sub(r'^258', '', str(n or ''))

def eh_vodacom(n):
    return bool(re.match(r'^8[45]\d{7}$', sem_pais(re.sub(r'\D', '', str(n or '')))))   # só 84 e 85 recebem megas

def r2(n):
    return round(float(n) * 100) / 100

def fmt_mt(n):
    v = r2(n)
    return ('%d' % v if float(v).is_integer() else '%.2f' % v) + ' MT'

def fmt_pacote(mb):
    mb = float(mb)
    if mb >= 1024:
        return ('%g' % round(mb / 1024, 2)) + 'GB'
    return ('%g' % round(mb, 2)) + 'MB'

def fmt_megas(mb):
    mb = float(mb or 0)
    return ('%.2fGB' % (mb / 1024)) if mb >= 1024 else ('%gMB' % round(mb, 2))

def num_mask(k):
    d = re.sub(r'\D', '', str(k or ''))
    if len(d) == 12 and d.startswith('258'):
        return '+258 %s•••••%s' % (d[3:5], d[-2:])
    if len(d) > 6:
        return '+%s•••••%s' % (d[:3], d[-2:])
    return '+' + d

def parse_pacote(t):
    mt = re.match(r'^\s*(\d+(?:[.,]\d+)?)\s*(gb|g|mb|m)\s*$', str(t or ''), re.I)
    if not mt:
        return None
    n = float(mt.group(1).replace(',', '.'))
    mb = n * 1024 if mt.group(2).lower().startswith('g') else n
    return round(mb * 100) / 100 if mb > 0 else None

def parse_compra_args(args):
    a0 = (args[0] if args else '').lower()
    mt = re.match(r'^(\d+(?:[.,]\d+)?)([a-zçãõ]+)$', a0, re.I)
    if mt:
        return {'qtd': float(mt.group(1).replace(',', '.')), 'tipo': norm(mt.group(2)), 'usados': 1}
    a1 = args[1] if len(args) > 1 else ''
    if re.match(r'^[a-zçãõ]+$', a0, re.I) and re.match(r'^\d+(?:[.,]\d+)?$', a1) and len(re.sub(r'\D', '', a1)) < 9:
        return {'qtd': float(a1.replace(',', '.')), 'tipo': norm(a0), 'usados': 2}
    return None

def fmt_qtd(tipo, q):
    if tipo == 'mb':
        return '%.2f GB' % (q / 1024)
    return ('%d' % q if float(q).is_integer() else '%.2f' % q) + ' MT'

def periodo_compras(nome):
    n, now = norm(nome or 'hoje'), agora_ms()
    if n.startswith('ont'):
        k = date_key(now - 86400000)
        return {'titulo': 'ontem', 'ok': lambda x: date_key(x['ts']) == k}
    if n.startswith('sem'):
        return {'titulo': 'últimos 7 dias', 'ok': lambda x: x['ts'] >= now - 7 * 86400000}
    if n.startswith('mes'):
        return {'titulo': 'últimos 30 dias', 'ok': lambda x: x['ts'] >= now - 30 * 86400000}
    if n.startswith('tud') or n.startswith('tot'):
        return {'titulo': 'desde sempre', 'ok': lambda x: True}
    k = date_key(now)
    return {'titulo': 'hoje', 'ok': lambda x: date_key(x['ts']) == k}

# ---------- ler o texto de um comprovativo M-Pesa / eMola
def normalizar_telefones(low):
    def f(mt):
        d = re.sub(r'\D', '', mt.group(1))
        return ' ' + d + ' ' if re.match(r'^8[2-7]\d{7}$', d) else mt.group(0)
    return re.sub(r'(?<![a-z0-9.])(?:\+?258[\s.-]?)?((?:\d[\s.-]?){8}\d)(?![0-9])', f, str(low))

def _num_dec(s):
    s = s.rstrip('.,')
    if re.search(r',\d{2}$', s):
        s = s.replace('.', '').replace(',', '.')
    else:
        s = s.replace(',', '')
    return float(s)

def parse_comprovativo(text):
    t = str(text or '')
    if len(t) < 20:
        return None
    low = normalizar_telefones(norm(t))
    emola_id = re.search(r'\bPP\d{6}\.\d{3,4}\.[A-Za-z0-9]+', t)
    din = (re.search(r'(\d[\d.,]*)\s*(?:mt|mzn|meticais?)\b', t, re.I) or re.search(r'\b(?:mt|mzn)\s*(\d[\d.,]*)', t, re.I)
           or re.search(r'\bvalor\s*[:=-]?\s*(\d[\d.,]*)', t, re.I))
    ref_m = (re.search(r'confirmad[oa]\s+([A-Z0-9]{8,14})\b', t, re.I)
             or re.search(r'\bid\s+da\s+transac\w+\s*[:#-]?\s*([A-Z0-9][A-Z0-9._-]{6,})', t, re.I)
             or re.search(r'\bid(?:\s+da\s+transac\w+)?\s*[:#-]\s*([A-Z0-9][A-Z0-9._-]{6,})', t, re.I)
             or re.search(r'\b(?:chave|referencia|ref)\s*[:#-]?\s*([A-Z0-9][A-Z0-9._-]{6,})', t, re.I))
    forte = re.search(r'(confirmad[oa]|transferiste|transferiu|transferencia|transacao|enviaste|recebeste|mpesa|m-pesa|emola|e-mola)', low)
    fraca = re.search(r'(pagamento|pagou|comprovativo)', low)
    if not din or not (emola_id or forte or (fraca and ref_m)):
        return None
    if not emola_id and not ref_m and len(t) < 60:
        return None
    try:
        valor = _num_dec(din.group(1))
    except Exception:
        valor = None
    saldo = None
    sm = re.search(r'\bsaldo(?:\s+disponivel)?\s*[:=-]?\s*(?:mt\s*)?(\d[\d.,]*)\s*(?:mt|mzn)?\b', t, re.I)
    if sm:
        try:
            z = sm.group(1).rstrip('.,')
            if re.search(r'[,.]\d{2}$', z):
                z = z.replace('.', '').replace(',', '.') if z[-3] == ',' else z.replace(',', '')
            else:
                z = re.sub(r'[.,]', '', z)
            saldo = float(z)
        except Exception:
            saldo = None
    ref = (emola_id.group(0) if emola_id else (ref_m.group(1) if ref_m else '')).rstrip('.,;')

    nums = []
    for mm in re.finditer(r'(?:\+?258)?(8[2-7]\d{7})\b', low):
        if mm.group(1) not in nums:
            nums.append(mm.group(1))
    dm = re.search(r'(?:para|beneficiario|destino|destinatario)\b[^0-9\n]{0,25}?(?:\+?258)?\s*(8[2-7]\d{7})\b', low)
    dest_num = dm.group(1) if dm else None
    receber = next((n for n in nums if n != dest_num), None)
    todos = re.findall(r'(?<![0-9])(8[2-7]\d{7})(?![0-9])', low)
    vezes = lambda n: todos.count(n)
    if not receber and dest_num and vezes(dest_num) >= 2:
        receber = dest_num

    nome = None
    nl = re.search(r"\bnome\s*[:=-]\s*([a-z' ]{3,45}?)(?=\s+(?:aos?|as|em|com|no|na|id|taxa|ref|valor|saldo|conteudo|data)\b|\s*[.,;\n()]|\s*\d|\Z)", low)
    if nl and nl.group(1).strip() not in NOME_PROIBIDO:
        nome = nl.group(1).strip()
    nm = None if nome else re.search(r"(?:para|beneficiario|destinatario|destino|a favor de)\s*:?\s*(?:o\s+|a\s+)?(?:conta\s+|agente\s+|cliente\s+|numero\s+)?(?:\+?258)?\s*(?:8[2-7]\d{7})?\s*[-:,]?\s*([a-z' ]{3,45}?)(?=\s+(?:aos?|as|em|com|no|na|id|ref|valor|saldo|o\s+novo|a\s+\d|\d)\b|\s*[.,;:\n()]|\s*\d|\Z)", low)
    if nm:
        cand = nm.group(1).strip()
        pal = cand.split()
        if len(cand) >= 4 and not all(w in NOME_PROIBIDO for w in pal) and cand not in NOME_PROIBIDO:
            nome = cand
    if not nome:
        up = re.search(r'\b([A-ZÀ-Ý]{3,}(?: [A-ZÀ-Ý]{2,}){1,4})\b', re.sub(r'\bPP\d{6}\.[A-Za-z0-9.]+', '', t))
        if up and not re.search(r'\b(MPESA|M-PESA|EMOLA|E-MOLA|MZN|SALDO|CONFIRMADO|TRANSFERISTE|COMPROVATIVO)\b', up.group(1)):
            nome = up.group(1).lower()
    if not dest_num and nums:
        if nome:
            receber = nums[0]
        else:
            dest_num = nums[0]
            receber = nums[1] if len(nums) > 1 else (nums[0] if vezes(nums[0]) >= 2 else None)

    hora = data = None
    hm = re.search(r'\b(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?', t, re.I)
    if hm:
        H = int(hm.group(1)); ap = (hm.group(4) or '').lower()
        if ap == 'pm' and H < 12: H += 12
        if ap == 'am' and H == 12: H = 0
        if H <= 23 and int(hm.group(2)) <= 59:
            hora = '%02d:%s%s' % (H, hm.group(2), (':' + hm.group(3)) if hm.group(3) else '')
    dd = re.search(r'\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})\b', t)
    if dd:
        y = int(dd.group(3)); y = 2000 + y if y < 100 else y
        data = {'d': int(dd.group(1)), 'm': int(dd.group(2)), 'y': y}
    if emola_id or re.search(r'e-?mola', low):
        tipo = 'E-Mola'
    elif re.search(r'm-?pesa', low) or re.search(r'confirmad[oa]\s+[a-z0-9]{8,14}\b', low):
        tipo = 'M-Pesa'
    else:
        tipo = None
    return {'valor': valor, 'saldo': saldo, 'ref': (ref if emola_id else ref.upper()) if ref else None,
            'destino': ('258' + dest_num) if dest_num else None, 'nome': nome.upper() if nome else None,
            'receber': ('258' + receber) if receber else None, 'hora': hora, 'data': data, 'tipo': tipo}

def recebido_em(info):
    p = local_parts()
    dt = (info or {}).get('data') or {'d': p['d'], 'm': p['m'], 'y': p['y']}
    hora = info['hora'][:5] if info and info.get('hora') else '%s:%s' % (pad(p['H']), pad(p['M']))
    return '%s/%s/%s às %s' % (pad(dt['d']), pad(dt['m']), dt['y'], hora)

def recebido_em_cartao(info):
    p = local_parts()
    dt = (info or {}).get('data') or {'d': p['d'], 'm': p['m'], 'y': p['y']}
    hm = info['hora'][:5].split(':') if info and info.get('hora') else [str(p['H']), pad(p['M'])]
    return '%s/%s/%s às %d:%s' % (pad(dt['d']), pad(dt['m']), dt['y'], int(hm[0]), hm[1])

# ---------- carteira (saldo dos depósitos)
def carteira():
    if not isinstance(db.get('carteira'), dict):
        db['carteira'] = {}
    return db['carteira']

def saldo_cli(grupo, key):
    return r2((carteira().get(grupo) or {}).get(key, 0) or 0)

def mexer_saldo(grupo, key, delta):
    c = carteira(); c.setdefault(grupo, {})
    c[grupo][key] = max(0, r2((c[grupo].get(key, 0) or 0) + delta))
    return c[grupo][key]

def escolher_pacote(g, saldo):
    ok = [p for p in (g.get('precos') or []) if p['valor'] > 0 and p['valor'] <= saldo + 0.001]
    return sorted(ok, key=lambda p: -p['valor'])[0] if ok else None

_CODIGO_REF = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
def ref_curta():
    return ''.join(random.choice(_CODIGO_REF) for _ in range(5))

def numero_pedido():
    p = local_parts()
    return 'PED-%s%s%s-%s%s%s' % (p['y'], pad(p['m']), pad(p['d']), pad(p['H']), pad(p['M']), pad(datetime.now(timezone.utc).second))

def _b36(n):
    d = '0123456789abcdefghijklmnopqrstuvwxyz'; s = ''
    n = int(n)
    while n:
        n, r = divmod(n, 36); s = d[r] + s
    return (s or '0').upper()

_seq_pedido = [0]
def registar_pendente(jid, snd, info, m):
    if not isinstance(db.get('pendentes'), list):
        db['pendentes'] = []
    _seq_pedido[0] += 1
    pd = {'grupo': jid, 'jid': snd['jid'], 'key': snd.get('phone') or num_of(snd['jid']), 'ts': agora_ms(),
          'pedidoId': 'PED' + _b36(agora_ms()) + _b36(_seq_pedido[0] % 1296).rjust(2, '0'),
          'valor': info.get('valor'), 'saldo': info.get('saldo'), 'ref': info.get('ref') or None,
          'receber': sem_pais(info['receber']) if info.get('receber') else None, 'avisos': 0,
          'msgId': getattr(m, 'id', None) or None, 'sugId': None, 'pacoteMb': None}
    db['pendentes'].append(pd)
    if len(db['pendentes']) > 300:
        db['pendentes'].pop(0)
    save()
    return pd

def limpar_pendente(jid, *keys):
    arr = db.get('pendentes')
    if not isinstance(arr, list):
        return None
    for i, p in enumerate(arr):
        if p['grupo'] == jid and p['key'] in keys:
            arr.pop(i); save(); return p
    return None

def remover_pendente(pd):
    arr = db.get('pendentes')
    if pd and isinstance(arr, list) and pd in arr:
        arr.remove(pd); save()

# ---------- cartões
def cartao_comprovativo(c, estado):
    """estado: 'sem' (falta o número) | 'adm' (aguarda o administrador) | 'proc' (a processar)"""
    l = ['╭━━━━━━━━━━━━━━━━━━━━━━⬣', '【 ✅ *COMPROVATIVO RECEBIDO* 】', '╰━━━━━━━━━━━━━━━━━━━━━━◆',
         '🔑 *Chave:* `%s`' % (c.get('ref') or 'não identificado'),
         '🗂️ *Valor:* %.2f MT' % float(c.get('valor') or 0),
         '🔖 *Nome do destinatário:* %s' % (c.get('nomeDest') or '—'),
         '☎️ *Destinatário:* %s' % (sem_pais(c['numDest']) if c.get('numDest') else '—'),
         '👤 *Remitente:* %s' % (c.get('remetente') or '—'),
         '⏰ *Recebido em:* %s' % c.get('quando'), '┃']
    if estado == 'sem':
        l.append('🧿 *Número a receber:* Aguardando envio')
        l.append(c.get('aviso') or '❗ Envie agora o número que vai receber os megas (ex.: 856066967).')
    else:
        l.append('🧿 *Número a receber:* %s' % sem_pais(c.get('receber')))
        l.append('⏳ O pagamento está a ser processado.' if estado == 'proc' else '⏳ Aguarde a aprovação do administrador.')
    l.extend(['╰━━━━━━━━━━━━━━━━━━━━━━⬣', '🙏🏽 Obrigado por enviar o comprovativo'])
    return '\n'.join(l)

def cartao_numero_registado(numero, valor):
    """Resposta quando o cliente envia o número que vai receber os megas (formato pedido pelo dono, sem mudar nada)."""
    return '\n'.join([
        '╭━━━━━━━━━━━━━━━━━━━━━━⬣',
        '【 ✅ *NÚMERO REGISTADO* 】',
        '╰━━◆',
        '',
        '📲 Os megas serão enviados para *%s*' % sem_pais(numero),
        '💰 Valor pago: *%.2f MT*' % float(valor or 0),
        '⏳ Aguarde a aprovação do admin.',
        '   *%s*' % ASSINATURA_NUMERO,
        '╰━━━━━━━━━━━━━━━━━━━━━━⬣'])

_AVISOS_SEG = [
    '👀 @{u} fique atento: ninguém deve pedir o seu PIN nem códigos. Nós nunca pedimos isso.',
    '🔒 @{u}, o seu PIN é só seu! Nunca o partilhe com ninguém, nem com quem diga que é do grupo.',
    '⚠️ @{u}, atenção: nunca envie PIN ou códigos de confirmação a ninguém. Nenhum admin pede isso.',
    '🛡️ @{u}, proteja o seu dinheiro: ninguém do grupo vai pedir o seu PIN, códigos ou dados do cartão.',
    '🚨 @{u}, cuidado com burlas! Se alguém lhe pedir PIN ou código por mensagem ou chamada, não responda.',
    '🙅 @{u}, PIN e códigos são secretos. Nós jamais pedimos esses dados, desconfie de quem pedir.',
    '💡 @{u}, dica de segurança: o PIN do M-Pesa e do e-Mola nunca deve ser dito a ninguém, nem por chamada.',
    '🔐 @{u}, só você deve saber o seu PIN. Quem pedir códigos ou PIN não é de confiança.',
    '👮 @{u}, lembrete: os admins nunca pedem o seu PIN nem códigos recebidos por SMS.',
    '📵 @{u}, não dê o seu PIN nem códigos a ninguém. Se alguém insistir, avise os administradores.',
    '🧾 @{u}, comprovativo recebido! Lembre-se: nunca envie o seu PIN nem códigos a ninguém.',
    '✋ @{u}, pare e pense: se alguém pedir o seu PIN ou um código, é tentativa de burla. Não envie!',
    '📲 @{u}, confira sempre o número antes de pagar e não revele o PIN nem códigos a ninguém.',
    '🙏 @{u}, obrigado por enviar! Cuide-se: nunca dê o seu PIN nem códigos, nem mesmo a conhecidos.']
_baralho = {}
def _tirar_do_baralho(estado, gid, total):
    e = estado.setdefault(gid, {'resto': [], 'ult': -1})
    if not e['resto']:
        e['resto'] = list(range(total)); random.shuffle(e['resto'])
        if len(e['resto']) > 1 and e['resto'][-1] == e['ult']:
            e['resto'][-1], e['resto'][0] = e['resto'][0], e['resto'][-1]
    i = e['resto'].pop(); e['ult'] = i
    if len(estado) > 500:
        estado.pop(next(iter(estado)))
    return i

def aviso_seguranca(gid, jid):
    return _AVISOS_SEG[_tirar_do_baralho(_baralho, gid, len(_AVISOS_SEG))].replace('{u}', num_of(jid))

_POS_MOTIVACAO = [
    ['não tenhas vergonha de começar do zero.', 'Vergonha é ter sonhos grandes e não fazer nada para os realizar.', 'transforma cada oportunidade num passo para o sucesso.'],
    ['cada megabyte é uma porta aberta.', 'Quem aprende, trabalha e se liga ao mundo nunca fica para trás.', 'dá hoje um pequeno passo que o teu futuro vai agradecer.'],
    ['quem começa pequeno chega longe.', 'Ninguém nasceu a saber tudo; todos começaram do zero.', 'faz um pouco todos os dias e não desistas.'],
    ['o teu esforço de hoje é o teu orgulho de amanhã.', 'Os grandes resultados nascem de pequenas decisões repetidas.', 'escolhe o progresso em vez da desculpa.'],
    ['acredita no teu caminho.', 'O sucesso chega para quem continua quando os outros param.', 'trata cada dia como uma nova oportunidade.'],
    ['não esperes pelo momento perfeito.', 'O momento perfeito é o que tu crias ao começar.', 'começa agora, mesmo com pouco.'],
    ['sonhar é o primeiro passo.', 'Agir é o que faz o sonho sair do papel.', 'pega no que tens e faz render.'],
    ['a internet é uma ferramenta.', 'Usa-a para aprender, vender, criar e crescer.', 'investe em ti: é o melhor negócio que existe.']]
_POS_DICAS = [
    'ℹ️ Às vezes @user! Se por algum motivo o grupo não estiver disponível, podes comprar no privado do meu número ou pedir-me o link do grupo.',
    '📌 @user, guarda este grupo: aqui os pedidos são tratados rápido, a qualquer hora do dia.',
    '💡 @user, escreve *.precos* para ver a tabela de pacotes sempre que precisares.',
    '⏰ @user, o atendimento é automático: envia o comprovativo e depois o número Vodacom que vai receber os megas.',
    '🎁 @user, quanto mais compras, mais sobes de nível no grupo. Cada compra conta!',
    '📲 @user, guarda o meu número nos contactos para não perderes o atendimento.',
    '🙌 @user, indica um amigo: o bot atende pedidos 24 horas por dia.',
    '🔒 @user, lembra-te: nunca partilhes o teu PIN nem códigos com ninguém. Nós nunca os pedimos.']
_EXTRAS_POS_COMPRA = [
    '🌟 @u, és um cliente especial para nós! Obrigado por confiares no nosso serviço. 🙏',
    '⚡ @u, megas entregues com rapidez! Quando precisares de mais, é só enviar o comprovativo.',
    '🎉 Boas navegações, @u! Aproveita os teus megas e volta sempre. 📲',
    '🔥 @u, cada compra te leva a um nível mais alto no grupo. Continua assim!',
    '😊 Foi um prazer atender-te, @u! Conta connosco sempre.']
_pos_usado = {}
_extra_ult = [-1]

def mensagem_pos_compra(gid, user_jid):
    i = _tirar_do_baralho(_pos_usado, gid, len(_POS_MOTIVACAO) + len(_POS_DICAS))
    u = '@' + num_of(user_jid)
    if i < len(_POS_MOTIVACAO):
        a, b, c = _POS_MOTIVACAO[i]
        return '💰 %s, %s\n\n%s\n\nO conselho do dia é: %s\n\n🔥 *VAMOS PARA CIMA!*' % (u, a, b, c)
    return _POS_DICAS[i - len(_POS_MOTIVACAO)].replace('@user', u)

def enviar_compra_registada(grupo, o):
    p = local_parts()
    hora, dia = '%s:%s' % (pad(p['H']), pad(p['M'])), '%s/%s/%s' % (pad(p['d']), pad(p['m']), p['y'])
    u = '@' + num_of(o['jid'])
    m1 = ['╭━━━━━━━━━━━━━━━━━━━━━━⬣', '✅ *COMPRA REGISTADA* 🇲🇿', '', '👤 Cliente: %s' % u]
    if o.get('valor') is not None:
        m1.append('💰 Valor pago: *%.2f MT*' % float(o['valor']))
    m1.append('📦 Megas: *%s*' % fmt_megas(o['mb']))
    if o.get('receber'):
        m1.append('📲 Número que recebeu: *%s*' % sem_pais(o['receber']))
    m1.extend(['🕒 Hora: *%s*' % hora, '📅 Dia: *%s*' % dia, '',
               '🛒 Esta é a sua *%dª compra hoje!*' % o['hoje'],
               '📊 Total acumulado por si: *%s*.' % fmt_megas(o['meu']),
               '🏅 Posição no grupo: *%d.º lugar*.' % o['rank'],
               '🏆 O maior comprador do grupo — já comprou *%s*!' % fmt_megas(o['maior']), '',
               'Obrigado pela preferência! 🙏', '╰━━━━━━━━━━━━━━━━━━━━━━⬣'])
    m2 = ['✅ *Concluído Com Sucesso* 🇲🇿', '_╔════════════════════╗_',
          'Obrigado %s! por comprar *%s*!' % (u, fmt_megas(o['mb'])),
          'Essa é a sua *%dª compra hoje!*' % o['hoje'],
          'Você é o comprador nº *%d* do grupo, com um total acumulado de *%s*!' % (o['rank'], fmt_megas(o['meu'])),
          'O maior comprador do grupo acumulou *%s*.' % fmt_megas(o['maior']),
          '_╚════════════════════╝_']
    mm = [o['jid']]
    send(grupo, '\n'.join(m1), mentions=mm, quoted=o.get('quoted'), rapido=True)
    if not auto_ativo(G(grupo)):
        try: enviar_sticker(grupo, 'compra')
        except Exception: pass
    send(grupo, '\n'.join(m2), mentions=mm, rapido=True)
    if config.get('mensagemFinal') is not False and random.random() < 0.6:
        try:
            if o['meu'] < 20 * 1024 and random.random() < 0.55:
                t = '%s! *SABIAS QUE AO ATINGIR 20GB COMPRADOS TENS UM BÓNUS DE 1GB?* 🎊\n\n🎁 Continua a comprar e aproveita o teu bónus!' % u
            else:
                k = random.randrange(len(_EXTRAS_POS_COMPRA))
                while k == _extra_ult[0] and len(_EXTRAS_POS_COMPRA) > 1:
                    k = random.randrange(len(_EXTRAS_POS_COMPRA))
                _extra_ult[0] = k
                t = _EXTRAS_POS_COMPRA[k].replace('@u', u)
            send(grupo, t, mentions=mm, rapido=True)
        except Exception:
            pass
    if config.get('mensagemFinal') is not False:
        try:
            t = mensagem_pos_compra(grupo, o['jid'])
            send(grupo, t if t.startswith('💰') else '💡 *DICA DO DIA*\n\n' + t, mentions=mm, rapido=True)
        except Exception:
            pass

def sem_pacote_texto(g, saldo):
    precos = [p for p in (g.get('precos') or []) if p['valor'] > 0]
    if not precos:
        return 'ℹ️ Este grupo ainda não tem pacotes registados. Um administrador vai confirmar o pedido.'
    mn = min(p['valor'] for p in precos)
    return '⚠️ O saldo de *%s* ainda não chega para nenhum pacote (o mais barato custa *%s*).\n💳 Envie mais *%s* e depois o número Vodacom.' % (fmt_mt(saldo), fmt_mt(mn), fmt_mt(mn - saldo))

def agendar_compra(jid, g, pd):
    """Escolhe o pacote pelo saldo e desconta-o da carteira. (A entrega automática pela app ainda não foi passada:
    por isso nunca há 'job' e um administrador confirma com .ok.)"""
    pc = escolher_pacote(g, saldo_cli(jid, pd['key']))
    if not pc:
        return {'semPacote': True, 'job': None}
    mexer_saldo(jid, pd['key'], -pc['valor'])
    pd['pacoteMb'] = pc['mb']; pd['preco'] = pc['valor']; pd['debitado'] = True
    save()
    return {'job': None}


# =====================================================================
#  ENTREGA AUTOMÁTICA DE MEGAS PELA APK
# =====================================================================
"""Entregas de megas pela APK: fila, licenças, SMS de pagamento e API HTTP.

Regra de ouro: NUNCA enviar megas duas vezes.
 - cada pedido tem um id único (pedido_id) e só gera UM envio;
 - cada referência de pagamento (M-Pesa / e-Mola) só pode ser usada UMA vez;
 - um envio entregue à APK nunca volta à fila sozinho, a não ser que a APK diga com certeza que NÃO enviou;
 - se ninguém responder a tempo, fica 'incerto' (não repete) e o dono é avisado.
"""
import json
import re
import secrets
import threading
import time
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MB_MIN, MB_MAX, LIMITE_DIA = 100, 10240, 10
LEASE_SEG = 600          # tempo que a APK tem para responder antes de ficar 'incerto'
MAX_TENT = 3             # tentativas só quando a APK garante que não enviou nada
FUSO_SEG = 2 * 3600      # Moçambique (UTC+2)
MAX_BODY = 20000


def so_digitos(n):
    d = re.sub(r'\D', '', str(n or ''))
    return d[3:] if d.startswith('258') and len(d) == 12 else d


def num_valido(n):
    """Número Vodacom (84/85) com 9 dígitos."""
    return bool(re.match(r'^8[45]\d{7}$', so_digitos(n)))


class Entregas:
    def __init__(self, getdb, salvar, parse, notificar=None, agora=time.time):
        self._getdb, self._salvar, self._parse = getdb, salvar, parse
        self._notificar = notificar or (lambda tipo, obj: None)
        self.agora = agora
        self.lock = threading.RLock()
        self._pend = []          # notificações a enviar depois de largar o lock

    # ---------- estado
    def st(self):
        d = self._getdb()
        a = d.setdefault('apk', {})
        for k, v in (('licencas', {}), ('pagamentos', {}), ('envios', []), ('seq', 0), ('zero', {}), ('saldo', {})):
            a.setdefault(k, v)
        return a

    def _dia_inicio(self, t=None):
        t = self.agora() if t is None else t
        return int((t + FUSO_SEG) // 86400 * 86400 - FUSO_SEG)

    def _emitir(self, tipo, obj):
        self._pend.append((tipo, json.loads(json.dumps(obj))))

    def _descarregar(self):
        pend, self._pend = self._pend, []
        for tipo, obj in pend:
            threading.Thread(target=self._chamar, args=(tipo, obj), daemon=True).start()

    def _chamar(self, tipo, obj):
        try:
            self._notificar(tipo, obj)
        except Exception as e:                      # nunca deixa uma falha de aviso parar as entregas
            print('[entrega] aviso falhou:', e)

    # ---------- licenças
    def gerar_licenca(self, nome='', dias=30, dono=None, numero=''):
        with self.lock:
            chave = 'APK-' + '-'.join(secrets.token_hex(2).upper() for _ in range(4))
            usados = {v.get('id') for v in self.st()['licencas'].values()}
            lid = 'L' + secrets.token_hex(2).upper()
            while lid in usados:
                lid = 'L' + secrets.token_hex(2).upper()
            self.st()['licencas'][chave] = {
                'id': lid, 'nome': str(nome or '')[:40], 'criada': int(self.agora()), 'expira': int(self.agora() + dias * 86400) if dias else 0,
                'ativa': True, 'dono': dono, 'numero': so_digitos(numero), 'grupos': []}
            self._salvar()
        return chave

    def licenca(self, chave):
        with self.lock:
            for k, v in self.st()['licencas'].items():
                if hmac.compare_digest(k.encode(), str(chave or '').strip().upper().encode()):
                    if not v.get('ativa'):
                        return None
                    if v.get('expira') and self.agora() > v['expira']:
                        return None
                    return k
            return None

    def achar(self, ref):
        """Aceita a chave secreta OU o código público (Lxxxx). Devolve a chave."""
        ref = str(ref or '').strip().upper()
        with self.lock:
            for k, v in self.st()['licencas'].items():
                if ref and ref in (k, v.get('id')):
                    return k
        return None

    def revogar(self, chave):
        chave = self.achar(chave) or ''
        with self.lock:
            l = self.st()['licencas'].get(chave)
            if not l:
                return False
            l['ativa'] = False
            self._salvar()
            return True

    def renovar(self, chave, dias):
        chave = self.achar(chave) or ''
        with self.lock:
            l = self.st()['licencas'].get(chave)
            if not l:
                return None
            base = max(self.agora(), l.get('expira') or 0)
            l['expira'] = int(base + dias * 86400); l['ativa'] = True
            self._salvar()
            return l['expira']

    def ligar_grupo(self, ref, grupo):
        chave = self.achar(ref) or ''
        with self.lock:
            l = self.st()['licencas'].get(chave)
            if not l:
                return False
            for outra in self.st()['licencas'].values():      # um grupo só serve uma licença
                if grupo in outra.get('grupos', []):
                    outra['grupos'].remove(grupo)
            l['grupos'].append(grupo)
            self._salvar()
            return True

    def desligar_grupo(self, grupo):
        with self.lock:
            n = 0
            for l in self.st()['licencas'].values():
                if grupo in l.get('grupos', []):
                    l['grupos'].remove(grupo); n += 1
            self._salvar()
            return n > 0

    def licenca_do_grupo(self, grupo):
        with self.lock:
            for k, v in self.st()['licencas'].items():
                if grupo in v.get('grupos', []) and self.licenca(k):
                    return k
            return None

    # ---------- SMS de pagamento recebido (só "Recebeste"/"Recebeu", nunca os enviados)
    def registar_sms(self, chave, texto, ts=None):
        k = self.licenca(chave)
        if not k:
            return {'ok': False, 'erro': 'licenca'}
        t = str(texto or '')
        if not re.search(r'\brecebe(?:ste|u)\b', t, re.I):
            return {'ok': False, 'erro': 'nao_e_recebido'}
        p = self._parse(t)
        if not p or not p.get('ref') or p.get('valor') is None:
            return {'ok': False, 'erro': 'ilegivel'}
        ref = str(p['ref']).upper()
        with self.lock:
            pags = self.st()['pagamentos']
            if ref in pags:
                return {'ok': True, 'duplicado': True, 'ref': ref}
            pags[ref] = {'ref': ref, 'valor': float(p['valor']), 'canal': p.get('tipo') or '', 'licenca': k,
                         'ts': int(ts or self.agora()), 'usado': None}
            if len(pags) > 3000:                     # guarda só os mais recentes
                for r in sorted(pags, key=lambda x: pags[x]['ts'])[:500]:
                    if pags[r].get('usado'):
                        pags.pop(r, None)
            self._salvar()
            self._emitir('pagamento', pags[ref])
        self._descarregar()
        return {'ok': True, 'duplicado': False, 'ref': ref}

    # ---------- envios
    def _novo_id(self):
        s = self.st(); s['seq'] += 1
        return s['seq']

    def validar(self, mb, numero, chave=None):
        try:
            mb = int(mb)
        except Exception:
            return 'megas_invalidos'
        if mb < MB_MIN:
            return 'minimo_%d' % MB_MIN
        if mb > MB_MAX:
            return 'maximo_%d' % MB_MAX
        if not num_valido(numero):
            return 'numero_nao_vodacom'
        l = self.st()['licencas'].get(chave or '')
        if l and l.get('numero') and so_digitos(numero) == l['numero']:
            return 'numero_igual_ao_chip'
        return None

    def criar_envio(self, chave, pedido_id, mb, numero, ref=None, valor=None, grupo=None, extra=None):
        """Devolve (envio, erro). Idempotente: o mesmo pedido_id nunca cria dois envios."""
        k = self.licenca(chave)
        if not k:
            return None, 'licenca'
        with self.lock:
            s = self.st()
            for e in s['envios']:
                if e['pedido'] == pedido_id:
                    return e, None
            erro = self.validar(mb, numero, k)
            if erro:
                return None, erro
            if ref:
                pag = s['pagamentos'].get(str(ref).upper())
                if not pag or pag['licenca'] != k:
                    return None, 'sem_pagamento'
                if pag.get('usado') and pag['usado'] != pedido_id:
                    return None, 'referencia_ja_usada'
                if valor is not None and abs(pag['valor'] - float(valor)) > 0.009:
                    return None, 'valor_diferente'
                pag['usado'] = pedido_id
            e = {'id': self._novo_id(), 'pedido': pedido_id, 'licenca': k, 'mb': int(mb), 'numero': so_digitos(numero),
                 'ref': str(ref).upper() if ref else None, 'grupo': grupo, 'extra': extra or {}, 'estado': 'fila',
                 'tent': 0, 'criado': int(self.agora()), 'inicio': 0, 'fim': 0, 'motivo': ''}
            s['envios'].append(e)
            if len(s['envios']) > 1500:
                for x in [x for x in s['envios'] if x['estado'] in ('feito', 'falhou')][:300]:
                    s['envios'].remove(x)
            self._salvar()
            return dict(e), None

    def usados_hoje(self, chave):
        with self.lock:
            s = self.st()
            ini, zero = self._dia_inicio(), int(s['zero'].get(chave, 0))
            return len([e for e in s['envios'] if e['licenca'] == chave and e['estado'] in ('feito', 'incerto', 'enviando')
                        and (e['inicio'] or e['criado']) >= ini and (e['inicio'] or e['criado']) > zero])

    def zerar_dia(self, chave):
        """'Reverter o dia': o contador de hoje volta a zero (ex.: o limite da operadora já reiniciou)."""
        with self.lock:
            if chave not in self.st()['licencas']:
                return False
            self.st()['zero'][chave] = int(self.agora()); self._salvar()
            return True

    def _expirar(self):
        s = self.st()
        for e in s['envios']:
            if e['estado'] == 'enviando' and self.agora() - e['inicio'] > LEASE_SEG:
                e['estado'] = 'incerto'; e['fim'] = int(self.agora()); e['motivo'] = 'sem resposta da APK'
                self._emitir('envio', e)

    def proximo(self, chave):
        k = self.licenca(chave)
        if not k:
            return None
        with self.lock:
            self._expirar()
            s = self.st()
            if any(e['licenca'] == k and e['estado'] == 'enviando' for e in s['envios']):
                self._salvar(); r = None                 # um de cada vez
            elif self.usados_hoje(k) >= LIMITE_DIA:
                r = None                                 # limite do dia: espera
            else:
                r = None
                for e in s['envios']:
                    if e['licenca'] == k and e['estado'] == 'fila':
                        e['estado'] = 'enviando'; e['inicio'] = int(self.agora()); e['tent'] += 1
                        r = dict(e); break
            self._salvar()
        self._descarregar()
        return r

    def resultado(self, chave, envio_id, estado, info=None):
        """estado: 'feito' | 'nao_enviou' (certeza de que nada foi enviado) | 'incerto'."""
        k = self.licenca(chave)
        if not k:
            return {'ok': False, 'erro': 'licenca'}
        info = info or {}
        with self.lock:
            e = next((x for x in self.st()['envios'] if x['id'] == envio_id and x['licenca'] == k), None)
            if not e:
                return {'ok': False, 'erro': 'envio_inexistente'}
            if e['estado'] not in ('enviando', 'incerto'):
                return {'ok': True, 'ignorado': True, 'estado': e['estado']}      # já fechado: ignora repetições
            motivo = str(info.get('mensagem') or '')[:200]
            if estado == 'feito':
                e['estado'] = 'feito'; e['fim'] = int(self.agora()); e['motivo'] = motivo
            elif estado == 'nao_enviou' and e['estado'] == 'enviando':
                if e['tent'] < MAX_TENT:
                    e['estado'] = 'fila'; e['motivo'] = motivo                   # repete: nada foi enviado
                    self._salvar()
                    return {'ok': True, 'estado': 'fila'}
                e['estado'] = 'falhou'; e['fim'] = int(self.agora()); e['motivo'] = motivo
            else:
                if e['estado'] == 'incerto':
                    return {'ok': True, 'ignorado': True, 'estado': 'incerto'}
                e['estado'] = 'incerto'; e['fim'] = int(self.agora()); e['motivo'] = motivo
            for c in ('saldoAntes', 'saldoDepois'):
                if info.get(c) is not None:
                    e[c] = info[c]
            self._salvar()
            self._emitir('envio', e)
            r = {'ok': True, 'estado': e['estado']}
        self._descarregar()
        return r

    def confirmar_manual(self, envio_id, feito):
        """O dono confirma à mão um envio 'incerto' (nunca é repetido sozinho)."""
        with self.lock:
            e = next((x for x in self.st()['envios'] if x['id'] == envio_id), None)
            if not e or e['estado'] != 'incerto':
                return None
            e['estado'] = 'feito' if feito else 'falhou'; e['fim'] = int(self.agora()); e['motivo'] = 'confirmado pelo dono'
            self._salvar(); self._emitir('envio', e)
            r = dict(e)
        self._descarregar()
        return r

    def registar_saldo(self, chave, saldo_mb, usados=None):
        k = self.licenca(chave)
        if not k:
            return False
        with self.lock:
            self.st()['saldo'][k] = {'mb': saldo_mb, 'ts': int(self.agora()), 'usadosApk': usados}
            self._salvar()
        return True

    def resumo(self, chave):
        with self.lock:
            s = self.st()
            sd = s['saldo'].get(chave) or {}
            return {'saldoMb': sd.get('mb'), 'saldoTs': sd.get('ts'), 'usadosHoje': self.usados_hoje(chave), 'limite': LIMITE_DIA,
                    'fila': len([e for e in s['envios'] if e['licenca'] == chave and e['estado'] == 'fila']),
                    'incertos': len([e for e in s['envios'] if e['licenca'] == chave and e['estado'] == 'incerto'])}

    # ---------- API HTTP para a APK
    def iniciar_api(self, porta, host='0.0.0.0'):
        ent = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _enviar(self, cod, obj):
                b = json.dumps(obj).encode('utf-8')
                self.send_response(cod)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _corpo(self):
                n = int(self.headers.get('Content-Length') or 0)
                if n > MAX_BODY:
                    return None
                try:
                    return json.loads(self.rfile.read(n).decode('utf-8') or '{}')
                except Exception:
                    return None

            def _tratar(self, metodo):
                try:
                    rota = self.path.split('?')[0].rstrip('/')
                    if rota == '/api/ping':
                        return self._enviar(200, {'ok': True})
                    chave = self.headers.get('X-Chave', '')
                    if not ent.licenca(chave):
                        return self._enviar(401, {'ok': False, 'erro': 'chave_invalida'})
                    k = ent.licenca(chave)
                    if metodo == 'GET' and rota == '/api/proximo':
                        e = ent.proximo(k)
                        return self._enviar(200, {'ok': True, 'envio': ({'id': e['id'], 'mb': e['mb'], 'numero': e['numero']} if e else None),
                                                  'resumo': ent.resumo(k)})
                    if metodo == 'GET' and rota == '/api/resumo':
                        return self._enviar(200, {'ok': True, 'resumo': ent.resumo(k)})
                    d = self._corpo()
                    if d is None:
                        return self._enviar(400, {'ok': False, 'erro': 'corpo_invalido'})
                    if rota == '/api/sms':
                        return self._enviar(200, ent.registar_sms(k, d.get('texto'), d.get('ts')))
                    if rota == '/api/resultado':
                        return self._enviar(200, ent.resultado(k, int(d.get('id') or 0), str(d.get('estado') or ''), d))
                    if rota == '/api/saldo':
                        return self._enviar(200, {'ok': ent.registar_saldo(k, d.get('mb'), d.get('usados'))})
                    if rota == '/api/reverter':
                        return self._enviar(200, {'ok': ent.zerar_dia(k)})
                    return self._enviar(404, {'ok': False, 'erro': 'rota'})
                except Exception as ex:
                    print('[entrega] erro na API:', ex)
                    try:
                        self._enviar(500, {'ok': False, 'erro': 'interno'})
                    except Exception:
                        pass

            def do_GET(self):
                self._tratar('GET')

            def do_POST(self):
                self._tratar('POST')

        try:
            srv = ThreadingHTTPServer((host, int(porta)), H)
        except OSError as e:
            print('[entrega] API não arrancou na porta %s: %s' % (porta, e))
            return None
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv


ENT = None
APK_CMDS = ['enviar', 'gerarsessao', 'licencas', 'revogar', 'renovarsessao', 'apk', 'reverterdia', 'saldoapk', 'confirmarenvio']

def apk_iniciar():
    """Só no bot principal (as sessões de outros números não têm a APK)."""
    global ENT
    if SESSAO_NUM:
        return
    ENT = Entregas(lambda: db, save, parse_comprovativo, apk_notificar)
    porta = int(os.environ.get('PORT') or config.get('portaApi') or 5000)
    if ENT.iniciar_api(porta):
        log('📲 API da APK a ouvir na porta %d' % porta)

def apk_avisar_donos(texto):
    for d in (config.get('donos') or []):
        try:
            send(d + '@s.whatsapp.net', texto, rapido=True)
        except Exception as ex:
            log('Aviso ao dono %s falhou: %s' % (d, ex))

def apk_pedir(jid, pd, lic):
    """Cria o envio SÓ se existir o SMS desse pagamento (mesma referência e mesmo valor)."""
    if not pd.get('ref') or pd.get('valor') is None or not pd.get('pacoteMb') or not pd.get('receber'):
        return None, 'sem_pagamento'
    return ENT.criar_envio(lic, pd['pedidoId'], pd['pacoteMb'], pd['receber'], ref=pd['ref'], valor=pd['valor'], grupo=jid,
                           extra={'pedidoId': pd['pedidoId'], 'key': pd['key'], 'jid': pd.get('jidCli') or pd.get('jid') or (pd['key'] + '@s.whatsapp.net'),
                                  'valor': pd.get('valor')})

def apk_cartao_recebido(pd):
    return '\n'.join(['✅ *Pedido Recebido!*', '', '💰 Referência: %s' % pd.get('ref'), '📊 Megas: %d' % int(pd['pacoteMb']),
                      '📱 Número: %s' % pd['receber'], '', '_⏳Processando... Aguarde enquanto o Sistema executa a transferência_'])

_APK_ERROS = {
    'minimo_100': 'O pacote é menor que o mínimo da operadora (100 MB). Fale com um administrador.',
    'maximo_10240': 'O pacote é maior que o máximo da operadora (10240 MB). Fale com um administrador.',
    'numero_nao_vodacom': 'Esse número não é Vodacom (84 ou 85). Envie outro número.',
    'numero_igual_ao_chip': 'Esse número não pode receber deste chip. Envie outro número.',
    'licenca': 'O serviço de entrega automática está indisponível. Fale com um administrador.',
}

def apk_recusar(jid, pd, erro):
    key = pd['key']
    mencao = [pd['jidCli']] if pd.get('jidCli') else None
    if erro in ('referencia_ja_usada', 'valor_diferente'):
        mexer_saldo(jid, key, (pd.get('preco') or 0) - (pd.get('valor') or 0))          # desfaz o depósito (não confere com o SMS)
        remover_pendente(pd)
        if pd.get('ref') in db.get('comprovativos', {}):
            db['comprovativos'][pd['ref']]['recusado'] = True
        txt = ('❌ Este comprovativo já foi usado. Cada pagamento só vale uma vez.' if erro == 'referencia_ja_usada'
               else '❌ O valor deste comprovativo não confere com o pagamento recebido. Fale com um administrador.')
    else:
        mexer_saldo(jid, key, pd.get('preco') or 0)                                       # devolve o pacote ao saldo
        pd['debitado'] = False; pd.pop('pacoteMb', None); pd.pop('receber', None); pd.pop('apkEspera', None)
        txt = '⚠️ ' + _APK_ERROS.get(erro, 'Não foi possível preparar o envio. Fale com um administrador.')
    save()
    send(jid, txt, mentions=mencao, rapido=True)

def apk_tratar_pedido(m, jid, g, pd, snd, lic):
    """Chamado quando o cliente já mandou o comprovativo E o número. True = tratado."""
    pd['jidCli'] = snd['jid']
    e, erro = apk_pedir(jid, pd, lic)
    if e:
        pd['apkEnviado'] = True; save()
        send(jid, apk_cartao_recebido(pd), mentions=[snd['jid']], quoted=m)
    elif erro == 'sem_pagamento':
        pd['apkEspera'] = True; save()
        send(jid, '⏳ Ainda não recebi a confirmação deste pagamento. Assim que chegar, os megas seguem automaticamente.\n'
                  'Se demorar mais de 5 minutos, fale com um administrador.', mentions=[snd['jid']], quoted=m)
    else:
        apk_recusar(jid, pd, erro)
    return True

def apk_concluir(e):
    ex = e.get('extra') or {}
    if ex.get('manual'):
        send(ex['chat'], '\n'.join(['✅ *Transferência Concluída*', '', '📱 *Número:* %s' % e['numero'], '📊 *Megas:* %d MB' % e['mb'],
                                    '⏰ *Data/Hora:* %s' % _quando_auto(), '🖥️ *Dispositivo:* %d' % e['id'], '',
                                    '_Transferência Processada Automaticamente Pelo Sistema_']), rapido=True)
        return
    a = {'id': e['id'], 'pedidoId': ex.get('pedidoId'), 'grupo': e['grupo'], 'jid': ex.get('jid'), 'key': ex.get('key'), 'ref': e.get('ref') or '—',
         'valor': ex.get('valor'), 'mb': e['mb'], 'receber': e['numero'], 'aprov': 'apk', 'dmId': '', 'criado': agora_ms(), 'estado': 'aguarda'}
    auto_aprovar(a)

def apk_falhou(e):
    ex = e.get('extra') or {}
    if ex.get('manual'):
        send(ex['chat'], '❌ Não consegui enviar %d MB para %s. %s' % (e['mb'], e['numero'], e.get('motivo') or ''), rapido=True)
        return
    pend = next((p for p in (db.get('pendentes') or []) if p.get('pedidoId') == ex.get('pedidoId')), None)
    if pend and pend.get('debitado'):
        mexer_saldo(e['grupo'], ex.get('key'), pend.get('preco') or 0); pend['debitado'] = False; save()      # o valor fica como saldo
    send(e['grupo'], '⚠️ Não foi possível enviar os megas agora. O seu valor ficou guardado como saldo neste grupo. Fale com um administrador.',
         mentions=[ex['jid']] if ex.get('jid') else None, rapido=True)
    apk_avisar_donos('❌ Envio nº %d FALHOU (%d MB para %s). Motivo: %s' % (e['id'], e['mb'], e['numero'], e.get('motivo') or '—'))

def apk_incerto(e):
    ex = e.get('extra') or {}
    apk_avisar_donos('⚠️ Envio nº %d INCERTO (%d MB para %s). Veja no telemóvel da APK se os megas saíram, e responda:\n'
                     '*.confirmarenvio %d sim* (saíram)  ou  *.confirmarenvio %d nao* (não saíram).\nNão repeti o envio, para não mandar duas vezes.'
                     % (e['id'], e['mb'], e['numero'], e['id'], e['id']))
    send(e.get('grupo') or ex.get('chat'), '⏳ Estou a confirmar a transferência. Aguarde um instante, um administrador já foi avisado.', rapido=True)

def apk_notificar(tipo, obj):
    if tipo == 'envio':
        est = obj.get('estado')
        if est == 'feito':
            apk_concluir(obj)
        elif est == 'falhou':
            apk_falhou(obj)
        elif est == 'incerto':
            apk_incerto(obj)
    elif tipo == 'pagamento':           # chegou um SMS: vê se há um cliente à espera desta referência
        for pd in list(db.get('pendentes') or []):
            if not (pd.get('apkEspera') and not pd.get('apkEnviado') and str(pd.get('ref') or '').upper() == obj['ref']):
                continue
            lic = ENT.licenca_do_grupo(pd['grupo'])
            if lic != obj['licenca']:
                continue
            e, erro = apk_pedir(pd['grupo'], pd, lic)
            if e:
                pd['apkEnviado'] = True; save()
                send(pd['grupo'], apk_cartao_recebido(pd), mentions=[pd['jidCli']] if pd.get('jidCli') else None, rapido=True)
            else:
                apk_recusar(pd['grupo'], pd, erro)

def _apk_parse_enviar(args):
    num = mb = None
    for t in args:
        if re.match(r'^(?:\+?258)?8[2-7]\d{7}$', t):
            num = so_digitos(t)
            continue
        mm = re.match(r'^(\d+(?:[.,]\d+)?)\s*(gb|g|mb|m)?$', t, re.I)
        if mm:
            v = float(mm.group(1).replace(',', '.'))
            mb = int(round(v * 1024)) if (mm.group(2) or '').lower() in ('gb', 'g') else int(round(v))
    return mb, num

def _apk_lic_do_contexto(jid, is_group, dono, arg_chave=None):
    if arg_chave:
        return ENT.achar(arg_chave)
    if is_group:
        return ENT.licenca_do_grupo(jid)
    if dono:
        ativas = [k for k in ENT.st()['licencas'] if ENT.licenca(k)]
        return ativas[0] if len(ativas) == 1 else None
    return None

def apk_comando(m, X, R, cmd, arg, args, dono):
    jid, is_group, is_adm = X['jid'], X['isGroup'], bool(X.get('isAdm'))
    if ENT is None:
        return R('ℹ️ A entrega automática só funciona no número principal do bot.')
    if cmd == 'gerarsessao':
        if not dono:
            return R('⛔ Só o dono do bot pode gerar chaves.')
        if is_group:
            return R('🔒 Use este comando no *privado* comigo: a chave é secreta e não deve aparecer em grupos.')
        dias = next((int(a) for a in reversed(args) if a.isdigit()), 30)
        nome = ' '.join(a for a in args if not a.isdigit()) or 'cliente'
        k = ENT.gerar_licenca(nome, dias)
        lid = ENT.st()['licencas'][k]['id']
        return R('🔑 *Chave criada* (%s, %d dias)\n\n*Chave secreta* (para a APK):\n%s\n\n*Código do grupo* (para usar no grupo do cliente):\n%s\n\n'
                 '• Entregue só a chave ao cliente.\n• No grupo do cliente escreva: *.apk %s*' % (nome, dias, k, lid, lid))
    if cmd == 'licencas':
        if not dono or is_group:
            return R('⛔ Só o dono, no privado.')
        ls = ENT.st()['licencas']
        if not ls:
            return R('Ainda não há chaves. Use *.gerarsessao Nome 30*')
        out = []
        for k, v in ls.items():
            r = ENT.resumo(k)
            exp = time.strftime('%d/%m/%Y', time.gmtime((v.get('expira') or 0) + 7200)) if v.get('expira') else 'sem fim'
            est = '🟢' if ENT.licenca(k) else '🔴'
            sd = ('%s MB' % r['saldoMb']) if r.get('saldoMb') is not None else '—'
            out.append('%s *%s* (%s)\n   Chave: %s\n   Expira: %s • Grupos: %d\n   Saldo APK: %s • Hoje: %d/%d • Fila: %d • Incertos: %d'
                       % (est, v.get('nome') or '—', v.get('id'), k, exp, len(v.get('grupos', [])), sd, r['usadosHoje'], r['limite'], r['fila'], r['incertos']))
        return R('🔑 *CHAVES DA APK*\n\n' + '\n\n'.join(out))
    if cmd == 'revogar':
        if not dono:
            return R('⛔ Só o dono.')
        return R('✅ Chave revogada.' if ENT.revogar(arg.strip()) else '❌ Não encontrei essa chave ou código.')
    if cmd == 'renovarsessao':
        if not dono:
            return R('⛔ Só o dono.')
        if len(args) < 2 or not args[-1].isdigit():
            return R('Use: *.renovarsessao <chave ou código> <dias>*')
        ex = ENT.renovar(args[0], int(args[-1]))
        return R('✅ Renovada por mais %s dias.' % args[-1] if ex else '❌ Não encontrei essa chave ou código.')
    if cmd == 'apk':
        if not is_group:
            return R('ℹ️ Use *.apk <código>* dentro do grupo do cliente.')
        if not dono:
            return R('⛔ Só o dono do bot pode ligar um grupo à APK.')
        if not arg:
            k = ENT.licenca_do_grupo(jid)
            return R('📲 Este grupo está ligado à APK *%s*.\nPara desligar: *.apk off*' % ENT.st()['licencas'][k].get('id') if k
                     else 'ℹ️ Este grupo ainda não tem APK. Use *.apk <código>*')
        if arg.strip().lower() in ('off', 'desligar'):
            return R('✅ Grupo desligado da APK.' if ENT.desligar_grupo(jid) else 'ℹ️ Este grupo não estava ligado.')
        k = ENT.achar(arg.strip())
        if not k or not ENT.licenca(k) or arg.strip().upper() == k:
            return R('❌ Código inválido. Use o *código do grupo* (começa por L), nunca a chave secreta.')
        ENT.ligar_grupo(arg.strip(), jid)
        return R('✅ Grupo ligado à APK *%s*. Os pedidos pagos deste grupo passam a ser enviados automaticamente.' % ENT.st()['licencas'][k].get('id'))
    lic = _apk_lic_do_contexto(jid, is_group, dono, args[0] if (cmd in ('reverterdia', 'saldoapk') and args and not is_group) else None)
    if cmd == 'enviar':
        if not (dono or (is_group and is_adm)):
            return R('⛔ Só administradores podem usar *.enviar*.')
        if not lic:
            return R('ℹ️ Este grupo não está ligado a uma APK. O dono usa *.apk <código>*.')
        mb, num = _apk_parse_enviar(args)
        if not mb or not num:
            return R('Use: *.enviar 1024 849999999*  (megas e número, ou *1gb*)')
        e, erro = ENT.criar_envio(lic, 'M' + secrets.token_hex(6), mb, num, grupo=jid, extra={'manual': True, 'chat': jid, 'por': (X['snd'] or {}).get('phone')})
        if erro:
            return R('❌ ' + _APK_ERROS.get(erro, 'Não foi possível: %s' % erro))
        return R('📲 *Pedido na fila*\n\n📊 Megas: %d MB\n📱 Número: %s\n\n_Aguarde a confirmação._' % (mb, num))
    if cmd in ('reverterdia', 'saldoapk'):
        if not (dono or (is_group and is_adm)):
            return R('⛔ Só administradores.')
        if not lic:
            return R('ℹ️ Não encontrei a APK. No grupo use o grupo ligado; no privado, o dono pode usar *.%s <código>*.' % cmd)
        if cmd == 'reverterdia':
            if not dono:
                return R('⛔ Só o dono do bot pode reverter o dia.')
            ENT.zerar_dia(lic)
            return R('✅ O contador de hoje voltou a *0/%d*.' % LIMITE_DIA)
        r = ENT.resumo(lic)
        return R('📲 *APK*\n\n📊 Saldo: %s\n🔢 Enviados hoje: %d/%d\n⏳ Na fila: %d\n⚠️ Incertos: %d'
                 % (('%s MB' % r['saldoMb']) if r.get('saldoMb') is not None else 'ainda não lido', r['usadosHoje'], r['limite'], r['fila'], r['incertos']))
    if cmd == 'confirmarenvio':
        if not dono:
            return R('⛔ Só o dono.')
        if len(args) < 2 or not args[0].isdigit() or args[1].lower() not in ('sim', 'nao', 'não'):
            return R('Use: *.confirmarenvio <nº> sim*  ou  *.confirmarenvio <nº> nao*')
        r = ENT.confirmar_manual(int(args[0]), args[1].lower() == 'sim')
        return R('✅ Envio nº %s marcado como *%s*.' % (args[0], r['estado']) if r else '❌ Esse envio não está incerto (ou não existe).')


KNOWN.update(APK_CMDS); PORTADOS.update(APK_CMDS); GLOBAL_OK.update(APK_CMDS)

# ---------- modo .auto: o pedido vai para um número que aprova (A) ou recusa (F)
_lock_auto = threading.Lock()

def auto_ativo(g):
    a = (g or {}).get('auto')
    return bool(a and a.get('ativo') and a.get('numero'))

def autos():
    if not isinstance(db.get('autoPedidos'), list):
        db['autoPedidos'] = []
    return db['autoPedidos']

def _id_envio(r):
    try:
        i = getattr(getattr(r, 'ID', None), 'real', None) or getattr(r, 'ID', None)
        return i if isinstance(i, str) else ''
    except Exception:
        return ''

def ordinal(n):
    return '%dº' % n

def fmt_gb(mb):
    return '%.1f GB' % (float(mb) / 1024.0)

def _quando_auto():
    p = local_parts()
    return '%s-%s-%s às %s:%s' % (pad(p['d']), pad(p['m']), p['y'], pad(p['H']), pad(p['M']))

def auto_iniciar(jid, g, pd, m, snd):
    """Pedido recebido: cartão no grupo + mensagem ao número que aprova. False = não deu (segue o modo normal)."""
    mb, receber = pd.get('pacoteMb'), pd.get('receber')
    if not (mb and receber):
        return False
    with _lock_auto:
        if any(a['pedidoId'] == pd.get('pedidoId') and a['estado'] == 'aguarda' for a in autos()):
            return True
        db['autoSeq'] = int(db.get('autoSeq') or 0) + 1
        a = {'id': db['autoSeq'], 'pedidoId': pd.get('pedidoId'), 'grupo': jid, 'jid': snd['jid'], 'key': pd['key'],
             'ref': pd.get('ref') or pd.get('refCurta') or '—', 'valor': pd.get('valor'), 'mb': mb, 'receber': sem_pais(receber),
             'aprov': g['auto']['numero'], 'dmId': '', 'criado': agora_ms(), 'estado': 'aguarda'}
    try:
        nome_grupo = (wa.meta(jid) or {}).get('subject') or 'grupo'
    except Exception:
        nome_grupo = 'grupo'
    dm = '\n'.join(['🔔 *Novo pedido para aprovar* (nº %d)' % a['id'], '',
                    '👥 Grupo: %s' % nome_grupo,
                    '👤 Cliente: +%s%s' % (pd['key'], (' (%s)' % m.push_name) if getattr(m, 'push_name', '') else ''),
                    '💰 Referência: %s' % a['ref'],
                    '💵 Valor: %.2f MT' % float(a['valor'] or 0),
                    '📊 Megas: %d' % int(mb),
                    '📱 Número: %s' % a['receber'], '',
                    'Responda a esta mensagem com:',
                    '✅ *A* ou *aprovar* → aprova e regista a compra',
                    '❌ *F* ou *falso* → recusa o pedido',
                    '_(com vários pedidos: *A %d* ou *F %d*)_' % (a['id'], a['id'])])
    try:
        r = send(a['aprov'] + '@s.whatsapp.net', dm)
        a['dmId'] = _id_envio(r)
    except Exception as e:
        log('Pedido não enviado ao número de aprovação %s: %s' % (a['aprov'], e))
        return False
    autos().append(a)
    if len(autos()) > 300:
        autos().pop(0)
    save()
    send(jid, '\n'.join(['✅ *Pedido Recebido!*', '', '💰 Referência: %s' % a['ref'], '📊 Megas: %d' % int(mb), '📱 Número: %s' % a['receber'], '',
                         '_⏳Processando... Aguarde enquanto o Sistema executa a transferência_']), quoted=m)
    return True

def auto_aprovar(a):
    with _lock_auto:
        if a['estado'] != 'aguarda':
            return False
        a['estado'] = 'aprovado'
    jid, key, mb = a['grupo'], a['key'], a['mb']
    g = G(jid)
    pend = next((p for p in (db.get('pendentes') or []) if p.get('pedidoId') == a['pedidoId']), None)
    if pend:
        remover_pendente(pend)
    agora = agora_ms()
    rec = {'grupo': jid, 'tipo': 'mb', 'qtd': mb, 'key': key, 'phone': key, 'ts': agora, 'por': a['aprov']}
    if a.get('valor'):
        rec['valor'] = a['valor']
    db['compras'].append(rec)
    todas = [x for x in db['compras'] if x['grupo'] == jid and x['tipo'] == 'mb']
    periodo = [x for x in todas if x['ts'] >= (g.get('comprasDesde') or 0)]
    tot = {}
    for x in periodo:
        tot[x['key']] = tot.get(x['key'], 0) + x['qtd']
    meu = tot.get(key, 0)
    rank = 1 + len([v for v in tot.values() if v > meu + 1e-9])
    lider = max([0] + list(tot.values()))
    sempre = sum(x['qtd'] for x in todas if x['key'] == key)
    hoje = [x for x in todas if date_key(x['ts']) == date_key(agora)]
    n_hoje = len([x for x in hoje if x['key'] == key])
    tot_hoje = sum(x['qtd'] for x in hoje if x['key'] == key)
    dia = {}
    for x in hoje:
        dia[x['key']] = dia.get(x['key'], 0) + x['qtd']
    pos_dia = 1 + len([v for v in dia.values() if v > dia[key] + 1e-9])
    a['estado'] = 'aprovado'; a['fim'] = agora
    save()
    u = '@' + num_of(a['jid'])
    texto_a = '\n'.join(['✅ *Transação Concluída Com Sucesso*', '', '📱 *Número:* %s' % a['receber'], '📊 *Megas:* %d MB' % int(mb),
                         '🔖 *Referência:* %s' % a['ref'], '⏰ *Data/Hora:* %s' % _quando_auto(), '🖥️ *Dispositivo:* %d' % a['id'], '',
                         '_Transferencia Processada Automaticamente Pelo Sistema_'])
    linha = 'Você está fazendo a sua %dª compra do dia!' % n_hoje
    fecho = ('🏆 Você é o *líder* do ranking com %s! Continue assim para manter a liderança.' % fmt_gb(meu) if rank == 1 else
             'Você está em %s lugar! Continue comprando para subir e desbloquear bônus especiais. O líder já acumulou %s! 🏆' % (ordinal(rank), fmt_gb(lider)))
    texto_b = '\n'.join(['✅ Obrigado, %s!, %s' % (u, linha), '', '💰 Compra: %s' % fmt_gb(mb), '📊 Total Hoje: %s' % fmt_gb(tot_hoje),
                         '📊 Total Sempre: %s' % fmt_gb(sempre), '🏅 Posição Dia: %s lugar (de %d)' % (ordinal(pos_dia), len(dia)), '', fecho])
    send(jid, texto_a, rapido=True)
    send(jid, texto_b, mentions=[a['jid']], rapido=True)
    return True

def auto_recusar(a):
    with _lock_auto:
        if a['estado'] != 'aguarda':
            return False
        a['estado'] = 'recusado'
    jid, key = a['grupo'], a['key']
    pend = next((p for p in (db.get('pendentes') or []) if p.get('pedidoId') == a['pedidoId']), None)
    if pend:
        mexer_saldo(jid, key, (pend.get('preco') or 0) - (a.get('valor') or 0))    # desfaz o depósito (o comprovativo era falso)
        remover_pendente(pend)
    if a['ref'] in db.get('comprovativos', {}):
        db['comprovativos'][a['ref']]['recusado'] = True
    a['fim'] = agora_ms()
    save()
    send(jid, '\n'.join(['❌ *Pedido Recusado*', '', '💰 Referência: %s' % a['ref'], '📊 Megas: %d' % int(a['mb']), '📱 Número: %s' % a['receber'], '',
                         'O administrador não aprovou este pedido. Fale com um administrador do grupo.']), mentions=[a['jid']], rapido=True)
    return True

_RE_AUTO = re.compile(r'^\s*(a|aprovar|aprovado|aprova|f|falso|falsa|recusar|recusado|recusa)\s*(?:#|n[ºo.]?\s*)?(\d+)?\s*[.!]*\s*$', re.I)

def auto_responder(m, phone, text):
    """Resposta do número que aprova (no privado). True se era para este tratamento."""
    mt = _RE_AUTO.match(text or '')
    if not mt:
        return False
    pend = [a for a in autos() if a['estado'] == 'aguarda']
    if not pend:
        return False
    aprovar = mt.group(1).lower() in ('a', 'aprovar', 'aprovado', 'aprova')
    num = int(mt.group(2)) if mt.group(2) else None
    alvo = None
    if m.q_id:
        alvo = next((a for a in pend if a.get('dmId') and a['dmId'] == m.q_id), None)
    mine = [a for a in pend if phone and a['aprov'] == phone]
    if alvo is None:
        if not mine:
            return False
        if num:
            alvo = next((a for a in mine if a['id'] == num), None)
            if alvo is None:
                send(m.chat, '⚠️ Não encontrei o pedido nº %d à espera.' % num, quoted=m)
                return True
        elif len(mine) == 1:
            alvo = mine[0]
        else:
            send(m.chat, '⚠️ Há *%d* pedidos à espera: %s.\nResponda citando o pedido, ou escreva *A <nº>* / *F <nº>*.' % (len(mine), ', '.join('nº %d' % a['id'] for a in mine)), quoted=m)
            return True
    ok = auto_aprovar(alvo) if aprovar else auto_recusar(alvo)
    if ok:
        send(m.chat, ('✅ Pedido nº %d aprovado e registado.' if aprovar else '❌ Pedido nº %d recusado.') % alvo['id'], quoted=m)
    else:
        send(m.chat, 'ℹ️ O pedido nº %d já foi tratado.' % alvo['id'], quoted=m)
    return True

# ---------- chega um comprovativo
def detectar_comprovativo(m, X):
    jid, g, snd, text = X['jid'], X['g'], X['snd'], X['text']
    info = parse_comprovativo(text)
    if not info:
        return False
    probs = []
    repetido = False
    key = snd.get('phone') or num_of(snd['jid'])
    if info.get('ref'):
        antigo = db['comprovativos'].get(info['ref'])
        if antigo:
            repetido = True
            probs.append('Esta referência *%s* já foi enviada antes (%s). Pode ser comprovativo repetido!' % (info['ref'], fmt_local(antigo['ts'])))
        else:
            db['comprovativos'][info['ref']] = {'grupo': jid, 'key': key, 'ts': agora_ms(), 'valor': info.get('valor')}; save()
    else:
        probs.append('Não encontrei o ID da transação no texto.')
    dest = None
    if g['destinos']:
        if not info.get('destino') and not info.get('nome'):
            probs.append('Não encontrei o destino do pagamento.')
        elif info.get('destino'):
            dest = next((d for d in g['destinos'] if d['numero'] == info['destino']), None)
            if not dest:
                probs.append('O número *+%s* não é de nenhum beneficiário deste grupo.' % info['destino'])
            elif info.get('nome'):
                a = [x for x in norm(dest['nome']).split() if len(x) > 2]
                b = [x for x in norm(info['nome']).split() if len(x) > 2]
                if a and b and not any(x in b for x in a):
                    probs.append('O nome (%s) é diferente do beneficiário registado (%s).' % (info['nome'], dest['nome']))
        else:
            b = [x for x in norm(info['nome']).split() if len(x) > 2]
            dest = next((d for d in g['destinos'] if any(x in b for x in [y for y in norm(d['nome']).split() if len(y) > 2])), None)
            if not dest:
                probs.append('O destinatário *%s* não é de nenhum beneficiário deste grupo.' % info['nome'])
    nome_dest = info.get('nome') or (dest['nome'].upper() if dest else None)
    num_dest = info.get('destino') or (dest['numero'] if dest else None)
    if repetido:
        return True   # comprovativo repetido: o bot não responde, não credita e não cria outro pedido
    if probs:
        linhas = ['⚠️ *Comprovativo com problemas*', '', '@%s, recebi o seu comprovativo, mas há algo a verificar:' % num_of(snd['jid']), '']
        linhas.append('🔑 Chave: `%s`' % (info.get('ref') or 'não identificado'))
        if info.get('valor') is not None:
            linhas.append('💰 Valor: *%.2f MT*' % info['valor'])
        if nome_dest:
            linhas.append('👤 Destino: %s' % nome_dest)
        if num_dest:
            linhas.append('📱 Conta: %s' % ('258' + sem_pais(num_dest)))
        linhas.extend(['🕒 %s' % recebido_em(info), ''] + ['⚠️ ' + x for x in probs] + ['👮 Um administrador vai verificar o pagamento antes de confirmar.'])
        if not g['destinos']:
            linhas.extend(['', 'ℹ️ Este grupo ainda não tem destinos registados. Admins: registem com *.mpesa 841234567 Nome* ou *.emola 861234567 Nome*.'])
        if info.get('receber'):
            linhas.extend(['', '🧿 *Número a receber:* %s' % sem_pais(info['receber'])])
        texto = '\n'.join(linhas)
        pp = registar_pendente(jid, snd, info, m); pp['problemas'] = True; save()   # fica registado para os admins
    else:
        # o pagamento entra como depósito na carteira do cliente; com o número Vodacom vira uma compra
        db['pendentes'] = [p for p in (db.get('pendentes') or []) if not (p['grupo'] == jid and p['key'] == key and not p.get('debitado'))]
        valor = info['valor'] if info.get('valor') and info['valor'] > 0 else 0
        anterior = saldo_cli(jid, key)
        novo = mexer_saldo(jid, key, valor) if valor else anterior
        pd = registar_pendente(jid, snd, info, m)
        pd['refCurta'] = ref_curta(); pd['numeroPedido'] = numero_pedido()
        sug = escolher_pacote(g, novo)
        if sug:
            pd['pacoteMb'] = sug['mb']
        extras = []
        if pd.get('receber') and not eh_vodacom(pd['receber']):
            extras.append('⚠️ O número *%s* não é Vodacom (84 ou 85).' % sem_pais(pd['receber'])); pd['receber'] = None
        save()
        pd['cartao'] = {'ref': info.get('ref'), 'valor': info.get('valor'),
                        'nomeDest': dest['nome'] if dest else (info['nome'].lower() if info.get('nome') else None),
                        'numDest': num_dest, 'remetente': getattr(m, 'push_name', '') or ('+' + (snd.get('phone') or num_of(snd['jid']))),
                        'quando': recebido_em_cartao(info)}
        save()
        sem_dest = '' if g['destinos'] else '\n\nℹ️ Admins: registem o destino do pagamento com *.mpesa* ou *.emola*.'
        if pd.get('receber'):
            ag = agendar_compra(jid, g, pd)
            texto = cartao_comprovativo(dict(pd['cartao'], receber=pd['receber']), 'adm') + sem_dest
            lic_apk = ENT.licenca_do_grupo(jid) if ENT else None
            if lic_apk and not probs and not ag.get('semPacote'):
                apk_tratar_pedido(m, jid, g, pd, snd, lic_apk)      # só envia se existir o SMS do pagamento
                texto = None
            elif auto_ativo(g) and not ag.get('semPacote') and auto_iniciar(jid, g, pd, m, snd):
                texto = None      # modo .auto: já saiu o cartão 'Pedido Recebido'
        else:
            nao_voda = next((x for x in extras if 'não é Vodacom' in x), None)
            aviso = ('❗ ' + re.sub(r'^⚠️\s*', '', nao_voda) + ' Envie um número Vodacom (ex.: 856066967).') if nao_voda else None
            texto = cartao_comprovativo(dict(pd['cartao'], aviso=aviso), 'sem') + sem_dest
    if texto:
        send(jid, texto, mentions=[snd['jid']], quoted=m)
    reagir(m, '💰')
    if not probs and not auto_ativo(g):
        try: enviar_sticker(jid, 'pay', m)
        except Exception: pass
    if config.get('avisoComprovativo') is not False:
        try: send(jid, aviso_seguranca(jid, snd['jid']), mentions=[snd['jid']], rapido=True)
        except Exception as e: log('Aviso de segurança não enviado:', e)
    ent = snd.get('entry')
    bur = None
    for d in ids_digits(ent, snd.get('phone')):
        if db['burladores'].get(d):
            bur = db['burladores'][d]; break
    if bur:
        try: send(jid, '🚨 *Atenção admins:* @%s está na lista de burladores%s. Cuidado antes de entregar!' % (num_of(snd['jid']), (' (' + bur.get('nota') + ')') if isinstance(bur, dict) and bur.get('nota') else ''), mentions=[snd['jid']], rapido=True)
        except Exception: pass
    return True

# ---------- o cliente envia só o número que vai receber os megas
def registar_numero_receber(m, X):
    jid, g, snd, text = X['jid'], X['g'], X['snd'], X['text']
    mt = re.match(r'^(?:\+?258)?(8[2-7]\d{7})$', re.sub(r'[\s\-().]', '', str(text or '')))
    if not mt:
        return False
    num = mt.group(1)
    key = snd.get('phone') or num_of(snd['jid'])
    pd = next((p for p in reversed(db.get('pendentes') or []) if p['grupo'] == jid and p['key'] == key and not p.get('debitado') and agora_ms() - p['ts'] < 2 * 3600000), None)
    if not pd:
        return False   # sem depósito à espera deste número: ignora (nunca responde a números soltos)
    if not eh_vodacom(num):
        send(jid, '⚠️ O número *%s* não é Vodacom (84 ou 85).\n📱 Envie apenas um número Vodacom que receberá os megas.' % num, quoted=m)
        return True
    if pd.get('problemas'):
        send(jid, '⚠️ O seu comprovativo ainda não foi validado. Um administrador vai verificar o pagamento.', quoted=m)
        return True
    pd['receber'] = num; save()
    ag = agendar_compra(jid, g, pd)
    lic_apk = ENT.licenca_do_grupo(jid) if ENT else None
    if lic_apk and not ag.get('semPacote'):
        return apk_tratar_pedido(m, jid, g, pd, snd, lic_apk)      # só envia se existir o SMS do pagamento
    if auto_ativo(g) and not ag.get('semPacote') and auto_iniciar(jid, g, pd, m, snd):
        return True
    cart = pd.get('cartao') or {}
    valor = cart.get('valor') if cart.get('valor') is not None else pd.get('valor')
    send(jid, cartao_numero_registado(num, valor), mentions=[snd['jid']], quoted=m)
    return True

# ---------- registar uma compra (.ok / .compra)
def efetuar_compra(m, X, t, qtd, tipo, pend=None):
    jid, g, snd = X['jid'], X['g'], X['snd']
    agora = agora_ms()
    if pend:
        remover_pendente(pend)
    else:
        pend = limpar_pendente(jid, t['key'], t.get('phone'))
    for a_ in autos():
        if a_['estado'] == 'aguarda' and pend and a_.get('pedidoId') == pend.get('pedidoId'):
            a_['estado'] = 'manual'
    if tipo == 'mb' and pend and not pend.get('debitado'):   # entrega à mão: desconta o pacote do saldo do cliente
        linha = next((x for x in (g.get('precos') or []) if x['mb'] == qtd), None)
        mexer_saldo(jid, t['key'], -(linha['valor'] if linha else (pend.get('valor') or 0))); pend['debitado'] = True
    valor = (pend or {}).get('valor')
    rec = {'grupo': jid, 'tipo': tipo, 'qtd': qtd, 'key': t['key'], 'phone': t.get('phone'), 'ts': agora, 'por': snd.get('phone')}
    if valor:
        rec['valor'] = valor
    db['compras'].append(rec); save()
    ref = valor_pago = receber = None
    info = parse_comprovativo(m.q_text) if getattr(m, 'q_text', '') else None
    if info and info.get('ref'):   # respondeu mesmo ao comprovativo: é esse o pagamento
        ref = info['ref']; valor_pago = info.get('valor')
        receber = sem_pais(info['receber']) if info.get('receber') else None
    if pend and (not ref or pend.get('ref') == ref):
        ref = ref or pend.get('ref')
        if valor_pago is None:
            valor_pago = pend.get('valor')
        receber = receber or pend.get('receber')
    if valor_pago is None and valor is not None and ref:
        valor_pago = valor
    mine = [x for x in db['compras'] if x['grupo'] == jid and x['tipo'] == tipo and x['ts'] >= (g.get('comprasDesde') or 0)]
    totais = {}
    for x in mine:
        totais[x['key']] = totais.get(x['key'], 0) + x['qtd']
    meu = totais.get(t['key'], 0)
    rank = 1 + len([v for v in totais.values() if v > meu + 1e-9])
    hoje = len([x for x in mine if x['key'] == t['key'] and date_key(x['ts']) == date_key(agora)])
    maior = max([0] + list(totais.values()))
    if tipo == 'mb':
        enviar_compra_registada(jid, {'jid': t['jid'], 'valor': valor_pago, 'mb': qtd, 'receber': receber, 'hoje': hoje,
                                      'rank': rank, 'meu': meu, 'maior': maior, 'quoted': m})
        return
    linha_dia = 'Você está fazendo a sua primeira compra do dia!' if hoje == 1 else 'Esta é a sua compra nº %d de hoje!' % hoje
    txt = 'Obrigado @%s! por comprar %s (%s)!\n\n%s\n\n' % (num_of(t['jid']), fmt_qtd(tipo, qtd), tipo, linha_dia)
    if rank == 1:
        txt += '🏆 Você é o *comprador nº 1* do grupo!\nTotal acumulado: %s\n\n💪 Continue assim para manter a liderança e ganhar bônus incríveis!' % fmt_qtd(tipo, meu)
    else:
        txt += 'Você é o comprador nº %d do grupo.\nTotal acumulado: %s\nO maior comprador acumulou: %s\n\n💪 Lute para ultrapassar esse nível e ganhar bônus incríveis!' % (rank, fmt_qtd(tipo, meu), fmt_qtd(tipo, maior))
    send(jid, txt, mentions=[t['jid']], quoted=m)
    if not auto_ativo(g):
        try: enviar_sticker(jid, 'compra')
        except Exception: pass

# ---------- comandos da fase 2
STICKER_TIPOS = {'compra': 'confirmação de compra', 'abrir': 'abrir grupo', 'fechar': 'fechar grupo', 'pay': 'pagamento lido', 'ban': 'antes de banir'}

def sticker_ficheiro(gid, tipo):
    return os.path.join(STICKERS_DIR, re.sub(r'[^0-9a-zA-Z._-]', '_', str(gid)), tipo + '.webp')

def run_fase2(m, X, R):
    jid, g, lista, snd = X['jid'], X['g'], X['list'], X['snd']
    cmd, arg, args = X['cmd'], X['argText'], X['args']
    ativos = g['compras']['ativos']

    # ----- modo .auto: os pedidos vão para um número que aprova (A) ou recusa (F)
    if cmd == 'auto':
        a = g.get('auto') or {}
        ligar = any(norm(t) == 'on' for t in args)
        desligar = any(norm(t) == 'off' for t in args)
        num = None
        for t in args:
            d = re.sub(r'\D', '', t)
            if len(d) >= 9:
                num = d
        if num:
            if re.match(r'^0?8\d{8}$', num):
                num = str(config.get('codigoPais') or '258') + re.sub(r'^0', '', num)
            if not re.match(r'^[1-9]\d{9,14}$', num):
                return R('❌ Número inválido. Exemplo: *.auto 858917480 on*')
        if not ligar and not desligar:
            n = len([x for x in autos() if x['estado'] == 'aguarda' and x['grupo'] == jid])
            if auto_ativo(g):
                return R('🤖 *Modo AUTO: ligado*\n📱 Os pedidos vão para *+%s*\n⏳ À espera de aprovação: %d\n\nPara desligar: *.auto off*' % (a['numero'], n))
            return R('🤖 *Modo AUTO: desligado*\n\nPara ligar: *.auto 858917480 on* (o número que vai aprovar os pedidos)')
        if desligar:
            g['auto'] = dict(a, ativo=False); save()
            return R('⏹️ *Modo AUTO desligado.*\nTudo volta ao normal: o bot lê os comprovativos como antes e os stickers voltam.')
        num = num or a.get('numero')
        if not num:
            return R('Escreva o número que vai aprovar os pedidos.\n*Exemplo:* *.auto 858917480 on*')
        g['auto'] = {'ativo': True, 'numero': num}; save()
        aviso = ''
        try:
            send(num + '@s.whatsapp.net', '🤖 Este número foi definido para *aprovar os pedidos* do grupo *%s*.\nQuando chegar um comprovativo, vou enviar o pedido aqui. Responda *A* para aprovar ou *F* para recusar.' % ((X.get('meta') or {}).get('subject') or 'grupo'))
        except Exception as e:
            log('Aviso ao número de aprovação não enviado:', e)
            aviso = '\n⚠️ Não consegui enviar mensagem para esse número. Confirme se ele tem WhatsApp.'
        return R('✅ *Modo AUTO ligado*\n📱 Os pedidos vão para *+%s*\n\nNesse número: responda *A* (aprovar) ou *F* (recusar).\nOs stickers de compra ficam parados enquanto o modo AUTO estiver ligado.\nPara desligar: *.auto off*%s' % (num, aviso))

    # ----- stickers do grupo (cada grupo escolhe os seus)
    if cmd in ('setsticker', 'setsticker_abrir', 'setsticker_fechar', 'setsticker_pay', 'setsticker_ban'):
        tipo = 'compra' if cmd == 'setsticker' else cmd[len('setsticker_'):]
        q = getattr(m, 'q_msg', None)
        if q is None or not _tem(q, 'stickerMessage'):
            return R('Uso: responda a um *sticker* com *.%s*\n(sticker de %s)' % (cmd, STICKER_TIPOS[tipo]))
        try:
            dados = _com_tempo(lambda: wa.baixar(q), 30)
        except Exception as e:
            log('Sticker:', e)
            return R('❌ Não consegui descarregar esse sticker. Envie-o outra vez e tente de novo.')
        if not dados or len(dados) < 100:
            return R('❌ Sticker inválido ou vazio. Envie o sticker outra vez e responda a ele com *.%s*.' % cmd)
        if len(dados) > 1500000:
            return R('❌ Sticker demasiado grande (máx. 1.5 MB).')
        try:
            os.makedirs(os.path.dirname(sticker_ficheiro(jid, tipo)), exist_ok=True)
            with open(sticker_ficheiro(jid, tipo), 'wb') as f:
                f.write(dados)
        except Exception as e:
            return R('❌ Não consegui guardar o sticker: %s' % e)
        return R('✅ Sticker de *%s* guardado para este grupo.' % STICKER_TIPOS[tipo])
    if cmd in ('delsticker', 'delsticker_abrir', 'delsticker_fechar', 'delsticker_pay', 'delsticker_ban'):
        tipo = 'compra' if cmd == 'delsticker' else cmd[len('delsticker_'):]
        f = sticker_ficheiro(jid, tipo)
        if not os.path.exists(f):
            return R('ℹ️ Este grupo não tem sticker de %s.' % STICKER_TIPOS[tipo])
        try:
            os.remove(f)
        except Exception as e:
            return R('❌ Não consegui apagar: %s' % e)
        return R('🗑️ Sticker de *%s* apagado.' % STICKER_TIPOS[tipo])
    if cmd == 'stickers':
        linhas = ['%s %s' % ('✅' if os.path.exists(sticker_ficheiro(jid, t)) else '▫️', nome) for t, nome in STICKER_TIPOS.items()]
        R('🎨 *Stickers deste grupo*\n' + '\n'.join(linhas) + '\n\n▫️ = sem sticker (o bot não envia nada).\nEscolha respondendo a um sticker com *.setsticker* (compra), *.setsticker_abrir*, *.setsticker_fechar*, *.setsticker_pay* ou *.setsticker_ban*.')
        for t, nome in STICKER_TIPOS.items():
            if os.path.exists(sticker_ficheiro(jid, t)):
                send(jid, '🎨 ' + nome + ':', rapido=True)
                enviar_sticker(jid, t)
        return None

    # ----- fantasmas: membros que nunca mandaram mensagem
    if cmd == 'fantasmas':
        bot_e = find_p(lista, wa.me_ids)
        falaram = g.get('falaram') or {}
        compradores = set(x['key'] for x in db['compras'] if x['grupo'] == jid)
        fant = []
        for pt in lista:
            if pt['admin'] or (bot_e and pt is bot_e) or is_dono(pt.get('phone')):
                continue
            ks = [k for k in [pt.get('phone')] + [num_of(i) for i in pt['ids']] if k]
            if not any(falaram.get(k) or k in compradores for k in ks):
                fant.append(pt)
        desde = fmt_local(g['falaramDesde']) if g.get('falaramDesde') else 'agora'
        try:
            n = int(args[0]) if args else 0
        except Exception:
            n = 0
        if n < 1:
            return R('👻 *FANTASMAS*\n\nMembros que nunca mandaram mensagem (desde %s): *%d*\n\nPara remover: *.fantasmas 20* (remove 20 fantasmas)' % (desde, len(fant)))
        if not X['botAdmin']:
            return R('⚠️ Preciso de ser admin do grupo para remover membros.')
        if not fant:
            return R('✅ Não há fantasmas neste grupo.')
        recente = g.get('falaramDesde') and agora_ms() - g['falaramDesde'] < 3 * 86400000
        if recente and norm(args[1] if len(args) > 1 else '') != 'sim':
            return R('⚠️ O bot só começou a contar as mensagens deste grupo em *%s*, por isso %d membros aparecem como fantasmas, mas alguns podem ter falado antes.\n\nPara remover mesmo assim: *.fantasmas %d sim*' % (desde, len(fant), n))
        alvos = fant[:min(n, 200)]
        R('🧹 A remover *%d* %s...' % (len(alvos), 'fantasma' if len(alvos) == 1 else 'fantasmas'))
        ok = remover_users(jid, [x['jid'] for x in alvos])
        return R('✅ *%d* de %d %s.%s' % (ok, len(alvos), 'fantasma removido' if len(alvos) == 1 else 'fantasmas removidos',
                                          ('\n👻 Ainda restam %d.' % (len(fant) - len(alvos))) if len(fant) > len(alvos) else ''))

    if cmd == 'ativardetecta':
        g['detecta'] = True; save()
        return R('✅ Detecção de comprovativos *ativada*.\nO bot lê os comprovativos M-Pesa/eMola colados no grupo e avisa se o destino não é nosso ou se a referência já foi usada.' + ('' if g['destinos'] else '\nℹ️ Registe os beneficiários: *.mpesa 841234567 Nome* e *.emola 861234567 Nome*'))
    if cmd == 'desativardetecta':
        g['detecta'] = False; save()
        return R('❌ Detecção de comprovativos *desativada*.')
    if cmd in ('mpesa', 'emola'):
        tok = next((x for x in args if is_phone_tok(x)), None)
        nome = ' '.join(x for x in args if x != tok).strip()
        if not tok or not nome:
            return R('Uso: *.%s 841234567 Nome do Beneficiário*' % cmd)
        numero = norm_phone(tok)
        g['destinos'] = [d for d in g['destinos'] if not (d['numero'] == numero and d['tipo'] == cmd)]
        g['destinos'].append({'tipo': cmd, 'numero': numero, 'nome': nome}); save()
        return R('✅ Beneficiário *%s* registado:\n📲 +%s\n👤 %s' % ('M-Pesa' if cmd == 'mpesa' else 'eMola', numero, nome))
    if cmd == 'destinos':
        if g['destinos']:
            return R('💳 *Beneficiários do grupo*\n' + '\n'.join('• %s: +%s — %s' % ('M-Pesa' if d['tipo'] == 'mpesa' else 'eMola', d['numero'], d['nome']) for d in g['destinos']))
        return R('📭 Nenhum beneficiário registado.\nUse *.mpesa 841234567 Nome* ou *.emola 861234567 Nome*')
    if cmd == 'removerdestino':
        tok = next((x for x in args if is_phone_tok(x)), None)
        if not tok:
            return R('Uso: *.removerdestino 841234567*')
        numero = norm_phone(tok); antes = len(g['destinos'])
        g['destinos'] = [d for d in g['destinos'] if d['numero'] != numero]; save()
        return R('✅ Beneficiário removido.' if antes != len(g['destinos']) else '❌ Esse número não está na lista de beneficiários.')

    # ----- tabela de preços
    if cmd == 'preco':
        re_lista = re.compile(r'(\d+(?:[.,]\d+)?)\s*(?:mt|mzn)?\s*(?:=>|->|=|:|-)?\s*(\d+(?:[.,]\d+)?\s*(?:gb|g|mb|m))(?![a-z0-9])', re.I)
        txt = str(arg or '')
        pares = []
        for mm in re_lista.finditer(txt):
            v, q = float(mm.group(1).replace(',', '.')), parse_pacote(mm.group(2))
            if v > 0 and q:
                pares.append({'valor': v, 'mb': q})
        resto = re.sub(r'[\s,;|]+', '', re_lista.sub('', txt))
        if len(pares) >= 2 and not resto:
            mapa = {}
            for p in pares:
                mapa[round(p['valor'] * 100)] = p   # valor repetido: fica o último
            g['precos'] = sorted(mapa.values(), key=lambda p: p['valor']); save()
            p0, p1 = g['precos'][0], g['precos'][-1]
            return R('✅ Tabela de pacotes atualizada: *%d pacotes*\nDe *%g MT = %s* até *%g MT = %s*\nA tabela antiga foi apagada. Ver com *.precos*' % (len(g['precos']), p0['valor'], fmt_pacote(p0['mb']), p1['valor'], fmt_pacote(p1['mb'])))
        mm = re.match(r'^(\d+(?:[.,]\d+)?)\s*(?:mt|mzn)?\s*(?:=>|->|=|:|-)?\s*(.+)$', txt, re.I)
        mb = parse_pacote(mm.group(2)) if mm else None
        if not mm or not mb:
            return R('Uso: *.preco 10MT 100MB*\nOutros: *.preco 50MT 1GB* · *.preco 100MT 2.5GB*\nVárias de uma vez: *.preco 4MT 100MB 5MT 150MB 6MT 200MB* (apaga a tabela antiga)\nVer: *.precos* · Apagar: *.delpreco 50*')
        valor = float(mm.group(1).replace(',', '.'))
        g['precos'] = [x for x in g['precos'] if abs(x['valor'] - valor) >= 0.01]
        g['precos'].append({'valor': valor, 'mb': mb}); g['precos'].sort(key=lambda p: p['valor']); save()
        return R('✅ Pacote registado: *%g MT = %s*\nQuando alguém enviar um comprovativo de %g MT, o bot mostra *%s*.\n(%d pacote%s neste grupo)' % (valor, fmt_pacote(mb), valor, fmt_pacote(mb), len(g['precos']), '' if len(g['precos']) == 1 else 's'))
    if cmd == 'precos':
        if g['precos']:
            return R('💳 *TABELA DE PREÇOS*\n━━━━━━━━━━━━━━\n' + '\n'.join('• %g MT → *%s*' % (x['valor'], fmt_pacote(x['mb'])) for x in g['precos']))
        return R('ℹ️ Este grupo ainda não tem pacotes registados.\nAdmins: *.preco 50MT 1GB*')
    if cmd == 'delpreco':
        try: v = float(str(args[0] if args else '').replace(',', '.'))
        except Exception: v = None
        antes = len(g['precos'])
        if v is not None:
            g['precos'] = [x for x in g['precos'] if abs(x['valor'] - v) >= 0.01]
        save()
        return R('🧹 Preço de %g MT removido.' % v if len(g['precos']) < antes else 'Uso: *.delpreco 50*  (veja com *.precos*)')
    if cmd == 'limparprecos':
        g['precos'] = []; save()
        return R('🧹 Tabela de preços deste grupo apagada.')

    # ----- compras
    if cmd == 'compras':
        sub = (args[0] if args else '').lower()
        tipos = [norm(x) for x in re.split(r'[\s,;]+', arg[len(sub):]) if x]
        if sub == 'on':
            if not tipos:
                return R('Uso: *.compras on mb,saldo,pix*')
            for t in tipos:
                if t not in ativos: ativos.append(t)
            save()
            return R('✅ Tipos ativos: *%s*' % ', '.join(ativos))
        if sub == 'off':
            g['compras']['ativos'] = [t for t in ativos if t not in tipos] if tipos else []
            save()
            return R('✅ Tipos ativos agora: *%s*' % ', '.join(g['compras']['ativos']) if g['compras']['ativos'] else '✅ Todos os tipos de compra foram desativados.')
        if sub == 'tipos':
            return R('🛒 *Tipos de compra ativos:*\n' + '\n'.join('• ' + t for t in ativos) if ativos else '🛒 Nenhum tipo de compra ativo.\nUse *.compras on mb,saldo,pix*')
        per = periodo_compras(sub or 'hoje')
        mine = [x for x in db['compras'] if x['grupo'] == jid and per['ok'](x)]
        if not mine:
            return R('🛒 Ninguém comprou (%s).' % per['titulo'])
        por = {}
        for x in mine:
            o = por.setdefault(x['key'], {'n': 0, 'mb': 0}); o['n'] += 1
            if x['tipo'] == 'mb': o['mb'] += x['qtd']
        tot_mb = sum(x['qtd'] for x in mine if x['tipo'] == 'mb')
        ordem = sorted(por.items(), key=lambda kv: (-kv[1]['mb'], -kv[1]['n']))
        linhas = ['%d. %s — %s(%dx)' % (i + 1, num_mask(k), (fmt_pacote(o['mb']) + ' ') if o['mb'] else '', o['n']) for i, (k, o) in enumerate(ordem[:15])]
        return R('🛒 *Clientes que compraram — %s*\n\n👥 Clientes: *%d*\n🧾 Compras: *%d*\n' % (per['titulo'], len(por), len(mine)) + ('📊 Dados: *%s*\n' % fmt_pacote(tot_mb) if tot_mb else '') + '\n' + '\n'.join(linhas) + ('\n… e mais %d' % (len(ordem) - 15) if len(ordem) > 15 else ''))
    if cmd == 'semcompras':
        per = periodo_compras(args[0] if args else 'mes')
        compraram = set(x['key'] for x in db['compras'] if x['grupo'] == jid and per['ok'](x))
        eu = find_p(lista, wa.me_ids)
        membros = [e for e in lista if not e['admin'] and e is not eu]
        if not membros:
            return R('👥 Não encontrei membros neste grupo.')
        sem = [e for e in membros if (e['phone'] or num_of(e['jid'])) not in compraram]
        if not sem:
            return R('🎉 Todos os membros compraram (%s).' % per['titulo'])
        mostra = ['%d. %s' % (i + 1, num_mask(e['phone']) if e['phone'] else '(número oculto)') for i, e in enumerate(sem[:40])]
        return R('😴 *Membros sem compras — %s*\n\n👥 Membros: %d\n🛒 Compraram: %d\n😴 Sem compras: *%d*\n\n%s' % (per['titulo'], len(membros), len(membros) - len(sem), len(sem), '\n'.join(mostra)) + ('\n… e mais %d' % (len(sem) - 40) if len(sem) > 40 else '') + '\n\n_Admins e o bot não entram na lista (ninguém é marcado)._')
    if cmd == 'compra':
        usage = 'Uso: responda à mensagem do cliente com *.compra 1024mb*\nou escreva *.compra 1024mb @cliente* / *.compra 2gb 841234567*\nExemplos: .compra 1024mb | .compra 2gb | .compra 50saldo'
        pc = parse_compra_args(args)
        if not pc or not pc['qtd'] > 0:
            return R(usage)
        qtd, tipo = pc['qtd'], pc['tipo']
        if tipo == 'gb':
            qtd *= 1024; tipo = 'mb'
        if not ativos:
            return R('❌ Nenhum tipo de compra ativo. Use *.compras on mb,saldo,pix*')
        if tipo not in ativos:
            return R('❌ O tipo *%s* não está ativo.\nAtivos: %s' % (tipo, ', '.join(ativos)))
        ts = targets_from(m, lista, ' '.join(args[pc['usados']:]))
        if not ts:
            return R(usage)
        return efetuar_compra(m, X, ts[0], qtd, tipo)
    if cmd == 'ok':
        pend = [p for p in (db.get('pendentes') or []) if p['grupo'] == jid]
        pd = None
        if m.q_id:
            pd = next((p for p in pend if p.get('msgId') == m.q_id or p.get('sugId') == m.q_id), None)
        if not pd and m.q_participant:
            tk = targets_from(m, lista, '')
            if tk:
                pd = next((p for p in pend if p['key'] in (tk[0]['key'], tk[0].get('phone'))), None)
        if not pd and not m.q_id:
            if len(pend) == 1:
                pd = pend[0]
            elif len(pend) > 1:
                return R('ℹ️ Há %d pedidos por entregar. Responda ao comprovativo do cliente com *.ok* (veja a lista com *.pendentes*).' % len(pend))
        pc = parse_compra_args(args) if args else None
        if pc and pc['qtd'] > 0:
            qtd, tipo = pc['qtd'], pc['tipo']
            if tipo == 'gb':
                qtd *= 1024; tipo = 'mb'
        elif pd and pd.get('pacoteMb'):
            qtd, tipo = pd['pacoteMb'], 'mb'
        elif pd:
            return R('📦 Escolha o pacote que foi entregue: use *.ok <pacote>* (ex.: .ok 1gb) ou *.compra <pacote>* respondendo ao pedido.')
        else:
            return R('ℹ️ Não encontrei um pedido por entregar.\nResponda ao comprovativo do cliente com *.ok* — ou use *.compra 1gb* respondendo ao cliente.')
        if not ativos:
            return R('❌ Nenhum tipo de compra ativo. Use *.compras on mb,saldo,pix*')
        if tipo not in ativos:
            return R('❌ O tipo *%s* não está ativo.\nAtivos: %s' % (tipo, ', '.join(ativos)))
        if pd:
            alvo = {'jid': pd['jid'], 'phone': pd['key'], 'key': pd['key'], 'entry': find_p(lista, [pd['jid']])}
        else:
            ts = targets_from(m, lista, ' '.join(args[(pc['usados'] if pc else 0):]))
            if not ts:
                return R('Uso: responda à mensagem do cliente com *.ok 1gb*')
            alvo = ts[0]
        return efetuar_compra(m, X, alvo, qtd, tipo, pend=pd)
    if cmd == 'ranking':
        tipos = ativos if ativos else ['mb']
        blocos = []
        for tp in tipos:
            tot = {}
            for x in db['compras']:
                if x['grupo'] == jid and x['tipo'] == tp and x['ts'] >= (g.get('comprasDesde') or 0):
                    tot[x['key']] = tot.get(x['key'], 0) + x['qtd']
            top = sorted(tot.items(), key=lambda kv: -kv[1])[:10]
            if top:
                blocos.append('🏆 *Ranking %s*\n' % tp.upper() + '\n'.join('%d. %s — %s' % (i + 1, num_mask(k), fmt_qtd(tp, v)) for i, (k, v) in enumerate(top)))
        return R('\n\n'.join(blocos) if blocos else '📭 Ainda não há compras registadas.')
    if cmd == 'zerarcompras':
        g['comprasDesde'] = agora_ms(); save()
        return R('🧹 Ranking de compras zerado. Novas compras começam do zero.')
    if cmd == 'pendentes':
        mine = [p for p in (db.get('pendentes') or []) if p['grupo'] == jid]
        if norm(args[0] if args else '') == 'limpar':
            db['pendentes'] = [p for p in (db.get('pendentes') or []) if p['grupo'] != jid]; save()
            return R('🧹 Lista de pedidos pendentes deste grupo limpa.')
        if not mine:
            return R('✅ Não há comprovativos à espera de entrega neste grupo.')
        return R('⏳ *Pedidos por entregar (%d)*\n' % len(mine) + '\n'.join('%d. %s%s — há %s' % (i + 1, num_mask(p['key']), (' — %.2f MT' % p['valor']) if p.get('valor') else '', fmt_dur(agora_ms() - p['ts'])) for i, p in enumerate(mine)) + '\n\nQuando registar com *.compra*, o pedido sai da lista.')
    if cmd == 'desfazer':
        t0 = (targets_from(m, lista, arg) or [None])[0]
        lst = [x for x in db['compras'] if x['grupo'] == jid and (not t0 or x['key'] == t0['key'])]
        if not lst:
            return R('📭 Não há compras para desfazer' + (' deste cliente.' if t0 else ' neste grupo.'))
        ult = lst[-1]
        idx = len(db['compras']) - 1 - db['compras'][::-1].index(ult)
        db['compras'].pop(idx); save()
        qtxt = fmt_pacote(ult['qtd']) if ult['tipo'] == 'mb' else fmt_qtd(ult['tipo'], ult['qtd'])
        return R('↩️ *Compra anulada*\n👤 %s\n📦 %s (%s)\n🕒 %s\n\nO acumulado, o nível e o ranking já foram corrigidos.' % (num_mask(ult['key']), qtxt, ult['tipo'], fmt_local(ult['ts'])))
    if cmd == 'cliente':
        t = (targets_from(m, lista, arg) or [None])[0]
        if not t:
            return R('Uso: responda à mensagem do cliente com *.cliente*\nou escreva *.cliente 841234567* / *.cliente @cliente*')
        todas = [x for x in db['compras'] if x['grupo'] == jid and x['key'] == t['key']]
        if not todas:
            return R('📭 %s ainda não tem compras neste grupo.' % num_mask(t['key']))
        linhas = []
        for tp in dict.fromkeys(x['tipo'] for x in todas):
            mine = [x for x in todas if x['tipo'] == tp and x['ts'] >= (g.get('comprasDesde') or 0)]
            tot = sum(x['qtd'] for x in mine)
            linhas.append('• %s: %s em %d compra(s)' % (tp.upper(), fmt_pacote(tot) if tp == 'mb' else fmt_qtd(tp, tot), len(mine)))
        ult = todas[-1]
        gasto = sum(x.get('valor') or 0 for x in todas)
        return R('👤 *Cliente %s*\n\n%s\n\n🕒 Última compra: %s (%s)\n📒 Compras registadas: %d' % (num_mask(t['key']), '\n'.join(linhas), fmt_local(ult['ts']), fmt_pacote(ult['qtd']) if ult['tipo'] == 'mb' else fmt_qtd(ult['tipo'], ult['qtd']), len(todas)) + ('\n💰 Pago (quando o valor foi registado): %.2f MT' % gasto if gasto else ''))
    return None

FASE2_COMANDOS = ['ativardetecta', 'desativardetecta', 'mpesa', 'emola', 'destinos', 'removerdestino', 'preco', 'precos', 'delpreco',
                  'limparprecos', 'compras', 'semcompras', 'compra', 'ok', 'ranking', 'zerarcompras', 'pendentes', 'desfazer', 'cliente',
                  'auto', 'fantasmas', 'stickers', 'setsticker', 'setsticker_abrir', 'setsticker_fechar', 'setsticker_pay', 'setsticker_ban',
                  'delsticker', 'delsticker_abrir', 'delsticker_fechar', 'delsticker_pay', 'delsticker_ban']


PORTADOS.update(FASE2_COMANDOS)

_recentes = {}

# ---------------------------------------------------------------- Tratamento de mensagens
def telefone_privado(m):
    for j in (m.sender_alt, m.sender, m.chat):
        if j and j.endswith('@s.whatsapp.net'):
            return num_of(j)
    for j in (m.sender, m.chat):
        if j and j.endswith('@lid') and wa.lid_tel.get(num_of(j)):
            return wa.lid_tel[num_of(j)]
    return ''

_nano_cooldown = {}
_avisou_lid = set()

def guardar_recente(m):
    if not (m.is_group and m.id):
        return
    arr = _recentes.setdefault(m.chat, [])
    if not any(x[0] == m.id for x in arr):
        arr.append((m.id, m.sender))
    while len(arr) > 300:
        arr.pop(0)

def on_message(m):
    if m.id in _sent_ids:
        return
    jid = m.chat
    if not jid or jid.endswith('@broadcast') or jid.endswith('@newsletter') or not m.tipo:
        return
    text = m.text
    idade = (time.time() - m.ts) if m.ts else 0
    recente = not idade > 180
    p = config.get('prefixo', '.')
    wa.ultima_msg = time.time()

    # --- conversa privada: só donos
    if not m.is_group:
        if recente and not text.startswith(p):
            try:
                if auto_responder(m, telefone_privado(m), text):
                    return
            except Exception:
                log('Erro ao tratar resposta de aprovação:', traceback.format_exc())
        if not recente or not text.startswith(p):
            return
        phone = telefone_privado(m)
        if not ((m.from_me and not wa.num_sessao) or is_dono(phone)):
            if not phone and jid not in _avisou_lid:
                _avisou_lid.add(jid)
                log('ℹ️ Mensagem privada de %s ignorada: não consegui descobrir o número. Se for o dono, escreva num grupo onde o bot está e tente de novo no privado.' % jid)
            return
        cmd, arg, comma = split_cmd(text[len(p):].strip())
        if cmd not in KNOWN:
            return
        run_command(m, {'jid': jid, 'isGroup': False, 'g': None, 'list': [], 'snd': {'phone': wa.me_phone if m.from_me else phone, 'jid': jid, 'fromMe': m.from_me},
                        'isAdm': True, 'botAdmin': False, 'cmd': cmd, 'argText': arg, 'comma': comma, 'args': arg.split()})
        return

    # --- grupo
    guardar_recente(m)
    try:
        meta = wa.meta(jid)
    except Exception as e:
        log('Sem dados do grupo %s: %s' % (jid, e))
        return
    lista = meta['participants']
    snd = sender_of(m, lista)
    if snd['phone'] and str(snd['jid']).endswith('@lid'):
        wa.lid_tel[num_of(snd['jid'])] = snd['phone']
    is_owner = _snd_dono(snd)
    is_adm = is_owner or bool(snd['entry'] and snd['entry']['admin'])
    g = G(jid)
    if g.get('bot') != wa.num_sessao:
        g['bot'] = wa.num_sessao
    g['visto'] = agora_ms()       # último movimento deste grupo neste bot (para achar o bot certo quando o dono põe plano pelo ID)
    bot_e = find_p(lista, wa.me_ids)
    bot_admin = bool(bot_e and bot_e['admin'])
    X = {'jid': jid, 'isGroup': True, 'g': g, 'list': lista, 'meta': meta, 'snd': snd, 'isAdm': is_adm, 'botAdmin': bot_admin, 'text': text}
    pre = re.escape(p)
    if not snd.get('fromMe'):
        try: marcar_falou(g, snd)
        except Exception: pass

    # 0) bot silenciado: não faz nada até um admin escrever .bot on
    if g['silenciado']:
        if is_adm and recente and re.match(r'^\s*' + pre + r'bot\s+on\b', text or '', re.I):
            run_command(m, dict(X, cmd='bot', argText='on', args=['on'], comma=False))
        return

    # 0b) grupo sem aluguel ativo: só obedece ao dono (.aluguel / .cancelaraluguel / .alugueis)
    if sem_aluguel(g):
        if is_adm and recente and re.match(r'^\s*' + pre + r'id\s*$', text or '', re.I):      # .id responde mesmo sem aluguel: o dono precisa do ID para pôr o plano
            run_command(m, dict(X, cmd='id', argText='', comma=False, args=[]))
            reagir(m, '🆔')
            return
        if is_owner and recente and re.match(r'^\s*' + pre + r'(aluguel|ativar|alugueis|cancelaraluguel)(\s|,|$)', text or '', re.I):
            cmd, arg, comma = split_cmd(text[len(p):].strip())
            run_command(m, dict(X, cmd=cmd, argText=arg, comma=comma, args=arg.split()))
            reagir(m, emoji_comando(cmd, arg))
        return

    # 1) proteções (só membros comuns, e só se o bot for admin)
    if not is_adm and bot_admin and not is_in(db['whitelist'], snd['entry'], snd['phone']):
        if enforce(m, X):
            return
    if not text:
        return

    # 1b) comprovativos: o comprovativo e depois o número que vai receber os megas
    if g.get('detecta') and recente and not text.startswith(p):
        if detectar_comprovativo(m, X):
            return
        if registar_numero_receber(m, X):
            return

    # 2) comandos
    if text.startswith(p) and recente:
        cmd, arg, comma = split_cmd(text[len(p):].strip())
        if cmd in KNOWN:
            if not is_adm and cmd not in PUBLICOS:
                send(jid, '⛔ Só admins podem usar este comando.', quoted=m)
                reagir(m, '🚫')
                return
            run_command(m, dict(X, cmd=cmd, argText=arg, comma=comma, args=arg.split()))
            reagir(m, emoji_comando(cmd, arg))
            return

    # 3) nano comandos (qualquer membro pode usar)
    if g['nanoativar'] and recente:
        hit = match_nano(g, text)
        if hit:
            ck = jid + '|' + hit['trig']
            ultimo = _nano_cooldown.get(ck, 0)
            if is_adm or time.time() - ultimo > 15:
                _nano_cooldown[ck] = time.time()
                usa_user = bool(re.search(r'@user', hit['resp'], re.I))
                agora = datetime.fromtimestamp((agora_ms() + config['fusoMinutos'] * 60000) / 1000, tz=timezone.utc)
                txt = hit['resp']
                txt = re.sub(r'@data\b', agora.strftime('%d/%m/%Y, %H:%M:%S'), txt, flags=re.I)
                txt = re.sub(r'@hora\b', agora.strftime('%H:%M:%S'), txt, flags=re.I)
                txt = re.sub(r'@user', '@' + num_of(snd['jid']), txt, flags=re.I)
                txt = re.sub(r'@grupo', meta.get('subject') or 'grupo', txt, flags=re.I)
                send(jid, txt, mentions=[snd['jid']] if usa_user else None, quoted=m)
                reagir(m, emoji_nano(hit['trig'], hit['resp']))
            return
    # (fase 3: assistente IA entra aqui)

# ---------------------------------------------------------------- Entrada / saída de membros
def cartao_saida(pid, nome_grupo, removido):
    nome_bot = str(config.get('nomeBot') or '').strip()
    return '\n'.join([
        '╔═══════════════════╗', '║  %s  ║' % ('🚫 REMOVIDO' if removido else '👋 SAIDA'), '╚═══════════════════╝', '',
        '👤 @%s' % num_of(pid), '', '🚫 Este membro foi removido do grupo.' if removido else '😢 Este membro saiu do grupo.', '',
        '👥 *Grupo:*', '⚡ %s ⚡' % (nome_grupo or 'grupo'), '', '━━━━━━━━━━━━━━━━━━━'
    ] + (['🤖 *%s*' % nome_bot] if nome_bot else []) + ['🛡️ SECURITY SYSTEM', '━━━━━━━━━━━━━━━━━━━'])

_saida_recente = {}
_foto_cache = {}      # número -> (foto, hora): guardada quando o membro entra, para ainda haver foto no aviso de saída

_com_tempo_sem = threading.BoundedSemaphore(6)     # no máximo 6 fios deste tipo ao mesmo tempo (um pedido preso nunca enche o servidor de fios)

def _com_tempo(fn, seg):
    if not _com_tempo_sem.acquire(blocking=False):
        raise TimeoutError('demasiados pedidos em espera')
    r = {}
    def _f():
        try:
            r['v'] = fn()
        except Exception as e:
            r['e'] = e
        finally:
            _com_tempo_sem.release()
    t = threading.Thread(target=_f, daemon=True)
    try:
        t.start()
    except Exception:
        _com_tempo_sem.release()
        raise
    t.join(seg)
    if t.is_alive():
        raise TimeoutError('tempo esgotado')
    if 'e' in r:
        raise r['e']
    return r.get('v')

def _baixar(url):
    import urllib.request
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=10) as f:
        return f.read()

def foto_membro(pid, usar_cache=False):
    """Foto de perfil do membro (bytes) ou None se não tiver / não deixar ver."""
    k = num_of(pid)
    try:
        url = _com_tempo(lambda: wa.foto_url(pid), 8)
        if url:
            dados = _baixar(url)
            if dados:
                _foto_cache[k] = (dados, time.time())
                if len(_foto_cache) > 300:
                    _foto_cache.pop(next(iter(_foto_cache)), None)
                return dados
    except Exception:
        pass
    c = _foto_cache.get(k) if usar_cache else None
    return c[0] if c and time.time() - c[1] < 86400 else None

def foto_grupo(gid):
    try:
        url = _com_tempo(lambda: wa.foto_url(gid), 8)
        return _baixar(url) if url else None
    except Exception:
        return None

def enviar_com_foto(gid, texto, pid, foto):
    """Foto + texto na mesma mensagem; se a foto falhar, só o texto."""
    if foto:
        try:
            return send(gid, texto, mentions=[pid], imagem=foto)
        except Exception as e:
            log('Foto não enviada, a mandar só o texto:', e)
    return send(gid, texto, mentions=[pid])

def on_saida(gid, jids, autor):
    g = G(gid)
    if not g['saida'] or g['silenciado'] or sem_aluguel(g):
        return
    try:
        nome = wa.meta(gid)['subject']
    except Exception:
        nome = ''
    for pid in jids:
        pid = norm_jid(pid)
        if not pid or eh_bot(pid):
            continue
        k = gid + '|' + num_of(pid); agora = time.time()
        if agora - _saida_recente.get(k, 0) < 30:
            continue
        _saida_recente[k] = agora
        removido = bool(autor) and num_of(autor) != num_of(pid)
        try:
            enviar_com_foto(gid, cartao_saida(pid, nome, removido), pid, foto_membro(pid, True))
        except Exception as e:
            log('Aviso de saída não enviado:', e)
        time.sleep(0.5)

def on_participantes(gid, acao, jids, autor=None):
    wa.esquecer_meta(gid)
    if acao == 'remove':
        return on_saida(gid, jids, autor)
    if acao != 'add':
        return
    g = G(gid)
    if g['silenciado'] or sem_aluguel(g):
        return
    meta = wa.meta(gid, True)
    lista = meta['participants']
    bot_e = find_p(lista, wa.me_ids)
    bot_admin = bool(bot_e and bot_e['admin'])
    for pid in jids:
        pid = norm_jid(pid)
        if not pid or eh_bot(pid):
            continue
        e = find_p(lista, [pid])
        phone = (e and e['phone']) or (num_of(pid) if pid.endswith('@s.whatsapp.net') else None)
        if g['anticoncorrencia'] and bot_admin and is_in(db['concorrentes'], e, phone) and not is_in(db['whitelist'], e, phone):
            send(gid, '🚫 Concorrente detectado (@%s) — removido do grupo.' % num_of(pid), mentions=[pid])
            remover_users(gid, [pid])
            continue
        if g['bemvindo']:
            base = g.get('msgBemvindo') or '👋 Bem-vindo(a) @user ao grupo *@grupo*!\nLeia as regras e fique à vontade.'
            txt = re.sub(r'@grupo', meta.get('subject') or 'grupo', re.sub(r'@user', '@' + num_of(pid), base, flags=re.I), flags=re.I)
            foto = foto_membro(pid) or foto_grupo(gid)
            enviar_com_foto(gid, txt, pid, foto)
            time.sleep(0.5)
        elif g['saida']:
            threading.Thread(target=foto_membro, args=(pid,), daemon=True).start()   # guarda a foto para o aviso de saída

def on_group_info(ev):
    try:
        gid = jid_str(getattr(ev, 'JID', None))
        autor = jid_str(getattr(ev, 'Sender', None))
        if not gid.endswith('@g.us'):
            return
        entrou = [jid_str(x) for x in (getattr(ev, 'Join', None) or [])]
        saiu = [jid_str(x) for x in (getattr(ev, 'Leave', None) or [])]
        if entrou:
            on_participantes(gid, 'add', entrou, autor)
        if saiu:
            on_participantes(gid, 'remove', saiu, autor)
        if getattr(ev, 'Promote', None) or getattr(ev, 'Demote', None):
            wa.esquecer_meta(gid)
    except Exception:
        log('Erro em evento de grupo:', traceback.format_exc())

# ---------------------------------------------------------------- Agendador
_tick_busy = [False]

def _algum_bot_online():
    return bool(wa_principal.conectado)

def _usar_bot(gid):
    _tl.wa = None
    return bool(wa_principal.conectado)

def tick():
    if _tick_busy[0] or not _algum_bot_online():
        return
    _tick_busy[0] = True
    try:
        now = agora_ms()
        for a in db['agendados']:
            if a['status'] != 'pendente' or a['ts'] > now:
                continue
            gg = db['grupos'].get(a['grupo'])
            if gg and (gg.get('silenciado') or sem_aluguel(gg)):
                continue
            if now - a['ts'] > 10 * 60000:
                a['status'] = 'perdido'; continue
            if not _usar_bot(a['grupo']):
                continue
            try:
                send(a['grupo'], a['texto']); a['status'] = 'enviado'; a['enviadoEm'] = now
            except Exception as e:
                a['tentativas'] = a.get('tentativas', 0) + 1
                if a['tentativas'] >= 5:
                    a['status'] = 'perdido'
                log('Falha ao enviar mensagem agendada:', e)
        donos_jid = (config['donos'][0] if config.get('donos') else config.get('numeroBot') or '')
        dm = donos_jid + '@s.whatsapp.net' if donos_jid else ''
        def nome_grupo(gid):
            try: return wa.meta(gid)['subject'] or gid
            except Exception: return gid
        for gid, g in list(db['grupos'].items()):
            if not g.get('exigeAluguel') or not g.get('aluguelAte', 0) > 0 or g.get('silenciado'):
                continue
            if not _usar_bot(gid):
                continue
            falta = g['aluguelAte'] - now
            try:
                if falta > 0 and not g.get('aluguelAviso') and g.get('aluguelTotal', 0) >= 10 * 60000 and falta <= min(3 * 86400000, g['aluguelTotal'] * 0.15):
                    g['aluguelAviso'] = True
                    send(gid, '⏳ *Aviso:* o aluguel do bot neste grupo termina em *%s* (%s).\nFale com o dono para renovar.%s'
                         % (fmt_dur(falta), fmt_local(g['aluguelAte']), ('\n\n' + config['planosTexto']) if config.get('planosTexto') else ''))
                    if dm and config.get('modoSeguro') is False:
                        send(dm, '⏳ O aluguel do grupo *%s* termina em %s (%s).' % (nome_grupo(gid), fmt_dur(falta), fmt_local(g['aluguelAte'])))
                elif falta <= 0 and not g.get('aluguelFim'):
                    g['aluguelFim'] = True
                    if -falta < 6 * 3600000:
                        send(gid, '⛔ *O aluguel do bot neste grupo terminou.*\nFale com o dono para renovar.%s' % (('\n\n' + config['planosTexto']) if config.get('planosTexto') else ''))
                        if dm and config.get('modoSeguro') is False:
                            send(dm, '⛔ O aluguel do grupo *%s* terminou. Para renovar, escreva lá: *.aluguel 30 dias*' % nome_grupo(gid))
            except Exception as e:
                log('Falha no aviso de aluguel', gid, e)
        hhmm, dk = hm_now(), date_key()
        for gid, g in list(db['grupos'].items()):
            s = g.get('agendaGrupo')
            if not s or g.get('silenciado') or sem_aluguel(g):
                continue
            if not _usar_bot(gid):
                continue
            muito = lambda t: bool(t) and t.get('dk') == dk and t.get('n', 0) >= 2
            if s.get('abrir') == hhmm and s.get('ultAbrir') != dk and not muito(s.get('tAbrir')):
                try:
                    wa.fechar_grupo(gid, False); s['ultAbrir'] = dk
                    try: send(gid, msg_grupo_aberto_agenda(s))
                    except Exception: pass
                    enviar_sticker(gid, 'abrir')
                except Exception as e:
                    t = s.get('tAbrir') or {}
                    s['tAbrir'] = {'dk': dk, 'n': (t.get('n', 0) if t.get('dk') == dk else 0) + 1}
                    log('Falha ao abrir', gid, e)
            if s.get('fechar') == hhmm and s.get('ultFechar') != dk and not muito(s.get('tFechar')):
                try:
                    wa.fechar_grupo(gid, True); s['ultFechar'] = dk
                    try: send(gid, msg_grupo_fechado_agenda(s))
                    except Exception: pass
                    enviar_sticker(gid, 'fechar')
                except Exception as e:
                    t = s.get('tFechar') or {}
                    s['tFechar'] = {'dk': dk, 'n': (t.get('n', 0) if t.get('dk') == dk else 0) + 1}
                    log('Falha ao fechar', gid, e)
        save()
    except Exception as e:
        log('Erro no agendador:', e)
    finally:
        _tl.wa = None
        _tick_busy[0] = False

def loop_agendador():
    while True:
        time.sleep(15)
        try:
            tick()
        except Exception:
            log('Erro no agendador:', traceback.format_exc())

# ---------------------------------------------------------------- Arranque
_pool = ThreadPoolExecutor(max_workers=2 if SESSAO_NUM else 4)   # poucos fios: alguns planos só deixam 50 processos
_chat_locks = {}
_chat_locks_lock = threading.Lock()

def _trabalho(ev):
    m = normalizar(ev)
    if m is None:
        return
    with _chat_locks_lock:
        lk = _chat_locks.setdefault(m.chat, threading.Lock())
    with lk:
        try:
            on_message(m)
        except Exception:
            log('Erro a tratar mensagem:', traceback.format_exc())

ULTIMO_CODIGO = []

def parear_por_numero(client):
    """Pede ao WhatsApp o código de 8 letras para ligar o bot (Aparelhos ligados → Ligar com número de telefone)."""
    num = re.sub(r'\D', '', str(config.get('numeroBot') or ''))
    if not num:
        return
    time.sleep(6)
    if db_registada(SESSAO_FILE):
        return          # já emparelhado: nunca pede código de novo
    for i in range(8 if SESSAO_NUM else 6):
        if wa.conectado:
            return
        try:
            codigo = client.PairPhone(num, True)
            codigo = str(codigo)
            ULTIMO_CODIGO.append(codigo)
            log('═══════════════════════════════════════')
            log('🔑 CÓDIGO DE EMPARELHAMENTO: %s' % codigo)
            log('No WhatsApp do número %s: Aparelhos ligados → Ligar um aparelho → Ligar com número de telefone → escreva o código.' % num)
            log('═══════════════════════════════════════')
            try:
                with open(os.path.join(BASE, 'codigo_pareamento.txt'), 'w', encoding='utf8') as f:
                    f.write(codigo + '\n')
            except Exception:
                pass
            return
        except Exception as e:
            log('Pedido de código (tentativa %d): %s' % (i + 1, e))
            time.sleep(5 if SESSAO_NUM else 6)

def main():
    load_all()
    log('🐍 Bot de grupos WhatsApp (Python) a arrancar…')
    if not NEONIZE_OK:
        log('❌ A biblioteca neonize não carregou: %s' % NEONIZE_ERRO)
        log('Confirme que o requirements.txt tem a linha "neonize" e que a instalação terminou sem erros.')
        while True:
            time.sleep(60)
    if not config.get('numeroBot'):
        log('⚠️ Falta o número do bot. Ponha "numeroBot": "258XXXXXXXXX" no config.json (ou a variável BOT_NUMERO).')
    if not config.get('donos'):
        log('⚠️ Falta o dono. Ponha "donos": ["258XXXXXXXXX"] no config.json (ou a variável BOT_DONO).')
    if not os.path.exists(CONFIG_FILE):
        save_config()
    threading.Thread(target=loop_agendador, daemon=True).start()
    limpar_core()
    apk_iniciar()
    instalar_saida_segura()
    if SESSAO_NUM:                      # este processo é uma sessão (número de cliente)
        wa_principal.num_sessao = SESSAO_NUM
        threading.Thread(target=_filho_vigia, daemon=True).start()
    else:                               # bot principal: mantém as sessões extra ligadas, cada uma no seu processo
        threading.Thread(target=sess_restaurar, daemon=True).start()
        threading.Thread(target=sess_vigia, daemon=True).start()
        threading.Thread(target=ipc_servir, daemon=True).start()

    client = NewClient(SESSAO_FILE)
    wa.client = client

    # Não desenha o código QR (enchia os registos e escondia o código de 8 letras).
    def _sem_qr(c, dados):
        if ULTIMO_CODIGO:
            log('🔑 CÓDIGO DE EMPARELHAMENTO: %s' % ULTIMO_CODIGO[-1])
        else:
            log('⏳ À espera do código de emparelhamento...')
    client.qr(_sem_qr)

    @client.event(ConnectedEv)
    def _ligado(c, ev):
        if sess_eh_cliente(c):
            return
        wa.conectado = True
        wa_principal.estavel_desde = time.time()
        wa.descobrir_me()
        log('✅ Bot online como %s' % (wa.me_phone or config.get('numeroBot')))

    @client.event(DisconnectedEv)
    def _desligado(c, ev):
        if sess_eh_cliente(c):
            return
        wa.conectado = False
        wa_principal.estavel_desde = 0
        log('⚠️ Ligação perdida; a reconectar…')

    @client.event(MessageEv)
    def _mensagem(c, ev):
        if sess_eh_cliente(c):
            return
        _pool.submit(_trabalho, ev)

    if GroupInfoEv is not None:
        @client.event(GroupInfoEv)
        def _grupo(c, ev):
            _pool.submit(on_group_info, ev)

    if SESSAO_NUM and LoggedOutEv is not None:
        @client.event(LoggedOutEv)
        def _fora(c, ev):
            log('ℹ️ A pessoa terminou a sessão no WhatsApp.')
            try:
                with open(os.path.join(BASE, 'deslogado.flag'), 'w') as f:
                    f.write('1')
            except Exception:
                pass
            time.sleep(1)
            os._exit(0)

    threading.Thread(target=parear_por_numero, args=(client,), daemon=True).start()

    espera = 5
    while True:
        try:
            client.connect()
            while True:       # se connect() não bloquear, ficamos aqui à espera
                time.sleep(30)
        except KeyboardInterrupt:
            break
        except Exception:
            log('Erro na ligação:', traceback.format_exc())
            wa.conectado = False
            time.sleep(espera)
            espera = min(espera * 2, 120)

if __name__ == '__main__':
    main()
