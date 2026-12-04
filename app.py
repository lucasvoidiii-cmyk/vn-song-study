import streamlit as st
from youtube_transcript_api import YouTubeTranscriptApi
from anthropic import Anthropic
import csv
import hashlib
import html
import io
import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

# ─────────────────────────────────────────────
# 1. 스마트폰 화면 기본 설정
# ─────────────────────────────────────────────
st.set_page_config(
    page_title="노래방 노래 학습기",
    page_icon="🎵",
    layout="centered",
    initial_sidebar_state="collapsed",
)

st.markdown("""
<style>
header[data-testid="stHeader"] {display: none;}
footer {visibility: hidden;}
.block-container {
    padding-top: 0.8rem; padding-bottom: 4rem;
    padding-left: 0.8rem; padding-right: 0.8rem;
    max-width: 720px;
}
h1, h2, h3 {line-height: 1.3;}
.app-title {font-size: 1.45rem; font-weight: 800; margin: 0.2rem 0 0.1rem 0;}
.app-sub {font-size: 0.85rem; opacity: 0.7; margin-bottom: 0.6rem;}
.stButton>button, .stDownloadButton>button {
    min-height: 3rem; font-size: 1.05rem; font-weight: 700; border-radius: 12px;
}
/* 입력칸 글자 16px 이상: 아이폰에서 입력할 때 화면이 자동 확대되는 현상 방지 */
input, textarea, select {font-size: 16px !important;}
button[data-baseweb="tab"] {padding: 0.4rem 0.55rem; font-size: 0.95rem;}
.lyric {padding: 0.65rem 0.2rem; border-bottom: 1px solid rgba(128,128,128,0.25);}
.lyric .orig {font-weight: 700; line-height: 1.45;}
.lyric .pron {opacity: 0.7; margin-top: 0.15rem; line-height: 1.4;}
.lyric .ko {margin-top: 0.15rem; line-height: 1.45;}
.word-card {padding: 0.6rem 0.75rem; border: 1px solid rgba(128,128,128,0.3);
            border-radius: 12px; margin-bottom: 0.5rem;}
.word-card .w {font-size: 1.2rem; font-weight: 800;}
.word-card .p {opacity: 0.7; font-size: 0.95rem; margin-left: 0.3rem;}
.word-card .m {margin-top: 0.2rem;}
.word-card .e {opacity: 0.75; font-size: 0.9rem; margin-top: 0.2rem;}
.word-card .s {opacity: 0.5; font-size: 0.75rem; margin-top: 0.2rem;}
</style>
""", unsafe_allow_html=True)

APP_VERSION = "2026-12-04 v4"   # 앱을 고칠 때마다 바꿉니다. 화면 맨 아래에 표시됩니다.


# ─────────────────────────────────────────────
# PC(데스크탑) 모드: 앱 창이 모두 닫히면 서버도 스스로 종료
#   실행기(start_app.bat)가 KARAOKE_DESKTOP=1 을 넣어 줄 때만 동작합니다. (클라우드에서는 동작하지 않음)
# ─────────────────────────────────────────────
DESKTOP_IDLE_SECONDS = 15   # 열린 창이 하나도 없는 상태가 이 시간 이상 계속되면 종료 (새로고침 정도는 괜찮음)


@st.cache_resource
def start_desktop_watchdog():
    import threading
    import time
    from streamlit.runtime import Runtime

    def watch():
        seen_window, idle = False, 0
        while True:
            time.sleep(3)
            try:
                open_windows = Runtime.instance()._session_mgr.num_active_sessions()
            except Exception:
                continue
            if open_windows > 0:
                seen_window, idle = True, 0
            elif seen_window:
                idle += 3
                if idle >= DESKTOP_IDLE_SECONDS:
                    os._exit(0)

    threading.Thread(target=watch, daemon=True, name="desktop-watchdog").start()
    return True


if os.environ.get("KARAOKE_DESKTOP") == "1":
    start_desktop_watchdog()

st.markdown('<div class="app-title">🎵 노래방 노래 학습기</div>', unsafe_allow_html=True)
st.markdown('<div class="app-sub">노래를 들으며 가사·발음·해석·단어·문법을 한 번에</div>', unsafe_allow_html=True)


# ─────────────────────────────────────────────
# 2. 언어 분류 (노래 목록·단어장·분석 방식이 언어별로 나뉩니다)
# ─────────────────────────────────────────────
LANGS = {
    "ko": {
        "label": "🇰🇷 한국어", "ui": "한국어", "name": "한국어",
        "subs": ["ko"],
        "note": "",
        "example": "오늘도 너를 생각하며\n이 노래를 불러",
    },
    "vi": {
        "label": "🇻🇳 베트남어", "ui": "베트남어", "name": "베트남어",
        "subs": ["vi"],
        "note": "베트남어 원문은 성조 부호를 정확히 표기하세요.",
        "example": "Hôm nay trời đẹp quá\nEm hát cho anh nghe",
    },
    "ja": {
        "label": "🇯🇵 일본어", "ui": "일본어", "name": "일본어",
        "subs": ["ja"],
        "note": "일본어 원문은 한자·가나를 그대로 쓰고, 한자 읽기는 한글 발음에 반영하세요.",
        "example": "今日も君を思いながら\nこの歌を歌う",
    },
    "en": {
        "label": "🇺🇸 영어", "ui": "영어", "name": "영어",
        "subs": ["en", "en-US", "en-GB"],
        "note": "한글 발음은 노래로 부를 때의 실제 발음(연음 포함)에 가깝게 적으세요.",
        "example": "I walk along the quiet road\nAnd sing this song for you",
    },
    "es": {
        "label": "🇲🇽 멕시코어", "ui": "멕시코어", "name": "스페인어(멕시코)",
        "subs": ["es-MX", "es-419", "es"],
        "note": "멕시코 스페인어 기준으로 분석하고, 한글 발음도 멕시코식 발음 기준으로 적으세요. 멕시코 특유의 표현이면 따로 알려 주세요.",
        "example": "Hoy canto con el corazón\nPor ti, mi amor",
    },
}
DEFAULT_LANG = "ko"


def lang_of(record):
    """언어 정보가 없는 예전 기록은 베트남어로 간주 (처음 만든 앱이 베트남어 전용이었기 때문)"""
    return record.get("lang") or "vi"


# ─────────────────────────────────────────────
# 3. 설정값 읽기 (secrets → 환경변수)
# ─────────────────────────────────────────────
def read_secret(name):
    try:
        value = st.secrets.get(name)
    except Exception:
        value = None
    return value or os.environ.get(name)


# 앱 비밀번호: 맞는 비밀번호를 주소(?pw=...)에 넣어 두므로, 그 상태로 홈 화면에 추가하면 다음부터 바로 열립니다.
app_password = read_secret("APP_PASSWORD")
if app_password and not st.session_state.get("unlocked"):
    if st.query_params.get("pw") == app_password:
        st.session_state.unlocked = True
    else:
        entered = st.text_input("🔒 앱 비밀번호", type="password")
        remember = st.checkbox("이 기기에서 비밀번호 기억하기 (홈 화면 추가 전에 체크)", value=True)
        if entered and entered == app_password:
            st.session_state.unlocked = True
            if remember:
                st.query_params["pw"] = entered
            st.rerun()
        elif entered:
            st.error("비밀번호가 맞지 않습니다.")
        st.stop()

