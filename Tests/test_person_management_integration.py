"""Person Management integration tests. Run only on the isolated test database."""
import secrets
import unittest
from unittest.mock import patch

from Database.database import get_connection, get_database_config, is_test_mode
from Logic import account_management as am
from Logic import person_management as pm
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from Logic.authentication import validate_session
from Logic.logic_utils import AuthenticationError, AuthorizationError, ConflictError, ValidationError
from Model.token_model import Token
from Model.user_model import User
from Model.role_model import Role
from Model.restriction_model import PersonRestriction


@unittest.skipUnless(is_test_mode(), 'Requires ACM_TEST_MODE=1.')
class PersonManagementIntegrationTests(unittest.TestCase):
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
        self.person_names = {kind: set() for kind in ('Attendee', 'Volunteer', 'Donor')}
        self.addCleanup(self.cleanup_fixtures)
        # Validate each connection opened by the Logic transaction helper.
        p = patch('Logic.logic_utils.get_connection', side_effect=self.checked_connection)
        p.start()
        self.addCleanup(p.stop)

    def name(self):
        name = 'pmtest_' + secrets.token_hex(12)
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
            # Reserve names before creation, so failed assertions cannot leak rows.
            for kind, table, column, restriction_column in (
                ('Attendee', 'attendees', 'personal_identifier', 'attendee_id'),
                ('Volunteer', 'volunteers', 'fullname', 'volunteer_id'),
                ('Donor', 'donors', 'fullname', 'donor_id'),
            ):
                for name in self.person_names[kind]:
                    self.cur.execute(f'SELECT id FROM {table} WHERE {column}=%s FOR UPDATE', (name,))
                    for row in self.cur.fetchall():
                        pid = row['id']
                        self.cur.execute(f'DELETE FROM person_restrictions WHERE {restriction_column}=%s', (pid,))
                        self.cur.execute(f'DELETE FROM {table} WHERE id=%s', (pid,))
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

    def person(self, actor, kind, **fields):
        name = 'pmrecord_' + secrets.token_hex(16)
        self.person_names[kind].add(name)
        field = {'Attendee': 'personal_identifier', 'Volunteer': 'fullname', 'Donor': 'name'}[kind]
        return self.own(pm.create_person, actor, kind, **{field: name, 'preferred_contact': 'email', **fields})

    def link(self, admin, kind, pid, uid, linked=True):
        return self.own(pm.set_person_account_link, admin, kind, pid, uid, linked)

    def test_attendee_staff_entry(self):
        admin = self.admin()
        volunteer = self.volunteer(admin)
        pid = self.person(volunteer, 'Attendee')
        row = self.own(pm.get_person_record, volunteer, 'Attendee', pid)
        self.assertEqual(row['entryType'], 'Staff Entry')
        self.assertIsNone(row['userId'])
        with self.assertRaises(AuthorizationError):
            self.person(self.member(), 'Attendee')

    def test_attendee_ownership(self):
        admin, owner, other = self.admin(), self.member(), self.member()
        pid = self.person(admin, 'Attendee')
        self.assertTrue(self.link(admin, 'Attendee', pid, owner))
        self.assertIn(pid, [r['id'] for r in self.own(pm.get_my_person_records, owner, 'Attendee')])
        with self.assertRaises(AuthorizationError):
            self.own(pm.get_my_person_record, other, 'Attendee', pid)
        with self.assertRaises(AuthorizationError):
            self.own(pm.get_person_records, owner, 'Attendee')
        self.assertTrue(self.link(admin, 'Attendee', pid, owner, False))
        self.assertEqual(self.own(pm.get_my_person_records, owner, 'Attendee'), [])

    def test_volunteer_hours(self):
        admin = self.admin()
        uid = self.volunteer(admin)
        pid = self.person(admin, 'Volunteer', hours_contributed=4)
        self.link(admin, 'Volunteer', pid, uid)
        self.assertEqual(self.own(pm.get_my_person_record, uid, 'Volunteer', pid).hours_contributed, 4)
        with self.assertRaises(AuthorizationError):
            self.own(pm.get_person_records, uid, 'Volunteer')
        with self.assertRaises(AuthorizationError):
            self.own(pm.update_person, uid, 'Volunteer', pid, hours_contributed=9)
        self.assertTrue(self.own(pm.update_person, admin, 'Volunteer', pid, hours_contributed=6))
        self.assertEqual(self.own(pm.get_my_person_record, uid, 'Volunteer', pid).hours_contributed, 6)

    def test_donation_precision_and_edit(self):
        admin = self.admin()
        uid = self.verified(self.register('Donor'))
        pid = self.person(admin, 'Donor')
        self.link(admin, 'Donor', pid, uid)
        for amount in ('0.10', '0.20'):
            self.own(pm.record_donation, admin, pid, date.today(), 'money', amount)
        self.own(pm.update_person, admin, 'Donor', pid, status='lapsed')
        row = self.read('SELECT amount_donated FROM donors WHERE id=%s', (pid,))[0]
        self.assertEqual(row['amount_donated'], Decimal('0.30'))
        self.assertEqual(len(self.own(pm.get_donor_donations, uid, pid)), 2)
        with self.assertRaises(AuthorizationError):
            self.own(pm.get_donor_donations, self.member(), pid)
        with self.assertRaises(AuthorizationError):
            self.own(pm.record_donation, uid, pid, date.today(), 'money', '1.00')
        with self.assertRaises(ValidationError):
            self.own(pm.update_person, admin, 'Donor', pid, amount_donated='0.00')

    def test_link_role_and_conflict(self):
        admin, attendee = self.admin(), self.member()
        donor = self.verified(self.register('Donor'))
        other = self.verified(self.register('Donor'))
        pid = self.person(admin, 'Donor')
        with self.assertRaises(AuthorizationError):
            self.link(admin, 'Donor', pid, attendee)
        self.assertTrue(self.link(admin, 'Donor', pid, donor))
        self.assertFalse(self.link(admin, 'Donor', pid, donor))
        with self.assertRaises(ConflictError):
            self.link(admin, 'Donor', pid, other)
        with self.assertRaises(AuthorizationError):
            self.link(donor, 'Donor', pid, donor, False)

    def test_restriction_lifecycle(self):
        admin = self.admin()
        uid = self.verified(self.register('Donor'))
        pid = self.person(admin, 'Donor')
        self.link(admin, 'Donor', pid, uid)
        for start in (None, datetime.now(timezone.utc) + timedelta(days=2)):
            rid = self.own(pm.create_restriction, admin, 'Donor', pid, 'Donor', 'Synthetic restriction', start_date=start)
            with self.assertRaises(ConflictError):
                self.link(admin, 'Donor', pid, uid, False)
            if start is None:
                with self.assertRaises(AuthorizationError):
                    self.own(pm.record_donation, admin, pid, date.today(), 'money', '1.00')
            self.assertTrue(self.own(pm.revoke_restriction, admin, rid))
            self.assertFalse(self.own(pm.revoke_restriction, admin, rid))
        self.assertTrue(self.link(admin, 'Donor', pid, uid, False))

    def test_effective_permission_denial(self):
        admin = self.admin()
        uid = self.volunteer(admin)
        self.own(am.deny_account_permission, admin, uid, 'attendees.create')
        with self.assertRaises(AuthorizationError):
            self.person(uid, 'Attendee')

    def test_audit_rollback_and_privacy(self):
        admin = self.admin()
        pid = self.person(admin, 'Donor')
        before = self.read('SELECT * FROM audit_logs WHERE performed_by=%s ORDER BY id', (admin,))
        original = pm.AuditLog.record
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('Intentional audit failure')
        with patch.object(pm.AuditLog, 'record', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'Intentional audit failure'):
                self.own(pm.record_donation, admin, pid, date.today(), 'money', '1.25')
        self.assertEqual(self.read('SELECT amount_donated FROM donors WHERE id=%s', (pid,))[0]['amount_donated'], Decimal('0.00'))
        self.assertEqual(self.read('SELECT id FROM donations WHERE donor_id=%s', (pid,)), [])
        self.assertEqual(self.read('SELECT * FROM audit_logs WHERE performed_by=%s ORDER BY id', (admin,)), before)
        self.own(pm.update_person, admin, 'Donor', pid, email='private-synthetic@example.invalid')
        self.assertNotIn('private-synthetic@example.invalid', repr(self.read('SELECT * FROM audit_logs WHERE performed_by=%s', (admin,))))


    def test_attendee_profile_fields_and_edit(self):
        admin, owner = self.admin(), self.member()
        volunteer = self.volunteer(admin)
        pid = self.person(volunteer, 'Attendee', name='Synthetic Name', volunteer_interest=True, first_shared_at='2026-01-01')
        self.link(admin, 'Attendee', pid, owner)
        row = self.own(pm.get_my_person_record, owner, 'Attendee', pid)
        self.assertEqual(row['name'], 'Synthetic Name')
        self.assertTrue(row['volunteerInterest'])
        self.assertEqual(row['firstSharedAt'], date(2026, 1, 1))
        with self.assertRaises(AuthorizationError):
            self.own(pm.update_person, volunteer, 'Attendee', pid, name='Denied')
        self.assertTrue(self.own(pm.update_person, admin, 'Attendee', pid, name=None, volunteer_interest=False))
        self.assertFalse(self.own(pm.update_person, admin, 'Attendee', pid, name=None))
        row = self.own(pm.get_my_person_record, owner, 'Attendee', pid)
        self.assertIsNone(row['name'])
        self.assertFalse(row['volunteerInterest'])
        self.assertEqual(row['userId'], owner)
        self.assertEqual(row['firstSharedAt'], date(2026, 1, 1))
        self.assertEqual(row['entryType'], 'Staff Entry')
        self.assertNotIn('Synthetic Name', repr(self.read('SELECT * FROM audit_logs WHERE performed_by IN (%s,%s)', (admin, volunteer))))

    def test_attendee_stats_access(self):
        admin = self.admin()
        volunteer = self.volunteer(admin)
        self.person(volunteer, 'Attendee', volunteer_interest=True, first_shared_at=date.today())
        stats = self.own(pm.get_attendee_stats, volunteer)
        self.assertGreaterEqual(stats['totalProfiles'], 1)
        self.assertGreaterEqual(stats['volunteerInterest'], 1)
        with self.assertRaises(AuthorizationError):
            self.own(pm.get_attendee_stats, self.member())

if __name__ == '__main__':
    unittest.main(verbosity=2)
