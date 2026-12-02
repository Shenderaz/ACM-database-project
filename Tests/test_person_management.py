"""Unit tests for authorized person workflows; no database access."""
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch
from datetime import date
from decimal import Decimal
from Logic import person_management as pm
from Logic.logic_utils import AuthorizationError, ValidationError, ConflictError, NotFoundError


class TestPersonManagement(unittest.TestCase):
    def setUp(self):
        self.conn = Mock()
        self.events = []
        @contextmanager
        def transaction():
            try:
                yield self.conn
            except BaseException:
                self.events.append('rollback')
                raise
            else:
                self.events.append('commit')
        for name, replacement in [('logic_transaction', transaction), ('require_transaction_permission', Mock()), ('_audit', Mock())]:
            p = patch.object(pm, name, replacement)
            p.start()
            self.addCleanup(p.stop)

    def test_own_list(self):
        with patch.object(pm.Volunteer, 'get_by_user_id', return_value=[]) as get:
            self.assertEqual(pm.get_my_person_records(1, 2, 'Volunteer'), [])
            get.assert_called_once_with(1, connection=self.conn)
        pm.require_transaction_permission.assert_called_once_with(1, 2, 'volunteers.view_own', self.conn, admin_required=False, target_user_ids=())

    def test_own_detail_denied(self):
        with patch.object(pm, 'require_person_owner', side_effect=AuthorizationError('denied')):
            with self.assertRaises(AuthorizationError):
                pm.get_my_person_record(1, 2, 'Donor', 3)
        self.assertEqual(self.events, ['rollback'])

    def test_volunteer_list_admin(self):
        with patch.object(pm.Volunteer, 'get_all', return_value=[]):
            pm.get_person_records(1, 2, 'Volunteer')
        pm.require_transaction_permission.assert_called_once_with(1, 2, 'volunteers.view_all', self.conn, admin_required=True, target_user_ids=())

    def test_denied_before_query(self):
        pm.require_transaction_permission.side_effect = AuthorizationError('denied')
        with patch.object(pm.Attendee, 'get_all') as get:
            with self.assertRaises(AuthorizationError):
                pm.get_person_records(1, 2, 'Attendee')
            get.assert_not_called()

    def test_attendee_create(self):
        def save(record, connection=None):
            self.assertEqual(record.entry_type, 'Staff Entry')
            self.assertIs(connection, self.conn)
            record.id = 7
        with patch.object(pm.Attendee, 'save', autospec=True, side_effect=save):
            self.assertEqual(pm.create_person(1, 2, 'Attendee', personal_identifier='Synthetic', preferred_contact='email'), 7)
        pm.require_transaction_permission.assert_called_once_with(1, 2, 'attendees.create', self.conn, admin_required=False, target_user_ids=())
        self.assertEqual(self.events, ['commit'])
        self.assertNotIn('Synthetic', repr(pm._audit.call_args))

    def test_create_rejects_account_link(self):
        # The actor ID is already bound; Python rejects a second user_id.
        with patch.object(pm.Attendee, 'save') as save:
            with self.assertRaises(TypeError):
                pm.create_person(1, 2, 'Attendee', user_id=9)
            with self.assertRaises(ValidationError):
                pm._fields('Attendee', {'user_id': 9})
            with self.assertRaises(ValidationError):
                pm.create_person(1, 2, 'Attendee', userId=9)
            save.assert_not_called()
        pm._audit.assert_not_called()

    def test_create_rejects_survey_impersonation(self):
        with self.assertRaises(ValidationError):
            pm.create_person(1, 2, 'Attendee', entry_type='Survey')

    def test_invalid_fields(self):
        for kind, fields in [('Volunteer', {'hours_contributed': -1}), ('Volunteer', {'age': True}), ('Donor', {'amount_donated': '10.00'}), ('Donor', {'last_donation_date': date.today()}), ('Attendee', {'personal_identifier': ' '})]:
            with self.subTest(kind=kind, fields=fields), self.assertRaises(ValidationError):
                pm._fields(kind, fields)

    def test_invalid_ids(self):
        for value in (True, 0, -1, '1', 2147483648):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                pm._id(value)

    def test_invalid_kind(self):
        with self.assertRaises(ValidationError):
            pm.get_my_person_records(1, 2, 'User')

    def test_donation_history_own(self):
        with patch.object(pm, 'require_person_owner') as owner, patch.object(pm.Donor, 'get_donations', return_value=[]) as get:
            pm.get_donor_donations(1, 2, 3)
            owner.assert_called_once_with(1, 2, 'Donor', 3, connection=self.conn)
            get.assert_called_once_with(3, connection=self.conn)

    def test_donation_restricted(self):
        with patch.object(pm, '_lock'), patch.object(pm.PersonRestriction, 'is_person_restricted', return_value=True), patch.object(pm.Donor, 'add_donation') as add:
            with self.assertRaises(AuthorizationError):
                pm.record_donation(1, 2, 3, '2026-01-01', 'money', '10.25')
            add.assert_not_called()
        self.assertEqual(self.events, ['rollback'])

    def test_donation_exact(self):
        with patch.object(pm, '_lock', return_value=Mock(user_id=8)), patch.object(pm.PersonRestriction, 'is_person_restricted', return_value=False), patch.object(pm.Donor, 'add_donation', return_value=9) as add:
            self.assertEqual(pm.record_donation(1, 2, 3, '2026-01-01', 'money', '10.25'), 9)
            add.assert_called_once_with(3, date(2026,1,1), 'money', Decimal('10.25'), None, connection=self.conn)
        pm.require_transaction_permission.assert_called_once_with(1, 2, 'donors.edit', self.conn, admin_required=True, target_user_ids=())

    def test_link_conflict(self):
        with patch.object(pm, '_lock', return_value={'userId': 9}), patch.object(pm.Attendee, 'link_user') as link:
            with self.assertRaises(ConflictError):
                pm.set_person_account_link(1, 2, 'Attendee', 3, 4, True)
            link.assert_not_called()

    def test_link_requires_role(self):
        with patch.object(pm, '_lock', return_value={'userId': None}), patch.object(pm.User, 'get_by_id'), patch.object(pm.Role, 'has_role', return_value=False), patch.object(pm.Attendee, 'link_user') as link:
            with self.assertRaises(AuthorizationError):
                pm.set_person_account_link(1, 2, 'Attendee', 3, 4, True)
            link.assert_not_called()

    def test_unlink_restrictions(self):
        for status in ('Active', 'Scheduled'):
            with self.subTest(status=status), patch.object(pm, '_lock', return_value={'userId': 4}), patch.object(pm.PersonRestriction, 'get_target_restrictions', return_value=[{'restriction_status':status}]), patch.object(pm.Attendee, 'unlink_user') as unlink:
                with self.assertRaises(ConflictError):
                    pm.set_person_account_link(1, 2, 'Attendee', 3, 4, False)
                unlink.assert_not_called()

    def test_revoke_missing(self):
        with patch.object(pm.PersonRestriction, 'get_by_id', return_value=None):
            with self.assertRaises(NotFoundError):
                pm.revoke_restriction(1, 2, 3)

    def test_revoke_noop(self):
        with patch.object(pm.PersonRestriction, 'get_by_id', return_value={'user_id':4}), patch.object(pm.PersonRestriction, 'revoke', return_value=False):
            self.assertFalse(pm.revoke_restriction(1, 2, 3))
        pm._audit.assert_not_called()

    def test_audit_failure_rolls_back(self):
        pm._audit.side_effect = RuntimeError('audit failed')
        with patch.object(pm.Attendee, 'save', autospec=True, side_effect=lambda record, connection: setattr(record, 'id', 7)):
            with self.assertRaises(RuntimeError):
                pm.create_person(1, 2, 'Attendee', personal_identifier='Synthetic', preferred_contact='email')
        self.assertEqual(self.events, ['rollback'])


    def test_attendee_new_fields(self):
        self.assertEqual(pm._fields('Attendee', {'name': ' Synthetic ', 'volunteer_interest': True, 'first_shared_at': '2026-01-01'}), {'name': 'Synthetic', 'volunteer_interest': True, 'first_shared_at': date(2026, 1, 1)})
        for fields in ({'name': 'x'*151}, {'volunteer_interest': 'false'}, {'volunteer_interest': 1}, {'first_shared_at': '20260101'}, {'first_shared_at': '2026-02-30'}, {'age': 0}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                pm._fields('Attendee', fields)
        self.assertEqual(pm._fields('Attendee', {'name': None, 'first_shared_at': None}), {'name': None, 'first_shared_at': None})

    def test_attendee_stats_permission(self):
        with patch.object(pm.Attendee, 'get_stats', return_value={'totalProfiles': 2}) as stats:
            self.assertEqual(pm.get_attendee_stats(1, 2), {'totalProfiles': 2})
            stats.assert_called_once_with(connection=self.conn)
        pm.require_transaction_permission.assert_called_once_with(1, 2, 'attendees.view_all', self.conn, admin_required=False, target_user_ids=())

    def test_attendee_edit_denied(self):
        pm.require_transaction_permission.side_effect = AuthorizationError('denied')
        with patch.object(pm.Attendee, 'update') as update:
            with self.assertRaises(AuthorizationError):
                pm.update_person(1, 2, 'Attendee', 3, name='Synthetic')
            update.assert_not_called()
        pm.require_transaction_permission.assert_called_once_with(1, 2, 'attendees.edit', self.conn, admin_required=True, target_user_ids=())

if __name__ == '__main__':
    unittest.main()
