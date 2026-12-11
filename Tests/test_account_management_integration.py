"""Account Management integration tests. Run only on the isolated test database."""
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from Database.database import get_connection, get_database_config, is_test_mode
from Logic import account_management as am
from Logic.authentication import validate_session
from Logic.logic_utils import AuthenticationError, AuthorizationError, ConflictError, ValidationError
from Model.token_model import Token
from Model.user_model import User
from Model.role_model import Role
from Model.restriction_model import PersonRestriction


@unittest.skipUnless(is_test_mode(), 'Requires ACM_TEST_MODE=1.')
class AccountManagementIntegrationTests(unittest.TestCase):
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
        self.addCleanup(self.cleanup_fixtures)
        # Validate each connection opened by the Logic transaction helper.
        p = patch('Logic.logic_utils.get_connection', side_effect=self.checked_connection)
        p.start()
        self.addCleanup(p.stop)

    def name(self):
        name = 'amtest_' + secrets.token_hex(12)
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

    def test_admin_summary_counts(self):
        admin = self.admin()
        before = self.own(am.get_admin_summary, admin)
        self.assertEqual(set(before), {'total_users', 'active_accounts',
                                      'pending_applications', 'active_restrictions'})
        for value in before.values():
            self.assertIs(type(value), int)
            self.assertGreaterEqual(value, 0)
        uid = self.member()
        r = self.register('Volunteer')
        self.conn.start_transaction()
        try:
            PersonRestriction.create('User', uid, 'Volunteer', 'Synthetic restriction', admin, self.conn)
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        expected = dict(before)
        expected['total_users'] += 2
        expected['active_accounts'] += 1
        expected['pending_applications'] += 1
        expected['active_restrictions'] += 1
        self.assertEqual(self.own(am.get_admin_summary, admin), expected)
        self.verified(r)
        self.own(am.approve_volunteer_application, admin, r.application_id)
        expected['active_accounts'] += 1
        expected['pending_applications'] -= 1
        self.assertEqual(self.own(am.get_admin_summary, admin), expected)
        self.own(am.suspend_account, admin, r.user_id)
        expected['active_accounts'] -= 1
        self.assertEqual(self.own(am.get_admin_summary, admin), expected)

    def test_admin_summary_non_admin(self):
        uid = self.member()
        with self.assertRaises(AuthorizationError):
            self.own(am.get_admin_summary, uid)

    def test_admin_summary_permission_denied(self):
        admin, actor = self.admin(), self.admin()
        self.write('INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by) SELECT %s,id,FALSE,%s FROM permissions WHERE name=%s',
                   (actor, admin, 'users.manage'))
        self.assertEqual(self.cur.rowcount, 1)
        with self.assertRaises(AuthorizationError):
            self.own(am.get_admin_summary, actor)

    def test_admin_summary_invalid_session(self):
        admin = self.admin()
        with self.assertRaises(AuthenticationError):
            am.get_admin_summary(admin, self.version(admin)+1)

    def test_admin_users_search_and_fields(self):
        admin = self.admin()
        name = self.name()
        r = self.register(name=name)
        uid = self.verified(r)
        for search in (name, name+'@example.invalid'):
            with self.subTest(search=search):
                result = self.own(am.get_admin_users, admin, search=search)
                self.assertEqual(result['pagination']['total_records'], 1)
                row = result['users'][0]
                self.assertEqual(row['id'], uid)
                self.assertEqual(row['email'], name+'@example.invalid')
                self.assertEqual(row['full_name'], 'Synthetic Account')
                self.assertEqual(set(row), {'id', 'username', 'email', 'first_name',
                                            'last_name', 'full_name', 'account_status',
                                            'email_verified', 'email_verified_at', 'roles',
                                            'created_at', 'last_login', 'is_current_user'})
                self.assertNotIn(r.verification_token.raw_token, repr(row))
        result = self.own(am.get_admin_users, admin, search='Synthetic', page_size=100)
        self.assertGreaterEqual(result['pagination']['total_records'], 2)

    def test_admin_users_combined_filters(self):
        admin, uid = self.admin(), self.member()
        self.own(am.assign_account_role, admin, uid, 'Donor')
        name = self.user(uid)['username']
        result = self.own(am.get_admin_users, admin, search=name, account_status='Active',
                          role_name='Donor', email_verified=True)
        self.assertEqual(result['pagination']['total_records'], 1)
        self.assertCountEqual(result['users'][0]['roles'], ['Attendee', 'Donor'])
        for filters in ({'email_verified': False}, {'role_name': 'Volunteer'},
                        {'account_status': 'Suspended'}):
            with self.subTest(filters=filters):
                result = self.own(am.get_admin_users, admin, search=name, **filters)
                self.assertEqual(result['users'], [])
                self.assertEqual(result['pagination']['total_records'], 0)
        r = self.register('Volunteer')
        result = self.own(am.get_admin_users, admin, search=self.user(r.user_id)['username'],
                          account_status='Pending', role_name='Unassigned', email_verified=False)
        self.assertEqual(result['pagination']['total_records'], 1)
        self.assertEqual(result['users'][0]['roles'], [])

    def test_admin_users_pagination(self):
        admin = self.admin()
        prefix = self.name()
        names = [prefix[:-2]+suffix for suffix in ('aa', 'bb', 'cc')]
        self.names.update(names)
        for name in reversed(names):
            self.register(name=name)
        options = dict(search=prefix[:-2], sort='username', page_size=2)
        first = self.own(am.get_admin_users, admin, **options)
        last = self.own(am.get_admin_users, admin, page=99, **options)
        self.assertEqual([row['username'] for row in first['users']], names[:2])
        self.assertEqual([row['username'] for row in last['users']], names[2:])
        self.assertEqual(first['pagination']['total_records'], 3)
        self.assertEqual(first['pagination']['total_pages'], 2)
        self.assertTrue(first['pagination']['has_next'])
        self.assertEqual(last['pagination']['page'], 2)
        self.assertTrue(last['pagination']['has_previous'])
        self.assertFalse(last['pagination']['has_next'])
        for sort in ('newest', 'oldest', 'name', 'status', 'last_login'):
            with self.subTest(sort=sort):
                result = self.own(am.get_admin_users, admin, search=prefix[:-2], sort=sort)
                self.assertCountEqual([row['username'] for row in result['users']], names)

    def test_admin_users_access(self):
        admin, actor = self.admin(), self.member()
        with self.assertRaises(AuthorizationError):
            self.own(am.get_admin_users, actor)
        with self.assertRaises(AuthenticationError):
            am.get_admin_users(admin, self.version(admin)+1)
        denied = self.admin()
        self.write('INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by) SELECT %s,id,FALSE,%s FROM permissions WHERE name=%s',
                   (denied, admin, 'users.manage'))
        self.assertEqual(self.cur.rowcount, 1)
        with self.assertRaises(AuthorizationError):
            self.own(am.get_admin_users, denied)

    def test_admin_users_invalid_parameters(self):
        admin = self.admin()
        for filters in ({'page': 0}, {'page_size': 0}, {'page_size': 101},
                        {'sort': 'invalid'}, {'account_status': 'invalid'},
                        {'role_name': 'invalid'}, {'email_verified': 'invalid'}):
            with self.subTest(filters=filters):
                with self.assertRaises(ValidationError):
                    self.own(am.get_admin_users, admin, **filters)

    def test_registration(self):
        for role in ('Attendee', 'Donor', 'Volunteer'):
            with self.subTest(role=role):
                r = self.register(role)
                self.assertEqual(self.user(r.user_id)['account_status'], 'Pending' if role=='Volunteer' else 'Active')
                self.assertIsNone(self.user(r.user_id)['email_verified_at'])
                self.assertTrue(Token.is_valid(r.verification_token.raw_token, 'EmailVerification'))
                self.assertEqual(Role.has_role(r.user_id, role), role!='Volunteer')
                self.assertTrue(self.audit(r.user_id))

    def test_duplicate_registration(self):
        name = self.name()
        self.register(name=name)
        with self.assertRaises(ConflictError):
            self.register(name=name)
        self.assertEqual(len(self.read('SELECT id FROM users WHERE username=%s', (name,))), 1)

    def test_concurrent_registration(self):
        name = self.name()
        barrier = Barrier(2, timeout=10)
        def worker():
            barrier.wait()
            try:
                self.register(name=name)
                return 'created'
            except ConflictError:
                return 'duplicate'
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            self.assertCountEqual([f.result(timeout=30) for f in futures], ['created','duplicate'])
        self.assertEqual(len(self.read('SELECT id FROM users WHERE username=%s', (name,))), 1)

    def test_application_approval(self):
        admin = self.admin()
        r = self.register('Volunteer')
        with self.assertRaises(ConflictError):
            self.own(am.approve_volunteer_application, admin, r.application_id)
        self.verified(r)
        result = self.own(am.approve_volunteer_application, admin, r.application_id)
        self.assertTrue(result.account_activated)
        self.assertTrue(Role.has_role(r.user_id, 'Volunteer'))
        self.assertEqual(self.user(r.user_id)['account_status'], 'Active')

    def test_application_rejection(self):
        admin = self.admin()
        r = self.register('Volunteer')
        result = self.own(am.reject_volunteer_application, admin, r.application_id, 'Synthetic rejection')
        self.assertTrue(result.account_rejected)
        self.assertEqual(self.user(r.user_id)['account_status'], 'Rejected')
        self.assertFalse(Token.is_valid(r.verification_token.raw_token, 'EmailVerification'))

    def test_existing_account_application(self):
        uid = self.member()
        r = self.own(am.submit_volunteer_application, uid, 'Synthetic application')
        with self.assertRaises(ConflictError):
            self.own(am.submit_volunteer_application, uid)
        rows = self.own(am.get_my_volunteer_applications, uid)
        self.assertEqual(rows[0]['id'], r.application_id)
        self.assertNotIn('review_notes', rows[0])
        self.assertEqual(self.user(uid)['account_status'], 'Active')

    def test_restricted_application(self):
        admin, uid = self.admin(), self.member()
        self.conn.start_transaction()
        try:
            PersonRestriction.create('User', uid, 'Volunteer', 'Synthetic restriction', admin, self.conn)
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        with self.assertRaises(AuthorizationError):
            self.own(am.submit_volunteer_application, uid)

    def test_status_lifecycle(self):
        admin, uid = self.admin(), self.member()
        old = self.version(uid)
        self.assertTrue(self.own(am.suspend_account, admin, uid).changed)
        with self.assertRaises(AuthenticationError):
            validate_session(uid, old)
        self.assertFalse(self.own(am.suspend_account, admin, uid).changed)
        self.assertTrue(self.own(am.disable_account, admin, uid).changed)
        self.assertTrue(self.own(am.restore_account, admin, uid).changed)
        self.assertEqual(self.user(uid)['account_status'], 'Active')

    def test_role_lifecycle(self):
        admin, uid = self.admin(), self.member()
        old = self.version(uid)
        self.assertTrue(self.own(am.assign_account_role, admin, uid, 'Donor').changed)
        self.assertTrue(Role.has_role(uid, 'Donor'))
        self.assertGreater(self.version(uid), old)
        self.assertFalse(self.own(am.assign_account_role, admin, uid, 'Donor').changed)
        self.assertTrue(self.own(am.remove_account_role, admin, uid, 'Donor').changed)
        self.assertFalse(Role.has_role(uid, 'Donor'))
        with self.assertRaises(ConflictError):
            self.own(am.remove_account_role, admin, uid, 'Attendee')
        with self.assertRaises(AuthorizationError):
            self.own(am.assign_account_role, admin, uid, 'Volunteer')

    def test_permission_lifecycle(self):
        admin, uid = self.admin(), self.member()
        permission = 'events.view_public'
        self.assertFalse(self.own(am.deny_account_permission, admin, uid, permission).is_allowed)
        self.assertTrue(self.own(am.allow_account_permission, admin, uid, permission).is_allowed)
        self.assertEqual(self.own(am.remove_account_permission_override, admin, uid, permission).override_state, 'Inherit')
        with self.assertRaises(AuthorizationError):
            self.own(am.allow_account_permission, admin, uid, 'users.assign_roles')

    def test_permission_self_modification(self):
        admin = self.admin()
        before, audits = self.version(admin), self.audit(admin)
        for state in ('Allow', 'Deny', 'Inherit'):
            with self.subTest(state=state):
                with self.assertRaises(AuthorizationError):
                    self.own(am.set_account_permission_override, admin, admin, 'events.view_public', state)
        self.assertEqual(self.version(admin), before)
        self.assertEqual(self.audit(admin), audits)

    def test_permission_unauthorized_actor(self):
        actor, uid = self.member(), self.member()
        before, audits = self.version(uid), self.audit(uid)
        with self.assertRaises(AuthorizationError):
            self.own(am.deny_account_permission, actor, uid, 'events.view_public')
        self.assertEqual(self.version(uid), before)
        self.assertEqual(self.audit(uid), audits)

    def test_permission_admin_explicit_denial(self):
        admin, actor, uid = self.admin(), self.admin(), self.member()
        self.write('INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by) SELECT %s,id,FALSE,%s FROM permissions WHERE name=%s',
                   (actor, admin, 'users.manage_permissions'))
        before, audits = self.version(uid), self.audit(uid)
        with self.assertRaises(AuthorizationError):
            self.own(am.deny_account_permission, actor, uid, 'events.view_public')
        self.assertEqual(self.version(uid), before)
        self.assertEqual(self.audit(uid), audits)

    def test_permission_inactive_target(self):
        admin, uid = self.admin(), self.member()
        permission = 'events.view_public'
        self.own(am.deny_account_permission, admin, uid, permission)
        self.own(am.suspend_account, admin, uid)
        before, audits = self.version(uid), self.audit(uid)
        for state in ('Allow', 'Deny'):
            with self.subTest(state=state):
                with self.assertRaises(ConflictError):
                    self.own(am.set_account_permission_override, admin, uid, permission, state)
        self.assertEqual(self.version(uid), before)
        self.assertEqual(self.audit(uid), audits)
        self.assertTrue(self.own(am.remove_account_permission_override, admin, uid, permission).changed)
        self.assertIsNone(am.Permission.get_user_override(uid, permission))

    def test_permission_legacy_protected_override(self):
        admin, uid = self.admin(), self.member()
        permission = 'users.assign_roles'
        self.write('INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by) SELECT %s,id,TRUE,%s FROM permissions WHERE name=%s',
                   (uid, admin, permission))
        self.assertIsNotNone(am.Permission.get_user_override(uid, permission))
        self.assertFalse(am.Permission.has_permission(uid, permission))
        for state in ('Allow', 'Deny'):
            with self.subTest(state=state):
                with self.assertRaises(AuthorizationError):
                    self.own(am.set_account_permission_override, admin, uid, permission, state)
        before = self.version(uid)
        result = self.own(am.remove_account_permission_override, admin, uid, permission)
        self.assertTrue(result.changed)
        self.assertEqual(result.previous_state, 'Allow')
        self.assertFalse(result.is_allowed)
        self.assertIsNone(am.Permission.get_user_override(uid, permission))
        self.assertGreater(self.version(uid), before)

    def test_permission_session_invalidation_and_noop(self):
        admin, uid = self.admin(), self.member()
        permission = 'events.view_public'
        for state in ('Deny', 'Allow', 'Inherit'):
            with self.subTest(state=state):
                before, audits = self.version(uid), self.audit(uid)
                result = self.own(am.set_account_permission_override, admin, uid, permission, state)
                self.assertTrue(result.changed)
                self.assertGreater(self.version(uid), before)
                self.assertEqual(len(self.audit(uid)), len(audits)+1)
                with self.assertRaises(AuthenticationError):
                    validate_session(uid, before)
                current, audits = self.version(uid), self.audit(uid)
                result = self.own(am.set_account_permission_override, admin, uid, permission, state)
                self.assertFalse(result.changed)
                self.assertEqual(self.version(uid), current)
                self.assertEqual(self.audit(uid), audits)

    def test_permission_audit_rollback(self):
        admin, uid = self.admin(), self.member()
        permission = 'events.view_public'
        before, audits = self.version(uid), self.audit(uid)
        allowed = am.Permission.has_permission(uid, permission)
        original = am.AuditLog.record
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('Intentional audit failure')
        with patch.object(am.AuditLog, 'record', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'Intentional audit failure'):
                self.own(am.deny_account_permission, admin, uid, permission)
        self.assertIsNone(am.Permission.get_user_override(uid, permission))
        self.assertEqual(am.Permission.has_permission(uid, permission), allowed)
        self.assertEqual(self.version(uid), before)
        self.assertEqual(self.audit(uid), audits)

    def test_profile(self):
        uid = self.member()
        old = self.own(am.get_my_profile, uid)
        self.assertTrue(self.own(am.update_my_profile, uid, first_name='Updated').changed)
        new = self.own(am.get_my_profile, uid)
        self.assertEqual(new['first_name'], 'Updated')
        self.assertEqual(new['last_name'], old['last_name'])
        self.assertFalse(self.own(am.update_my_profile, uid, first_name='Updated').changed)

    def test_username_change(self):
        uid = self.member()
        old = self.version(uid)
        name = self.name()
        self.assertTrue(self.own(am.change_my_username, uid, name, self.PASSWORD).session_invalidated)
        self.assertEqual(self.user(uid)['username'], name)
        with self.assertRaises(AuthenticationError):
            validate_session(uid, old)

    def test_email_change(self):
        uid = self.member()
        old = self.version(uid)
        self.conn.start_transaction()
        try:
            token = Token.issue_password_reset(uid, self.conn)
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        email = self.name()+'@example.invalid'
        result = self.own(am.change_my_email, uid, email, self.PASSWORD)
        self.assertTrue(result.requires_email_verification)
        self.assertEqual(self.user(uid)['email'], email)
        self.assertIsNone(self.user(uid)['email_verified_at'])
        self.assertFalse(Token.is_valid(token.raw_token, 'PasswordReset'))
        self.assertTrue(Token.is_valid(result.verification_token.raw_token, 'EmailVerification'))
        with self.assertRaises(AuthenticationError):
            validate_session(uid, old)

    def test_phone_and_interest(self):
        uid = self.member()
        self.assertTrue(self.own(am.change_my_phone, uid, '+18595550123').changed)
        self.assertTrue(self.own(am.update_my_volunteer_interest, uid, True).changed)
        profile = self.own(am.get_my_profile, uid)
        self.assertTrue(profile['volunteer_interest'])
        self.assertFalse(profile['phone_verified'])
        self.assertFalse(Role.has_role(uid, 'Volunteer'))

    def test_preferences(self):
        uid = self.member()
        self.assertTrue(self.own(am.update_my_notification_preferences, uid, email_notifications=True).changed)
        self.assertTrue(self.own(am.get_my_notification_preferences, uid)['email_notifications'])
        self.own(am.update_my_preferred_contact, uid, 'SMS')
        self.assertIsNotNone(self.own(am.get_my_preferred_contact, uid)['contact_warning'])
        with self.assertRaises(ValidationError):
            self.own(am.update_my_notification_preferences, uid, sms_notifications=True)
        self.assertFalse(self.own(am.get_my_notification_preferences, uid)['sms_notifications'])

    def test_landing_page(self):
        admin, uid = self.admin(), self.member()
        self.assertEqual(self.own(am.get_my_default_page, uid)['resolved_page'], 'events')
        self.own(am.deny_account_permission, admin, uid, 'events.view_public')
        page = self.own(am.get_my_default_page, uid)
        self.assertIsNone(page['resolved_page'])
        self.assertEqual(page['default_page'], 'events')

    def test_admin_view(self):
        admin, uid = self.admin(), self.member()
        self.assertTrue(self.own(am.update_my_admin_view, admin, True).changed)
        self.assertTrue(self.own(am.get_my_admin_view, admin)['admin_view_enabled'])
        with self.assertRaises(AuthorizationError):
            self.own(am.update_my_admin_view, uid, True)

    def test_audit_rollback(self):
        uid = self.member()
        before = self.own(am.get_my_profile, uid)
        audits = self.audit(uid)
        original = am.AuditLog.record
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('Intentional audit failure')
        with patch.object(am.AuditLog, 'record', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'Intentional audit failure'):
                self.own(am.update_my_profile, uid, first_name='Rollback')
        self.assertEqual(self.own(am.get_my_profile, uid), before)
        self.assertEqual(self.audit(uid), audits)

    def test_audit_confidentiality(self):
        r = self.register()
        uid = self.verified(r)
        self.own(am.update_my_profile, uid, first_name='PrivateSyntheticName')
        audit = repr(self.audit(uid))
        for secret in (self.PASSWORD, r.verification_token.raw_token, self.user(uid)['email'], 'PrivateSyntheticName'):
            self.assertNotIn(secret, audit)

    def test_last_usable_admin_email_change(self):
        # Never modify pre-existing administrators. Skip if this fixture is not alone.
        uid = self.admin()
        self.conn.start_transaction()
        try:
            Role.lock_admin_guard(self.conn)
            self.cur.execute("SELECT DISTINCT u.id FROM users u JOIN user_roles ur ON ur.user_id=u.id JOIN roles r ON r.id=ur.role_id WHERE r.name='Admin' AND u.account_status='Active'")
            others = [row['id'] for row in self.cur.fetchall() if row['id'] != uid]
            usable = any(am._is_usable_admin(other, self.conn) for other in others)
        finally:
            self.conn.rollback()
        if usable:
            self.skipTest('Existing usable administrator; isolated last-admin scenario unavailable')
        with self.assertRaises(ConflictError):
            self.own(am.change_my_email, uid, self.name()+'@example.invalid', self.PASSWORD)
        self.assertIsNotNone(self.user(uid)['email_verified_at'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
