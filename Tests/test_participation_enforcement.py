"""Supplemental participation enforcement unit tests; no database required."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

from Logic import authorization as auth
from Logic import person_management as pm
from Logic.logic_utils import AuthorizationError, ValidationError


class TestParticipationAuthorization(unittest.TestCase):
    def setUp(self):
        self.conn = Mock(in_transaction=True)
        self.identity = SimpleNamespace(user_id=7, has_full_access=True)
        self.session = self.mock('validate_session', return_value=self.identity)
        self.restriction = self.mock('PersonRestriction')
        self.restriction.is_user_restricted.return_value = False
        self.restriction.is_person_restricted.return_value = False
        self.person = Mock()
        self.mock('PERSON_MODELS', new={kind: self.person for kind in ('Donor', 'Volunteer', 'Attendee')})

    def mock(self, name, **kwargs):
        p = patch.object(auth, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_all_account_participation_types(self):
        for kind in ('Donor', 'Volunteer', 'Attendee'):
            for restricted in (False, True):
                with self.subTest(kind=kind, restricted=restricted):
                    check = self.restriction.is_user_restricted
                    check.reset_mock()
                    check.return_value = restricted
                    if restricted:
                        with self.assertRaises(AuthorizationError):
                            auth.require_unrestricted_participation(7, 3, kind, self.conn)
                    else:
                        self.assertIs(auth.require_unrestricted_participation(7, 3, kind, self.conn), self.identity)
                    check.assert_called_once_with(7, kind, connection=self.conn)

    def test_all_person_participation_types(self):
        for kind in ('Donor', 'Volunteer', 'Attendee'):
            for restricted in (False, True):
                with self.subTest(kind=kind, restricted=restricted):
                    check = self.restriction.is_person_restricted
                    check.reset_mock()
                    check.return_value = restricted
                    self.person.get_by_id.return_value = {'userId': None} if kind == 'Attendee' else SimpleNamespace(user_id=None)
                    if restricted:
                        with self.assertRaises(AuthorizationError):
                            auth.require_unrestricted_person(kind, 19, self.conn)
                    else:
                        self.assertIs(auth.require_unrestricted_person(kind, 19, self.conn), self.person.get_by_id.return_value)
                    check.assert_called_once_with(kind, 19, restriction_type=kind, connection=self.conn)

    def test_limited_session_rejected_before_restriction_check(self):
        self.identity.has_full_access = False
        with self.assertRaises(AuthorizationError):
            auth.require_unrestricted_participation(7, 3, 'Volunteer', self.conn)
        self.restriction.is_user_restricted.assert_not_called()

    def test_missing_person_rejected_before_restriction_check(self):
        self.person.get_by_id.return_value = None
        with self.assertRaises(AuthorizationError):
            auth.require_unrestricted_person('Attendee', 19, self.conn)
        self.restriction.is_person_restricted.assert_not_called()

    def test_invalid_person_type_rejected(self):
        for kind in ('User', 'All', None, []):
            with self.subTest(kind=kind), self.assertRaises(ValidationError):
                auth.require_unrestricted_person(kind, 19, self.conn)
        self.person.get_by_id.assert_not_called()
        self.restriction.is_person_restricted.assert_not_called()


class TestDonationParticipation(unittest.TestCase):
    def setUp(self):
        self.conn = Mock(in_transaction=True)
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
        self.permission = self.mock(pm, 'require_transaction_permission')
        self.mock(pm, 'logic_transaction', new=transaction)
        self.lock = self.mock(pm, '_lock', return_value=SimpleNamespace(user_id=8))
        self.audit = self.mock(pm, '_audit')
        self.check = self.mock(pm.PersonRestriction, 'is_person_restricted', return_value=False)
        self.add = self.mock(pm.Donor, 'add_donation', return_value=9)

    def mock(self, obj, name, **kwargs):
        p = patch.object(obj, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def record(self):
        return pm.record_donation(1, 2, 3, '2026-01-01', 'money', '10.25')

    def test_donation_checks_target_not_actor(self):
        self.assertEqual(self.record(), 9)
        args, kwargs = self.check.call_args
        self.assertEqual(args[:2], ('Donor', 3))
        self.assertIs(kwargs['connection'], self.conn)
        self.check.assert_called_once()
        self.add.assert_called_once()
        self.assertEqual(self.events, ['commit'])

    def test_authorization_denial_prevents_processing(self):
        self.permission.side_effect = AuthorizationError('denied')
        with self.assertRaises(AuthorizationError):
            self.record()
        self.lock.assert_not_called()
        self.check.assert_not_called()
        self.add.assert_not_called()
        self.audit.assert_not_called()
        self.assertEqual(self.events, ['rollback'])

    def test_restricted_donation_has_no_audit_or_write(self):
        self.check.return_value = True
        with self.assertRaises(AuthorizationError):
            self.record()
        self.add.assert_not_called()
        self.audit.assert_not_called()
        self.assertEqual(self.events, ['rollback'])


if __name__ == '__main__':
    unittest.main()