saved_api_key = read_secret("ANTHROPIC_API_KEY")

MODEL_OPTIONS = {
    "Opus 5.5 · medium (정확도 우선, 비용 약 2배)": ("claude-opus-5-5", "medium"),
    "Sonnet 5.5 · medium (빠르고 저렴)": ("claude-sonnet-5-5", "medium"),
}

with st.expander("⚙️ 설정", expanded=not saved_api_key):
    if saved_api_key:
        api_key = saved_api_key
        st.caption("🔑 저장된 Claude API Key를 사용 중입니다.")
    else:
        api_key = st.text_input("🔑 Claude API Key", type="password", placeholder="sk-ant-...")
        st.caption("매번 입력하지 않으려면 secrets에 ANTHROPIC_API_KEY를 저장하세요.")
    model_label = st.selectbox("🤖 분석 모델", list(MODEL_OPTIONS.keys()), index=0)
    model_id, effort = MODEL_OPTIONS[model_label]


# ─────────────────────────────────────────────
# 4. 저장소 (단어장 + 분석한 노래)
#    - secrets에 Firebase 설정이 있으면 Firestore에 저장 (클라우드에서도 영구 보관)
#    - 없으면 app.py 옆의 파일에 저장
# ─────────────────────────────────────────────
def doc_id(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:20]


class LocalStore:
    name = "이 서버의 파일"

    def __init__(self):
        base = Path(__file__).parent
        self.vocab_path = base / "vocab_book.json"
        self.songs_path = base / "songs.json"

    def _read(self, path, default):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default

    def _write(self, path, data):
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def load_words(self):
        return self._read(self.vocab_path, {"words": {}}).get("words", {})

    def add_words(self, entries):
        data = self._read(self.vocab_path, {"words": {}})
        data.setdefault("words", {}).update(entries)
        self._write(self.vocab_path, data)

    def delete_words(self, keys):
        data = self._read(self.vocab_path, {"words": {}})
        for k in keys:
            data.get("words", {}).pop(k, None)
        self._write(self.vocab_path, data)

    def list_songs(self):
        songs = self._read(self.songs_path, {})
        return [{"id": k, "title": v.get("title", ""), "saved_at": v.get("saved_at", ""), "lang": lang_of(v)}
                for k, v in songs.items()]

    def all_songs(self):
        return self._read(self.songs_path, {})

    def load_song(self, song_id):
        return self._read(self.songs_path, {}).get(song_id)

    def save_song(self, song_id, record):
        songs = self._read(self.songs_path, {})
        songs[song_id] = record
        self._write(self.songs_path, songs)

    def save_songs(self, records):
        songs = self._read(self.songs_path, {})
        songs.update(records)
        self._write(self.songs_path, songs)

    def delete_song(self, song_id):
        songs = self._read(self.songs_path, {})
        songs.pop(song_id, None)
        self._write(self.songs_path, songs)


FS_TIMEOUT = 20   # Firebase 응답을 기다리는 최대 시간(초)


class FirestoreStore:
    name = "Firebase (클라우드)"

    def __init__(self, cred_dict, app_name="[DEFAULT]"):
        import firebase_admin
        from firebase_admin import credentials, firestore
        try:
            app = firebase_admin.get_app(app_name)
        except ValueError:
            # 키가 바뀌면 새 이름으로 따로 연결합니다 (같은 이름으로는 두 번 초기화할 수 없음)
            app = firebase_admin.initialize_app(credentials.Certificate(cred_dict), name=app_name)
        self.db = firestore.client(app)
        self.vocab = self.db.collection("vocab")
        self.songs = self.db.collection("songs")

    def load_words(self):
        words = {}
        for d in self.vocab.stream(timeout=FS_TIMEOUT):
            v = d.to_dict()
            words[v.pop("key")] = v
        return dict(sorted(words.items(), key=lambda kv: kv[1].get("added_at", "")))

    def add_words(self, entries):
        items = list(entries.items())
        for i in range(0, len(items), 400):          # Firestore 일괄 쓰기 한도(500) 이내로 나눠 저장
            batch = self.db.batch()
            for key, v in items[i:i + 400]:
                batch.set(self.vocab.document(doc_id(key)), {**v, "key": key})
            batch.commit(timeout=FS_TIMEOUT)

    def delete_words(self, keys):
        for key in keys:
            self.vocab.document(doc_id(key)).delete(timeout=FS_TIMEOUT)

    def list_songs(self):
        out = []
        for d in self.songs.select(["title", "saved_at", "lang"]).stream(timeout=FS_TIMEOUT):
            v = d.to_dict() or {}
            out.append({"id": d.id, "title": v.get("title"), "saved_at": v.get("saved_at"), "lang": lang_of(v)})
        return out

    @staticmethod
    def _to_record(raw):
        record = dict(raw)
        record["data"] = json.loads(record.pop("data_json", "{}"))   # 중첩 목록은 JSON 문자열로 보관
        return record

    def all_songs(self):
        return {d.id: self._to_record(d.to_dict()) for d in self.songs.stream(timeout=FS_TIMEOUT)}

    def load_song(self, song_id):
        d = self.songs.document(song_id).get(timeout=FS_TIMEOUT)
        return self._to_record(d.to_dict()) if d.exists else None

    @staticmethod
    def _to_doc(record):
        rec = {k: v for k, v in record.items() if k != "data"}
        rec["data_json"] = json.dumps(record.get("data", {}), ensure_ascii=False)
        return rec

    def save_song(self, song_id, record):
        self.songs.document(song_id).set(self._to_doc(record), timeout=FS_TIMEOUT)

    def save_songs(self, records):
        items = list(records.items())
        for i in range(0, len(items), 100):          # 노래 문서는 크므로 작게 나눠 저장
            batch = self.db.batch()
            for sid, rec in items[i:i + 100]:
                batch.set(self.songs.document(sid), self._to_doc(rec))
            batch.commit(timeout=FS_TIMEOUT)

    def delete_song(self, song_id):
        self.songs.document(song_id).delete(timeout=FS_TIMEOUT)


