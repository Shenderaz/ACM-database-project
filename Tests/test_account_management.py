"""Account Management unit tests; all persistence and authorization boundaries mocked."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from Logic import account_management as am


class AccountManagementFixture(unittest.TestCase):
    def start_patch(self, name, **kwargs):
        patcher = patch.object(am, name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def setUp(self):
        self.connection = Mock(in_transaction=True)
        patcher = patch('Logic.logic_utils.get_connection', return_value=self.connection)
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.identity = SimpleNamespace(user_id=7, account_status='Active', email_verified=True)
        for name in ('require_authenticated', 'require_full_access', 'require_admin',
                     'require_transaction_permission', 'require_unrestricted_participation'):
            self.start_patch(name, return_value=self.identity)
        for name in ('User', 'UserProfile', 'UserPreferences', 'Role', 'Permission',
                     'AccountApplication', 'PersonRestriction', 'Token', 'AuditLog'):
            self.start_patch(name)
        self.start_patch('hash_password', return_value='private_hash')
        self.start_patch('verify_password', return_value=True)
        self.account = dict(id=7, username='old_user', email='old@example.invalid',
                            account_status='Active', email_verified_at='verified')
        self.profile = dict(id=11, first_name='Old', last_name='Name', phone=None,
                            phone_verified_at=None, date_of_birth=None, gender=None,
                            volunteer_interest=False)
        self.preferences = dict(id=12, email_notifications=False, sms_notifications=False,
                                event_notifications=False, in_app_notifications=True,
                                preferred_contact='Email', default_page='events', admin_view_enabled=False)
        am.User.get_by_id.return_value = self.account
        am.User.get_password_hash.return_value = 'private_hash'
        am.User.increment_session_version.return_value = 4
        am.User.return_value.save.return_value = 7
        am.User.username_exists.return_value = False
        am.User.email_exists.return_value = False
        am.UserProfile.get_by_user_id.return_value = self.profile
        am.UserPreferences.get_by_user_id.return_value = self.preferences
        am.Role.has_role.return_value = False
        am.Role.get_user_role_names.return_value = ['Attendee', 'Donor']
        am.Role.get_users_by_role.return_value = []
        am.Permission.get_effective_permission_names.return_value = {'events.view_public'}
        am.Permission.get_by_name.return_value = {'id': 5}
        am.Permission.get_user_override.return_value = None
        am.Permission.has_permission.return_value = False
        am.Permission.is_protected_permission.return_value = False
        am.PersonRestriction.is_user_restricted.return_value = False
        am.AccountApplication.has_pending_application.return_value = False
        am.AccountApplication.submit.return_value = SimpleNamespace(id=21)
        self.application = dict(id=21, user_id=8, application_status='Pending',
                                submitted_at=1, reviewed_at=None, review_notes='private notes')
        am.AccountApplication.get_by_id.return_value = self.application
        am.AccountApplication.get_by_user_id.return_value = [self.application]
        am.AccountApplication.approve.return_value = dict(application_status='Approved', account_status='Active', assigned_role='Volunteer', account_activated=False)
        am.AccountApplication.reject.return_value = dict(application_status='Rejected', account_status='Active', account_rejected=False)
        am.Token.issue_email_verification.return_value = 'private_token'
        for model, names in ((am.User, ('username','email','user_id')),
                             (am.UserProfile, ('name','phone','date_of_birth','gender','volunteer_interest')),
                             (am.UserPreferences, ('boolean','preferred_contact','default_page')),
                             (am.Permission, ('permission_name',)), (am.AccountApplication, ('notes',))):
            for name in names:
                getattr(model, 'validate_'+name).side_effect = lambda value, *a, **kw: value
        for model, names in ((am.User, ('update_username','update_email','restore','update_account_status')),
                             (am.Role, ('assign_role','remove_role')),
                             (am.Permission, ('set_user_override','remove_user_override')),
                             (am.UserProfile, ('update_volunteer_interest',)),
                             (am.UserPreferences, ('update_notification_preferences','update_preferred_contact','update_default_page','update_admin_view'))):
            for name in names:
                getattr(model, name).return_value = True
        am.UserProfile.return_value.update.return_value = True

    def assert_rollback(self):
        self.connection.rollback.assert_called_once_with()
        self.connection.commit.assert_not_called()
        self.connection.close.assert_called_once_with()

    def register(self, role='Attendee'):
        return am.register_account('new_user', 'new@example.invalid', 'private_password', role, 'First', 'Last')


class TestRegistration(AccountManagementFixture):
    def test_public_roles(self):
        for role in ('Attendee','Donor','Volunteer'):
            self.assertEqual(am.validate_registration_role(role), role)
        for role in ('Admin', None, True, 'Other'):
            with self.subTest(role=role), self.assertRaises(am.ValidationError):
                am.validate_registration_role(role)

    def test_self_service(self):
        result = self.register()
        self.assertEqual((result.account_status, result.assigned_role), ('Active','Attendee'))
        am.User.activate_self_registered_user.assert_called_once_with(user_id=7, role_name='Attendee', connection=self.connection)
        am.AccountApplication.submit.assert_not_called()
        self.connection.commit.assert_called_once_with()
        self.assertNotIn('private_token', repr(result))
        self.assertNotIn('private_hash', repr(am.AuditLog.record.call_args_list))
        self.assertNotIn('private_password', repr(am.AuditLog.record.call_args_list))

    def test_volunteer_pending(self):
        result = self.register('Volunteer')
        self.assertTrue(result.requires_approval)
        self.assertEqual(result.application_id, 21)
        am.User.activate_self_registered_user.assert_not_called()

    def test_duplicate(self):
        am.User.email_exists.return_value = True
        with self.assertRaises(am.ConflictError): self.register()
        am.User.return_value.save.assert_not_called()
        self.assert_rollback()

    def test_audit_failure(self):
        am.AuditLog.record.side_effect = RuntimeError('audit failure')
        with self.assertRaises(RuntimeError): self.register()
        self.assert_rollback()


class TestApplications(AccountManagementFixture):
    def test_submit(self):
        self.assertEqual(am.submit_volunteer_application(7,3).application_id,21)
        am.require_unrestricted_participation.assert_called_once_with(user_id=7,session_version=3,participation_type='Volunteer',connection=self.connection)

    def test_duplicate_pending(self):
        am.AccountApplication.has_pending_application.return_value = True
        with self.assertRaises(am.ConflictError): am.submit_volunteer_application(7,3)
        am.AccountApplication.submit.assert_not_called()
        self.assert_rollback()

    def test_private_history(self):
        result = am.get_my_volunteer_applications(7,3)
        self.assertNotIn('review_notes',result[0])
        am.AccountApplication.get_by_user_id.assert_called_once_with(7,connection=self.connection)

    def test_rejection_only_retrieval(self):
        am.require_admin.side_effect = [am.AuthorizationError('denied'), self.identity]
        am.get_volunteer_applications(7,3)
        self.assertEqual(am.require_admin.call_count,2)
        am.AccountApplication.get_all.assert_called_once()

    def test_retrieval_denied(self):
        am.require_admin.side_effect = am.AuthorizationError('denied')
        with self.assertRaises(am.AuthorizationError): am.get_volunteer_application(7,3,21)
        am.AccountApplication.get_by_id.assert_not_called()
        self.assert_rollback()

    def test_approve(self):
        self.assertEqual(am.approve_volunteer_application(7,3,21).assigned_role,'Volunteer')
        am.AccountApplication.approve.assert_called_once()
        self.connection.commit.assert_called_once_with()

    def test_reject(self):
        self.assertEqual(am.reject_volunteer_application(7,3,21,'reason').application_status,'Rejected')
        am.AccountApplication.reject.assert_called_once()

    def test_self_review(self):
        self.application['user_id']=7
        with self.assertRaises(am.AuthorizationError): am.approve_volunteer_application(7,3,21)
        am.AccountApplication.approve.assert_not_called()

    def test_restricted_approval(self):
        am.PersonRestriction.is_user_restricted.return_value=True
        with self.assertRaises(am.AuthorizationError): am.approve_volunteer_application(7,3,21)
        am.AccountApplication.approve.assert_not_called()
        self.assert_rollback()


class TestStatusAndRoles(AccountManagementFixture):
    def test_suspend(self):
        self.assertTrue(am.suspend_account(7,3,8).changed)
        am.User.update_account_status.assert_called_once_with(user_id=8,account_status='Suspended',connection=self.connection)

    def test_restore(self):
        self.account['account_status']='Disabled'
        self.assertTrue(am.restore_account(7,3,8).changed)
        am.User.restore.assert_called_once_with(user_id=8,connection=self.connection)

    def test_invalid_transition(self):
        self.account['account_status']='Pending'
        with self.assertRaises(am.ConflictError): am.suspend_account(7,3,8)
        self.assert_rollback()

    def test_self_disable(self):
        with self.assertRaises(am.AuthorizationError): am.disable_account(7,3,7)
        am.User.update_account_status.assert_not_called()

    def test_assign(self):
        self.assertTrue(am.assign_account_role(7,3,8,'Donor').assigned)
        am.Role.assign_role.assert_called_once()

    def test_volunteer_bypass(self):
        with self.assertRaises(am.AuthorizationError): am.assign_account_role(7,3,8,'Volunteer')
        am.Role.assign_role.assert_not_called()

    def test_self_role_change(self):
        with self.assertRaises(am.AuthorizationError): am.remove_account_role(7,3,7,'Donor')
        am.Role.remove_role.assert_not_called()

    def test_last_role(self):
        am.Role.get_user_role_names.return_value=['Donor']
        with self.assertRaises(am.ConflictError): am.remove_account_role(7,3,8,'Donor')
        am.Role.remove_role.assert_not_called()

    def test_failed_assignment(self):
        am.Role.assign_role.return_value=False
        with self.assertRaises(am.ConflictError): am.assign_account_role(7,3,8,'Donor')
        am.AuditLog.record.assert_not_called()
        self.assert_rollback()

    def test_failed_removal(self):
        am.Role.remove_role.return_value=False
        with self.assertRaises(am.ConflictError): am.remove_account_role(7,3,8,'Donor')
        am.AuditLog.record.assert_not_called()
        self.assert_rollback()

    def test_nonadmin_role_removal_protects_admin(self):
        self.start_patch('_is_usable_admin',side_effect=[True,False])
        with self.assertRaises(am.ConflictError): am.remove_account_role(7,3,8,'Donor')
        am.Role.remove_role.assert_called_once()
        am.AuditLog.record.assert_not_called()
        self.assert_rollback()

    def test_last_usable_admin_suspend(self):
        am.Role.has_role.return_value=True
        am.Permission.get_effective_permission_names.return_value=am.ESSENTIAL_ADMIN_PERMISSIONS
        with self.assertRaises(am.ConflictError): am.suspend_account(7,3,8)
        am.User.update_account_status.assert_not_called()
        self.assert_rollback()


class TestPermissions(AccountManagementFixture):
    def test_allow(self):
        result=am.allow_account_permission(7,3,8,'events.edit')
        self.assertEqual(result.override_state,'Allow')
        am.Permission.set_user_override.assert_called_once_with(user_id=8,permission_name='events.edit',is_allowed=True,modified_by=7,connection=self.connection)

    def test_deny(self):
        self.assertEqual(am.deny_account_permission(7,3,8,'events.edit').override_state,'Deny')
        self.assertFalse(am.Permission.set_user_override.call_args.kwargs['is_allowed'])

    def test_inherit(self):
        am.Permission.get_user_override.return_value={'is_allowed':True}
        self.assertTrue(am.remove_account_permission_override(7,3,8,'events.edit').changed)
        am.Permission.remove_user_override.assert_called_once()

    def test_unchanged(self):
        self.assertFalse(am.remove_account_permission_override(7,3,8,'events.edit').changed)
        am.AuditLog.record.assert_not_called()

    def test_protected(self):
        am.Permission.is_protected_permission.return_value=True
        with self.assertRaises(am.AuthorizationError): am.deny_account_permission(7,3,8,'users.manage')
        am.Permission.set_user_override.assert_not_called()


class TestPersonalAccounts(AccountManagementFixture):
    def test_partial_profile(self):
        result=am.update_my_profile(7,3,first_name='New')
        self.assertEqual(result.changed_fields,('first_name',))
        self.assertEqual(am.UserProfile.call_args.kwargs['last_name'],'Name')
        self.assertEqual(am.AuditLog.record.call_args.kwargs['new_values'],{'changed_fields':['first_name']})

    def test_profile_noop(self):
        self.assertFalse(am.update_my_profile(7,3).changed)
        am.UserProfile.return_value.update.assert_not_called()

    def test_profile_failure(self):
        am.UserProfile.return_value.update.return_value=False
        with self.assertRaises(am.ConflictError): am.update_my_profile(7,3,first_name='New')
        am.AuditLog.record.assert_not_called()
        self.assert_rollback()

    def test_username(self):
        self.assertTrue(am.change_my_username(7,3,'new_user','password').session_invalidated)
        am.User.increment_session_version.assert_called_once_with(user_id=7,connection=self.connection)

    def test_wrong_password(self):
        am.verify_password.return_value=False
        with self.assertRaises(am.AuthenticationError): am.change_my_username(7,3,'new_user','wrong')
        am.User.update_username.assert_not_called()

    def test_concurrent_password_change(self):
        am.User.get_password_hash.side_effect=['old','new']
        with self.assertRaises(am.AuthenticationError): am.change_my_username(7,3,'new_user','password')
        am.User.update_username.assert_not_called()
        self.assert_rollback()

    def test_session_increment_failure(self):
        am.User.increment_session_version.return_value=None
        with self.assertRaises(am.ConflictError): am.change_my_username(7,3,'new_user','password')
        am.AuditLog.record.assert_not_called()
        self.assert_rollback()

    def test_email(self):
        result=am.change_my_email(7,3,'new@example.invalid','password')
        self.assertTrue(result.requires_email_verification)
        self.assertTrue(result.session_invalidated)
        self.assertNotIn('private_token',repr(result))
        self.assertNotIn('new@example.invalid',repr(am.AuditLog.record.call_args))

    def test_phone(self):
        self.assertTrue(am.change_my_phone(7,3,'+15555550123').changed)
        self.assertNotIn('+15555550123',repr(am.AuditLog.record.call_args))

    def test_volunteer_interest(self):
        self.assertTrue(am.update_my_volunteer_interest(7,3,True).changed)
        am.Role.assign_role.assert_not_called()
        am.AccountApplication.submit.assert_not_called()


class TestPreferences(AccountManagementFixture):
    def test_notification_partial(self):
        self.assertEqual(am.update_my_notification_preferences(7,3,email_notifications=True).changed_fields,('email_notifications',))
        am.UserPreferences.update_notification_preferences.assert_called_once_with(user_id=7,connection=self.connection,email_notifications=True)

    def test_notification_denied(self):
        am.UserPreferences.update_notification_preferences.side_effect=PermissionError('unverified')
        with self.assertRaises(am.AuthorizationError): am.update_my_notification_preferences(7,3,sms_notifications=True)
        self.assert_rollback()

    def test_contact(self):
        self.assertTrue(am.update_my_preferred_contact(7,3,'SMS').changed)
        am.UserPreferences.update_notification_preferences.assert_not_called()

    def test_contact_warning(self):
        self.preferences['preferred_contact']='SMS'
        self.assertIsNotNone(am.get_my_preferred_contact(7,3)['contact_warning'])

    def test_landing_fallback(self):
        self.preferences['default_page']='obsolete'
        self.assertEqual(am.get_my_default_page(7,3)['resolved_page'],'events')
        am.UserPreferences.update_default_page.assert_not_called()

    def test_no_accessible_landing(self):
        am.Permission.get_effective_permission_names.return_value=set()
        self.assertIsNone(am.get_my_default_page(7,3)['resolved_page'])
        with self.assertRaises(am.AuthorizationError): am.update_my_default_page(7,3,'events')

    def test_admin_view_denied(self):
        with self.assertRaises(am.AuthorizationError): am.update_my_admin_view(7,3,True)
        am.UserPreferences.update_admin_view.assert_not_called()
        self.assert_rollback()

    def test_stale_admin_view(self):
        self.preferences['admin_view_enabled']=True
        self.assertFalse(am.get_my_admin_view(7,3)['admin_view_enabled'])

    def test_admin_view_enabled(self):
        am.Role.has_role.return_value=True
        self.assertTrue(am.update_my_admin_view(7,3,True).changed)
        am.Role.assign_role.assert_not_called()


class TestOrganizationSettings(unittest.TestCase):

    def setUp(self):
        from Logic import organization_settings as settings
        self.settings = settings
        self.connection = Mock(in_transaction=True)
        self.current = dict(id=1, support_email='old@example.invalid',
                            support_phone=None, support_contact_visible=True, support_status="Available", updated_by=7, updated_at=None)
        for name in ('OrganizationSettings', 'AuditLog', 'require_transaction_permission'):
            patcher = patch.object(settings, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        patcher = patch('Logic.logic_utils.get_connection', return_value=self.connection)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.OrganizationSettings.get.return_value = self.current
        self.OrganizationSettings.validate_contact.return_value = ('new@example.invalid', None)
        self.OrganizationSettings.update.return_value = True

    def test_public_contact_excludes_metadata(self):
        self.assertEqual(self.settings.get_public_support_contact(),
                         dict(support_email='old@example.invalid', support_phone=None, support_contact_visible=True, support_status='Available'))
        self.require_transaction_permission.assert_not_called()

    def test_hidden_contact(self):
        self.current.update(support_contact_visible=False, support_status='Temporarily Down')
        self.assertEqual(self.settings.get_public_support_contact(), dict(
            support_email=None, support_phone=None,
            support_contact_visible=False, support_status='Temporarily Down'))

    def test_admin_read_requires_permission(self):
        self.assertEqual(self.settings.get_organization_settings(7, 3), self.current)
        self.require_transaction_permission.assert_called_once_with(
            user_id=7, session_version=3, permission_name='organization.manage_settings',
            connection=self.connection, admin_required=True)

    def test_update_and_audit(self):
        self.assertTrue(self.settings.update_organization_settings(7, 3, 'new@example.invalid', None, support_contact_visible=True, support_status='Available'))
        self.OrganizationSettings.update.assert_called_once_with(
            support_email='new@example.invalid', support_phone=None,
            updated_by=7, connection=self.connection,
            support_contact_visible=True, support_status="Available")
        self.AuditLog.record_changes.assert_called_once_with(
            action=self.settings.AuditAction.ORGANIZATION_SETTINGS_UPDATED,
            entity_type=self.settings.AuditEntity.ORGANIZATION_SETTINGS,
            old_values=dict(support_email='old@example.invalid', support_phone=None, support_contact_visible=True, support_status='Available'),
            new_values=dict(support_email='new@example.invalid', support_phone=None, support_contact_visible=True, support_status='Available'),
            connection=self.connection, performed_by=7, entity_id=1)
        self.connection.commit.assert_called_once_with()

    def test_unchanged_contact(self):
        self.OrganizationSettings.validate_contact.return_value = ('old@example.invalid', None)
        self.assertFalse(self.settings.update_organization_settings(7, 3, 'old@example.invalid', None, support_contact_visible=True, support_status='Available'))
        self.OrganizationSettings.update.assert_not_called()
        self.AuditLog.record_changes.assert_not_called()

    def test_denied_update(self):
        from Logic.logic_utils import AuthorizationError
        self.require_transaction_permission.side_effect = AuthorizationError('Denied')
        with self.assertRaises(AuthorizationError):
            self.settings.update_organization_settings(7, 3, 'new@example.invalid', None, support_contact_visible=True, support_status='Available')
        self.OrganizationSettings.get.assert_not_called()
        self.OrganizationSettings.update.assert_not_called()
        self.AuditLog.record_changes.assert_not_called()
        self.connection.rollback.assert_called_once_with()

    def test_invalid_contact(self):
        from Logic.logic_utils import ValidationError
        self.OrganizationSettings.validate_contact.side_effect = ValueError('Invalid contact')
        with self.assertRaises(ValidationError):
            self.settings.update_organization_settings(7, 3, '', '', support_contact_visible=False, support_status='Unavailable')
        self.OrganizationSettings.update.assert_not_called()
        self.connection.rollback.assert_called_once_with()

    def test_audit_failure_rolls_back(self):
        self.AuditLog.record_changes.side_effect = RuntimeError('Audit failed')
        with self.assertRaisesRegex(RuntimeError, 'Audit failed'):
            self.settings.update_organization_settings(7, 3, 'new@example.invalid', None, support_contact_visible=True, support_status='Available')
        self.connection.rollback.assert_called_once_with()
        self.connection.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
