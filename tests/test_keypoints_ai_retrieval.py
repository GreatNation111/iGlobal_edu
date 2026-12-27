"""Exercise the actual IES Flask endpoint with isolated SQL ownership and Mongo fakes."""
import json
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from flask import Flask
from pymongo.errors import DuplicateKeyError

from extensions import db
from keypoints_ai_routes import (
    MAX_RESPONSE_CHARS, MAX_REQUESTS_PER_DAY, PATH, SECURITY_COLLECTION,
    keypoints_ai_bp, sign_request, sign_response,
)
from models import Book, LibraryItem, Purchase, User


class Security:
    def __init__(self):
        self.data = {}

    def insert_one(self, doc):
        if doc['_id'] in self.data:
            raise DuplicateKeyError('duplicate')
        self.data[doc['_id']] = doc

    def update_one(self, filter, update, upsert=False):
        if filter['_id'] not in self.data:
            self.data[filter['_id']] = {'_id': filter['_id'], **update['$setOnInsert']}

    def find_one_and_update(self, filter, update, return_document=None):
        doc = self.data[filter['_id']]
        if doc['count'] >= filter['count']['$lt']:
            return None
        doc['count'] += update['$inc']['count']
        return doc


class Pages:
    def __init__(self):
        self.rows = []
        self.calls = []

    def find(self, filter, projection):
        self.calls.append(filter)
        self.filtered = [p for p in self.rows if p['book_id'] in filter['book_id']['$in']]
        return self

    def sort(self, rules):
        return self

    def max_time_ms(self, ms):
        return self

    def limit(self, n):
        return self.filtered[:n]


class KeypointsEndpointTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.secret = 'dedicated-test-secret-' + 'a' * 48
        self.app.config.update(
            TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite:///:memory:',
            ITEST_KEYPOINTS_AI_ENABLED=True, ITEST_KEYPOINTS_AI_SECRET=self.secret,
            ITEST_KEYPOINTS_AI_INDEX_READY=True, ITEST_WEBHOOK_SECRET='different-webhook-key',
        )
        db.init_app(self.app)
        self.app.register_blueprint(keypoints_ai_bp)
        self.pages = Pages()
        self.security = Security()
        self.app.mongo = {'book_pages': self.pages, SECURITY_COLLECTION: self.security}
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        db.create_all()
        self.addCleanup(db.drop_all)
        db.session.add_all([
            User(id=1, ica_sub='student-one', full_name='One', email='one@example.com'),
            User(id=2, ica_sub='student-two', full_name='Two', email='two@example.com'),
            User(id=3, ica_sub=None, full_name='Legacy', email='legacy@example.com'),
        ])
        for book_id, title, keys, free in (
                (11, 'Owned Mathematics', ['jupeb-mathematics'], False),
                (12, 'Not Owned Maths', ['jupeb-mathematics'], False),
                (13, 'Pending Maths', ['jupeb-mathematics'], False),
                (14, 'Owned Physics', ['jupeb-physics'], False),
                (15, 'Free Added Maths', ['jupeb-mathematics'], True),
                (16, 'Free Not Added', ['jupeb-mathematics'], True),
                (17, 'Owned Unmapped', [], False)):
            db.session.add(Book(id=book_id, title=title, author='IES', category='Science',
                                chapters=['Differentiation'], is_free=free, exam_keys=keys))
            self.pages.rows.append({
                'book_id': book_id, 'chapter_index': 0, 'page_index': 0,
                'content_html': f'<p>Differentiation and the power rule. Secret SOURCE_{book_id}. </p>' +
                                '<p>A derivative is the rate of change with powers. </p>' * 50 +
                                '<script>NEVER_SCRIPT</script>',
            })
        db.session.flush()
        db.session.add_all([
            Purchase(user_id=1, book_id=11, amount_paid=1000, payment_status='success'),
            Purchase(user_id=2, book_id=12, amount_paid=1000, payment_status='success'),
            Purchase(user_id=1, book_id=13, amount_paid=1000, payment_status='pending'),
            Purchase(user_id=1, book_id=14, amount_paid=1000, payment_status='success'),
            LibraryItem(user_id=1, book_id=15),
            Purchase(user_id=1, book_id=17, amount_paid=1000, payment_status='success'),
        ])
        db.session.commit()
        self.client = self.app.test_client()
        self.counter = 0

    def send(self, body=None, secret=None, timestamp=None, nonce=None, mutate=False):
        if body is None:
            body = {'ica_sub': 'student-one', 'query': 'Differentiation power derivative', 'exam_keys': ['jupeb-mathematics']}
        raw = json.dumps(body, separators=(',', ':')).encode()
        self.counter += 1
        nonce = nonce or f'{self.counter:032x}'
        timestamp = timestamp or str(int(time.time()))
        signature = sign_request(secret or self.secret, timestamp, nonce, raw)
        if mutate:
            raw += b' '
        return self.client.post(PATH, data=raw, content_type='application/json', headers={
            'X-Keypoints-Timestamp': timestamp, 'X-Keypoints-Nonce': nonce,
            'X-Keypoints-Signature': signature,
        }), nonce

    def test_only_live_owned_and_added_free_matching_books(self):
        response, nonce = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['status'], 'ok')
        self.assertEqual(set(self.pages.calls[0]['book_id']['$in']), {11, 15})
        self.assertTrue(all(row['book_id'] in {11, 15} for row in response.json['passages']))
        self.assertLessEqual(sum(len(p['excerpt']) for p in response.json['passages']), MAX_RESPONSE_CHARS)
        self.assertLessEqual(len(response.json['passages']), 3)
        self.assertNotIn('NEVER_SCRIPT', response.get_data(as_text=True))
        self.assertNotIn('content_html', response.get_data(as_text=True))
        self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
        self.assertEqual(response.headers['X-Keypoints-Response-Signature'],
                         sign_response(self.secret, nonce, response.get_data()))

    def test_revoked_purchase_is_checked_on_every_request(self):
        self.assertEqual(self.send()[0].json['status'], 'ok')
        purchase = Purchase.query.filter_by(user_id=1, book_id=11).one()
        purchase.payment_status = 'reversed'
        db.session.commit()
        response, _ = self.send()
        self.assertEqual(response.json['status'], 'ok')
        self.assertEqual(set(self.pages.calls[-1]['book_id']['$in']), {15})

    def test_identity_and_subject_not_client_supplied_book_or_email(self):
        response, _ = self.send({'ica_sub': 'student-two', 'query': 'Differentiation',
                                 'exam_keys': ['jupeb-physics']})
        self.assertEqual(response.json, {'status': 'no_access', 'passages': []})
        self.assertEqual(self.pages.calls, [])
        response, _ = self.send({'ica_sub': 'student-one', 'email': 'two@example.com',
                                 'book_id': 12, 'query': 'Differentiation', 'exam_keys': ['jupeb-mathematics']})
        self.assertEqual(response.status_code, 400)
        _, _ = self.send({'ica_sub': 'legacy@example.com', 'query': 'Differentiation',
                          'exam_keys': ['jupeb-mathematics']})
        self.assertEqual(self.pages.calls, [])

    def test_unsigned_wrong_secret_expired_tampered_and_replayed_denied(self):
        self.assertEqual(self.client.post(PATH, json={}).status_code, 401)
        self.assertEqual(self.send(secret='wrong-secret')[0].status_code, 401)
        self.assertEqual(self.send(timestamp=str(int(time.time()) - 125))[0].status_code, 401)
        self.assertEqual(self.send(mutate=True)[0].status_code, 401)
        self.assertEqual(self.pages.calls, [])
        response, nonce = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.send(nonce=nonce)[0].status_code, 401)
        self.assertEqual(len(self.pages.calls), 1)

    def test_daily_quota_before_page_search(self):
        for _ in range(MAX_REQUESTS_PER_DAY):
            self.assertEqual(self.send()[0].json['status'], 'ok')
        self.assertEqual(self.send()[0].json, {'status': 'quota', 'passages': []})
        self.assertEqual(len(self.pages.calls), MAX_REQUESTS_PER_DAY)
        self.assertTrue(all('query' not in d and 'ica_sub' not in d for d in self.security.data.values()))

    def test_missing_index_or_reused_webhook_secret_fail_closed(self):
        self.app.config['ITEST_KEYPOINTS_AI_INDEX_READY'] = False
        self.assertEqual(self.send()[0].status_code, 503)
        self.app.config['ITEST_KEYPOINTS_AI_INDEX_READY'] = True
        self.app.config['ITEST_WEBHOOK_SECRET'] = self.secret
        self.assertEqual(self.send()[0].status_code, 503)
        self.assertEqual(self.pages.calls, [])

    def test_no_matching_passages_returns_no_text_instead_of_random_content(self):
        response, _ = self.send({'ica_sub':'student-one', 'query':'photosynthesis mitochondria',
                                 'exam_keys':['jupeb-mathematics']})
        self.assertEqual(response.json, {'status':'no_match','passages':[]})


if __name__ == '__main__':
    unittest.main()
