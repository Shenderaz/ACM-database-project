"""Unit tests for page-facing event workflows; no database access."""
import unittest
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import Mock, patch
from mysql.connector import IntegrityError
from Logic import event_management as em
from Logic.logic_utils import AuthorizationError, ValidationError, ConflictError, NotFoundError
from Model.event_model import Event


class TestEventManagement(unittest.TestCase):
    def setUp(self):
        self.conn = Mock(in_transaction=True)
        self.outcomes = []
        @contextmanager
        def transaction():
            try:
                yield self.conn
            except BaseException:
                self.outcomes.append('rollback')
                raise
            else:
                self.outcomes.append('commit')
        for name, replacement in [('logic_transaction', transaction), ('require_transaction_permission', Mock()), ('_audit', Mock()), ('_type_exists', Mock())]:
            p = patch.object(em, name, replacement)
            p.start()
            self.addCleanup(p.stop)
        self.event = Event(type_id=1, location='Synthetic', event_date=date(2026,1,1), id=9)

    def test_public_list(self):
        with patch.object(em.Event, 'get_public', return_value=[]) as get:
            self.assertEqual(em.get_public_events(search=' venue '), [])
            get.assert_called_once_with(type_id=None, status=None, search='venue', sort='newest')
        em.require_transaction_permission.assert_not_called()

    def test_public_missing(self):
        with patch.object(em.Event, 'get_public', return_value=[]):
            with self.assertRaises(NotFoundError):
                em.get_public_event(9)

    def test_invalid_filters(self):
        for kwargs in ({'type_id':True}, {'status':'bad'}, {'search':None}, {'search':'x'*121}, {'sort':'bad'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                em.get_public_events(**kwargs)

    def test_internal_denied_before_read(self):
        em.require_transaction_permission.side_effect = AuthorizationError('denied')
        with patch.object(em.Event, 'get_all') as get:
            with self.assertRaises(AuthorizationError):
                em.get_internal_events(1,2)
            get.assert_not_called()
        self.assertEqual(self.outcomes, ['rollback'])

    def test_internal_detail(self):
        with patch.object(em.Event, 'get_by_id', return_value={'id':9}) as get:
            self.assertEqual(em.get_internal_event(1,2,9), {'id':9})
            get.assert_called_once_with(9, connection=self.conn)
        em.require_transaction_permission.assert_called_once_with(1,2,'events.view_internal',self.conn,admin_required=False)

    def test_create(self):
        def save(event, connection=None):
            self.assertIs(connection,self.conn)
            self.assertEqual(event.event_date,date(2026,1,1))
            event.id=9
        with patch.object(em.Event,'save',autospec=True,side_effect=save):
            self.assertEqual(em.create_event(1,2,type_id=1,location='Synthetic',event_date='2026-01-01'),9)
        em._type_exists.assert_called_once_with(1,self.conn)
        em.require_transaction_permission.assert_called_once_with(1,2,'events.create',self.conn,admin_required=False)
        em._audit.assert_called_once()
        self.assertEqual(self.outcomes,['commit'])

    def test_create_budget_requires_admin(self):
        with patch.object(em.Event,'save',autospec=True,side_effect=lambda event,connection: setattr(event,'id',9)):
            em.create_event(1,2,type_id=1,location='Synthetic',event_date='2026-01-01',event_budget='12.50')
        em.require_transaction_permission.assert_called_once_with(1,2,'events.create',self.conn,admin_required=True)

    def test_create_missing_fields(self):
        with self.assertRaises(ValidationError):
            em.create_event(1,2,type_id=1)
        em.require_transaction_permission.assert_not_called()

    def test_update_basic(self):
        with patch.object(em.Event,'get_for_update',return_value=self.event) as lock, patch.object(em.Event,'update',autospec=True) as update:
            self.assertTrue(em.update_event(1,2,9,location=' New venue '))
            lock.assert_called_once_with(9,self.conn)
            update.assert_called_once_with(self.event,self.conn)
        self.assertEqual(self.event.location,'New venue')
        em.require_transaction_permission.assert_called_once_with(1,2,'events.edit',self.conn,admin_required=False)

    def test_update_aggregate_and_finance_admin(self):
        for fields in ({'attendance':3},{'volunteer_hours':4},{'current_costs':'12.50'},{'event_budget':'0.00'}):
            with self.subTest(fields=fields), patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update'):
                em.require_transaction_permission.reset_mock()
                em.update_event(1,2,9,**fields)
                em.require_transaction_permission.assert_called_once_with(1,2,'events.edit',self.conn,admin_required=True)
        self.assertEqual(self.event.current_costs,Decimal('12.50'))

    def test_update_closed(self):
        for status in ('completed','cancelled'):
            self.event.status=status
            with self.subTest(status=status), patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update') as update:
                with self.assertRaises(ConflictError):
                    em.update_event(1,2,9,location='New')
                update.assert_not_called()
        em._audit.assert_not_called()

    def test_update_missing(self):
        with patch.object(em.Event,'get_for_update',return_value=None):
            with self.assertRaises(NotFoundError):
                em.update_event(1,2,9,location='New')

    def test_update_noop(self):
        with patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update') as update:
            self.assertFalse(em.update_event(1,2,9,location='Synthetic'))
            update.assert_not_called()
        em._audit.assert_not_called()

    def test_unsupported_fields(self):
        for fields in ({'status':'active'},{'id':4},{'user_id_override':7}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                em.update_event(1,2,9,**fields)

    def test_invalid_money(self):
        for value in (True,1.5,'invalid'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                em.update_event(1,2,9,current_costs=value)

    def test_valid_transitions(self):
        for old,new in (('upcoming','active'),('upcoming','cancelled'),('active','completed'),('active','cancelled')):
            self.event.status=old
            with self.subTest(old=old,new=new), patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update'):
                self.assertTrue(em.set_event_status(1,2,9,new))
                self.assertEqual(self.event.status,new)
                self.assertEqual(em._audit.call_args.args[-2:],({'status':new},{'status':old}))

    def test_invalid_transitions(self):
        for old,new in (('upcoming','completed'),('active','upcoming'),('completed','active'),('cancelled','upcoming')):
            self.event.status=old
            with self.subTest(old=old,new=new), patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update') as update:
                with self.assertRaises(ConflictError):
                    em.set_event_status(1,2,9,new)
                update.assert_not_called()
        em._audit.assert_not_called()

    def test_status_noop(self):
        with patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update') as update:
            self.assertFalse(em.set_event_status(1,2,9,'upcoming'))
            update.assert_not_called()
        em._audit.assert_not_called()
        em.require_transaction_permission.assert_called_once_with(1,2,'events.edit',self.conn,admin_required=True)

    def test_type_create(self):
        with patch.object(em.Event,'save_type',return_value=4) as save:
            self.assertEqual(em.save_event_type(1,2,' Synthetic ','synthetic'),4)
            save.assert_called_once_with('Synthetic','synthetic',self.conn,None)
        em.require_transaction_permission.assert_called_once_with(1,2,'events.edit',self.conn,admin_required=True)

    def test_type_invalid(self):
        for name,slug in (('','valid'),('x'*61,'valid'),('Valid','Bad Slug'),('Valid','a--b')):
            with self.subTest(name=name,slug=slug), self.assertRaises(ValidationError):
                em.save_event_type(1,2,name,slug)

    def test_duplicate_type_rollback(self):
        with patch.object(em.Event,'save_type',side_effect=IntegrityError(msg='duplicate',errno=1062)):
            with self.assertRaises(ConflictError):
                em.save_event_type(1,2,'Synthetic','synthetic')
        self.assertEqual(self.outcomes,['rollback'])
        em._audit.assert_not_called()

    def test_audit_failure_rollback(self):
        em._audit.side_effect=RuntimeError('audit failed')
        with patch.object(em.Event,'get_for_update',return_value=self.event), patch.object(em.Event,'update'):
            with self.assertRaises(RuntimeError):
                em.update_event(1,2,9,location='New')
        self.assertEqual(self.outcomes,['rollback'])


if __name__ == '__main__':
    unittest.main()
