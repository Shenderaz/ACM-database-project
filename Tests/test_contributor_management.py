"""Focused contributor Logic tests, with mocked database boundaries."""
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch
from mysql.connector import IntegrityError
from mysql.connector.errorcode import ER_DUP_ENTRY
from Logic import contributor_management as cm
from Logic.logic_utils import AuthenticationError, AuthorizationError, ValidationError, NotFoundError, ConflictError


class ContributorManagementTests(unittest.TestCase):
    def setUp(self):
        self.c = Mock(in_transaction=True)
        self.events = []
        @contextmanager
        def transaction():
            self.events.append('begin')
            try:
                yield self.c
            except BaseException:
                self.events.append('rollback')
                raise
            else:
                self.events.append('commit')
        self.mock('logic_transaction', side_effect=transaction)
        self.auth = self.mock('require_transaction_permission')
        self.audit = self.mock('AuditLog.record')
        self.role = self.mock('ContributorRole.get_by_id', return_value={'id': 9, 'is_active': True})
        self.roles = self.mock('ContributorRole.get_user_roles', return_value=[])
        self.user = self.mock('User.get_by_id', return_value={'account_status': 'Active', 'email_verified_at': 'verified'})
        self.restricted = self.mock('PersonRestriction.is_user_restricted', return_value=False)

    def mock(self, name, **kwargs):
        owner, attr = (cm, name) if '.' not in name else (getattr(cm, name.split('.')[0]), name.split('.')[1])
        p = patch.object(owner, attr, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_read_authorization(self):
        m = self.mock('ContributorRole.get_all', return_value=[])
        self.assertEqual(cm.get_contributor_roles(1, 2), [])
        self.auth.assert_called_once_with(user_id=1, session_version=2, permission_name=cm.MANAGE, connection=self.c, admin_required=True, target_user_ids=())
        m.assert_called_once_with(category_id=None, active_only=True, connection=self.c)

    def test_invalid_session(self):
        self.auth.side_effect = AuthenticationError('expired')
        m = self.mock('ContributorRole.get_all')
        with self.assertRaises(AuthenticationError): cm.get_contributor_roles(1, 2)
        m.assert_not_called()
        self.assertEqual(self.events[-1], 'rollback')

    def test_missing_role(self):
        self.role.return_value = None
        with self.assertRaises(NotFoundError): cm.get_contributor_role(1, 2, 9)

    def test_create_role(self):
        m = self.mock('ContributorRole.save', return_value=9)
        self.assertEqual(cm.create_contributor_role(1, 2, 'Helper'), 9)
        m.assert_called_once_with(1, self.c)
        self.assertEqual(self.audit.call_args.kwargs['action'], 'CONTRIBUTOR_ROLE_CREATED')
        self.assertEqual(self.audit.call_args.kwargs['connection'], self.c)

    def test_duplicate_category(self):
        self.mock('ContributorCategory.save', side_effect=IntegrityError(msg='duplicate', errno=ER_DUP_ENTRY))
        with self.assertRaises(ConflictError): cm.create_contributor_category(1, 2, 'Program')
        self.audit.assert_not_called()
        self.assertEqual(self.events[-1], 'rollback')

    def test_assign(self):
        m = self.mock('ContributorRole.assign_role', return_value=True)
        self.roles.side_effect = [[], [{'id': 9, 'is_primary': True}]]
        self.assertTrue(cm.assign_contributor_role(1, 2, 3, 9, True))
        m.assert_called_once_with(3, 9, 1, self.c, is_primary=True)
        self.restricted.assert_called_once_with(3, 'Volunteer', connection=self.c)
        self.assertEqual(self.audit.call_args.kwargs['new_values']['primary_role_id'], 9)
        self.assertEqual(self.audit.call_args.kwargs['target_user_id'], 3)

    def test_self_assignment(self):
        m = self.mock('ContributorRole.assign_role')
        with self.assertRaises(AuthorizationError): cm.assign_contributor_role(1, 2, 1, 9)
        m.assert_not_called()

    def test_restricted_assignment(self):
        self.restricted.return_value = True
        m = self.mock('ContributorRole.assign_role')
        with self.assertRaises(AuthorizationError): cm.assign_contributor_role(1, 2, 3, 9)
        m.assert_not_called()

    def test_unverified_assignment(self):
        self.user.return_value['email_verified_at'] = None
        m = self.mock('ContributorRole.assign_role')
        with self.assertRaises(AuthorizationError): cm.assign_contributor_role(1, 2, 3, 9)
        m.assert_not_called()

    def test_duplicate_assignment(self):
        self.mock('ContributorRole.assign_role', return_value=False)
        self.assertFalse(cm.assign_contributor_role(1, 2, 3, 9))
        self.audit.assert_not_called()

    def test_remove_restricted_user(self):
        self.restricted.return_value = True
        m = self.mock('ContributorRole.remove_role', return_value=True)
        self.assertTrue(cm.remove_contributor_role(1, 2, 3, 9))
        m.assert_called_once_with(3, 9, 1, self.c)
        self.restricted.assert_not_called()

    def test_clear_primary(self):
        m = self.mock('ContributorRole.set_primary', return_value=True)
        self.roles.side_effect = [[{'id': 9, 'is_primary': True}], []]
        self.assertTrue(cm.set_primary_contributor_role(1, 2, 3, 9, False))
        m.assert_called_once_with(3, 9, False, 1, self.c)
        self.assertIsNone(self.audit.call_args.kwargs['new_values']['primary_role_id'])

    def test_indirect_grant(self):
        self.roles.return_value = [{'id': 9}]
        m = self.mock('ContributorRole.set_permission')
        with self.assertRaises(AuthorizationError): cm.set_contributor_role_permission(1, 2, 9, 'events.view_public', True)
        m.assert_not_called()

    def test_indirect_reactivation(self):
        self.role.return_value['is_active'] = False
        self.roles.return_value = [{'id': 9}]
        m = self.mock('ContributorRole.set_active')
        with self.assertRaises(AuthorizationError): cm.set_contributor_role_active(1, 2, 9, True)
        m.assert_not_called()

    def test_model_permission_error(self):
        self.mock('ContributorRole.set_permission', side_effect=PermissionError('protected'))
        with self.assertRaises(AuthorizationError): cm.set_contributor_role_permission(1, 2, 9, 'users.manage', True)
        self.audit.assert_not_called()

    def test_invalid_boolean(self):
        with self.assertRaises(ValidationError): cm.set_contributor_role_active(1, 2, 9, 'false')
        self.auth.assert_not_called()

    def test_model_validation_error(self):
        self.mock('ContributorRole.set_category', side_effect=ValueError('missing'))
        with self.assertRaises(ValidationError): cm.set_contributor_role_category(1, 2, 9, 4, True)
        self.audit.assert_not_called()

    def test_audit_failure_rolls_back(self):
        self.mock('ContributorRole.set_active', return_value=True)
        self.audit.side_effect = RuntimeError('audit failed')
        with self.assertRaises(RuntimeError): cm.set_contributor_role_active(1, 2, 9, False)
        self.assertEqual(self.events, ['begin', 'rollback'])


if __name__ == '__main__':
    unittest.main()