def firebase_credentials():
    """Firebase 서비스 계정 정보: FIREBASE_SERVICE_ACCOUNT(JSON 통째로) 또는 [firebase] 표.
    반환값: (자격 정보 dict 또는 None, 오류 메시지 또는 None)"""
    raw = read_secret("FIREBASE_SERVICE_ACCOUNT")
    if raw:
        if isinstance(raw, str):
            text = raw.lstrip("\ufeff")                 # 메모장이 붙이는 보이지 않는 문자(BOM) 제거
            start, end = text.find("{"), text.rfind("}")
            if start == -1 or end < start or '"private_key"' not in text:   # 안내 문구만 남아 있는 경우 포함
                preview = text.strip().splitlines()[0][:30] if text.strip() else "(비어 있음)"
                return None, ("FIREBASE_SERVICE_ACCOUNT에 Firebase 키(JSON) 내용이 없습니다. "
                              f"지금 들어 있는 값의 시작: '{preview}'. "
                              "Firebase에서 받은 JSON 파일 내용 전체({ 부터 } 까지)를 붙여넣었는지 확인하세요.")
            try:
                cred = json.loads(text[start:end + 1])   # JSON 앞뒤에 다른 글자가 섞여 있어도 JSON 부분만 사용
            except json.JSONDecodeError as e:
                return None, (f"FIREBASE_SERVICE_ACCOUNT의 JSON 형식이 올바르지 않습니다 ({e}). "
                              "JSON 파일 내용을 일부만 복사했거나, 붙여넣는 중에 글자가 바뀌었을 수 있습니다.")
        else:
            cred = dict(raw)
    else:
        try:
            table = st.secrets.get("firebase")
        except Exception:
            table = None
        if not table:
            return None, None
        cred = dict(table)

    missing = [k for k in ("type", "project_id", "private_key", "client_email") if not cred.get(k)]
    if missing:
        return None, f"서비스 계정 정보에 빠진 항목이 있습니다: {', '.join(missing)}"
    if cred.get("type") != "service_account":
        return None, "type 값이 service_account가 아닙니다. Firebase '서비스 계정' 키 파일인지 확인해 주세요."
    cred["private_key"] = cred["private_key"].replace("\\n", "\n")
    return cred, None


@st.cache_resource
def get_store(cred_json):
    """저장소를 만듭니다. 설정(키)이 바뀌면 cred_json이 달라지므로 서버를 껐다 켜지 않아도 새로 만들어집니다.
    반환값: (저장소, 오류 메시지 또는 None)"""
    if cred_json:
        try:
            name = "fb-" + hashlib.sha1(cred_json.encode("utf-8")).hexdigest()[:12]
            return FirestoreStore(json.loads(cred_json), app_name=name), None
        except Exception as e:
            return LocalStore(), f"Firebase 연결 실패: {type(e).__name__}: {e}"
    return LocalStore(), None


def using_firestore():
    """Streamlit은 화면이 바뀔 때마다 코드를 다시 실행해 클래스를 새로 만듭니다.
    보관(cache)된 저장소 객체는 처음 실행 때의 클래스로 만들어졌으므로 isinstance로 비교하면 틀립니다.
    그래서 Firestore 연결 객체(db)가 있는지로 판별합니다."""
    return getattr(store, "db", None) is not None


def test_store_connection():
    """실제로 쓰고, 읽고, 지워 보는 연결 시험. 반환값: (성공 여부, 메시지)"""
    if not using_firestore():
        return False, "Firebase 설정이 없어 서버 파일에 저장 중입니다."
    try:
        ref = store.db.collection("_connection_test").document("ping")
        stamp = datetime.now().isoformat()
        ref.set({"at": stamp}, timeout=FS_TIMEOUT)
        ok = ref.get(timeout=FS_TIMEOUT).to_dict().get("at") == stamp
        ref.delete(timeout=FS_TIMEOUT)
        return ok, "Firebase 읽기·쓰기 시험에 성공했습니다." if ok else "쓴 값을 다시 읽지 못했습니다."
    except Exception as e:
        hint, text = "", str(e)
        if "NotFound" in type(e).__name__ or "does not exist" in text:
            hint = " → Firestore 데이터베이스를 아직 만들지 않았을 수 있습니다. 가이드 1단계를 확인하세요."
        elif "PermissionDenied" in type(e).__name__ or "403" in text:
            hint = " → Cloud Firestore API가 꺼져 있거나 서비스 계정 권한이 부족합니다."
        return False, f"{type(e).__name__}: {text[:300]}{hint}"


# 설정 확인은 화면을 열 때마다 새로 합니다 (설정 파일을 고치면 바로 반영되도록)
_cred, _cred_err = firebase_credentials()
store, _store_err = get_store(json.dumps(_cred, sort_keys=True) if _cred else "")
st.session_state["store_error"] = _cred_err or _store_err
if st.session_state.get("store_error"):
    st.warning("⚠️ Firebase에 연결하지 못해 서버 파일에 임시 저장 중입니다. 맨 아래 '💾 저장 위치'에서 원인을 확인하세요.")


@st.cache_data(ttl=300, show_spinner=False)
def cached_words():
    return store.load_words()


@st.cache_data(ttl=300, show_spinner=False)
def cached_songs():
    return sorted(store.list_songs(), key=lambda s: s.get("saved_at") or "", reverse=True)


def refresh_cache():
    cached_words.clear()
    cached_songs.clear()


# ─────────────────────────────────────────────
# 5. 유튜브 관련 함수
# ─────────────────────────────────────────────
def extract_video_id(url):
    url = url.strip()
    pattern = r'(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([0-9A-Za-z_-]{11})(?![0-9A-Za-z_-])'
    match = re.search(pattern, url)
    if match:
        return match.group(1)
    if re.fullmatch(r'[0-9A-Za-z_-]{11}', url):
        return url
    return None


def to_watch_url(video_id):
    return f"https://www.youtube.com/watch?v={video_id}"


def get_video_title(video_id):
    """유튜브 공개 oEmbed로 영상 제목을 가져옵니다. 실패하면 None."""
    try:
        q = urllib.parse.urlencode({"url": to_watch_url(video_id), "format": "json"})
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?{q}", timeout=5) as r:
            return json.loads(r.read().decode("utf-8")).get("title")
    except Exception:
        return None


NOISE_LINE = re.compile(r'^\s*[\[\(（♪].*[\]\)）♪]\s*$')

TRANSCRIPT_ERROR_MESSAGES = {
    "TranscriptsDisabled": "이 영상은 자막 기능이 꺼져 있습니다.",
    "NoTranscriptFound": "이 영상에서 사용할 수 있는 자막을 찾지 못했습니다.",
    "VideoUnavailable": "영상을 열 수 없습니다. 비공개·삭제 영상인지 확인해 주세요.",
    "VideoUnplayable": "재생이 제한된 영상이라 자막을 가져올 수 없습니다.",
    "AgeRestricted": "연령 제한 영상이라 자막을 가져올 수 없습니다.",
    "InvalidVideoId": "영상 ID가 올바르지 않습니다.",
    "RequestBlocked": "유튜브가 현재 서버의 자막 요청을 차단했습니다. (클라우드 서버에서 자주 발생) 가사를 직접 붙여넣어 주세요.",
    "IpBlocked": "유튜브가 현재 서버의 IP를 차단했습니다. (클라우드 서버에서 자주 발생) 가사를 직접 붙여넣어 주세요.",
}


BLOCKED_ERRORS = {"RequestBlocked", "IpBlocked"}


