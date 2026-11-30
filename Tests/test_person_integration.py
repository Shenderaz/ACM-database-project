import secrets
import unittest

from Database.database import (
    get_connection,
    get_database_config,
    is_test_mode,
    TEST_DATABASE_NAME
)

from Model.donor_model import Donor
from Model.volunteer_model import Volunteer
from Model.attendee_model import Attendee


# ============================================================
# INTEGRATION TEST CONFIGURATION
# ============================================================

TEST_DATABASE_USER = "acm_test_user"


# ============================================================
# PERSON INTEGRATION TEST BASE
# ============================================================

@unittest.skipUnless(
    is_test_mode(),
    "Person integration tests require ACM_TEST_MODE=1."
)
class PersonIntegrationTestBase(unittest.TestCase):

    # ========================================================
    # TEST SETUP
    # ========================================================

    def setUp(self):

        self.connection = None
        self.cursor = None

        self.addCleanup(
            self.cleanup_database
        )

        self.validate_test_configuration()

        self.connection = get_connection()

        self.cursor = self.connection.cursor(
            buffered=True,
            dictionary=True
        )

        self.validate_test_connection()

        self.connection.rollback()

        self.connection.start_transaction()

        self.user_id = self.create_test_user()

        self.other_user_id = self.create_test_user()

    # ========================================================
    # DATABASE SAFETY VALIDATION
    # ========================================================

    def validate_test_configuration(self):

        self.assertTrue(
            is_test_mode()
        )

        config = get_database_config()

        self.assertEqual(
            config["database"],
            TEST_DATABASE_NAME
        )

        self.assertEqual(
            TEST_DATABASE_NAME,
            "acm_test_database"
        )

        self.assertEqual(
            config["user"],
            TEST_DATABASE_USER
        )

    def validate_test_connection(self):

        self.cursor.execute("""
            SELECT
                DATABASE() AS database_name,
                CURRENT_USER() AS database_user
        """)

        record = self.cursor.fetchone()

        self.assertEqual(
            record["database_name"],
            TEST_DATABASE_NAME
        )

        self.assertEqual(
            record["database_user"],
            f"{TEST_DATABASE_USER}@localhost"
        )

        self.cursor.execute("""
            SHOW GRANTS
        """)

        grants = [
            next(iter(record.values()))
            for record in self.cursor.fetchall()
        ]

        self.assertEqual(
            len(grants),
            2,
            "Unexpected test database privileges."
        )

        normalized_grants = [
            grant.replace("\\_", "_").lower()
            for grant in grants
        ]

        self.assertTrue(
            any(
                grant.startswith(
                    "grant usage on *.* to "
                )
                for grant in normalized_grants
            )
        )

        self.assertTrue(
            any(
                grant.startswith(
                    "grant all privileges on "
                    "`acm_test_database`.* to "
                )
                for grant in normalized_grants
            )
        )

        self.assertFalse(
            any(
                "with grant option" in grant
                for grant in normalized_grants
            )
        )

    # ========================================================
    # TEST CLEANUP
    # ========================================================

    def cleanup_database(self):

        try:

            if self.connection is not None:

                if self.connection.is_connected():

                    self.connection.rollback()

        finally:

            try:

                if self.cursor is not None:

                    self.cursor.close()

            finally:

                if self.connection is not None:

                    self.connection.close()

    # ========================================================
    # TEST USER FIXTURE
    # ========================================================

    def create_test_user(
        self,
        account_status="Active"
    ):

        identifier = secrets.token_hex(12)

        username = (
            f"person_test_{identifier}"
        )

        email = (
            f"{username}@example.com"
        )

        self.cursor.execute("""
            INSERT INTO users (
                username,
                email,
                password_hash,
                account_status,
                email_verified_at
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                UTC_TIMESTAMP()
            )
        """, (
            username,
            email,
            "integration-test-not-a-valid-password-hash",
            account_status
        ))

        user_id = self.cursor.lastrowid

        return user_id

    def create_person(self, model, **overrides):

        identifier = f"Person test {secrets.token_hex(8)}"

        if model is Donor:
            values = dict(name=identifier, preferred_contact="Email")
        elif model is Volunteer:
            values = dict(fullname=identifier, preferred_contact="Email")
        else:
            values = dict(
                personal_identifier=identifier,
                preferred_contact="Email",
                entry_type="Survey"
            )

        values.update(overrides)
        person = model(**values)
        person.save(connection=self.connection)
        return person

    def get_owner(self, model, person_id):

        record = model.get_by_id(
            person_id,
            connection=self.connection
        )

        self.assertIsNotNone(record)
        return record["userId"] if model is Attendee else record.user_id

    def get_linked_ids(self, model, user_id):

        records = model.get_by_user_id(
            user_id,
            connection=self.connection
        )

        return [
            record["id"] if model is Attendee else record.id
            for record in records
        ]


