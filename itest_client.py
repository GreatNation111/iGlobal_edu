"""
Thin HTTP client for iTest's exam-access webhook - tells iTest to grant (or
revoke) a buyer's access to the JUPEB exams bundled with a Keypoints book.

Contract (iTest implements the receiver):
    POST {ITEST_BASE_URL}/api/webhooks/igs/exam-access
         (production: https://itest.ng/api/webhooks/igs/exam-access)
    Content-Type: application/json
    X-IGS-Timestamp: <unix seconds, string>
    X-IGS-Signature: lowercase hex HMAC-SHA256(key=<shared secret>,
                                               msg=f"{timestamp}.".encode() + raw_body)
    body: {"event_id", "action": "grant" | "revoke", "email", "full_name",
           "exam_keys", "package_code"?, "academic_session"?, "expires_at"?,
           "reference", "book_id", "book_title"}
    200 {"success": true, ...}; 401 bad signature / stale timestamp; 400 bad payload.

Shared secret: read from ITEST_WEBHOOK_SECRET (the name this app has always
used), falling back to IGS_WEBHOOK_SECRET. Its value must equal iTest's
IGS_WEBHOOK_SECRET.

event_id is stable per payment/action, so retries are safe (iTest dedupes on
it). Any non-2xx or network error raises ITestError; callers record it and
retry later via payments.retry_pending_exam_grants().
"""
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime

import requests
from flask import current_app

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15
EXAM_ACCESS_PATH = '/api/webhooks/igs/exam-access'
MY_EXAMS_PATH = '/dashboard/my-exams'

# package_code values sent to iTest. Single-subject books send
# 'ies-jupeb-single'. Multi-subject (three-in-one) books deliberately send NO
# package_code - only their exact exam_keys. Do NOT use 'ies-jupeb-combined'
# here: on iTest that package has unlock_all_subjects=True and would unlock
# every JUPEB subject instead of just the three bought.
PACKAGE_CODE_SINGLE = 'ies-jupeb-single'
PACKAGE_CODE_MULTI = None


class ITestError(Exception):
    pass


class ITestNotConfigured(ITestError):
    pass


def _secret() -> str:
    cfg = current_app.config
    return cfg.get('ITEST_WEBHOOK_SECRET') or cfg.get('IGS_WEBHOOK_SECRET') or ''


def is_configured() -> bool:
    return bool(current_app.config.get('ITEST_BASE_URL') and _secret())


def my_exams_url():
    base = (current_app.config.get('ITEST_BASE_URL') or '').rstrip('/')
    return f'{base}{MY_EXAMS_PATH}' if base else None


def sign(secret: str, timestamp: str, raw_body: bytes) -> str:
    return hmac.new(secret.encode(), f'{timestamp}.'.encode() + raw_body, hashlib.sha256).hexdigest()


def package_code_for(exam_keys):
    keys = list(exam_keys or [])
    if len(keys) == 1:
        return PACKAGE_CODE_SINGLE
    return PACKAGE_CODE_MULTI if keys else None


def academic_session_for(when=None):
    """JUPEB session runs September -> August. Returns
    ("2026/2027", "2027-08-31T23:59:59Z") for any date Sep 2026 - Aug 2027."""
    when = when or datetime.utcnow()
    start = when.year if when.month >= 9 else when.year - 1
    return f'{start}/{start + 1}', f'{start + 1}-08-31T23:59:59Z'


def send_exam_event(*, action, event_id, email, full_name, exam_keys, reference, book_id, book_title,
                    package_code=None, academic_session=None, expires_at=None,
                    timeout=DEFAULT_TIMEOUT) -> dict:
    """POST a signed grant/revoke event to iTest. Returns iTest's JSON on 2xx,
    raises ITestNotConfigured / ITestError otherwise."""
    if action not in ('grant', 'revoke'):
        raise ValueError(f'invalid action {action!r}')
    base_url = (current_app.config.get('ITEST_BASE_URL') or '').rstrip('/')
    secret = _secret()
    if not base_url or not secret:
        raise ITestNotConfigured('ITEST_BASE_URL / ITEST_WEBHOOK_SECRET not configured')

    body = {
        'event_id': event_id,
        'action': action,
        'email': (email or '').strip().lower(),
        'full_name': full_name or '',
        'exam_keys': list(exam_keys or []),
    }
    if package_code:
        body['package_code'] = package_code
    if academic_session:
        body['academic_session'] = academic_session
    if expires_at:
        body['expires_at'] = expires_at
    body.update({
        'reference': reference,
        'book_id': str(book_id) if book_id is not None else '',
        'book_title': book_title or '',
    })
    # Serialize ONCE and sign exactly the bytes that go on the wire.
    raw_body = json.dumps(body, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    timestamp = str(int(time.time()))
    headers = {
        'Content-Type': 'application/json',
        'X-IGS-Timestamp': timestamp,
        'X-IGS-Signature': sign(secret, timestamp, raw_body),
    }

    try:
        resp = requests.post(f'{base_url}{EXAM_ACCESS_PATH}', data=raw_body, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        logger.error('iTest exam %s failed for event_id=%s: %s', action, event_id, exc)
        raise ITestError(f'network error: {exc}') from exc

    try:
        payload = resp.json()
    except ValueError:
        payload = {}

    if not (200 <= resp.status_code < 300):
        msg = payload.get('message') or payload.get('error') or (resp.text or '')[:300]
        logger.error('iTest exam %s returned %s for event_id=%s: %s', action, resp.status_code, event_id, msg)
        raise ITestError(f'HTTP {resp.status_code}: {msg}')
    if payload.get('success') is False:
        raise ITestError(f"iTest returned success=false: {payload.get('message') or payload.get('error') or ''}")

    if payload.get('unknown_keys'):
        logger.warning('iTest did not recognise exam keys %s for event_id=%s', payload['unknown_keys'], event_id)
    return payload


def _book_event(action, *, event_id, user, book, reference, purchased_at=None, timeout=DEFAULT_TIMEOUT):
    keys = list(book.exam_keys or [])
    session, expires = academic_session_for(purchased_at)
    return send_exam_event(
        action=action, event_id=event_id, email=user.email, full_name=user.full_name,
        exam_keys=keys, package_code=package_code_for(keys),
        academic_session=session, expires_at=expires,
        reference=reference, book_id=book.id, book_title=book.title, timeout=timeout,
    )


def grant_book_exams(*, event_id, user, book, reference, purchased_at=None, timeout=DEFAULT_TIMEOUT):
    return _book_event('grant', event_id=event_id, user=user, book=book, reference=reference,
                       purchased_at=purchased_at, timeout=timeout)


def revoke_book_exams(*, event_id, user, book, reference, purchased_at=None, timeout=DEFAULT_TIMEOUT):
    return _book_event('revoke', event_id=event_id, user=user, book=book, reference=reference,
                       purchased_at=purchased_at, timeout=timeout)


def grant_exam_access(*, event_id, email, full_name, exam_keys, reference, book_id, book_title,
                      timeout=DEFAULT_TIMEOUT) -> dict:
    """Backward-compatible grant (no session/expiry)."""
    return send_exam_event(action='grant', event_id=event_id, email=email, full_name=full_name,
                           exam_keys=exam_keys, package_code=package_code_for(exam_keys),
                           reference=reference, book_id=book_id, book_title=book_title, timeout=timeout)