def proxy_settings():
    """secrets에서 프록시 설정을 읽습니다.
    ① Webshare(권장): WEBSHARE_PROXY_USERNAME, WEBSHARE_PROXY_PASSWORD, (선택) WEBSHARE_PROXY_COUNTRIES = "kr,vn,jp"
    ② 그 밖의 프록시: PROXY_HTTP_URL, PROXY_HTTPS_URL
    반환값: (프록시 설정 객체 또는 None, 설명 문구)"""
    user, pw = read_secret("WEBSHARE_PROXY_USERNAME"), read_secret("WEBSHARE_PROXY_PASSWORD")
    if user and pw:
        from youtube_transcript_api.proxies import WebshareProxyConfig
        countries = [c.strip().lower() for c in str(read_secret("WEBSHARE_PROXY_COUNTRIES") or "").split(",") if c.strip()]
        cfg = WebshareProxyConfig(proxy_username=user, proxy_password=pw,
                                  filter_ip_locations=countries or None)
        return cfg, "Webshare 회전 프록시" + (f" ({', '.join(countries)})" if countries else "")
    http_url, https_url = read_secret("PROXY_HTTP_URL"), read_secret("PROXY_HTTPS_URL")
    if http_url or https_url:
        from youtube_transcript_api.proxies import GenericProxyConfig
        return GenericProxyConfig(http_url=http_url, https_url=https_url or http_url), "직접 지정한 프록시"
    return None, ""


def get_transcript(video_id, lang, proxy_config=None):
    """노래 언어의 자막을 우선 찾습니다. 반환값: (자막 텍스트, 언어 코드, 오류 메시지, 오류 종류)"""
    try:
        transcript_list = YouTubeTranscriptApi(proxy_config=proxy_config).list(video_id)
        try:
            transcript = transcript_list.find_transcript(LANGS[lang]["subs"])
        except Exception:
            available = list(transcript_list)
            if not available:
                raise
            transcript = available[0]

        lines = []
        for item in transcript.fetch():
            text = item.text if hasattr(item, 'text') else item.get('text', '')
            text = text.replace("\n", " ").strip()
            if text and not NOISE_LINE.match(text):
                lines.append(text)
        if not lines:
            return None, None, "자막은 있지만 가사 내용이 비어 있습니다.", "Empty"
        return "\n".join(lines), transcript.language_code, None, None
    except Exception as e:
        kind = type(e).__name__
        friendly = TRANSCRIPT_ERROR_MESSAGES.get(kind)
        return None, None, friendly or f"{kind}: {str(e)[:300]}", kind


PROXY_MODES = {
    "auto": "막히면 프록시로 다시 시도 (권장)",
    "always": "처음부터 프록시 사용",
    "off": "프록시 사용 안 함",
}


def fetch_transcript(video_id, lang, mode):
    """선택한 방식대로 자막을 가져옵니다. 반환값: (자막, 언어 코드, 오류 메시지, 사용한 경로 설명)"""
    proxy_cfg, proxy_desc = proxy_settings()
    if mode == "always" and proxy_cfg:
        text, code, err, _ = get_transcript(video_id, lang, proxy_cfg)
        return text, code, err, proxy_desc

    text, code, err, kind = get_transcript(video_id, lang)
    if text or mode == "off" or not proxy_cfg or kind not in BLOCKED_ERRORS:
        return text, code, err, "직접 연결"
    # 직접 연결이 막혔을 때만 프록시로 한 번 더 시도 (프록시 사용량 절약)
    text, code, err2, _ = get_transcript(video_id, lang, proxy_cfg)
    return text, code, (err2 if not text else None), f"직접 연결 차단 → {proxy_desc}"


# ─────────────────────────────────────────────
# 6. 단어장 등록 로직 (언어별로 따로 관리)
# ─────────────────────────────────────────────
PUNCT = " \t\r\n.,!?;:…\"'“”‘’()[]{}-–—~·♪¡¿「」『』、。！？"


def normalize_word(word):
    """같은 단어 판별용: 유니코드 표기 통일 + 소문자 + 앞뒤 문장부호 제거 (성조·악센트가 다르면 다른 단어)"""
    word = unicodedata.normalize("NFC", str(word)).strip(PUNCT).lower()
    return re.sub(r"\s+", " ", word)


def word_key(lang, word):
    """언어가 다르면 철자가 같아도 다른 단어로 취급 (예: 베트남어 'a'와 스페인어 'a')"""
    return f"{lang}:{normalize_word(word)}"


def words_of(words, lang):
    return {k: v for k, v in words.items() if (v.get("lang") or "vi") == lang}


def register_words(vocab_items, source_label, lang):
    """새 단어만 단어장에 등록. 반환값: (새 단어 목록, 이미 있던 단어 목록)"""
    words = store.load_words()           # 등록할 때는 항상 최신 단어장을 직접 확인
    new_entries, new_items, known_items = {}, [], []
    seen = set()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    for item in vocab_items:
        if not isinstance(item, dict) or not item.get("word"):
            continue
        key = word_key(lang, item["word"])
        if key == f"{lang}:" or key in seen:
            continue
        seen.add(key)
        if key in words:
            known_items.append(words[key])
        else:
            entry = {
                "word": str(item.get("word", "")).strip(PUNCT.replace("'", "").replace("’", "")) or str(item.get("word", "")).strip(),
                "pronunciation": item.get("pronunciation", ""),
                "meaning": item.get("meaning", ""),
                "example": item.get("example", ""),
                "source": source_label,
                "added_at": now,
                "lang": lang,
            }
            new_entries[key] = entry
            new_items.append(entry)

    if new_entries:
        store.add_words(new_entries)
        refresh_cache()
    return new_items, known_items


MAX_KNOWN_IN_PROMPT = 3000


def known_words_for_prompt(lang):
    return [v["word"] for v in list(words_of(cached_words(), lang).values())[-MAX_KNOWN_IN_PROMPT:]]


# ─────────────────────────────────────────────
# 7. Claude 분석 (언어별 프롬프트)
# ─────────────────────────────────────────────
MAX_INPUT_CHARS = 12000

JSON_SHAPE = """
    {{
      "summary": "노래 배경, 분위기 및 전체 내용 요약 (한국어 3~4문장)",
      "lyrics_translation": [
        {{"orig": "원문 가사 한 줄", "pron": "{pron_desc}", "ko": "{ko_desc}"}}
      ],
      "vocabulary": [
        {{"word": "단어 또는 표현", "pronunciation": "{pron_desc}", "meaning": "한국어 뜻", "example": "짧은 예문 (한국어 해석)"}}
      ],
      "grammar": [
        {{"pattern": "핵심 문법 또는 관용 표현", "explanation": "쉬운 설명 (2문장 이내)", "usage": "활용 예문 (+ 한국어 해석)"}}
      ]
    }}
"""


