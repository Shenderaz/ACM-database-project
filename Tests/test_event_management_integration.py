"""Event integration tests using isolated committed fixtures."""
import secrets
import unittest
from unittest.mock import patch
from datetime import date
from decimal import Decimal
from Database.database import get_connection, get_database_config, is_test_mode
from Logic import account_management as am, event_management as em
from Logic.logic_utils import AuthorizationError, ConflictError, ValidationError
from Model.token_model import Token
from Model.user_model import User
from Model.role_model import Role

@unittest.skipUnless(is_test_mode(), 'Requires ACM_TEST_MODE=1.')
class EventManagementIntegrationTests(unittest.TestCase):
    PASSWORD = 'ACM-Integration-Password-2026'

    @staticmethod
    def checked_connection():
        config = get_database_config()
        if not is_test_mode() or (config['database'], config['user']) != ('acm_test_database', 'acm_test_user'):
            raise RuntimeError('Unsafe test configuration')
        conn = get_connection()
        try:
            cur = conn.cursor(buffered=True)
            try:
                cur.execute('SELECT DATABASE(), CURRENT_USER(), CURRENT_ROLE()')
                if cur.fetchone() != ('acm_test_database', 'acm_test_user@localhost', 'NONE'):
                    raise RuntimeError('Unsafe test connection')
                cur.execute('SHOW GRANTS')
                grants = {row[0].replace('\\_', '_') for row in cur.fetchall()}
                if grants != {'GRANT USAGE ON *.* TO `acm_test_user`@`localhost`',
                              'GRANT ALL PRIVILEGES ON `acm_test_database`.* TO `acm_test_user`@`localhost`'}:
                    raise RuntimeError('Unexpected grants')
            finally:
                cur.close()
            conn.rollback()
            return conn
        except BaseException:
            conn.close()
            raise

    def setUp(self):
        self.conn = self.checked_connection()
        self.addCleanup(self.conn.close)
        self.cur = self.conn.cursor(buffered=True, dictionary=True)
        self.addCleanup(self.cur.close)
        self.names = set()
        self.slugs = set()
        self.addCleanup(self.cleanup_fixtures)
        # Validate each connection opened by the Logic transaction helper.
        p = patch('Logic.logic_utils.get_connection', side_effect=self.checked_connection)
        p.start()
        self.addCleanup(p.stop)

    def name(self):
        name = 'evtest_' + secrets.token_hex(12)
        self.names.add(name)
        return name

    def read(self, sql, params=()):
        self.conn.rollback()
        self.cur.execute(sql, params)
        rows = self.cur.fetchall()
        self.conn.rollback()
        return rows

    def write(self, sql, params=()):
        self.conn.rollback()
        try:
            self.cur.execute(sql, params)
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def cleanup_fixtures(self):
        self.conn.rollback()
        try:
            # Names are reserved before registration, including failed calls.
            ids = []
            for name in self.names:
                self.cur.execute('SELECT id FROM users WHERE username=%s FOR UPDATE', (name,))
                ids.extend(row['id'] for row in self.cur.fetchall())
            for slug in self.slugs:
                self.cur.execute('SELECT id FROM event_types WHERE slug=%s FOR UPDATE', (slug,))
                for row in self.cur.fetchall():
                    self.cur.execute('DELETE FROM events WHERE type_id=%s', (row['id'],))
                    self.cur.execute('DELETE FROM event_types WHERE id=%s', (row['id'],))
            for uid in set(ids):
                self.cur.execute('DELETE FROM person_restrictions WHERE user_id=%s', (uid,))
                self.cur.execute('DELETE FROM audit_logs WHERE target_user_id=%s OR performed_by=%s', (uid, uid))
            for uid in set(ids):
                self.cur.execute('DELETE FROM users WHERE id=%s', (uid,))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def register(self, role='Attendee', name=None):
        name = name or self.name()
        return am.register_account(name, name+'@example.invalid', self.PASSWORD,
                                   role, 'Synthetic', 'Account')

    def user(self, uid):
        return self.read('SELECT * FROM users WHERE id=%s', (uid,))[0]

    def version(self, uid):
        return self.user(uid)['session_version']

    def verified(self, result):
        self.conn.start_transaction()
        try:
            token = Token.consume_email_verification(result.verification_token.raw_token, self.conn)
            self.assertIsNotNone(token)
            self.assertTrue(User.verify_email(result.user_id, token['email'], self.conn))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        return result.user_id

    def member(self):
        return self.verified(self.register())

    def admin(self):
        uid = self.member()
        self.conn.start_transaction()
        try:
            Role.lock_admin_guard(self.conn)
            self.cur.execute("INSERT INTO user_roles (user_id, role_id) SELECT %s,id FROM roles WHERE name='Admin'", (uid,))
            self.assertEqual(self.cur.rowcount, 1)
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        return uid

    def own(self, fn, uid, *args, **kwargs):
        return fn(uid, self.version(uid), *args, **kwargs)

    def audit(self, uid):
        return self.read('SELECT * FROM audit_logs WHERE target_user_id=%s ORDER BY id', (uid,))

    def volunteer(self, admin):
        result = self.register('Volunteer')
        uid = self.verified(result)
        self.own(am.approve_volunteer_application, admin, result.application_id)
        return uid

    def event_type(self, admin):
        slug = 'evt-' + secrets.token_hex(10)
        self.slugs.add(slug)
        return self.own(em.save_event_type, admin, slug, slug), slug

    def event(self, admin, **fields):
        tid, slug = self.event_type(admin)
        return self.own(em.create_event, admin, type_id=tid, location=slug,
                        event_date=date(2027, 1, 1), **fields)

    def row(self, eid):
        return self.read('SELECT * FROM events WHERE id=%s', (eid,))[0]

    def test_create_persistence(self):
        admin = self.admin()
        eid = self.event(admin, event_budget='12.34')
        row = self.row(eid)
        self.assertEqual(row['event_budget'], Decimal('12.34'))
        self.assertEqual(row['status'], 'upcoming')
        self.assertEqual(row['event_date'], date(2027, 1, 1))

    def test_public_isolation(self):
        admin = self.admin()
        eid = self.event(admin, dietary_restrictions='private synthetic')
        row = em.get_public_event(eid)
        self.assertEqual(set(row), {'id','type_id','location','date','status','statusSlug','typeName','typeSlug'})
        self.assertNotIn('private synthetic', repr(row))
        self.assertIn(eid, [r['id'] for r in em.get_public_events(search=row['location'])])

    def test_internal_access(self):
        admin = self.admin()
        eid = self.event(admin)
        self.assertEqual(self.own(em.get_internal_event, admin, eid)['id'], eid)
        with self.assertRaises(AuthorizationError):
            self.own(em.get_internal_event, self.member(), eid)

    def test_update_persistence(self):
        admin = self.admin()
        eid = self.event(admin)
        self.assertTrue(self.own(em.update_event, admin, eid, attendance=7, current_costs='0.30'))
        self.assertEqual(self.row(eid)['attendance'], 7)
        self.assertEqual(self.row(eid)['current_costs'], Decimal('0.30'))
        self.assertFalse(self.own(em.update_event, admin, eid, attendance=7))

    def test_nonadmin_financial_denial(self):
        admin = self.admin()
        eid = self.event(admin)
        volunteer = self.volunteer(admin)
        before = self.row(eid)
        with self.assertRaises(AuthorizationError):
            self.own(em.update_event, volunteer, eid, current_costs='1.00')
        self.assertEqual(self.row(eid), before)

    def test_valid_transitions(self):
        admin = self.admin()
        eid = self.event(admin)
        for status in ('active', 'completed'):
            self.assertTrue(self.own(em.set_event_status, admin, eid, status))
            self.assertEqual(self.row(eid)['status'], status)
        self.assertFalse(self.own(em.set_event_status, admin, eid, 'completed'))

    def test_invalid_transition(self):
        admin = self.admin()
        eid = self.event(admin)
        with self.assertRaises(ConflictError):
            self.own(em.set_event_status, admin, eid, 'completed')
        self.assertEqual(self.row(eid)['status'], 'upcoming')

    def test_closed_event(self):
        admin = self.admin()
        eid = self.event(admin)
        self.own(em.set_event_status, admin, eid, 'cancelled')
        before = self.row(eid)
        with self.assertRaises(ConflictError):
            self.own(em.update_event, admin, eid, attendance=4)
        self.assertEqual(self.row(eid), before)

    def test_event_type_duplicate(self):
        admin = self.admin()
        tid, slug = self.event_type(admin)
        with self.assertRaises(ConflictError):
            self.own(em.save_event_type, admin, slug, slug)
        self.assertEqual(self.read('SELECT id FROM event_types WHERE slug=%s', (slug,)), [{'id':tid}])

    def test_audit_persistence(self):
        admin = self.admin()
        eid = self.event(admin)
        before = self.read('SELECT * FROM audit_logs WHERE performed_by=%s ORDER BY id', (admin,))
        self.own(em.update_event, admin, eid, attendance=3)
        after = self.read('SELECT * FROM audit_logs WHERE performed_by=%s ORDER BY id', (admin,))
        self.assertEqual(len(after), len(before)+1)
        self.assertEqual(after[-1]['entity_id'], eid)

    def test_audit_rollback(self):
        admin = self.admin()
        eid = self.event(admin)
        before = self.row(eid)
        audit = self.read('SELECT * FROM audit_logs WHERE performed_by=%s ORDER BY id', (admin,))
        original = em.AuditLog.record
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('Intentional audit failure')
        with patch.object(em.AuditLog, 'record', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'Intentional audit failure'):
                self.own(em.update_event, admin, eid, attendance=9)
        self.assertEqual(self.row(eid), before)
        self.assertEqual(self.read('SELECT * FROM audit_logs WHERE performed_by=%s ORDER BY id', (admin,)), audit)

    def test_effective_permission_denial(self):
        admin = self.admin()
        eid = self.event(admin)
        other = self.admin()
        self.own(am.deny_account_permission, admin, other, 'events.edit')
        before = self.row(eid)
        with self.assertRaises(AuthorizationError):
            self.own(em.update_event, other, eid, attendance=4)
        self.assertEqual(self.row(eid), before)

if __name__ == '__main__':
    unittest.main(verbosity=2)
