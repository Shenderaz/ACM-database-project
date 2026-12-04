"""Page-facing event operations. Public reads never query internal text."""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from mysql.connector import IntegrityError
from Logic.authorization import require_transaction_permission
from Logic.logic_utils import logic_transaction, ValidationError, AuthorizationError, NotFoundError, ConflictError
from Model.event_model import Event
from Model.user_model import user_cursor
from Model.audit_model import AuditLog, AuditAction, AuditEntity

_STATUSES = ('upcoming','active','completed','cancelled')
_TRANSITIONS = {'upcoming': {'active','cancelled'}, 'active': {'completed','cancelled'}, 'completed': set(), 'cancelled': set()}
_BASIC = {'type_id','location','event_date','volunteers_needed','event_budget','dietary_restrictions','food_preferences'}
_INTERNAL = {'attendance','volunteers','volunteer_hours','impact','money_donated','current_budget','current_costs','total_donation_count'}
_MONEY = {'event_budget','money_donated','current_budget','current_costs'}

@contextmanager
def _authorized(uid,version,permission,admin=False):
    with logic_transaction() as conn:
        try:
            require_transaction_permission(uid,version,permission,conn,admin_required=admin)
            yield conn
        except PermissionError as exc:
            raise AuthorizationError('Access denied.') from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except IntegrityError as exc:
            if exc.errno == 1062:
                raise ConflictError('Duplicate event type.') from exc
            if exc.errno == 1452:
                raise ValidationError('Invalid event reference.') from exc
            raise

def _id(value):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValidationError('Invalid identifier.')
    return value

def _filters(type_id,status,search,sort):
    if type_id is not None: _id(type_id)
    if status is not None and status not in _STATUSES: raise ValidationError('Invalid status.')
    if not isinstance(search,str) or len(search)>120: raise ValidationError('Invalid search.')
    if sort not in ('newest','oldest'): raise ValidationError('Invalid sort.')
    return dict(type_id=type_id,status=status,search=search.strip(),sort=sort)

def get_public_events(type_id=None,status=None,search='',sort='newest'):
    return Event.get_public(**_filters(type_id,status,search,sort))

def get_public_event(event_id):
    rows=Event.get_public(event_id=_id(event_id))
    if not rows: raise NotFoundError('Event not found.')
    return rows[0]

def get_event_types():
    return Event.get_types()

def get_internal_events(user_id,session_version,type_id=None,status=None,search='',sort='newest'):
    with _authorized(user_id,session_version,'events.view_internal') as conn:
        return Event.get_all(connection=conn,**_filters(type_id,status,search,sort))

def get_internal_event(user_id,session_version,event_id):
    with _authorized(user_id,session_version,'events.view_internal') as conn:
        row=Event.get_by_id(_id(event_id),connection=conn)
        if row is None: raise NotFoundError('Event not found.')
        return row

def _values(values,allowed):
    if set(values)-allowed: raise ValidationError('Unsupported event fields.')
    result=dict(values)
    for name,value in result.items():
        if name in _MONEY:
            if type(value) not in (str,int,Decimal): raise ValidationError('Invalid monetary value.')
            try: result[name]=Decimal(value)
            except InvalidOperation as exc: raise ValidationError('Invalid monetary value.') from exc
        elif name=='event_date' and isinstance(value,str):
            try: result[name]=date.fromisoformat(value)
            except ValueError as exc: raise ValidationError('Invalid event date.') from exc
        elif isinstance(value,str):
            if '\x00' in value: raise ValidationError('Invalid text.')
            result[name]=value.strip()
    return result

def _audit(uid,conn,entity,pid,action,new,old=None):
    AuditLog.record(action=action,entity_type=entity,entity_id=pid,performed_by=uid,connection=conn,new_values=new,old_values=old)

def _type_exists(type_id,conn):
    with user_cursor(connection=conn) as cur:
        cur.execute('SELECT id FROM event_types WHERE id=%s FOR UPDATE',(_id(type_id),))
        if cur.fetchone() is None: raise NotFoundError('Event type not found.')

def create_event(user_id,session_version,**fields):
    values=_values(fields,_BASIC)
    if not {'type_id','location','event_date'} <= values.keys(): raise ValidationError('Missing required event fields.')
    with _authorized(user_id,session_version,'events.create',admin=bool(values.get('event_budget',0))) as conn:
        event=Event(**values)
        _type_exists(event.type_id,conn)
        event.save(connection=conn)
        _audit(user_id,conn,AuditEntity.EVENT,event.id,AuditAction.RECORD_CREATED,{'status':event.status,'changed_fields':sorted(values)})
        return event.id

def update_event(user_id,session_version,event_id,**fields):
    values=_values(fields,_BASIC|_INTERNAL)
    # Operational aggregate and financial edits require Admin until a narrower policy exists.
    with _authorized(user_id,session_version,'events.edit',admin=bool(set(values)&(_INTERNAL|{'event_budget'}))) as conn:
        event=Event.get_for_update(_id(event_id),conn)
        if event is None: raise NotFoundError('Event not found.')
        if event.status in ('completed','cancelled'): raise ConflictError('Closed event cannot be edited.')
        changed=[name for name,value in values.items() if getattr(event,name)!=value]
        if not changed: return False
        for name in changed: setattr(event,name,values[name])
        if 'type_id' in changed: _type_exists(event.type_id,conn)
        event.update(conn)
        _audit(user_id,conn,AuditEntity.EVENT,event.id,AuditAction.RECORD_UPDATED,{'changed_fields':sorted(changed)})
        return True

def set_event_status(user_id,session_version,event_id,status):
    if status not in _STATUSES: raise ValidationError('Invalid event status.')
    with _authorized(user_id,session_version,'events.edit',admin=True) as conn:
        event=Event.get_for_update(_id(event_id),conn)
        if event is None: raise NotFoundError('Event not found.')
        old=event.status
        if old==status: return False
        if status not in _TRANSITIONS[old]: raise ConflictError('Invalid event status transition.')
        event.status=status
        event.update(conn)
        _audit(user_id,conn,AuditEntity.EVENT,event.id,AuditAction.RECORD_UPDATED,{'status':status},{'status':old})
        return True

def save_event_type(user_id,session_version,name,slug,type_id=None):
    if not isinstance(name,str) or not 1<=len(name.strip())<=60 or '\x00' in name: raise ValidationError('Invalid event type name.')
    if not isinstance(slug,str) or len(slug)>30 or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',slug): raise ValidationError('Invalid event type slug.')
    with _authorized(user_id,session_version,'events.edit',admin=True) as conn:
        if type_id is not None: _type_exists(type_id,conn)
        pid=Event.save_type(name.strip(),slug,conn,type_id)
        _audit(user_id,conn,AuditEntity.EVENT_TYPE,pid,AuditAction.RECORD_CREATED if type_id is None else AuditAction.RECORD_UPDATED,{'changed_fields':['name','slug']})
        return pid