# ============================================================
# PERSON MODEL INTEGRATION TESTS
# ============================================================

class TestPersonIntegration(PersonIntegrationTestBase):

    def test_create_and_read(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                self.assertGreater(person.id, 0)
                self.assertIsNone(self.get_owner(model, person.id))
                record = model.get_by_id(person.id, connection=self.connection)
                if model is Attendee:
                    self.assertEqual(
                        record["personalIdentifier"],
                        person.personal_identifier
                    )
                    self.assertEqual(record["preferredContact"], "email")
                    self.assertEqual(record["entryType"], "Survey")
                else:
                    self.assertEqual(record.preferred_contact, "email")
                    self.assertEqual(record.status, person.status)
                    field = "name" if model is Donor else "fullname"
                    self.assertEqual(getattr(record, field), getattr(person, field))

    def test_link_and_repeat_link(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                for _ in range(2):
                    self.assertTrue(
                        model.link_user(
                            person.id,
                            self.user_id,
                            connection=self.connection
                        )
                    )
                self.assertEqual(self.get_owner(model, person.id), self.user_id)
                self.assertEqual(self.get_linked_ids(model, self.user_id), [person.id])
                self.assertEqual(self.get_linked_ids(model, self.other_user_id), [])

    def test_conflicting_link_rejected(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                model.link_user(person.id, self.user_id, connection=self.connection)
                with self.assertRaises(ValueError):
                    model.link_user(
                        person.id,
                        self.other_user_id,
                        connection=self.connection
                    )
                self.assertEqual(self.get_owner(model, person.id), self.user_id)

    def test_unlink_expected_owner_only(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                model.link_user(person.id, self.user_id, connection=self.connection)
                self.assertFalse(
                    model.unlink_user(
                        person.id,
                        self.other_user_id,
                        connection=self.connection
                    )
                )
                self.assertEqual(self.get_owner(model, person.id), self.user_id)
                self.assertTrue(
                    model.unlink_user(
                        person.id,
                        self.user_id,
                        connection=self.connection
                    )
                )
                self.assertIsNone(self.get_owner(model, person.id))
                self.assertFalse(
                    model.unlink_user(
                        person.id,
                        self.user_id,
                        connection=self.connection
                    )
                )
                self.assertEqual(self.get_linked_ids(model, self.user_id), [])

    def test_inactive_accounts_rejected(self):
        for status in ("Pending", "Suspended", "Rejected", "Disabled"):
            user_id = self.create_test_user(status)
            for model in (Donor, Volunteer, Attendee):
                with self.subTest(model=model.__name__, status=status):
                    person = self.create_person(model)
                    with self.assertRaises(ValueError):
                        model.link_user(person.id, user_id, connection=self.connection)
                    self.assertIsNone(self.get_owner(model, person.id))

    def test_missing_account_rejected(self):
        missing_id = self.create_test_user()
        self.cursor.execute("DELETE FROM users WHERE id = %s", (missing_id,))
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                with self.assertRaises(ValueError):
                    model.link_user(person.id, missing_id, connection=self.connection)
                self.assertFalse(
                    model.unlink_user(person.id, missing_id, connection=self.connection)
                )
                self.assertIsNone(self.get_owner(model, person.id))

    def test_invalid_ids_rejected(self):
        for model in (Donor, Volunteer, Attendee):
            person = self.create_person(model)
            for invalid in (None, True, 0, -1, "1", 1.5):
                with self.subTest(model=model.__name__, invalid=invalid):
                    with self.assertRaises(ValueError):
                        model.get_by_id(invalid, connection=self.connection)
                    with self.assertRaises(ValueError):
                        model.get_by_user_id(invalid, connection=self.connection)
                    with self.assertRaises(ValueError):
                        model.link_user(person.id, invalid, connection=self.connection)
                    with self.assertRaises(ValueError):
                        model.unlink_user(
                            invalid,
                            self.user_id,
                            connection=self.connection
                        )

    def test_multiple_historical_records(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                first = self.create_person(model)
                second = self.create_person(model)
                for person in (first, second):
                    model.link_user(person.id, self.user_id, connection=self.connection)
                self.assertEqual(
                    self.get_linked_ids(model, self.user_id),
                    sorted([first.id, second.id])
                )

    def test_creation_cannot_link_account(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                with self.assertRaises(ValueError):
                    self.create_person(model, user_id=self.user_id)
                self.assertEqual(self.get_linked_ids(model, self.user_id), [])

    def test_update_does_not_change_owner(self):
        for model in (Donor, Volunteer):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                model.link_user(person.id, self.user_id, connection=self.connection)
                person.user_id = self.other_user_id
                person.email = "updated@example.com"
                person.save(connection=self.connection)
                self.assertEqual(self.get_owner(model, person.id), self.user_id)
                record = model.get_by_id(person.id, connection=self.connection)
                self.assertEqual(record.email, "updated@example.com")

    def test_link_does_not_grant_roles_or_approval(self):
        for model in (Donor, Volunteer, Attendee):
            person = self.create_person(model)
            model.link_user(person.id, self.user_id, connection=self.connection)
        for table in ("user_roles", "user_contributor_roles", "account_applications"):
            self.cursor.execute(
                f"SELECT COUNT(*) AS total FROM {table} WHERE user_id = %s",
                (self.user_id,)
            )
            self.assertEqual(self.cursor.fetchone()["total"], 0)
        self.cursor.execute(
            "SELECT account_status, approved_at, approved_by FROM users WHERE id = %s",
            (self.user_id,)
        )
        self.assertEqual(
            self.cursor.fetchone(),
            dict(account_status="Active", approved_at=None, approved_by=None)
        )

    def test_creation_rollback(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                self.cursor.execute("SAVEPOINT person_creation")
                person = self.create_person(model)
                self.cursor.execute("ROLLBACK TO SAVEPOINT person_creation")
                self.cursor.execute("RELEASE SAVEPOINT person_creation")
                self.assertIsNone(
                    model.get_by_id(person.id, connection=self.connection)
                )

    def test_link_rollback(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                self.cursor.execute("SAVEPOINT person_link")
                model.link_user(person.id, self.user_id, connection=self.connection)
                self.assertEqual(self.get_owner(model, person.id), self.user_id)
                self.cursor.execute("ROLLBACK TO SAVEPOINT person_link")
                self.cursor.execute("RELEASE SAVEPOINT person_link")
                self.assertIsNone(self.get_owner(model, person.id))

    def test_unlink_rollback(self):
        for model in (Donor, Volunteer, Attendee):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                model.link_user(person.id, self.user_id, connection=self.connection)
                self.cursor.execute("SAVEPOINT person_unlink")
                model.unlink_user(person.id, self.user_id, connection=self.connection)
                self.assertIsNone(self.get_owner(model, person.id))
                self.cursor.execute("ROLLBACK TO SAVEPOINT person_unlink")
                self.cursor.execute("RELEASE SAVEPOINT person_unlink")
                self.assertEqual(self.get_owner(model, person.id), self.user_id)

    def test_user_deletion_preserves_person_records(self):
        user_id = self.create_test_user()
        people = []
        for model in (Donor, Volunteer, Attendee):
            person = self.create_person(model)
            model.link_user(person.id, user_id, connection=self.connection)
            people.append((model, person.id))
        self.cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
        for model, person_id in people:
            self.assertIsNone(self.get_owner(model, person_id))

    def test_delete_and_rollback(self):
        for model in (Donor, Volunteer):
            with self.subTest(model=model.__name__):
                person = self.create_person(model)
                self.cursor.execute("SAVEPOINT person_delete")
                self.assertTrue(model.delete(person.id, connection=self.connection))
                self.assertFalse(model.delete(person.id, connection=self.connection))
                self.assertIsNone(
                    model.get_by_id(person.id, connection=self.connection)
                )
                self.cursor.execute("ROLLBACK TO SAVEPOINT person_delete")
                self.cursor.execute("RELEASE SAVEPOINT person_delete")
                self.assertIsNotNone(
                    model.get_by_id(person.id, connection=self.connection)
                )


# ============================================================
# TEST EXECUTION
# ============================================================

if __name__ == "__main__":
    unittest.main()