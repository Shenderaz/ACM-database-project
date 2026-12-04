"""Donor Model unit tests; all database cursors are mocked."""
import json
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

from Model.donor_model import Donor


class DonorModelTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = MagicMock()
        self.cursor.lastrowid = 42
        self.cursor.rowcount = 1
        self.cursor.fetchone.return_value = (Decimal('100.25'),)
        patcher = patch('Model.donor_model.user_cursor')
        self.user_cursor = patcher.start()
        self.addCleanup(patcher.stop)
        self.user_cursor.return_value.__enter__.return_value = self.cursor
        self.day = date(2026, 1, 2)

    def record(self, amount='10.25', kind='money'):
        return Donor.add_donation(7, self.day, kind, amount,
                                  connection=self.connection)

    def test_valid_amounts(self):
        for value, expected in [(0, '0.00'), (12, '12.00'), (0.49, '0.49'),
                                ('10.250', '10.25'), (Decimal('0.01'), '0.01')]:
            with self.subTest(value=value):
                result = Donor.validate_amount(value)
                self.assertIsInstance(result, Decimal)
                self.assertEqual(str(result), expected)

    def test_invalid_amounts(self):
        for value in [-1, '-0.01', '10.255', 'NaN', 'sNaN', 'Infinity',
                      float('-inf'), True, None, [], 'abc', '100000000.00']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                Donor.validate_amount(value)

    def test_individual_maximum(self):
        self.assertEqual(Donor.validate_amount('99999999.99'), Decimal('99999999.99'))

    def test_cumulative_maximum(self):
        self.assertEqual(Donor.validate_amount('9999999999999.99', cumulative=True),
                         Decimal('9999999999999.99'))
        with self.assertRaises(ValueError):
            Donor.validate_amount('10000000000000.00', cumulative=True)

    def test_default_and_serialization(self):
        donor = Donor('Synthetic Donor', 'email')
        self.assertEqual(donor.amount_donated, Decimal('0.00'))
        donor.amount_donated = Decimal('10.25')
        donor.last_donation_date = self.day
        result = json.loads(json.dumps(donor.to_dict()))
        self.assertEqual(result['amount_donated'], '10.25')
        self.assertEqual(result['last_donation_date'], '2026-01-02')

    def test_save_normalizes_amount(self):
        donor = Donor('Synthetic Donor', 'EMAIL', amount_donated='10.25')
        donor.save(connection=self.connection)
        sql, params = self.cursor.execute.call_args.args
        self.assertIn('INSERT INTO donors', sql)
        self.assertEqual(params[3], 'email')
        self.assertIsInstance(params[4], Decimal)
        self.assertEqual(params[4], Decimal('10.25'))
        self.assertEqual(donor.id, 42)
        self.user_cursor.assert_called_once_with(connection=self.connection, write=True)

    def test_save_rejects_invalid_amount_before_sql(self):
        with self.assertRaises(ValueError):
            Donor('Synthetic Donor', 'email', amount_donated='1.001').save()
        self.user_cursor.assert_not_called()

    def test_save_cannot_link_new_account(self):
        with self.assertRaises(ValueError):
            Donor('Synthetic Donor', 'email', user_id=9).save(connection=self.connection)
        self.cursor.execute.assert_not_called()

    def test_record_exact_amount_and_lock_order(self):
        self.assertEqual(self.record(), 42)
        self.user_cursor.assert_called_once_with(connection=self.connection, write=True)
        lock, insert, update = [c.args for c in self.cursor.execute.call_args_list]
        self.assertIn('FOR UPDATE', lock[0])
        self.assertEqual(lock[1], (7,))
        self.assertIn('INSERT INTO donations', insert[0])
        self.assertEqual(insert[1], (7, self.day, 'money', Decimal('10.25'), None))
        self.assertIn('amount_donated = amount_donated + %s', update[0])
        self.assertNotIn('ROUND(', update[0].upper())
        self.assertIn('GREATEST', update[0])
        self.assertEqual(update[1], (Decimal('10.25'), self.day, self.day, 7))

    def test_invalid_donation_never_opens_cursor(self):
        for amount, kind in [('0.001', 'money'), ('1.00', 'invalid')]:
            with self.subTest(amount=amount, kind=kind), self.assertRaises(ValueError):
                self.record(amount, kind)
        self.user_cursor.assert_not_called()

    def test_missing_donor_prevents_insert(self):
        self.cursor.fetchone.return_value = None
        with self.assertRaisesRegex(ValueError, 'Donor not found'):
            self.record()
        self.assertEqual(self.cursor.execute.call_count, 1)

    def test_overflow_prevents_insert(self):
        self.cursor.fetchone.return_value = (Decimal('9999999999999.99'),)
        with self.assertRaises(ValueError):
            self.record('0.01')
        self.assertEqual(self.cursor.execute.call_count, 1)

    def test_exact_cumulative_boundary(self):
        self.cursor.fetchone.return_value = (Decimal('9999999999999.98'),)
        self.assertEqual(self.record('0.01'), 42)
        self.assertEqual(self.cursor.execute.call_count, 3)

    def test_link_rejects_inactive_account(self):
        self.cursor.fetchone.return_value = ('Suspended',)
        with self.assertRaises(ValueError):
            Donor.link_user(7, 9, connection=self.connection)
        self.assertEqual(self.cursor.execute.call_count, 1)

    def test_link_rejects_different_owner(self):
        self.cursor.fetchone.side_effect = [('Active',), (10,)]
        with self.assertRaises(ValueError):
            Donor.link_user(7, 9, connection=self.connection)
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_link_same_owner_is_idempotent(self):
        self.cursor.fetchone.side_effect = [('Active',), (9,)]
        self.assertTrue(Donor.link_user(7, 9, connection=self.connection))
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_unlink_scopes_expected_owner(self):
        self.cursor.fetchone.return_value = (9,)
        self.cursor.rowcount = 0
        self.assertFalse(Donor.unlink_user(7, 9, connection=self.connection))
        sql, params = self.cursor.execute.call_args.args
        self.assertIn('WHERE id = %s AND user_id = %s', sql)
        self.assertEqual(params, (7, 9))


if __name__ == '__main__':
    unittest.main()