def build_prompt(text, source_info, known_words, lang):
    info = LANGS[lang]
    known_text = ", ".join(known_words) if known_words else "(없음)"
    common_tail = f"""
    [공통 규칙]
    - 반드시 아래의 순수 JSON 형식으로만 응답하세요. 마크다운 코드블록(```json)이나 다른 설명은 절대 붙이지 마세요.
    - JSON 문자열 안에서 큰따옴표(")는 반드시 \\" 로 이스케이프하세요.
    - 입력된 가사가 대부분 {info['name']}가 아니면 원문을 추측해서 만들지 말고, orig 칸에는 입력된 원문을 그대로 적으세요.
    - 아래 [이미 학습한 단어] 목록에 있는 단어는 vocabulary에서 제외하세요.
"""
    if lang == "ko":
        rules = """
    당신은 노래방에서 한국 노래를 잘 부르도록 돕는 보컬 코치입니다.
    학습자는 1966년생 한국인입니다. 일반 한국어, 한자어, 관용 표현, 쉬운 영어 단어는 모두 알고 있습니다.
    [작성 규칙]
    1. lyrics_translation에는 가사를 한 줄씩 나누어 orig에 원문만 담으세요. pron과 ko는 항상 빈 문자열로 두세요.
    2. vocabulary에는 최근(2010년대 이후) 생긴 유행어·신조어·줄임말·인터넷 말투만 담으세요.
       가사 속 영어 부분도 같은 기준입니다. 일반 영어 단어는 빼고, 줄임말·생략형(예: 'cause, gonna)·속어·새 유행어만 담으세요.
       - word: 가사에 나온 형태, pronunciation: 빈 문자열
       - meaning: 뜻과 함께 어떤 상황에서 쓰는 말인지 1~2문장으로 쉽게
       - example: 가사 속 해당 구절
       - 해당하는 말이 없으면 vocabulary는 빈 목록 []으로 두세요. 억지로 채우지 마세요.
    3. grammar에는 부르기 어려운 구간과 그 요령을 3~5개 담으세요.
       - pattern: 어려운 구간의 가사 일부
       - explanation: 왜 어려운지와 부르는 요령 (호흡 위치, 박자, 고음 처리, 빠른 랩·발음, 영어 가사 발음 등)
       - usage: 혼자 연습하는 방법 한 가지
"""
        shape = """
    {{
      "summary": "노래 배경, 분위기, 곡의 전체 느낌과 노래방에서 부를 때의 핵심 포인트 (한국어 3~4문장)",
      "lyrics_translation": [
        {{"orig": "원문 가사 한 줄", "pron": "", "ko": ""}}
      ],
      "vocabulary": [
        {{"word": "유행어·신조어·줄임말", "pronunciation": "", "meaning": "뜻과 쓰이는 상황", "example": "가사 속 구절"}}
      ],
      "grammar": [
        {{"pattern": "어려운 구간의 가사", "explanation": "어려운 이유와 부르는 요령", "usage": "연습 방법"}}
      ]
    }}
""".format()
    else:
        rules = f"""
    당신은 한국인에게 {info['name']} 노래와 표현을 쉽게 가르쳐주는 전문 튜터입니다.
    한국어 화자가 노래를 따라 부르고 이해하기 좋게 분석해 주세요. {info['note']}
    [작성 규칙]
    1. lyrics_translation에는 가사를 한 줄씩 나누어 원문, 한글 발음 표기, 자연스러운 한국어 의역을 담으세요.
    2. vocabulary에는 가사에 나오는 모든 단어를 빠짐없이 처음 나오는 순서대로 담으세요.
       - 단위는 의미 단위 단어입니다. 함께 쓰여 하나의 뜻을 이루는 표현은 하나로 묶으세요.
       - 같은 단어는 한 번만 넣으세요. word에는 가사에 나온 형태를 쓰고, 기본형이 다르면 meaning에 함께 적으세요.
       - example은 짧게, 가능하면 가사 속 구절을 활용하세요.
    3. grammar는 가장 중요한 3~5개만 엄선하고 한국어 문법과 비교해 2문장 이내로 설명하세요.
"""
        shape = JSON_SHAPE.format(pron_desc="한글 발음 표기", ko_desc="자연스러운 한국어 해석")

    return f"""
    다음은 학습할 {info['name']} 노래의 내용({source_info})입니다.
{rules}
{common_tail}
{shape}
    [이미 학습한 단어]
    {known_text}

    [분석할 내용]
    {text[:MAX_INPUT_CHARS]}
    """


