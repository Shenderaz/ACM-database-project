"""Database-independent Event model tests."""
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch
from Model.event_model import Event


class TestEventModel(unittest.TestCase):
    def event(self, **changes):
        values = dict(type_id=1, location='Synthetic venue', event_date=date(2026, 1, 1))
        values.update(changes)
        return Event(**values)

    def test_valid_defaults(self):
        self.event()._validate()

    def test_invalid_ids(self):
        for value in (True, 0, -1, '1', 2147483648):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.event(type_id=value)._validate()

    def test_invalid_location(self):
        for value in (None, '', ' ', 'x'*121):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.event(location=value)._validate()

    def test_invalid_date(self):
        for value in ('2026-01-01', date(999, 1, 1), None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.event(event_date=value)._validate()

    def test_statuses(self):
        for status in ('upcoming', 'active', 'completed', 'cancelled'):
            self.event(status=status)._validate()
        with self.assertRaises(ValueError):
            self.event(status='unknown')._validate()

    def test_invalid_counts(self):
        for field in ('attendance', 'volunteers', 'volunteers_needed', 'volunteer_hours', 'total_donation_count'):
            for value in (-1, True, 1.5, 2147483648):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.event(**{field:value})._validate()

    def test_money_validation(self):
        for field in ('event_budget', 'money_donated', 'current_budget', 'current_costs'):
            for value in (Decimal('-0.01'), Decimal('0.001'), Decimal('NaN'), Decimal('Infinity'), Decimal('100000000'), True, 1.5):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.event(**{field:value})._validate()
            self.event(**{field:Decimal('99999999.99')})._validate()

    def test_text_byte_limit(self):
        for field in ('impact', 'dietary_restrictions', 'food_preferences'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.event(**{field:'é'*32768})._validate()

    def test_save_assigns_id(self):
        conn = MagicMock()
        with patch('Model.event_model.user_cursor') as factory:
            cur = factory.return_value.__enter__.return_value
            cur.lastrowid = 9
            event = self.event()
            event.save(connection=conn)
            self.assertEqual(event.id, 9)
            factory.assert_called_once_with(connection=conn, write=True)
            self.assertIn('INSERT INTO events', cur.execute.call_args.args[0])
            self.assertIn('Synthetic venue', cur.execute.call_args.args[1])

    def test_lock_requires_transaction(self):
        with self.assertRaises(ValueError):
            Event.get_for_update(1, MagicMock(in_transaction=False))

    def test_lock_missing(self):
        conn = MagicMock(in_transaction=True)
        with patch('Model.event_model.user_cursor') as factory:
            cur = factory.return_value.__enter__.return_value
            cur.fetchone.return_value = None
            self.assertIsNone(Event.get_for_update(1, conn))
            self.assertIn('FOR UPDATE', cur.execute.call_args.args[0])
            self.assertEqual(cur.execute.call_args.args[1], (1,))

    def test_update_requires_transaction(self):
        with self.assertRaises(ValueError):
            self.event(id=1).update(MagicMock(in_transaction=False))

    def test_update_parameterized(self):
        conn = MagicMock(in_transaction=True)
        with patch('Model.event_model.user_cursor') as factory:
            self.event(id=9).update(conn)
            cur = factory.return_value.__enter__.return_value
            sql, params = cur.execute.call_args.args
            self.assertIn('WHERE id=%s', sql)
            self.assertEqual(params[-1], 9)
            factory.assert_called_once_with(connection=conn, write=True)

    def test_public_projection(self):
        with patch('Model.event_model.user_cursor') as factory:
            cur = factory.return_value.__enter__.return_value
            cur.fetchall.return_value = []
            Event.get_public(type_id=1, status='active', search='venue', sort='oldest', event_id=2)
            sql, params = cur.execute.call_args.args
            for field in ('attendance', 'volunteer_hours', 'event_budget', 'impact', 'money_donated', 'current_budget', 'current_costs', 'total_donation_count', 'dietary_restrictions', 'food_preferences', 'volunteers'):
                self.assertNotIn(field, sql.lower())
            self.assertEqual(params, (1, 'active', 2, '%venue%', '%venue%'))
            self.assertIn('ORDER BY e.event_date ASC', sql)

    def test_internal_search_parameterized(self):
        with patch('Model.event_model.user_cursor') as factory:
            Event.get_all(search="x' OR 1=1", sort='newest')
            sql, params = factory.return_value.__enter__.return_value.execute.call_args.args
            self.assertNotIn("x' OR 1=1", sql)
            self.assertEqual(params, ("%x' OR 1=1%",)*3)
            self.assertIn('ORDER BY e.event_date DESC', sql)


if __name__ == '__main__':
    unittest.main()
