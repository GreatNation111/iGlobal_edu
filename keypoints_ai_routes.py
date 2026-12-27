"""Least-privilege, read-only retrieval for iTEST's server-side academic tutor.

IES remains the source of truth for book ownership and chapter content.
No student-facing token, email, requested book ID, or client-side entitlement
is accepted. An independently scoped HMAC credential authenticates iTEST;
the exact linked ICA subject is then checked against live IES purchases.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
import time
from html.parser import HTMLParser

from flask import Blueprint, Response, current_app, request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from sqlalchemy import or_, exists
from sqlalchemy.exc import SQLAlchemyError

from exam_packages import EXAM_KEYS
from extensions import db
from models import Book, LibraryItem, Purchase, User


PATH = '/api/internal/itest/keypoints/search'
REQUEST_CONTEXT = b'itest-keypoints-request-v1\nPOST\n' + PATH.encode() + b'\n'
RESPONSE_CONTEXT = b'itest-keypoints-response-v1\n'
MAX_BODY_BYTES = 4096
MAX_SKEW_SECONDS = 120
MAX_QUERY_CHARS = 500
MAX_EXAM_KEYS = 4
MAX_REQUESTS_PER_DAY = 50
MAX_PASSAGES = 3
MAX_PASSAGE_CHARS = 750
MAX_RESPONSE_CHARS = 2100
SECURITY_COLLECTION = 'itest_keypoints_ai_security'
TEXT_INDEX = 'itest_keypoints_content_text_v1'
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_NONCE_RE = re.compile(r'^[a-f0-9]{32}$')
_SIG_RE = re.compile(r'^[a-f0-9]{64}$')
_COMMON_WORDS = set("""
a an and the of to in on at is are was were for with from what when where
which why how please explain solve give find show tell me about can could you
your this that does do did these those into as by or be question questions
answer answers topic subject jupeb ijmb itest ies keypoints examples study
""".split())

keypoints_ai_bp = Blueprint('keypoints_ai', __name__)


def ensure_ai_indexes(mongo_db):
    """Build and verify the private text and short-lived security indexes.

    This adds no duplicate corpus: Mongo indexes the existing page collection.
    Run the setup script once before enabling the endpoint in production.
    """
    pages = mongo_db['book_pages']
    indexes = pages.index_information()
    existing = [v for v in indexes.values() if v.get('weights')]
    if existing:
        if not any(v.get('weights', {}).get('content_html') for v in existing):
            raise RuntimeError('Existing Mongo text index does not support content_html.')
    else:
        pages.create_index([('content_html', 'text')], name=TEXT_INDEX, default_language='english')
    mongo_db[SECURITY_COLLECTION].create_index('expires_at', expireAfterSeconds=0, name='expire_keypoints_ai_security')


def _configured_secret():
    cfg = current_app.config
    secret = (cfg.get('ITEST_KEYPOINTS_AI_SECRET') or '').strip()
    webhook_secrets = {str(cfg.get(k) or '').strip()
                       for k in ('ITEST_WEBHOOK_SECRET', 'IGS_WEBHOOK_SECRET', 'ICA_WEBHOOK_RELAY_SECRET')}
    if (not cfg.get('ITEST_KEYPOINTS_AI_ENABLED') or len(secret) < 32
            or secret in webhook_secrets):
        return None
    return secret


def sign_request(secret, timestamp, nonce, body):
    prefix = REQUEST_CONTEXT + timestamp.encode() + b'\n' + nonce.encode() + b'\n'
    return hmac.new(secret.encode(), prefix + body, hashlib.sha256).hexdigest()


def sign_response(secret, nonce, body):
    return hmac.new(secret.encode(), RESPONSE_CONTEXT + nonce.encode() + b'\n' + body,
                    hashlib.sha256).hexdigest()


def _reply(data, status=200, secret=None, nonce=None):
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    resp = Response(raw, status=status, mimetype='application/json')
    resp.headers['Cache-Control'] = 'private, no-store'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    if secret and nonce:
        resp.headers['X-Keypoints-Response-Signature'] = sign_response(secret, nonce, raw)
    return resp


def _auth_request(secret, body):
    ts = request.headers.get('X-Keypoints-Timestamp', '')
    nonce = request.headers.get('X-Keypoints-Nonce', '')
    sig = request.headers.get('X-Keypoints-Signature', '')
    if not re.fullmatch(r'[0-9]{1,12}', ts) or not _NONCE_RE.fullmatch(nonce) or not _SIG_RE.fullmatch(sig):
        return None
    if abs(time.time() - int(ts)) > MAX_SKEW_SECONDS:
        return None
    expected = sign_request(secret, ts, nonce, body)
    return nonce if hmac.compare_digest(expected, sig) else None


def _claim_nonce(mongo_db, nonce):
    try:
        mongo_db[SECURITY_COLLECTION].insert_one({
            '_id': 'nonce:' + nonce,
            'expires_at': datetime.now(timezone.utc) + timedelta(minutes=5),
        })
        return True
    except DuplicateKeyError:
        return False


def _consume_quota(mongo_db, secret, ica_sub):
    now = datetime.now(timezone.utc)
    # No raw student identity, prompt, or book content is retained here.
    subject_hash = hmac.new(secret.encode(), b'quota:' + ica_sub.encode(), hashlib.sha256).hexdigest()
    key = f'quota:{now.date().isoformat()}:{subject_hash}'
    col = mongo_db[SECURITY_COLLECTION]
    try:
        col.update_one({'_id': key}, {'$setOnInsert': {
            'count': 0, 'expires_at': now + timedelta(days=2),
        }}, upsert=True)
    except DuplicateKeyError:
        pass
    found = col.find_one_and_update({'_id': key, 'count': {'$lt': MAX_REQUESTS_PER_DAY}},
                                    {'$inc': {'count': 1}}, return_document=ReturnDocument.AFTER)
    return found is not None


def _payload(raw):
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or set(data) != {'ica_sub', 'query', 'exam_keys'}:
        return None
    sub, query, keys = data['ica_sub'], data['query'], data['exam_keys']
    if not isinstance(sub, str) or not 1 <= len(sub) <= 255 or sub != sub.strip():
        return None
    if (not isinstance(query, str) or not 1 <= len(query.strip()) <= MAX_QUERY_CHARS
            or len(query) > MAX_QUERY_CHARS or not isinstance(keys, list)
            or not 1 <= len(keys) <= MAX_EXAM_KEYS
            or any(not isinstance(k, str) or k not in EXAM_KEYS for k in keys)):
        return None
    return sub, query.strip(), set(keys)


def _authorized_books(ica_sub, exam_keys):
    user = User.query.filter_by(ica_sub=ica_sub).first()
    if not user:
        return {}
    # Match the authoritative book-reading permission; an iTEST subscription
    # alone, another user's payment, and pending/reversed payments never suffice.
    purchased = exists().where(Purchase.user_id == user.id, Purchase.book_id == Book.id,
                               Purchase.payment_status == 'success')
    added_free = exists().where(LibraryItem.user_id == user.id, LibraryItem.book_id == Book.id)
    entitled = db.session.query(Book).filter(or_(purchased, Book.is_free.is_(True) & added_free)).all()
    result = {}
    for book in entitled:
        actual_keys = set(k for k in (book.exam_keys or []) if isinstance(k, str) and k in EXAM_KEYS)
        matched_keys = sorted(actual_keys & exam_keys)
        if matched_keys:
            result[book.id] = {'title': book.title, 'chapters': book.chapters or [],
                               'exam_keys': matched_keys}
    return result


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'iframe', 'object', 'svg', 'noscript', 'video', 'audio'):
            self.hidden += 1
        if self.hidden:
            return
        values = dict(attrs)
        if tag == 'span' and 'ql-formula' in (values.get('class') or '').split():
            self.parts.append(' ' + (values.get('data-value') or '') + ' ')
        elif tag in ('p', 'br', 'li', 'div', 'td', 'th', 'h1', 'h2', 'h3', 'h4'):
            self.parts.append(' ')
        elif tag == 'sup':
            self.parts.append('^')
        elif tag == 'sub':
            self.parts.append('_')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'iframe', 'object', 'svg', 'noscript', 'video', 'audio') and self.hidden:
            self.hidden -= 1
        if not self.hidden and tag in ('p', 'li', 'div', 'td', 'th', 'h1', 'h2', 'h3', 'h4'):
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _plain(value, limit=120_000):
    parser = _TextExtractor()
    parser.feed(str(value or '')[:limit])
    parser.close()
    return ' '.join(''.join(parser.parts).split())


def _terms(value):
    return [x for x in _TOKEN_RE.findall(value.casefold())
            if len(x) >= 3 and x not in _COMMON_WORDS]


def _excerpt(page_text, keywords):
    """Rank bounded, overlapping word windows; return only the best relevant span."""
    words = page_text.split()
    if not words:
        return None
    best = None
    for i in range(0, len(words), 45):
        block = ' '.join(words[i:i + 100])[:MAX_PASSAGE_CHARS]
        terms = _terms(block)
        overlap = keywords.intersection(terms)
        if not overlap:
            continue
        score = 10 * len(overlap) + sum(x in keywords for x in terms)
        if best is None or score > best[0]:
            best = score, block
    return best


def search_passages(mongo_db, books, query):
    keywords = set(_terms(query))
    if not keywords or not books:
        return []
    # Match only owned/added-free books and explicitly mapped subjects. Mongo's
    # text index selects candidate pages; no copying or loading entire books.
    search = ' '.join(sorted(keywords, key=lambda x: (-len(x), x))[:12])
    candidates = mongo_db['book_pages'].find(
        {'book_id': {'$in': list(books)}, '$text': {'$search': search}},
        {'_id': 0, 'book_id': 1, 'chapter_index': 1, 'page_index': 1,
         'content_html': 1, '_score': {'$meta': 'textScore'}},
    ).sort([('_score', {'$meta': 'textScore'})]).max_time_ms(1500).limit(12)
    ranked = []
    for page in candidates:
        # Defense in depth: recheck even though the database was scoped.
        book = books.get(page.get('book_id'))
        if not book:
            continue
        chapter = page.get('chapter_index')
        number = page.get('page_index')
        if not isinstance(chapter, int) or not isinstance(number, int) or chapter < 0 or number < 0:
            continue
        chapters = book['chapters']
        if not isinstance(chapters, list) or chapter >= len(chapters):
            continue
        chapter_title = chapters[chapter] if isinstance(chapters[chapter], str) else f'Chapter {chapter + 1}'
        hit = _excerpt(_plain(page.get('content_html')), keywords)
        if not hit:
            continue
        ranked.append((hit[0], {
            'book_id': int(page['book_id']),
            'book_title': _plain(book['title'], 250),
            'chapter_title': _plain(chapter_title, 250),
            'chapter': chapter + 1,
            'page': number + 1,
            'exam_keys': book['exam_keys'],
            'excerpt': hit[1],
        }))
    ranked.sort(key=lambda item: -item[0])
    passages, seen, total = [], set(), 0
    for _, passage in ranked:
        snippet = passage['excerpt'][:MAX_RESPONSE_CHARS - total].strip()
        if not snippet or snippet.lower() in seen:
            continue
        passage['excerpt'] = snippet
        seen.add(snippet.lower())
        total += len(snippet)
        passages.append(passage)
        if len(passages) >= MAX_PASSAGES or total >= MAX_RESPONSE_CHARS:
            break
    return passages


@keypoints_ai_bp.route(PATH, methods=['POST'])
def itest_keypoints_search():
    secret = _configured_secret()
    mongo_db = getattr(current_app, 'mongo', None)
    if not secret or mongo_db is None or not current_app.config.get('ITEST_KEYPOINTS_AI_INDEX_READY'):
        return _reply({'status': 'unavailable'}, 503)
    if not request.is_json or request.content_length is None or request.content_length > MAX_BODY_BYTES:
        return _reply({'status': 'invalid'}, 400)
    raw = request.get_data(cache=False)
    if len(raw) > MAX_BODY_BYTES:
        return _reply({'status': 'invalid'}, 400)
    nonce = _auth_request(secret, raw)
    if not nonce:
        return _reply({'status': 'unauthorized'}, 401)
    try:
        if not _claim_nonce(mongo_db, nonce):
            return _reply({'status': 'unauthorized'}, 401)
        parsed = _payload(raw)
        if not parsed:
            return _reply({'status': 'invalid'}, 400)
        sub, query, keys = parsed
        books = _authorized_books(sub, keys)
        if not books:
            # Do not distinguish a missing ICA account from no entitled book.
            return _reply({'status': 'no_access', 'passages': []}, secret=secret, nonce=nonce)
        if not _consume_quota(mongo_db, secret, sub):
            return _reply({'status': 'quota', 'passages': []}, secret=secret, nonce=nonce)
        passages = search_passages(mongo_db, books, query)
        return _reply({'status': 'ok' if passages else 'no_match', 'passages': passages},
                      secret=secret, nonce=nonce)
    except (PyMongoError, SQLAlchemyError, RuntimeError, ValueError, TypeError):
        # Never include the query, user identifier, secret, raw book text or
        # upstream error in logs or client replies.
        current_app.logger.warning('iTEST Keypoints retrieval failed; private content unavailable.')
        return _reply({'status': 'unavailable'}, 503)