def parse_json_response(raw_text):
    start, end = raw_text.find("{"), raw_text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("응답에서 JSON을 찾지 못했습니다.")
    data = json.loads(raw_text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("응답 형식이 올바르지 않습니다.")
    return data


def analyze_with_claude(text, source_info, known_words, lang):
    client = Anthropic(api_key=api_key)
    prompt = build_prompt(text, source_info, known_words, lang)
    # 생각 토큰도 max_tokens에 포함되므로 한도를 넉넉히, 긴 응답도 끊기지 않게 스트리밍으로 받습니다.
    with client.messages.stream(
        model=model_id,
        max_tokens=32000,
        messages=[{"role": "user", "content": prompt}],
        extra_body={"output_config": {"effort": effort}},
    ) as stream:
        response = stream.get_final_message()

    result_text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
    if response.stop_reason == "max_tokens":
        raise ValueError("가사가 너무 길어 응답이 중간에 잘렸습니다. 가사를 절반씩 나누어 분석해 주세요.")
    return parse_json_response(result_text)


def run_analysis(song_id, title, text, source_info, video_url, lang):
    """분석 → 새 단어 등록 → 노래 저장 → 화면에 표시할 노래로 지정"""
    data = analyze_with_claude(text, source_info, known_words_for_prompt(lang), lang)
    new_items, known_items = register_words(data.get("vocabulary", []), title, lang)
    record = {
        "title": title,
        "lang": lang,
        "video_url": video_url,
        "original_text": text,
        "data": data,
        "new_words": new_items,
        "known_words": known_items,
        "model": model_id,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    store.save_song(song_id, record)
    refresh_cache()
    st.session_state.current_song_id = song_id
    st.session_state.current_song = record
    st.session_state.clear_inputs = True


def rename_song(song_id, new_title):
    """노래 제목을 바꾸고, 이 노래에서 등록된 단어들의 '처음 나온 노래' 표시도 함께 바꿉니다."""
    record = store.load_song(song_id)
    if not record:
        return 0
    old_title, lang = record.get("title"), lang_of(record)
    record["title"] = new_title
    for group in ("new_words", "known_words"):
        for w in record.get(group, []):
            if w.get("source") == old_title:
                w["source"] = new_title
    store.save_song(song_id, record)

    words = store.load_words()
    changed = {k: {**v, "source": new_title} for k, v in words.items()
               if (v.get("lang") or "vi") == lang and v.get("source") == old_title}
    if changed:
        store.add_words(changed)          # 같은 키로 다시 저장하면 덮어씁니다
    refresh_cache()
    st.session_state.current_song = record
    return len(changed)


def open_saved_song(song_id):
    record = store.load_song(song_id)
    if record:
        st.session_state.current_song_id = song_id
        st.session_state.current_song = record
    return record


# ─────────────────────────────────────────────
# 8. 백업·복원 (노래 목록 + 단어장)
# ─────────────────────────────────────────────
BACKUP_VERSION = 2


def make_backup():
    return {
        "app": "karaoke-song-study",
        "version": BACKUP_VERSION,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "words": store.load_words(),
        "songs": store.all_songs(),
    }


def restore_backup(backup):
    """이미 있는 단어·노래는 건너뛰고 없는 것만 추가합니다. 예전 단어장 백업(words만 있는 파일)도 받습니다.
    반환값: (추가한 단어 수, 추가한 노래 수)"""
    if not isinstance(backup, dict):
        raise ValueError("백업 파일 형식이 올바르지 않습니다.")
    current_words = store.load_words()
    to_add_words = {}
    for k, v in (backup.get("words") or {}).items():
        if not isinstance(v, dict) or not v.get("word"):
            continue
        lang = v.get("lang") or (k.split(":", 1)[0] if ":" in k and k.split(":", 1)[0] in LANGS else "vi")
        key = word_key(lang, v["word"])
        if key not in current_words and key not in to_add_words:
            to_add_words[key] = {**v, "lang": lang}
    if to_add_words:
        store.add_words(to_add_words)

    current_song_ids = {s["id"] for s in store.list_songs()}
    to_add_songs = {}
    for sid, rec in (backup.get("songs") or {}).items():
        if isinstance(rec, dict) and sid not in current_song_ids and isinstance(rec.get("data"), dict):
            to_add_songs[sid] = {**rec, "lang": lang_of(rec)}
    if to_add_songs:
        store.save_songs(to_add_songs)

    refresh_cache()
    return len(to_add_words), len(to_add_songs)


# ─────────────────────────────────────────────
# 9. 화면 출력
# ─────────────────────────────────────────────
def esc(text):
    return html.escape(str(text or ""))


def word_card(item, show_source=False):
    parts = [f'<div class="word-card"><span class="w">{esc(item.get("word"))}</span>']
    if item.get("pronunciation"):
        parts.append(f'<span class="p">[{esc(item["pronunciation"])}]</span>')
    parts.append(f'<div class="m">{esc(item.get("meaning"))}</div>')
    if item.get("example"):
        parts.append(f'<div class="e">💡 {esc(item["example"])}</div>')
    if show_source and item.get("source"):
        parts.append(f'<div class="s">🎵 {esc(item["source"])} · {esc(item.get("added_at"))}</div>')
    parts.append("</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def display_song(record):
    data = record.get("data", {})
    lang = lang_of(record)
    st.markdown(f"#### 🎤 {esc(record.get('title'))}", unsafe_allow_html=True)
    st.caption(LANGS[lang]["label"])
    if record.get("video_url"):
        st.video(record["video_url"])

    is_ko = lang == "ko"
    tab1, tab2, tab3, tab4 = st.tabs(["📜 가사", "🆕 유행어" if is_ko else "🆕 단어",
                                      "🎤 부르기 요령" if is_ko else "🧩 문법", "📝 요약"])

    with tab1:
        with st.popover("👁️ 글자 크기" if is_ko else "👁️ 보기 설정 (발음·해석 숨기기, 글자 크기)", width="stretch"):
            show_pron = show_ko = False
            if not is_ko:
                show_pron = st.toggle("한글 발음 보기", value=True, key="show_pron")
                show_ko = st.toggle("한국어 해석 보기", value=True, key="show_ko")
            size = st.select_slider("글자 크기", options=["작게", "보통", "크게", "아주 크게"],
                                    value="보통", key="lyric_size")
        main_size = {"작게": "1.0rem", "보통": "1.15rem", "크게": "1.35rem", "아주 크게": "1.6rem"}[size]
        sub_size = {"작게": "0.85rem", "보통": "0.95rem", "크게": "1.1rem", "아주 크게": "1.3rem"}[size]

        lines = [l for l in data.get("lyrics_translation", []) if isinstance(l, dict)]
        if not lines:
            st.write(record.get("original_text", ""))
        html_lines = []
        for l in lines:
            orig = l.get("orig") or l.get("vn")     # 예전 베트남어 전용 기록 호환
            block = f'<div class="lyric"><div class="orig" style="font-size:{main_size}">{esc(orig)}</div>'
            if show_pron and l.get("pron"):
                block += f'<div class="pron" style="font-size:{sub_size}">🗣️ {esc(l["pron"])}</div>'
            if show_ko and l.get("ko"):
                block += f'<div class="ko" style="font-size:{sub_size}">🇰🇷 {esc(l["ko"])}</div>'
            html_lines.append(block + "</div>")
        st.markdown("".join(html_lines), unsafe_allow_html=True)

    with tab2:
        new_words = record.get("new_words", [])
        known_words = record.get("known_words", [])
        noun = "유행어" if is_ko else "단어"
        st.markdown(f"**이 노래에서 처음 등록된 {noun} {len(new_words)}개**")
        if is_ko:
            st.caption("2010년대 이후 생긴 유행어·신조어·줄임말과 영어 가사의 속어·생략형만 정리합니다.")
        if not new_words and not known_words:
            st.info(f"이 노래에는 따로 알아 둘 {noun}가 없습니다.")
        elif not new_words:
            st.info(f"새로 등록된 {noun}가 없습니다. 모두 이미 단어장에 있던 {noun}입니다.")
        for item in new_words:
            word_card(item)
        if known_words:
            with st.expander(f"✅ 이미 알고 있던 {noun} {len(known_words)}개 (복습)"):
                for item in known_words:
                    word_card(item)

    with tab3:
        grammar = [g for g in data.get("grammar", []) if isinstance(g, dict)]
        if not grammar:
            st.write("부르기 요령 정보가 없습니다." if is_ko else "문법 정보가 없습니다.")
        for idx, g in enumerate(grammar, 1):
            with st.expander(f"{idx}. {g.get('pattern', '')}", expanded=(idx == 1)):
                st.markdown(f"**{'요령' if is_ko else '설명'}:** {g.get('explanation', '')}")
                st.markdown(f"**{'연습 방법' if is_ko else '활용'}:** {g.get('usage', '')}")

    with tab4:
        st.info(data.get("summary", "요약 정보가 없습니다."))
        with st.expander("📄 원본 텍스트"):
            st.text(record.get("original_text", ""))


WORDS_PER_PAGE = 20


def show_vocab_book(lang):
    try:
        all_words = cached_words()
    except Exception as e:
        st.error(f"단어장을 불러오지 못했습니다: {type(e).__name__}: {str(e)[:200]}")
        return
    words = words_of(all_words, lang)
    book = "유행어 사전" if lang == "ko" else "단어장"
    with st.expander(f"📚 {LANGS[lang]['label']} {book} (총 {len(words)}개)"):
        if not words:
            st.write(f"아직 등록된 항목이 없습니다. 이 언어의 노래를 분석하면 자동으로 등록됩니다.")
            return
        query = st.text_input("🔍 단어·뜻 검색", key=f"vocab_search_{lang}")
        q = normalize_word(query) if query else ""
        matched = [(k, v) for k, v in reversed(list(words.items()))   # 최근 등록 순
                   if not q or q in k or q in str(v.get("meaning", "")).lower()]

        pages = max(1, (len(matched) + WORDS_PER_PAGE - 1) // WORDS_PER_PAGE)
        page = st.number_input(f"페이지 (전체 {pages}쪽, {len(matched)}개)", 1, pages, 1,
                               key=f"vocab_page_{lang}") if pages > 1 else 1
        for _, v in matched[(page - 1) * WORDS_PER_PAGE: page * WORDS_PER_PAGE]:
            word_card(v, show_source=True)

        st.markdown("---")
        fields = ["word", "pronunciation", "meaning", "example", "source", "added_at"]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["단어", "발음", "뜻", "예문", "처음 나온 노래", "등록일"])
        for v in words.values():
            w.writerow([v.get(f, "") for f in fields])
        st.download_button(f"⬇️ {LANGS[lang]['ui']} 단어장 엑셀용 CSV", buf.getvalue().encode("utf-8-sig"),
                           file_name=f"vocab_{lang}.csv", mime="text/csv", width="stretch",
                           key=f"csv_{lang}")

        with st.popover("🗑️ 단어 삭제", width="stretch"):
            to_delete = st.multiselect("삭제할 단어", options=list(words.keys()),
                                       format_func=lambda k: f"{words[k]['word']} — {words[k].get('meaning', '')}",
                                       key=f"del_words_{lang}")
            if to_delete and st.button(f"선택한 {len(to_delete)}개 삭제", key=f"del_btn_{lang}"):
                store.delete_words(to_delete)
                refresh_cache()
                st.rerun()


def show_backup_section():
    with st.expander("🗂️ 전체 백업·복원 (노래 목록 + 단어장)"):
        st.caption("모든 언어의 노래 분석 결과와 단어장을 파일 하나로 저장합니다. 한 달에 한 번 정도 내려받아 두세요.")
        if st.button("📦 백업 파일 만들기", width="stretch", key="make_backup"):
            try:
                backup = make_backup()
                st.session_state.backup_bytes = json.dumps(backup, ensure_ascii=False, indent=1).encode("utf-8")
                st.session_state.backup_summary = f"노래 {len(backup['songs'])}곡, 단어 {len(backup['words'])}개"
            except Exception as e:
                st.error(f"백업 파일을 만들지 못했습니다: {type(e).__name__}: {str(e)[:200]}")
        if st.session_state.get("backup_bytes"):
            st.success(f"준비 완료: {st.session_state.backup_summary}")
            st.download_button("⬇️ 백업 파일 내려받기", st.session_state.backup_bytes,
                               file_name=f"karaoke_backup_{datetime.now().strftime('%Y%m%d')}.json",
                               mime="application/json", width="stretch", key="dl_backup")

        st.markdown("---")
        uploaded = st.file_uploader("⬆️ 백업 파일로 복원 (이미 있는 노래·단어는 건너뜀)", type="json", key="restore_file")
        if uploaded and st.button("복원하기", width="stretch", key="restore_btn"):
            try:
                n_words, n_songs = restore_backup(json.load(uploaded))
                st.success(f"노래 {n_songs}곡, 단어 {n_words}개를 복원했습니다. (이미 있던 것은 건너뜀)")
            except Exception as e:
                st.error(f"복원하지 못했습니다: {type(e).__name__}: {str(e)[:200]}")


# ─────────────────────────────────────────────
# 10. 메인 화면
# ─────────────────────────────────────────────
# ① 언어 선택 (노래 목록·새 분석·단어장이 이 언어 기준으로 바뀝니다)
lang = st.segmented_control(
    "노래 언어", options=list(LANGS.keys()), default=DEFAULT_LANG,
    format_func=lambda k: LANGS[k]["label"], key="lang", label_visibility="collapsed",
) or DEFAULT_LANG

current = st.session_state.get("current_song")
if current and lang_of(current) != lang:          # 다른 언어를 고르면 열려 있던 노래는 닫음
    st.session_state.current_song = None
    st.session_state.current_song_id = None

# 분석이 끝났거나 언어를 바꾸면 입력칸을 비웁니다 (이전 노래 제목이 다음 노래에 남지 않도록)
INPUT_KEYS = ("yt_url", "manual_title", "manual_video_url", "manual_text", "came_from_youtube")
if st.session_state.get("last_lang") != lang or st.session_state.pop("clear_inputs", False):
    for k in INPUT_KEYS:
        st.session_state.pop(k, None)
st.session_state.last_lang = lang

# ② 이 언어의 저장된 노래 다시 열기 (다시 분석하지 않으므로 비용이 들지 않습니다)
try:
    songs = [s for s in cached_songs() if s.get("lang") == lang]
except Exception as e:
    songs = []
    st.error(f"노래 목록을 불러오지 못했습니다: {type(e).__name__}: {str(e)[:200]}")

if songs:
    labels = {s["id"]: f"{s.get('title') or '제목 없음'}  ·  {s.get('saved_at') or ''}" for s in songs}
    current_id = st.session_state.get("current_song_id")
    options = [""] + [s["id"] for s in songs]
    picked = st.selectbox(
        f"🎤 {LANGS[lang]['ui']} 노래 목록 ({len(songs)}곡)",
        options,
        index=options.index(current_id) if current_id in options else 0,
        format_func=lambda k: "노래를 선택하세요" if k == "" else labels[k],
    )
    if picked and picked != current_id:
        open_saved_song(picked)
        st.rerun()
else:
    st.caption(f"아직 분석한 {LANGS[lang]['ui']} 노래가 없습니다.")

# 다른 기기(휴대폰·PC)에서 저장한 노래와 단어는 최대 5분 뒤에 보입니다. 바로 보려면 이 버튼을 누릅니다.
if st.button("🔄 다른 기기에서 저장한 내용 불러오기", key="refresh_sync", width="stretch"):
    refresh_cache()
    st.rerun()

# ③ 새 노래 분석
def switch_to_manual(video_id):
    """자막을 못 가져온 영상의 링크·제목을 가사 붙여넣기 칸으로 옮깁니다. (버튼 콜백이라 위젯 값 변경 가능)"""
    st.session_state.input_mode = "✍️ 가사 붙여넣기"
    st.session_state.manual_video_url = to_watch_url(video_id)
    st.session_state.manual_title = get_video_title(video_id) or ""
    st.session_state.came_from_youtube = True


has_song = bool(st.session_state.get("current_song"))
with st.expander(f"➕ 새 {LANGS[lang]['ui']} 노래 분석하기", expanded=not has_song):
    mode = st.radio("입력 방식", ["📺 유튜브 링크", "✍️ 가사 붙여넣기"], horizontal=True,
                    label_visibility="collapsed", key="input_mode")
    reanalyze = False

    if mode == "📺 유튜브 링크":
        youtube_url = st.text_input("유튜브 링크", placeholder="https://youtu.be/...", key="yt_url")
        st.caption("유튜브 앱에서 [공유] → [링크 복사] 후 붙여넣으세요.")
        proxy_cfg_ready = proxy_settings()[0] is not None
        if proxy_cfg_ready:
            proxy_mode = st.radio("🌐 자막 가져오기 방식", list(PROXY_MODES.keys()),
                                  format_func=lambda k: PROXY_MODES[k], key="proxy_mode")
        else:
            proxy_mode = "off"
            st.caption("🌐 프록시가 설정되지 않아 직접 연결로만 자막을 가져옵니다. (설정 방법: 배포 가이드의 '선택: 프록시 설정')")
        video_id = extract_video_id(youtube_url) if youtube_url else None
        if video_id and store.load_song(video_id):
            reanalyze = st.checkbox("이미 분석한 노래입니다. 다시 분석하기 (비용 발생)")
        if st.button("🚀 분석하기", key="yt_btn", type="primary", width="stretch"):
            if not api_key:
                st.warning("⚙️ 설정에서 Claude API Key를 입력해 주세요.")
            elif not video_id:
                st.error("올바른 유튜브 링크가 아닙니다.")
            elif (saved := store.load_song(video_id)) and not reanalyze:
                if lang_of(saved) != lang:
                    st.info(f"이 노래는 {LANGS[lang_of(saved)]['label']} 목록에 있습니다. 맨 위에서 언어를 바꿔 주세요.")
                else:
                    open_saved_song(video_id)
                    st.rerun()
            else:
                with st.spinner("1/2 유튜브 자막을 가져오는 중... (프록시를 쓰면 시간이 조금 더 걸립니다)"):
                    transcript_text, lang_code, err_msg, route = fetch_transcript(video_id, lang, proxy_mode)
                st.caption(f"자막 경로: {route}")
                if not transcript_text:
                    st.error("자막을 가져오지 못했습니다. 가사를 붙여넣으면 같은 영상을 들으면서 분석할 수 있습니다.")
                    st.caption(f"상세: {err_msg}")
                    st.button("✍️ 이 영상으로 가사 붙여넣기 (링크·제목 자동 입력)", width="stretch",
                              on_click=switch_to_manual, args=(video_id,), key="to_manual")
                else:
                    if not any(lang_code.startswith(s.split("-")[0]) for s in LANGS[lang]["subs"]):
                        st.warning(f"{LANGS[lang]['name']} 자막이 없어 '{lang_code}' 자막으로 분석합니다. "
                                   f"정확한 학습을 위해 가사를 직접 붙여넣는 것을 권장합니다.")
                    if len(transcript_text) > MAX_INPUT_CHARS:
                        st.info(f"자막이 길어 앞부분 {MAX_INPUT_CHARS:,}자만 분석합니다.")
                    title = get_video_title(video_id) or f"유튜브 {video_id}"
                    with st.spinner("2/2 Claude가 가사·단어·문법을 분석 중... (1~3분)"):
                        try:
                            run_analysis(video_id, title, transcript_text, f"자막 언어: {lang_code}",
                                         to_watch_url(video_id), lang)
                            st.rerun()
                        except Exception as e:
                            st.error(f"분석 중 오류가 발생했습니다: {e}")

    else:
        song_title = st.text_input("노래 제목 (선택)", placeholder="예: 노래 제목 - 가수", key="manual_title")
        optional_video_url = st.text_input("함께 들을 유튜브 링크 (선택)", placeholder="https://youtu.be/...",
                                           key="manual_video_url")
        if st.session_state.get("came_from_youtube"):
            st.info("자막을 가져오지 못한 영상의 링크와 제목을 옮겨 두었습니다. 아래 칸에 가사만 붙여넣으세요.")
        manual_text = st.text_area(f"{LANGS[lang]['ui']} 가사", height=200, key="manual_text",
                                   placeholder="예:\n" + LANGS[lang]["example"])
        manual_id = f"manual-{lang}-" + doc_id(normalize_word(manual_text)) if manual_text.strip() else None
        if manual_id and store.load_song(manual_id):
            reanalyze = st.checkbox("이미 분석한 가사입니다. 다시 분석하기 (비용 발생)")
        if st.button("🚀 분석하기", key="manual_btn", type="primary", width="stretch"):
            if not api_key:
                st.warning("⚙️ 설정에서 Claude API Key를 입력해 주세요.")
            elif not manual_text.strip():
                st.warning("분석할 가사를 입력해 주세요.")
            elif store.load_song(manual_id) and not reanalyze:
                open_saved_song(manual_id)
                st.rerun()
            else:
                opt_id = extract_video_id(optional_video_url) if optional_video_url.strip() else None
                if optional_video_url.strip() and not opt_id:
                    st.warning("유튜브 링크 형식이 올바르지 않아 플레이어는 표시하지 않습니다.")
                title = (song_title.strip()
                         or (opt_id and get_video_title(opt_id))
                         or manual_text.strip().splitlines()[0][:40])
                if len(manual_text) > MAX_INPUT_CHARS:
                    st.info(f"가사가 길어 앞부분 {MAX_INPUT_CHARS:,}자만 분석합니다.")
                with st.spinner("Claude가 가사·단어·문법을 분석 중... (1~3분)"):
                    try:
                        run_analysis(manual_id, title, manual_text, "사용자 직접 입력 가사",
                                     to_watch_url(opt_id) if opt_id else None, lang)
                        st.rerun()
                    except Exception as e:
                        st.error(f"분석 중 오류가 발생했습니다: {e}")

# ④ 선택한 노래 표시
if st.session_state.get("current_song"):
    display_song(st.session_state.current_song)
    with st.popover("✏️ 노래 제목 수정", width="stretch"):
        new_title = st.text_input("새 제목", value=st.session_state.current_song.get("title", ""),
                                  key=f"rename_{st.session_state.current_song_id}")
        if st.button("제목 저장", key="rename_btn", width="stretch"):
            if not new_title.strip():
                st.warning("제목을 입력해 주세요.")
            else:
                n = rename_song(st.session_state.current_song_id, new_title.strip())
                st.toast(f"제목을 바꿨습니다. 단어장의 '처음 나온 노래' {n}개도 함께 바꿨습니다.")
                st.rerun()
    with st.popover("🗑️ 이 노래를 목록에서 삭제", width="stretch"):
        st.caption("노래 분석 결과만 삭제되고, 단어장의 단어는 그대로 남습니다.")
        if st.button("삭제 확인", key="del_song"):
            store.delete_song(st.session_state.current_song_id)
            st.session_state.current_song = None
            st.session_state.current_song_id = None
            refresh_cache()
            st.rerun()

# ⑤ 단어장 · 백업 · 저장소 상태
st.divider()
show_vocab_book(lang)
show_backup_section()

with st.expander(f"💾 저장 위치: {store.name}"):
    if st.session_state.get("store_error"):
        st.error(st.session_state["store_error"])
    if using_firestore():
        st.caption(f"Firebase 프로젝트: {store.db.project}")
    else:
        if not st.session_state.get("store_error"):
            st.warning("설정 파일에서 Firebase 키(FIREBASE_SERVICE_ACCOUNT)를 찾지 못해 서버 파일에 저장 중입니다. "
                       "휴대폰과 연동하려면 설정 파일에 Streamlit Cloud의 Secrets 내용을 그대로 붙여넣으세요.")
    if st.button("🔌 Firebase 연결 시험", width="stretch"):
        ok, msg = test_store_connection()
        (st.success if ok else st.error)(msg)

st.caption(f"앱 버전: {APP_VERSION}")
