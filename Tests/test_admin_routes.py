"""Administrative Controller route tests."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack

from flask import Flask, g

from Controller.routes.admin_routes import admin_bp
from Logic.logic_utils import AuthenticationError, AuthorizationError, ValidationError


class AdminOverviewRouteTests(unittest.TestCase):

    SUMMARY = {
        "total_users": 12,
        "active_accounts": 9,
        "pending_applications": 2,
        "active_restrictions": 1,
    }

    def setUp(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        self.identity = SimpleNamespace(user_id=7, session_version=3)

        @app.before_request
        def load_test_identity():
            g.identity = self.identity

        app.register_blueprint(admin_bp, url_prefix="/admin")
        self.client = app.test_client()

        summary = patch("Controller.routes.admin_routes.get_admin_summary")
        self.get_summary = summary.start()
        self.addCleanup(summary.stop)
        self.get_summary.return_value = dict(self.SUMMARY)

        render = patch("Controller.routes.admin_routes.render_template")
        self.render = render.start()
        self.addCleanup(render.stop)
        self.render.return_value = "Administration"

    def test_index(self):
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)
        self.get_summary.assert_called_once_with(user_id=7, session_version=3)
        self.render.assert_called_once_with(
            "admin_page.html", activeTab="overview", summary=self.SUMMARY
        )
        self.assertEqual(response.get_data(as_text=True), "Administration")

    def test_empty_summary(self):
        summary = dict.fromkeys(self.SUMMARY, 0)
        self.get_summary.return_value = summary
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)
        self.render.assert_called_once_with(
            "admin_page.html", activeTab="overview", summary=summary
        )

    def assert_denied(self, status, check_summary=True):
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, status)
        if check_summary:
            self.get_summary.assert_called_once_with(user_id=7, session_version=3)
        else:
            self.get_summary.assert_not_called()
        self.render.assert_not_called()

    def test_unauthenticated(self):
        self.identity = None
        self.assert_denied(401, check_summary=False)

    def test_invalid_session(self):
        self.get_summary.side_effect = AuthenticationError("Invalid session.")
        self.assert_denied(401)

    def test_non_admin(self):
        self.get_summary.side_effect = AuthorizationError("Administrator required.")
        self.assert_denied(403)

    def test_insufficient_permissions(self):
        self.get_summary.side_effect = AuthorizationError("Access denied.")
        self.assert_denied(403)


class AdminUsersRouteTests(unittest.TestCase):

    def setUp(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        self.identity = SimpleNamespace(user_id=7, session_version=3)

        @app.before_request
        def load_test_identity():
            g.identity = self.identity

        app.register_blueprint(admin_bp, url_prefix="/admin")
        self.client = app.test_client()

        listing = patch("Controller.routes.admin_routes.get_admin_users")
        self.get_users = listing.start()
        self.addCleanup(listing.stop)
        self.listing = {"users": [], "pagination": {}, "filters": {}}
        self.get_users.return_value = self.listing

        render = patch("Controller.routes.admin_routes.render_template")
        self.render = render.start()
        self.addCleanup(render.stop)
        self.render.return_value = "User Management"

    def test_users_defaults(self):
        response = self.client.get("/admin/users/")
        self.assertEqual(response.status_code, 200)
        self.get_users.assert_called_once_with(
            user_id=7, session_version=3, search="", account_status=None,
            role_name=None, email_verified=None, sort="newest", page=1, page_size=25
        )
        self.render.assert_called_once_with(
            "admin_users_page.html", activeTab="users", **self.listing
        )

    def test_users_filters(self):
        response = self.client.get("/admin/users/", query_string={
            "search": "Synthetic", "account_status": "Active", "role_name": "Donor",
            "email_verified": "false", "sort": "username", "page": "2"
        })
        self.assertEqual(response.status_code, 200)
        self.get_users.assert_called_once_with(
            user_id=7, session_version=3, search="Synthetic", account_status="Active",
            role_name="Donor", email_verified=False, sort="username", page=2, page_size=25
        )

    def test_users_verified(self):
        self.assertEqual(self.client.get("/admin/users/?email_verified=true").status_code, 200)
        self.assertIs(self.get_users.call_args.kwargs["email_verified"], True)

    def test_users_unauthenticated(self):
        self.identity = None
        self.assertEqual(self.client.get("/admin/users/").status_code, 401)
        self.get_users.assert_not_called()
        self.render.assert_not_called()

    def test_users_logic_errors(self):
        for error, status in ((AuthenticationError, 401), (AuthorizationError, 403),
                              (ValidationError, 400)):
            with self.subTest(error=error):
                self.get_users.side_effect = error("Test error.")
                self.assertEqual(self.client.get("/admin/users/").status_code, status)
        self.render.assert_not_called()

    def test_users_malformed_parameters(self):
        for query in ("page=abc", "email_verified=unknown"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/admin/users/?" + query).status_code, 400)
        self.get_users.assert_not_called()
        self.render.assert_not_called()



class AdminPermissionSecurityTests(unittest.TestCase):

    MUTATIONS = (
        ("/permissions/accounts/8/override/", "users.manage_permissions", "set_account_permission_override", {"permission_name": "inventory.view", "override_state": "Allow"}),
        ("/contributors/roles/new/", "contributors.manage_roles", "create_contributor_role", {"action": "save", "name": "Test", "staffing_type": "Multiple"}),
        ("/contributors/roles/18/", "contributors.manage_roles", "update_contributor_role", {"action": "save", "name": "Test", "staffing_type": "Multiple"}),
        ("/contributors/roles/18/", "contributors.manage_roles", "set_contributor_role_active", {"action": "deactivate"}),
        ("/contributors/roles/18/", "contributors.manage_roles", "set_contributor_role_category", {"action": "assign_category", "category_id": "2"}),
        ("/contributors/categories/", "contributors.manage_roles", "create_contributor_category", {"name": "Test", "category_type": "Program"}),
        ("/contributors/categories/", "contributors.manage_roles", "update_contributor_category", {"category_id": "2", "name": "Test", "category_type": "Program"}),
        ("/contributors/roles/18/permissions/", "contributors.manage_permissions", "set_contributor_role_permission", {"action": "grant", "permission_name": "inventory.view"}),
        ("/contributors/accounts/8/", "contributors.assign_roles", "assign_contributor_role", {"action": "assign", "role_id": "18"}),
        ("/contributors/accounts/8/", "contributors.assign_roles", "remove_contributor_role", {"action": "remove", "role_id": "18"}),
        ("/contributors/accounts/8/", "contributors.assign_roles", "set_primary_contributor_role", {"action": "primary", "role_id": "18"}),
    )

    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY="test-only-secret")
        self.identity = SimpleNamespace(user_id=7, session_version=3)

        @app.before_request
        def load_test_identity():
            g.identity = self.identity

        app.register_blueprint(admin_bp, url_prefix="/admin")
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["_csrf"] = "valid-test-token"
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.authorize = self.stack.enter_context(patch("Controller.routes.admin_routes.require_admin"))
        self.mutations = {name: self.stack.enter_context(patch("Controller.routes.admin_routes." + name))
                          for name in sorted({row[2] for row in self.MUTATIONS})}
        self.mutations["create_contributor_role"].return_value = 18

    def assert_no_mutations(self):
        for mutation in self.mutations.values():
            mutation.assert_not_called()

    def test_unauthenticated_mutations(self):
        self.identity = None
        for path, permission, name, fields in self.MUTATIONS:
            with self.subTest(name=name):
                response = self.client.post("/admin" + path, data=dict(fields, csrf_token="valid-test-token"))
                self.assertEqual(response.status_code, 401)
        self.authorize.assert_not_called()
        self.assert_no_mutations()

    def test_unauthorized_mutations(self):
        self.authorize.side_effect = AuthorizationError("Denied")
        for path, permission, name, fields in self.MUTATIONS:
            with self.subTest(name=name):
                self.authorize.reset_mock()
                response = self.client.post("/admin" + path, data=dict(fields, csrf_token="valid-test-token"))
                self.assertEqual(response.status_code, 403)
                self.authorize.assert_called_once_with(user_id=7, session_version=3, permission_name=permission)
        self.assert_no_mutations()

    def test_missing_and_invalid_csrf(self):
        for path, permission, name, fields in self.MUTATIONS:
            for token in (None, "invalid"):
                with self.subTest(name=name, token=token):
                    data = dict(fields)
                    if token is not None:
                        data["csrf_token"] = token
                    self.assertEqual(self.client.post("/admin" + path, data=data).status_code, 400)
        self.assert_no_mutations()

    def test_authorized_mutations(self):
        for path, permission, name, fields in self.MUTATIONS:
            with self.subTest(name=name):
                self.authorize.reset_mock()
                for mutation in self.mutations.values():
                    mutation.reset_mock()
                response = self.client.post("/admin" + path, data=dict(fields, csrf_token="valid-test-token"))
                self.assertEqual(response.status_code, 303)
                self.authorize.assert_called_once_with(user_id=7, session_version=3, permission_name=permission)
                self.mutations[name].assert_called_once()
                for other, mutation in self.mutations.items():
                    if other != name:
                        mutation.assert_not_called()

    def test_logic_authorization_errors(self):
        for path, permission, name, fields in self.MUTATIONS:
            with self.subTest(name=name):
                mutation = self.mutations[name]
                mutation.side_effect = AuthorizationError("Denied by Logic")
                try:
                    self.assertEqual(self.client.post("/admin" + path, data=dict(fields, csrf_token="valid-test-token")).status_code, 403)
                finally:
                    mutation.side_effect = None

    def test_invalid_actions(self):
        for path in ("/contributors/roles/18/", "/contributors/roles/18/permissions/", "/contributors/accounts/8/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.post("/admin" + path, data={"action": "invalid", "csrf_token": "valid-test-token"}).status_code, 400)
        self.assert_no_mutations()

    def test_invalid_assignment_role_id(self):
        response = self.client.post("/admin/contributors/accounts/8/", data={"action": "assign", "role_id": "invalid", "csrf_token": "valid-test-token"})
        self.assertEqual(response.status_code, 303)
        self.assert_no_mutations()

    def test_read_route_permissions(self):
        routes = (("/permissions/", "users.manage_permissions"),
                  ("/permissions/accounts/", "users.manage_permissions"),
                  ("/contributors/accounts/", "contributors.assign_roles"),
                  ("/contributors/accounts/8/", "contributors.assign_roles"),
                  ("/contributors/roles/new/", "contributors.manage_roles"),
                  ("/contributors/roles/18/", "contributors.manage_roles"),
                  ("/contributors/categories/", "contributors.manage_roles"),
                  ("/contributors/roles/18/permissions/", "contributors.manage_permissions"))
        self.authorize.side_effect = AuthorizationError("Denied")
        for path, permission in routes:
            with self.subTest(path=path):
                self.authorize.reset_mock()
                self.assertEqual(self.client.get("/admin" + path).status_code, 403)
                self.authorize.assert_called_once_with(user_id=7, session_version=3, permission_name=permission)

    def test_logic_read_authorization(self):
        routes = (("/permissions/core-roles/", "get_core_role_permission_reference"),
                  ("/permissions/protected/", "get_protected_permission_reference"),
                  ("/permissions/accounts/8/", "get_account_permission_page"),
                  ("/contributors/", "get_contributor_management_page"))
        for path, name in routes:
            with self.subTest(path=path), patch("Controller.routes.admin_routes." + name) as retrieve:
                for error, status in ((AuthenticationError, 401), (AuthorizationError, 403)):
                    retrieve.side_effect = error("Denied")
                    self.assertEqual(self.client.get("/admin" + path).status_code, status)

class AdminOrganizationSettingsTests(unittest.TestCase):

    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY="test-only-secret")
        self.identity = SimpleNamespace(user_id=7, session_version=3)

        @app.before_request
        def load_test_identity():
            g.identity = self.identity

        app.register_blueprint(admin_bp, url_prefix="/admin")
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["_csrf"] = "valid-test-token"
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.authorize = stack.enter_context(patch("Controller.routes.admin_routes.require_admin"))
        self.retrieve = stack.enter_context(patch("Controller.routes.admin_routes.get_organization_settings"))
        self.update = stack.enter_context(patch("Controller.routes.admin_routes.update_organization_settings"))
        self.render = stack.enter_context(patch("Controller.routes.admin_routes.render_template"))
        self.render.return_value = "Settings"
        self.retrieve.return_value = {"support_email": "support@example.invalid", "support_phone": None}
        self.fields = {"support_email": "help@example.invalid", "support_phone": "", "support_contact_visible": "false", "support_status": "Unavailable", "csrf_token": "valid-test-token"}

    def test_settings_page(self):
        self.assertEqual(self.client.get("/admin/settings/").status_code, 200)
        self.authorize.assert_called_once_with(user_id=7, session_version=3, permission_name="organization.manage_settings")
        self.retrieve.assert_called_once_with(user_id=7, session_version=3)
        self.assertEqual(self.render.call_args.args[0], "admin_organization_settings.html")
        self.assertEqual(self.render.call_args.kwargs["activeTab"], "settings")

    def test_save_settings(self):
        self.update.return_value = True
        response = self.client.post("/admin/settings/", data=self.fields)
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.location.endswith("/admin/settings/"))
        self.update.assert_called_once_with(user_id=7, session_version=3, support_email="help@example.invalid", support_phone="", support_contact_visible=False, support_status="Unavailable")

    def test_unauthenticated(self):
        self.identity = None
        self.assertEqual(self.client.get("/admin/settings/").status_code, 401)
        self.assertEqual(self.client.post("/admin/settings/", data=self.fields).status_code, 401)
        self.retrieve.assert_not_called()
        self.update.assert_not_called()

    def test_unauthorized(self):
        self.authorize.side_effect = AuthorizationError("Denied")
        self.assertEqual(self.client.get("/admin/settings/").status_code, 403)
        self.assertEqual(self.client.post("/admin/settings/", data=self.fields).status_code, 403)
        self.retrieve.assert_not_called()
        self.update.assert_not_called()

    def test_invalid_csrf(self):
        for token in ("", "invalid"):
            self.assertEqual(self.client.post("/admin/settings/", data=dict(self.fields, csrf_token=token)).status_code, 400)
        self.update.assert_not_called()

    def test_missing_contact_field(self):
        fields = dict(self.fields)
        del fields["support_phone"]
        self.assertEqual(self.client.post("/admin/settings/", data=fields).status_code, 400)
        self.update.assert_not_called()

    def test_logic_authorization(self):
        for error, status in ((AuthenticationError, 401), (AuthorizationError, 403)):
            self.retrieve.side_effect = error("Denied")
            self.update.side_effect = error("Denied")
            self.assertEqual(self.client.get("/admin/settings/").status_code, status)
            self.assertEqual(self.client.post("/admin/settings/", data=self.fields).status_code, status)

    def test_validation_feedback(self):
        self.update.side_effect = ValidationError("Invalid support email address.")
        self.assertEqual(self.client.post("/admin/settings/", data=self.fields).status_code, 303)
        self.client.get("/admin/settings/")
        self.assertIn(("organization_error", "Invalid support email address."), self.render.call_args.kwargs["organization_messages"])

    def test_no_change_feedback(self):
        self.update.return_value = False
        self.assertEqual(self.client.post("/admin/settings/", data=self.fields).status_code, 303)
        self.client.get("/admin/settings/")
        self.assertIn(("organization_success", "No changes were needed."), self.render.call_args.kwargs["organization_messages"])


if __name__ == "__main__":
    unittest.main()
