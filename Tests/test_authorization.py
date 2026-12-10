import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch, call

from Logic import authorization as auth
from Logic.authentication import AuthenticationResult
from Logic.logic_utils import (
    AuthenticationError,
    AuthorizationError,
    ValidationError
)

# ============================================================
# AUTHORIZATION UNIT TESTS
# ============================================================

class TestAuthorization(unittest.TestCase):

    def setUp(self):

        self.identity = AuthenticationResult(7, 3, "Active", True)
        self.connection = Mock(in_transaction=True)
        self.session = self.start_patch("validate_session", return_value=self.identity)
        self.role = self.start_patch("Role")
        self.permission = self.start_patch("Permission")
        self.user = self.start_patch("User")
        self.restriction = self.start_patch("PersonRestriction")
        self.role.has_role.return_value = True
        self.permission.has_permission.return_value = True
        self.permission.validate_permission_name.side_effect = lambda name: name
        self.permission.get_effective_permission_names.return_value = {"events.view", "events.edit"}
        self.user.get_by_id.return_value = {"id": 7}
        self.restriction.is_user_restricted.return_value = False
        self.restriction.is_person_restricted.return_value = False
        self.person = Mock()
        self.start_patch("PERSON_MODELS", new={
            "Donor": self.person,
            "Volunteer": self.person,
            "Attendee": self.person
        })
        self.person.get_by_id.return_value = SimpleNamespace(user_id=7)

    def start_patch(self, name, **kwargs):

        patcher = patch.object(auth, name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def test_authenticated_forwards_connection(self):

        self.assertIs(auth.require_authenticated(7, 3, self.connection), self.identity)
        self.session.assert_called_once_with(7, 3, connection=self.connection)

    def test_invalid_session_propagates(self):

        self.session.side_effect = AuthenticationError("Invalid session")

        with self.assertRaises(AuthenticationError):

            auth.require_authenticated(7, 3)

    def test_pending_session_allowed(self):

        self.session.return_value = AuthenticationResult(7, 3, "Pending", False)
        self.assertIs(auth.require_authenticated(7, 3), self.session.return_value)

    def test_full_access_allowed(self):

        self.assertIs(auth.require_full_access(7, 3), self.identity)

    def test_full_access_denies_pending(self):

        self.session.return_value = AuthenticationResult(7, 3, "Pending", True)

        with self.assertRaises(AuthorizationError):

            auth.require_full_access(7, 3)

    def test_full_access_denies_active(self):

        self.session.return_value = AuthenticationResult(7, 3, "Active", False)

        with self.assertRaises(AuthorizationError):

            auth.require_full_access(7, 3)

    def test_role_allowed(self):

        self.assertIs(auth.require_role(7, 3, "Volunteer", self.connection), self.identity)
        self.role.has_role.assert_called_once_with(7, "Volunteer", connection=self.connection)

    def test_role_denied(self):

        self.role.has_role.return_value = False

        with self.assertRaises(AuthorizationError):

            auth.require_role(7, 3, "Admin")

    def test_permission_allowed(self):

        self.assertIs(auth.require_permission(7, 3, "events.view", self.connection), self.identity)
        self.permission.has_permission.assert_called_once_with(7, "events.view", connection=self.connection)

    def test_permission_denied(self):

        self.permission.has_permission.return_value = False

        with self.assertRaises(AuthorizationError):

            auth.require_permission(7, 3, "events.view")

    def test_invalid_permission_name(self):

        self.permission.validate_permission_name.side_effect = ValueError("Invalid permission name format.")

        with self.assertRaises(ValidationError):

            auth.require_permission(7, 3, "invalid")

        self.permission.has_permission.assert_not_called()

    def test_permission_name_normalized(self):

        self.permission.validate_permission_name.side_effect = lambda name: name.strip()
        self.assertIs(auth.require_permission(7, 3, " events.view ", self.connection), self.identity)
        self.permission.has_permission.assert_called_once_with(7, "events.view", connection=self.connection)

    def test_limited_account_never_checks_permission(self):

        self.session.return_value = AuthenticationResult(7, 3, "Active", False)

        with self.assertRaises(AuthorizationError):

            auth.require_permission(7, 3, "events.view")

        self.permission.has_permission.assert_not_called()

    def test_all_permissions_allowed(self):

        self.assertIs(auth.require_all_permissions(7, 3, ["events.view", "events.edit"]), self.identity)

    def test_all_permissions_missing_one(self):

        with self.assertRaises(AuthorizationError):

            auth.require_all_permissions(7, 3, ["events.view", "users.edit"])

    def test_any_permission_allowed(self):

        self.assertIs(auth.require_any_permission(7, 3, ["events.view", "users.edit"]), self.identity)

    def test_any_permission_denied(self):

        with self.assertRaises(AuthorizationError):

            auth.require_any_permission(7, 3, ["users.edit"])

    def test_empty_permissions(self):

        with self.assertRaises(ValidationError):

            auth.require_all_permissions(7, 3, [])

    def test_string_permissions_rejected(self):

        with self.assertRaises(ValidationError):

            auth.require_any_permission(7, 3, "events.view")

    def test_invalid_permission_collections(self):

        for function in (auth.require_all_permissions, auth.require_any_permission):

            for invalid in ([], None, "events.view"):

                with self.subTest(function=function.__name__, invalid=invalid):

                    with self.assertRaises(ValidationError):

                        function(7, 3, invalid)

        self.permission.get_effective_permission_names.assert_not_called()

    def test_invalid_permission_name_in_collection(self):

        self.permission.validate_permission_name.side_effect = ValueError("Invalid permission name format.")

        for function in (auth.require_all_permissions, auth.require_any_permission):

            with self.subTest(function=function.__name__):

                with self.assertRaises(ValidationError):

                    function(7, 3, ["invalid"])

        self.permission.get_effective_permission_names.assert_not_called()

    def test_admin_allowed(self):

        self.assertIs(auth.require_admin(7, 3, "users.edit"), self.identity)
        self.role.has_role.assert_called_once_with(7, "Admin", connection=None)
        self.permission.has_permission.assert_called_once_with(7, "users.edit", connection=None)

    def test_admin_validates_session_once(self):

        self.assertIs(auth.require_admin(7, 3, "users.edit", self.connection), self.identity)
        self.session.assert_called_once_with(7, 3, connection=self.connection)
        self.role.has_role.assert_called_once_with(7, "Admin", connection=self.connection)
        self.permission.has_permission.assert_called_once_with(7, "users.edit", connection=self.connection)

    def test_admin_invalid_permission_name(self):

        self.permission.validate_permission_name.side_effect = ValueError("Invalid permission name format.")

        with self.assertRaises(ValidationError):

            auth.require_admin(7, 3, "invalid")

        self.permission.has_permission.assert_not_called()

    def test_admin_explicit_denial(self):

        self.permission.has_permission.return_value = False

        with self.assertRaises(AuthorizationError):

            auth.require_admin(7, 3, "users.edit")

    def test_nonadmin_denied(self):

        self.role.has_role.return_value = False

        with self.assertRaises(AuthorizationError):

            auth.require_admin(7, 3, "users.edit")

        self.permission.has_permission.assert_not_called()

    def test_account_owner_allowed(self):

        self.assertIs(auth.require_account_owner(7, 3, 7), self.identity)

    def test_other_account_denied(self):

        with self.assertRaises(AuthorizationError):

            auth.require_account_owner(7, 3, 8)

    def test_boolean_record_id_rejected(self):

        with self.assertRaises(ValidationError):

            auth.require_account_owner(7, 3, True)

    def test_donor_and_volunteer_owner(self):

        for person_type in ("Donor", "Volunteer"):

            with self.subTest(person_type=person_type):

                self.assertIs(auth.require_person_owner(7, 3, person_type, 9), self.person.get_by_id.return_value)

    def test_attendee_owner(self):

        self.person.get_by_id.return_value = {"userId": 7}
        self.assertEqual(auth.require_person_owner(7, 3, "Attendee", 9), {"userId": 7})

    def test_unlinked_person_denied(self):

        self.person.get_by_id.return_value = SimpleNamespace(user_id=None)

        with self.assertRaises(AuthorizationError):

            auth.require_person_owner(7, 3, "Donor", 9)

    def test_other_person_denied(self):

        self.person.get_by_id.return_value = SimpleNamespace(user_id=8)

        with self.assertRaises(AuthorizationError):

            auth.require_person_owner(7, 3, "Volunteer", 9)

    def test_missing_person_denied(self):

        self.person.get_by_id.return_value = None

        with self.assertRaises(AuthorizationError):

            auth.require_person_owner(7, 3, "Donor", 9)

    def test_invalid_person_type(self):

        with self.assertRaises(ValidationError):

            auth.require_person_owner(7, 3, "Other", 9)

    def test_unrestricted_participation(self):

        self.assertIs(auth.require_unrestricted_participation(7, 3, "Volunteer", self.connection), self.identity)
        self.restriction.is_user_restricted.assert_called_once_with(7, "Volunteer", connection=self.connection)

    def test_restricted_participation(self):

        self.restriction.is_user_restricted.return_value = True

        with self.assertRaises(AuthorizationError):

            auth.require_unrestricted_participation(7, 3, "Volunteer")

    def test_invalid_participation_type(self):

        with self.assertRaises(ValidationError):

            auth.require_unrestricted_participation(7, 3, "Other")

    def test_unrestricted_person(self):

        self.assertIs(auth.require_unrestricted_person("Donor", 9, self.connection), self.person.get_by_id.return_value)
        self.restriction.is_person_restricted.assert_called_once_with("Donor", 9, restriction_type="Donor", connection=self.connection)

    def test_restricted_person(self):

        self.restriction.is_person_restricted.return_value = True

        with self.assertRaises(AuthorizationError):

            auth.require_unrestricted_person("Donor", 9)

    def test_transaction_required(self):

        with self.assertRaises(RuntimeError):

            auth.require_transaction_permission(7, 3, "events.edit", None)

    def test_inactive_transaction_rejected(self):

        self.connection.in_transaction = False

        with self.assertRaises(RuntimeError):

            auth.require_transaction_permission(7, 3, "events.edit", self.connection)

    def test_transaction_lock_order(self):

        order = Mock()
        order.attach_mock(self.role.lock_admin_guard, "guard")
        order.attach_mock(self.user.get_by_id, "account")
        order.attach_mock(self.session, "session")
        self.assertIs(auth.require_transaction_permission(7, 3, "events.edit", self.connection, target_user_ids=[9, 2, 7, 2]), self.identity)
        self.assertEqual(order.mock_calls, [
            call.guard(self.connection),
            call.account(2, connection=self.connection, for_update=True),
            call.account(7, connection=self.connection, for_update=True),
            call.account(9, connection=self.connection, for_update=True),
            call.session(7, 3, connection=self.connection)
        ])

    def test_transaction_missing_actor(self):

        self.user.get_by_id.return_value = None

        with self.assertRaises(AuthenticationError):

            auth.require_transaction_permission(7, 3, "events.edit", self.connection)

    def test_transaction_missing_target(self):

        self.user.get_by_id.side_effect = [{"id": 7}, None]

        with self.assertRaises(AuthorizationError):

            auth.require_transaction_permission(7, 3, "events.edit", self.connection, target_user_ids=[9])

    def test_transaction_admin_denial(self):

        self.permission.has_permission.return_value = False

        with self.assertRaises(AuthorizationError):

            auth.require_transaction_permission(7, 3, "users.edit", self.connection, admin_required=True)

    def test_transaction_invalid_admin_flag(self):

        with self.assertRaises(ValidationError):

            auth.require_transaction_permission(7, 3, "events.edit", self.connection, admin_required=1)

    def test_transaction_invalid_target(self):

        with self.assertRaises(ValidationError):

            auth.require_transaction_permission(7, 3, "events.edit", self.connection, target_user_ids=[True])

        self.role.lock_admin_guard.assert_not_called()


if __name__ == "__main__":

    unittest.main()
